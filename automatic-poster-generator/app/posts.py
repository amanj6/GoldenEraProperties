"""Saved posts: drafts, approval checklist, export, calendar and post log."""
from __future__ import annotations

import hashlib
import os
import io
import json
import re
import shutil
import zipfile
from functools import lru_cache
from datetime import date, datetime
from pathlib import Path

from PIL import Image

from . import config, creative, db, permit_qr, permits, storage
from .content import claims, deal_facts, offers, purpose
from .content.checks import checklist_for, developer_checks
from .render import deal_design, engine, proof

EDITABLE = {"title", "category", "composition", "caption", "hashtags", "planned_date", "note", "source"}


class Conflict(Exception):
    pass


class NotReady(Exception):
    pass


class Refused(ValueError):
    """A request tried to set something only the app itself may record."""


# What the app records about checks, approval and saved files. Never accepted from a request.
_APP_REVIEW_KEYS = {"needs_family", "checked", "checked_at", "statement", "export_files", "export_origin",
                    "render_version", "render_inputs", "contacts", "previous_exports", "video", "approved_via",
                    "acknowledgement", "confirmed_on_review", "confirmed_date", "today_item", "deal", "deal_request", "from_deal",
                    "restored", "purpose", "origin"}
_PATCHABLE_REVIEW = {"confirmed_date"}


def client_review(review) -> dict:
    """The review notes a request may bring to a new post, without anything that grants clearance."""
    return {k: v for k, v in (review if isinstance(review, dict) else {}).items()
            if k not in _APP_REVIEW_KEYS and not k.startswith(("family_", "offer_", "claims_"))}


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
    if claims.made_from(row):
        row["review"]["from_deal"] = claims.made_from(row)[0]
    if purpose.origin(row):
        row["review"]["origin"] = purpose.origin(row)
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
        content_changed = any(k in fields for k in ("composition", "caption", "hashtags", "title")) or \
            ("source" in fields and fields["source"] != p["source"])
        if content_changed and p["status"] == "ready":
            fields["status"] = "draft"   # edits after checking need a fresh check
            review = dict(p["review"] or {})
            review.pop("checked", None)
            review.pop("checked_at", None)
            fields["review"] = review
        deal = claims.deal_of(p) or claims.deal_of(p | fields)
        if "composition" in fields and permits.ruled(deal):          # the permit strip and a clean advert's words are never typed in
            fields["composition"] = permits.composed(fields["composition"], deal)
        link = claims.made_from(p) or claims.made_from(p | fields)
        if link and not (p["review"] or {}).get("from_deal"):        # an edit never cuts a post loose from its deal
            fields["review"] = dict(fields.get("review") or p["review"] or {}, from_deal=link[0])
        if purpose.origin(p) and not (p["review"] or {}).get("origin"):        # nor from being one of our listings or services posts
            fields["review"] = dict(fields.get("review") or p["review"] or {}, origin=purpose.origin(p))
        if "review_patch" in data:
            if set(data["review_patch"] or {}) - _PATCHABLE_REVIEW:
                raise Refused("That can only be recorded by doing the check in the app.")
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
    """Move a post to Deleted, or bring it back. Coming back counts as a change for anything not posted yet:
    a check or approval page opened before the deletion no longer fits it (Posted history stays as it was)."""
    with db._lock:                       # never in the middle of an approval
        p = get(pid)
        if not p or bool(p.get("deleted")) == deleted:
            return
        fields = {"deleted": 1 if deleted else 0, "updated_at": db.now_iso()}
        if not deleted and p["status"] != "posted":
            review = p.get("review") or {}
            fields |= {"version": int(p["version"]) + 1, "review": dict(review, restored=int(review.get("restored") or 0) + 1)}
        db.update("posts", "id", pid, fields)


DELETED = "This post is in Deleted posts, so it cannot be used. To use it again, restore it there first (Saved posts → Deleted)."


def refuse_deleted(p: dict | None) -> None:
    """Nothing in Deleted is approved, copied, saved or newly marked as posted. Posted history is kept."""
    if p and p.get("deleted") and p.get("status") != "posted":
        raise NotReady(DELETED)


# What a copy keeps from the original's review: where the content came from and what the user
# confirmed about the source. Everything about approval (checks, reply word, renderer stamp,
# saved files) is left behind so the copy starts as a clean draft with its own reply word.
_COPY_REVIEW_KEYS = ("needs_date", "confirmed_date", "news_date", "help_note", "angle", "art", "purpose", "origin")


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
    deal = claims.deal_of(p)
    if deal:                  # a copy keeps what must still be established, never the approval
        review["deal"] = {k: deal[k] for k in ("asset_id", "sha256", "shown_sha256", "project", "developer", "route", "unsure", "permit_rule",
                                                 "facts", "suggested", "attention") if k in deal}
        if deal.get("reading"):                 # its notes stay; a copy never waits for an answer
            review["deal"]["reading"] = {k: v for k, v in deal["reading"].items() if k != "ask"} | (
                {"state": "manual"} if deal["reading"].get("state") == "asked" else {})
        p["composition"] = permits.composed(p["composition"], review["deal"])       # its permit is confirmed again for the copy
    if (p.get("review") or {}).get("from_deal"):
        review["from_deal"] = p["review"]["from_deal"]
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
    "qr_missing": "The permit QR image is missing. Please add it again.",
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
            "contacts_token": contacts_token(s),
            "blockers": v["blockers"], "advice": v["advice"], "evidence": v["evidence"]}


