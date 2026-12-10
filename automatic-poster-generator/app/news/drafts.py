"""Rule-based news drafts. No AI: the app keeps the publisher's own headline,
attributes it, and only lifts a figure when the *headline itself* states both a
value and the period it refers to (e.g. "AED 252 billion in Q1 2026"). Every
news draft is marked as needing review against the source."""
from __future__ import annotations

import re
from datetime import datetime

MONEY = re.compile(r"\b(AED|Dh|Dhs|Dhs\.)\s?([\d][\d,]*(?:\.\d+)?)\s?(billion|bn|million|m|trillion|tn)\b", re.I)
PERCENT = re.compile(r"\b(\d{1,3}(?:\.\d+)?)\s?(%|per cent|percent)", re.I)
PERIOD = re.compile(
    r"\b(?:(Q[1-4])|(H[12])|(first|second|third|fourth) quarter(?: of)?|(first|second) half(?: of)?|"
    r"(January|February|March|April|May|June|July|August|September|October|November|December))?\s?(?:of\s)?(20\d\d)\b",
    re.I)
_ORD = {"first": "1", "second": "2", "third": "3", "fourth": "4"}


def fmt_date(iso: str | None) -> str:
    """'9 Apr 2026' (portable: no %-d, which Windows does not support)."""
    if not iso:
        return "date unknown"
    try:
        d = datetime.fromisoformat(iso)
    except ValueError:
        return "date unknown"
    return f"{d.day} {d.strftime('%b %Y')}"


def extract_figure(title: str) -> dict | None:
    """Only returns a figure when value AND period are both in the headline."""
    per = PERIOD.search(title)
    if not per or not per.group(6):
        return None
    if per.group(1):
        period = f"{per.group(1).upper()} {per.group(6)}"
    elif per.group(2):
        period = f"{per.group(2).upper()} {per.group(6)}"
    elif per.group(3):
        period = f"Q{_ORD[per.group(3).lower()]} {per.group(6)}"
    elif per.group(4):
        period = f"H{_ORD[per.group(4).lower()]} {per.group(6)}"
    elif per.group(5):
        period = f"{per.group(5).capitalize()} {per.group(6)}"
    else:
        period = per.group(6)
    m = MONEY.search(title)
    if m:
        unit = m.group(3).lower()
        unit = {"billion": "bn", "million": "m", "trillion": "tn"}.get(unit, unit)
        return {"figure": f"AED {m.group(2)}{unit}", "period": period, "kind": "value",
                "label": f"As reported for {period}"}
    p = PERCENT.search(title)
    if p:
        return {"figure": f"{p.group(1)}%", "period": period, "kind": "percent",
                "label": f"Change as reported for {period}"}
    return None


_BREAKS = (": ", " – ", " — ", " - ", "; ", ", ", " as ", " amid ", " after ", " while ", " with ", " despite ")


def short_hook(title: str, max_words: int = 8) -> str:
    """A shorter cover line taken from the publisher's own headline: the words up to its
    first natural break (":", ",", " as ", ...), if that leaves 3 to max_words words.
    Nothing is reworded, so the meaning stays the publisher's. Otherwise the full title."""
    title = " ".join((title or "").split())
    if len(title.split()) <= max_words:
        return title
    best = None
    low = title.lower()
    for b in _BREAKS:
        i = low.find(b)
        if i > 0:
            part = title[:i].rstrip(" ,;:–—-")
            n = len(part.split())
            if 3 <= n <= max_words and (best is None or i < best[0]):
                best = (i, part)
    return best[1] if best else title


def news_text(item: dict) -> dict:
    pub = item.get("publisher") or "the publisher"
    date_s = fmt_date(item.get("published_at"))
    fig = extract_figure(item.get("title", ""))
    src_line = f"Source: {pub}, published {date_s}" if item.get("published_at") else f"Source: {pub} (publication date unknown – check before posting)"
    if fig:
        src_line += f". Period: {fig['period']}"
    title = item.get("title", "")
    hook = short_hook(title)
    text = {
        "kicker": "In the news",
        "headline": hook,
        "body": title if hook != title else "",   # the full headline stays on the poster, smaller
        "cta": "Ask us what this means for you",
        "source_line": src_line,
    }
    if fig:
        text["figure"] = fig["figure"]
        text["figure_label"] = fig["label"]
    return {"text": text, "figure": fig}


def news_caption(item: dict) -> tuple[str, list[str]]:
    pub = item.get("publisher") or "the publisher"
    date_s = fmt_date(item.get("published_at"))
    cap = (f"In the news: {item.get('title', '')}\n\n"
           f"[Add one sentence in your own words: who might find this useful, and what can they do next?]\n\n"
           f"Source: {pub}, {date_s}. {item.get('url', '')}\n\n"
           f"Questions about what this could mean for you? Send us a message.")
    tags = ["#DubaiRealEstate", "#DubaiPropertyNews", "#GoldenEraProperties"]
    if item.get("category") == "infrastructure":
        tags.append("#DubaiInfrastructure")
    elif item.get("category") == "economy":
        tags.append("#DubaiEconomy")
    else:
        tags.append("#DubaiProperty")
    return cap, tags


def review_state(item: dict) -> dict:
    return {
        "status": "needs_review",
        "label": "Review headline and source",
        "date_known": bool(item.get("published_at")),
        "needs_date": not bool(item.get("published_at")),
    }
