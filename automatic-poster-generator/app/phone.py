"""The phone's offline engine: this same app, running inside the phone's browser
(through Pyodide, a free copy of Python for browsers) while the laptop is off.

The browser side (static/phone/engine-worker.mjs) sets these before importing:
    GEP_PHONE=1, GEP_DATA_DIR=/data/work, GEP_MY_PHOTOS_DIR=/data/work/my-photos
and keeps /data in the phone's storage. Every request the app makes is answered
here by the normal FastAPI app, so the posters are drawn by exactly the same code.

The functions at the bottom are used by the sync with the laptop (see app/sync.py).
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path


def _no_threads() -> None:
    """Browsers give Python no threads: run 'background thread' work directly."""
    import anyio.to_thread

    async def run_sync(func, *args, abandon_on_cancel=False, cancellable=None, limiter=None):
        return func(*args)

    anyio.to_thread.run_sync = run_sync


if sys.platform == "emscripten":  # only inside the phone's browser
    _no_threads()

from . import config, db, sync  # noqa: E402
from .main import app  # noqa: E402

BASE_DIR = Path(os.environ.get("GEP_BASE_DIR") or (config.DATA_DIR.parent / "base"))


def _base_db() -> Path:
    return BASE_DIR / "golden_era.db"


def _work_db() -> Path:
    return config.DATA_DIR / "golden_era.db"


async def handle(method: str, url: str, headers: list, body: bytes | None) -> dict:
    """Answer one request from the app like the laptop would."""
    import httpx
    transport = httpx.ASGITransport(app=app, client=("phone", 0))
    async with httpx.AsyncClient(transport=transport, base_url="http://phone") as c:
        r = await c.request(method, url, headers=[(k, v) for k, v in headers
                                                  if k.lower() not in ("host", "content-length", "cookie")],
                            content=body or None)
        return {"status": r.status_code, "headers": list(r.headers.multi_items()), "body": r.content}


async def handle_js(method: str, url: str, headers_json: str, body) -> dict:
    """Same as handle(), called from the browser worker (headers as JSON, body as a JS array)."""
    data = body.to_bytes() if body is not None and hasattr(body, "to_bytes") else body
    r = await handle(method, url, json.loads(headers_json), data)
    return _for_js(r)


def _for_js(r: dict) -> dict:
    """Plain values the browser can use directly (bytes become a Uint8Array)."""
    try:
        from pyodide.ffi import to_js
        from js import Uint8Array
    except ImportError:  # normal Python (tests)
        return r
    out = dict(r)
    if isinstance(out.get("body"), (bytes, bytearray)):  # a copy the browser owns
        out["body"] = Uint8Array.new(to_js(memoryview(out["body"])))
    return out


def ready() -> bool:
    """True once the phone has a copy of the laptop's data."""
    return _base_db().exists() and _work_db().exists()


def have_files() -> str:
    return json.dumps(sync.list_files())


def _base_files() -> dict:
    f = BASE_DIR / "files.json"
    return json.loads(f.read_text()) if f.exists() else {}


def pending() -> dict:
    """What would be sent to the laptop: counts for the banner."""
    if not ready():
        return {"ready": False, "rows": 0, "files": 0, "posts": 0}
    db.reset_connection()  # make sure everything is written before reading the files
    items = sync.diff(_base_db(), _work_db())
    base_files = _base_files()
    new_files = [r for r, s in sync.list_files().items() if base_files.get(r) != s]
    return {"ready": True, "rows": len(items), "files": len(new_files),
            "things": sum(1 for i in items if i["table"] not in sync.BOOKKEEPING),
            "posts": sum(1 for i in items if i["table"] == "posts")}


def push_body() -> dict | None:
    """The changes for the laptop, as a ready-to-send form (None when nothing changed)."""
    if not ready():
        return None
    db.reset_connection()
    items = sync.diff(_base_db(), _work_db())
    base_files = _base_files()
    new_files = [r for r, s in sync.list_files().items() if base_files.get(r) != s]
    if not items and not new_files:
        return None
    # Same changes -> same id, so a retry after a lost answer is applied only once.
    import hashlib
    sizes = {r: sync.file_root(r).stat().st_size for r in new_files}
    push_id = hashlib.sha256(json.dumps([items, sizes], sort_keys=True, default=str).encode()).hexdigest()[:40]
    import httpx
    files = [("changes", ("changes.json", json.dumps({"push_id": push_id, "items": items}).encode(), "application/json"))]
    for rel in new_files:
        files.append(("file", (rel, sync.file_root(rel).read_bytes(), "application/octet-stream")))
    req = httpx.Request("POST", "http://laptop/api/sync/push", files=files)
    return {"content_type": req.headers["content-type"], "body": req.read(), "rows": len(items), "files": len(new_files)}


def push_body_js():
    b = push_body()
    return _for_js(b) if b else None


def take_snapshot_js(data) -> dict:
    return take_snapshot(data.to_bytes() if hasattr(data, "to_bytes") else data)


def take_snapshot(data: bytes) -> dict:
    """Replace the phone's copy with the laptop's (only after the phone's changes were sent)."""
    result = sync.read_snapshot(bytes(data), config.DATA_DIR, BASE_DIR)
    db.reset_connection()
    config.ensure_dirs()
    return result