# ------------------------------------------------------------------ shared validation (R3A)
# One set of checks, run on the pictures that are actually drawn, used by the check screen,
# by approval and by every route that makes a new saved picture. Blockers hold the post;
# advice never does.

BLOCKER_CODES = {"missing_background": "missing_image", "missing_source": "missing_image",
                 "logo_placeholder": "logo_placeholder", "footer_incomplete": "contacts",
                 "footer_too_long": "contacts", "truncated": "truncated", "content_dropped": "content_dropped",
                 "content_omitted": "content_omitted", "trial_background": "trial_background",
                 "qr_missing": "qr_missing", "design_unknown": "design"}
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
    words = wording_hold(p)
    if words:
        add(blockers, words["code"], words["reason"])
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
                    ("truncated", "content_omitted", "content_dropped", "missing_background", "qr_missing") else "") + msg, slide)
            elif w["code"] in ADVICE_CODES:
                add(advice, w["code"], (f"Slide {i}: " if slide else "") + w["message"], slide)
        part = comp["slides"][i - 1] if carousel and i <= len(comp["slides"]) else comp
        if creative.is_scene(part.get("background") or comp.get("background")) and not any(n == "tag" for n, _ in inf.get("boxes") or []):
            add(blockers, "scene", "The words “Illustrative image” are missing from a made-up scene. Choose another design.", slide)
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


# ------------------------------------------------------------- clearance (Milestone 1B)
# One rule for every way a post can reach a customer. It reads only stored data (nothing is drawn),
# and is asked again each time, so an old page, a retry or a copied address cannot get round it.

STALE_PAGE = "This post has changed since this page was opened. Open it again and look at the latest version."
CONTACTS_CHANGED = ("The company contact details were changed after you looked at this post. "
                    "Please look at it again.")


def _own_words(p: dict) -> str:
    """The caption without the lines the app adds itself (reply word, WhatsApp, ORN, photo credits)."""
    s = db.get_settings()
    app_orn = str((p.get("review") or {}).get("approved_orn") or "")
    lines = [ln for ln in (p.get("caption") or "").split("\n")
             if not _app_line(ln, s) and not (app_orn and ln == f"RERA ORN {app_orn}")]
    return _CREDIT_RE.sub("", "\n".join(lines)).strip()


def clearance_fp(p: dict) -> str:
    """Identifies exactly what a person checked: the public words, the artwork (slides, permit QR)
    and the supporting material. App-made caption lines and planning notes do not count."""
    src = {k: v for k, v in (p.get("source") or {}).items() if k not in ("retrieved", "published_display")}
    parts = [p.get("id"), p.get("kind"), p.get("title"), _hashtags_str(p.get("hashtags")).strip(),
             p.get("composition"), _own_words(p), src]
    end = (p.get("review") or {}).get("offer_end")
    if end:
        parts.append({k: v for k, v in end.items() if k != "at"})
    deal = claims.deal_of(p)
    if deal:
        parts.append({"deal": {k: deal.get(k) for k in ("asset_id", "sha256", "project", "developer", "unsure", "route")}
                      | {k: deal[k] for k in ("facts", "attention", "permit", "permit_rule") if deal.get(k)}})      # older deals keep their identity
    for i in claims.made_from(p):       # which check of its deal this post relied on
        d = (get(i) or {}).get("review") or {}
        parts.append({"from_deal": [i, d.get("family_cfp"), d.get("family_checked_at")]})
    blob = json.dumps(parts, sort_keys=True, default=str)
    return hashlib.sha256(blob.encode()).hexdigest()[:24]


def cleared(p: dict) -> bool:
    """A person did this post's specific checks, for exactly this content."""
    r = p.get("review") or {}
    done = set(r.get("family_checked") or [])
    return bool(done) and r.get("family_cfp") == clearance_fp(p) and \
        (not claims.is_developer(p) or developer_checks(claims.deal_of(p)) <= done)     # generic ticks never clear a deal


def _hold(code: str, reason: str, action: str) -> dict:
    return {"code": code, "reason": reason, "action": action}


DEV_REASON = ("The app cannot read the flyer. Please compare it with the original: agent names, phone numbers or QR "
              "codes, broker-only lines, prices, offer dates and permission.")
PROMISE_REASON = "{where}: “{text}” reads as a no-risk promise. No investment is without risk, so please change these words."
SUPPORT_REASON = "{where}: “{text}” needs a source to compare it with. Add the source, or take the claim out."
FIGURES_REASON = "{where}: “{text}” has not been compared with its source for this version. Please check it."
DEV_AGAIN = "This deal’s finished picture can no longer be used. Check the deal again to make a new one."


