"""Renewing a contract made in this app: a copy of the ORIGINAL with new dates and amounts.

The renewal is a new, linked record. The original record and the PDF kept with it are never
changed. Wording is copied word for word (the Quick contract's wording copy, or the flexible
contract's clauses); values bound to fields (deposit, admin charge, field variables) follow the
new values automatically. Dates or amounts typed literally into the wording are never changed
automatically: they are listed for the user to check.
"""
from __future__ import annotations

import calendar
import copy
import re
from datetime import date, timedelta

from . import domain
from .clauses import render_clause
from . import standard_addendum as std

# The rows of the "new dates and amounts" step, in form order.
ROWS = [
    ("contract_date", "Date of contract", "date"),
    ("start_date", "Contract start date", "date"),
    ("end_date", "Contract end date", "date"),
    ("annual_rent", "Annual rent", "money"),
    ("contract_value", "Contract value", "money"),
    ("security_deposit", "Security deposit", "money"),
]
ADMIN = ("admin_charge", "Admin charge at yearly renewal", "money")
MONTHS = list(calendar.month_name)[1:]


def add_years(d: date, n: int) -> date:
    try:
        return d.replace(year=d.year + n)
    except ValueError:  # 29 February
        return d.replace(year=d.year + n, day=28)


def suggested_dates(old_end: str | None, today: date | None = None) -> dict:
    """Start = the day after the old end date; end = one year less a day; contract date = today."""
    out = {"contract_date": (today or date.today()).isoformat()}
    try:
        end = date.fromisoformat(str(old_end))
    except (TypeError, ValueError):
        return out
    start = end + timedelta(days=1)
    out["start_date"] = start.isoformat()
    out["end_date"] = (add_years(start, 1) - timedelta(days=1)).isoformat()
    return out


def _ordinal(n: int) -> str:
    return f"{n}{'th' if 11 <= n % 100 <= 13 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


_DATE_STYLES = [
    ("dd/mm/yyyy", lambda d, m, mm: f"{d.day:02d}/{d.month:02d}/{d.year}"),
    ("d/m/yyyy", lambda d, m, mm: f"{d.day}/{d.month}/{d.year}"),
    ("dd-mm-yyyy", lambda d, m, mm: f"{d.day:02d}-{d.month:02d}-{d.year}"),
    ("d-m-yyyy", lambda d, m, mm: f"{d.day}-{d.month}-{d.year}"),
    ("dd.mm.yyyy", lambda d, m, mm: f"{d.day:02d}.{d.month:02d}.{d.year}"),
    ("dd/mm/yy", lambda d, m, mm: f"{d.day:02d}/{d.month:02d}/{str(d.year)[2:]}"),
    ("d/m/yy", lambda d, m, mm: f"{d.day}/{d.month}/{str(d.year)[2:]}"),
    ("dd-mm-yy", lambda d, m, mm: f"{d.day:02d}-{d.month:02d}-{str(d.year)[2:]}"),
    ("d-m-yy", lambda d, m, mm: f"{d.day}-{d.month}-{str(d.year)[2:]}"),
    ("iso", lambda d, m, mm: d.isoformat()),
    ("d Month yyyy", lambda d, m, mm: f"{d.day} {m} {d.year}"),
    ("dd Month yyyy", lambda d, m, mm: f"{d.day:02d} {m} {d.year}"),
    ("d Mon yyyy", lambda d, m, mm: f"{d.day} {mm} {d.year}"),
    ("dd Mon yyyy", lambda d, m, mm: f"{d.day:02d} {mm} {d.year}"),
    ("dth Month yyyy", lambda d, m, mm: f"{_ordinal(d.day)} {m} {d.year}"),
    ("dth Mon yyyy", lambda d, m, mm: f"{_ordinal(d.day)} {mm} {d.year}"),
    ("dth of Month yyyy", lambda d, m, mm: f"{_ordinal(d.day)} of {m} {d.year}"),
    ("Month d, yyyy", lambda d, m, mm: f"{m} {d.day}, {d.year}"),
    ("Mon d, yyyy", lambda d, m, mm: f"{mm} {d.day}, {d.year}"),
    ("d-Mon-yyyy", lambda d, m, mm: f"{d.day}-{mm}-{d.year}"),
    ("dd-Mon-yyyy", lambda d, m, mm: f"{d.day:02d}-{mm}-{d.year}"),
]


