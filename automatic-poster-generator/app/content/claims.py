"""Narrow wording checks for claims a customer could rely on (no AI, no OCR, no internet).

Two results only:

* ``promises``: absolute no-risk investment promises. No evidence makes these true, so they are
  blocked on every kind of post until the wording is changed.
* ``compare``: specific claims (yields, market figures, guarantees, dated promotions) that a person
  must compare with the source or the developer's original. The app finds the wording and shows it
  next to the material; it never decides that a claim is true.

Only words typed in the post are read. Words inside a developer's picture are not: a person reads those.
"""
from __future__ import annotations

import re

from .. import db

_URL = re.compile(r"https?://\S+")
_SPLIT = re.compile(r"[!?;](?:\s|$)|\.(?:\s|$)|\n+|\s[•|]\s")
PCT = r"\d{1,3}(?:[.,]\d+)?\s?(?:%|per\s?cent\b)"
MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"
DATE = rf"(?:\b\d{{1,2}}(?:st|nd|rd|th)?\s+{MONTH}\b|\b{MONTH}\s+\d{{1,2}}\b|\b\d{{1,2}}[/.]\d{{1,2}}[/.]20\d\d\b|\b20\d\d-\d\d-\d\d\b)"
_N = r"(?:no|not|never|nothing|nobody|without|neither|cannot|can[’']?t|don[’']?t|doesn[’']?t|won[’']?t|isn[’']?t|aren[’']?t)"
_WARN = re.compile(r"\b(?:beware|be (?:wary|careful) (?:of|with|if)|myth|too good to be true|red flag|"
                   r"avoid (?:any|anyone|anybody|agents|offers|schemes|promises)|"
                   r"(?:anyone|someone|somebody|anybody) (?:who )?(?:offers|offering|promis\w+|guarantee\w*|says|tells))\b", re.I)

# ---- absolute promises
_RISK = re.compile(r"\brisk[\s-]*free\b|\b(?:no|zero)[\s-]risks?\b(?![\s-]*free)|\bwithout (?:any )?risks?\b|"
                   r"(?<![\d.,])0\s?% risk\b|\b(?:can[’']?t|cannot|never) lose\b|\b100\s?% (?:safe|secure)\b|"
                   r"\bguaranteed to (?:rise|grow|increase|profit|appreciate|make)\b", re.I)
_RISK_FILL = (r"(?:such|thing|as|a|an|any|is|are|be|the|truly|completely|entirely|totally|really|ever|100%|"
              r"investments?|investing|property|properties|purchase|market|buying|off-plan|deal|comes?|can|one|that)")
_RISK_NEG = re.compile(rf"\b{_N}(?:\s+{_RISK_FILL}){{0,5}}\s+$", re.I)
_HARMLESS = re.compile(r"^\s*(?:(?:in|to|of) (?:asking|missing|contacting|talking)|(?:consultation|chat|viewing|valuation|call)\b)", re.I)

# ---- claims to compare
_RETURN = re.compile(r"\b(?:yields?|returns?|roi|rental income|appreciation|capital growth)\b", re.I)
_MARKET = re.compile(r"\b(?:prices?|rents?|rental|sales|transactions?|demand|market|average|rose|rise[ns]?|risen|increased?|"
                     r"grew|growth|fell|fall|drop(?:ped)?|declined?|higher|lower|occupancy|investors|buyers)\b", re.I)
_BIG = re.compile(r"\b(?:AED|Dhs?\.?)\s?\d[\d,.]*\s?(?:billion|bn|trillion|tn)\b", re.I)
_MID = re.compile(r"\b(?:AED|Dhs?\.?)\s?\d[\d,.]*(?:\s?(?:million|m))?\b", re.I)
_COUNT = re.compile(r"\b\d[\d,]{2,}\s+(?:\w+\s+){0,3}(?:transactions|deals|sales|units|homes|buyers|investors)\b", re.I)
_AVERAGE = re.compile(r"\baverage\b", re.I)
_GUAR = re.compile(r"\bguarantee[ds]?\b|\bassured\b", re.I)
_GUAR_OF = re.compile(r"\b(?:returns?|yields?|roi|income|rents?|rental|profits?|growth|appreciation|capital|buy-?back)\b", re.I)
_GUAR_FILL = (r"(?:a|an|any|be|is|are|the|of|or|offers?|promises?|give|provide|fixed|ever|always|that|this|returns?|yields?|"
              r"rental|income|profits?|investments?|can|will|for|your|our|we|you|one|body|future|performance|prices?)")
