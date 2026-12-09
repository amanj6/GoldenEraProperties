"""Files the phone keeps so the app works while the laptop is off.

* ``bundle.zip``: this app's Python code, fonts, the default logo, the Dubai landmark
  photos and the small pure-Python helpers it needs (taken from this computer's
  install, so they match). Built once per start of the app.
* the Pyodide runtime (free Python for browsers) lives in static/phone/pyodide.
* ``version``: changes whenever any of these change, so the phone fetches updates.
"""
from __future__ import annotations

import hashlib
import importlib.util
import io
import zipfile
from functools import lru_cache
from pathlib import Path

from . import config

# Pure-Python helpers that Pyodide does not ship. Copied from the laptop's own install.
EXTRA_PACKAGES = ["python_multipart", "multipart", "qrcode", "defusedxml"]
# Packages Pyodide ships (loaded from static/phone/pyodide).
PYODIDE_PACKAGES = ["pillow", "fastapi", "pydantic", "starlette", "anyio", "httpx"]
PYODIDE_DIR = config.STATIC_DIR / "phone" / "pyodide"

_FIXED = 0x0  # fixed zip timestamps keep the bundle identical between starts


def _add_tree(z: zipfile.ZipFile, folder: Path, arc_prefix: str, suffixes: set[str] | None = None) -> None:
    for f in sorted(folder.rglob("*")):
        if not f.is_file() or "__pycache__" in f.parts or f.name.startswith("."):
            continue
        if suffixes and f.suffix.lower() not in suffixes:
            continue
        info = zipfile.ZipInfo(arc_prefix + f.relative_to(folder).as_posix(), date_time=(2020, 1, 1, 0, 0, 0))
        info.compress_type = zipfile.ZIP_STORED if f.suffix.lower() in {".jpg", ".png"} else zipfile.ZIP_DEFLATED
        z.writestr(info, f.read_bytes())


@lru_cache(maxsize=1)
def bundle() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        _add_tree(z, config.APP_ROOT / "app", "app/", {".py"})
        _add_tree(z, config.FONT_DIR, "static/fonts/", {".ttf"})
        _add_tree(z, config.STATIC_DIR / "defaults", "static/defaults/")
        _add_tree(z, config.APP_ROOT / "photos" / "landmarks", "photos/landmarks/", {".jpg", ".json"})
        for name in EXTRA_PACKAGES:
            spec = importlib.util.find_spec(name)
            if spec and spec.submodule_search_locations:
                _add_tree(z, Path(list(spec.submodule_search_locations)[0]), f"site/{name}/", {".py"})
            elif spec and spec.origin:
                z.write(spec.origin, f"site/{Path(spec.origin).name}")
    return buf.getvalue()


def offline_urls() -> list[str]:
    """Everything the phone stores for away mode (besides the data itself)."""
    s = config.STATIC_DIR
    urls = ["/", "/static/app.js", "/static/app.css", "/static/manifest.webmanifest", "/static/phone/away.js",
            "/static/phone/engine-worker.mjs", "/phone/bundle.zip"]
    urls += [f"/static/img/{f.name}" for f in sorted((s / "img").iterdir()) if f.is_file()]
    urls += [f"/static/phone/pyodide/{f.name}" for f in sorted(PYODIDE_DIR.iterdir())
             if f.is_file() and not f.name.startswith(".")]
    return urls


@lru_cache(maxsize=1)
def version() -> str:
    h = hashlib.sha256(bundle())
    s = config.STATIC_DIR
    for f in ["index.html", "app.js", "app.css", "manifest.webmanifest", "phone/away.js", "phone/engine-worker.mjs",
              "phone/sw.js"]:
        p = s / f
        h.update(f.encode() + (p.read_bytes() if p.exists() else b""))
    for f in sorted(PYODIDE_DIR.iterdir()):
        h.update(f"{f.name}:{f.stat().st_size}".encode())
    return h.hexdigest()[:16]


def service_worker() -> str:
    """The service worker script with this version and file list filled in."""
    import json
    src = (config.STATIC_DIR / "phone" / "sw.js").read_text("utf-8")
    return (src.replace("__VERSION__", version())
               .replace("__FILES__", json.dumps(offline_urls())))
