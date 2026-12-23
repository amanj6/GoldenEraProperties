"""FastAPI application: JSON API + the single-page web app."""
from __future__ import annotations

import base64
import io
import json
import mimetypes
import random
import shutil
import sqlite3
import tempfile
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path

from fastapi import Body, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import backup, auth, cleanup, company, config, creative, creative_box, db, deals, enquiries, listings, netinfo, permit_qr, permits, phone_assets, posts, storage, suggest, sync, today, trust
from .content import claims, offers
from .content import photos as photo_lib
from .content.carousels import CAROUSELS, TOPIC_CAROUSELS, find as find_carousel
from .content.library import CATEGORY_NAMES, TOPICS, counts
from .content.replies import DEFAULT_REPLIES
from .news import adapters as news_adapters
from .news import drafts
from .news import service as news
from .providers import images as ai
from .providers import secrets
from .render import backgrounds, developer, engine
from .render.palettes import PALETTES, signature as signature_palettes

VERSION = "1.0.0"
app = FastAPI(title="Golden Era Posters", version=VERSION, docs_url=None, redoc_url=None)

PUBLIC_PATHS = {"/api/status", "/api/pair"}

# Explicit types: some Windows computers report odd ones, and phones refuse
# JavaScript modules or WebAssembly served with the wrong type.
for _ext, _type in ((".js", "text/javascript"), (".mjs", "text/javascript"), (".wasm", "application/wasm"),
                    (".webmanifest", "application/manifest+json"), (".whl", "application/zip"),
                    (".zip", "application/zip"), (".json", "application/json")):
    mimetypes.add_type(_type, _ext)


@app.middleware("http")
async def guard(request: Request, call_next):
    path = request.url.path
    if not (auth.is_local(request) or auth.is_private_lan(request)):
        return JSONResponse({"detail": "This app only works on the home network."}, status_code=403)
    if path.startswith("/api/") and path not in PUBLIC_PATHS and not auth.allowed(request):
        return JSONResponse({"detail": "Please enter the PIN shown on the laptop.", "need_pin": True}, status_code=401)
    if path.startswith("/api/admin/") and not auth.is_local(request):
        return JSONResponse({"detail": "This setting can only be changed on the laptop itself."}, status_code=403)
    resp = await call_next(request)
    if path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store"
    return resp


def err(status: int, msg: str):
    raise HTTPException(status_code=status, detail=msg)


@app.on_event("startup")
def _startup():
    config.ensure_dirs()
    auth.get_pin()
    try:
        backup.auto_daily()
    except Exception as e:  # a failed automatic backup must never stop the app
        print("Automatic backup skipped:", type(e).__name__)


# ------------------------------------------------------------------ status

PUBLIC_SETTING_KEYS = ["company_name", "phone", "email", "website", "wordmark_1", "wordmark_2", "wordmark_3",
                       "onboarding_done", "news_fresh_days", "news_timeout_seconds", "audience_notes",
                       "customer_questions", "preferred_areas", "ai_daily_cap", "ai_max_per_action",
                       "ai_auto_generate", "export_format", "ranking_weights", "news_sources_enabled",
                       "use_bundled_logo", "logo_asset_id", "signature_palettes", "orn", "whatsapp",
                       "google_review_url", "show_whatsapp_qr"]


def public_settings() -> dict:
    s = db.get_settings()
    out = {k: s.get(k) for k in PUBLIC_SETTING_KEYS}
    out.setdefault("wordmark_1", "GOLDEN ERA")
    out["wordmark_1"] = s.get("wordmark_1", "GOLDEN ERA")
    out["wordmark_2"] = s.get("wordmark_2", "PROPERTIES LLC")
    out["wordmark_3"] = s.get("wordmark_3", "DUBAI")
    out["use_bundled_logo"] = s.get("use_bundled_logo", True)
    out["whatsapp_status"] = engine.whatsapp_status(s)
    out["whatsapp_confirmed"] = out["whatsapp_status"] == "confirmed"
    return out


@app.get("/api/status")
def status(request: Request):
    local = auth.is_local(request)
    data = {"version": VERSION, "is_laptop": local, "paired": auth.allowed(request), "away": config.PHONE_MODE}
    if auth.allowed(request):
        logo, uploaded = storage.get_logo()
        aspect = None
        if logo is not None:
            bbox = logo.getchannel("A").getbbox() or (0, 0, logo.width, logo.height)
            aspect = round((bbox[3] - bbox[1]) / max(1, bbox[2] - bbox[0]), 3)
        data.update({"settings": public_settings(), "logo": {"present": logo is not None, "uploaded": uploaded, "aspect": aspect},
                     "ai": ai.status(db.get_settings()), "designs": creative.on(), "permits": permits.on(), "legal_name": company.LEGAL_NAME})
    return data


@app.post("/api/pair")
def pair(request: Request, body: dict = Body(...)):
    if auth.is_local(request):
        return {"ok": True}
    try:
        tok = auth.try_pair(request, str(body.get("pin", "")))
    except PermissionError as e:
        err(429, str(e))
    if not tok:
        err(400, "That PIN is not right. Check the 6 numbers shown on the laptop (Settings → Connect phone).")
    resp = JSONResponse({"ok": True})
    resp.set_cookie(auth.COOKIE, tok, max_age=60 * 60 * 24 * 365, httponly=True, samesite="lax")
    return resp


@app.get("/api/meta")
def meta():
    return {
        "layouts": engine.LAYOUTS,
        "palettes": {k: {"name": v["name"], "bg": v["bg"], "gold": v["gold"], "ink": v["ink"]} for k, v in PALETTES.items()},
        "signature_palettes": signature_palettes(db.get_settings()),
        "backgrounds": backgrounds.GENERATORS, "categories": CATEGORY_NAMES, "topic_counts": counts(),
    }


# ---------------------------------------------------------------- settings

