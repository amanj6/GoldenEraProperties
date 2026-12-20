"""Saved posts: drafts, approval checklist, export, calendar and post log."""
from __future__ import annotations

import hashlib
import os
import io
import json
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


def _refuse_trial(comp) -> None:
    """Milestone 1A: trial (synthetic, unverified) pictures never enter a real post."""
    comp = comp if isinstance(comp, dict) else {}
    if any((bg or {}).get("kind") == "trial" for bg in
           [comp.get("background")] + [x.get("background") for x in comp.get("slides") or [] if isinstance(x, dict)]):
        raise ValueError("A trial picture cannot be used in a real post.")


def create(data: dict) -> dict:
    _refuse_trial(data.get("composition"))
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
    with db._lock:                       # the reply word is chosen and saved in one step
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
        if "composition" in fields:
            _refuse_trial(fields["composition"])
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
    if "composition" in data and p["status"] != "posted":
        video_path(pid).unlink(missing_ok=True)   # the video no longer matches the design
    return get(pid)


def soft_delete(pid: str, deleted: bool = True) -> None:
    db.update("posts", "id", pid, {"deleted": 1 if deleted else 0, "updated_at": db.now_iso()})


# What a copy keeps from the original's review: where the content came from and what the user
# confirmed about the source. Everything about approval (checks, reply word, renderer stamp,
# saved files) is left behind so the copy starts as a clean draft with its own reply word.
_COPY_REVIEW_KEYS = ("needs_date", "confirmed_date", "news_date", "help_note", "angle", "art")


def _strip_old_code_lines(caption: str, code: str, settings: dict) -> str:
    """Remove only the lines the app generated for the original's reply word."""
    if not code:
        return caption
    own = {invitation_line(code, True), invitation_line(code, False)}
    wa = re.compile(r"^WhatsApp: https://wa\.me/\d{8,15}\?text=Hello%20Golden%20Era%2C%20I%20saw%20your%20post%20"
                    + re.escape(code) + "$")
    orn = str(settings.get("orn") or "").strip()
    lines = caption.split("\n")
    keep = [ln for ln in lines if ln not in own and not wa.match(ln) and not (orn and ln == f"RERA ORN {orn}")]
    if len(keep) == len(lines):
        return caption
    return "\n".join(keep).rstrip()


def duplicate(pid: str) -> dict:
    p = get(pid)
    review = {k: v for k, v in (p.get("review") or {}).items() if k in _COPY_REVIEW_KEYS}
    if (p.get("review") or {}).get("status") in ("needs_review", "reviewed_by_user"):
        review["status"] = "needs_review"
    caption = _strip_old_code_lines(p.get("caption") or "", (p.get("review") or {}).get("cta_code") or "",
                                    db.get_settings())
    return create({k: p[k] for k in ("kind", "category", "topic_id", "news_id", "composition", "hashtags", "source")}
                  | {"title": (p["title"] or "") + " (copy)", "caption": caption, "review": review})


# ------------------------------------------------------------ thumbnails
# A draft's thumbnail is redrawn only when something that changes the picture changed: the
# design, the company settings, the logo, an uploaded picture or the renderer. Checked and
# posted posts show their saved file, never a new drawing.

_THUMB_W = 360


def _file_sig(path: Path | None) -> list:
    if not path or not path.exists():
        return [None]
    st = path.stat()
    return [st.st_size, int(st.st_mtime_ns)]


def _asset_ids(obj) -> set[str]:
    out = set()
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in ("asset_id", "source_asset") and isinstance(v, str):
                out.add(v)
            else:
                out |= _asset_ids(v)
    elif isinstance(obj, list):
        for v in obj:
            out |= _asset_ids(v)
    return out


def _photo_ids(obj) -> set[str]:
    out = set()
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == "photo_id" and isinstance(v, str):
                out.add(v)
            else:
                out |= _photo_ids(v)
    elif isinstance(obj, list):
        for v in obj:
            out |= _photo_ids(v)
    return out