def support(p: dict) -> dict | None:
    """The material a person can compare this post's claims with, or None. A tick never replaces it."""
    src = p.get("source") or {}
    if claims.is_developer(p):
        terms = ((p.get("review") or {}).get("offer_end") or {}).get("terms_asset")
        need = [terms] if terms else claims.flyers(p)
        files = [a for a in (db.one("SELECT * FROM assets WHERE id=?", (i,)) for i in need) if a and storage.asset_path(a).is_file()]
        return {"kind": "original", "asset_id": need[0], "assets": need} if need and len(files) == len(need) else None
    for s in [src] + list(src.get("stories") or []):
        if re.match(r"https?://[^\s/]+\.[^\s/]+", str((s or {}).get("url") or "").strip(), re.I):
            return {"kind": "link", "url": s["url"].strip()}
    parent = get(src["from_post"]) if src.get("from_post") else None
    return support(parent) if parent and claims.is_developer(parent) else None


ENDED_REASON = "This offer ended on {when}. To use it again, add the developer’s current terms and the new end date."
ENDS_REASON = "Nobody has recorded yet when this offer ends."
LAPSED_REASON = "This flyer’s offer has ended before. Check this post against the developer’s current terms."
URGENT_REASON = "The words say “{text}”, so this offer needs its real end date."


def offer_hold(p: dict) -> dict | None:
    """An offer needs a known, current end (or a person's answer that none is stated)."""
    o = (p.get("review") or {}).get("offer_end") or {}
    if not claims.is_offer(p):
        return None
    if offers.ended(o):
        return _hold("expired", ENDED_REASON.format(when=offers.label(o)), "Add current terms")
    if o.get("choice") == "none":
        words = claims.urgent(p)
        if words:
            return _hold("expiry", URGENT_REASON.format(text=words), "Confirm expiry")
    elif not offers.ends_at(o):
        return _hold("expiry", ENDS_REASON, "Confirm expiry")
    lapse = offer_lapse(p)          # the same flyer ended (or was renewed) on another post
    if lapse and not current_terms(p, o.get("terms_asset"), lapse) and \
            (o["choice"] == "none" or not o.get("at") or datetime.fromisoformat(o["at"]) >= lapse):
        return _hold("expiry", LAPSED_REASON, "Confirm expiry")
    return None


def _same_file(a: str, b: str) -> bool:
    """Is this the same developer file, also when it was uploaded twice?"""
    if a == b:
        return True
    x, y = (config.DATA_DIR / "originals" / f"upload_{i}.bin" for i in (a, b))
    return x.is_file() and y.is_file() and x.stat().st_size == y.stat().st_size and x.read_bytes() == y.read_bytes()


def _shared(a: list, b: list) -> bool:
    return any(_same_file(x, y) for x in a for y in b)


def _offer_files(p: dict) -> list[str]:
    """The flyers this offer rests on; a teaser rests on the deal it was made from."""
    parent = get((p.get("source") or {}).get("from_post") or "")
    return claims.flyers(p) + (claims.flyers(parent) if parent else [])


def _end(p: dict) -> dict:
    return (p.get("review") or {}).get("offer_end") or {}


def offer_lapse(p: dict) -> datetime | None:
    """When this offer last ended, on this post or on another one that used the same developer file. A
    renewal, a copy, a second upload or "not sure" in between does not make an old flyer current again."""
    mine, found = _offer_files(p), []
    kin = (p.get("id"), (p.get("source") or {}).get("from_post"), (p.get("review") or {}).get("from_deal"))
    for q in db.query("SELECT * FROM posts WHERE json_extract(review,'$.offer_end.terms_asset') IS NOT NULL OR "
                      "json_extract(review,'$.offer_end.lapsed') IS NOT NULL OR json_extract(review,'$.offer_end.date') <= ?",
                      (offers.now().date().isoformat(),)):
        end = _end(q)
        terms = end.get("terms_asset")
        same = q["id"] in kin or _shared(mine, _offer_files(q))
        if offers.ended(end) and (same or (terms and _shared(mine, [terms]))):
            found.append(offers.ends_at(end))
        if same and (end.get("lapsed") or terms):       # its flyer had ended before these terms arrived
            a = None if end.get("lapsed") else db.one("SELECT created_at FROM assets WHERE id=?", (terms,))
            if end.get("lapsed") or a:
                found.append(datetime.fromisoformat(end.get("lapsed") or a["created_at"]))
    return max(found) if found else None


def current_terms(p: dict, asset_id: str | None, lapse: datetime) -> bool:
    """Was this file added after the offer ended, and is it something other than the old flyer?"""
    a = db.one("SELECT * FROM assets WHERE id=? AND kind='developer_original'", (asset_id or "",))
    return bool(a and storage.asset_path(a).is_file() and datetime.fromisoformat(a["created_at"]) >= lapse.replace(microsecond=0)
                and not _shared([asset_id], _offer_files(p)))


def offer_known(p: dict, lapse: datetime | None) -> dict:
    """What people already recorded for this developer material, so a copy need not start again:
    {"terms": the current terms to compare with, "dated": another post's end date for the same material}."""
    mine, terms = _offer_files(p), _end(p).get("terms_asset")
    others = [q for q in db.query("SELECT * FROM posts WHERE deleted=0 AND json_extract(review,'$.offer_end.choice') = 'date' "
                                  "ORDER BY json_extract(review,'$.offer_end.at') DESC")
              if q["id"] != p.get("id") and not offers.ended(_end(q))]
    if lapse and not current_terms(p, terms, lapse):
        terms = next((_end(q)["terms_asset"] for q in others if _shared(mine, _offer_files(q))
                      and current_terms(p, _end(q).get("terms_asset"), lapse)), None)
    basis = [terms] if terms else mine
    dated = next((_end(q) for q in others
                  if _shared(basis, [_end(q)["terms_asset"]] if _end(q).get("terms_asset") else _offer_files(q))), None)
    return {"terms": terms, "dated": dated}


