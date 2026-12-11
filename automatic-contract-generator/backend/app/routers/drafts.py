"""Drafts: create/save/duplicate/delete, profiles, uploads, review and export."""
from __future__ import annotations

import base64
import copy
from datetime import date

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import auth, config, domain
from ..clauses import clause_from_library, custom_clause
from ..db import Draft, Person, Property, SavedClause, User, get_db, utcnow
from ..ocr import parsers
from ..ocr.extract import UploadRejected, check_upload, ocr_available, run_extraction, safe_display_name
from ..pdf import render as pdf_render
from ..pdf.docx_export import build_docx
from ..pdf.template_map import TemplateMismatch
from .library import _own, get_user_settings

router = APIRouter(prefix="/api/drafts", tags=["drafts"])


def _title(data: dict) -> str:
    f = lambda k: domain.field_value(data, k) or ""  # noqa: E731
    parts = [x for x in [f("property_no") and f"Unit {f('property_no')}", f("building_name"), f("tenant_name")] if x]
    return " · ".join(parts) or "Untitled tenancy"


def _out(d: Draft, include_data: bool = True) -> dict:
    out = {"id": d.id, "title": d.title, "doc_type": d.doc_type, "revision": d.revision,
           "created_at": d.created_at, "updated_at": d.updated_at}
    if include_data:
        out["data"] = d.data
        out["status"] = domain.status(d.data)
        out["issues"] = domain.issues(d.data)
    else:
        iss = domain.issues(d.data)
        out["complete"] = iss["complete"]
        out["open_items"] = len(iss["missing"]) + len(iss["unconfirmed"]) + len(iss["invalid"]) + len(iss["clauses"])
    return out


def _save(db: Session, d: Draft, data: dict) -> Draft:
    d.data = data
    d.title = _title(data)
    d.revision += 1
    d.updated_at = utcnow()
    db.commit()
    return d


class NewDraft(BaseModel):
    doc_type: str = "tenancy"
    intake_mode: str | None = None