@app.put("/api/settings")
def put_settings(request: Request, body: dict = Body(...)):
    allowed_keys = {"company_name", "phone", "email", "website", "wordmark_1", "wordmark_2", "wordmark_3",
                    "onboarding_done", "audience_notes", "customer_questions", "preferred_areas", "export_format",
                    "signature_palettes", "orn", "whatsapp", "google_review_url", "show_whatsapp_qr"}
    admin_keys = {"news_fresh_days", "news_timeout_seconds", "ai_daily_cap", "ai_max_per_action", "ai_auto_generate",
                  "ranking_weights", "news_sources_enabled", "use_bundled_logo",
                  "openai_enabled"}   # 1A: laptop-only switch for NEW OpenAI spending (reconciling still works)
    vals = {}
    for k, v in body.items():
        if k in allowed_keys or (k in admin_keys and auth.is_local(request)):
            if isinstance(v, str):
                v = v.strip()[:500]
            vals[k] = v
        elif k in admin_keys:
            err(403, "That setting can only be changed on the laptop.")
    if "openai_enabled" in vals:
        vals["openai_enabled"] = vals["openai_enabled"] is True
    if "ai_daily_cap" in vals:
        vals["ai_daily_cap"] = max(0, min(50, int(vals["ai_daily_cap"])))
    if "ai_max_per_action" in vals:
        vals["ai_max_per_action"] = max(1, min(4, int(vals["ai_max_per_action"])))
    if "news_fresh_days" in vals:
        vals["news_fresh_days"] = max(1, min(60, int(vals["news_fresh_days"])))
    vals.update(_whatsapp_confirmation(db.get_settings(), vals, body))
    db.set_settings(vals)
    return public_settings()


def _whatsapp_confirmation(old: dict, vals: dict, body: dict) -> dict:
    """The stored WhatsApp confirmation is never written by a client directly. A real change or
    removal of the number clears it (so re-entering an old number does not bring it back);
    the same number in another format keeps it. `whatsapp_confirm` confirms the number shown
    on screen (it must match the saved number); an empty value withdraws the confirmation."""
    out = {}
    if "whatsapp" in vals and engine.whatsapp_digits(vals["whatsapp"]) != engine.whatsapp_digits(old.get("whatsapp")):
        out["whatsapp_confirmed"] = ""
    if "whatsapp_confirm" in body:
        shown = engine.whatsapp_digits(body.get("whatsapp_confirm"))
        saved = engine.whatsapp_digits(vals.get("whatsapp", old.get("whatsapp")))
        if not shown:
            out["whatsapp_confirmed"] = ""
        elif shown != saved or not engine.whatsapp_valid(saved):
            err(400, "That is not the WhatsApp number saved in Settings. Save the number first, then confirm it.")
        else:
            out["whatsapp_confirmed"] = saved
    return out


@app.post("/api/logo")
async def upload_logo(file: UploadFile = File(...)):
    data = await file.read()
    try:
        im = storage.read_upload(data)
    except storage.UploadError as e:
        err(400, str(e))
    if im.mode != "RGBA" or im.getchannel("A").getextrema()[0] == 255:
        warn = "This logo has no transparent background, so a box may show behind it. A transparent PNG looks best."
    else:
        warn = None
    a = storage.save_asset(im, "logo", keep_alpha=True, label="Company logo", permission=True,
                           source="Uploaded by the business")
    db.set_settings({"logo_asset_id": a["id"]})
    return {"ok": True, "warning": warn}


@app.delete("/api/logo")
def reset_logo(placeholder: bool = False):
    db.set_settings({"logo_asset_id": None, "use_bundled_logo": not placeholder})
    return {"ok": True}


@app.get("/api/logo.png")
def logo_png():
    logo, _ = storage.get_logo()
    if logo is None:
        err(404, "No logo")
    buf = io.BytesIO()
    logo.thumbnail((400, 400))
    logo.save(buf, "PNG")
    return Response(buf.getvalue(), media_type="image/png")


# ------------------------------------------------------------- suggestions

@app.post("/api/suggest")
def make_suggestions(body: dict = Body(default={})):
    s = db.get_settings()
    result = suggest.make_suggestions(s, seed=body.get("seed"))
    return result


@app.get("/api/news/status")
def news_status():
    s = db.get_settings()
    last = news.recent_refreshes(1)
    return {"sources": news.sources_status(s), "last": last[0] if last else None,
            "fresh_days": s.get("news_fresh_days", 14)}


@app.get("/api/news/items")
def news_items(include_old: bool = True):
    s = db.get_settings()
    items = news.rank(s, include_old=include_old, limit=40)
    for it in items:
        it["published_display"] = drafts.fmt_date(it.get("published_at"))
    return {"items": items}


@app.put("/api/admin/news/sources")
def set_sources(body: dict = Body(...)):
    current = db.get_settings().get("news_sources_enabled") or {}
    for k, v in body.items():
        if k in news_adapters.ADAPTERS_BY_ID and news_adapters.ADAPTERS_BY_ID[k].kind != "unavailable":
            current[k] = bool(v)
    db.set_settings({"news_sources_enabled": current})
    return news_status()


@app.post("/api/news/link")
def add_link(body: dict = Body(...)):
    url = (body.get("url") or "").strip()
    if body.get("title"):
        try:
            item = news.add_manual(url, body["title"], body.get("publisher", ""), body.get("published") or None,
                                   body.get("summary", ""), "entered by you")
        except news.LinkError as e:
            err(400, str(e))
    elif config.PHONE_MODE:
        return {"ok": False, "needs_manual": True,
                "message": "The laptop is off, so the page cannot be read automatically. Please type the headline and date yourself."}
    else:
        try:
            md = news.fetch_link_metadata(url, float(db.get_settings().get("news_timeout_seconds", 8)))
        except news.LinkError as e:
            err(400, str(e))
        except Exception:
            return {"ok": False, "needs_manual": True,
                    "message": "Could not read that page automatically. Please type the headline and date yourself."}
        if not md["title"]:
            return {"ok": False, "needs_manual": True, "prefill": md,
                    "message": "Could not find the headline. Please type it in."}
        item = news.add_manual(md["url"], md["title"], md["publisher"], md["published"], md.get("summary", ""),
                               md.get("date_how") or "not found")
    rng = random.Random()
    idea = suggest.news_idea(dict(item, why="Added by you"), suggest._Picker(rng), rng)
    return {"ok": True, "item": item, "idea": idea,
            "date_note": None if item.get("published_at") else "No reliable date found: you will be asked to enter it."}


@app.post("/api/news/{news_id}/dismiss")
def dismiss(news_id: str):
    db.update("news_items", "id", news_id, {"dismissed": 1})
    return {"ok": True}


# ---------------------------------------------------------------- render

@app.post("/api/render")
def render_preview(body: dict = Body(...)):
    comp = body.get("composition") or {}
    width = max(200, min(1080, int(body.get("width", 540))))
    slide = body.get("slide")
    try:
        jpg, info = posts.preview_jpeg(comp, width, int(slide) if slide is not None else None)
    except Exception as e:  # never crash the editor; report politely
        err(400, f"Could not draw this design ({type(e).__name__}).")
    return {"image": "data:image/jpeg;base64," + base64.b64encode(jpg).decode(), "info": info}


