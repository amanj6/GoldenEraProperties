"""FastAPI application: API, security middleware and the built web UI."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import config
from .db import migrate
from .ocr import hold
from .routers import auth_routes, contracts, drafts, library, scans

log = logging.getLogger("contracts")
STATIC_DIR = Path(config.BASE_DIR).parent.parent / "frontend" / "dist"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    problems = config.settings.production_problems() if config.settings.is_production else []
    if problems:
        for p in problems:
            log.error("Production configuration problem: %s", p)
        raise RuntimeError("Refusing to start in production: " + " | ".join(problems))
    from .db import sqlite_integrity_problem

    bad = sqlite_integrity_problem()
    if bad:
        log.error("Database integrity check failed: %s", bad)
        raise RuntimeError("Refusing to start: the database file failed its integrity check. Restore the latest "
                           "backup into a new folder (docs/MOVING_HOSTS.md); don't keep writing to this file.")
    migrate()
    # Leftover temp uploads (e.g. after a crash) are removed at start-up.
    tmp = config.settings.tmp_dir
    for f in [*tmp.glob("up-*"), *tmp.glob("tess_*"), *tmp.glob("pp-*")]:
        try:
            f.unlink()
        except OSError:
            pass
    hold.sweep(0)  # originals held for editing/retry never outlive a restart
    yield
    from .ocr import paddle_client

    paddle_client.stop()


app = FastAPI(title="Golden Era tenancy contracts", lifespan=lifespan, docs_url=None, redoc_url=None,
              openapi_url=None)

CSP = ("default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; script-src 'self'; "
       "connect-src 'self'; frame-src 'self' blob:; object-src 'self' blob:; frame-ancestors 'none'; "
       "base-uri 'none'; form-action 'self'")


@app.middleware("http")
async def security(request: Request, call_next):
    path = request.url.path
    if path.startswith("/api/") and request.method not in ("GET", "HEAD", "OPTIONS"):
        ctype = request.headers.get("content-type", "").split(";")[0].strip().lower()
        # Cross-site forms can only send form/text bodies; JSON or multipart (and DELETE, which
        # carries no body) still need the session's CSRF token on top of this check.
        if request.method != "DELETE" and ctype not in ("application/json", "multipart/form-data"):
            return JSONResponse({"detail": "Unsupported request."}, status_code=415)
        origin = request.headers.get("origin")
        if origin:
            allowed = {_origin(config.settings.public_url), f"{request.url.scheme}://{request.headers.get('host', '')}"}
            if config.settings.trust_proxy:
                proto = request.headers.get("x-forwarded-proto", request.url.scheme)
                allowed.add(f"{proto}://{request.headers.get('x-forwarded-host', request.headers.get('host', ''))}")
            if origin not in allowed:
                return JSONResponse({"detail": "Request from another site was refused."}, status_code=403)
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Permissions-Policy", "camera=(self), microphone=(), geolocation=()")
    response.headers.setdefault("Content-Security-Policy", CSP)
    if config.settings.secure_cookies:
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
    if path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")
    return response


def _origin(url: str) -> str:
    u = urlparse(url)
    return f"{u.scheme}://{u.netloc}"


app.include_router(auth_routes.router)
app.include_router(library.router)
app.include_router(drafts.router)
app.include_router(scans.router)
app.include_router(contracts.router)


@app.get("/api/health")
def health():
    return {"ok": True}


if (STATIC_DIR / "assets").exists():
    app.mount("/assets", StaticFiles(directory=STATIC_DIR / "assets"), name="assets")


@app.get("/{full_path:path}", include_in_schema=False)
def spa(full_path: str):
    if full_path.startswith("api/"):
        return JSONResponse({"detail": "Not found."}, status_code=404)
    candidate = (STATIC_DIR / full_path).resolve()
    if full_path and candidate.is_file() and STATIC_DIR.resolve() in candidate.parents:
        return FileResponse(candidate)
    index = STATIC_DIR / "index.html"
    if index.exists():
        return FileResponse(index, headers={"Cache-Control": "no-cache"})
    return JSONResponse({"detail": "The web interface hasn't been built. Run `npm run build` in frontend/."},
                        status_code=503)
