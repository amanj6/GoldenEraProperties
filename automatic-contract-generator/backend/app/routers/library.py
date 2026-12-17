"""People, properties, saved clauses, settings, backup/export and deletion.

Every query filters by the signed-in user's id; anything else is a 404.
Profiles are reusable sources only. Drafts hold their own copies (snapshots),
so editing or deleting a profile never changes an existing draft.
"""
from __future__ import annotations

import copy
import json
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .. import auth, domain
from .. import standard_addendum as std
from ..clauses import GROUPS, PACKS, library_public, sanitize_clauses, standard_from_clauses
from ..db import AuthSession, Draft, KeptContract, Person, Property, SavedClause, User, UserSettings, get_db, utcnow

router = APIRouter(prefix="/api", tags=["library"])

PERSON_KEYS = ("name", "emirates_id", "id_type", "id_doc", "id_country", "email", "phone", "licence_no",
               "licensing_authority", "nationality", "notes")
DEFAULT_SETTINGS = {
    "contract_date_default": "blank",  # blank | today
    "page3_mode_default": "note",  # note | lines | blank
    "keep_uploads": False,  # long-term attachment storage is not offered in this version
    "ocr_engine": "auto",  # Advanced: auto (the server's default) | tesseract | paddle
    "ocr_language": "en",  # en | ar_en: the reading option last used
}


def _own(db: Session, model, obj_id: str, user: User):
    obj = db.get(model, obj_id)
    if obj is None or obj.user_id != user.id:
        raise HTTPException(404, "Not found.")
    return obj


# --- people ------------------------------------------------------------------------

class PersonIn(BaseModel):
    kind: str = Field(pattern="^(person|company)$")
    data: dict


def _clean_person(kind: str, data: dict) -> dict:
    out = {}
    for k in PERSON_KEYS:
        v = data.get(k)
        if v is None:
            continue
        v = str(v).strip()[:300]
        if v:
            out[k] = v
    if not out.get("name"):
        raise HTTPException(422, "A name is required.")
    # "emirates_id" holds the ID number; id_type says whether it is an Emirates ID or a passport /
    # national ID from another country.
    if out.get("id_type") not in domain.ID_TYPES:
        out["id_type"] = "emirates_id"
    if out["id_type"] == "emirates_id":
        out.pop("id_doc", None)
        out.pop("id_country", None)
    elif out.get("id_doc") not in domain.ID_DOCS:
        out["id_doc"] = "passport"
    checks = {"emirates_id": "lessor_eid", "email": "lessor_email", "phone": "lessor_phone", "name": "lessor_name"}
    errors = {}
    for k, fk in checks.items():
        if out.get(k):
            err = domain.validate_field(fk, out[k], out["id_type"])
            if err:
                errors[k] = err
    if errors:
        raise HTTPException(422, {"message": "Please fix the highlighted details.", "fields": errors})
    if kind == "person":
        out.pop("licence_no", None)
        out.pop("licensing_authority", None)
    return out


def _person_out(p: Person) -> dict:
    return {"id": p.id, "kind": p.kind, "data": p.data, "created_at": p.created_at, "updated_at": p.updated_at}


