"""Saved posts: drafts, approval checklist, export, calendar and post log."""
from __future__ import annotations

import io
import re
import shutil
import zipfile
from datetime import date
from pathlib import Path

from PIL import Image

from . import config, db, storage
from .content.checks import checklist_for
from .render import engine

EDITABLE = {"title", "category", "composition", "caption", "hashtags", "planned_date", "note", "source"}


class Conflict(Exception):
    pass


class NotReady(Exception):
    pass


def _hashtags_str(h) -> str:
    if isinstance(h, list):
        return " ".join(x.strip() for x in h if x and x.strip())
    return (h or "").strip()


def create(data: dict) -> dict:
    pid = db.new_id()
    now = db.now_iso()
    row = {
        "id": pid, "kind": data.get("kind", "create"), "title": (data.get("title") or "Untitled post")[:200],
        "category": data.get("category"), "topic_id": data.get("topic_id"), "news_id": data.get("news_id"),
        "group_id": data.get("group_id"), "composition": data["composition"],
        "caption": data.get("caption", ""), "hashtags": _hashtags_str(data.get("hashtags")),
        "status": "draft", "planned_date": data.get("planned_date"), "review": data.get("review") or {},
        "source": data.get("source") or {}, "created_at": now, "updated_at": now, "version": 1,
    }
    row["review"] = dict(row["review"])
    row["review"].setdefault("cta_code", new_cta_code(row))
    db.insert("posts", row)
    tr = (row["source"] or {}).get("trust") if isinstance(row["source"], dict) else None
    if tr and tr.get("table") and tr.get("id"):
        from . import trust
        trust.mark_used(tr["table"], tr["id"])
    if row["topic_id"]:
        db.execute("INSERT INTO topic_usage(topic_id,last_saved,saved_count) VALUES(?,?,1) ON CONFLICT(topic_id) "
                   "DO UPDATE SET last_saved=excluded.last_saved, saved_count=saved_count+1", (row["topic_id"], now))
    refresh_thumb(pid)
    return get(pid)


def get(pid: str) -> dict | None:
    p = db.one("SELECT * FROM posts WHERE id=?", (pid,))
    return p


def list_posts(include_deleted: bool = False) -> list[dict]:
    sql = "SELECT * FROM posts " + ("" if include_deleted else "WHERE deleted=0 ") + "ORDER BY updated_at DESC"
    return db.query(sql)


def update(pid: str, data: dict, version: int | None) -> dict:
    with db._lock:
        p = get(pid)
        if not p:
            raise KeyError(pid)
        if version is not None and int(version) != int(p["version"]):
            raise Conflict("This post was changed on another device. Reload to see the latest version.")
        fields = {k: v for k, v in data.items() if k in EDITABLE}
        if "hashtags" in fields:
            fields["hashtags"] = _hashtags_str(fields["hashtags"])
        content_changed = any(k in fields for k in ("composition", "caption", "hashtags", "title"))
        if content_changed and p["status"] == "ready":
            fields["status"] = "draft"   # edits after checking need a fresh check
            review = dict(p["review"] or {})
            review.pop("checked", None)
            review.pop("checked_at", None)
            fields["review"] = review
        if "review_patch" in data:
            review = dict(fields.get("review") or p["review"] or {})
            review.update(data["review_patch"] or {})
            fields["review"] = review
        fields["updated_at"] = db.now_iso()
        fields["version"] = int(p["version"]) + 1
        db.update("posts", "id", pid, fields)
    if "composition" in data:
        refresh_thumb(pid)
        video_path(pid).unlink(missing_ok=True)   # the video no longer matches the design
    return get(pid)


def soft_delete(pid: str, deleted: bool = True) -> None:
    db.update("posts", "id", pid, {"deleted": 1 if deleted else 0, "updated_at": db.now_iso()})


def duplicate(pid: str) -> dict:
    p = get(pid)
    return create({k: p[k] for k in ("kind", "category", "topic_id", "news_id", "composition", "caption", "hashtags",
                                       "source", "review")} | {"title": (p["title"] or "") + " (copy)"})


