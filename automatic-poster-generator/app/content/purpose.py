"""What a regular post is for: a general guide or market news, our own services, or one specific property.

* Guides, area information and news stay free, with our normal branding and contact details.
* Services adverts and our own sale and rental listings are kept and stay editable, but wait for now. That is a
  temporary caution of this app while the owner asks which requirements apply; it is not an established rule.
* A specific property belongs on the deal route, where the permit safeguards are.

Only the app's own words are trusted: an unchanged built-in guide, or a news post made from a story that the app itself
fetched. For anything else (typed, added or changed) a person says once what it is for, and that answer belongs to
exactly these words and pictures. Property adverts, prices that nothing explains and special offers can never be called
general information. The word lists below only sharpen the reason; missing a word there never lets a post through."""
from __future__ import annotations

import hashlib
import json
import random
import re
from functools import lru_cache

from .. import db
from . import amounts, carousels, claims, deal_facts, library, wording

SERVICES = ("Posts that advertise our own services wait for now. This is our own caution, not a confirmed rule, until we know which permit such posts need. "
            "The post is kept and you can still edit it.")
LISTING = ("Adverts for our own sale and rental listings wait for now. This is our own caution, not a confirmed rule, until we know everything they must show. "
           "The listing and this post are kept and you can still edit them.")
PROPERTY = "This post is about a specific property, so it needs the permit steps. Add it under Developer deals instead. This post is kept."
ASK = "The words or picture may be about a specific property (“{what}”). Say what this post is for."
IS_ADVERT = "These words advertise a specific property (“{what}”). Use Developer deals for it, or change the words."
IS_PRICE = ("These words give a price (“{what}”), so they may be an advert for a specific property. Use Developer deals for it. "
            "If it is a fee, an average or an example, say so next to the price.")
IS_OFFER = "These words make a special offer (“{what}”). Use Developer deals for it, or change the words."
ASK_OWN = "Some of this was typed, added or changed by a person, so the app cannot tell what the post is for. Say it once; you are only asked again if the post changes."
ASK_ACTION, SEE = "Say what this post is for", "See why"
_FIRM = {"advert": IS_ADVERT, "price": IS_PRICE, "offer": IS_OFFER}
KINDS = ("general", "property", "unsure")
_TRUST = {"testimonial", "review", "team", "deal"}

_HOME = r"(?:apartments?|flats?|villas?|town\s?houses?|penthouses?|studios?|homes?|houses?|units?|residences?|plots?|offices?|duplex(?:es)?|mansions?)"
_ADVERT = re.compile(
    rf"\bfor (?:sale|rent|lease)\b|\bto let\b|\bjust listed\b|\bnew listing\b|\b(?:only|last|final|just)\s+(?:\d+|one|two|three|few)\s+(?:\w+\s+)?{_HOME}\s+(?:left|remaining|available)\b|"
    rf"\b(?:book|reserve|secure|own|get)\s+(?:your|a|this)\s+(?:\w+\s+)?(?:{_HOME}|viewing)\b|\bregister (?:your )?interest\b|\bexpressions? of interest\b|"
    rf"\b(?:advert\w*|dld|rera|trakheesi|listing)\s+permit\b[^\n]{{0,16}}\d{{4}}|\b(?:these|this|our)\s+(?:\w+\s+)?{_HOME}\s+(?:is|are)\s+(?:now\s+)?(?:available|selling|on sale)\b|"
    rf"\b(?:unit|apartment|flat|villa)\s*(?:no\.?|number|#)\s*\d|للبيع|للإيجار", re.I)
_BUILDERS = r"(?:emaar|damac|sobha|nakheel|meraas|azizi|binghatti|danube|ellington|aldar|omniyat|samana|imtiaz|deyaar|select group|mag|tiger|reportage|arada|object 1|dubai holding|dubai properties)"
_HINT = re.compile(
    rf"\bbrochures?\b|\bfloor\s?plans?\b|\b(?:now |newly |just )?launch(?:ing|es|ed)\b|\bintroducing\b|\bnew (?:address|community|development|tower|launch|project|residences?|phase)\b|"
    rf"\bby {_BUILDERS}\b|\bshow\s?(?:home|flat|apartment|unit)\b|\bhand(?:over|ing over) in\b|\bpayment plan\b[^\n]{{0,12}}\d{{2}}/\d{{2}}|\b\d{{2}}/\d{{2}}\s+payment plan\b", re.I)
