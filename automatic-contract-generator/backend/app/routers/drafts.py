"""Drafts: create/save/duplicate/delete, profiles, uploads, review and export."""
from __future__ import annotations

import base64
import copy
from datetime import date

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import auth, config, contract_files, domain, renewal, review
from .. import standard_addendum as std
from ..clauses import PACKS, clause_from_library, custom_clause, pack_clauses
from ..db import Draft, Person, Property, SavedClause, User, get_db, utcnow
from ..ocr import parsers
from ..ocr.extract import UploadRejected, prepare_upload, ocr_available, run_extraction, safe_display_name
from ..pdf import render as pdf_render
from ..pdf.docx_export import build_docx
from ..pdf.template_map import TemplateMismatch
from .library import _own, get_addendum_standard, get_quick_wording, get_user_settings

router = APIRouter(prefix="/api/drafts", tags=["drafts"])


def _title(data: dict) -> str:
    f = lambda k: domain.field_value(data, k) or ""  # noqa: E731
    parts = [x for x in [f("property_no") and f"Unit {f('property_no')}", f("building_name"), f("tenant_name")] if x]
    return " · ".join(parts) or "Untitled tenancy"


def _progress(data: dict) -> dict:
    """Short status for the drafts list and step tabs."""
    r = review.build(data)
    so = r["signoff"]
    if r["complete"]:
        state = "created"
    elif so["at"] and so["changed"]:
        state = "changed"
    elif r["ready"]:
        state = "ready"
    else:
        state = "in_progress"
    return {"state": state, "open_items": len(r["blockers"]), "signed_at": so["at"],
            "changed": len(so["changed"]) if so["at"] else 0}


def _out(d: Draft, include_data: bool = True) -> dict:
    out = {"id": d.id, "title": d.title, "doc_type": d.doc_type, "revision": d.revision,
           "created_at": d.created_at, "updated_at": d.updated_at}
    if include_data:
        out["data"] = d.data
        out["issues"] = domain.issues(d.data)
    out["progress"] = _progress(d.data)
    out["flow"] = d.data.get("flow") or "full"
    out["renewal_of"] = d.data.get("renewal_of")
    out["kept_pdf"] = bool((d.data.get("signoff") or {}).get("file"))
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
    flow: str | None = Field(default=None, pattern="^(quick|full)$")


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
    # Additional terms start unchosen: the user picks a starting set on that step.
    data["clauses"] = pack_clauses("empty")
    if body.flow == "quick":
        start_quick(data, get_quick_wording(db, user))
    d = Draft(user_id=user.id, doc_type="tenancy", data=data, title=_title(data))
    db.add(d)
    db.commit()
    return _out(d)


def start_quick(data: dict, wording: dict) -> None:
    """A Quick contract: the standard addendum wording is copied into the draft now, so later
    edits to the standard never change it unless the user chooses to. Today's date is suggested
    (visibly labelled) as the date of contract."""
    data["flow"] = "quick"
    data["quick"] = std.sanitize_quick({"wording": wording, "wording_hash": domain.h(wording)}, {})
    data["page3"]["mode"] = "note"
    if not domain.field_value(data, "contract_date"):
        data["fields"]["contract_date"] = {"v": date.today().isoformat(),
                                           "src": {"type": "suggested", "label": "Suggested: today"}}


class WordingChoice(BaseModel):
    revision: int


@router.post("/{did}/quick/use-current-wording")
def use_current_wording(did: str, body: WordingChoice, user: User = Depends(auth.current_user),
                        db: Session = Depends(get_db)):
    """The user chose to switch this draft to the current standard addendum wording."""
    d = _own(db, Draft, did, user)
    if body.revision != d.revision:
        raise HTTPException(409, {"message": "This draft changed elsewhere. Reload first.", "revision": d.revision})
    if d.data.get("flow") != "quick":
        raise HTTPException(422, "Only Quick contracts use the standard addendum.")
    data = copy.deepcopy(d.data)
    w = get_quick_wording(db, user)
    data["quick"]["wording"] = w
    data["quick"]["wording_hash"] = domain.h(w)
    return _out(_save(db, d, data))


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