def date_variants(iso: str) -> list[tuple[str, str]]:
    """(text, style) for the common ways a date is typed, longest first."""
    try:
        d = date.fromisoformat(str(iso))
    except (TypeError, ValueError):
        return []
    m = MONTHS[d.month - 1]
    seen: dict[str, str] = {}
    for code, fn in _DATE_STYLES:
        seen.setdefault(fn(d, m, m[:3]), code)
    return sorted(seen.items(), key=lambda x: len(x[0]), reverse=True)


def format_date_as(iso: str, style: str) -> str:
    d = date.fromisoformat(str(iso))
    m = MONTHS[d.month - 1]
    fn = dict(_DATE_STYLES).get(style) or _DATE_STYLES[0][1]
    return fn(d, m, m[:3])


def date_forms(iso: str) -> list[str]:
    """Common ways a date is typed into wording (searched; never rewritten automatically)."""
    return [t for t, _s in date_variants(iso)]


def money_variants(fils) -> list[tuple[str, str]]:
    if not isinstance(fils, int) or fils < 100_00:  # very small numbers would match too much
        return []
    whole, cents = divmod(fils, 100)
    out = {f"{whole:,}.{cents:02d}": "comma2", f"{whole}.{cents:02d}": "plain2"}
    if not cents:
        out.update({f"{whole:,}": "comma", str(whole): "plain"})
    return sorted(out.items(), key=lambda x: len(x[0]), reverse=True)


def format_money_as(fils: int, style: str) -> str:
    whole, cents = divmod(int(fils), 100)
    if style == "comma" and not cents:
        return f"{whole:,}"
    if style == "plain" and not cents:
        return str(whole)
    if style in ("plain", "plain2"):
        return f"{whole}.{cents:02d}"
    return f"{whole:,}.{cents:02d}"


def money_forms(fils) -> list[str]:
    return [t for t, _s in money_variants(fils)]


def _find(text: str, forms: list[str]) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    for f in forms:
        for m in re.finditer(r"(?<![\w.,/-])" + re.escape(f) + r"(?!\w|[.,/-]\d)", text, flags=re.IGNORECASE):
            if not any(a < m.end() and m.start() < b for a, b in spans):
                spans.append((m.start(), m.end()))
    return spans


def _texts(data: dict) -> list[dict]:
    """The wording that prints as typed, with where it is and where to change it."""
    out = []
    if data.get("flow") == "quick":
        for n, line in enumerate(std.wording_for(data) or [], start=1):
            out.append({"where": f"Addendum clause {n}", "target": "q-wording", "section": "addendum", "text": line})
        q = std.quick(data)
        if (q.get("address_override") or "").strip():
            out.append({"where": "Addendum heading", "target": "q-address", "section": "addendum",
                        "text": q["address_override"]})
    else:
        n = 0
        for c in data.get("clauses") or []:
            if not c.get("included"):
                continue
            n += 1
            where = f"Additional term {n}: {c.get('title') or 'Clause'}"
            out.append({"where": where, "target": f"clause:{c['id']}", "section": "addendum", "text": c.get("text") or ""})
            defs = c.get("vars_def") or {}
            for name, v in (c.get("vars") or {}).items():
                if (defs.get(name) or {}).get("kind") in ("money", "date"):
                    continue  # compared as values in literal_matches
                if isinstance(v, str) and v.strip():
                    out.append({"where": where + " (a value typed in it)", "target": f"clause:{c['id']}",
                                "section": "addendum", "text": v})
        if (data["property"].get("handover_notes") or "").strip() and data["inventory"].get("include"):
            out.append({"where": "Condition notes", "target": "inventory", "section": "addendum",
                        "text": data["property"]["handover_notes"]})
    if data.get("page3", {}).get("mode") == "lines":
        for i, line in enumerate(data["page3"].get("lines") or [], start=1):
            out.append({"where": f"Page 3 line {i}", "target": "page3", "section": "addendum", "text": line})
    pay = data.get("payment") or {}
    if pay.get("method") == "custom" and (pay.get("custom_text") or "").strip():
        out.append({"where": "Mode of payment", "target": "payment_mode", "section": "terms", "text": pay["custom_text"]})
    return out