@router.get("")
def list_drafts(user: User = Depends(auth.current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(Draft).where(Draft.user_id == user.id).order_by(Draft.updated_at.desc())).all()
    return [_out(d, include_data=False) for d in rows]


@router.post("")
def create_draft(body: NewDraft, user: User = Depends(auth.current_user), db: Session = Depends(get_db)):
    if body.doc_type != "tenancy":
        raise HTTPException(422, "Only tenancy contracts are available in this version.")
    data = domain.empty_draft("tenancy")
    if body.intake_mode in ("manual", "upload", "both"):
        data["intake_mode"] = body.intake_mode
    settings = get_user_settings(db, user)
    if settings.get("contract_date_default") == "today":
        data["fields"]["contract_date"] = {"v": date.today().isoformat(), "src": {"type": "default", "label": "Today (your setting)"}}
    data["page3"]["mode"] = settings.get("page3_mode_default", "note")
    d = Draft(user_id=user.id, doc_type="tenancy", data=data, title=_title(data))
    db.add(d)
    db.commit()
    return _out(d)


@router.get("/{did}")
def get_draft(did: str, user: User = Depends(auth.current_user), db: Session = Depends(get_db)):
    return _out(_own(db, Draft, did, user))


class SaveDraft(BaseModel):
    revision: int
    data: dict


@router.put("/{did}")
def save_draft(did: str, body: SaveDraft, user: User = Depends(auth.current_user), db: Session = Depends(get_db)):
    d = _own(db, Draft, did, user)
    if body.revision != d.revision:
        raise HTTPException(409, {"message": "This draft was changed on another device or tab. Reload it to "
                                             "see the latest version before editing.", "revision": d.revision})
    try:
        data = domain.sanitize_incoming(d.data, body.data)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return _out(_save(db, d, data))


@router.post("/{did}/duplicate")
def duplicate(did: str, user: User = Depends(auth.current_user), db: Session = Depends(get_db)):
    d = _own(db, Draft, did, user)
    data = domain.reset_for_duplicate(d.data)
    nd = Draft(user_id=user.id, doc_type=d.doc_type, data=data, title=_title(data) + " (copy)")
    db.add(nd)
    db.commit()
    return _out(nd)


@router.delete("/{did}")
def delete_draft(did: str, user: User = Depends(auth.current_user), db: Session = Depends(get_db)):
    db.delete(_own(db, Draft, did, user))
    db.commit()
    return {"ok": True}


# --- confirmations ---------------------------------------------------------------

class ConfirmIn(BaseModel):
    revision: int
    fields: list[str] = []
    clauses: list[str] = []
    inventory: bool = False
    section: str | None = None
    unconfirm: bool = False


@router.post("/{did}/confirm")
def confirm(did: str, body: ConfirmIn, user: User = Depends(auth.current_user), db: Session = Depends(get_db)):
    d = _own(db, Draft, did, user)
    if body.revision != d.revision:
        raise HTTPException(409, {"message": "This draft changed elsewhere. Reload before confirming.",
                                  "revision": d.revision})
    if body.section and body.section not in domain.SECTIONS:
        raise HTTPException(422, "Unknown section.")
    try:
        data = domain.confirm(d.data, fields=body.fields, clauses=body.clauses, inventory=body.inventory,
                              section=body.section, unconfirm=body.unconfirm)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return _out(_save(db, d, data))


# --- applying saved profiles (copies; overwrite needs explicit consent) ----------------

class ApplyPerson(BaseModel):
    revision: int
    role: str = Field(pattern="^(owner|lessor|tenant)$")
    person_id: str
    overwrite: bool = False


def _person_changes(data: dict, role: str, person: Person) -> tuple[dict, list[dict]]:
    mapping = domain.ROLE_PROFILE_MAP[role]
    changes, overwrites = {}, []
    for pkey, fkey in mapping.items():
        val = person.data.get(pkey)
        if role != "owner" and pkey in ("licence_no", "licensing_authority") and person.kind != "company":
            continue
        if val in (None, ""):
            continue
        cur = domain.field_value(data, fkey)
        if cur == val:
            continue
        changes[fkey] = val
        if cur not in (None, ""):
            overwrites.append({"field": fkey, "label": domain.FIELD_BY_KEY[fkey].label, "current": cur, "new": val})
    return changes, overwrites


@router.post("/{did}/apply-person")
def apply_person(did: str, body: ApplyPerson, user: User = Depends(auth.current_user), db: Session = Depends(get_db)):
    d = _own(db, Draft, did, user)
    person = _own(db, Person, body.person_id, user)
    if body.revision != d.revision:
        raise HTTPException(409, {"message": "This draft changed elsewhere. Reload first.", "revision": d.revision})
    changes, overwrites = _person_changes(d.data, body.role, person)
    if overwrites and not body.overwrite:
        raise HTTPException(409, {"message": "This would replace details you already entered.",
                                  "overwrites": overwrites})
    previous = copy.deepcopy(d.data)
    data = copy.deepcopy(d.data)
    src = {"type": "profile", "label": f"Saved person: {person.data.get('name', '')}", "profile_id": person.id}
    for k, v in changes.items():
        data["fields"][k] = {"v": v, "src": src}
    if body.role in ("lessor", "tenant"):
        data["parties"][f"{body.role}_kind"] = person.kind
    data["parties"].setdefault("applied", {})[body.role] = {
        "profile_id": person.id, "name": person.data.get("name"), "applied_at": utcnow().isoformat()}
    if data["parties"].get("lessor_same_as_owner") is True and body.role == "owner":
        data["fields"]["lessor_name"] = copy.deepcopy(data["fields"]["owner_name"])
    data = domain.sanitize_incoming(d.data, data)
    out = _out(_save(db, d, data))
    out["applied_fields"] = sorted(changes)
    out["undo_data"] = previous
    return out


class ApplyProperty(BaseModel):
    revision: int
    property_id: str
    overwrite: bool = False


@router.post("/{did}/apply-property")
def apply_property(did: str, body: ApplyProperty, user: User = Depends(auth.current_user),
                   db: Session = Depends(get_db)):
    d = _own(db, Draft, did, user)
    prop = _own(db, Property, body.property_id, user)
    if body.revision != d.revision:
        raise HTTPException(409, {"message": "This draft changed elsewhere. Reload first.", "revision": d.revision})
    data = copy.deepcopy(d.data)
    overwrites, changes = [], {}
    for k, v in prop.data.get("fields", {}).items():
        cur = domain.field_value(data, k)
        if v in (None, "") or cur == v:
            continue
        changes[k] = v
        if cur not in (None, ""):
            overwrites.append({"field": k, "label": domain.FIELD_BY_KEY[k].label, "current": cur, "new": v})
    pd = prop.data
    extra_over = []
    if data["inventory"]["items"] and pd.get("inventory"):
        extra_over.append({"field": "inventory", "label": "Inventory", "current": f"{len(data['inventory']['items'])} items",
                           "new": f"{len(pd['inventory'])} items"})
    if overwrites + extra_over and not body.overwrite:
        raise HTTPException(409, {"message": "The saved property differs from what this draft already has. "
                                             "Check before replacing.", "overwrites": overwrites + extra_over})
    previous = copy.deepcopy(d.data)
    src = {"type": "property", "label": f"Saved property: {pd.get('label', '')}", "profile_id": prop.id}
    for k, v in changes.items():
        data["fields"][k] = {"v": v, "src": src}
    data["property"].update({
        "profile_id": prop.id, "profile_label": pd.get("label"),
        "furnishing": pd.get("furnishing", "unknown"),
        "utilities": copy.deepcopy(pd.get("utilities", [])),
        "keys": copy.deepcopy(pd.get("keys", [])),
        "handover_notes": pd.get("handover_notes", ""),
    })
    if pd.get("inventory"):
        data["inventory"]["items"] = [{"id": f"i{i}", **row} for i, row in enumerate(pd["inventory"], start=1)]
    data = domain.sanitize_incoming(d.data, data)
    out = _out(_save(db, d, data))
    out["applied_fields"] = sorted(changes)
    out["undo_data"] = previous
    return out


class SaveAsProperty(BaseModel):
    label: str = ""


# --- clauses from library / saved wording ---------------------------------------------

class AddClause(BaseModel):
    revision: int
    library_key: str | None = None
    saved_clause_id: str | None = None
    title: str | None = None
    text: str | None = None


@router.post("/{did}/clauses")
def add_clause(did: str, body: AddClause, user: User = Depends(auth.current_user), db: Session = Depends(get_db)):
    d = _own(db, Draft, did, user)
    if body.revision != d.revision:
        raise HTTPException(409, {"message": "This draft changed elsewhere. Reload first.", "revision": d.revision})
    data = copy.deepcopy(d.data)
    if body.library_key:
        try:
            c = clause_from_library(body.library_key, included=True)
        except KeyError as exc:
            raise HTTPException(404, "Unknown clause.") from exc
    elif body.saved_clause_id:
        sc = _own(db, SavedClause, body.saved_clause_id, user)
        c = custom_clause(sc.title, sc.text, sc.sensitive, key=f"saved:{sc.id}")
    else:
        c = custom_clause(body.title or "Custom clause", body.text or "")
    data["clauses"].append(c)
    data = domain.sanitize_incoming(d.data, data)
    return _out(_save(db, d, data))


# --- document intake -------------------------------------------------------------------

@router.post("/{did}/documents")
async def upload_documents(did: str, doc_type: str = Form(...), role: str = Form(""),
                           files: list[UploadFile] = File(...), user: User = Depends(auth.current_user),
                           db: Session = Depends(get_db)):
    d = _own(db, Draft, did, user)
    auth.rate_limit(f"upload:{user.id}", 40, 3600)
    if doc_type not in parsers.DOC_TYPES:
        raise HTTPException(422, "Choose what kind of document this is.")
    if doc_type in parsers.PARTY_DOCS and role not in parsers.ROLES:
        raise HTTPException(422, "Choose whose document this is (owner, lessor or tenant).")
    if len(files) > config.settings.max_files_per_upload:
        raise HTTPException(422, f"Upload at most {config.settings.max_files_per_upload} files at a time.")
    if not ocr_available():
        raise HTTPException(503, "Text recognition (Tesseract) isn't installed on the server. You can still type "
                                 "everything in manually.")
    results = []
    new_suggestions = []
    new_uploads = []
    for f in files:
        name = safe_display_name(f.filename or "document")
        content = await f.read(config.settings.max_upload_mb * 1024 * 1024 + 1)
        await f.close()
        upload_id = parsers._sid()
        try:
            kind = check_upload(content, name)
        except UploadRejected as exc:
            results.append({"id": upload_id, "name": name, "status": "rejected", "message": str(exc)})
            continue
        extraction = run_extraction(content, kind)
        del content
        if "error" in extraction:
            results.append({"id": upload_id, "name": name, "status": "failed", "message": extraction["error"]})
            continue
        label = f"{parsers.DOC_TYPES[doc_type]}" + (f" ({role})" if role else "") + f" – {name}"
        sugg = parsers.suggestions_for(doc_type, role or None, extraction, label)
        for s in sugg:
            s["upload_id"] = upload_id
        pages = extraction["pages"]
        meta = {
            "id": upload_id, "name": name, "doc_type": doc_type, "role": role or None,
            "pages": len(pages), "methods": sorted({p["method"] for p in pages}),
            "status": "done", "uploaded_at": utcnow().isoformat(),
            "found": len([s for s in sugg if s["value"] not in (None, "")]),
        }
        new_uploads.append(meta)
        new_suggestions += sugg
        # Extracted text goes back to the browser for review only; it is not stored or logged.
        results.append({**meta, "text": [{"page": p["page"], "method": p["method"],
                                          "lines": p["lines"][:400]} for p in pages]})
    data = copy.deepcopy(d.data)
    data["suggestions"] = data.get("suggestions", []) + new_suggestions
    data["uploads"] = data.get("uploads", []) + new_uploads
    if data.get("intake_mode") is None:
        data["intake_mode"] = "upload"
    d.data = data
    _save(db, d, data)
    return {"results": results, "draft": _out(d)}


class AcceptSuggestion(BaseModel):
    revision: int
    value: object | None = None  # the user's edited value, if they changed it
    overwrite: bool = False


@router.post("/{did}/suggestions/{sid}/accept")
def accept_suggestion(did: str, sid: str, body: AcceptSuggestion, user: User = Depends(auth.current_user),
                      db: Session = Depends(get_db)):
    d = _own(db, Draft, did, user)
    if body.revision != d.revision:
        raise HTTPException(409, {"message": "This draft changed elsewhere. Reload first.", "revision": d.revision})
    data = copy.deepcopy(d.data)
    s = next((x for x in data.get("suggestions", []) if x["id"] == sid), None)
    if s is None:
        raise HTTPException(404, "Suggestion not found.")
    value = body.value if body.value not in (None, "") else s["value"]
    if value in (None, ""):
        raise HTTPException(422, "There's no value to use. Type it in instead.")
    key = s["field"]
    if domain.FIELD_BY_KEY[key].kind == "money":
        try:
            value = domain.parse_money_to_fils(value)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
    err = domain.validate_field(key, value)
    if err:
        raise HTTPException(422, f"{domain.FIELD_BY_KEY[key].label}: {err}")
    cur = domain.field_value(data, key)
    if cur not in (None, "") and cur != value and not body.overwrite:
        raise HTTPException(409, {"message": f"{domain.FIELD_BY_KEY[key].label} already has a different value.",
                                  "overwrites": [{"field": key, "label": domain.FIELD_BY_KEY[key].label,
                                                  "current": cur, "new": value}]})
    data["fields"][key] = {"v": value, "src": {
        "type": "document", "label": s["source"], "page": s["page"], "confidence": s["confidence"],
        "method": s["method"], "edited": value != s["value"]}}
    for x in data["suggestions"]:
        if x["field"] == key and x["id"] != sid and x["status"] == "accepted":
            x["status"] = "pending"
    s["status"] = "accepted"
    if key == "owner_name" and data["parties"].get("lessor_same_as_owner") is True:
        data["fields"]["lessor_name"] = copy.deepcopy(data["fields"]["owner_name"])
    data = domain.sanitize_incoming(d.data, data)
    return _out(_save(db, d, data))


# --- checks, preview, export -----------------------------------------------------------

def _fit(data: dict) -> list[dict]:
    try:
        add_pages = 0
        if pdf_render.has_addendum(data):
            add_pages = pdf_render.AddendumLayout(data, pdf_render.Fonts.print_fonts()).build()
        blocks = pdf_render.addendum_blocks(data)
        lines3 = pdf_render.page3_lines(data, add_pages, len(blocks["clauses"]))
        return [i.__dict__ for i in pdf_render.check_form_fit(data, lines3=lines3)]
    except TemplateMismatch as exc:
        return [{"field": "template", "label": "Template", "message": str(exc)}]


@router.get("/{did}/check")
def check(did: str, user: User = Depends(auth.current_user), db: Session = Depends(get_db)):
    d = _own(db, Draft, did, user)
    iss = domain.issues(d.data)
    fit = _fit(d.data)
    return {**iss, "fit": fit, "can_export_final": iss["complete"] and not fit}


class ExportIn(BaseModel):
    allow_incomplete: bool = False


def _prepare(d: Draft, body: ExportIn) -> bool:
    """Returns whether the DRAFT watermark is needed; refuses if not allowed."""
    iss = domain.issues(d.data)
    fit = _fit(d.data)
    if fit:
        raise HTTPException(422, {"message": "Some text doesn't fit on the form. Fix these first.", "fit": fit})
    if not iss["complete"]:
        if not body.allow_incomplete:
            raise HTTPException(409, {"message": "Some information is missing or unconfirmed.", "issues": iss})
        return True
    return False


def _render(d: Draft, mode: str, watermark: bool) -> pdf_render.RenderResult:
    try:
        return pdf_render.render(d.data, mode, draft_watermark=watermark)
    except pdf_render.LayoutError as exc:
        raise HTTPException(422, {"message": "Some text doesn't fit.", "fit": [i.__dict__ for i in exc.issues]}) from exc
    except TemplateMismatch as exc:
        raise HTTPException(500, str(exc)) from exc


@router.post("/{did}/preview")
def preview(did: str, body: ExportIn, user: User = Depends(auth.current_user), db: Session = Depends(get_db)):
    d = _own(db, Draft, did, user)
    watermark = _prepare(d, body)
    res = _render(d, "print", watermark)
    pngs = pdf_render.preview_pngs(res.pdf, dpi=80)
    return {"pages": [base64.b64encode(p).decode() for p in pngs], "addendum_pages": res.addendum_pages,
            "incomplete": watermark}


@router.post("/{did}/export/{kind}")
def export(did: str, kind: str, body: ExportIn, user: User = Depends(auth.current_user),
           db: Session = Depends(get_db)):
    if kind not in ("print", "editable", "docx"):
        raise HTTPException(404, "Unknown export.")
    d = _own(db, Draft, did, user)
    watermark = _prepare(d, body)
    name = pdf_render.safe_filename(d.data, kind)
    if watermark:
        name = "INCOMPLETE-DRAFT_" + name
    if kind == "docx":
        content = build_docx(d.data, draft_watermark=watermark)
        media = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    else:
        content = _render(d, kind, watermark).pdf
        media = "application/pdf"
    return Response(content, media_type=media, headers={
        "Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store",
        "X-Filename": name})