@router.post("/{did}/renew")
def renew(did: str, user: User = Depends(auth.current_user), db: Session = Depends(get_db)):
    """A renewal: a new contract linked to this one, copied word for word with new dates
    suggested. This contract and the PDF kept with it are not changed."""
    d = _own(db, Draft, did, user)
    if _progress(d.data)["state"] != "created":
        raise HTTPException(409, "Only a created contract can be renewed. Finish and create this one first.")
    data = renewal.start(d.data, d.id, d.title)
    nd = Draft(user_id=user.id, doc_type=d.doc_type, data=data, title=_title(data))
    db.add(nd)
    db.commit()
    return _out(nd)


@router.get("/{did}/renewal")
def renewal_summary(did: str, user: User = Depends(auth.current_user), db: Session = Depends(get_db)):
    d = _own(db, Draft, did, user)
    if not d.data.get("renewal_of"):
        raise HTTPException(404, "This contract isn't a renewal.")
    original = db.get(Draft, d.data["renewal_of"])
    exists = bool(original and original.user_id == user.id)
    return {"revision": d.revision, **renewal.summary(d.data),
            "original": {"id": d.data["renewal_of"], "exists": exists, "title": original.title if exists else None}}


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
    contract_files.delete_all(did)
    return {"ok": True}


# --- the one final review and sign-off ------------------------------------------------

@router.get("/{did}/review")
def get_review(did: str, user: User = Depends(auth.current_user), db: Session = Depends(get_db)):
    d = _own(db, Draft, did, user)
    return {"revision": d.revision, **review.build(d.data)}


class SignoffIn(BaseModel):
    revision: int
    review_hash: str


@router.post("/{did}/signoff")
def signoff(did: str, body: SignoffIn, user: User = Depends(auth.current_user), db: Session = Depends(get_db)):
    d = _own(db, Draft, did, user)
    if body.revision != d.revision:
        raise HTTPException(409, {"message": "This draft changed after you opened the review (perhaps on another "
                                             "device). Check the updated review and confirm again.",
                                  "revision": d.revision})
    try:
        data = review.sign(d.data, body.review_hash, d.revision + 1)
    except ValueError as exc:
        raise HTTPException(409, {"message": str(exc), "revision": d.revision}) from exc
    d = _save(db, d, data)
    _keep_signed_pdf(db, d)
    out = _out(d)
    return {**out, "review": {"revision": d.revision, **review.build(d.data)}}


def _keep_signed_pdf(db: Session, d: Draft) -> None:
    """Keep the PDF exactly as created, so the contract can be compared or reopened later even if
    the app's template or standard wording changes. Recorded in the sign-off (server-owned)."""
    r = review.build(d.data)
    content = _render(d, "print", False, _stamp(d, r, True)).pdf
    meta = contract_files.save(d.id, "contract.pdf", content)
    data = copy.deepcopy(d.data)
    data["signoff"]["file"] = {**meta, "revision": d.revision}
    d.data = data
    db.commit()


@router.get("/{did}/kept/contract.pdf")
def kept_pdf(did: str, user: User = Depends(auth.current_user), db: Session = Depends(get_db)):
    """The PDF stored when the contract was created."""
    d = _own(db, Draft, did, user)
    meta = (d.data.get("signoff") or {}).get("file")
    content = contract_files.read(d.id, "contract.pdf") if meta else None
    if not content:
        raise HTTPException(404, "No stored PDF for this contract.")
    name = pdf_render.safe_filename(d.data, "print")
    return Response(content, media_type="application/pdf", headers={
        "Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store", "X-Filename": name})


# --- additional terms: starting sets -------------------------------------------------

class PackIn(BaseModel):
    revision: int
    pack: str = Field(pattern="^(furnished|unfurnished|empty|standard)$")


