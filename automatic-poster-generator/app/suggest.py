"""Choosing four different post ideas, and turning one item into several posts."""
from __future__ import annotations

import copy
import random
from datetime import datetime, timedelta, timezone

from . import db
from .content import photos as photo_lib
from .content.library import CATEGORY_NAMES, TOPICS
from .news import drafts
from .news import service as news
from .render.palettes import PALETTES

PALETTE_IDS = list(PALETTES)
WASH_LAYOUTS = {"insight", "checklist", "services"}
PHOTO_GENS = ["skyline_dusk", "skyline_night", "skyline_day", "waterfront", "dunes"]
PATTERN_GENS = ["geometric", "arches", "gold_waves", "marble"]
LAYOUT_BG = {
    "skyline": PHOTO_GENS, "editorial": PHOTO_GENS, "neighbourhood": PHOTO_GENS, "lifestyle": PHOTO_GENS,
    "question": PHOTO_GENS, "insight": PATTERN_GENS, "checklist": PATTERN_GENS, "services": PATTERN_GENS,
}


def base_comp(layout: str, palette: str, gen: str, seed: int, text: dict) -> dict:
    return {
        "layout": layout, "palette": palette, "format": "portrait",
        "background": {"kind": "generated", "gen": gen, "seed": seed},
        "text": text, "logo": {"x": 0.06, "y": 0.03, "w": 0.13}, "show_wordmark": True,
        "show_footer": True, "contact": {}, "qr": {}, "illustrative_tag": True,
    }


def _recent_posts(n: int = 8) -> list[dict]:
    return db.query("SELECT composition, category, topic_id, caption, hashtags FROM posts WHERE deleted=0 "
                    "ORDER BY updated_at DESC LIMIT ?", (n,))


def topic_text(t: dict) -> dict:
    keys = ("kicker", "headline", "accent", "body", "points", "cta", "figure", "figure_label", "area")
    text = {k: copy.deepcopy(t.get(k)) for k in keys if t.get(k)}
    if t.get("source"):
        s = t["source"]
        pub = f", published {drafts.fmt_date(s['published'])}" if s.get("published") else ""
        text["source_line"] = f"Source: {s['publisher']}{pub}. Period: {s['period']}."
    return text


class _Picker:
    """Keeps the four ideas visibly different and avoids repeating recent choices."""

    def __init__(self, rng: random.Random):
        self.rng = rng
        recent = _recent_posts()
        self.recent_layouts = [r["composition"].get("layout") for r in recent[:3]]
        self.recent_palettes = [r["composition"].get("palette") for r in recent[:3]]
        self.used_layouts: set[str] = set()
        self.used_palettes: set[str] = set()
        self.used_gens: set[str] = set()
        self.recent_photos = {(r["composition"].get("background") or {}).get("photo_id") for r in recent[:6]}
        self.used_photos: set[str] = set()

    def layout(self, preferred: list[str]) -> str:
        pool = [l for l in preferred if l not in self.used_layouts and l not in self.recent_layouts] or \
               [l for l in preferred if l not in self.used_layouts] or \
               [l for l in LAYOUT_BG if l not in self.used_layouts] or list(LAYOUT_BG)
        choice = pool[0] if pool[0] in preferred else self.rng.choice(pool)
        self.used_layouts.add(choice)
        return choice

    def palette(self, dark_only: bool = False) -> str:
        ids = [p for p in PALETTE_IDS if PALETTES[p]["dark"]] if dark_only else PALETTE_IDS
        pool = [p for p in ids if p not in self.used_palettes and p not in self.recent_palettes] or \
               [p for p in ids if p not in self.used_palettes] or ids
        choice = self.rng.choice(pool)
        self.used_palettes.add(choice)
        return choice

    def gen(self, layout: str, preferred: list[str]) -> str:
        allowed = LAYOUT_BG.get(layout, PHOTO_GENS)
        pool = [g for g in preferred if g in allowed and g not in self.used_gens] or \
               [g for g in allowed if g not in self.used_gens] or allowed
        choice = pool[0] if pool[0] in preferred else self.rng.choice(pool)
        self.used_gens.add(choice)
        return choice


def use_photo(comp: dict, picker: "_Picker", text: str, category: str | None) -> dict:
    """Put a real Dubai photo that matches the text behind the poster."""
    p = photo_lib.choose(text, category, picker.rng, picker.used_photos | picker.recent_photos)
    picker.used_photos.add(p["id"])
    comp["background"] = {"kind": "photo", "photo_id": p["id"]}
    if comp["layout"] in WASH_LAYOUTS and not PALETTES[comp["palette"]]["dark"]:
        # these layouts lay a colour wash over the photo; on light colours the photo disappears
        picker.used_palettes.discard(comp["palette"])
        comp["palette"] = picker.palette(dark_only=True)
    return comp