_NAMED = re.compile(r"\b(?:[A-Z][\w'’]+\s+){1,3}(?:Residences?|Heights|Towers?|Gardens|Views?|(?<!Real )Estates?|Villas|Mansions|Lofts|Suites)\b")
_SERVICE = re.compile(
    rf"\b(?:list|sell|rent(?: out)?|let|market|manage)\s+(?:your|my)\s+(?:\w+\s+)?(?:{_HOME}|property|properties|place)\s+(?:with|through|via|by)\s+(?:us|golden era)\b|"
    rf"\bwe\s+(?:can\s+|will\s+)?(?:sell|market|manage|let|list|rent out)\s+your\b|\b(?:choose|hire|appoint)\s+(?:us|golden era)\b|\bwhy (?:\w+\s+){{0,2}}choose\b|"
    rf"\b(?:free|no[\s-]obligation|complimentary)\s+(?:property\s+|home\s+)?valuations?\b|\bvaluation of your\b|\bour (?:commission|fee) (?:is|only)\b|"
    rf"\b(?:award[\s-]winning|leading|trusted|best) (?:real estate |property )?(?:agency|agents?|brokerage|brokers?)\b", re.I)


_MILD = {"free", "bonus", "gift", "voucher", "promotion", "promotions", "rebate", "discount", "discounts"}      # also everyday words in a guide
_FOR_SALE = re.compile(r"\bfor (?:sale|rent|lease)\b", re.I)
_TEACHES = re.compile(r"\s*(?:what|how|why|when|which|should|is it|can you|do you)\b", re.I)
_MEANS = re.compile(r"\bmeans (?:that )?(?:the|a|an) (?:developer|seller|buyer|landlord|owner)\b", re.I)
_PAID_BY = re.compile(r"\b(?:paid|covered|borne) by (?:the )?(?:buyer|seller|tenant|landlord|owner)s?\b", re.I)

# ------------------------------------------------------------------ the words of a post

def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+(?!\d)|\n+", re.sub(r"https?://\S+", " ", str(text or ""))) if s.strip()]


def _said(p: dict, caption: str) -> list[tuple[str, list[str]]]:
    """(where, its sentences) for everything the public reads, small print included, and the title."""
    tags = p.get("hashtags")
    tags = " ".join(map(str, tags)) if isinstance(tags, list) else str(tags or "")
    title = re.sub(r"(?: \(copy\))+$", "", str(p.get("title") or ""))
    out = [("Title", _sentences(title))] + [(w, _sentences(t)) for w, t in claims._blocks(p | {"caption": caption, "hashtags": ""}) if w != "Hashtags"]
    out += [(w, [s]) for w, s in claims._source_lines(p)]
    out += [("Code", _sentences((x.get("qr") or {}).get("ref"))) for x in claims._parts(p) if isinstance(x.get("qr"), dict) and x["qr"].get("ref")]
    return out + [("Hashtags", [re.sub(r"(?<=[a-z])(?=[A-Z])", " ", t) for t in re.split(r"[\s#]+", tags) if t])]


def _k(sentence: str) -> str:
    """One sentence for comparing, without the bullet in front of it."""
    return wording.key(re.sub(r"^[\s•·–-]+(?=\S)|\s*…$", "", sentence))


def _keys(idea: dict) -> set[str]:
    return {_k(s) for _, parts in _said(idea, idea.get("caption") or "") for s in parts} - {""}


def _entry(topic_id) -> dict | None:
    return library.TOPICS.get(topic_id) or carousels.find(topic_id) if topic_id else None


@lru_cache(maxsize=256)
def _own_words(topic_id: str) -> frozenset:
    """Every sentence of one of the app's own guides, as it appears in a post."""
    from .. import suggest
    e = _entry(topic_id)
    if not e:
        return frozenset()
    comp = {"slides": e["slides"]} if e.get("slides") else {"layout": "stat", "text": suggest.topic_text(e)}
    title = e.get("title") or " ".join(x for x in (e.get("headline"), e.get("accent")) if x)
    return frozenset(_keys({"composition": comp, "title": title, "hashtags": e.get("hashtags"), "caption": e.get("caption")}))