def offer_renewing(p: dict) -> bool:
    """Is this deal's artwork older than its current terms? Then a person must match the two."""
    return bool(_end(p).get("terms_asset") or offer_lapse(p))


def offer_answer(p: dict, raw) -> dict:
    """The end of the offer as answered now, ready to store. Raises ValueError with a plain message."""
    old = _end(p)
    raw = old if raw is None else raw if isinstance(raw, dict) else {}
    o = offers.read(raw)
    lapse = offer_lapse(p)
    known = offer_known(p, lapse)
    terms = (raw.get("terms_asset") or known["terms"]) if lapse else old.get("terms_asset")
    if o["choice"] != "unsure":
        if lapse and not current_terms(p, terms, lapse):
            raise ValueError("This offer has ended before. Add the developer’s current terms (a new flyer, screenshot or photo) first.")
        words = claims.urgent(p) if o["choice"] == "none" else None
        if words:
            raise ValueError(URGENT_REASON.format(text=words))
        if o["choice"] == "none" and known["dated"] and terms == known["terms"]:
            raise ValueError(f"The same developer material is recorded on another post as ending on {offers.label(known['dated'])}. "
                             "Enter that date, or correct the other post first.")
    if lapse:
        o["lapsed"] = lapse.isoformat()          # stays with the flyer through renewals and copies
    if terms:
        o["terms_asset"] = terms
    return o | {"at": db.now_iso()}


def wording_hold(p: dict) -> dict | None:
    """Words that may not go out as they are: a no-risk promise, or a claim with nothing to compare it with."""
    found = claims.find(p)
    if found["promises"]:
        return _hold("promise", PROMISE_REASON.format(**found["promises"][0]), "Fix the wording")
    if found["compare"] and not support(p):
        return _hold("source", SUPPORT_REASON.format(**found["compare"][0]), "Add source")
    return None


DEAL_ACTION = "Check this deal"
DEAL_NAMES = "Add the project and developer names, as they appear on the developer’s original."
DEAL_ORIGINAL = "The developer’s original for this deal is missing or is not the one it was started with."
DEAL_COMPARE = "Compare our advert with the developer’s original, then approve it."
DEAL_ROUTE = "Finish this deal on its own screen, under Developer deals."
UNSURE_WORDS = {"expiry": "when the offer ends", "permit": "the advert permit"}


def deal_route(p: dict) -> str | None:
    """How a one-picture deal is approved: "direct" (its own screen), "standard" (moved to the usual steps),
    or None for every other post."""
    d = claims.deal_of(p)
    return (d.get("route") or "direct") if d else None


def deal_original(d: dict, full: bool = True) -> bool:
    """Is the uploaded original still there and (full) exactly the file this deal was started with?"""
    a = db.one("SELECT * FROM assets WHERE id=? AND kind='developer_original'", (d.get("asset_id") or "",))
    if not a:
        return False
    raw, shown = config.DATA_DIR / "originals" / f"upload_{a['id']}.bin", storage.asset_path(a)
    if not raw.is_file() or not shown.is_file():
        return False
    return not full or (_hash_file(raw) == d.get("sha256") and _hash_file(shown) == d.get("shown_sha256"))


PARENT_PERMIT = ("This post promotes a project, so it needs its own advert permit, and the app cannot add one here yet. "
                 "Use the deal itself, or make a copy of the deal.")
PARENT_COMPARE = "Compare this post with the deal it was made from, then tick the checks."
PARENT_GONE = "The deal this post was made from was removed, so this post cannot be used. Remove it too."
MATERIAL = "The developer’s original is missing or has changed since it was checked. Compare it again."


def parent_hold(p: dict, ended_ok: bool = False, seen: tuple = ()) -> dict | None:
    """A post that promotes a deal may be used only while that deal itself is checked, unchanged and current."""
    for i in claims.made_from(p):
        q = get(i)
        if not q or q.get("deleted") or i in seen:
            return _hold("parent", PARENT_GONE, "See why")
        if not claims.is_offer(q):
            continue
        return _hold("parent", PARENT_PERMIT, "See why") | {"deal": i}
    return None


@lru_cache(maxsize=256)
def _known_hash(path: str, size: int, mtime: int) -> str:
    return _hash_file(Path(path))


def _own_material(p: dict, fresh: bool = False) -> dict:
    """The developer files behind this post, as exact fingerprints: {asset: [uploaded file, picture shown]}, None
    for a file that is not there. fresh reads every byte again instead of trusting an unchanged size and time."""
    out = {}
    for i in dict.fromkeys([*claims.flyers(p), _end(p).get("terms_asset")]):
        a = db.one("SELECT * FROM assets WHERE id=?", (i,)) if i else None
        if i:
            files = [config.DATA_DIR / "originals" / f"upload_{i}.bin", storage.asset_path(a) if a else None]
            out[i] = [None if not f or not f.is_file() else _hash_file(f) if fresh else
                      _known_hash(str(f), f.stat().st_size, f.stat().st_mtime_ns) for f in files]
    return out


