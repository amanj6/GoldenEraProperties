"""Saved posts: drafts, approval checklist, export, calendar and post log."""
from __future__ import annotations

import re

import io
from datetime import date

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
    db.insert("posts", row)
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
    if "[" in (p.get("caption") or "") and "]" in (p.get("caption") or ""):
        problems.append("The caption still contains a [placeholder]. Replace it with your own words.")
    if review.get("needs_date") and not review.get("confirmed_date"):
        problems.append("The news date is unknown. Enter the article's date (from the source) below.")
    _, info = engine.render(p["composition"], s)
    return {"items": items, "problems": problems, "warnings": info["warnings"], "review": review,
            "needs_date": bool(review.get("needs_date") and not review.get("confirmed_date"))}


_CREDIT_RE = re.compile(r"\n*^Photo: .*via Wikimedia Commons.*$", re.M)


def with_photo_credit(caption: str, comp: dict) -> str:
    """Remove any old app-made photo credit and add the one for the current photo
    (CC BY licences require crediting the photographer)."""
    caption = _CREDIT_RE.sub("", caption).rstrip()
    bg = comp.get("background") or {}
    if bg.get("kind") != "photo":
        return caption
    from .content import photos
    p = photos.get(bg.get("photo_id") or "")
    credit = photos.caption_credit(p) if p else None
    return f"{caption}\n\n{credit}" if credit else caption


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
    review.update({"checked": [i["id"] for i in cl["items"]], "checked_at": db.now_iso(),
                   "statement": "Checked by the user. The app does not verify facts or legal compliance."})
    if review.get("status") == "needs_review":
        review["status"] = "reviewed_by_user"
    export_file = render_export(pid)
    db.update("posts", "id", pid, {"review": review, "status": "ready" if p["status"] != "posted" else "posted",
                                   "export_file": export_file, "updated_at": db.now_iso(),
                                   "caption": with_photo_credit(p.get("caption") or "", p.get("composition") or {}),
                                   "version": int(p["version"]) + 1})
    return get(pid)


def render_export(pid: str, fmt: str | None = None) -> str:
    p = get(pid)
    s = db.get_settings()
    im, _ = engine.render(p["composition"], s)
    fmt = (fmt or s.get("export_format") or "png").lower()
    ext = "jpg" if fmt in ("jpg", "jpeg") else "png"
    name = storage.export_filename(p["title"] or "post", pid, ext)
    path = config.data_path("exports", name)
    if ext == "png":
        im.save(path, "PNG", optimize=True)
    else:
        im.save(path, "JPEG", quality=95, subsampling=0)
    return f"exports/{name}"


def export_bytes(pid: str) -> tuple[bytes, str, str]:
    p = get(pid)
    if p["status"] not in ("ready", "posted") or not p.get("export_file"):
        raise NotReady("Please complete 'Check before posting' first.")
    path = (config.DATA_DIR / p["export_file"]).resolve()
    if not path.exists():
        path = config.DATA_DIR / render_export(pid)
    mime = "image/png" if path.suffix == ".png" else "image/jpeg"
    return path.read_bytes(), path.name, mime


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


def preview_jpeg(comp: dict, width: int = 540) -> tuple[bytes, dict]:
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