def news_idea(item: dict, picker: _Picker, rng: random.Random) -> dict:
    d = drafts.news_text(item)
    layout = picker.layout(["insight"] if d["figure"] else ["editorial", "skyline", "insight"])
    comp = base_comp(layout, picker.palette(), picker.gen(layout, ["skyline_dusk", "geometric"]),
                     rng.randint(1, 9999), d["text"])
    use_photo(comp, picker, f"{item['title']} {item.get('summary', '')}", "news")
    cap, tags = drafts.news_caption(item)
    review = drafts.review_state(item)
    return {
        "key": f"news:{item['id']}", "kind": "news", "label": "Current news – needs your review",
        "category": "news", "category_name": CATEGORY_NAMES["news"], "title": item["title"],
        "why": item.get("why", ""), "audience": "Depends on the story – review it",
        "source": {"publisher": item["publisher"], "url": item["url"], "published": item.get("published_at"),
                   "published_display": drafts.fmt_date(item.get("published_at")),
                   "retrieved": item.get("retrieved_at"), "title": item["title"],
                   "period": (d["figure"] or {}).get("period"), "date_known": bool(item.get("published_at")),
                   "summary": item.get("summary", "")},
        "review": review, "figure_extracted": d["figure"], "composition": comp, "caption": cap, "hashtags": tags,
        "news_id": item["id"], "topic_id": None, "art": None,
    }


def topic_idea(t: dict, picker: _Picker, rng: random.Random, why: str) -> dict:
    layout = picker.layout(t["layouts"] or list(LAYOUT_BG))
    comp = base_comp(layout, picker.palette(), picker.gen(layout, t["backgrounds"]), rng.randint(1, 9999),
                     topic_text(t))
    use_photo(comp, picker, " ".join(str(t.get(k) or "") for k in ("area", "headline", "accent", "body", "photo_hint")),
              t["category"])
    src = None
    if t.get("source"):
        s = t["source"]
        src = {"publisher": s["publisher"], "url": s["url"], "published": s.get("published") or None,
               "published_display": drafts.fmt_date(s.get("published")) if s.get("published") else "see source",
               "period": s.get("period"), "title": s.get("title"), "date_known": bool(s.get("published")),
               "historical": True}
    return {
        "key": f"topic:{t['id']}", "kind": "evergreen",
        "label": "Evergreen idea" + (" – dated figures, check source" if src else ""),
        "category": t["category"], "category_name": CATEGORY_NAMES[t["category"]], "title": t["headline"] +
        (" " + t["accent"] if t.get("accent") else ""), "why": why, "audience": t["audience"], "source": src,
        "review": {"status": "needs_review", "label": "Check the dated figures against the source"} if src else None,
        "composition": comp, "caption": t["caption"], "hashtags": list(t["hashtags"]),
        "topic_id": t["id"], "news_id": None, "art": t.get("art") or None,
    }


def _topic_scores(rng: random.Random) -> list[tuple[float, dict, str]]:
    now = datetime.now(timezone.utc)
    usage = {u["topic_id"]: u for u in db.query("SELECT * FROM topic_usage")}
    recent_topics = {r["topic_id"] for r in _recent_posts(12) if r.get("topic_id")}
    out = []
    for t in TOPICS.values():
        u = usage.get(t["id"]) or {}
        score = rng.random() * 0.6
        reasons = []
        if t["id"] in recent_topics:
            score -= 2.0
            reasons.append("used recently")
        last = u.get("last_suggested")
        if last:
            days = (now - datetime.fromisoformat(last)).total_seconds() / 86400
            if days < 1:
                score -= 1.0
            elif days < 7:
                score -= 0.4
        else:
            score += 0.3
            reasons.append("not suggested before")
        why = "Evergreen " + CATEGORY_NAMES[t["category"]].lower() + " idea" + \
              (f" ({', '.join(r for r in reasons if r != 'used recently')})" if reasons and "used recently" not in reasons else "") + \
              f" · for {t['audience'].lower()}"
        out.append((score, t, why))
    out.sort(key=lambda x: x[0], reverse=True)
    return out


THEME_WORDS = {"off-plan": "offplan", "off plan": "offplan", "handover": "offplan", "landlord": "rental",
               "rent": "rental", "tenan": "rental", "invest": "invest", "mortgage": "finance", "cost": "finance",
               "sell": "selling", "marina": "area", "downtown": "area", "community": "area", "metro": "area"}


