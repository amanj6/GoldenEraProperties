"""Choosing four different post ideas, and turning one item into several posts."""
from __future__ import annotations

import copy
import random
from datetime import datetime, timedelta, timezone

from . import db, trust
from .content import photos as photo_lib
from .content import claims
from .content.carousels import CAROUSELS, TOPIC_CAROUSELS
from .content.library import CATEGORY_NAMES, TOPICS
from .news import drafts
from .news import service as news
from .render import engine
from .render.palettes import PALETTES, signature as signature_palettes

PALETTE_IDS = list(PALETTES)
# layouts with a full-bleed photo and a colour wash: light colours hide the photo, so use dark ones
DARK_PHOTO_LAYOUTS = {"insight", "checklist", "services", "skyline", "cover", "step", "stat", "end", "deal",
                      "testimonial", "review"}
TRUST_LAYOUTS = {"testimonial", "review", "team", "deal"}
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
        "brand_level": "light",   # small logo badge; the contact footer is always drawn (engine.draw_footer)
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
        self.signature = signature_palettes(db.get_settings())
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
        base = self.signature
        ids = ([p for p in base if PALETTES[p]["dark"]] or [p for p in PALETTE_IDS if PALETTES[p]["dark"]]) if dark_only else base
        pool = [p for p in ids if p not in self.used_palettes and p not in self.recent_palettes] or \
               [p for p in ids if p not in self.used_palettes] or ids
        light = [p for p in pool if not PALETTES[p]["dark"]]
        if light and not dark_only and self.rng.random() < 0.35:
            pool = light   # light colours only suit layouts without a photo wash: use them there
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
    if comp["layout"] in DARK_PHOTO_LAYOUTS and not PALETTES[comp["palette"]]["dark"]:
        # these layouts lay a colour wash over the photo; on light colours the photo disappears
        picker.used_palettes.discard(comp["palette"])
        comp["palette"] = picker.palette(dark_only=True)
    return comp


def news_idea(item: dict, picker: _Picker, rng: random.Random) -> dict:
    d = drafts.news_text(item)
    layout = picker.layout(["insight"] if d["figure"] else ["editorial", "skyline", "insight"])
    comp = base_comp(layout, picker.palette(layout in DARK_PHOTO_LAYOUTS), picker.gen(layout, ["skyline_dusk", "geometric"]),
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
                   "summary": item.get("summary", ""),
                   "figures": claims.figures(f"{item['title']}. {item.get('summary') or ''}")},
        "review": review, "figure_extracted": d["figure"], "composition": comp, "caption": cap, "hashtags": tags,
        "news_id": item["id"], "topic_id": None, "art": None,
    }


def topic_idea(t: dict, picker: _Picker, rng: random.Random, why: str) -> dict:
    text = topic_text(t)
    # only layouts with room for every list point (a list layout must never leave a point out)
    preferred = [l for l in (t["layouts"] or list(LAYOUT_BG)) if engine.fits_points(l, text)] or \
        [l for l in LAYOUT_BG if engine.fits_points(l, text)]
    layout = picker.layout(preferred)
    comp = base_comp(layout, picker.palette(layout in DARK_PHOTO_LAYOUTS), picker.gen(layout, t["backgrounds"]), rng.randint(1, 9999),
                     text)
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


def carousel_idea(c: dict, picker: _Picker, rng: random.Random, why: str) -> dict:
    comp = base_comp("cover", picker.palette(dark_only=True), "skyline_dusk", rng.randint(1, 9999), {})
    comp["slides"] = copy.deepcopy(c["slides"])
    use_photo(comp, picker, f"{c['photo']} {c['title']}", c["category"])
    n = len(comp["slides"])
    return {
        "key": f"carousel:{c['id']}", "kind": "carousel",
        "label": f"Swipe post · {n} slides" + (" – add your figures" if c.get("template") else ""),
        "category": c["category"], "category_name": CATEGORY_NAMES[c["category"]], "title": c["title"],
        "why": why, "audience": c["audience"], "source": None,
        "review": {"status": "needs_review", "label": "Replace every [placeholder] with figures from the source"}
        if c.get("template") else None,
        "composition": comp, "caption": c["caption"], "hashtags": list(c["hashtags"]),
        "topic_id": c["id"], "news_id": None, "art": None, "slides": n,
    }


