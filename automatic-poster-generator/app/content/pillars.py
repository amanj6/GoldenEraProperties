"""Content pillars: the five kinds of post in the posting plan (see docs/MARKETING_PLAYBOOK.md).

The weekly targets are a starting point to test, not proven best practice: after about
8 weeks the enquiry log shows which pillars actually bring enquiries.
"""
from __future__ import annotations

PILLARS = {
    "property": "Properties & projects",
    "explain": "Explain Dubai property",
    "market": "Market & news",
    "trust": "Trust & people",
    "services": "Services & community",
}
# share of posts to aim for (adds up to 1.0)
TARGET_SHARE = {"property": 0.35, "explain": 0.25, "market": 0.15, "trust": 0.15, "services": 0.10}
# the 3-a-week starting plan: what each posting day is for
WEEK_PLAN = [("Monday", "explain"), ("Wednesday", "property"), ("Friday", "market|trust")]

TRUST_LAYOUTS = {"testimonial", "review", "team", "deal", "ask_expert"}


def pillar_of(post: dict) -> str:
    comp = post.get("composition") or {}
    layout = comp.get("layout")
    cat = post.get("category") or ""
    if layout in ("listing",) or cat in ("listing", "developer") or post.get("kind") == "developer":
        return "property"
    if layout in TRUST_LAYOUTS or cat == "trust":
        return "trust"
    if cat in ("news", "market") or layout == "market_notes" or (post.get("topic_id") or "") == "news-roundup":
        return "market"
    if cat == "education":
        return "explain"
    return "services"   # company & services, areas and lifestyle


def format_of(post: dict) -> str:
    comp = post.get("composition") or {}
    return "swipe" if comp.get("slides") else "single"


def week_status(rows: list[dict]) -> dict:
    """Which pillars this week's posted or planned posts cover, against the 3-a-week plan."""
    have: dict[str, int] = {}
    for r in rows:
        pl = pillar_of(r)
        have[pl] = have.get(pl, 0) + 1
    slots = []
    for day, want in WEEK_PLAN:
        opts = want.split("|")
        done = next((o for o in opts if have.get(o)), None)
        if done:
            have[done] -= 1
        slots.append({"day": day, "pillars": opts, "label": " or ".join(PILLARS[o] for o in opts), "done": bool(done)})
    return {"slots": slots, "total": len(rows), "missing": [p for s in slots if not s["done"] for p in s["pillars"]]}


def this_week_rows(db, today=None) -> list[dict]:
    from datetime import date, timedelta
    today = today or date.today()
    d0 = today - timedelta(days=today.weekday())
    d1 = d0 + timedelta(days=6)
    return db.query("SELECT category, composition, kind, topic_id FROM posts WHERE deleted=0 AND "
                    "((posted_date BETWEEN ? AND ?) OR (planned_date BETWEEN ? AND ? AND status!='posted'))",
                    (d0.isoformat(), d1.isoformat(), d0.isoformat(), d1.isoformat()))