def _themes(t: dict) -> set[str]:
    text = (t.get("headline", "") + " " + t.get("accent", "") + " " + t.get("kicker", "")).lower()
    return {v for k, v in THEME_WORDS.items() if k in text}


def make_suggestions(settings: dict, *, seed: int | None = None, refresh_result: dict | None = None) -> dict:
    """Always checks the news sources FIRST, then ranks and builds four ideas."""
    refresh_result = refresh_result if refresh_result is not None else news.refresh(settings)
    rng = random.Random(seed)
    picker = _Picker(rng)
    ranked = news.rank(settings)
    fresh = [r for r in ranked if r["fresh"] or (r["age_days"] is None)]
    ideas: list[dict] = []
    used_titles: set[str] = set()
    publishers: set[str] = set()
    for allow_same_publisher in (False, True):   # prefer variety of publishers, then fill
        for item in fresh:
            if len([i for i in ideas if i["kind"] == "news"]) >= 2:
                break
            nt = item["title"].lower()[:60]
            if nt in used_titles:
                continue
            if item["publisher"] in publishers and not allow_same_publisher:
                continue
            ideas.append(news_idea(item, picker, rng))
            used_titles.add(nt)
            publishers.add(item["publisher"])
    # fill with evergreen ideas from different categories
    wanted_order = ["company", "education", "location", "market"]
    rng.shuffle(wanted_order)
    have_cats = {i["category"] for i in ideas}
    if any(i["kind"] == "news" for i in ideas):
        wanted_order = [c for c in wanted_order if c != "market"] + ["market"]
    scored = _topic_scores(rng)
    themes: set[str] = set()

    def same_theme(t: dict) -> bool:
        return bool(_themes(t) & themes)

    for cat in wanted_order:
        if len(ideas) >= 4:
            break
        if cat in have_cats:
            continue
        for score, t, why in scored:
            if t["category"] == cat and not same_theme(t):
                ideas.append(topic_idea(t, picker, rng, why))
                have_cats.add(cat)
                themes.update(_themes(t))
                break
    for score, t, why in scored:  # top up if still short
        if len(ideas) >= 4:
            break
        if not any(i.get("topic_id") == t["id"] for i in ideas) and not same_theme(t):
            ideas.append(topic_idea(t, picker, rng, why))
            themes.update(_themes(t))
    now = db.now_iso()
    for i in ideas:
        if i["topic_id"]:
            db.execute("INSERT INTO topic_usage(topic_id,last_suggested,suggested_count) VALUES(?,?,1) "
                       "ON CONFLICT(topic_id) DO UPDATE SET last_suggested=excluded.last_suggested, "
                       "suggested_count=suggested_count+1", (i["topic_id"], now))
        if i["news_id"]:
            news.mark_suggested(i["news_id"])
    # honest status line
    srcs = refresh_result.get("sources") or {}
    ok_n = sum(1 for s in srcs.values() if s.get("ok"))
    if not refresh_result.get("any_enabled"):
        status_text = "News checking is turned off in Settings; showing saved ideas."
        state = "off"
    elif not refresh_result.get("ok"):
        status_text = "News unavailable; showing saved ideas."
        state = "failed"
    elif not any(i["kind"] == "news" for i in ideas):
        status_text = f"Checked {ok_n} news source{'s' if ok_n != 1 else ''}: no suitable recent Dubai property stories, so these are evergreen ideas."
        state = "no_articles"
    else:
        status_text = f"Checked {ok_n} news source{'s' if ok_n != 1 else ''} just now."
        state = "ok"
    older = [r for r in news.rank(settings, include_old=True, limit=40) if not r["fresh"] and r["age_days"] is not None][:3]
    return {
        "news": {"state": state, "text": status_text, "checked_at": refresh_result.get("checked_at"),
                 "last_success": refresh_result.get("last_success"), "sources": srcs},
        "ideas": ideas[:4],
        "older_stories": [{"title": o["title"], "publisher": o["publisher"], "published": drafts.fmt_date(o["published_at"]),
                           "url": o["url"]} for o in older],
    }


# ------------------------------------------------------- one item, several posts

QUESTION_SETS = {
    "property": ("Thinking of buying or selling?", ["What could this mean for my budget?", "Which areas should I compare?",
                                                     "What should I check before deciding?"]),
    "infrastructure": ("New transport or roads planned?", ["Which stage is the project at?", "When is it expected to open?",
                                                            "How might it change my commute?"]),
    "economy": ("Following the market news?", ["Which figures matter for my plans?", "Which period do they cover?",
                                               "How does my area compare?"]),
}