def literal_matches(data: dict, old: dict) -> list[dict]:
    """Last year's dates or amounts typed into the wording itself (not filled in from the form)."""
    wanted = []
    for key, label, kind in [*ROWS, ADMIN]:
        v = old.get(key)
        forms = date_forms(v) if kind == "date" else money_forms(v)
        if forms:
            wanted.append((key, label, forms))
    out = []
    for t in _texts(data):
        for key, label, forms in wanted:
            for a, b in _find(t["text"], forms):
                lo, hi = max(0, a - 50), min(len(t["text"]), b + 50)
                out.append({"key": key, "label": label, "found": t["text"][a:b], "where": t["where"],
                            "target": t["target"], "section": t["section"],
                            "excerpt": ("…" if lo else "") + t["text"][lo:hi] + ("…" if hi < len(t["text"]) else "")})
    if data.get("flow") != "quick":
        n = 0
        for c in data.get("clauses") or []:
            if not c.get("included"):
                continue
            n += 1
            for name, vdef in (c.get("vars_def") or {}).items():
                kind, raw = vdef.get("kind"), (c.get("vars") or {}).get(name)
                if kind not in ("money", "date") or raw in (None, ""):
                    continue
                for key, label, k in [*ROWS, ADMIN]:
                    same = (kind == "money" and k == "money" and _as_int(raw) == old.get(key)) or \
                           (kind == "date" and k == "date" and str(raw) == str(old.get(key)))
                    if same and old.get(key) not in (None, ""):
                        text, _m = render_clause(c, data)
                        out.append({"key": key, "label": label, "found": str(vdef.get("label") or name),
                                    "where": f"Additional term {n}: {c.get('title') or 'Clause'}",
                                    "target": f"clause:{c['id']}", "section": "addendum",
                                    "excerpt": text[:160] + ("…" if len(text) > 160 else "")})
    return out


def _as_int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def old_values(data: dict) -> dict:
    out = {key: domain.field_value(data, key) for key, _l, _k in ROWS}
    if data.get("flow") == "quick":
        out["admin_charge"] = std.quick(data).get("admin_charge")
    return out


def start(src: dict, src_id: str, src_title: str, today: date | None = None) -> dict:
    """The new renewal draft's data, from a created contract's data."""
    data = domain.reset_for_duplicate(src)
    old = old_values(src)
    data["renewal_of"] = src_id
    data["renewal"] = {"original_title": src_title, "old": old}
    for key, v in suggested_dates(old.get("end_date"), today).items():
        label = {"contract_date": "Suggested: today", "start_date": "Suggested: the day after the old end date",
                 "end_date": "Suggested: one year less a day"}[key]
        data["fields"][key] = {"v": v, "src": {"type": "suggested", "label": label}}
    for key, _l, kind in ROWS:
        if kind == "money" and old.get(key) is not None:
            data["fields"][key] = {"v": old[key], "src": {"type": "renewal", "label": "Same as last year"}}
    return data


def summary(data: dict) -> dict:
    """What the renewal step and its review show: each row's old and new value, and wording to check."""
    r = data.get("renewal") or {}
    old = r.get("old") or {}
    rows = []
    for key, label, kind in ROWS:
        f = data["fields"].get(key) or {}
        rows.append({"key": key, "label": label, "kind": kind, "old": old.get(key), "new": f.get("v"),
                     "source": (f.get("src") or {}).get("label") if (f.get("src") or {}).get("type") in
                     ("suggested", "renewal") else None})
    if data.get("flow") == "quick" and old.get("admin_charge") is not None:
        new = std.quick(data).get("admin_charge")
        rows.append({"key": "admin_charge", "label": ADMIN[1], "kind": "money", "old": old["admin_charge"], "new": new,
                     "source": "Same as last year" if new == old["admin_charge"] else None})
    return {"original_title": r.get("original_title"), "rows": rows, "literal": literal_matches(data, old)}