def material(p: dict, fresh: bool = False) -> dict:
    """The same, with the files of the deals this post was made from: what a person compares it with."""
    out = {}
    for q in [get(i) for i in claims.made_from(p)] + [p]:
        out |= _own_material(q, fresh) if q else {}
    return out


def material_ok(p: dict) -> bool:
    """Is everything here to compare with, and are the deals behind this post still on the files checked there?"""
    for q in filter(None, (get(i) for i in claims.made_from(p))):
        was = (q.get("review") or {}).get("family_files")
        if was and was != _own_material(q, fresh=True):
            return False
    return all(None not in files for files in material(p, fresh=True).values())


ATTENTION = {"cover": "The picture seems to show another agent’s details or wording meant for agents. Cover or crop that part first.",
             "unsuitable": "The picture may not be one clear property offer. Crop it to one offer first, or start again with another flyer."}
CONFIRM = "Something on this picture still needs your answer. Look at our finished advert, then tick what was noticed."
FINDINGS = "findings"        # the check that names what a reading noticed (content/checks.py)


def deal_attention(p: dict, d: dict) -> str | None:
    """A reading noticed something customers must not see. Only a person ends this, by answering that very finding
    together with every other check, for exactly this content. A cover or crop alone never does."""
    a = d.get("attention") or {}
    if not a or (cleared(p) and FINDINGS in ((p.get("review") or {}).get("family_checked") or [])):
        return None
    return a.get("kind") or "cover"


def attention_open(p: dict, d: dict) -> bool:
    """May the finding be answered on the deal's own screen? Only once more of the picture is hidden than when it
    was read. That is no proof of anything: it only allows the question. The usual steps can always ask it."""
    a = d.get("attention") or {}
    comp = p.get("composition") or {}
    alone = comp.get("style") == "clean" and set(comp.get("picture") or {}) != set("xywh")     # nothing of the flyer is shown
    return alone or _hides_more(a.get("artwork") or {}, artwork(comp))


def attention_reason(p: dict, d: dict) -> str | None:
    look = deal_attention(p, d)
    return look and (CONFIRM if deal_route(p) == "standard" or attention_open(p, d) else ATTENTION.get(look, ATTENTION["cover"]))


def artwork(comp: dict) -> dict:
    """What is hidden of the flyer: covered boxes [left, top, right, bottom] and where the bottom is cut off."""
    boxes = []
    for b in comp.get("patches") or []:
        try:
            x, y, w, h = (float(b.get(k) or 0) for k in "xywh")
        except (AttributeError, TypeError, ValueError):
            continue                          # a box that cannot be drawn hides nothing
        boxes.append([round(max(0.0, min(1.0, v)), 4) for v in (x, y, x + w, y + h)])
    cut = comp.get("cut_bottom")
    cut = float(cut) if isinstance(cut, (int, float)) and cut else 1.0
    return {"boxes": boxes, "cut": round(max(0.5, min(1.0, cut)), 4)}


def _hides_more(old: dict, new: dict) -> bool:
    """Is everything that was hidden still hidden, and something more as well? Moving an old cover is not enough."""
    was, cut_was, cut = old.get("boxes") or [], old.get("cut", 1.0), new["cut"]
    inside = lambda b, c: c[0] <= b[0] and c[1] <= b[1] and c[2] >= b[2] and c[3] >= b[3]      # noqa: E731
    kept = cut <= cut_was and all(b[1] >= cut or any(inside(b, c) for c in new["boxes"]) for b in was)
    added = [c for c in new["boxes"] if c[2] > c[0] and c[3] > c[1] and c[1] < cut and not any(inside(c, b) for b in was)]
    return kept and (cut < cut_was or bool(added))


PERMIT_ACTION = "Settle the permit"


def permit_hold(p: dict, d: dict | None, ended_ok: bool = False) -> dict | None:
    why = permits.hold(p, d, _own_words(p), ended_ok)
    return _hold(*why, PERMIT_ACTION) if why else None


def purpose_hold(p: dict) -> dict | None:
    """A regular post that is really an advert for a property, or for our own services, has to wait (content/purpose.py)."""
    if claims.is_developer(p) or claims.made_from(p) or claims.deal_of(p):
        return None
    why = purpose.hold(p, _own_words(p))
    return _hold(*why) if why else None


def set_purpose(pid: str, body: dict) -> dict:
    """What a person says this post is for. It belongs to exactly these words, and never turns an advert into a guide."""
    kind = body.get("kind")
    with db._lock:
        p = get(pid)
        if not p or p.get("deleted"):
            raise KeyError(pid)
        if kind not in purpose.KINDS or p["status"] == "posted":
            raise Refused("Choose: general information, a specific property, or not sure.")
        if not same_version(p, body.get("version")):
            raise Conflict(STALE_PAGE)
        h = purpose_hold(p)
        if not h or h["code"] != "purpose":
            raise Refused(h["reason"] if h else "There is nothing to answer for this post.")
        r = dict(p.get("review") or {}, purpose={"kind": kind, "key": purpose.key(p, _own_words(p)), "at": db.now_iso()})
        if kind == "general":
            still = purpose_hold(p | {"review": r})
            if still:
                raise Refused(still["reason"])
        db.update("posts", "id", pid, {"review": r, "version": int(p["version"]) + 1, "updated_at": db.now_iso()})
        return get(pid)