def refresh_thumb(pid: str) -> None:
    p = get(pid)
    if not p:
        return
    im, _ = engine.render(p["composition"], db.get_settings())
    fname = f"thumb_{pid}.jpg"
    path = config.data_path("previews", fname)
    im.resize((360, int(im.height * 360 / im.width)), Image.LANCZOS).save(path, "JPEG", quality=82)
    db.update("posts", "id", pid, {"thumb_file": f"previews/{fname}"})


def checklist(pid: str) -> dict:
    p = get(pid)
    s = db.get_settings()
    items = checklist_for(p, s)
    review = p.get("review") or {}
    problems = []
    if _PLACEHOLDER.search(p.get("caption") or ""):
        problems.append("The caption still contains a [placeholder]. Replace it with your own words.")
    if any(_PLACEHOLDER.search(v) for v in _text_values(p.get("composition") or {})):
        problems.append("The poster still contains a [placeholder]. Replace it with your own words or figures.")
    if review.get("needs_date") and not review.get("confirmed_date"):
        problems.append("The news date is unknown. Enter the article's date (from the source) below.")
    comp = p.get("composition") or {}
    first = (comp.get("slides") or [comp])[0]
    if "listing" in {comp.get("layout"), first.get("layout")} and not ((first.get("qr") or comp.get("qr") or {}).get("asset_id")):
        problems.append("A property advert needs its permit QR code. Add it under “Permit QR” in the editor.")
    _, info = engine.render_all(p["composition"], s)
    return {"items": items, "problems": problems, "warnings": info["warnings"], "review": review,
            "slides": len((p.get("composition") or {}).get("slides") or []),
            "needs_date": bool(review.get("needs_date") and not review.get("confirmed_date"))}


_CREDIT_RE = re.compile(r"\n*^Photos?: .*via Wikimedia Commons.*$", re.M)
_PLACEHOLDER = re.compile(r"\[[^\]\n]{1,60}\]")


def _all_texts(comp: dict) -> list:
    return [comp.get("text") or {}] + [s.get("text") or {} for s in comp.get("slides") or []]


def _text_values(comp: dict) -> list[str]:
    out = []
    for t in _all_texts(comp):
        for v in t.values():
            out += [str(x) for x in v] if isinstance(v, list) else [str(v)]
    return out


def photo_ids(comp: dict) -> list[str]:
    """Every library photo the design uses, in order, without repeats."""
    out = []
    for bg in [comp.get("background") or {}] + [s.get("background") or {} for s in comp.get("slides") or []]:
        if bg.get("kind") == "photo" and bg.get("photo_id") and bg["photo_id"] not in out:
            out.append(bg["photo_id"])
    return out


def with_photo_credit(caption: str, comp: dict) -> str:
    """Remove any old app-made photo credit and add one line per photo used
    (CC BY licences require crediting the photographer)."""
    caption = _CREDIT_RE.sub("", caption).rstrip()
    from .content import photos
    credits = []
    for pid in photo_ids(comp):
        p = photos.get(pid)
        c = photos.caption_credit(p) if p else None
        if c and c not in credits:
            credits.append(c)
    return caption + "".join(f"\n\n{c}" if i == 0 else f"\n{c}" for i, c in enumerate(credits))


# ------------------------------------------------------------- replies and captions
# Each post gets a short reply word ("MARINA", "GUIDE4"): the caption asks people to send it,
# and the WhatsApp link pre-fills it, so an enquiry can be traced back to the post.

_CODE_WORDS = {"news": "NEWS", "market": "MARKET", "education": "GUIDE", "location": "AREA", "company": "HELLO",
               "developer": "PROJECT", "listing": "HOME", "trust": "HELLO"}
_AREA_WORDS = {"dubai marina": "MARINA", "downtown dubai": "DOWNTOWN", "downtown": "DOWNTOWN", "palm jumeirah": "PALM",
               "business bay": "BAYHOMES", "jumeirah village circle": "JVC", "jvc": "JVC", "dubai hills": "HILLS",
               "dubai creek harbour": "CREEK", "jbr": "JBR", "difc": "DIFC", "arabian ranches": "RANCHES",
               "emirates hills": "EMIRATES", "al furjan": "FURJAN", "dubai south": "SOUTH"}