def _stories(p: dict) -> list[dict]:
    """The stories behind a news post, only as the app itself fetched them from its news sources. A pasted link, or a
    source that came with the post, proves nothing."""
    src = p.get("source") if isinstance(p.get("source"), dict) else {}
    listed = [s for s in src.get("stories") or [] if isinstance(s, dict)]
    rows = [db.one("SELECT * FROM news_items WHERE url=?", (str(s.get("url") or ""),)) for s in listed] if listed else \
        [db.one("SELECT * FROM news_items WHERE id=?", (str(p["news_id"]),))] if p.get("news_id") else []
    return [r for r in rows if r and not r.get("manual") and r.get("adapter") not in (None, "", "manual")]


@lru_cache(maxsize=128)
def _news_words(rows: tuple) -> frozenset:
    """Every sentence of the posts the app makes from these stories. A fragment of a story is not one of them."""
    from .. import suggest
    items = [json.loads(r) for r in rows]
    rng = random.Random(1)
    ideas = [i for i in suggest.derive_from_news(items[0], db.get_settings(), rng) if i["category"] != library.COMPANY] if len(items) == 1 else []
    ideas.append(suggest.news_roundup_idea(items, suggest._Picker(rng), rng))
    return frozenset().union(*map(_keys, ideas))


def _news(p: dict) -> frozenset:
    rows = _stories(p)
    keep = ("id", "url", "title", "publisher", "published_at", "summary", "category")
    return _news_words(tuple(json.dumps({k: r.get(k) for k in keep}, sort_keys=True) for r in rows)) if rows else frozenset()


@lru_cache(maxsize=1)
def _service_captions() -> frozenset:
    every = [*library.TOPICS.values(), *carousels.CAROUSELS.values(), *carousels.TOPIC_CAROUSELS.values()]
    return frozenset(wording.key(e["caption"]) for e in every if e["category"] == library.COMPANY and e.get("caption"))


def _uploads(p: dict) -> list[str]:
    """Pictures and codes that someone added themselves. What they show, only a person can say."""
    found = []
    for part in claims._parts(p):
        for box in (part.get("background"), part.get("qr"), part.get("picture")):
            i = box.get("asset_id") if isinstance(box, dict) else None
            row = db.one("SELECT kind FROM assets WHERE id=?", (i,)) if isinstance(i, str) and i else None
            if row and row["kind"] not in ("deco_art", "scene"):
                found.append(i)
    return list(dict.fromkeys(found))


def _projects() -> list[str]:
    rows = [r["project"] for r in db.query("SELECT DISTINCT project FROM permits")]
    for r in db.query("SELECT review FROM posts WHERE kind='developer' AND review LIKE '%\"deal\"%'"):
        rows.append(str((((r["review"] or {}).get("deal") or {}).get("project")) or ""))
    return [n for n in dict.fromkeys(" ".join(r.split()) for r in rows) if len(n) > 3]


# ------------------------------------------------------------------ what do they say?

def found(p: dict, caption: str) -> tuple[str, str] | None:
    """("service" | "advert" | "price" | "offer" | "hint" | "custom", the words) for the strongest thing noticed, or None
    when every word is the app's own and no picture was added."""
    own, news = _own_words(p.get("topic_id") or ""), _news(p)
    hint, custom, art = None, not (own or news), []
    for where, parts in _said(p, caption):
        typed = []
        for s in parts:
            k = _k(s)
            if k in news:                                        # reported by a publisher: a person may still have to say so
                weak = _ADVERT.search(s) or _HINT.search(s)
                hint = hint or (weak.group(0) if weak else _name(s) or wording.finished(s) or amounts.unexplained(s))
                typed.append(".")
            elif k in own or not k:
                typed.append(".")
            else:
                typed.append(s)
        if not any(t != "." for t in typed):
            continue
        custom = True
        if where not in ("Title", "Caption", "Hashtags"):
            art += typed
        what = _typed(typed, " " if where != "Hashtags" else " · ")
        if what and what[0] != "hint":
            return what
        hint = hint or (what[1] if what else None)
    across = _ADVERT.search(" ".join(art))                        # "FOR" on one slide, "SALE" on the next
    if across:
        return "advert", across.group(0)
    if not hint and _uploads(p):
        hint = "a picture or code that was added"
    return ("hint", " ".join(hint.split())) if hint else ("custom", "") if custom else None