def _listing_idea_for_week(rng: random.Random) -> dict | None:
    """This week has no property post yet: offer one of our available listings that has not
    had a post in the last 14 days (the hero poster)."""
    from . import listings
    since = (datetime.now(timezone.utc) - timedelta(days=14)).isoformat()
    recent = {((r["source"] or {}).get("listing") or {}).get("id") for r in
              db.query("SELECT source FROM posts WHERE deleted=0 AND category='listing' AND created_at > ?", (since,))}
    for li in listings.list_items():
        if li.get("status") == "available" and li["id"] not in recent and li.get("photo_ids"):
            ideas = listing_ideas(li, db.get_settings(), rng)
            if ideas:
                idea = ideas[0]
                idea["why"] = "This week has no property post yet. " + idea["why"]
                return idea
    return None


def _pick_carousel(rng: random.Random, prefer: str | None = None, skip: tuple = ()) -> tuple[dict, str] | None:
    """A ready-made or library-made swipe post not used recently; ready-made ones are a little preferred.
    prefer: a category to favour (the weekly plan's missing 'explain' post)."""
    usage = {u["topic_id"]: u for u in db.query("SELECT * FROM topic_usage")}
    recent = {r["topic_id"] for r in _recent_posts(20) if r.get("topic_id")}
    best = None
    for c in list(CAROUSELS.values()) + list(TOPIC_CAROUSELS.values()):
        if c.get("template") or c["id"] in recent or c["category"] in skip:
            continue
        u = usage.get(c["id"]) or {}
        score = rng.random() + (1.0 if not u.get("last_suggested") else 0.0) - 0.2 * (u.get("suggested_count") or 0) \
            - (0.15 if c.get("generated") else 0.0) + (0.8 if prefer and c.get("category") == prefer else 0.0)
        if best is None or score > best[0]:
            best = (score, c)
    if not best:
        return None
    return best[1], "Swipe posts get more engagement than single pictures and people save them for later"


ROUNDUP_ID = "news-roundup"


def _roundup_items(fresh: list[dict]) -> list[dict]:
    """Up to 4 recent stories from different publishers where possible, for a weekly news swipe post."""
    out, titles, pubs = [], set(), set()
    for allow_same in (False, True):
        for it in fresh:
            if len(out) >= 4:
                break
            if (it.get("age_days") or 0) > 10:
                continue
            key = it["title"].lower()[:60]
            if key in titles or (it["publisher"] in pubs and not allow_same):
                continue
            out.append(it)
            titles.add(key)
            pubs.add(it["publisher"])
    return out