@router.post("/{did}/addendum/pack")
def apply_pack(did: str, body: PackIn, user: User = Depends(auth.current_user), db: Session = Depends(get_db)):
    d = _own(db, Draft, did, user)
    if body.revision != d.revision:
        raise HTTPException(409, {"message": "This draft changed elsewhere. Reload first.", "revision": d.revision})
    data = copy.deepcopy(d.data)
    standard = get_addendum_standard(db, user) if body.pack == "standard" else None
    try:
        data["clauses"] = pack_clauses(body.pack, data["clauses"], standard)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    data["addendum"] = {"pack": body.pack}
    if body.pack == "furnished" or (standard and standard.get("inventory")):
        data["inventory"]["include"] = True  # suggested; the user can switch it off
    data = domain.sanitize_incoming(d.data, data)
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
        if person.data.get("emirates_id"):
            data["parties"][f"{body.role}_id_type"] = person.data.get("id_type") or "emirates_id"
            if person.data.get("id_type") == "other":
                data["parties"][f"{body.role}_id_doc"] = person.data.get("id_doc") or "passport"
                data["parties"][f"{body.role}_id_country"] = person.data.get("id_country") or ""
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
    if data.get("flow") == "quick" and pd.get("inventory"):
        q = data.setdefault("quick", {})
        if not (q.get("items") or q.get("custom_items")):
            known = {i.lower(): i for i in std.ITEMS}
            names = [str(r.get("item") or "").strip() for r in pd["inventory"]]
            q["items"] = [known[n.lower()] for n in names if n.lower() in known]
            q["custom_items"] = [n for n in names if n and n.lower() not in known]
            q["items_from_profile"] = True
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
    from ..ocr import engines

    engine, note = engines.choose(get_user_settings(db, user).get("ocr_engine", "auto"))
    if engine is None:
        raise HTTPException(503, note)
    results = []
    batch: list[tuple[dict, list]] = []
    for f in files:
        name = safe_display_name(f.filename or "document")
        content = await f.read(config.settings.max_upload_mb * 1024 * 1024 + 1)
        await f.close()
        upload_id = parsers._sid()
        try:
            kind, content = prepare_upload(content, name)
        except UploadRejected as exc:
            results.append({"id": upload_id, "name": name, "status": "rejected", "message": str(exc)})
            continue
        res, meta, sugg = read_document(content, kind, name, doc_type, role, upload_id, engine=engine)
        if note:
            res["engine_note"] = (res.get("engine_note", "") + " " + note).strip()
        del content
        results.append(res)
        if meta:
            batch.append((meta, sugg))
    add_read_results(db, d, batch)
    return {"results": results, "draft": _out(d)}


def read_document(content: bytes, kind: str, name: str, doc_type: str, role: str, upload_id: str, *,
                  lang: str = "en", engine: str = "tesseract", source_note: str = "") -> tuple[dict, dict | None, list]:
    """Read one file and turn it into suggestions. Returns (result for the browser, upload record or
    None on failure, suggestions)."""
    extraction = run_extraction(content, kind, "id" if doc_type in ("emirates_id", "passport") else "",
                                lang=lang, engine=engine)
    if "error" in extraction:
        return {"id": upload_id, "name": name, "status": "failed", "message": extraction["error"]}, None, []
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
        "language": lang, "engine": extraction.get("engine", engine),
    }
    if source_note:
        meta["note"] = source_note
    # Extracted text goes back to the browser for review only; it is not stored or logged.
    res = {**meta, "text": [{"page": p["page"], "method": p["method"], "lines": p["lines"][:400]} for p in pages],
           "arabic": extraction.get("arabic", []), "engine_note": extraction.get("engine_note", "")}
    return res, meta, sugg