@app.post("/api/render/slides")
def render_slides(body: dict = Body(...)):
    """Small previews of every slide of a swipe post (for the editor's slide strip)."""
    comp = body.get("composition") or {}
    width = max(120, min(540, int(body.get("width", 200))))
    if not engine.is_carousel(comp):
        err(400, "This design has no slides.")
    s = db.get_settings()
    out = []
    try:
        for i in range(len(comp["slides"])):
            im, info = engine.render_slide(comp, i, s)
            out.append({"image": "data:image/jpeg;base64," + base64.b64encode(engine.preview_bytes(im, width, 78)).decode(),
                        "warnings": info["warnings"]})
    except Exception as e:
        err(400, f"Could not draw these slides ({type(e).__name__}).")
    return {"slides": out}


# ------------------------------------------------------------------ assets

@app.post("/api/assets")
async def upload_asset(file: UploadFile = File(...), kind: str = Form("background"), source: str = Form(""),
                       license: str = Form(""), permission: bool = Form(False)):
    if kind not in ("background", "qr"):
        err(400, "Unknown upload type.")
    if kind == "background" and not permission:
        err(400, "Please confirm you are allowed to use this picture for business posts.")
    data = await file.read()
    try:
        im = storage.read_upload(data)
    except storage.UploadError as e:
        err(400, str(e))
    if creative.is_library_file(data):
        err(400, "This picture comes from the app’s own artwork, so it cannot be added as a genuine photo. Choose it from the artwork instead.")
    if max(im.size) > config.MAX_STORED_EDGE:
        im.thumbnail((config.MAX_STORED_EDGE, config.MAX_STORED_EDGE))
    a = storage.save_asset(im, kind, source=source or "Uploaded by user", license=license,
                           permission=permission or kind == "qr", label=(file.filename or kind)[:80],
                           keep_alpha=False)
    return a


@app.get("/api/assets")
def list_assets(kind: str = "background"):
    kinds = ("background", "ai") if kind == "background" else (kind,)
    rows = db.query(f"SELECT * FROM assets WHERE kind IN ({','.join('?' * len(kinds))}) ORDER BY created_at DESC LIMIT 60",
                    kinds)
    return {"assets": rows}


@app.get("/api/assets/{asset_id}/image")
def asset_image(asset_id: str, w: int = 400):
    im = storage.load_asset_image(asset_id)
    if im is None:
        err(404, "Not found")
    w = max(60, min(2000, w))
    im = im.convert("RGB")
    im.thumbnail((w, w * 2))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=85)
    return Response(buf.getvalue(), media_type="image/jpeg", headers={"Cache-Control": "max-age=3600"})


# ------------------------------------------------------------------ photos

AREAS = ["Downtown Dubai", "Dubai Marina", "Palm Jumeirah", "JBR", "Business Bay", "Dubai Creek",
         "Dubai Creek Harbour", "DIFC", "Sheikh Zayed Road", "Dubai Hills", "Emirates Hills", "Team", "Other"]


@app.get("/api/photos")
def list_photos():
    return {"photos": photo_lib.public_list(), "areas": AREAS,
            "my_folder": str(photo_lib.MY_DIR), "landmarks_folder": str(photo_lib.LANDMARK_DIR)}


@app.get("/api/photos/{photo_id}/thumb")
def photo_thumb(photo_id: str, w: int = 360):
    data = photo_lib.thumb_bytes(photo_id, max(80, min(800, w)))
    if data is None:
        err(404, "Not found")
    return Response(data, media_type="image/jpeg", headers={"Cache-Control": "max-age=600"})


@app.post("/api/photos/upload")
async def photo_upload(file: UploadFile = File(...), area: str = Form("Other"), permission: bool = Form(False)):
    """Save one of your own photos into photos/my-photos/<area>/ so it is easy to find on the laptop."""
    if not permission:
        err(400, "Please confirm the photo is your own (or you have permission to use it).")
    data = await file.read()
    try:
        im = storage.read_upload(data)
    except storage.UploadError as e:
        err(400, str(e))
    area = area if area in AREAS else "Other"
    folder = photo_lib.MY_DIR / area
    folder.mkdir(parents=True, exist_ok=True)
    stem = storage.slugify(Path(file.filename or "photo").stem)[:40] or "photo"
    target = folder / f"{stem}-{db.new_id()[:6]}.jpg"
    im = im.convert("RGB")
    if max(im.size) > config.MAX_STORED_EDGE:
        im.thumbnail((config.MAX_STORED_EDGE, config.MAX_STORED_EDGE))
    im.save(target, "JPEG", quality=92)
    pid = photo_lib._my_id(target.relative_to(photo_lib.MY_DIR).as_posix())
    return {"photo": next(p for p in photo_lib.public_list() if p["id"] == pid), "saved_to": str(target)}


# ------------------------------------------------------------------- posts

def _post_out(p: dict) -> dict:
    p = dict(p)
    p["category_name"] = CATEGORY_NAMES.get(p.get("category") or "", p.get("category") or "")
    p["has_video"] = posts.has_video(p)
    state, note = posts.export_state(p, verify=claims.is_developer(p))   # deal files are always hash-checked
    p["needs_recheck"] = state == "needs_recheck"
    p["export_state"] = state
    p["ready_note"] = note
    p["thumb_v"] = posts.thumb_key(p)
    p["hold"] = today.hold(p)
    p["family_hold"] = (p["hold"] or {}).get("reason")
    p["offer_ends"] = offers.label((p.get("review") or {}).get("offer_end")) or None
    p["release_token"] = posts.release_token(p)
    p["developer"] = claims.is_developer(p)
    p["deal_route"] = posts.deal_route(p)
    p["permit_last_day"] = permits.last_day(claims.deal_of(p))
    p["permit_ends"] = permits.day(p["permit_last_day"]) or None
    p["claims"], p["support"] = claims.find(p), posts.support(p)
    return p


# ------------------------------------------------------------------ Today

def _today(fn, *a, **k):
    try:
        return fn(*a, **k)
    except today.TodayError as e:
        err(400, str(e))
    except posts.Conflict as e:
        err(409, str(e))


@app.get("/api/today")
def today_state():
    return today.state()


@app.post("/api/today/prepare")
def today_prepare(body: dict = Body(default={})):
    return _today(today.prepare, seed=body.get("seed"))


@app.post("/api/today/new-day")
def today_new_day():
    return _today(today.start_new_day)


@app.post("/api/today/resume")
def today_resume():
    return _today(today.resume_earlier)


@app.post("/api/today/add/{pid}")
def today_add(pid: str):
    return _today(today.add_post, pid)