def derive_from_news(item: dict, settings: dict, rng: random.Random | None = None) -> list[dict]:
    rng = rng or random.Random()
    picker = _Picker(rng)
    out = [news_idea(item, picker, rng)]
    out[0]["angle"] = "News update"
    headline, qs = QUESTION_SETS.get(item.get("category") or "property", QUESTION_SETS["property"])
    pub = item.get("publisher", "the news")
    src_line = f"Prompted by {pub}, {drafts.fmt_date(item.get('published_at'))}"
    q_layout = picker.layout(["checklist", "question"])
    q_text = {"kicker": "Questions to ask", "headline": headline, "points": qs, "cta": "Ask us your questions",
              "source_line": src_line}
    if q_layout == "question":
        q_text["body"] = " · ".join(qs[:2])
    q = {"key": f"derived-q:{item['id']}", "kind": "derived", "angle": "Buyer questions", "category": "education",
         "category_name": CATEGORY_NAMES["education"], "title": headline,
         "composition": use_photo(base_comp(q_layout, picker.palette(), picker.gen(q_layout, ["geometric"]), rng.randint(1, 9999), q_text),
                                  picker, item["title"], "education"),
         "caption": (f"{headline} After recent news from {pub}, here are a few good questions to ask before you decide:\n\n"
                     + "\n".join(f"• {x}" for x in qs) + "\n\nSend us your questions and we will help you find the answers."),
         "hashtags": ["#DubaiProperty", "#BuyerQuestions", "#GoldenEraProperties"], "source": out[0]["source"],
         "review": {"status": "needs_review", "label": "Check the questions still fit the story"},
         "news_id": item["id"], "topic_id": None}
    s_layout = picker.layout(["services", "editorial"])
    s_text = {"headline": "Questions about the news?", "accent": "We can help you read it.",
              "points": ["Explain the source and dates", "Compare areas and options", "Plan your next step"],
              "body": "We can explain the source and dates, compare areas and help you plan your next step.",
              "cta": "Message us", "source_line": src_line}
    s = {"key": f"derived-s:{item['id']}", "kind": "derived", "angle": "Our services", "category": "company",
         "category_name": CATEGORY_NAMES["company"], "title": "Questions about the news?",
         "composition": use_photo(base_comp(s_layout, picker.palette(), picker.gen(s_layout, ["marble"]), rng.randint(1, 9999), s_text),
                                  picker, item["title"], "company"),
         "caption": (f"Seen the latest property news from {pub}? Headlines can be hard to read: which period do the figures "
                     "cover, and does it affect your area?\n\nMessage us and we will talk it through with you."),
         "hashtags": ["#DubaiRealEstate", "#PropertyAdvice", "#GoldenEraProperties"], "source": out[0]["source"],
         "review": None, "news_id": item["id"], "topic_id": None}
    return out + [q, s]


def derive_from_developer(post: dict, settings: dict, project_name: str = "", rng: random.Random | None = None) -> list[dict]:
    """Extra posts from a developer poster: a teaser (still a project promotion, so the
    same permit/QR checks apply) and a separate generic educational post."""
    rng = rng or random.Random()
    picker = _Picker(rng)
    name = project_name.strip() or "this project"
    t_layout = picker.layout(["skyline", "lifestyle"])
    teaser_text = {"kicker": "Developer project", "headline": f"Interested in {name}?",
                   "body": "Ask us for the official project details and the current offer terms.",
                   "cta": "Ask us for details"}
    teaser = {"key": f"derived-t:{post['id']}", "kind": "derived", "angle": "Project teaser", "category": "developer",
              "category_name": CATEGORY_NAMES["developer"], "title": f"Interested in {name}?",
              "composition": use_photo(base_comp(t_layout, picker.palette(), picker.gen(t_layout, ["skyline_dusk"]), rng.randint(1, 9999), teaser_text),
                                       picker, name, "developer"),
              "caption": (f"Interested in {name}? We can share the official project details and explain the current "
                          "offer terms, payment plan and timeline.\n\nMessage us for details."),
              "hashtags": ["#DubaiProperty", "#OffPlanDubai", "#GoldenEraProperties"],
              "source": {"from_post": post["id"], "note": "Based on developer material: check permit and permission"},
              "review": {"status": "needs_review", "label": "Project promotion: check permit/QR and permission"},
              "news_id": None, "topic_id": None}
    edu_t = TOPICS["ed-developer-checks"]
    edu = topic_idea(edu_t, picker, rng, "Educational companion post")
    edu.update({"key": f"derived-e:{post['id']}", "kind": "derived", "angle": "Buyer education (generic)"})
    return [teaser, edu]