_TRUST_WORDS = {"testimonial": "STORY", "review": "STORY", "team": "TEAM", "deal": "SOLD"}


def _code_base(row: dict) -> str:
    comp = row.get("composition") or {}
    text = comp.get("text") or {}
    if engine.is_carousel(comp):
        text = (comp["slides"][0] or {}).get("text") or {}
    lay = comp.get("layout")
    area = str(text.get("area") or (row.get("source") or {}).get("area") or "").strip().lower()
    for k, v in _AREA_WORDS.items():
        if k in area:
            return v
    if area:
        word = re.sub(r"[^A-Z]", "", area.split()[-1].upper())
        if 3 <= len(word) <= 10:
            return word
    if lay in _TRUST_WORDS:
        return _TRUST_WORDS[lay]
    if "landlord" in str(row.get("title") or "").lower():
        return "LANDLORD"
    return _CODE_WORDS.get(row.get("category") or "", "HELLO")


def new_cta_code(row: dict) -> str:
    base = _code_base(row)
    used = {(r["review"] or {}).get("cta_code") for r in db.query(
        "SELECT review FROM posts WHERE created_at > datetime('now', '-120 days') OR deleted=0")}
    if base not in used:
        return base
    n = 2
    while f"{base}{n}" in used:
        n += 1
    return f"{base}{n}"


def whatsapp_link(settings: dict, code: str, comp: dict | None = None) -> str:
    base = engine.whatsapp_url(settings, comp)
    if not base:
        return ""
    from urllib.parse import quote
    return f"{base}?text={quote(f'Hello Golden Era, I saw your post {code}')}"


_APP_LINES = ("💬 Message us “", "WhatsApp: https://wa.me/", "📞 ", "RERA ORN ")


def final_caption(post: dict, settings: dict | None = None) -> str:
    """The caption as it will be posted: the user's text, then how to reach us (reply word,
    WhatsApp link, and - when the picture has no contact bar - phone, email and ORN), then
    the photo credits. Running it twice gives the same result."""
    settings = settings or db.get_settings()
    comp = post.get("composition") or {}
    code = (post.get("review") or {}).get("cta_code") or ""
    lines = [ln for ln in (post.get("caption") or "").split("\n") if not ln.startswith(_APP_LINES)]
    body = _CREDIT_RE.sub("", "\n".join(lines)).rstrip()
    extra = []
    if code:
        extra.append(f"💬 Message us “{code}” on Instagram or WhatsApp and we will get back to you.")
        wa = whatsapp_link(settings, code, comp)
        if wa:
            extra.append(f"WhatsApp: {wa}")
    first = (comp.get("slides") or [comp])[0]
    framed = comp.get("show_footer", True) and (comp.get("brand_level") != "light" or
                                                  (first.get("layout") or comp.get("layout")) in engine.FULL_FRAME_LAYOUTS)
    if not framed:
        bits = [b for b in (settings.get("phone"), settings.get("email"), settings.get("website")) if b]
        if bits:
            extra.append("📞 " + " · ".join(bits))
    if settings.get("orn"):
        extra.append(f"RERA ORN {settings['orn']}")
    out = body + ("\n\n" + "\n".join(extra) if extra else "")
    return with_photo_credit(out, comp)


