"""Add a document to a draft: hold the original, edit a photo (corners, rotation, gentle
enhancement), read it, and retry with the original or another language.

Flow used by the browser:
  POST   /api/drafts/{did}/scans                  upload one file; held for up to 30 minutes
  POST   /api/drafts/{did}/scans/{hid}/preview    the edited photo, for comparing with the original
  POST   /api/drafts/{did}/scans/{hid}/read       read it (edited or original) into suggestions
  DELETE /api/drafts/{did}/scans/{hid}            done with this document: delete the original now
"""
from __future__ import annotations

import base64

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy.orm import Session

from .. import auth, config
from ..db import Draft, User, get_db
from ..ocr import engines, hold, parsers, scan
from ..ocr.extract import UploadRejected, prepare_upload, safe_display_name
from .drafts import _out, add_read_results, read_document
from .library import _own, get_user_settings

router = APIRouter(prefix="/api/drafts", tags=["scans"])


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def _held(hid: str, user: User, d: Draft) -> tuple[bytes, dict]:
    got = hold.get(hid, user_id=user.id, draft_id=d.id)
    if got is None:
        raise HTTPException(410, "This document is no longer held (it's removed after 30 minutes). Add it again.")
    return got


@router.post("/{did}/scans")
async def add_scan(did: str, file: UploadFile = File(...), user: User = Depends(auth.current_user),
                   db: Session = Depends(get_db)):
    d = _own(db, Draft, did, user)
    auth.rate_limit(f"upload:{user.id}", 40, 3600)
    name = safe_display_name(file.filename or "document")
    content = await file.read(config.settings.max_upload_mb * 1024 * 1024 + 1)
    await file.close()
    try:
        kind, content = prepare_upload(content, name)
    except UploadRejected as exc:
        raise HTTPException(422, str(exc)) from exc
    out: dict = {"name": name, "kind": "pdf" if kind == "pdf" else "image"}
    if kind != "pdf":
        try:
            img = scan.load(content, config.settings.max_image_pixels)
        except scan.ScanError as exc:
            raise HTTPException(422, str(exc)) from exc
        corners, found = scan.suggest_corners(img)
        out.update({"preview": _b64(scan.jpeg(img)), "width": img.width, "height": img.height,
                    "corners": corners, "edges_found": found})
    out["hold_id"] = hold.put(content, user_id=user.id, draft_id=d.id, kind=out["kind"], name=name)
    return out


class Edit(BaseModel):
    corners: list[list[float]] = scan.FULL
    rotate: int = 0
    tilt: float = 0.0
    enhance: str = "off"  # off (default) | gentle


def _edited(content: bytes, edit: Edit):
    img = scan.load(content, config.settings.max_image_pixels)
    return scan.process(img, edit.corners, edit.rotate, edit.tilt, edit.enhance)


@router.post("/{did}/scans/{hid}/preview")
def preview_scan(did: str, hid: str, edit: Edit, user: User = Depends(auth.current_user),
                 db: Session = Depends(get_db)):
    d = _own(db, Draft, did, user)
    content, meta = _held(hid, user, d)
    if meta["kind"] != "image":
        raise HTTPException(422, "Only photos can be edited.")
    try:
        img = _edited(content, edit)
    except scan.ScanError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"preview": _b64(scan.jpeg(img)), "width": img.width, "height": img.height}


class ReadIn(BaseModel):
    doc_type: str
    role: str = ""
    language: str = "en"  # en | ar_en
    engine: str = ""  # Advanced: tesseract | paddle; empty = the saved setting
    edit: Edit | None = None  # None: read the original exactly as uploaded
    retry_of: str | None = None  # an earlier read of this same document, replaced by this one


@router.post("/{did}/scans/{hid}/read")
def read_scan(did: str, hid: str, body: ReadIn, user: User = Depends(auth.current_user),
              db: Session = Depends(get_db)):
    d = _own(db, Draft, did, user)
    auth.rate_limit(f"read:{user.id}", 120, 3600)
    if body.doc_type not in parsers.DOC_TYPES:
        raise HTTPException(422, "Choose what kind of document this is.")
    if body.doc_type in parsers.PARTY_DOCS and body.role not in parsers.ROLES:
        raise HTTPException(422, "Choose whose document this is (owner, lessor or tenant).")
    if body.language not in ("en", "ar_en"):
        raise HTTPException(422, "Choose English, or Arabic and English.")
    content, meta = _held(hid, user, d)
    settings = get_user_settings(db, user)
    engine, note = engines.choose(body.engine or settings.get("ocr_engine", "auto"))
    if engine is None:
        raise HTTPException(503, note)
    kind = "pdf" if meta["kind"] == "pdf" else "image"
    source_note = "original photo"
    if kind == "image" and body.edit is not None:
        try:
            content = scan.png(_edited(content, body.edit))
        except scan.ScanError as exc:
            raise HTTPException(422, str(exc)) from exc
        source_note = "edited photo" + (" (enhanced)" if body.edit.enhance == "gentle" else "")
    kind_for_reader = "pdf" if kind == "pdf" else "png" if body.edit is not None else "image"
    upload_id = parsers._sid()
    res, rec, sugg = read_document(content, kind_for_reader, meta["name"], body.doc_type, body.role, upload_id,
                                   lang=body.language, engine=engine, source_note=source_note)
    if note:
        res["engine_note"] = (res.get("engine_note", "") + " " + note).strip()
    if rec:
        add_read_results(db, d, [(rec, sugg)], replace_upload=body.retry_of)
    return {"result": res, "draft": _out(d)}


@router.delete("/{did}/scans/{hid}")
def drop_scan(did: str, hid: str, user: User = Depends(auth.current_user), db: Session = Depends(get_db)):
    d = _own(db, Draft, did, user)
    hold.drop(hid, user_id=user.id, draft_id=d.id)
    return {"ok": True}