@app.get("/api/today/items/{item_id}/thumb")
def today_thumb(item_id: str):
    b = _today(today.idea_thumb, item_id)
    if b is None:
        err(404, "Not found")
    return Response(b, media_type="image/jpeg")


@app.post("/api/today/items/{item_id}/open")
def today_open(item_id: str):
    return _today(today.open_item, item_id)


@app.post("/api/today/items/{item_id}/decide")
def today_decide(item_id: str, body: dict = Body(default={})):
    return _today(today.decide, item_id, body.get("decision"), bool(body.get("seen_all")), body.get("confirmed"),
                  body.get("review_token"))


@app.post("/api/today/cursor")
def today_cursor(body: dict = Body(default={})):
    return _today(today.set_cursor, int(body.get("cursor") or 0))


@app.post("/api/today/approve")
def today_approve(body: dict = Body(default={})):
    return _today(today.approve, bool(body.get("acknowledged")), body.get("items"), body.get("retry"))


@app.get("/api/family/held")
def family_held():
    return {"posts": today.family_list()}


@app.post("/api/family/confirm/{pid}")
def family_confirm(pid: str, body: dict = Body(default={})):
    return _post_out(_today(today.family_confirm, pid, body.get("checked") or [], body.get("version"),
                            body.get("confirmed_date"), body.get("offer_end")))


_PREVIEW_CACHE: dict = {}