def approve(pid: str, checked: list[str], confirmed_date: str | None = None) -> dict:
    p = get(pid)
    if not p:
        raise KeyError(pid)
    review = dict(p.get("review") or {})
    if confirmed_date:
        review["confirmed_date"] = confirmed_date
        db.update("posts", "id", pid, {"review": review})
        p = get(pid)
    cl = checklist(pid)
    missing = [i["text"] for i in cl["items"] if i["id"] not in set(checked or [])]
    if missing:
        raise NotReady("Please tick every check first.")
    if cl["problems"]:
        raise NotReady(cl["problems"][0])
    if not review.get("cta_code"):
        review["cta_code"] = new_cta_code(p)     # posts saved before reply words existed
    review.update({"checked": [i["id"] for i in cl["items"]], "checked_at": db.now_iso(),
                   "statement": "Checked by the user. The app does not verify facts or legal compliance."})
    if review.get("status") == "needs_review":
        review["status"] = "reviewed_by_user"
    export_file = render_export(pid)
    db.update("posts", "id", pid, {"review": review, "status": "ready" if p["status"] != "posted" else "posted",
                                   "export_file": export_file, "updated_at": db.now_iso(),
                                   "caption": final_caption({**p, "review": review}),
                                   "version": int(p["version"]) + 1})
    return get(pid)


def _save_image(im: Image.Image, path: Path, ext: str) -> None:
    if ext == "png":
        im.save(path, "PNG", optimize=True)
    else:
        im.save(path, "JPEG", quality=95, subsampling=0)


def render_export(pid: str, fmt: str | None = None) -> str:
    """Single poster: one image file. Swipe post: a folder with 01.png, 02.png, ..."""
    p = get(pid)
    s = db.get_settings()
    fmt = (fmt or s.get("export_format") or "png").lower()
    ext = "jpg" if fmt in ("jpg", "jpeg") else "png"
    comp = p["composition"]
    if engine.is_carousel(comp):
        images, _ = engine.render_all(comp, s)
        folder_name = storage.export_filename(p["title"] or "post", pid, "x")[:-2]
        folder = config.data_path("exports", folder_name)
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir(parents=True, exist_ok=True)
        for i, im in enumerate(images, 1):
            _save_image(im, folder / f"{i:02d}.{ext}", ext)
        return f"exports/{folder_name}"
    im, _ = engine.render(comp, s)
    name = storage.export_filename(p["title"] or "post", pid, ext)
    _save_image(im, config.data_path("exports", name), ext)
    return f"exports/{name}"


def _ready_export(pid: str) -> Path:
    p = get(pid)
    if not p or p["status"] not in ("ready", "posted") or not p.get("export_file"):
        raise NotReady("Please complete 'Check before posting' first.")
    path = (config.DATA_DIR / p["export_file"]).resolve()
    if not path.exists():
        path = config.DATA_DIR / render_export(pid)
    return path


def slide_files(pid: str) -> list[Path]:
    path = _ready_export(pid)
    if path.is_dir():
        return sorted(f for f in path.iterdir() if f.suffix in (".png", ".jpg"))
    return [path]


def export_bytes(pid: str) -> tuple[bytes, str, str]:
    """The poster image, or for a swipe post a zip of all the slides."""
    path = _ready_export(pid)
    if path.is_dir():
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
            for f in slide_files(pid):
                z.write(f, f"{path.name}/{f.name}")
        return buf.getvalue(), f"{path.name}.zip", "application/zip"
    mime = "image/png" if path.suffix == ".png" else "image/jpeg"
    return path.read_bytes(), path.name, mime


def slide_bytes(pid: str, n: int) -> tuple[bytes, str, str]:
    files = slide_files(pid)
    if not 1 <= n <= len(files):
        raise KeyError(n)
    f = files[n - 1]
    base = _ready_export(pid)
    name = f"{base.name}_{f.name}" if base.is_dir() else f.name
    return f.read_bytes(), name, "image/png" if f.suffix == ".png" else "image/jpeg"


def video_path(pid: str) -> Path:
    return config.data_path("exports", f"video_{pid}.mp4")


def make_video(pid: str) -> Path:
    """Short 9:16 video (for Reels / Stories) of a checked post."""
    _ready_export(pid)
    from .render import video
    p = get(pid)
    out = video_path(pid)
    video.make_video(p["composition"], db.get_settings(), out)
    return out


def downloads_dir() -> Path:
    return Path.home() / "Downloads" / "Golden Era"