def add_read_results(db: Session, d: Draft, batch: list[tuple[dict, list]], replace_upload: str | None = None) -> None:
    """Store suggestions from read documents in the draft. A retry (replace_upload) first removes the
    earlier read's still-open suggestions for that document; ones already used stay."""
    data = copy.deepcopy(d.data)
    sugg = data.get("suggestions", [])
    uploads = data.get("uploads", [])
    if replace_upload:
        sugg = [x for x in sugg if not (x.get("upload_id") == replace_upload and x.get("status") == "pending")]
        uploads = [u for u in uploads if u.get("id") != replace_upload]
    for meta, new in batch:
        uploads.append(meta)
        sugg += new
    data["suggestions"] = sugg
    data["uploads"] = uploads
    d.data = data
    _save(db, d, data)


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
    f = domain.FIELD_BY_KEY[key]
    if f.kind == "eid" and s.get("id_type") in domain.ID_TYPES:
        # A passport or foreign ID card also says which kind of document this is, and where from.
        data["parties"][f"{f.role}_id_type"] = s["id_type"]
        if s["id_type"] == "other":
            data["parties"][f"{f.role}_id_doc"] = s.get("id_doc") or "passport"
            if s.get("id_country"):
                data["parties"][f"{f.role}_id_country"] = s["id_country"]
    err = domain.validate_field(key, value, domain.id_type(data, f.role) if f.kind == "eid" else "emirates_id")
    if err:
        raise HTTPException(422, f"{domain.field_label(data, key)}: {err}")
    cur = domain.field_value(data, key)
    if cur not in (None, "") and cur != value and not body.overwrite:
        raise HTTPException(409, {"message": f"{domain.FIELD_BY_KEY[key].label} already has a different value.",
                                  "overwrites": [{"field": key, "label": domain.FIELD_BY_KEY[key].label,
                                                  "current": cur, "new": value}]})
    data["fields"][key] = {"v": value, "src": {
        "type": "document", "label": s["source"], "page": s["page"], "confidence": s["confidence"],
        "method": s["method"], "where": s.get("where", ""), "read": s.get("read", ""),
        "edited": value != s["value"]}}
    for x in data["suggestions"]:
        if x["field"] == key and x["id"] != sid and x["status"] == "accepted":
            x["status"] = "rejected"  # replaced by this one; not a new conflict
    s["status"] = "accepted"
    if key == "owner_name" and data["parties"].get("lessor_same_as_owner") is True:
        data["fields"]["lessor_name"] = copy.deepcopy(data["fields"]["owner_name"])
    data = domain.sanitize_incoming(d.data, data)
    return _out(_save(db, d, data))


class AcceptAll(BaseModel):
    revision: int
    upload_id: str


@router.post("/{did}/suggestions/accept-all")
def accept_all(did: str, body: AcceptAll, user: User = Depends(auth.current_user), db: Session = Depends(get_db)):
    """Use every value from one document that fills an empty field (or matches what's there).
    Nothing is overwritten: a value that differs stays as a choice for the user."""
    d = _own(db, Draft, did, user)
    if body.revision != d.revision:
        raise HTTPException(409, {"message": "This draft changed elsewhere. Reload first.", "revision": d.revision})
    data = copy.deepcopy(d.data)
    used, left = [], []
    by_field: dict[str, list] = {}
    for s in data.get("suggestions", []):
        if s.get("upload_id") == body.upload_id and s.get("status") == "pending" and s.get("field") in domain.FIELD_BY_KEY:
            by_field.setdefault(s["field"], []).append(s)
    for key, cands in by_field.items():
        values = {repr(c["value"]) for c in cands if c.get("value") not in (None, "")}
        f = domain.FIELD_BY_KEY[key]
        if len(values) != 1 or (key == "lessor_name" and data["parties"].get("lessor_same_as_owner") is True):
            left.append(f.label)
            continue
        s = cands[0]
        value = s["value"]
        if f.kind == "money":
            try:
                value = domain.parse_money_to_fils(value)
            except ValueError:
                left.append(f.label)
                continue
        if domain.validate_field(key, value, domain.id_type(data, f.role) if f.kind == "eid" else "emirates_id"):
            left.append(f.label)
            continue
        cur = domain.field_value(data, key)
        if cur not in (None, "") and cur != value:
            left.append(f.label)  # differs: the user chooses
            continue
        others = [x for x in data["suggestions"] if x.get("field") == key and x.get("status") == "pending"
                  and x.get("upload_id") != body.upload_id and x.get("value") not in (None, "", value)]
        if others:
            left.append(f.label)  # another document disagrees: the user chooses
            continue
        if f.kind == "eid" and s.get("id_type") in domain.ID_TYPES:
            data["parties"][f"{f.role}_id_type"] = s["id_type"]
            if s["id_type"] == "other":
                data["parties"][f"{f.role}_id_doc"] = s.get("id_doc") or "passport"
                if s.get("id_country"):
                    data["parties"][f"{f.role}_id_country"] = s["id_country"]
        data["fields"][key] = {"v": value, "src": {
            "type": "document", "label": s["source"], "page": s["page"], "confidence": s["confidence"],
            "method": s["method"], "where": s.get("where", ""), "read": s.get("read", ""), "edited": False}}
        for c in cands:
            c["status"] = "accepted" if c is s else "rejected"
        used.append(f.label)
        if key == "owner_name" and data["parties"].get("lessor_same_as_owner") is True:
            data["fields"]["lessor_name"] = copy.deepcopy(data["fields"]["owner_name"])
    data = domain.sanitize_incoming(d.data, data)
    return {**_out(_save(db, d, data)), "used": used, "left": left}


