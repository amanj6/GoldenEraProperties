"""When a developer's offer ends (one stored answer, compared with the Dubai clock each time it matters).

``review.offer_end`` is one of:

* ``{"choice": "date", "date": "2027-01-05"}``: good through the end of that day in Dubai
* ``{"choice": "date", "date": "2027-01-05", "time": "17:00"}``: ends at that time in Dubai
* ``{"choice": "none"}``: a person checked the material and it states no end
* ``{"choice": "unsure"}``: not known yet, so the offer waits

Nothing runs on a timer and a missing answer never means "no end". The AI spending records keep
their own UTC dates; nothing here touches them.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

DUBAI = timezone(timedelta(hours=4))       # Dubai has no daylight saving
QUESTION = "When does this offer end?"


def now() -> datetime:                     # tests replace this
    return datetime.now(DUBAI)


def _day(text) -> date | None:
    try:
        return date.fromisoformat(text) if isinstance(text, str) and len(text) == 10 else None
    except ValueError:
        return None


def ends_at(o: dict | None) -> datetime | None:
    """The first moment the offer is no longer valid, or None when there is no usable date."""
    o = o or {}
    d = _day(o.get("date")) if o.get("choice") == "date" else None
    if not d:
        return None
    if o.get("time"):
        try:
            t = datetime.strptime(o["time"], "%H:%M").time()
        except (TypeError, ValueError):
            return None
        return datetime.combine(d, t, DUBAI)
    return datetime.combine(d, datetime.min.time(), DUBAI) + timedelta(days=1)


def ended(o: dict | None) -> bool:
    e = ends_at(o)
    return bool(e and now() >= e)


def label(o: dict | None) -> str:
    """"5 January 2027, 17:00", for people."""
    d = _day((o or {}).get("date"))
    return f"{d.day} {d:%B %Y}" + (f", {o['time']}" if o.get("time") else "") if d else ""


def read(raw) -> dict:
    """The answer from the screen, checked. Raises ValueError with a plain message."""
    raw = raw if isinstance(raw, dict) else {}
    choice = raw.get("choice")
    if choice in ("none", "unsure"):
        return {"choice": choice}
    if choice != "date":
        raise ValueError(f"Please answer: {QUESTION}")
    o = {"choice": "date", "date": raw.get("date")}
    if raw.get("time"):
        o["time"] = raw["time"]
    if not ends_at(o):
        raise ValueError("Please enter the date the offer ends (and a correct time, if you add one).")
    o["date"] = _day(o["date"]).isoformat()          # one spelling, so dates can be compared
    if ended(o):
        raise ValueError(f"That offer has already ended ({label(o)}). Check the date, or leave it for later.")
    return o