_GUAR_NEG = re.compile(rf"\b{_N}(?:\s+{_GUAR_FILL}){{0,6}}\s+$", re.I)
_PROMO = re.compile(rf"{PCT}\s*(?:off|discount)|\b(?:discount|offer|promotion|launch price|payment plan|waiver|waived|cashback)\b", re.I)
DEADLINE = re.compile(rf"\b(?:last (?:day|chance|days)|final (?:day|days|hours|week)|ends? (?:today|tonight|tomorrow|soon|this week)|"
                      rf"(?:today|tonight|this weekend|this week) only|limited[\s-]time|hurry|"
                      rf"(?:ends?|until|till|before|by|valid (?:to|until|till)|expires?)(?: on)? {DATE})", re.I)
_DATE = re.compile(DATE, re.I)
_TERMS = re.compile(rf"{PCT}|\b(?:AED|Dhs?\.?)\s?\d|\b\d{{2}}/\d{{2}}\b", re.I)
_NOW = re.compile(r"\b(?:now|today|currently|this (?:week|month|quarter|year))\b", re.I)
_PERIOD = re.compile(r"\b(?:Q[1-4]|H[12]|(?:first|second|third|fourth) (?:quarter|half)(?: of)?|" + MONTH + r")?\s?20\d\d\b", re.I)
_FIGURE = re.compile(rf"(?P<q>\b(?:up to|from|as much as|as low as|starting (?:at|from)|gross|net|around|about|nearly|over)\s+)?"
                     rf"(?P<v>{PCT}|\b(?:AED|Dhs?\.?)\s?\d[\d,.]*\d?(?:\s?(?:billion|bn|million|m|trillion|tn)\b)?)", re.I)
_FIGURE_LAYOUTS = {"insight", "stat", "bigword", "market_notes"}      # the only layouts that draw the big figure


def _parts(p: dict) -> list[dict]:
    comp = p.get("composition") or {}
    return [x for x in [comp] + list(comp.get("slides") or []) if isinstance(x, dict)]


def flyers(p: dict) -> list[str]:
    """The developer files this post is made from: its recorded original and any it shows, on any slide."""
    found = [(p.get("source") or {}).get("asset_id")] + [x.get("source_asset") for x in _parts(p)]
    for x in _parts(p):
        a = (x.get("background") or {}).get("asset_id")
        if a and db.one("SELECT id FROM assets WHERE id=? AND kind='developer_original'", (a,)):
            found.append(a)
    return list(dict.fromkeys(a for a in found if a))


def deal_of(p: dict) -> dict | None:
    """What the app recorded for a one-picture deal (Milestone 2A), or None for every other post. The record is
    in the app-only part of the review; the uploaded flyer carries the mark too, so replacing a post's source,
    copying it or using the flyer in another post does not lose the rule."""
    d = (p.get("review") or {}).get("deal")
    if isinstance(d, dict) and d:
        return d
    for i in flyers(p):
        a = db.one("SELECT meta FROM assets WHERE id=?", (i,))
        mark = ((a or {}).get("meta") or {}).get("single_flyer") if isinstance((a or {}).get("meta"), dict) else None
        if mark:
            return {"asset_id": i, **mark}
    return None


def parent_deal(p: dict) -> dict | None:
    """The one-picture deal this post was made from (a teaser, or a copy of one), or None. The app keeps the
    link in its own part of the review, so changing the source does not lose it."""
    for i in dict.fromkeys(((p.get("review") or {}).get("from_deal"), (p.get("source") or {}).get("from_post"))):
        q = db.one("SELECT * FROM posts WHERE id=?", (i,)) if i and i != p.get("id") else None
        if q and deal_of(q):
            return q
    return None


def is_developer(p: dict) -> bool:
    """Developer material, whatever the post calls itself."""
    return p.get("kind") == "developer" or any(x.get("layout") == "developer" for x in _parts(p)) or bool(flyers(p))


def is_offer(p: dict) -> bool:
    """Developer material, or a post that promotes it (a teaser made from a deal)."""
    return p.get("category") == "developer" or bool((p.get("source") or {}).get("from_post")) \
        or bool((p.get("review") or {}).get("from_deal")) or is_developer(p)