# --- preview and export ---------------------------------------------------------------

class ExportIn(BaseModel):
    revision: int | None = None  # the version the user is looking at
    allow_incomplete: bool = False


def _prepare(d: Draft, body: ExportIn, *, preview: bool = False) -> tuple[bool, dict]:
    """Decide whether this output is the final contract or a marked draft.

    A final output needs every blocker fixed and the current content signed off. Anything else is
    refused unless the user explicitly asked for an incomplete draft, which is watermarked.
    """
    if body.revision is not None and body.revision != d.revision:
        raise HTTPException(409, {"message": "This draft changed since this page was loaded (perhaps on another "
                                             "device). Reload to see the latest version.", "revision": d.revision})
    r = review.build(d.data)
    fit = [b for b in r["blockers"] if b["kind"] == "fit"]
    if fit:
        raise HTTPException(422, {"message": "Some text doesn't fit on the form. Fix these first.", "fit": fit})
    if r["complete"]:
        return False, r
    if preview and r["ready"]:
        return False, r  # a look before signing off: same pages, nothing to download
    if not body.allow_incomplete:
        msg = ("Confirm the final review first." if r["ready"] else "Some information is still missing.")
        raise HTTPException(409, {"message": msg, "blockers": r["blockers"], "signoff": r["signoff"]})
    return True, r


def _stamp(d: Draft, r: dict, final: bool) -> dict:
    return {"revision": d.revision, "signed_at": r["signoff"]["at"] if final else None}


def _render(d: Draft, mode: str, watermark: bool, stamp: dict | None = None) -> pdf_render.RenderResult:
    try:
        return pdf_render.render(d.data, mode, draft_watermark=watermark, stamp=stamp)
    except pdf_render.LayoutError as exc:
        raise HTTPException(422, {"message": "Some text doesn't fit.", "fit": [i.__dict__ for i in exc.issues]}) from exc
    except TemplateMismatch as exc:
        raise HTTPException(500, str(exc)) from exc


@router.post("/{did}/preview")
def preview(did: str, body: ExportIn, user: User = Depends(auth.current_user), db: Session = Depends(get_db)):
    d = _own(db, Draft, did, user)
    watermark, r = _prepare(d, body, preview=True)
    res = _render(d, "print", watermark)
    pngs = pdf_render.preview_pngs(res.pdf, dpi=80)
    return {"pages": [base64.b64encode(p).decode() for p in pngs], "addendum_pages": res.addendum_pages,
            "incomplete": watermark, "signed": r["complete"], "revision": d.revision}


@router.post("/{did}/export/{kind}")
def export(did: str, kind: str, body: ExportIn, user: User = Depends(auth.current_user),
           db: Session = Depends(get_db)):
    if kind not in ("print", "editable", "docx"):
        raise HTTPException(404, "Unknown export.")
    d = _own(db, Draft, did, user)
    watermark, r = _prepare(d, body)
    stamp = _stamp(d, r, not watermark)
    name = pdf_render.safe_filename(d.data, kind)
    if watermark:
        name = "INCOMPLETE-DRAFT_" + name
    if kind == "docx":
        content = build_docx(d.data, draft_watermark=watermark, stamp=stamp)
        media = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    else:
        content = _render(d, kind, watermark, stamp).pdf
        media = "application/pdf"
    return Response(content, media_type=media, headers={
        "Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store",
        "X-Filename": name, "X-Draft-Revision": str(d.revision)})
