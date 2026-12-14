"""Short-term holding of an uploaded original while the user edits, reads and retries it.

* Files live in the app's private temp folder (0700) under random names, written 0600.
* Each held file belongs to one user and one draft; anyone else gets "not found".
* Held files are deleted when the user is done with the document, and anything older
  than HOLD_MINUTES is deleted automatically (checked on every use and at start-up).
* Nothing here is logged and nothing is kept unless a future "keep" option is chosen.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import time
from pathlib import Path

from .. import config

HOLD_MINUTES = 30
_ID = re.compile(r"^[A-Za-z0-9_-]{16,40}$")


def _dir() -> Path:
    return config.settings.tmp_dir


def _paths(hid: str) -> tuple[Path, Path]:
    return _dir() / f"hold-{hid}.bin", _dir() / f"hold-{hid}.json"


def _write(path: Path, data: bytes) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)


def sweep(max_age_s: float | None = None) -> int:
    """Delete held files older than the limit (all of them with max_age_s=0)."""
    limit = HOLD_MINUTES * 60 if max_age_s is None else max_age_s
    now = time.time()
    n = 0
    for p in _dir().glob("hold-*"):
        try:
            if now - p.stat().st_mtime >= limit:
                p.unlink()
                n += 1
        except OSError:
            pass
    return n


def put(content: bytes, *, user_id: str, draft_id: str, kind: str, name: str) -> str:
    sweep()
    hid = secrets.token_urlsafe(18)
    data_p, meta_p = _paths(hid)
    _write(data_p, content)
    _write(meta_p, json.dumps({"user": user_id, "draft": draft_id, "kind": kind, "name": name,
                               "at": time.time()}).encode())
    return hid


def get(hid: str, *, user_id: str, draft_id: str) -> tuple[bytes, dict] | None:
    sweep()
    if not _ID.match(hid or ""):
        return None
    data_p, meta_p = _paths(hid)
    try:
        meta = json.loads(meta_p.read_bytes())
        if meta.get("user") != user_id or meta.get("draft") != draft_id:
            return None
        content = data_p.read_bytes()
    except (OSError, ValueError):
        return None
    now = time.time()
    for p in (data_p, meta_p):  # still in use: keep it another HOLD_MINUTES
        try:
            os.utime(p, (now, now))
        except OSError:
            pass
    return content, meta


def drop(hid: str, *, user_id: str, draft_id: str) -> bool:
    if get(hid, user_id=user_id, draft_id=draft_id) is None:
        return False
    for p in _paths(hid):
        try:
            p.unlink()
        except OSError:
            pass
    return True