def deal_hold(p: dict, deal: bool = False, ended_ok: bool = False) -> dict | None:
    """What a one-picture deal still needs, on every route and whether or not the new screen is switched on.
    deal is True only inside that screen's own approval."""
    d = claims.deal_of(p)
    if not d:
        return None
    if d.get("asset_id") not in claims.flyers(p) or (p.get("status") == "draft" and not deal_original(d, full=False)):
        return _hold("original", DEAL_ORIGINAL, DEAL_ACTION)
    if not (d.get("project") and d.get("developer")):
        return _hold("names", DEAL_NAMES, DEAL_ACTION)
    unsure = [UNSURE_WORDS[k] for k in UNSURE_WORDS if (d.get("unsure") or {}).get(k)]
    if unsure:
        return _hold("unsure", f"Someone was not sure about {' and '.join(unsure)}. Find out, then check the deal.", DEAL_ACTION)
    look = deal_attention(p, d)
    if look:
        return _hold(look, attention_reason(p, d), DEAL_ACTION)
    end = _end(p)
    apart = deal_facts.differs(d["project"], d["developer"], d.get("facts"), _own_words(p), end.get("date") if end.get("choice") == "date" else None)
    if apart:
        return _hold("differs", apart, DEAL_ACTION)
    permit = permit_hold(p, d, ended_ok)
    if permit:
        return permit
    if p.get("status") == "draft" and deal_route(p) == "direct" and not deal:
        return _hold("deal", DEAL_COMPARE, DEAL_ACTION)
    return None


def clearance_hold(p: dict | None, ended_ok: bool = False, deal: bool = False, seen: tuple = ()) -> dict | None:
    """Why this unposted post may not be approved or released now ({code, reason, action}), or None.
    ended_ok is only for recording that it was posted while the offer was still open."""
    if not p or p.get("status") not in ("draft", "ready"):
        return None
    use = purpose_hold(p)
    if use:                        # nothing else on this post matters before that
        return use
    h = wording_hold(p)
    art = creative.hold(p, ended_ok)
    if art:
        return h or _hold(*art, creative.ACTION)
    fp = clearance_fp(p)
    compared = (p.get("review") or {}).get("claims_cfp") == fp
    if h and h["code"] == "source" and p["status"] == "ready" and (compared or cleared(p)):
        h = None                       # compared before approval; losing the file later does not undo that
    offer = offer_hold(p)
    if offer and offer["code"] == "expired":
        if not ended_ok:
            return h or offer
        offer = None
    own = deal_hold(p, deal, ended_ok) or (None if claims.deal_of(p) else permit_hold(p, None))
    if own:
        return h or own
    parent = parent_hold(p, ended_ok, seen)
    if parent and parent["reason"] == PARENT_PERMIT:                    # nothing done on this post itself would help
        return parent | {"parent": parent["reason"]}
    if parent:                     # its own problem is named first, but the deal has to be finished before it
        return parent | (h or offer or {}) | {"parent": parent["reason"]}
    if claims.is_developer(p) and not ((p.get("review") or {}).get("family_verified") and cleared(p)):
        return h or _hold("deal", DEV_REASON, "Check price and contacts")
    if claims.made_from(p) and not cleared(p):            # also after that deal was checked again
        return h or offer or _hold("deal", PARENT_COMPARE, "Check this post")
    if p["status"] == "draft" and (claims.is_developer(p) or claims.made_from(p)) and \
            (p.get("review") or {}).get("family_files") != material(p):
        return h or offer or _hold("original", MATERIAL, "Check the original again")
    if h or offer:
        return h or offer
    if p["status"] == "ready" and not claims.is_developer(p):
        found = claims.find(p)["compare"]
        if found and not compared:
            return _hold("figures", FIGURES_REASON.format(**found[0]), "Check the figures")
    return None


def unfinished(p: dict | None) -> dict | None:
    """What a draft still needs before anyone can review it for posting, or None."""
    h = clearance_hold(p)
    if h or not p or p.get("status") != "draft":
        return h
    if not (p.get("caption") or "").strip():
        return _hold("words", "The caption is empty.", "Finish the words")
    if _PLACEHOLDER.search(p.get("caption") or "") or any(_PLACEHOLDER.search(v) for v in _text_values(p.get("composition") or {})):
        return _hold("words", "Some words still have a [placeholder] to replace.", "Finish the words")
    r = p.get("review") or {}
    if r.get("needs_date") and not r.get("confirmed_date"):
        return _hold("date", "The date of the news story is unknown. Add it from the article.", "Add the date")
    return None