def draft_thumb_key(p: dict, settings: dict | None = None) -> str:
    from .content import photos
    s = settings or db.get_settings()
    comp = p.get("composition") or {}
    files = []
    for aid in sorted(_asset_ids(comp) | ({s["logo_asset_id"]} if s.get("logo_asset_id") else set())):
        a = db.one("SELECT filename FROM assets WHERE id=?", (aid,))
        files.append([aid] + _file_sig(config.DATA_DIR / a["filename"] if a else None))
    for ph in sorted(_photo_ids(comp)):
        try:
            files.append([ph] + _file_sig(photos.path(ph)))
        except Exception:
            files.append([ph, None])
    blob = json.dumps({"c": comp, "s": {k: v for k, v in s.items() if not k.startswith("last_")}, "f": files,
                       "rv": engine.RENDER_VERSION, "fp": engine.FOOTER_TYPE_PX}, sort_keys=True, default=str)
    return hashlib.sha256(blob.encode()).hexdigest()[:16]


# Settings that change what a poster looks like. A video is drawn live, so it is only made while
# these (and the design, pictures and renderer) are exactly as they were when the post was checked.
RENDER_SETTING_KEYS = ("company_name", "phone", "email", "website", "orn", "wordmark_1", "wordmark_2", "wordmark_3",
                       "logo_asset_id", "use_bundled_logo", "whatsapp", "whatsapp_confirmed", "show_whatsapp_qr",
                       "google_review_url")


def render_inputs_key(p: dict, settings: dict | None = None) -> str:
    s = settings or db.get_settings()
    only = {k: s.get(k) for k in RENDER_SETTING_KEYS}
    return draft_thumb_key(p, only | {"logo_asset_id": s.get("logo_asset_id")})


def _saved_key(path: Path) -> str:
    return hashlib.sha256(json.dumps([str(path)] + _file_sig(path)).encode()).hexdigest()[:16]


def _first_saved_image(p: dict) -> Path | None:
    if not p.get("export_file"):
        return None
    path = config.DATA_DIR / p["export_file"]
    if path.is_dir():
        files = sorted(f for f in path.iterdir() if f.suffix.lower() in (".png", ".jpg", ".jpeg"))
        return files[0] if files else None
    return path if path.is_file() else None


def thumb_key(p: dict, settings: dict | None = None) -> str:
    """Changes exactly when the thumbnail should change; used in the thumbnail's address so
    browsers never keep showing an old picture."""
    if p.get("status") in ("ready", "posted"):
        img = _first_saved_image(p)
        return "s" + (_saved_key(img) if img else "missing")
    return "d" + draft_thumb_key(p, settings)


def _notice_tile(text: str) -> Image.Image:
    from PIL import ImageDraw
    im = Image.new("RGB", (_THUMB_W, 450), (236, 233, 226))
    d = ImageDraw.Draw(im)
    f = engine.font("sans_b", 22)
    y = 180
    for line in text.split("\n"):
        w = d.textlength(line, font=f)
        d.text(((_THUMB_W - w) / 2, y), line, font=f, fill=(90, 70, 30))
        y += 32
    return im


def refresh_thumb(pid: str) -> None:
    p = get(pid)
    if not p:
        return
    key = thumb_key(p)
    if p.get("status") in ("ready", "posted"):
        img = _first_saved_image(p)
        if img:
            im = Image.open(img).convert("RGB")
        else:
            im = _notice_tile("The saved picture\nisn't on this computer")
    else:
        try:
            im, _ = engine.render(p["composition"], db.get_settings())
        except Exception:
            im = _notice_tile("Needs help:\nthis draft cannot be drawn")
    fname = f"thumb_{pid}_{key}.jpg"
    path = config.data_path("previews", fname)
    im.resize((_THUMB_W, int(im.height * _THUMB_W / im.width)), Image.LANCZOS).save(path, "JPEG", quality=82)
    old = p.get("thumb_file")
    db.update("posts", "id", pid, {"thumb_file": f"previews/{fname}"})
    if old and old != f"previews/{fname}":
        (config.DATA_DIR / old).unlink(missing_ok=True)


BRANDING_PROBLEMS = {
    "trial_background": "This post uses a trial picture, which is never allowed in a real post. Choose a photo "
                        "or the drawn background.",
    "logo_placeholder": "The real Golden Era logo is missing (a placeholder is shown). Add the logo in Settings.",
    "footer_incomplete": "The company phone, email or website is missing in Settings → Company, so the contact "
                         "footer is incomplete.",
    "footer_too_long": "A company contact in Settings is too long for the contact footer. Shorten it in Settings.",
    "missing_source": "The developer picture is missing. Please upload it again.",
}


# Render warnings that hold a post back from Ready with the warning's own message.
HOLD_CODES = {"content_dropped"}