def _days_since_roundup() -> int | None:
    r = db.one("SELECT created_at FROM posts WHERE deleted=0 AND topic_id=? ORDER BY created_at DESC LIMIT 1",
               (ROUNDUP_ID,))
    if not r:
        return None
    return int((datetime.now(timezone.utc) - datetime.fromisoformat(r["created_at"])).total_seconds() // 86400)


def _short(text: str, n: int) -> str:
    text = " ".join((text or "").split())
    if len(text) <= n:
        return text
    cut = text[:n].rsplit(" ", 1)[0].rstrip(",;:-–")
    return cut + "…"


def news_roundup_idea(items: list[dict], picker: _Picker, rng: random.Random) -> dict:
    """'This week in Dubai property': one slide per real story, each with its publisher and date."""
    n = len(items)
    slides = [{"layout": "cover", "text": {"kicker": "Dubai property news", "headline": "This week in Dubai property",
                                           "accent": f"{n} stories", "body": "Swipe for the headlines, with their sources."}}]
    for it in items:
        when = drafts.fmt_date(it.get("published_at")) if it.get("published_at") else "date unknown"
        text = {"kicker": f"{it['publisher']} · {when}", "headline": _short(it["title"], 90)}
        first = _short((it.get("summary") or "").split(". ")[0], 150)
        if first and first.lower()[:40] != it["title"].lower()[:40]:
            text["body"] = first
        slides.append({"layout": "step", "text": text})
    slides.append({"layout": "end", "text": {"headline": "What does it mean", "accent": "for you?",
                                             "body": "Message us and we will explain what these stories could mean for your plans.",
                                             "cta": "Save this post"}})
    comp = base_comp("cover", picker.palette(True), "skyline_dusk", rng.randint(1, 9999), {})
    comp["slides"] = slides
    use_photo(comp, picker, " ".join(i["title"] for i in items), "news")
    lines = [f"• {i['title']} ({i['publisher']}, {drafts.fmt_date(i.get('published_at')) if i.get('published_at') else 'date unknown'}) {i['url']}"
             for i in items]
    caption = ("This week in Dubai property: the headlines worth knowing.\n\n" + "\n".join(lines) +
               "\n\n[Add one sentence in your own words: which story matters most for our clients, and why?]"
               "\n\nQuestions about what this could mean for you? Send us a message.")
    first = items[0]
    return {
        "key": f"roundup:{first['id']}", "kind": "carousel", "label": f"Swipe post · news of the week · {len(slides)} slides",
        "category": "news", "category_name": CATEGORY_NAMES["news"], "title": "This week in Dubai property",
        "why": f"{n} recent stories from real news websites, in one swipe post",
        "audience": "Everyone following the Dubai market",
        "source": {"publisher": first["publisher"], "url": first["url"], "published": first.get("published_at"),
                   "published_display": drafts.fmt_date(first.get("published_at")), "title": first["title"],
                   "date_known": bool(first.get("published_at")),
                   "stories": [{"publisher": i["publisher"], "url": i["url"], "title": i["title"],
                                "published_display": drafts.fmt_date(i.get("published_at"))} for i in items]},
        "review": {"status": "needs_review", "label": "Open each story and check the headline and date"},
        "composition": comp, "caption": caption, "hashtags": ["#DubaiPropertyNews", "#DubaiRealEstate", "#GoldenEraProperties"],
        "topic_id": ROUNDUP_ID, "news_id": None, "art": None, "slides": len(slides),
    }


def _days_since_trust_post() -> int | None:
    rows = db.query("SELECT composition, created_at FROM posts WHERE deleted=0 ORDER BY created_at DESC LIMIT 60")
    for r in rows:
        if (r["composition"] or {}).get("layout") in TRUST_LAYOUTS:
            then = datetime.fromisoformat(r["created_at"])
            return int((datetime.now(timezone.utc) - then).total_seconds() // 86400)
    return None


def trust_comp(kind: str, item: dict, picker: _Picker, rng: random.Random, settings: dict) -> tuple[dict, str, str]:
    """Composition, title and caption for a trust post. kind: testimonial | team | deal."""
    company = settings.get("company_short") or "Golden Era Properties"
    if kind == "testimonial":
        google = item.get("source") == "google"
        layout = "review" if google else "testimonial"
        text = {"quote": item["quote"], "name": item.get("name") or "", "context": item.get("context") or "",
                "cta": "Talk to our team"}
        if google and item.get("rating"):
            text.update(rating=item["rating"], rating_source="google")
        comp = base_comp(layout, picker.palette(dark_only=True), "skyline_night", rng.randint(1, 9999), text)
        if layout == "testimonial":
            use_photo(comp, picker, item.get("context") or "", "company")
        who = item.get("name") or "our client"
        caption = (f"“{item['quote']}”\n\n– {who}" + (f", {item['context']}" if item.get("context") else "") +
                   "\n\nThank you for trusting us. Planning a move or an investment in Dubai? Message us.")
        return comp, f"Client story: {who}", caption
    if kind == "team":
        text = {"name": item["name"], "role": item.get("role") or "", "languages": item.get("languages") or "",
                "brn": item.get("brn") or "", "cta": "Message us"}
        comp = base_comp("team", picker.palette(), "skyline_night", rng.randint(1, 9999), text)
        if item.get("photo_id"):
            comp["portrait"] = {"photo_id": item["photo_id"]}
        first = item["name"].split()[0]
        caption = (f"Meet {item['name']}" + (f", {item['role']}" if item.get("role") else "") + f" at {company}." +
                   (f" {first} speaks {item['languages']}." if item.get("languages") else "") +
                   f"\n\nMessage us to talk to {first} about buying, selling or renting in Dubai.")
        return comp, f"Meet the team: {item['name']}", caption
    head = trust.deal_headline(item)
    details = " · ".join(x for x in (item.get("property_type"), item.get("month")) if x)
    text = {"kicker": "Deal closed", "headline": head, "details": details,
            "body": "Thank you to our client for their trust.", "cta": "Talk to our team"}
    comp = base_comp("deal", picker.palette(dark_only=True), "skyline_dusk", rng.randint(1, 9999), text)
    use_photo(comp, picker, item.get("area") or "", "location")
    caption = (f"{head}" + (f": {details}" if details else "") + ".\n\nThank you to our client for trusting us. "
               "Thinking of buying, selling or renting? Message us.")
    return comp, head, caption


def trust_idea(picker: _Picker, rng: random.Random, settings: dict) -> dict | None:
    """One trust post (client story, team member or closed deal) when the library has
    something with consent that has not been used recently."""
    options = [(k, t) for k, t in (("testimonial", "testimonials"), ("deal", "deals"), ("team", "team"))
               if trust.available(t)]
    if not options:
        return None
    kind, table = options[0] if len(options) == 1 else rng.choice(options[:2]) if rng.random() < 0.8 else options[-1]
    item = trust.available(table)[0]
    comp, title, caption = trust_comp(kind, item, picker, rng, settings)
    days = _days_since_trust_post()
    why = ("Trust post: reputation is the main reason people choose an agent" +
           (f" · last one {days} days ago" if days is not None else " · you have not posted one yet"))
    return {
        "key": f"trust:{table}:{item['id']}", "kind": "trust", "label": {"testimonial": "Client story",
                                                                          "deal": "Deal closed",
                                                                          "team": "Meet the team"}[kind],
        "category": "company", "category_name": CATEGORY_NAMES["company"], "title": title, "why": why,
        "audience": "Everyone who is choosing an agent", "source": {"trust": {"table": table, "id": item["id"]}},
        "review": None, "composition": comp, "caption": caption,
        "hashtags": ["#GoldenEraProperties", "#DubaiRealEstate", "#ClientStories" if kind == "testimonial"
                     else "#MeetTheTeam" if kind == "team" else "#DealClosed"],
        "topic_id": None, "news_id": None, "art": None,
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


def make_suggestions(settings: dict, *, seed: int | None = None, refresh_result: dict | None = None, usable: bool = False) -> dict:
    """Always checks the news sources FIRST, then ranks and builds four ideas. usable: leave out our services and
    listings, which wait for now (content/purpose.py), so Today is filled with posts that can be used."""
    refresh_result = refresh_result if refresh_result is not None else news.refresh(settings)
    rng = random.Random(seed)
    picker = _Picker(rng)
    ranked = news.rank(settings)
    fresh = [r for r in ranked if r["fresh"] or (r["age_days"] is None)]
    ideas: list[dict] = []
    used_titles: set[str] = set()
    publishers: set[str] = set()
    # once a week, when there are at least 3 recent stories: a "this week in Dubai property" swipe post
    roundup = _roundup_items(fresh)
    since = _days_since_roundup()
    use_roundup = len(roundup) >= 3 and (since is None or since >= 6)
    max_news = 1 if use_roundup else 2
    for allow_same_publisher in (False, True):   # prefer variety of publishers, then fill
        for item in fresh:
            if len([i for i in ideas if i["kind"] == "news"]) >= max_news:
                break
            nt = item["title"].lower()[:60]
            if nt in used_titles:
                continue
            if item["publisher"] in publishers and not allow_same_publisher:
                continue
            ideas.append(news_idea(item, picker, rng))
            used_titles.add(nt)
            publishers.add(item["publisher"])
    # the weekly plan (3 posts: explain, property, market or trust): fill what this week is missing
    from .content import pillars
    week = pillars.week_status(pillars.this_week_rows(db))
    if "property" in week["missing"] and len(ideas) < 4 and not usable:
        li_idea = _listing_idea_for_week(rng)
        if li_idea:
            ideas.append(li_idea)
    # a swipe post and (when the trust library has material) a trust post, then evergreen ideas
    pick = None if use_roundup else _pick_carousel(rng, prefer="education" if "explain" in week["missing"] else None, skip=("company",) if usable else ())
    if use_roundup and len(ideas) < 4:
        ideas.append(news_roundup_idea(roundup, picker, rng))
    elif pick and len(ideas) < 4:
        ideas.append(carousel_idea(pick[0], picker, rng, pick[1]))
    if len(ideas) < 4 and not usable:
        t_idea = trust_idea(picker, rng, settings)
        if t_idea:
            ideas.append(t_idea)
    # fill with evergreen ideas from different categories
    wanted_order = ([] if usable else ["company"]) + ["education", "location", "market"]
    rng.shuffle(wanted_order)
    have_cats = {i["category"] for i in ideas}
    if any(i["kind"] == "news" for i in ideas):
        wanted_order = [c for c in wanted_order if c != "market"] + ["market"]
    scored = [x for x in _topic_scores(rng) if not (usable and x[1]["category"] == "company")]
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
    for score, t, why in scored if usable else []:       # still short: a second one of a kind is better than a gap
        if len(ideas) < 4 and not any(i.get("topic_id") == t["id"] for i in ideas):
            ideas.append(topic_idea(t, picker, rng, why))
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
    if refresh_result.get("away"):
        last = refresh_result.get("last_success")
        status_text = ("The laptop is off, so the news could not be checked just now. "
                       + (f"These ideas use news found up to {drafts.fmt_date(last)} and evergreen topics."
                          if last else "These are evergreen ideas."))
        state = "away"
    elif not refresh_result.get("any_enabled"):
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
        "week": week,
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


QUESTION_HINTS = {
    "What could this mean for my budget?": "Check which period the figures cover, then compare them with homes of your size in your area.",
    "Which areas should I compare?": "Pick two or three areas that fit your commute and budget, then compare like with like.",
    "What should I check before deciding?": "Service charges, payment terms and recent sales in the same building.",
    "Which stage is the project at?": "Announced, approved, under construction or open: each means something different.",
    "When is it expected to open?": "Look for the official expected date, and remember dates can move.",
    "How might it change my commute?": "Map your daily journey today, and with the new link once it opens.",
    "Which figures matter for my plans?": "Buyers, sellers and landlords each need different numbers.",
    "Which period do they cover?": "A figure for last year or last quarter describes the past, not today.",
    "How does my area compare?": "City-wide figures can hide big differences between areas.",
}


def news_questions_carousel(item: dict, picker: _Picker, rng: random.Random, src_line: str, source: dict) -> dict:
    headline, qs = QUESTION_SETS.get(item.get("category") or "property", QUESTION_SETS["property"])
    pub = item.get("publisher", "the news")
    slides = [{"layout": "cover", "text": {"kicker": "After the news", "headline": headline,
                                           "accent": f"{len(qs)} questions to ask", "body": src_line}}]
    for q in qs:
        slides.append({"layout": "step", "text": {"headline": q, "body": QUESTION_HINTS.get(q, "")}})
    slides.append({"layout": "end", "text": {"headline": "Questions?", "accent": "Message us",
                                             "body": "We can help you read the news for your situation.",
                                             "cta": "Save this post"}})
    comp = base_comp("cover", picker.palette(True), "skyline_dusk", rng.randint(1, 9999), {})
    comp["slides"] = slides
    use_photo(comp, picker, item["title"], "education")
    return {"key": f"derived-c:{item['id']}", "kind": "derived", "angle": "Swipe post: questions to ask",
            "category": "education", "category_name": CATEGORY_NAMES["education"],
            "title": f"{headline} {len(qs)} questions to ask", "composition": comp,
            "caption": (f"{headline} After recent news from {pub}, swipe for {len(qs)} good questions to ask before "
                        "you decide.\n\n" + "\n".join(f"• {x}" for x in qs) +
                        "\n\nSave this post, and message us with your questions."),
            "hashtags": ["#DubaiProperty", "#BuyerQuestions", "#GoldenEraProperties"], "source": source,
            "review": {"status": "needs_review", "label": "Check the questions still fit the story"},
            "news_id": item["id"], "topic_id": None, "slides": len(slides)}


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
         "composition": use_photo(base_comp(q_layout, picker.palette(q_layout in DARK_PHOTO_LAYOUTS), picker.gen(q_layout, ["geometric"]), rng.randint(1, 9999), q_text),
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
         "composition": use_photo(base_comp(s_layout, picker.palette(s_layout in DARK_PHOTO_LAYOUTS), picker.gen(s_layout, ["marble"]), rng.randint(1, 9999), s_text),
                                  picker, item["title"], "company"),
         "caption": (f"Seen the latest property news from {pub}? Headlines can be hard to read: which period do the figures "
                     "cover, and does it affect your area?\n\nMessage us and we will talk it through with you."),
         "hashtags": ["#DubaiRealEstate", "#PropertyAdvice", "#GoldenEraProperties"], "source": out[0]["source"],
         "review": None, "news_id": item["id"], "topic_id": None}
    c = news_questions_carousel(item, picker, rng, src_line, out[0]["source"])
    return out + [q, s, c]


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
              "composition": use_photo(base_comp(t_layout, picker.palette(t_layout in DARK_PHOTO_LAYOUTS), picker.gen(t_layout, ["skyline_dusk"]), rng.randint(1, 9999), teaser_text),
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


# ------------------------------------------------------------ our own listings

def listing_ideas(li: dict, settings: dict, rng: random.Random | None = None) -> list[dict]:
    """Posts made from one of our listings: a hero poster and a photo swipe post (while it is
    available), or a big SOLD / RENTED post once it has gone. Only what the user typed in."""
    from . import listings
    rng = rng or random.Random()
    picker = _Picker(rng)
    photos = list(li.get("photo_ids") or [])
    if not photos:
        return []
    area = li.get("area") or ""
    rent = li.get("purpose") == "rent"
    tag = "For rent" if rent else "Just listed"
    qr = {"asset_id": li.get("permit_qr_id"), "ref": f"Permit {li['permit']}" if li.get("permit") else "",
          "pos": "bottom-right", "size": 0.17} if li.get("permit_qr_id") else {"ref": f"Permit {li['permit']}" if li.get("permit") else ""}
    hero_text = {"kicker": tag, "headline": listings.type_line(li), "area": f"in {area}" if area else "",
                 "details": listings.details_line(li), "price": listings.price_line(li)}
    # no "call to action" pill: under the shared contact footer it never had room on this layout
    # (the caption's invitation and the footer already say how to reach us)
    src = {"listing": {"id": li["id"]}, "area": area}
    tags = listings.hashtags(li)
    ideas = []

    def comp_for(layout: str, text: dict, photo: str) -> dict:
        c = base_comp(layout, picker.palette(dark_only=True), "skyline_dusk", rng.randint(1, 9999), text)
        c["background"] = {"kind": "asset", "asset_id": photo, "enhance": True}
        c["qr"] = dict(qr)
        c["illustrative_tag"] = False
        return c

    status = li.get("status") or "available"
    if status in ("sold", "rented"):
        word = "SOLD" if status == "sold" else "RENTED"
        text = {"kicker": "", "figure": word, "headline": listings.type_line(li) + (f" in {area}" if area else ""),
                "body": "Thank you to our client for their trust.", "cta": "Thinking of selling? Ask us"}
        c = comp_for("bigword", text, photos[0])
        c.pop("qr", None)
        ideas.append({"key": f"listing:{li['id']}:{status}", "kind": "listing", "label": f"{word.title()} – proof of results",
                      "category": "listing", "category_name": CATEGORY_NAMES["listing"],
                      "title": f"{word.title()}: {listings.type_line(li)} in {area}", "why": "Shows real results; ask the client first.",
                      "audience": "Owners thinking of selling or letting", "source": src, "review": None,
                      "composition": c, "caption": listings.caption(li, status), "hashtags": tags,
                      "topic_id": None, "news_id": None, "art": None})
        return ideas

    hero = comp_for("listing", hero_text, photos[0])
    ideas.append({"key": f"listing:{li['id']}:hero", "kind": "listing", "label": f"{tag} – single picture",
                  "category": "listing", "category_name": CATEGORY_NAMES["listing"],
                  "title": f"{tag}: {listings.type_line(li)} in {area}", "why": "Your own photo of a real home.",
                  "audience": "Tenants" if rent else "Buyers and investors", "source": src, "review": None,
                  "composition": hero, "caption": listings.caption(li), "hashtags": tags,
                  "topic_id": None, "news_id": None, "art": None})
    if len(photos) >= 2:
        car = comp_for("cover", {}, photos[0])
        slides = [{"layout": "listing", "text": dict(hero_text)}]
        for p in photos[1:7]:
            slides.append({"layout": "listing_photo", "text": {"headline": ""},
                           "background": {"kind": "asset", "asset_id": p, "enhance": True}})
        slides.append({"layout": "end", "qr": {}, "text": {"headline": "Like what you see?", "accent": "Message us",
                                                  "body": f"{listings.type_line(li)} in {area}. We reply the same day.",
                                                  "cta": "Book a viewing"}})
        car["slides"] = slides
        n = len(slides)
        ideas.append({"key": f"listing:{li['id']}:swipe", "kind": "carousel", "label": f"Swipe post · {n} slides of photos",
                      "category": "listing", "category_name": CATEGORY_NAMES["listing"],
                      "title": f"{tag}: {listings.type_line(li)} in {area} (photos)",
                      "why": "People can swipe through the rooms before they message you.",
                      "audience": "Tenants" if rent else "Buyers and investors", "source": src, "review": None,
                      "composition": car, "caption": listings.caption(li), "hashtags": tags,
                      "topic_id": None, "news_id": None, "art": None, "slides": n})
    return ideas