def _typed(parts: list[str], gap: str) -> tuple[str, str] | None:
    """What the words of a person in one place say. A phrase or an amount may run over several lines."""
    parts = [_FOR_SALE.sub("…", s) if _TEACHES.match(s) and s.rstrip().endswith(("?", "؟")) or amounts._MOVED.search(s) else s for s in parts]
    line = " ".join(parts)
    for what, rx in (("service", _SERVICE), ("advert", _ADVERT)):
        m = rx.search(line) or next(filter(None, map(rx.search, parts)), None)
        if m:
            return what, m.group(0)
    price = amounts.unexplained("\n".join(parts) if gap == " " else gap.join(parts))
    if price:
        return "price", price
    hint = None
    for s in parts:
        offer = wording.extra(s)
        if offer:
            if offer.casefold() in _MILD or s.rstrip().endswith(("?", "؟")) or claims._WARN.search(s) or _PAID_BY.search(s) or _MEANS.search(s):
                hint = hint or offer
            else:
                return "offer", offer
        weak = _HINT.search(s)
        hint = hint or (weak.group(0) if weak else _name(s))
    return ("hint", hint) if hint else None


def _name(sentence: str) -> str | None:
    """A name that looks like a project, or one we already have a deal or permit for."""
    m = _NAMED.search(sentence)
    if m and not deal_facts._areas([t["key"] for t in deal_facts._tokens(m.group(0))]):
        return m.group(0)
    low = f" {wording.key(sentence)} "
    return next((n for n in _projects() if re.search(rf"(?<!\w){re.escape(wording.key(n))}(?!\w)", low)), None)


def key(p: dict, caption: str) -> str:
    """The exact wording and added pictures that an answer belongs to. Mere formatting does not end it."""
    blob = json.dumps([[w, [wording.key(s) for s in parts]] for w, parts in _said(p, caption)] + _uploads(p), ensure_ascii=False)
    return hashlib.sha256(blob.encode()).hexdigest()[:24]


def origin(p: dict) -> str | None:
    """"listing" or "services" when the app itself made the post that way. Kept in the post's own record, so changing
    its category, words or source does not lose it."""
    src, layouts = p.get("source") or {}, {x.get("layout") for x in claims._parts(p)}
    if (p.get("review") or {}).get("origin") == "listing" or src.get("listing") or layouts & {"listing", "listing_photo"}:
        return "listing"
    entry = _entry(p.get("topic_id"))
    if (p.get("review") or {}).get("origin") == "services" or src.get("trust") or layouts & _TRUST or (entry and entry["category"] == library.COMPANY):
        return "services"
    return None


def hold(p: dict, caption: str) -> tuple[str, str, str] | None:
    """(code, reason, action) while this regular post may not be used, or None. Developer material has its own rules."""
    made = origin(p)
    if made == "listing" or p.get("category") == "listing":
        return "policy_listing", LISTING, SEE
    if made == "services" or p.get("category") == library.COMPANY or wording.key(caption) in _service_captions():
        return "policy_services", SERVICES, SEE
    what = found(p, caption)
    if what and what[0] == "service":
        return "policy_services", SERVICES, SEE
    said = (p.get("review") or {}).get("purpose") or {}
    if said.get("key") != key(p, caption):
        said = {}
    if p.get("category") == "developer" or said.get("kind") == "property":
        return "purpose", PROPERTY, ASK_ACTION
    if what and what[0] in _FIRM:                 # nothing to answer: only other words or the deal route help
        return "purpose", _FIRM[what[0]].format(what=" ".join(what[1].split())), SEE
    if said.get("kind") == "unsure" or (what and said.get("kind") != "general"):
        if what and what[0] == "custom" and not said:
            return "purpose", ASK_OWN, ASK_ACTION
        return "purpose", ASK.format(what=what[1] if what and what[1] else "someone was not sure"), ASK_ACTION
    return None