def checklist(pid: str) -> dict:
    p = get(pid)
    s = db.get_settings()
    items = checklist_for(p, s)
    review = p.get("review") or {}
    images, info = engine.render_all(p["composition"], s)
    v = validate_rendered(p, s, images, info)
    problems = list(v["problems"])
    for b in v["blockers"]:      # the shared checks hold the post with the same plain words
        if b["message"] not in problems:
            problems.append(b["message"])
    return {"items": items, "problems": problems, "warnings": info["warnings"], "review": review,
            "slides": len((p.get("composition") or {}).get("slides") or []),
            "needs_date": bool(review.get("needs_date") and not review.get("confirmed_date")),
            "blockers": v["blockers"], "advice": v["advice"], "evidence": v["evidence"]}


# ------------------------------------------------------------------ shared validation (R3A)
# One set of checks, run on the pictures that are actually drawn, used by the check screen,
# by approval and by every route that makes a new saved picture. Blockers hold the post;
# advice never does.

BLOCKER_CODES = {"missing_background": "missing_image", "missing_source": "missing_image",
                 "logo_placeholder": "logo_placeholder", "footer_incomplete": "contacts",
                 "footer_too_long": "contacts", "truncated": "truncated", "content_dropped": "content_dropped",
                 "content_omitted": "content_omitted", "trial_background": "trial_background"}
ADVICE_CODES = ("small_text", "long_headline", "low_res")
MIN_SLIDES, MAX_SLIDES = 2, 20       # Instagram's limits for a swipe post
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")
_SITE_RE = re.compile(r"^(https?://)?[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+(/\S*)?$")


def contact_problems(settings: dict) -> list[str]:
    """The three contacts every poster carries must look real (they are printed on every picture)."""
    c = engine.footer_contacts(settings)
    out = []
    digits = re.sub(r"\D", "", c["phone"])
    if c["phone"] and not 8 <= len(digits) <= 15:
        out.append("phone")
    if c["email"] and not _EMAIL_RE.match(c["email"]):
        out.append("email")
    if c["website"] and not _SITE_RE.match(c["website"]):
        out.append("website")
    return out


def _flat(im: Image.Image, box) -> bool:
    from PIL import ImageStat
    x0, y0, x1, y1 = [int(v) for v in box]
    if x1 - x0 < 20 or y1 - y0 < 20:
        return False
    return max(ImageStat.Stat(im.crop((x0, y0, x1, y1)).convert("RGB")).stddev) < 2.0