@router.get("/people")
def list_people(user: User = Depends(auth.current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(Person).where(Person.user_id == user.id)).all()
    return sorted((_person_out(p) for p in rows), key=lambda x: x["data"].get("name", "").lower())


@router.post("/people")
def create_person(body: PersonIn, user: User = Depends(auth.current_user), db: Session = Depends(get_db)):
    p = Person(user_id=user.id, kind=body.kind, data=_clean_person(body.kind, body.data))
    db.add(p)
    db.commit()
    return _person_out(p)


@router.put("/people/{pid}")
def update_person(pid: str, body: PersonIn, user: User = Depends(auth.current_user), db: Session = Depends(get_db)):
    p = _own(db, Person, pid, user)
    p.kind = body.kind
    p.data = _clean_person(body.kind, body.data)
    db.commit()
    return _person_out(p)


@router.delete("/people/{pid}")
def delete_person(pid: str, user: User = Depends(auth.current_user), db: Session = Depends(get_db)):
    db.delete(_own(db, Person, pid, user))
    db.commit()
    return {"ok": True}


# --- properties --------------------------------------------------------------------

class PropertyIn(BaseModel):
    data: dict
    confirm_duplicate: bool = False


def _clean_property(data: dict) -> dict:
    fields = {}
    errors = {}
    for k in domain.PROPERTY_PROFILE_FIELDS:
        v = (data.get("fields") or {}).get(k)
        if v in (None, ""):
            continue
        v = str(v).strip()[:200]
        err = domain.validate_field(k, v)
        if err:
            errors[k] = err
        fields[k] = v
    if errors:
        raise HTTPException(422, {"message": "Please fix the highlighted details.", "fields": errors})
    label = str(data.get("label") or "").strip()[:120]
    if not label:
        label = " ".join(x for x in [fields.get("property_no", ""), fields.get("building_name", "")] if x).strip()
    if not label:
        raise HTTPException(422, "Give the property a name, or enter its building and property number.")
    furnishing = data.get("furnishing") if data.get("furnishing") in domain.FURNISHING else "unknown"

    def rows(items, keys):
        out = []
        for it in (items or [])[:300]:
            if not isinstance(it, dict):
                continue
            row = {k: str(it.get(k) or "").strip()[:300] for k in keys}
            if any(row.values()):
                out.append(row)
        return out

    return {
        "label": label,
        "fields": fields,
        "furnishing": furnishing,
        "utilities": rows(data.get("utilities"), ("service", "provider", "responsible")),
        "keys": rows(data.get("keys"), ("item", "qty")),
        "inventory": rows(data.get("inventory"), ("item", "qty", "condition")),
        "handover_notes": str(data.get("handover_notes") or "")[:4000],
    }


def _norm(s) -> str:
    return " ".join(str(s or "").lower().split())


def _duplicates(db: Session, user: User, data: dict, exclude: str | None) -> list[dict]:
    """Profiles that look like the same unit but have different identifiers."""
    out = []
    f = data["fields"]
    for other in db.scalars(select(Property).where(Property.user_id == user.id)).all():
        if other.id == exclude:
            continue
        of = other.data.get("fields", {})
        same_unit = f.get("building_name") and f.get("property_no") and \
            _norm(of.get("building_name")) == _norm(f.get("building_name")) and \
            _norm(of.get("property_no")) == _norm(f.get("property_no"))
        same_id = any(f.get(k) and of.get(k) == f.get(k) for k in ("dewa_premises_no", "makani_no"))
        if not (same_unit or same_id):
            continue
        diffs = [{"field": k, "label": domain.FIELD_BY_KEY[k].label, "existing": of.get(k), "new": f.get(k)}
                 for k in domain.PROPERTY_IDENTIFIERS if (of.get(k) or "") != (f.get(k) or "")]
        out.append({"id": other.id, "label": other.data.get("label"), "differences": diffs})
    return out


def _property_out(p: Property) -> dict:
    return {"id": p.id, "data": p.data, "created_at": p.created_at, "updated_at": p.updated_at}


@router.get("/properties")
def list_properties(user: User = Depends(auth.current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(Property).where(Property.user_id == user.id)).all()
    return sorted((_property_out(p) for p in rows), key=lambda x: x["data"].get("label", "").lower())


@router.post("/properties")
def create_property(body: PropertyIn, user: User = Depends(auth.current_user), db: Session = Depends(get_db)):
    data = _clean_property(body.data)
    dups = _duplicates(db, user, data, None)
    if dups and not body.confirm_duplicate:
        raise HTTPException(409, {"message": "A saved property looks like the same unit. Check the details.",
                                  "duplicates": dups})
    p = Property(user_id=user.id, data=data)
    db.add(p)
    db.commit()
    return _property_out(p)


@router.put("/properties/{pid}")
def update_property(pid: str, body: PropertyIn, user: User = Depends(auth.current_user),
                    db: Session = Depends(get_db)):
    p = _own(db, Property, pid, user)
    data = _clean_property(body.data)
    dups = _duplicates(db, user, data, p.id)
    if dups and not body.confirm_duplicate:
        raise HTTPException(409, {"message": "Another saved property looks like the same unit.", "duplicates": dups})
    p.data = data
    db.commit()
    return _property_out(p)


@router.delete("/properties/{pid}")
def delete_property(pid: str, user: User = Depends(auth.current_user), db: Session = Depends(get_db)):
    db.delete(_own(db, Property, pid, user))
    db.commit()
    return {"ok": True}


# --- clause library & saved wording ------------------------------------------------

class SavedClauseIn(BaseModel):
    title: str = Field(max_length=200)
    text: str = Field(max_length=20000)
    sensitive: bool = False


@router.get("/clause-library")
def clause_library(_user: User = Depends(auth.current_user)):
    return {"clauses": library_public(), "groups": GROUPS,
            "packs": {k: {"label": v["label"], "inventory": v["inventory"], "clauses": v["clauses"]}
                      for k, v in PACKS.items()}}


# --- "my standard" additional terms ------------------------------------------------

def _settings_row(db: Session, user: User) -> UserSettings:
    row = db.get(UserSettings, user.id)
    if row is None:
        row = UserSettings(user_id=user.id, data=dict(DEFAULT_SETTINGS))
        db.add(row)
    return row


def get_addendum_standard(db: Session, user: User) -> dict | None:
    row = db.get(UserSettings, user.id)
    return (row.data or {}).get("addendum_standard") if row else None


class StandardIn(BaseModel):
    clauses: list[dict]
    inventory: bool = False


@router.get("/addendum-standard")
def read_standard(user: User = Depends(auth.current_user), db: Session = Depends(get_db)):
    return {"standard": get_addendum_standard(db, user)}


@router.put("/addendum-standard")
def save_standard(body: StandardIn, user: User = Depends(auth.current_user), db: Session = Depends(get_db)):
    try:
        clauses = sanitize_clauses(body.clauses[:200])
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if not any(c["included"] for c in clauses):
        raise HTTPException(422, "Tick at least one clause before saving it as your standard.")
    row = _settings_row(db, user)
    row.data = {**(row.data or {}), "addendum_standard": {
        "clauses": standard_from_clauses(clauses), "inventory": body.inventory,
        "saved_at": utcnow().isoformat(timespec="seconds")}}
    db.commit()
    return {"standard": row.data["addendum_standard"]}


@router.delete("/addendum-standard")
def delete_standard(user: User = Depends(auth.current_user), db: Session = Depends(get_db)):
    row = db.get(UserSettings, user.id)
    if row and "addendum_standard" in (row.data or {}):
        row.data = {k: v for k, v in row.data.items() if k != "addendum_standard"}
        db.commit()
    return {"standard": None}


# --- the Quick contract's standard addendum wording -----------------------------------

def get_quick_wording(db: Session, user: User) -> dict:
    row = db.get(UserSettings, user.id)
    w = (row.data or {}).get("quick_wording") if row else None
    return copy.deepcopy(w) if w else std.default_wording()


def _wording_out(w: dict) -> dict:
    return {"wording": w, "default": std.default_wording(), "is_default": w == std.default_wording(),
            "hash": domain.h(w), "placeholders": std.PLACEHOLDERS, "items": std.ITEMS,
            "warnings": std.wording_warnings(w)}


class WordingIn(BaseModel):
    wording: dict


@router.get("/standard-addendum")
def read_quick_wording(user: User = Depends(auth.current_user), db: Session = Depends(get_db)):
    return _wording_out(get_quick_wording(db, user))


@router.put("/standard-addendum")
def save_quick_wording(body: WordingIn, user: User = Depends(auth.current_user), db: Session = Depends(get_db)):
    w = std.sanitize_wording(body.wording)
    probs = std.wording_problems(w)
    if probs:
        raise HTTPException(422, " ".join(probs))
    row = _settings_row(db, user)
    data = {k: v for k, v in (row.data or {}).items() if k != "quick_wording"}
    if w != std.default_wording():
        data["quick_wording"] = w
    row.data = data
    db.commit()
    return _wording_out(w)


@router.post("/standard-addendum/reset")
def reset_quick_wording(user: User = Depends(auth.current_user), db: Session = Depends(get_db)):
    row = db.get(UserSettings, user.id)
    if row and "quick_wording" in (row.data or {}):
        row.data = {k: v for k, v in row.data.items() if k != "quick_wording"}
        db.commit()
    return _wording_out(std.default_wording())


def _clause_out(c: SavedClause) -> dict:
    return {"id": c.id, "title": c.title, "text": c.text, "sensitive": c.sensitive, "updated_at": c.updated_at}


@router.get("/saved-clauses")
def list_saved(user: User = Depends(auth.current_user), db: Session = Depends(get_db)):
    return [_clause_out(c) for c in db.scalars(select(SavedClause).where(SavedClause.user_id == user.id)
                                                  .order_by(SavedClause.title)).all()]


@router.post("/saved-clauses")
def create_saved(body: SavedClauseIn, user: User = Depends(auth.current_user), db: Session = Depends(get_db)):
    if not body.text.strip():
        raise HTTPException(422, "The clause text is empty.")
    c = SavedClause(user_id=user.id, title=body.title.strip() or "Saved clause", text=body.text, sensitive=body.sensitive)
    db.add(c)
    db.commit()
    return _clause_out(c)


@router.put("/saved-clauses/{cid}")
def update_saved(cid: str, body: SavedClauseIn, user: User = Depends(auth.current_user),
                 db: Session = Depends(get_db)):
    c = _own(db, SavedClause, cid, user)
    c.title, c.text, c.sensitive = body.title.strip() or "Saved clause", body.text, body.sensitive
    db.commit()
    return _clause_out(c)


@router.delete("/saved-clauses/{cid}")
def delete_saved(cid: str, user: User = Depends(auth.current_user), db: Session = Depends(get_db)):
    db.delete(_own(db, SavedClause, cid, user))
    db.commit()
    return {"ok": True}


# --- settings ----------------------------------------------------------------------

def get_user_settings(db: Session, user: User) -> dict:
    row = db.get(UserSettings, user.id)
    out = dict(DEFAULT_SETTINGS)
    if row:
        out.update({k: v for k, v in row.data.items() if k in DEFAULT_SETTINGS})
    return out


@router.get("/settings")
def read_settings(user: User = Depends(auth.current_user), db: Session = Depends(get_db)):
    return get_user_settings(db, user)


@router.put("/settings")
def write_settings(body: dict, user: User = Depends(auth.current_user), db: Session = Depends(get_db)):
    cur = get_user_settings(db, user)
    if body.get("contract_date_default") in ("blank", "today"):
        cur["contract_date_default"] = body["contract_date_default"]
    if body.get("page3_mode_default") in ("note", "lines", "blank"):
        cur["page3_mode_default"] = body["page3_mode_default"]
    if body.get("ocr_engine") in ("auto", "tesseract", "paddle"):
        cur["ocr_engine"] = body["ocr_engine"]
    if body.get("ocr_language") in ("en", "ar_en"):
        cur["ocr_language"] = body["ocr_language"]
    cur["keep_uploads"] = False
    row = db.get(UserSettings, user.id)
    if row is None:
        db.add(UserSettings(user_id=user.id, data=cur))
    else:
        row.data = {**(row.data or {}), **cur}  # keeps the saved standard additional terms
    db.commit()
    return cur


# --- backup / export / delete -----------------------------------------------------------

def _iso(dt):
    return dt.isoformat() if dt else None


@router.get("/account/export")
def export_account(user: User = Depends(auth.current_user), db: Session = Depends(get_db)):
    payload = {
        "format": "golden-era-contracts-backup",
        "version": 1,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "account_email": user.email,
        "settings": get_user_settings(db, user),
        "people": [{"id": p.id, "kind": p.kind, "data": p.data, "created_at": _iso(p.created_at),
                    "updated_at": _iso(p.updated_at)}
                   for p in db.scalars(select(Person).where(Person.user_id == user.id))],
        "properties": [{"id": p.id, "data": p.data, "created_at": _iso(p.created_at), "updated_at": _iso(p.updated_at)}
                       for p in db.scalars(select(Property).where(Property.user_id == user.id))],
        "drafts": [{"id": d.id, "doc_type": d.doc_type, "title": d.title, "schema_version": d.schema_version,
                    "data": d.data, "created_at": _iso(d.created_at), "updated_at": _iso(d.updated_at)}
                   for d in db.scalars(select(Draft).where(Draft.user_id == user.id))],
        "saved_clauses": [{"id": c.id, "title": c.title, "text": c.text, "sensitive": c.sensitive}
                          for c in db.scalars(select(SavedClause).where(SavedClause.user_id == user.id))],
        "kept_contracts": [{"id": k.id, "kind": k.kind, "title": k.title, "data": k.data,
                            "created_at": _iso(k.created_at), "updated_at": _iso(k.updated_at)}
                           for k in db.scalars(select(KeptContract).where(KeptContract.user_id == user.id))],
        "files_not_included": ("Uploaded originals, renewed and created contract PDFs are not in this file. "
                               "The encrypted backup (python -m app.cli backup) includes them."),
    }
    body = json.dumps(payload, indent=1, default=str)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
    return Response(body, media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="golden-era-contracts-backup-{stamp}.json"',
                             "Cache-Control": "no-store"})


@router.post("/account/import")
def import_account(body: dict, user: User = Depends(auth.current_user), db: Session = Depends(get_db)):
    """Restore a backup by adding its items (new ids; nothing existing is overwritten)."""
    if body.get("format") != "golden-era-contracts-backup":
        raise HTTPException(422, "This isn't a Golden Era contracts backup file.")
    counts = {"people": 0, "properties": 0, "drafts": 0, "saved_clauses": 0}
    for p in body.get("people", [])[:2000]:
        try:
            db.add(Person(user_id=user.id, kind=p["kind"] if p.get("kind") in ("person", "company") else "person",
                          data=_clean_person(p.get("kind", "person"), p.get("data", {}))))
            counts["people"] += 1
        except HTTPException:
            continue
    for p in body.get("properties", [])[:2000]:
        try:
            db.add(Property(user_id=user.id, data=_clean_property(p.get("data", {}))))
            counts["properties"] += 1
        except HTTPException:
            continue
    for d in body.get("drafts", [])[:2000]:
        if d.get("doc_type", "tenancy") != "tenancy":
            continue
        try:
            base = domain.empty_draft()
            data = domain.sanitize_incoming(base, d.get("data") or {})
            data["confirm"] = {}
            data.pop("signoff", None)  # sign-offs are never restored: review and confirm again after restore
        except Exception:
            continue
        db.add(Draft(user_id=user.id, doc_type="tenancy", title=str(d.get("title") or "Restored draft")[:200],
                     data=data))
        counts["drafts"] += 1
    for c in body.get("saved_clauses", [])[:2000]:
        if str(c.get("text") or "").strip():
            db.add(SavedClause(user_id=user.id, title=str(c.get("title") or "Saved clause")[:200],
                               text=str(c["text"])[:8000], sensitive=bool(c.get("sensitive"))))
            counts["saved_clauses"] += 1
    db.commit()
    return {"restored": counts}


class DeleteAll(BaseModel):
    password: str = Field(max_length=200)
    delete_account: bool = False


@router.post("/account/delete")
def delete_everything(body: DeleteAll, response: Response, user: User = Depends(auth.current_user),
                      db: Session = Depends(get_db)):
    if not auth.verify_password(body.password, user.password_hash):
        raise HTTPException(401, "Your password is wrong.")
    for model in (Draft, Person, Property, SavedClause):
        db.execute(delete(model).where(model.user_id == user.id))
    db.execute(delete(UserSettings).where(UserSettings.user_id == user.id))
    if body.delete_account:
        db.execute(delete(AuthSession).where(AuthSession.user_id == user.id))
        db.delete(user)
        auth.clear_cookies(response)
    db.commit()
    return {"ok": True, "account_deleted": body.delete_account}


def person_snapshot(p: Person) -> dict:
    return copy.deepcopy({"kind": p.kind, **p.data})