def release_token(p: dict) -> str:
    """Identifies the approved content on a page, so a copy or download from an old page is noticed.
    Planning a day or writing a note does not change it."""
    blob = json.dumps([clearance_fp(p), p.get("caption"), p.get("hashtags"), p.get("export_file"),
                       (p.get("review") or {}).get("export_files")], sort_keys=True, default=str)
    return hashlib.sha256(blob.encode()).hexdigest()[:20]


def check_release(p: dict | None, token: str | None = None, ended_ok: bool = False) -> None:
    """Raise unless this exact approved content may be given to a customer at this moment."""
    refuse_deleted(p)
    if not p or p["status"] not in ("ready", "posted"):
        raise NotReady("This post is not approved. Finish its checks and approve it first.")
    if token is not None and token != release_token(p):
        raise Conflict(STALE_PAGE)
    h = clearance_hold(p, ended_ok)
    if h:
        raise NotReady(h["reason"] + " Nothing was copied or saved.")


def caption_text(pid: str, token: str | None = None, draft: bool = False) -> str:
    """The caption to paste, checked at the moment of copying."""
    p = get(pid)
    refuse_deleted(p)
    if draft and p and p["status"] == "draft":
        h = clearance_hold(p)
        if h:
            raise NotReady(h["reason"])
    elif p and p["status"] == "posted":
        check_release(p, token or "")
    else:
        if not p or p["status"] != "ready" or not token:
            raise Conflict(STALE_PAGE)
        _ready_export(pid, token)
    return (p.get("caption") or "") + (f"\n\n{p['hashtags']}" if p.get("hashtags") else "")


def approve(pid: str, checked: list[str], confirmed_date: str | None = None, version: int | None = None,
            contacts: str | None = None, deal: bool = False) -> dict:
    """Approve one post. With version, only if the post is still the one that was on the screen; with
    contacts (a contacts_token), only if the company contact details are still the ones shown there.
    deal is set only by a one-picture deal's own screen (app/deals.py); no other route approves those."""
    with db._lock:
        if contacts is not None and contacts != contacts_token():
            raise Conflict(CONTACTS_CHANGED)
        return _approve(pid, checked, confirmed_date, version, deal)


def same_version(p: dict, version) -> bool:
    try:
        return int(version) == int(p["version"])
    except (TypeError, ValueError):
        return False


def _approve(pid: str, checked: list[str], confirmed_date: str | None, version: int | None, deal: bool = False) -> dict:
    p = get(pid)
    if not p:
        raise KeyError(pid)
    refuse_deleted(p)
    if version is not None and not same_version(p, version):
        raise Conflict(STALE_PAGE)
    if not deal and p["status"] != "posted" and deal_route(p) == "direct":
        raise NotReady((clearance_hold(p) or {}).get("reason") or DEAL_ROUTE)
    h = clearance_hold(p, deal=deal)
    if h:
        raise NotReady(h["reason"])
    if p["status"] == "posted":
        raise NotReady("This post was already posted, so its picture is kept exactly as it was. "
                       "To change it, make a copy (Saved posts → Duplicate).")
    if (claims.is_developer(p) or claims.made_from(p)) and (p.get("review") or {}).get("family_files") != material(p, fresh=True):
        raise NotReady(MATERIAL)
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
    try:
        if p.get("export_file") and p["export_file"] != export_file:
            # the earlier file (for example one made before the contact footer) is kept, not replaced
            review["previous_exports"] = (review.get("previous_exports") or []) + [
                {"file": p["export_file"], "render_version": review.get("render_version"),
                 "checked_at": review.get("checked_at") if p["status"] == "ready" else None}]
        review["render_version"] = engine.RENDER_VERSION
        review["export_files"] = _file_hashes(export_file)
        review["render_inputs"] = render_inputs_key(p)
        review["contacts"] = contact_fingerprint(db.get_settings())
        if claims.find(p)["compare"]:
            review["claims_cfp"] = clearance_fp(p)    # a person compared these claims with their source just now
        review["approved_orn"] = str(db.get_settings().get("orn") or "").strip()
        review.pop("video", None)                     # a video belongs to one approved export
        db.update("posts", "id", pid, {"review": review, "status": "ready",
                                       "export_file": export_file, "updated_at": db.now_iso(),
                                       "caption": final_caption({**p, "review": review}),
                                       "version": int(p["version"]) + 1})
    except BaseException:
        drop_export(export_file)          # never leave a finished picture that no approval owns
        raise
    return get(pid)


def drop_export(export_file: str | None) -> None:
    """Remove the picture of an approval that did not finish. Saved names are never reused, so this can
    only be that attempt's own new file."""
    path = (config.DATA_DIR / (export_file or "-")).resolve()
    if (config.DATA_DIR / "exports").resolve() not in path.parents:
        return
    if path.is_dir():
        shutil.rmtree(path, ignore_errors=True)
    else:
        path.unlink(missing_ok=True)


def _save_image(im: Image.Image, path: Path, ext: str) -> None:
    if ext == "png":
        im.save(path, "PNG", optimize=True)
    else:
        im.save(path, "JPEG", quality=95, subsampling=0)


def check_words(p: dict, im: Image.Image) -> None:
    """Every line a property advert must show, looked for on the finished picture itself. Raises proof.NotShown."""
    d = claims.deal_of(p)
    if permits.ruled(d):
        proof.check(im, p["composition"], permits.shown(d), db.get_settings())