def validate_rendered(p: dict, settings: dict, images: list, info: dict) -> dict:
    """Check the finished pictures and the caption that would be posted. Returns
    {"blockers": [...], "advice": [...], "evidence": {...}, "problems": [...]}; each blocker and
    advice entry has a code, a plain message and (on a swipe post) its slide number."""
    comp = p.get("composition") or {}
    review = p.get("review") or {}
    developer = comp.get("layout") == "developer"
    carousel = engine.is_carousel(comp)
    per = info.get("per_slide") or [info]
    blockers, advice, problems = [], [], []

    def add(lst, code, message, slide=None):
        if not any(x["code"] == code and x["message"] == message for x in lst):
            lst.append({"code": code, "message": message, **({"slide": slide} if slide else {})})

    # text the family still has to replace
    caption = final_caption(p, settings)
    if _PLACEHOLDER.search(p.get("caption") or "") or _PLACEHOLDER.search(caption):
        add(blockers, "placeholder", "The caption still contains a [placeholder]. Replace it with your own words.")
    if any(_PLACEHOLDER.search(v) for v in _text_values(comp)):
        add(blockers, "placeholder", "The poster still contains a [placeholder]. Replace it with your own words or figures.")
    if review.get("needs_date") and not review.get("confirmed_date"):
        problems.append("The news date is unknown. Enter the article's date (from the source) below.")
    first = (comp.get("slides") or [comp])[0]
    if "listing" in {comp.get("layout"), first.get("layout")} and not ((first.get("qr") or comp.get("qr") or {}).get("asset_id")):
        add(blockers, "listing_permit", "A property advert needs its permit QR code. Add it under “Permit QR” in the editor.")
    bad = contact_problems(settings)
    if bad:
        add(blockers, "contacts", f"The company {' and '.join(bad)} in Settings → Company does not look right, "
            "and it is printed on every poster. Please correct it in Settings.")

    # what the renderer reported for each finished picture
    for i, (im, inf) in enumerate(zip(images, per), 1):
        slide = i if carousel else None
        for w in inf.get("warnings") or []:
            msg = BRANDING_PROBLEMS.get(w["code"]) or w["message"]
            if w["code"] in BLOCKER_CODES:
                add(blockers, BLOCKER_CODES[w["code"]], (f"Slide {i}: " if slide and w["code"] in
                    ("truncated", "content_omitted", "content_dropped", "missing_background") else "") + msg, slide)
            elif w["code"] in ADVICE_CODES:
                add(advice, w["code"], (f"Slide {i}: " if slide else "") + w["message"], slide)
        if not developer and inf.get("own_words_drawn", 1) == 0:
            add(blockers, "blank", (f"Slide {i} has" if slide else "The poster has") +
                " no words of its own on it. Add its text, or remove the slide.", slide)
        if developer and inf.get("image_box"):
            fx, fy, fw, fh = inf["image_box"]
            if _flat(im, (fx, fy, fx + fw, fy + fh)):
                add(blockers, "blank", "The developer picture area is empty. Please upload the picture again.")
    if not developer and not any(bg.get("kind") in ("photo", "asset") for bg in
                                 [comp.get("background") or {}] + [x.get("background") or {} for x in comp.get("slides") or []]):
        add(advice, "fallback_art", "Tip: this post uses the app's drawn background. A real photo often stands out more.")

    # size and slide count of what would be saved
    fmt = comp.get("format", "portrait")
    want = config.EXPORT_SIZES.get(fmt)
    for i, im in enumerate(images, 1):
        if (developer and fmt == "original" and im.size[0] != 1080) or (want and not (developer and fmt == "original")
                                                                        and tuple(im.size) != tuple(want)):
            add(blockers, "size", f"A picture came out at {im.size[0]}×{im.size[1]} instead of the Instagram size. "
                "Please tell whoever looks after the app.", i if carousel else None)
    n = len(comp.get("slides") or []) if carousel else 1
    if len(images) != n or (carousel and not MIN_SLIDES <= n <= MAX_SLIDES):
        add(blockers, "slide_count", f"A swipe post needs between {MIN_SLIDES} and {MAX_SLIDES} slides "
            f"(this one has {n}, and {len(images)} were drawn).")

    evidence = {"checked_at": db.now_iso(), "render_version": engine.RENDER_VERSION,
                "render_inputs": render_inputs_key(p, settings), "caption_chars": len(caption),
                "slides": [{"slide": i, "size": list(im.size),
                            "sha256": hashlib.sha256(im.tobytes()).hexdigest(),
                            "own_words_drawn": inf.get("own_words_drawn"), "omitted": inf.get("omitted") or [],
                            "min_text_px": inf.get("min_text_px"),
                            "warnings": [w["code"] for w in inf.get("warnings") or []]}
                           for i, (im, inf) in enumerate(zip(images, per), 1)]}
    for b in blockers:
        if b["message"] not in problems:
            problems.append(b["message"])
    return {"blockers": blockers, "advice": advice, "evidence": evidence, "problems": problems}


OWN_POSTER_NOTE = ("This picture is one of our own finished posters (“{title}”), not the developer's "
                   "artwork. Please upload the developer's original picture instead.")


def own_export_match(data: bytes) -> dict | None:
    """The post whose saved picture is exactly these bytes, if any (including deleted posts and
    earlier versions). Only an exact copy is recognised: a cropped picture, or one that WhatsApp
    or Instagram has compressed again, is not."""
    digest = hashlib.sha256(data).hexdigest()
    for p in list_posts(include_deleted=True):
        review = p.get("review") or {}
        if any(f.get("sha256") == digest for f in review.get("export_files") or []):
            return p
        for old in review.get("previous_exports") or []:
            for f in _export_images(config.DATA_DIR / str(old.get("file") or "")) if old.get("file") else []:
                if f.stat().st_size == len(data) and _hash_file(f) == digest:
                    return p
    return None


def validate(pid: str) -> dict:
    """The shared checks for one saved post, drawn fresh (nothing is saved)."""
    p = get(pid)
    s = db.get_settings()
    images, info = engine.render_all(p["composition"], s)
    return validate_rendered(p, s, images, info)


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


def used_cta_codes() -> set[str]:
    """Every reply word ever given to a post (old, deleted and posted ones included), so a
    word is never handed out twice."""
    return {str((r["review"] or {}).get("cta_code") or "").upper() for r in db.query("SELECT review FROM posts")} - {""}