def save_to_downloads(pid: str) -> Path:
    """Copy the checked post (slides, caption and video if made) into the laptop's
    Downloads folder, so Meta Business Suite can pick the files directly."""
    files = slide_files(pid)
    p = get(pid)
    base = _ready_export(pid)
    folder = downloads_dir() / (base.stem if base.is_file() else base.name)
    folder.mkdir(parents=True, exist_ok=True)
    for f in files:
        shutil.copy2(f, folder / (f.name if base.is_dir() else f.name))
    caption = (p.get("caption") or "").rstrip()
    tags = (p.get("hashtags") or "").strip()
    (folder / "caption.txt").write_text(caption + (f"\n\n{tags}" if tags else "") + "\n", encoding="utf-8")
    v = video_path(pid)
    if v.exists():
        shutil.copy2(v, folder / f"{folder.name}.mp4")
    return folder


def mark_posted(pid: str, posted_date: str | None) -> dict:
    p = get(pid)
    d = posted_date or date.today().isoformat()
    if p["status"] not in ("ready", "posted"):
        raise NotReady("Please complete 'Check before posting' before marking as posted.")
    db.update("posts", "id", pid, {"status": "posted", "posted_date": d, "updated_at": db.now_iso(),
                                   "version": int(p["version"]) + 1})
    return get(pid)


def unmark_posted(pid: str) -> dict:
    p = get(pid)
    db.update("posts", "id", pid, {"status": "ready" if p.get("export_file") else "draft", "posted_date": None,
                                   "updated_at": db.now_iso(), "version": int(p["version"]) + 1})
    return get(pid)


METRIC_KEYS = ("reach", "saves", "shares", "enquiries", "qualified_enquiries")


def set_log(pid: str, metrics: dict, note: str | None) -> dict:
    clean = {}
    for k in METRIC_KEYS:
        v = metrics.get(k)
        if v in (None, ""):
            continue
        try:
            n = int(v)
        except (TypeError, ValueError):
            continue
        if n >= 0:
            clean[k] = n
    fields = {"metrics": clean, "updated_at": db.now_iso()}
    if note is not None:
        fields["note"] = note[:500]
    db.update("posts", "id", pid, fields)
    return get(pid)


def insights() -> dict:
    rows = db.query("SELECT category, metrics FROM posts WHERE deleted=0 AND status='posted'")
    by: dict[str, dict] = {}
    for r in rows:
        c = r["category"] or "other"
        b = by.setdefault(c, {"posts": 0, "with_numbers": 0, **{k: 0 for k in METRIC_KEYS}})
        b["posts"] += 1
        m = r["metrics"] or {}
        if m:
            b["with_numbers"] += 1
        for k in METRIC_KEYS:
            b[k] += int(m.get(k, 0) or 0)
    for b in by.values():
        n = max(1, b["with_numbers"])
        b["avg_enquiries"] = round(b["enquiries"] / n, 1) if b["with_numbers"] else None
        b["avg_reach"] = round(b["reach"] / n) if b["with_numbers"] else None
    total = sum(b["posts"] for b in by.values())
    return {"by_category": by, "total_posted": total,
            "caution": "These are your own numbers typed in from Instagram Insights. With only a few posts, "
                       "differences are often chance. Change one thing at a time (e.g. the topic or the call to "
                       "action) and look again after several weeks. A pattern does not prove cause."}


def preview_jpeg(comp: dict, width: int = 540, slide: int | None = None) -> tuple[bytes, dict]:
    if slide is not None and engine.is_carousel(comp):
        slide = max(0, min(len(comp["slides"]) - 1, slide))
        im, info = engine.render_slide(comp, slide, db.get_settings())
    else:
        im, info = engine.render(comp, db.get_settings())
    return engine.preview_bytes(im, width), info


def thumb_bytes(pid: str) -> bytes | None:
    p = get(pid)
    if not p:
        return None
    if not p.get("thumb_file") or not (config.DATA_DIR / p["thumb_file"]).exists():
        refresh_thumb(pid)
        p = get(pid)
    return (config.DATA_DIR / p["thumb_file"]).read_bytes()


def image_to_png_bytes(im: Image.Image) -> bytes:
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()
