"""'Someone got in touch': a 3-tap log of enquiries, optionally linked to the post they
mentioned (by tapping it, or by the reply word from the caption). Only what the user types
in; the app has no access to Instagram's own statistics."""
from __future__ import annotations

from . import db
from .content.pillars import PILLARS, format_of, pillar_of

CHANNELS = {"whatsapp": "WhatsApp", "call": "Phone call", "dm": "Instagram / Facebook message",
            "walkin": "In person", "other": "Other"}
WHO = {"buyer": "Buyer", "tenant": "Tenant", "landlord": "Landlord or seller", "investor": "Investor",
       "other": "Not sure"}


class Invalid(ValueError):
    pass


def posts_with_code(code: str) -> list[dict]:
    """Every post (any age, deleted ones too) that was given this reply word."""
    code = (code or "").strip().upper().strip("“”\"' ")
    if not code:
        return []
    return [{"id": p["id"], "title": p["title"], "status": p["status"], "deleted": bool(p["deleted"])}
            for p in db.query("SELECT id, title, status, deleted, review FROM posts ORDER BY created_at DESC")
            if str((p["review"] or {}).get("cta_code") or "").upper() == code]


def find_post_by_code(code: str) -> dict | None:
    """The post a reply word belongs to, only when that is certain: exactly one post has the
    word and it was checked or posted. Two or more posts with the same word (copies made before
    copies got their own word) are ambiguous, and a draft is never counted automatically."""
    matches = posts_with_code(code)
    if len(matches) == 1 and matches[0]["status"] in ("ready", "posted"):
        return matches[0]
    return None


def add(data: dict) -> dict:
    channel = data.get("channel") or "other"
    who = data.get("who") or "other"
    if channel not in CHANNELS or who not in WHO:
        raise Invalid("Please choose how they got in touch and who they are.")
    post_id = data.get("post_id") or None
    candidates: list[dict] = []
    if not post_id and data.get("code"):
        p = find_post_by_code(data["code"])
        post_id = p["id"] if p else None
        if not p:
            candidates = posts_with_code(data["code"])
    if post_id and not db.one("SELECT id FROM posts WHERE id=?", (post_id,)):
        post_id = None
    row = {"id": db.new_id(), "created_at": db.now_iso(), "post_id": post_id, "channel": channel, "who": who,
           "code": (data.get("code") or "").strip().upper()[:30], "note": (data.get("note") or "").strip()[:300],
           "deleted": 0}
    db.insert("enquiries", row)
    out = dict(row)
    if candidates:
        out["candidates"] = candidates
        out["match_note"] = (f"The word {row['code']} matches {len(candidates)} posts, so it was noted without a post. "
                             "Tap the post they meant if you know it." if len(candidates) > 1 else
                             f"The word {row['code']} belongs to a post that was never checked, so it was noted "
                             "without a post.")
    return out


def delete(eid: str) -> None:
    db.execute("UPDATE enquiries SET deleted=1 WHERE id=?", (eid,))


def recent(n: int = 10) -> list[dict]:
    return db.query("SELECT e.*, p.title AS post_title FROM enquiries e LEFT JOIN posts p ON p.id=e.post_id "
                    "WHERE e.deleted=0 ORDER BY e.created_at DESC LIMIT ?", (n,))


def summary() -> dict:
    rows = db.query("SELECT e.channel, e.who, p.id AS pid, p.category, p.composition, p.kind, p.topic_id FROM enquiries e "
                    "LEFT JOIN posts p ON p.id=e.post_id WHERE e.deleted=0")
    by_pillar: dict[str, int] = {}
    by_format: dict[str, int] = {}
    by_channel: dict[str, int] = {}
    by_who: dict[str, int] = {}
    unknown = 0
    for r in rows:
        by_channel[r["channel"]] = by_channel.get(r["channel"], 0) + 1
        by_who[r["who"]] = by_who.get(r["who"], 0) + 1
        if not r["pid"]:
            unknown += 1
            continue
        post = {"category": r["category"], "composition": r["composition"], "kind": r["kind"], "topic_id": r["topic_id"]}
        pl, fm = pillar_of(post), format_of(post)
        by_pillar[pl] = by_pillar.get(pl, 0) + 1
        by_format[fm] = by_format.get(fm, 0) + 1
    posted = db.query("SELECT category, composition, kind, topic_id FROM posts WHERE deleted=0 AND status='posted'")
    posts_by_pillar: dict[str, int] = {}
    for p in posted:
        pl = pillar_of(p)
        posts_by_pillar[pl] = posts_by_pillar.get(pl, 0) + 1
    return {"total": len(rows), "unknown_post": unknown, "by_pillar": by_pillar, "posts_by_pillar": posts_by_pillar,
            "by_format": by_format, "by_channel": by_channel, "by_who": by_who,
            "labels": {"pillars": PILLARS, "channels": CHANNELS, "who": WHO}}