def new_cta_code(row: dict) -> str:
    """Call while holding db._lock, and save the post before releasing it."""
    base = _code_base(row)
    used = used_cta_codes()
    if base not in used:
        return base
    n = 2
    while f"{base}{n}" in used:
        n += 1
    return f"{base}{n}"


def invitation_line(code: str, whatsapp: bool) -> str:
    """The reply-word line. It names WhatsApp only when the confirmed company number exists."""
    where = "on Instagram or WhatsApp" if whatsapp else "on Instagram"
    return f"💬 Message us “{code}” {where} and we will get back to you."


def whatsapp_link(settings: dict, code: str, comp: dict | None = None) -> str:
    base = engine.whatsapp_url(settings, comp)
    if not base:
        return ""
    from urllib.parse import quote
    return f"{base}?text={quote(f'Hello Golden Era, I saw your post {code}')}"


# Lines the app itself adds to a caption. Only a line matching one of these exactly is treated as
# app-made; anything the user wrote (even a line starting "📞" or "RERA ORN") is kept as it is.
_APP_LINE_RES = (
    re.compile(r"^💬 Message us “[^”\n]{1,40}” on Instagram(?: or WhatsApp)? and we will get back to you\.$"),
    re.compile(r"^WhatsApp: https://wa\.me/\d{8,15}\?text=Hello%20Golden%20Era%2C%20I%20saw%20your%20post%20\S+$"),
    # the old "phone · email · website" line, added when a poster had no contact footer
    re.compile(r"^📞 \+?[\d ()-]{7,24} · [^\s@·]+@[^\s·]+ · https?://\S+$"),
)


def _app_line(line: str, settings: dict) -> bool:
    if any(r.match(line) for r in _APP_LINE_RES):
        return True
    orn = str(settings.get("orn") or "").strip()
    return bool(orn) and line == f"RERA ORN {orn}"


def final_caption(post: dict, settings: dict | None = None) -> str:
    """The caption as it will be posted: the user's text, then how to reach us (reply word,
    WhatsApp link to the verified company number, ORN), then the photo credits. Phone, email
    and website are on every picture's footer, so they are not repeated here. Running it
    twice gives the same result, and lines the user wrote are never removed."""
    settings = settings or db.get_settings()
    comp = post.get("composition") or {}
    code = (post.get("review") or {}).get("cta_code") or ""
    lines = [ln for ln in (post.get("caption") or "").split("\n") if not _app_line(ln, settings)]
    body = _CREDIT_RE.sub("", "\n".join(lines)).rstrip()
    extra = []
    if code:
        wa = whatsapp_link(settings, code, comp)
        extra.append(invitation_line(code, bool(wa)))
        if wa:
            extra.append(f"WhatsApp: {wa}")
    if settings.get("orn"):
        extra.append(f"RERA ORN {settings['orn']}")
    out = body + ("\n\n" + "\n".join(extra) if extra else "")
    return with_photo_credit(out, comp)


