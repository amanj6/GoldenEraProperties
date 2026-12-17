"""Uploaded old contracts, kept unchanged, and their renewals made on a copy.

POST   /api/contracts/upload            PDF or photos -> an "uploaded" record (files kept as they are)
GET    /api/contracts                   uploaded records and renewals (no file contents)
GET    /api/contracts/{id}              one record
DELETE /api/contracts/{id}              the record and its own files (linked renewals keep theirs)
GET    /api/contracts/{id}/files/{name} a kept file or page picture (owner only, not cached)
POST   /api/contracts/{id}/renew        start a renewal of an uploaded record
PUT    /api/contracts/{id}              save new values and decisions of a renewal, remake the preview
POST   /api/contracts/{id}/confirm      confirm the preview exactly as shown; it becomes the contract
"""
from __future__ import annotations

import hashlib
from datetime import date

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import auth, config, contract_files
from .. import doc_renewal as dr
from ..db import KeptContract, User, get_db, utcnow
from ..ocr.extract import UploadRejected, prepare_upload, safe_display_name
from .library import _own

router = APIRouter(prefix="/api/contracts", tags=["contracts"])

_TYPES = {"pdf": "application/pdf", "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg"}


def _out(c: KeptContract, full: bool = True) -> dict:
    d = c.data or {}
    out = {"id": c.id, "kind": c.kind, "title": c.title, "revision": c.revision,
           "created_at": c.created_at, "updated_at": c.updated_at,
           "renewal_of": d.get("renewal_of"), "confirmed_at": (d.get("signoff") or {}).get("at")}
    if c.kind == "uploaded":
        out["status"] = d.get("status")
        out["pages"] = d.get("pages")
    if full:
        out["data"] = {k: v for k, v in d.items() if k != "report"}
        if c.kind == "renewal":
            out["summary"] = dr.summary(d.get("rows", {}), d.get("report") or {})
    return out


def _save(db: Session, c: KeptContract, data: dict) -> KeptContract:
    c.data = data
    c.revision += 1
    c.updated_at = utcnow()
    db.commit()
    return c