def _read_back(p: dict, path: Path, info: dict) -> None:
    """The very file that would be posted is looked at again: the permit's QR code, and on a clean advert every detail of
    the deal and its property picture. Unreadable, not the same, or not checkable here: not saved."""
    comp, d = p["composition"], claims.deal_of(p)
    try:
        with Image.open(path) as im:
            permits.check_picture(im, d)
            check_words(p, im)
            if d and comp.get("style") == "clean":
                deal_design.verify(im.convert("RGB"), comp, info, {"project": d.get("project"), "developer": d.get("developer")} | (d.get("facts") or {}))
    except (permit_qr.QrError, deal_design.DesignError, proof.NotShown) as e:
        raise NotReady(str(e)) from e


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
        _read_back(p, tmp, info)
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


def contacts_token(settings: dict | None = None) -> str:
    """Which public contact details a person was shown. A Keep or an approval counts only for these."""
    blob = json.dumps(contact_fingerprint(settings or db.get_settings()), sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()[:20]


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


def _ready_export(pid: str, token: str | None = None) -> Path:
    """The saved, checked file(s). Never redrawn: a missing, changed or pre-footer file is
    reported instead, so what is downloaded is always exactly what was checked."""
    p = get(pid)
    if not p or p["status"] not in ("ready", "posted") or not p.get("export_file"):
        raise NotReady("Please complete 'Check before posting' first.")
    check_release(p, token)
    state, note = export_state(p, verify=True)
    if state != "current":
        raise NotReady(note)
    return (config.DATA_DIR / p["export_file"]).resolve()


def slide_files(pid: str) -> list[Path]:
    return _export_images(_ready_export(pid))


def export_bytes(pid: str, token: str | None = None) -> tuple[bytes, str, str]:
    """The poster image, or for a swipe post a zip of all the slides."""
    path = _ready_export(pid, token)
    if path.is_dir():
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
            for f in _export_images(path):
                z.write(f, f"{path.name}/{f.name}")
        return buf.getvalue(), f"{path.name}.zip", "application/zip"
    mime = "image/png" if path.suffix == ".png" else "image/jpeg"
    return path.read_bytes(), path.name, mime


def slide_bytes(pid: str, n: int, token: str | None = None) -> tuple[bytes, str, str]:
    base = _ready_export(pid, token)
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


def current_video(pid: str, token: str | None = None) -> Path:
    """The video that belongs to the post's checked export. Raises NotReady (with a plain
    reason) when it must not be offered, FileNotFoundError when none has been made."""
    p = get(pid)
    if not p or p["status"] not in ("ready", "posted"):
        raise NotReady("Please complete 'Check before posting' first.")
    check_release(p, token)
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


def make_video(pid: str, token: str | None = None) -> Path:
    """Short 9:16 video (for Reels / Stories) of a checked post, tied to its checked export."""
    p = get(pid)
    if p and p["status"] == "posted":
        raise NotReady(VIDEO_POSTED_NOTE)
    _ready_export(pid, token)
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
        with db._lock:                   # drawing takes a while: the post may have been deleted or changed since
            _ready_export(pid, token)
            p = get(pid)
            if export_key(p) != key:
                raise NotReady(VIDEO_CHANGED_NOTE)
            os.replace(tmp, out)
            made = {"name": out.name, "export_key": key, "sha256": _hash_file(out), "size": out.stat().st_size, "made_at": db.now_iso()}
            db.update("posts", "id", pid, {"review": dict(p.get("review") or {}, video=made)})
    finally:
        tmp.unlink(missing_ok=True)
    return out


def downloads_dir() -> Path:
    return Path.home() / "Downloads" / "Golden Era"


def save_to_downloads(pid: str, token: str | None = None) -> Path:
    """Copy the checked post (slides, caption and video if made) into the laptop's
    Downloads folder, so Meta Business Suite can pick the files directly."""
    with db._lock:                   # the pictures and the caption always belong to the same approval
        return _save_to_downloads(pid, token)


def _save_to_downloads(pid: str, token: str | None) -> Path:
    base = _ready_export(pid, token)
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


def mark_posted(pid: str, posted_date: str | None, token: str | None = None, before_end: bool = False) -> dict:
    with db._lock:
        return _mark_posted(pid, posted_date, token, before_end)


def _mark_posted(pid: str, posted_date: str | None, token: str | None, before_end: bool) -> dict:
    p = get(pid)
    d = posted_date or date.today().isoformat()
    if p["status"] not in ("ready", "posted"):
        raise NotReady("Please complete 'Check before posting' before marking as posted.")
    end = (p.get("review") or {}).get("offer_end") or {}
    lasts = [x for x in (end["date"] if offers.ended(end) else None, permits.last_day(claims.deal_of(p))) if x]
    was_open = before_end is True and bool(lasts and posted_date) and posted_date <= min(lasts)
    check_release(p, token, ended_ok=was_open)
    first = permits.first_day(claims.deal_of(p)) if p["status"] == "ready" else None
    if first and d < first:
        raise NotReady(f"The advert permit began on {permits.day(first)}, so this advert cannot have been posted before then. Check the date.")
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