@app.get("/api/posts/{pid}/preview")
def post_preview(pid: str, slide: int | None = None, w: int = 720):
    """A review-size picture of a draft (or the saved picture of a Ready post), cached so that
    opening the same post again does not draw it again."""
    p = posts.get(pid)
    if not p:
        err(404, "Not found")
    w = max(240, min(1080, int(w)))
    key = (pid, posts.thumb_key(p), slide, w)
    if key not in _PREVIEW_CACHE:
        try:
            jpg, _info = posts.preview_jpeg(p["composition"], w, slide)
        except Exception as e:
            err(400, f"Could not draw this post ({type(e).__name__}).")
        if len(_PREVIEW_CACHE) > 60:
            _PREVIEW_CACHE.clear()
        _PREVIEW_CACHE[key] = jpg
    return Response(_PREVIEW_CACHE[key], media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@app.post("/api/posts")
def create_post(body: dict = Body(...)):
    if not isinstance(body.get("composition"), dict):
        err(400, "Missing design.")
    return _post_out(posts.create(body | {"review": posts.client_review(body.get("review"))}))


@app.get("/api/posts")
def get_posts(include_deleted: bool = False):
    return {"posts": [_post_out(p) for p in posts.list_posts(include_deleted)]}


@app.get("/api/posts/{pid}")
def get_post(pid: str):
    p = posts.get(pid)
    if not p:
        err(404, "That post could not be found.")
    return _post_out(p)


@app.put("/api/posts/{pid}")
def put_post(pid: str, body: dict = Body(...)):
    try:
        return _post_out(posts.update(pid, body, body.get("version")))
    except posts.Conflict as e:
        err(409, str(e))
    except posts.Refused as e:
        err(400, str(e))
    except KeyError:
        err(404, "That post could not be found.")


@app.delete("/api/posts/{pid}")
def delete_post(pid: str):
    posts.soft_delete(pid, True)
    return {"ok": True, "message": "Moved to 'Deleted posts'. You can bring it back from there."}


@app.post("/api/posts/{pid}/restore")
def restore_post(pid: str):
    posts.soft_delete(pid, False)
    return {"ok": True}


@app.post("/api/posts/{pid}/duplicate")
def dup_post(pid: str):
    return _post_out(posts.duplicate(pid))


@app.get("/api/posts/{pid}/thumb")
def post_thumb(pid: str, v: str = ""):
    b = posts.thumb_bytes(pid)
    if b is None:
        err(404, "Not found")
    return Response(b, media_type="image/jpeg")


@app.get("/api/posts/{pid}/checklist")
def post_checklist(pid: str):
    if not posts.get(pid):
        err(404, "Not found")
    p = posts.get(pid)
    out = posts.checklist(pid)
    if claims.is_offer(p) and p["status"] != "posted":
        lapse, end = posts.offer_lapse(p), (p.get("review") or {}).get("offer_end") or {}
        known = posts.offer_known(p, lapse)
        if known["dated"] and (not end or end.get("terms_asset") != known["terms"]):     # a copy: offered, still a person's answer
            end = {k: known["dated"].get(k) for k in ("choice", "date", "time")}
        if known["terms"]:
            end = end | {"terms_asset": known["terms"]}
        out["offer"] = {"end": end, "today": today.today_str(), "renewing": posts.offer_renewing(p),
                        "needs_terms": bool(lapse and not known["terms"])}
    return out


@app.post("/api/posts/{pid}/approve")
def approve_post(pid: str, body: dict = Body(...)):
    p = posts.get(pid)
    if not p:
        err(404, "That post could not be found.")
    if not posts.same_version(p, body.get("version")):
        err(409, posts.STALE_PAGE)
    return _post_out(_release(posts.approve, pid, body.get("checked") or [], body.get("confirmed_date"),
                              version=body["version"], contacts=body.get("contacts_token") or ""))


def _release(fn, *a, **k):
    """Run an approval or hand-over step, turning its plain reasons into answers."""
    try:
        return fn(*a, **k)
    except posts.NotReady as e:
        err(400, str(e))
    except posts.Conflict as e:
        err(409, str(e))


@app.get("/api/posts/{pid}/caption")
def copy_caption(pid: str, token: str | None = None, draft: bool = False):
    """The caption for the Copy button, checked at the moment it is pressed."""
    return {"text": _release(posts.caption_text, pid, token, draft)}


@app.get("/api/posts/{pid}/download")
def download(pid: str, token: str | None = None):
    data, name, mime = _release(posts.export_bytes, pid, token)
    return Response(data, media_type=mime, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.get("/api/posts/{pid}/slides/{n}")
def download_slide(pid: str, n: int, token: str | None = None):
    try:
        data, name, mime = _release(posts.slide_bytes, pid, n, token)
    except KeyError:
        err(404, "That slide does not exist.")
    return Response(data, media_type=mime, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.post("/api/posts/{pid}/video")
def make_video(pid: str, body: dict = Body(default={})):
    from .render import video
    if not posts.get(pid):
        err(404, "Not found")
    try:
        path = posts.make_video(pid, body.get("token"))
    except posts.NotReady as e:
        err(400, str(e))
    except posts.Conflict as e:
        err(409, str(e))
    except video.VideoUnavailable as e:
        err(400, str(e))
    except Exception as e:
        err(500, f"The video could not be made ({type(e).__name__}). The posters still work.")
    return {"ok": True, "url": f"/api/posts/{pid}/video", "size_kb": path.stat().st_size // 1024}


@app.get("/api/posts/{pid}/video")
def get_video(pid: str, download: bool = False, token: str | None = None):
    p = posts.get(pid)
    if not p:
        err(404, "Not found")
    try:
        path = posts.current_video(pid, token)
    except posts.NotReady as e:
        err(400, str(e))
    except posts.Conflict as e:
        err(409, str(e))
    except FileNotFoundError:
        err(404, "Make the video first.")
    name = storage.export_filename(p["title"] or "post", pid, "mp4")
    headers = {"Content-Disposition": f'attachment; filename="{name}"'} if download else {}
    return FileResponse(path, media_type="video/mp4", headers=headers)


@app.post("/api/posts/{pid}/save-to-downloads")
def save_to_downloads(pid: str, request: Request, body: dict = Body(default={})):
    """Laptop only: copy the checked post into Downloads/Golden Era/<post>/."""
    if not auth.is_local(request):
        err(403, "Saving to the Downloads folder works on the laptop. On a phone, use Download instead.")
    folder = _release(posts.save_to_downloads, pid, body.get("token"))
    if body.get("open"):
        _open_folder(folder)
    return {"ok": True, "folder": str(folder), "files": sorted(f.name for f in folder.iterdir())}


def _open_folder(folder: Path) -> None:
    import os
    import subprocess
    import sys
    try:
        if sys.platform.startswith("win"):
            os.startfile(str(folder))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(folder)])
        else:
            subprocess.Popen(["xdg-open", str(folder)])
    except Exception:
        pass  # opening the folder is a convenience only


# ------------------------------------------------------- swipe posts & trust

@app.get("/api/carousels")
def list_carousels():
    def out(c):
        return {"id": c["id"], "title": c["title"], "category": c["category"],
                "category_name": CATEGORY_NAMES[c["category"]], "slides": len(c["slides"]),
                "template": c.get("template", False), "audience": c["audience"], "generated": c.get("generated", False)}
    return {"carousels": [out(c) for c in CAROUSELS.values()],
            "from_topics": [out(c) for c in TOPIC_CAROUSELS.values()]}


@app.post("/api/carousels/news-week/post")
def news_week_post():
    """'This week in Dubai property' from the stories found recently (checks the news first)."""
    settings = db.get_settings()
    news.refresh(settings)
    fresh = [r for r in news.rank(settings) if r["fresh"] or r["age_days"] is None]
    rng = random.Random()
    items = suggest._roundup_items(fresh)
    if len(items) < 3:
        err(400, f"Only {len(items)} recent news stor{'y' if len(items) == 1 else 'ies'} found this week: a news swipe post needs at least 3. Try again in a few days.")
    idea = suggest.news_roundup_idea(items, suggest._Picker(rng), rng)
    return _save_ideas([idea], db.new_id(), kind="create")[0]


@app.post("/api/carousels/{cid}/post")
def carousel_post(cid: str):
    c = find_carousel(cid)
    if not c:
        err(404, "That swipe post could not be found.")
    rng = random.Random()
    idea = suggest.carousel_idea(c, suggest._Picker(rng), rng, "Chosen from the swipe-post library")
    return _save_ideas([idea], db.new_id(), kind="create")[0]


@app.get("/api/trust")
def get_trust():
    return {"testimonials": trust.list_items("testimonials"), "team": trust.list_items("team"),
            "deals": trust.list_items("deals"), "sources": trust.SOURCES, "deal_kinds": trust.DEAL_KINDS}


@app.post("/api/trust/{table}")
def add_trust(table: str, body: dict = Body(...)):
    try:
        return trust.save(table, body)
    except KeyError:
        err(404, "Not found")
    except trust.Invalid as e:
        err(400, str(e))


@app.put("/api/trust/{table}/{iid}")
def edit_trust(table: str, iid: str, body: dict = Body(...)):
    try:
        return trust.save(table, body, iid)
    except KeyError:
        err(404, "Not found")
    except trust.Invalid as e:
        err(400, str(e))


@app.delete("/api/trust/{table}/{iid}")
def delete_trust(table: str, iid: str):
    try:
        trust.delete(table, iid)
    except KeyError:
        err(404, "Not found")
    return {"ok": True}


@app.post("/api/trust/{table}/{iid}/post")
def trust_post(table: str, iid: str):
    try:
        item = trust.get(table, iid)
    except KeyError:
        item = None
    if not item:
        err(404, "Not found")
    if not item.get("consent"):
        err(400, "Please tick that this person agreed to be shown before making a post.")
    kind = {"testimonials": "testimonial", "team": "team", "deals": "deal"}[table]
    rng = random.Random()
    comp, title, caption = suggest.trust_comp(kind, item, suggest._Picker(rng), rng, db.get_settings())
    idea = {"title": title, "category": "company", "composition": comp, "caption": caption,
            "hashtags": ["#GoldenEraProperties", "#DubaiRealEstate"], "source": {"trust": {"table": table, "id": iid}}}
    return _save_ideas([idea], db.new_id(), kind="create")[0]


@app.post("/api/posts/{pid}/posted")
def posted(pid: str, body: dict = Body(default={})):
    if body.get("undo"):
        return _post_out(posts.unmark_posted(pid))
    return _post_out(_release(posts.mark_posted, pid, body.get("date"), body.get("token"),
                              body.get("before_end") is True))


@app.put("/api/posts/{pid}/log")
def post_log(pid: str, body: dict = Body(...)):
    return _post_out(posts.set_log(pid, body.get("metrics") or {}, body.get("note")))


@app.get("/api/listings")
def get_listings():
    return {"listings": listings.list_items(), "purposes": listings.PURPOSES, "types": listings.TYPES,
            "beds": listings.BEDS, "statuses": listings.STATUSES, "areas": [a for a in AREAS if a not in ("Team", "Other")],
            "preferred_areas": db.get_settings().get("preferred_areas") or ""}


@app.post("/api/listings")
def add_listing(body: dict = Body(...)):
    try:
        return listings.save(body)
    except listings.Invalid as e:
        err(400, str(e))


@app.put("/api/listings/{lid}")
def edit_listing(lid: str, body: dict = Body(...)):
    try:
        return listings.save(body, lid)
    except KeyError:
        err(404, "Property not found.")
    except listings.Invalid as e:
        err(400, str(e))


@app.delete("/api/listings/{lid}")
def delete_listing(lid: str):
    listings.delete(lid)
    return {"ok": True}


@app.get("/api/listings/{lid}/ideas")
def listing_ideas(lid: str):
    li = listings.get(lid)
    if not li:
        err(404, "Property not found.")
    return {"listing": li, "ideas": suggest.listing_ideas(li, db.get_settings())}


@app.get("/api/enquiries")
def get_enquiries():
    return {"recent": enquiries.recent(), "summary": enquiries.summary(),
            "channels": enquiries.CHANNELS, "who": enquiries.WHO}


@app.post("/api/enquiries")
def add_enquiry(body: dict = Body(...)):
    try:
        return enquiries.add(body)
    except enquiries.Invalid as e:
        err(400, str(e))


@app.delete("/api/enquiries/{eid}")
def delete_enquiry(eid: str):
    enquiries.delete(eid)
    return {"ok": True}


@app.get("/api/insights")
def get_insights():
    return posts.insights()


def _save_ideas(ideas: list[dict], group: str, kind: str = "derived") -> list[dict]:
    out = []
    for i in ideas:
        out.append(_post_out(posts.create({
            "kind": kind, "title": i["title"], "category": i["category"], "topic_id": i.get("topic_id"),
            "news_id": i.get("news_id"), "group_id": group, "composition": i["composition"],
            "caption": i["caption"], "hashtags": i["hashtags"], "source": i.get("source") or {},
            "review": (i.get("review") or {}) | {"angle": i.get("angle", "")},
        })))
    return out


@app.post("/api/news/{news_id}/derive")
def derive_news(news_id: str):
    item = news.get_item(news_id)
    if not item:
        err(404, "That news item is no longer available.")
    ideas = suggest.derive_from_news(item, db.get_settings())
    return {"posts": _save_ideas(ideas, db.new_id())}


@app.post("/api/posts/{pid}/derive")
def derive_post(pid: str, body: dict = Body(default={})):
    p = posts.get(pid)
    if not p:
        err(404, "Not found")
    s = db.get_settings()
    group = p.get("group_id") or db.new_id()
    if not p.get("group_id"):
        db.update("posts", "id", pid, {"group_id": group})
    if claims.deal_of(p) and p["status"] != "posted" and today.hold(p):
        err(400, "Finish this deal first. Then you can make more posts from it.")
    if p["kind"] == "developer":
        # a project teaser needs its own permit, which cannot be added yet
        ideas = [i for i in suggest.derive_from_developer(p, s, body.get("project_name", "")) if i["category"] != "developer"]
    elif p.get("news_id") and news.get_item(p["news_id"]):
        ideas = suggest.derive_from_news(news.get_item(p["news_id"]), s)[1:]
    else:
        err(400, "Making extra posts works for news items and developer posters.")
    return {"posts": _save_ideas(ideas, group)}


# --------------------------------------------------------------- developer

@app.post("/api/developer/upload")
async def dev_upload(file: UploadFile = File(...)):
    data = await file.read()
    own = posts.own_export_match(data)
    if own:
        err(400, posts.OWN_POSTER_NOTE.format(title=own.get("title") or "a saved post"))
    try:
        a = storage.save_flyer(data, file.filename or "developer")
    except storage.UploadError as e:
        err(400, str(e))
    return {"asset": a, "suggestion": developer.suggest_bottom_strip(a["id"])}


@app.post("/api/developer/create")
def dev_create(body: dict = Body(...)):
    asset_id = body.get("source_asset")
    if not asset_id or not db.one("SELECT id FROM assets WHERE id=? AND kind='developer_original'", (asset_id,)):
        err(400, "Please upload the developer image first.")
    conf = body.get("confirmations") or {}
    comp = developer.flyer_comp(asset_id, format=body.get("format", "portrait"), patches=body.get("patches") or [],
                                cut_bottom=body.get("cut_bottom"), palette=body.get("palette", "navy_gold"))
    project = (body.get("project_name") or "").strip()
    if permits.on():                 # every new flyer starts a deal that needs our own permit, also from the editor
        raw = config.DATA_DIR / "originals" / f"upload_{asset_id}.bin"
        if not raw.is_file():
            err(400, "Please upload the developer image first.")
        return _post_out(_direct(lambda: deals.begin(storage_asset(asset_id), raw.read_bytes(), deals._name(project) if project else "",
                                                     **{k: comp[k] for k in ("format", "patches", "cut_bottom", "palette")})))
    caption = ("[Project name] by [developer] – ask us for the official details, current offer terms and payment plan.\n\n"
               "Message us for more information.") if not project else \
              (f"{project} – ask us for the official details, current offer terms and payment plan.\n\nMessage us for more information.")
    p = posts.create({"kind": "developer", "title": project or "Developer poster", "category": "developer",
                      "composition": comp, "caption": caption,
                      "hashtags": deals.HASHTAGS,
                      "source": {"asset_id": asset_id, "confirmations_at_upload": conf},
                      "review": {"status": "needs_review", "label": "Check no old contact details remain"}})
    return _post_out(p)


@app.get("/api/developer/deals")
def dev_deals():
    """Developer deals for the Developer deals tab: still to finish, checked and ready to use,
    and earlier (posted) deals. Newest first."""
    out = {"held": [], "verified": [], "earlier": [], "direct": deals.on()}
    for p in posts.list_posts():
        if not claims.is_developer(p):
            continue
        row = {"id": p["id"], "title": p.get("title"), "status": p["status"], "thumb_v": posts.thumb_key(p),
               "updated_at": p.get("updated_at"), "reason": None, "action": None,
               "offer_ends": offers.label((p.get("review") or {}).get("offer_end")) or None, "deal_route": posts.deal_route(p)}
        hold = today.hold(p)
        if p["status"] == "posted":
            out["earlier"].append(row)
        elif hold:
            row.update(reason=hold["reason"], action=hold["action"])
            out["held"].append(row)
        else:
            out["verified"].append(row)
    return out


# ---- one screen for a one-picture deal (Milestone 2A, off by default; the rules are in app/deals.py)

def _direct(fn, *a):
    try:
        return fn(*a)
    except KeyError:
        err(404, "That deal could not be found.")
    except (deals.DealError, creative.CreativeError, today.TodayError, posts.NotReady, storage.UploadError) as e:
        err(400, str(e))
    except posts.Conflict as e:
        err(409, str(e))


@app.post("/api/deals")
async def deal_create(file: UploadFile = File(...)):
    data = await file.read()
    own = posts.own_export_match(data)
    if own:
        err(400, posts.OWN_POSTER_NOTE.format(title=own.get("title") or "a saved post"))
    return _post_out(_direct(deals.create, data, file.filename or "developer"))


@app.get("/api/deals/{pid}")
def deal_view(pid: str):
    return _direct(deals.view, pid)


@app.post("/api/deals/{pid}/save")
def deal_save(pid: str, body: dict = Body(...)):
    return _post_out(_direct(deals.save, pid, body))


@app.get("/api/deals/{pid}/reading-picture")
def deal_reading_picture(pid: str):
    return _direct(deals.reading_picture, pid)


@app.post("/api/deals/{pid}/read")
def deal_read(pid: str, body: dict = Body(...)):
    return _post_out(_direct(deals.read, pid, body))


@app.post("/api/deals/{pid}/approve")
def deal_approve(pid: str, body: dict = Body(...)):
    return _post_out(_direct(deals.approve, pid, body))


def storage_asset(asset_id: str) -> dict:
    return db.one("SELECT * FROM assets WHERE id=?", (asset_id,))


@app.post("/api/deals/{pid}/permit")
def deal_permit(pid: str, body: dict = Body(...)):
    return _post_out(_direct(deals.set_permit, pid, body))


@app.post("/api/deals/{pid}/design")
def deal_design(pid: str, body: dict = Body(...)):
    return _post_out(_direct(deals.set_design, pid, body))


@app.get("/api/deals/{pid}/designs")
def deal_designs(pid: str):
    return _direct(deals.designs, pid)


# --------------------------------------------------- designs and artwork (2C). Nothing here can send a request.

@app.get("/api/posts/{pid}/designs")
def post_designs(pid: str):
    def make():
        creative._need_on()
        p = posts.get(pid)
        if not p or p.get("deleted"):
            raise KeyError(pid)
        return {"version": p["version"], "designs": [
            {**o, "image": "data:image/jpeg;base64," + base64.b64encode(o["image"]).decode()}
            for o in creative.regular_options(p, db.get_settings(), creative_box.regular_recipes(creative.regular_shape(p)) if not creative.regular_ok(p) else ())]}
    return _direct(make)


@app.post("/api/posts/{pid}/design")
def post_design(pid: str, body: dict = Body(...)):
    return _post_out(_direct(creative.use_regular, pid, body))


@app.get("/api/artwork")
def artwork_list():
    if not creative.on():
        return {"on": False, "waiting": [], "library": []}
    rows = db.query("SELECT * FROM assets WHERE kind IN (?,?) ORDER BY created_at DESC", (creative.ART, creative.SCENE))
    return {"on": True, "waiting": creative_box.waiting(), "library": [creative.public(a) for a in rows]}


@app.get("/api/artwork/waiting/{key}")
def artwork_waiting(key: str):
    return Response(_direct(creative_box.picture, key), media_type="image/png")


@app.post("/api/artwork/waiting/{key}")
def artwork_decide(key: str, body: dict = Body(...)):
    a = _direct(creative_box.decide, key, body.get("use"), body.get("confirmed") or [], body.get("sha256"))
    return {"artwork": creative.public(a) if a else None}


@app.post("/api/artwork/{asset_id}/stop")
def artwork_stop(asset_id: str):
    _direct(creative.withdraw, asset_id)
    return {"ok": True}


@app.get("/api/deals/{pid}/cleanup")
def cleanup_view(pid: str):
    return _direct(cleanup.view, pid)


@app.post("/api/deals/{pid}/cleanup/{step}")
def cleanup_step(pid: str, step: str, body: dict = Body(...)):
    if step == "try":
        return _direct(cleanup.try_free, pid, body)
    steps = {"plan": cleanup.save_plan, "looked": cleanup.looked, "accept": cleanup.accept}
    if step not in steps:
        err(404, "Not found")
    return _post_out(_direct(steps[step], pid, body))


@app.post("/api/permits/files/{kind}")
async def permit_file(kind: str, file: UploadFile = File(...)):
    """The QR code, or a picture of the permit document. Nothing is attached to an advert by uploading it."""
    if not permits.on():
        err(400, "Advert permits are switched off at the moment.")
    if kind not in ("code", "document"):
        err(404, "Not found")
    data = await file.read()
    try:
        return permits.add_code(data) if kind == "code" else permits.add_document(data)
    except (permits.PermitError, permit_qr.QrError, storage.UploadError) as e:
        err(400, str(e))


@app.post("/api/permits/{permit_id}/stop")
def permit_stop(permit_id: str):
    _direct(permits.withdraw, permit_id)
    return {"ok": True}


@app.post("/api/deals/{pid}/names")
def deal_names(pid: str, body: dict = Body(...)):
    return _post_out(_direct(deals.set_names, pid, body))


@app.post("/api/posts/{pid}/purpose")
def post_purpose(pid: str, body: dict = Body(...)):
    try:
        return _post_out(posts.set_purpose(pid, body))
    except KeyError:
        err(404, "Not found")
    except posts.Conflict as e:
        err(409, str(e))
    except posts.Refused as e:
        err(400, str(e))


@app.post("/api/deals/{pid}/usual-steps")
def deal_usual_steps(pid: str, body: dict = Body(...)):
    return _post_out(_direct(deals.use_usual_steps, pid, body.get("version")))


@app.get("/api/developer/{asset_id}/original")
def dev_original(asset_id: str, w: int = 1200):
    return asset_image(asset_id, w)


# ---------------------------------------------------------------- calendar

@app.get("/api/calendar")
def calendar(start: str | None = None, days: int = 7):
    d0 = date.fromisoformat(start) if start else date.today() - timedelta(days=date.today().weekday())
    days = max(1, min(31, days))
    d1 = d0 + timedelta(days=days - 1)
    rows = db.query("SELECT * FROM posts WHERE deleted=0 AND ((planned_date BETWEEN ? AND ?) OR (posted_date BETWEEN ? AND ?))",
                    (d0.isoformat(), d1.isoformat(), d0.isoformat(), d1.isoformat()))
    rotation = ["education", None, "listing", None, "news", None, None]   # the 3-a-week trial plan
    out = []
    for i in range(days):
        d = d0 + timedelta(days=i)
        ds = d.isoformat()
        items = [_post_out(p) for p in rows if (p.get("posted_date") == ds) or (p.get("planned_date") == ds and p.get("posted_date") != ds and p["status"] != "posted")]
        cat = rotation[d.weekday()]
        idea = {"education": "Explain Dubai property (a swipe guide)", "listing": "A property we have",
                "news": "Market & news, or a client / team post"}.get(cat, "Rest day (optional)")
        out.append({"date": ds, "weekday": d.strftime("%A"), "label": f"{d.day} {d.strftime('%b')}",
                    "posts": items, "idea": idea})
    unplanned = [_post_out(p) for p in db.query("SELECT * FROM posts WHERE deleted=0 AND planned_date IS NULL AND status!='posted' ORDER BY updated_at DESC LIMIT 30")]
    from .content import pillars
    return {"start": d0.isoformat(), "days": out, "unplanned": unplanned,
            "plan": pillars.week_status(pillars.this_week_rows(db, d0)),
            "note": "The plan is 3 posts a week for 8 weeks, then compare which kinds bring enquiries. "
                    "It is a starting point, not a rule. Nothing is posted automatically."}


# ----------------------------------------------------------------- replies

def _replies() -> list[dict]:
    saved = {r["id"]: r for r in db.query("SELECT * FROM replies")}
    out = []
    for d in DEFAULT_REPLIES:
        r = saved.get(d["id"])
        out.append({"id": d["id"], "title": d["title"], "body": r["body"] if r else d["body"], "edited": bool(r)})
    return out


@app.get("/api/replies")
def get_replies():
    return {"replies": _replies()}


@app.put("/api/replies/{rid}")
def put_reply(rid: str, body: dict = Body(...)):
    if rid not in {d["id"] for d in DEFAULT_REPLIES}:
        err(404, "Unknown template")
    text = (body.get("body") or "")[:4000]
    db.execute("INSERT INTO replies(id,title,body,updated_at) VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE SET body=excluded.body, updated_at=excluded.updated_at",
               (rid, "", text, db.now_iso()))
    return {"replies": _replies()}


@app.delete("/api/replies/{rid}")
def reset_reply(rid: str):
    db.execute("DELETE FROM replies WHERE id=?", (rid,))
    return {"replies": _replies()}


# --------------------------------------------------------------------- AI

@app.get("/api/ai/status")
def ai_status():
    return ai.status(db.get_settings())


@app.post("/api/ai/background")
def ai_background(body: dict = Body(...)):
    s = db.get_settings()
    if config.PHONE_MODE:
        return {"assets": [], "status": ai.status(s),
                "error": {"code": "away", "message": "AI pictures are made by the laptop. Use a Dubai photo for now, or try again when the laptop is on."}}
    res = ai.generate_backgrounds(s, key=str(body.get("key") or "x")[:80], category=body.get("category"),
                                  art=body.get("art"), count=int(body.get("count", 1)))
    res["status"] = ai.status(s)
    return res


@app.get("/api/chatgpt/prompt")
def chatgpt_prompt(category: str = "company", art: str = ""):
    p = ai.build_prompt(category, art or None)
    return {"prompt": f"Create a vertical 4:5 background image: {p}. Leave the top third calm and empty for text."}


# ------------------------------------------------------- phone away mode

@app.post("/api/sync/push")
async def sync_push(request: Request):
    """The phone sends what it changed while the laptop was off."""
    if config.PHONE_MODE:
        err(400, "Not available here.")
    form = await request.form(max_files=5000, max_fields=10)
    changes = form.get("changes")
    if changes is None or not hasattr(changes, "read"):
        err(400, "No changes were sent.")
    try:
        payload = json.loads(await changes.read())
    except ValueError:
        err(400, "The changes could not be read.")
    files, total = {}, 0
    for part in form.getlist("file"):
        if not hasattr(part, "read"):
            continue
        data = await part.read()
        total += len(data)
        if total > sync.MAX_PUSH_BYTES:
            err(400, "Too much to send at once.")
        files[part.filename or ""] = data
    try:
        return sync.apply_push(str(payload.get("push_id") or ""), payload.get("items"), files)
    except sync.SyncError as e:
        err(400, str(e))


@app.post("/api/sync/snapshot")
def sync_snapshot(body: dict = Body(default={})):
    """A copy of everything for the phone (without the PIN, phone sessions or the Cloudflare token)."""
    if config.PHONE_MODE:
        err(400, "Not available here.")
    have = body.get("have") if isinstance(body.get("have"), dict) else {}
    data = sync.make_snapshot({str(k): v for k, v in have.items() if isinstance(v, int)})
    return Response(data, media_type="application/zip")


@app.get("/sw.js")
def service_worker():
    return Response(phone_assets.service_worker(), media_type="text/javascript",
                    headers={"Cache-Control": "no-cache"})


@app.get("/phone/bundle.zip")
def phone_bundle():
    return Response(phone_assets.bundle(), media_type="application/zip",
                    headers={"Cache-Control": "no-cache", "ETag": f'"{phone_assets.version()}"'})


@app.get("/phone/version")
def phone_version():
    return {"version": phone_assets.version()}


# ------------------------------------------------------------ admin (laptop)

@app.get("/api/admin/network")
def network():
    urls = netinfo.urls()
    ts = netinfo.tailscale_url()
    return {"urls": urls, "pin": auth.get_pin(), "qr": netinfo.qr_data_uri(urls[0]) if urls else None,
            "port": config.PORT, "data_dir": str(config.DATA_DIR),
            "tailscale_url": ts, "tailscale_qr": netinfo.qr_data_uri(ts) if ts else None}


@app.post("/api/admin/pin/reset")
def pin_reset():
    return {"pin": auth.reset_pin(), "message": "New PIN made. Phones will need to enter it again."}


@app.post("/api/admin/cloudflare")
def cf_save(body: dict = Body(...)):
    try:
        secrets.save(str(body.get("account_id", "")), str(body.get("api_token", "")))
    except ValueError as e:
        err(400, str(e))
    return ai.status(db.get_settings())


@app.delete("/api/admin/cloudflare")
def cf_remove():
    secrets.remove()
    return ai.status(db.get_settings())


@app.post("/api/admin/cloudflare/test")
def cf_test():
    s = db.get_settings()
    res = ai.generate_backgrounds(s, key="settings-test", category="company", art=None, count=1)
    res["status"] = ai.status(s)
    return res


@app.get("/api/admin/backup")
def backup_download():
    """Zip of the database and pictures (no Cloudflare token: it lives elsewhere)."""
    with tempfile.TemporaryDirectory() as tmp:
        z = backup.make_backup(Path(tmp))
        data = z.read_bytes()
    return Response(data, media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="{z.name}"'})


# ------------------------------------------------------------------ static

@app.get("/")
def index():
    return FileResponse(config.STATIC_DIR / "index.html", headers={"Cache-Control": "no-cache"})


app.mount("/static", StaticFiles(directory=config.STATIC_DIR), name="static")