@router.get("")
def list_contracts(user: User = Depends(auth.current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(KeptContract).where(KeptContract.user_id == user.id)
                      .order_by(KeptContract.updated_at.desc())).all()
    return [_out(c, full=False) for c in rows]


@router.get("/{cid}")
def get_contract(cid: str, user: User = Depends(auth.current_user), db: Session = Depends(get_db)):
    return _out(_own(db, KeptContract, cid, user))


@router.post("/upload")
async def upload(files: list[UploadFile] = File(...), user: User = Depends(auth.current_user),
                 db: Session = Depends(get_db)):
    """Keep an old contract exactly as uploaded: one PDF, or photos of its pages in order."""
    auth.rate_limit(f"contract-upload:{user.id}", 20, 3600)
    s = config.settings
    if not files or len(files) > s.max_contract_pages:
        raise HTTPException(422, f"Upload one PDF, or up to {s.max_contract_pages} photos of the pages.")
    limit = s.max_contract_mb * 1024 * 1024
    raw: list[tuple[str, bytes]] = []
    total = 0
    for f in files:
        content = await f.read(limit + 1)
        await f.close()
        total += len(content)
        if total > limit:
            raise HTTPException(413, f"These files are larger than {s.max_contract_mb} MB together. "
                                     "Nothing was kept. Try a smaller PDF or fewer photos.")
        raw.append((safe_display_name(f.filename or "document"), content))
    prepared = []
    for name, content in raw:
        try:
            kind, conv = prepare_upload(content, name)
        except UploadRejected as exc:
            raise HTTPException(422, f"{name}: {exc}") from exc
        prepared.append((name, kind, content, conv))
    if any(k == "pdf" for _n, k, _c, _v in prepared) and len(prepared) > 1:
        raise HTTPException(422, "Upload one PDF on its own, or photos of the pages (not both).")
    c = KeptContract(user_id=user.id, kind="uploaded", title="Uploaded contract", data={})
    db.add(c)
    db.flush()
    try:
        kept = []
        for i, (name, kind, content, _conv) in enumerate(prepared, 1):
            ext = {"pdf": "pdf", "jpeg": "jpg", "png": "png"}.get(kind, "img")
            meta = contract_files.save(c.id, f"original-{i}.{ext}", content)  # exactly as uploaded
            kept.append({**meta, "display_name": name})
        if prepared[0][1] == "pdf":
            source = prepared[0][2]
        else:
            res, work = dr.run("compose", images=[conv for _n, _k, _c, conv in prepared])
            try:
                source = (work / "out.pdf").read_bytes()
            finally:
                dr.cleanup(work)
        info, work = dr.run("inspect", inp=source)
        dr.cleanup(work)
        src_meta = contract_files.save(c.id, "source.pdf", source)
        pages = dr.store_pages(c.id, source, "source")
    except dr.WorkerError as exc:
        db.rollback()
        contract_files.delete_all(c.id)
        raise HTTPException(422, str(exc)) from exc
    except Exception:
        db.rollback()
        contract_files.delete_all(c.id)
        raise
    scan = len(info.get("scan_pages", []))
    c.title = dr.title_from(info.get("about") or {}, prepared[0][0])
    c.data = {
        "files": kept, "source": src_meta, "page_images": pages, "pages": info["pages"],
        "form_pages": info.get("form_pages", []), "scan_pages": info.get("scan_pages", []),
        "values": info.get("values", {}),
        "status": "needs_checking" if scan or not info.get("values") else "ready",
    }
    db.commit()
    return _out(c)


@router.delete("/{cid}")
def delete_contract(cid: str, user: User = Depends(auth.current_user), db: Session = Depends(get_db)):
    c = _own(db, KeptContract, cid, user)
    db.delete(c)
    db.commit()
    contract_files.delete_all(cid)
    return {"ok": True}


@router.get("/{cid}/files/{name}")
def get_file(cid: str, name: str, user: User = Depends(auth.current_user), db: Session = Depends(get_db)):
    c = _own(db, KeptContract, cid, user)
    if name == "contract.pdf" and not (c.data.get("signoff") or {}).get("at"):
        raise HTTPException(404, "Not confirmed yet.")
    content = contract_files.read(c.id, name)
    if content is None:
        raise HTTPException(404, "Not found.")
    ext = name.rsplit(".", 1)[-1]
    headers = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
    if ext == "pdf":
        fname = f"{(c.title or 'contract').replace('/', '-').replace(chr(34), '')[:80]}"
        fname = fname + (" (renewal).pdf" if c.kind == "renewal" else ".pdf")
        safe = "".join(ch if ch.isascii() and (ch.isalnum() or ch in " ._()-·") else "_" for ch in fname)
        headers["Content-Disposition"] = f'attachment; filename="{safe}"'
        headers["X-Filename"] = safe
    return Response(content, media_type=_TYPES.get(ext, "application/octet-stream"), headers=headers)


# --- renewal ---------------------------------------------------------------------------------

def _remake(c: KeptContract, data: dict) -> dict:
    """Make the preview from the original's source PDF with the current values and decisions."""
    source = contract_files.read(data["renewal_of"], data.get("source_file", "source.pdf"))
    if source is None:
        raise HTTPException(409, "The original contract's file is no longer kept, so this renewal can't be remade.")
    try:
        rep, work = dr.run("renew", inp=source, changes=dr.changes(data["rows"]),
                           decisions=data.get("decisions") or {}, areas=data.get("areas") or {},
                           manual=data.get("manual") or [], blank=data.get("blank") or [])
        try:
            out = (work / "out.pdf").read_bytes()
        finally:
            dr.cleanup(work)
        meta = contract_files.save(c.id, "preview.pdf", out)
        data["preview"] = {**meta, "page_images": dr.store_pages(c.id, out, "preview")}
    except dr.WorkerError as exc:
        raise HTTPException(422, str(exc)) from exc
    data["report"] = rep
    data["signoff"] = {}
    contract_files.remove(c.id, "contract.pdf")
    return data


@router.post("/{cid}/renew")
def start_renewal(cid: str, user: User = Depends(auth.current_user), db: Session = Depends(get_db)):
    src = _own(db, KeptContract, cid, user)
    if src.kind == "renewal":
        # Next year's renewal starts from this year's confirmed contract.
        if not (src.data.get("signoff") or {}).get("at"):
            raise HTTPException(409, "Confirm this renewal first; then it can be renewed again.")
        values = {k: {"value": r["new"], "text": None, "page": r.get("page")}
                  for k, r in src.data["rows"].items() if r.get("new") is not None}
        source_file = "contract.pdf"
    else:
        values, source_file = src.data.get("values", {}), "source.pdf"
    data = {"renewal_of": src.id, "source_file": source_file, "original_title": src.title,
            "rows": dr.start_rows(values), "decisions": {}, "areas": {},
            "scan_pages": src.data.get("scan_pages", [])}
    title = src.title if src.kind == "renewal" else f"Renewal of {src.title}"
    c = KeptContract(user_id=user.id, kind="renewal", title=title[:200], data={})
    db.add(c)
    db.flush()
    try:
        c.data = _remake(c, data)
    except Exception:
        db.rollback()
        contract_files.delete_all(c.id)
        raise
    db.commit()
    return _out(c)


class Box(BaseModel):
    page: int = Field(ge=1, le=200)
    rect: tuple[float, float, float, float]
    key: str | None = None  # a value pointed to; none for an area to blank


class RenewIn(BaseModel):
    revision: int
    rows: dict[str, dict] = Field(default_factory=dict)  # key -> {"new": ..., "old": ... (only if not found)}
    decisions: dict[str, str] = Field(default_factory=dict)
    manual: list[Box] | None = None  # replaces the list when given
    blank: list[Box] | None = None


def _boxes(items: list[Box], pages: int, with_key: bool, rows: dict) -> list[dict]:
    if len(items) > 60:
        raise HTTPException(422, "Too many boxes.")
    out = []
    for b in items:
        x0, y0, x1, y1 = b.rect
        if b.page > pages or not (0 <= x0 < x1 <= 5000 and 0 <= y0 < y1 <= 5000) or (x1 - x0) < 3 or (y1 - y0) < 3:
            raise HTTPException(422, "That box isn't on the page. Draw it again.")
        if with_key and b.key not in rows:
            raise HTTPException(422, "Choose which value you are pointing to.")
        out.append({"page": b.page, "rect": [round(v, 2) for v in b.rect], **({"key": b.key} if with_key else {})})
    return out


@router.put("/{cid}")
def save_renewal(cid: str, body: RenewIn, user: User = Depends(auth.current_user), db: Session = Depends(get_db)):
    c = _own(db, KeptContract, cid, user)
    if c.kind != "renewal":
        raise HTTPException(409, "Only a renewal can be changed; the uploaded original is kept as it is.")
    if body.revision != c.revision:
        raise HTTPException(409, "This renewal was changed somewhere else. Reload it.")
    data = dict(c.data)
    rows = {k: dict(v) for k, v in data["rows"].items()}
    for k, v in body.rows.items():
        if k not in rows:
            raise HTTPException(422, "Unknown value.")
        try:
            if "new" in v:
                rows[k]["new"] = dr.parse_row_value(rows[k]["kind"], v["new"])
                rows[k]["src"] = None
            if "old" in v and (rows[k].get("old_text") is None or rows[k].get("old_ocr")):  # not read, or read by OCR
                rows[k]["old"] = dr.parse_row_value(rows[k]["kind"], v["old"])
                rows[k]["old_typed"] = rows[k]["old"] is not None
        except ValueError as exc:
            raise HTTPException(422, f"{rows[k]['label']}: {exc}") from exc
    if len(body.decisions) > 500 or any(x not in ("change", "keep") for x in body.decisions.values()):
        raise HTTPException(422, "Bad decision.")
    data["rows"] = rows
    data["decisions"] = {k: v for k, v in body.decisions.items() if len(k) < 120}
    pages = len((data.get("preview") or {}).get("page_images") or []) or 200
    if body.manual is not None:
        data["manual"] = _boxes(body.manual, pages, True, rows)
    if body.blank is not None:
        data["blank"] = _boxes(body.blank, pages, False, rows)
    data = _remake(c, data)
    return _out(_save(db, c, data))


class ConfirmIn(BaseModel):
    revision: int
    sha256: str


@router.post("/{cid}/confirm")
def confirm(cid: str, body: ConfirmIn, user: User = Depends(auth.current_user), db: Session = Depends(get_db)):
    """The confirmation covers the exact preview file shown; any later change needs it again."""
    c = _own(db, KeptContract, cid, user)
    if c.kind != "renewal":
        raise HTTPException(409, "Only a renewal is confirmed.")
    prev = c.data.get("preview") or {}
    content = contract_files.read(c.id, "preview.pdf")
    if body.revision != c.revision or not content or hashlib.sha256(content).hexdigest() != body.sha256 \
            or prev.get("sha256") != body.sha256:
        raise HTTPException(409, "The renewal changed after you looked at it. Check it again, then confirm.")
    meta = contract_files.save(c.id, "contract.pdf", content)
    data = dict(c.data)
    data["signoff"] = {"at": utcnow().isoformat(), "sha256": meta["sha256"], "date": date.today().isoformat()}
    return _out(_save(db, c, data))