def approve(pid: str, checked: list[str], confirmed_date: str | None = None) -> dict:
    p = get(pid)
    if not p:
        raise KeyError(pid)
    if p["status"] == "posted":
        raise NotReady("This post was already posted, so its picture is kept exactly as it was. "
                       "To change it, make a copy (Saved posts → Duplicate).")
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
    if p.get("export_file") and p["export_file"] != export_file:
        # the earlier file (for example one made before the contact footer) is kept, not replaced
        review["previous_exports"] = (review.get("previous_exports") or []) + [
            {"file": p["export_file"], "render_version": review.get("render_version"),
             "checked_at": review.get("checked_at") if p["status"] == "ready" else None}]
    review["render_version"] = engine.RENDER_VERSION
    review["export_files"] = _file_hashes(export_file)
    review["render_inputs"] = render_inputs_key(p)
    review["contacts"] = contact_fingerprint(db.get_settings())
    review.pop("video", None)                     # a video belongs to one approved export
    db.update("posts", "id", pid, {"review": review, "status": "ready",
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
    images, info = engine.render_all(comp, s)
    v = validate_rendered(p, s, images, info)
    if v["blockers"]:          # never save a picture that the shared checks would hold
        raise NotReady(v["blockers"][0]["message"])
    if engine.is_carousel(comp):
        folder_name = _free_name(storage.export_filename(p["title"] or "post", pid, "x")[:-2], "")
        tmp = config.data_path("exports", f".tmp-{db.new_id()}")
        tmp.mkdir(parents=True)
        try:
            for i, im in enumerate(images, 1):
                _save_image(im, tmp / f"{i:02d}.{ext}", ext)
            tmp.rename(config.DATA_DIR / "exports" / folder_name)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        return f"exports/{folder_name}"
    im = images[0]
    stem = storage.export_filename(p["title"] or "post", pid, ext)[:-len(ext) - 1]
    name = _free_name(stem, "." + ext)
    tmp = config.data_path("exports", f".tmp-{db.new_id()}.{ext}")
    try:
        _save_image(im, tmp, ext)
        tmp.rename(config.DATA_DIR / "exports" / name)
    finally:
        tmp.unlink(missing_ok=True)
    return f"exports/{name}"


def _free_name(stem: str, suffix: str) -> str:
    """A file name in exports/ that is not taken: an earlier file (approved the same day, or
    posted) is never overwritten."""
    n = 1
    name = stem + suffix
    while (config.DATA_DIR / "exports" / name).exists():
        n += 1
        name = f"{stem}-{n}{suffix}"
    return name


def _hash_file(f: Path) -> str:
    h = hashlib.sha256()
    with open(f, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _export_images(path: Path) -> list[Path]:
    if path.is_dir():
        return sorted(f for f in path.iterdir() if f.suffix.lower() in (".png", ".jpg", ".jpeg"))
    return [path] if path.is_file() else []


def _file_hashes(export_file: str) -> list[dict]:
    root = config.DATA_DIR / export_file
    return [{"name": f.name, "sha256": _hash_file(f), "size": f.stat().st_size} for f in _export_images(root)]


LEGACY_NOTE = ("This picture was made before the contact footer was added to every poster. It is kept as it "
               "was, but it is not offered for posting. Open “Check before posting” to make a new version.")
MISSING_NOTE = "The saved picture isn't on this computer. Open “Check before posting” to make it again."
MISSING_POSTED_NOTE = "The posted picture isn't on this computer, so it cannot be downloaded here."
STALE_CONTACTS_NOTE = ("The company phone, email, website or WhatsApp number changed after this post was checked, "
                       "so its picture and caption may show old details. Look at it again and approve it to make a "
                       "new version.")
CHANGED_NOTE = ("The saved picture was changed on this computer after it was checked. Open “Check before "
                "posting” to make it again.")


def _norm_phone(v) -> str:
    d = re.sub(r"\D", "", str(v or ""))
    return d[2:] if d.startswith("00") else d


def _norm_site(v) -> str:
    w = str(v or "").strip().lower()
    w = re.sub(r"^https?://", "", w)
    w = re.sub(r"^www\.", "", w)
    return w.rstrip("/")


def contact_fingerprint(settings: dict) -> dict:
    """The public contact details a customer would use, normalised so that a different way of
    writing the same number or address is not a change."""
    return {"phone": _norm_phone(settings.get("phone")), "email": str(settings.get("email") or "").strip().lower(),
            "website": _norm_site(settings.get("website")), "whatsapp": engine.whatsapp_number(settings)}


def contacts_stale(p: dict, settings: dict | None = None) -> bool:
    """True when an unposted Ready post was checked with different public contact details."""
    if p.get("status") != "ready":
        return False
    review = p.get("review") or {}
    s = settings or db.get_settings()
    if review.get("contacts") is not None:
        return review["contacts"] != contact_fingerprint(s)
    if review.get("render_inputs"):
        # approved before contact fingerprints were stored: any change to what the picture shows counts
        return review["render_inputs"] != render_inputs_key(p, s)
    return False


def needs_recheck(p: dict) -> bool:
    """A Ready post approved before the shared contact footer (no renderer stamp, or an older one)."""
    if p.get("status") != "ready":
        return False
    try:
        rv = int((p.get("review") or {}).get("render_version") or 0)
    except (TypeError, ValueError):
        rv = 0
    return rv < engine.BRANDED_RENDER_VERSION


def export_state(p: dict, verify: bool = False) -> tuple[str | None, str | None]:
    """('current', None) when the saved file(s) can be offered for posting; otherwise a state
    and a plain message. Never redraws anything."""
    if p.get("status") not in ("ready", "posted"):
        return None, None
    if needs_recheck(p):
        return "needs_recheck", LEGACY_NOTE
    if contacts_stale(p):
        return "stale_contacts", STALE_CONTACTS_NOTE
    missing = MISSING_POSTED_NOTE if p["status"] == "posted" else MISSING_NOTE
    if not p.get("export_file"):
        return "missing", missing
    path = (config.DATA_DIR / p["export_file"]).resolve()
    if config.DATA_DIR.resolve() not in path.parents:
        return "missing", missing
    files = _export_images(path)
    stamped = (p.get("review") or {}).get("export_files")
    if not files or (stamped and len(files) < len(stamped)):
        return "missing", missing
    comp = p.get("composition") or {}
    if path.is_dir() and not stamped and len(files) < len(comp.get("slides") or []):
        return "missing", missing
    if verify and stamped:
        by_name = {f.name: f for f in files}
        for want in stamped:
            f = by_name.get(want["name"])
            if not f:
                return "missing", missing
            if f.stat().st_size != want["size"] or _hash_file(f) != want["sha256"]:
                return "changed", CHANGED_NOTE if p["status"] == "ready" else MISSING_POSTED_NOTE
    return "current", None


def _ready_export(pid: str) -> Path:
    """The saved, checked file(s). Never redrawn: a missing, changed or pre-footer file is
    reported instead, so what is downloaded is always exactly what was checked."""
    p = get(pid)
    if not p or p["status"] not in ("ready", "posted") or not p.get("export_file"):
        raise NotReady("Please complete 'Check before posting' first.")
    state, note = export_state(p, verify=True)
    if state != "current":
        raise NotReady(note)
    return (config.DATA_DIR / p["export_file"]).resolve()


def slide_files(pid: str) -> list[Path]:
    return _export_images(_ready_export(pid))


def export_bytes(pid: str) -> tuple[bytes, str, str]:
    """The poster image, or for a swipe post a zip of all the slides."""
    path = _ready_export(pid)
    if path.is_dir():
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
            for f in _export_images(path):
                z.write(f, f"{path.name}/{f.name}")
        return buf.getvalue(), f"{path.name}.zip", "application/zip"
    mime = "image/png" if path.suffix == ".png" else "image/jpeg"
    return path.read_bytes(), path.name, mime


def slide_bytes(pid: str, n: int) -> tuple[bytes, str, str]:
    base = _ready_export(pid)
    files = _export_images(base)
    if not 1 <= n <= len(files):
        raise KeyError(n)
    f = files[n - 1]
    name = f"{base.name}_{f.name}" if base.is_dir() else f.name
    return f.read_bytes(), name, "image/png" if f.suffix == ".png" else "image/jpeg"


VIDEO_CHANGED_NOTE = ("Something that appears on the poster (for example a contact detail, the logo or a picture) "
                      "changed after this post was checked. Open “Check before posting” again, then make the video.")
VIDEO_POSTED_NOTE = "This post was already posted, so its files are kept exactly as they were. The video can't be made again."
VIDEO_UNMATCHED_NOTE = ("This video can't be matched to the checked pictures, so it isn't offered. Any older video "
                        "file is kept on this computer.")


def export_key(p: dict) -> str | None:
    """Identifies one approved export (its file name and the checked hashes); None for files
    saved before hashes were recorded."""
    stamped = (p.get("review") or {}).get("export_files")
    if not p.get("export_file") or not stamped:
        return None
    blob = json.dumps([p["export_file"], stamped], sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()[:12]


def video_path(pid: str) -> Path:
    """Where the video for the post's current approved export lives (it may not exist yet)."""
    p = get(pid) or {}
    key = export_key(p)
    return config.data_path("exports", f"video_{pid}_{key}.mp4" if key else f"video_{pid}.mp4")


def current_video(pid: str) -> Path:
    """The video that belongs to the post's checked export. Raises NotReady (with a plain
    reason) when it must not be offered, FileNotFoundError when none has been made."""
    p = get(pid)
    if not p or p["status"] not in ("ready", "posted"):
        raise NotReady("Please complete 'Check before posting' first.")
    if p["status"] == "ready":
        state, note = export_state(p, verify=True)
        if state != "current":
            raise NotReady(note)
    rec = (p.get("review") or {}).get("video") or {}
    key = export_key(p)
    if not rec or not key or rec.get("export_key") != key:
        if p["status"] == "posted":
            raise NotReady(VIDEO_UNMATCHED_NOTE)
        raise FileNotFoundError(pid)
    f = (config.DATA_DIR / "exports" / str(rec.get("name") or "")).resolve()
    if (config.DATA_DIR / "exports").resolve() not in f.parents or not f.is_file():
        raise FileNotFoundError(pid)
    if f.stat().st_size != rec.get("size") or _hash_file(f) != rec.get("sha256"):
        raise NotReady(VIDEO_UNMATCHED_NOTE)
    return f


def has_video(p: dict) -> bool:
    try:
        current_video(p["id"])
        return True
    except (NotReady, FileNotFoundError, KeyError):
        return False


def make_video(pid: str) -> Path:
    """Short 9:16 video (for Reels / Stories) of a checked post, tied to its checked export."""
    p = get(pid)
    if p and p["status"] == "posted":
        raise NotReady(VIDEO_POSTED_NOTE)
    _ready_export(pid)
    p = get(pid)
    review = dict(p.get("review") or {})
    if review.get("render_inputs") != render_inputs_key(p):
        raise NotReady(VIDEO_CHANGED_NOTE)
    from .render import video
    key = export_key(p)
    out = config.data_path("exports", f"video_{pid}_{key}.mp4")
    tmp = config.data_path("exports", f".tmp-{db.new_id()}.mp4")
    try:
        video.make_video(p["composition"], db.get_settings(), tmp)
        os.replace(tmp, out)
    finally:
        tmp.unlink(missing_ok=True)
    review["video"] = {"name": out.name, "export_key": key, "sha256": _hash_file(out), "size": out.stat().st_size,
                       "made_at": db.now_iso()}
    db.update("posts", "id", pid, {"review": review})
    return out


def downloads_dir() -> Path:
    return Path.home() / "Downloads" / "Golden Era"


def save_to_downloads(pid: str) -> Path:
    """Copy the checked post (slides, caption and video if made) into the laptop's
    Downloads folder, so Meta Business Suite can pick the files directly."""
    base = _ready_export(pid)
    files = _export_images(base)
    p = get(pid)
    folder = downloads_dir() / (base.stem if base.is_file() else base.name)
    folder.mkdir(parents=True, exist_ok=True)
    for f in files:
        shutil.copy2(f, folder / (f.name if base.is_dir() else f.name))
    caption = (p.get("caption") or "").rstrip()
    tags = (p.get("hashtags") or "").strip()
    (folder / "caption.txt").write_text(caption + (f"\n\n{tags}" if tags else "") + "\n", encoding="utf-8")
    try:
        shutil.copy2(current_video(pid), folder / f"{folder.name}.mp4")
    except (NotReady, FileNotFoundError):
        pass                                      # no video, or one that doesn't match: not copied
    return folder


def mark_posted(pid: str, posted_date: str | None) -> dict:
    p = get(pid)
    d = posted_date or date.today().isoformat()
    if p["status"] not in ("ready", "posted"):
        raise NotReady("Please complete 'Check before posting' before marking as posted.")
    if needs_recheck(p):
        raise NotReady(LEGACY_NOTE)
    if p["status"] == "ready" and config.PHONE_MODE:
        # the phone holds no finished pictures: only a post whose complete files the laptop
        # confirmed (for this exact version, at the last sync) can be marked as posted here
        if not laptop_confirmed(p):
            raise NotReady(PHONE_POSTED_NOTE)
    if p["status"] == "ready" and not config.PHONE_MODE:
        # only the checked, complete files can be the ones that were posted (the phone's own copy
        # never holds finished pictures, so it cannot check them; the laptop's files are checked here)
        state, note = export_state(p, verify=True)
        if state != "current":
            raise NotReady(note)
    db.update("posts", "id", pid, {"status": "posted", "posted_date": d, "updated_at": db.now_iso(),
                                   "version": int(p["version"]) + 1})
    return get(pid)


PHONE_POSTED_NOTE = ("The laptop has not confirmed this post's finished picture yet. Open the app on the laptop "
                     "(or connect the phone to it) and mark it as posted there.")


def laptop_confirmed(p: dict) -> bool:
    """Phone side: did the laptop's last snapshot record complete, checked files for this version?"""
    try:
        row = db.one("SELECT version, state FROM laptop_exports WHERE post_id=?", (p["id"],))
    except Exception:            # no snapshot information on this device
        return False
    return bool(row and row["state"] == "current" and int(row["version"]) == int(p["version"]))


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
    want = f"previews/thumb_{pid}_{thumb_key(p)}.jpg"
    if p.get("thumb_file") != want or not (config.DATA_DIR / want).exists():
        refresh_thumb(pid)
        p = get(pid)
    return (config.DATA_DIR / p["thumb_file"]).read_bytes()


def image_to_png_bytes(im: Image.Image) -> bytes:
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()