def _blocks(p: dict) -> list[tuple[str, str]]:
    """(where, words) for everything typed that the public sees."""
    comp = p.get("composition") or {}
    slides = comp.get("slides") or []
    out = [("Caption", str(p.get("caption") or "")),
           ("Hashtags", re.sub(r"(?<=[a-z])(?=[A-Z])", " ", str(p.get("hashtags") or "")).replace("#", " "))]
    for i, part in enumerate(slides or [comp], 1):
        t = dict(part.get("text") or {})
        where = f"Slide {i}" if slides else "Poster"
        big = [str(t.pop(k)) for k in ("figure", "figure_label", "label", "period") if t.get(k)]
        layout = part.get("layout") or ("cover" if i == 1 else "end" if i == len(slides) else "step")
        if big and layout in _FIGURE_LAYOUTS:
            out.append((where, " ".join(big)))
        head = " ".join(str(t.pop(k)) for k in ("headline", "accent") if t.get(k))
        out.append((where, head))
        for k, v in t.items():
            if k != "source_line":
                out += [(where, str(x)) for x in (v if isinstance(v, list) else [v]) if x]
    return out


# ---- one claim spread over a picture's fields ("9%" large, "Net rental yield" under it)
_BARE = re.compile(rf"^\W*(?:(?:up to|from|as much as|gross|net|around|about|nearly|over|now)\s+)*{PCT}\+?"
                   r"(?:\s+(?:gross|net|p\.?a\.?|(?:a|per) year|today|now))*\W*$", re.I)
_MOVED = re.compile(r"\b(?:rose|rise[ns]?|risen|increased?|grew|growth|fell|fall|drop(?:ped)?|declined?|higher|lower)\b", re.I)
_SAYS = re.compile(rf"{_MOVED.pattern}|\b(?:prices?|rents?|rental|sales|transactions?|occupancy|average)\b|"
                   r"\bof (?:all )?(?:\w+ )?(?:buyers|investors|sales|deals|transactions|homes|units)\b", re.I)
_COST = re.compile(r"\b(?:fees?|deposit|down[\s-]?payment|vat|tax|commission|mortgage|loan|instal?ments?|costs?|charges?|"
                   r"booking|handover|payment plan|monthly|ownership)\b", re.I)


def _spread(p: dict) -> list[tuple[str, str, bool]]:
    """(where, figure + words shown with it, is it a no-risk promise) for claims no single field makes."""
    comp = p.get("composition") or {}
    slides = comp.get("slides") or []
    out = []
    for i, part in enumerate(slides or [comp], 1):
        t = part.get("text") or {}
        layout = part.get("layout") or ("cover" if i == 1 else "end" if i == len(slides) else "step")
        big = layout in _FIGURE_LAYOUTS
        where = f"Slide {i}" if slides else "Poster"
        word = lambda *keys: " ".join(str(t[k]) for k in keys if t.get(k)).strip()      # noqa: E731
        head = [x for x in (word("figure_label") if big else "", word("headline", "accent"), word("kicker")) if x]
        rest = [str(x) for k, v in t.items() if k not in ("figure", "figure_label", "label", "period", "headline", "accent", "kicker", "source_line", "cta")
                for x in (v if isinstance(v, list) else [v]) if x]
        figure = word("figure") if big else ""
        if figure:                                      # "100%" + "Safe investment", "Zero" + "Risk"
            out += [(where, f"{figure} {s}", True) for x in head for s in _sentences(x)[:1]
                    if _promise(f"{figure} {s}") and not _promise(s)]
        source = _sentences(word("source_line"))
        for fig in ([figure] if figure else []) + head + rest:
            if not re.search(PCT, fig, re.I) or re.search(r"\b100\s?%", fig) or _kind(fig, False):
                continue
            alone = fig is figure or bool(_BARE.match(fig))
            if not alone and fig not in head:
                continue                                # an ordinary sentence with a figure is read by itself
            near = [s for x in head if x is not fig for s in _sentences(x)]
            if _COST.search(" ".join([fig] + near)) and not any(_RETURN.search(s) or _MOVED.search(s) for s in near):
                continue                                # "4%" + "Transfer fee": a cost to budget, not a market claim
            said = [s for s in near + [s for x in rest if x is not fig for s in _sentences(x)]
                    if _RETURN.search(s) or (alone and _SAYS.search(s))] + [s for s in source if _RETURN.search(s)]
            if said:
                out.append((where, f"{fig} {said[0]}", False))
                break
    return out


def _source_lines(p: dict) -> list[tuple[str, str]]:
    comp = p.get("composition") or {}
    slides = comp.get("slides") or []
    return [(f"Slide {i}" if slides else "Poster", s) for i, part in enumerate(slides or [comp], 1)
            for s in _sentences(str((part.get("text") or {}).get("source_line") or ""))]


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in _SPLIT.split(_URL.sub(" ", text)) if s.strip()]


def _promise(s: str) -> bool:
    if _WARN.search(s):
        return False
    return any(not _RISK_NEG.search(s[:m.start()]) and not _HARMLESS.match(s[m.end():]) for m in _RISK.finditer(s))


def _guarantee(s: str) -> bool:
    if _WARN.search(s) or not _GUAR_OF.search(s):
        return False
    return any(not _GUAR_NEG.search(s[:m.start()]) for m in _GUAR.finditer(s))


def _kind(s: str, developer: bool) -> str | None:
    if _guarantee(s):
        return "guarantee"
    pct = re.search(PCT, s, re.I)
    if pct and _RETURN.search(s):
        return "yield"
    if _PROMO.search(s) and (DEADLINE.search(s) or _DATE.search(s)):
        return "promotion"
    if (pct and _MARKET.search(s)) or _BIG.search(s) or _COUNT.search(s) or (_AVERAGE.search(s) and _MID.search(s)):
        return "figure"
    if developer and (_TERMS.search(s) or DEADLINE.search(s)):
        return "terms"
    return None


def figures(text: str) -> list[str]:
    """Every percentage or AED amount, with the word that limits it ("up to 8%", "gross 7%")."""
    return [" ".join(m.group(0).split()) for m in _FIGURE.finditer(text or "")][:20]


def _value(fig: str) -> str:
    m = _FIGURE.search(fig)
    v = re.sub(r"[\s,]", "", (m.group("v") if m else fig).lower())
    for a, b in (("percent", "%"), ("billion", "bn"), ("million", "m"), ("trillion", "tn"), ("dhs.", "aed"), ("dhs", "aed")):
        v = v.replace(a, b)
    return v.rstrip(".")


def _notes(s: str, src: dict) -> list[str]:
    notes = []
    known = [str(f) for f in src.get("figures") or []]
    if "figures" in src:
        by_value = {_value(f): f for f in known}
        for fig in figures(s):
            told = by_value.get(_value(fig))
            if told is None:
                notes.append(f"{fig} is not in the short news summary the app has. Find it in the article itself.")
            elif (_FIGURE.search(told).group("q") or "") and not (_FIGURE.search(fig).group("q") or ""):
                notes.append(f"The source says “{told}”. Keep those words.")
    period = str(src.get("period") or "") or (_PERIOD.search(s).group(0).strip() if _PERIOD.search(s) else "")
    if period and _NOW.search(s):
        notes.append(f"The figure is for {period}. Do not describe it as today’s.")
    return notes


def find(p: dict) -> dict:
    """{"promises": [{where, text}], "compare": [{where, text, kind, notes}]}"""
    dev, src = is_offer(p), p.get("source") or {}
    out = {"promises": [], "compare": []}
    seen = set()
    for where, text in _blocks(p):
        for s in _sentences(text):
            short = s if len(s) <= 220 else s[:217] + "…"
            if (where, short) in seen:
                continue
            seen.add((where, short))
            if _promise(s):
                out["promises"].append({"where": where, "text": short})
                continue
            kind = _kind(s, dev)
            if kind:
                out["compare"].append({"where": where, "text": short, "kind": kind, "notes": _notes(s, src)})
    for where, s in _source_lines(p):          # an attribution is free; a promise or a return is not
        if _promise(s):
            out["promises"].append({"where": where, "text": s[:220]})
        elif _kind(s, False) in ("guarantee", "yield"):
            out["compare"].append({"where": where, "text": s[:220], "kind": _kind(s, False), "notes": _notes(s, src)})
    for where, s, promise in _spread(p):
        if promise:
            out["promises"].append({"where": where, "text": s[:220]})
        elif not any(c["where"] == where and s.startswith(c["text"]) for c in out["compare"]):
            out["compare"].append({"where": where, "text": s[:220], "kind": _kind(s, False) or "figure", "notes": _notes(s, src)})
    return out


def urgent(p: dict) -> str | None:
    """The first deadline wording typed in the post ("last day", "ends 5 January"), or None."""
    for _where, text in _blocks(p):
        m = DEADLINE.search(_URL.sub(" ", text))
        if m:
            return " ".join(m.group(0).split())
    return None
