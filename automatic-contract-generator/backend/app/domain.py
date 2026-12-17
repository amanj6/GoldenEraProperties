"""Tenancy draft: field definitions, formatting, validation and completeness.

A draft is stored as JSON (`Draft.data`, schema version 1). Every form value
lives in `fields[key] = {"v": value, "src": {...}}`.

The user checks everything once, on the final review, and signs it off
(`review.py`). The sign-off is stored server-side as hashes of what was shown;
the client cannot write it.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation

SCHEMA_VERSION = 1
DOC_TYPES = {"tenancy": "Tenancy contract"}  # "sale" reserved for a future module; not implemented.


@dataclass(frozen=True)
class FieldDef:
    key: str
    label: str
    section: str  # parties | property | terms
    kind: str = "text"  # text | date | money | eid | email | phone | area | usage | digits
    role: str | None = None  # owner | lessor | tenant
    required: bool = False
    company_only: bool = False
    person_only: bool = False


FIELDS: list[FieldDef] = [
    FieldDef("contract_date", "Date of contract", "terms", "date", required=True),
    FieldDef("owner_name", "Owner's name", "parties", role="owner", required=True),
    FieldDef("lessor_name", "Lessor's name", "parties", role="lessor", required=True),
    FieldDef("lessor_eid", "Lessor's Emirates ID", "parties", "eid", role="lessor"),
    FieldDef("lessor_licence_no", "Lessor licence no.", "parties", role="lessor", company_only=True, required=True),
    FieldDef("lessor_licensing_authority", "Lessor licensing authority", "parties", role="lessor", company_only=True, required=True),
    FieldDef("lessor_email", "Lessor's email", "parties", "email", role="lessor"),
    FieldDef("lessor_phone", "Lessor's phone", "parties", "phone", role="lessor"),
    FieldDef("tenant_name", "Tenant's name", "parties", role="tenant", required=True),
    FieldDef("tenant_eid", "Tenant's Emirates ID", "parties", "eid", role="tenant"),
    FieldDef("tenant_licence_no", "Tenant licence no.", "parties", role="tenant", company_only=True, required=True),
    FieldDef("tenant_licensing_authority", "Tenant licensing authority", "parties", role="tenant", company_only=True, required=True),
    FieldDef("tenant_email", "Tenant's email", "parties", "email", role="tenant"),
    FieldDef("tenant_phone", "Tenant's phone", "parties", "phone", role="tenant"),
    FieldDef("property_usage", "Property usage", "property", "usage", required=True),
    FieldDef("plot_no", "Plot no.", "property", "digits"),
    FieldDef("makani_no", "Makani no.", "property", "digits"),
    FieldDef("building_name", "Building name", "property", required=True),
    FieldDef("property_no", "Property no.", "property", required=True),
    FieldDef("property_type", "Property type", "property", required=True),
    FieldDef("area_sqm", "Property area (sq m)", "property", "area"),
    FieldDef("location", "Location", "property", required=True),
    FieldDef("dewa_premises_no", "Premises no. (DEWA)", "property", "digits"),
    FieldDef("start_date", "Contract start date", "terms", "date", required=True),
    FieldDef("end_date", "Contract end date", "terms", "date", required=True),
    FieldDef("contract_value", "Contract value", "terms", "money", required=True),
    FieldDef("annual_rent", "Annual rent", "terms", "money", required=True),
    FieldDef("security_deposit", "Security deposit amount", "terms", "money"),
    FieldDef("payment_mode", "Mode of payment", "terms", required=True),
]
FIELD_BY_KEY = {f.key: f for f in FIELDS}
USAGES = ("residential", "commercial", "industrial")
FURNISHING = {
    "furnished": "furnished",
    "unfurnished": "unfurnished",
    "partly_furnished": "partly furnished",
    "unknown": None,
}
SECTIONS = ("parties", "property", "terms", "addendum")

# Profile fields that may be applied to each role. Owner appears on the form by name only.
ROLE_PROFILE_MAP = {
    "owner": {"name": "owner_name"},
    "lessor": {
        "name": "lessor_name", "emirates_id": "lessor_eid", "licence_no": "lessor_licence_no",
        "licensing_authority": "lessor_licensing_authority", "email": "lessor_email", "phone": "lessor_phone",
    },
    "tenant": {
        "name": "tenant_name", "emirates_id": "tenant_eid", "licence_no": "tenant_licence_no",
        "licensing_authority": "tenant_licensing_authority", "email": "tenant_email", "phone": "tenant_phone",
    },
}
PROPERTY_PROFILE_FIELDS = [
    "property_usage", "plot_no", "makani_no", "building_name", "property_no",
    "property_type", "area_sqm", "location", "dewa_premises_no",
]
PROPERTY_IDENTIFIERS = ["plot_no", "makani_no", "dewa_premises_no", "property_no", "building_name"]


# --- value handling ---------------------------------------------------------------

ARABIC_RE = re.compile(r"[؀-ۿݐ-ݿࢠ-ࣿﭐ-﷿ﹰ-﻿]")


def has_arabic(s: str) -> bool:
    return bool(ARABIC_RE.search(s or ""))


def printable_problem(s: str) -> str | None:
    """Text that our embedded PDF fonts can't show is refused, never altered."""
    if has_arabic(s):
        return ("Arabic text can't be printed into this form yet. Keep the original on file and "
                "enter the English version exactly as shown on the document.")
    try:
        s.encode("cp1252")
    except UnicodeEncodeError:
        bad = sorted({c for c in s if not _cp1252(c)})
        return f"These characters can't be printed: {' '.join(bad)}. Please replace them."
    return None


def _cp1252(c: str) -> bool:
    try:
        c.encode("cp1252")
        return True
    except UnicodeEncodeError:
        return False


def parse_money_to_fils(raw) -> int | None:
    """'120,000.50' -> 12000050. Returns None for blank; raises ValueError if invalid."""
    if raw is None:
        return None
    if isinstance(raw, int):
        return raw
    s = str(raw).strip().replace(",", "").replace("AED", "").replace("aed", "").strip()
    if s == "":
        return None
    try:
        d = Decimal(s)
    except InvalidOperation as exc:
        raise ValueError("Enter an amount like 85,000 or 85000.50") from exc
    if d < 0 or d.as_tuple().exponent < -2:
        raise ValueError("Enter a positive amount with at most 2 decimals")
    return int(d * 100)


def format_aed(fils: int | None) -> str:
    if fils is None:
        return ""
    whole, part = divmod(int(fils), 100)
    s = f"AED {whole:,}"
    if part:
        s += f".{part:02d}"
    return s


def format_date(iso: str | None) -> str:
    if not iso:
        return ""
    d = date.fromisoformat(iso)
    return d.strftime("%d/%m/%Y")


def format_area(raw: str | None) -> str:
    if not raw:
        return ""
    return str(raw)


# --- identity documents -----------------------------------------------------------
# A lessor or tenant who is a person is identified either by an Emirates ID or by a passport or
# national ID card from another country. The number is stored in "{role}_eid" in both cases;
# parties["{role}_id_type"] says which, and the form prints the document type and country with it.
ID_TYPES = ("emirates_id", "other")
ID_DOCS = {"passport": "Passport", "national_id": "National ID"}


def id_type(data: dict, role: str) -> str:
    t = (data.get("parties") or {}).get(f"{role}_id_type")
    return t if t in ID_TYPES else "emirates_id"


def field_label(data: dict, key: str) -> str:
    f = FIELD_BY_KEY[key]
    if f.kind == "eid" and id_type(data, f.role) == "other":
        return f"{f.role.capitalize()}'s passport / ID no."
    return f.label


def field_display(data: dict, key: str) -> str:
    """The exact text printed on the form, with the draft's context (ID type)."""
    f = FIELD_BY_KEY[key]
    v = field_value(data, key)
    if f.kind == "eid" and v not in (None, "") and id_type(data, f.role) == "other":
        p = data["parties"]
        doc = ID_DOCS.get(p.get(f"{f.role}_id_doc") or "passport", "Passport")
        country = (p.get(f"{f.role}_id_country") or "").strip()
        return f"{doc} {v}" + (f" ({country})" if country else "")
    return display_value(key, v)


def other_id_problem(value: str) -> str | None:
    v = value.strip()
    if has_arabic(v):
        return "Enter the number in English letters and digits, as printed on the document."
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 \-/]{2,28}[A-Za-z0-9]", v):
        return "A passport or ID number is 4 to 30 letters and digits (dashes and spaces allowed)."
    return None


def display_value(key: str, value) -> str:
    """The exact text printed on the form for a field."""
    if value in (None, ""):
        return ""
    f = FIELD_BY_KEY[key]
    if f.kind == "money":
        return format_aed(int(value))
    if f.kind == "date":
        return format_date(value)
    if f.kind == "usage":
        return str(value).capitalize()
    if f.kind == "area":
        return f"{value} sq m"
    return str(value)


def validate_field(key: str, value, id_kind: str = "emirates_id") -> str | None:
    """Return a human message if the value is not acceptable, else None."""
    if value in (None, ""):
        return None
    f = FIELD_BY_KEY[key]
    if f.kind == "money":
        if not isinstance(value, int) or value < 0:
            return "Amount must be stored as a whole number of fils."
        return None
    if f.kind == "date":
        try:
            date.fromisoformat(value)
        except (TypeError, ValueError):
            return "Use a valid date."
        return None
    if f.kind == "usage":
        return None if value in USAGES else "Choose residential, commercial or industrial."
    if not isinstance(value, str):
        return "Text expected."
    if f.kind == "eid" and id_kind == "other":
        return other_id_problem(value)
    if f.kind == "eid":
        digits = re.sub(r"\D", "", value)
        if len(digits) != 15:
            return "An Emirates ID has 15 digits (784-YYYY-NNNNNNN-N). Please check it."
    if f.kind == "email" and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value):
        return "That doesn't look like an email address."
    if f.kind == "phone" and not re.fullmatch(r"[+\d][\d\s\-()]{5,24}", value):
        return "Use digits, spaces and an optional leading +."
    if f.kind == "area":
        try:
            if Decimal(value.replace(",", "")) <= 0:
                return "Area must be more than zero."
        except InvalidOperation:
            return "Area must be a number, e.g. 85.47"
    return printable_problem(value)


# --- draft structure --------------------------------------------------------------

def empty_draft(doc_type: str = "tenancy") -> dict:
    if doc_type not in DOC_TYPES:
        raise ValueError("Only tenancy contracts are available in this version.")
    from .clauses import default_clauses

    return {
        "schema_version": SCHEMA_VERSION,
        "doc_type": doc_type,
        "intake_mode": None,  # manual | upload | both
        "fields": {f.key: {"v": None, "src": None} for f in FIELDS},
        "parties": {
            "lessor_kind": "person",
            "tenant_kind": "person",
            "lessor_same_as_owner": None,  # explicit yes/no, never assumed
            "lessor_id_type": "emirates_id",  # emirates_id | other (passport / ID from another country)
            "lessor_id_doc": "passport",  # passport | national_id (only for "other")
            "lessor_id_country": "",
            "tenant_id_type": "emirates_id",
            "tenant_id_doc": "passport",
            "tenant_id_country": "",
            "applied": {},  # role -> {profile_id, name, applied_at}
        },
        "property": {
            "profile_id": None,
            "profile_label": None,
            "furnishing": "unknown",
            "utilities": [],  # {service, provider, responsible: tenant|landlord|unset}
            "keys": [],  # {item, qty}
            "handover_notes": "",
        },
        "inventory": {"include": False, "items": []},  # {id, item, qty, condition}
        "payment": {"method": None, "cheque_count": None, "custom_text": "",
                    "schedule": [], "schedule_in_addendum": False},
        "clauses": default_clauses(),
        "page3": {"mode": "note", "lines": ["", "", "", "", ""]},
        "addendum": {"pack": None},  # which starting set the user chose (furnished, unfurnished, empty, standard)
        "suggestions": [],
        "uploads": [],  # metadata only: {id, name, doc_type, role, pages, method, status}
        "confirm": {},
    }


def h(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()[:24]


def field_value(data: dict, key: str):
    return (data.get("fields", {}).get(key) or {}).get("v")


def is_field_relevant(data: dict, key: str) -> bool:
    f = FIELD_BY_KEY[key]
    if f.role in ("lessor", "tenant"):
        kind = data["parties"].get(f"{f.role}_kind") or "person"
        if f.company_only and kind != "company":
            return False
        if f.person_only and kind != "person":
            return False
    return True


def is_required(data: dict, key: str) -> bool:
    f = FIELD_BY_KEY[key]
    if not f.required or not is_field_relevant(data, key):
        return False
    return True


def conflicts(data: dict) -> list[dict]:
    """Fields where an unused document suggestion disagrees with the value (or with another suggestion).

    Each must be settled before a final contract: use one value, or dismiss the suggestion.
    """
    out = []
    by_field: dict[str, set] = {}
    for s in data.get("suggestions", []):
        if s.get("status") != "pending" or not s.get("field") or s.get("value") in (None, ""):
            continue
        by_field.setdefault(s["field"], set()).add(json.dumps(s["value"]))
    for key, values in by_field.items():
        cur = field_value(data, key)
        all_vals = set(values)
        if cur not in (None, ""):
            all_vals.add(json.dumps(cur))
        if len(all_vals) > 1:
            out.append({"field": key, "label": FIELD_BY_KEY[key].label if key in FIELD_BY_KEY else key,
                        "current": cur, "values": [json.loads(v) for v in sorted(all_vals)]})
    return out


def issues(data: dict) -> dict:
    """What stands between this draft and a final contract (before the one sign-off)."""
    from .clauses import render_clause

    missing, invalid, warnings = [], [], []
    for f in FIELDS:
        if not is_field_relevant(data, f.key):
            continue
        v = field_value(data, f.key)
        if v in (None, ""):
            if is_required(data, f.key):
                missing.append({"field": f.key, "label": f.label, "section": f.section})
            else:
                warnings.append({"field": f.key, "message": f"{f.label} is blank and will print blank."})
            continue
        err = validate_field(f.key, v, id_type(data, f.role) if f.kind == "eid" else "emirates_id")
        if err:
            invalid.append({"field": f.key, "label": field_label(data, f.key), "message": err,
                            "section": f.section})
    p = data["parties"]
    if p.get("lessor_same_as_owner") is None:
        missing.append({"field": "lessor_same_as_owner", "label": "Is the lessor the same as the owner?",
                        "section": "parties"})
    for role in ("lessor", "tenant"):
        if (p.get(f"{role}_kind") or "person") == "person" and field_value(data, f"{role}_eid") in (None, ""):
            missing.append({"field": f"{role}_eid", "label": field_label(data, f"{role}_eid"),
                            "section": "parties"})
    s, e = field_value(data, "start_date"), field_value(data, "end_date")
    if s and e and e <= s:
        invalid.append({"field": "end_date", "label": "Contract end date",
                        "message": "The end date must be after the start date.", "section": "terms"})
    clause_problems = []
    if data.get("flow") == "quick":
        from . import standard_addendum as std

        for pr in std.problems(data):
            clause_problems.append({"clause": pr["target"], "target": pr["target"], "title": "Addendum",
                                    "message": pr["message"]})
    for c in ([] if data.get("flow") == "quick" else data["clauses"]):
        if not c["included"]:
            continue
        text, miss = render_clause(c, data)
        if miss:
            clause_problems.append({"clause": c["id"], "title": c["title"], "message": "Needs: " + ", ".join(miss)})
        elif not text.strip():
            clause_problems.append({"clause": c["id"], "title": c["title"], "message": "The wording is empty."})
    inv = data["inventory"]
    quick = data.get("flow") == "quick"
    if inv["include"] and not quick:
        if not inv["items"]:
            clause_problems.append({"clause": "inventory", "title": "Inventory", "message": "Inventory is included but empty."})
    if not quick and "addendum" in data and not (data.get("addendum") or {}).get("pack") \
            and not any(c["included"] for c in data["clauses"]):
        clause_problems.append({"clause": "pack", "title": "Additional terms",
                                "message": "Choose a starting set (furnished, unfurnished, your standard or empty)."})
    if data["property"].get("furnishing") == "unknown" and not quick:
        warnings.append({"field": "furnishing", "message": "Furnishing status is not confirmed (unknown)."})
    if not quick and data["property"].get("furnishing") in ("furnished", "partly_furnished") and not inv["include"]:
        warnings.append({"field": "inventory", "message": "The unit is furnished but no inventory is included."})
    conf = conflicts(data)
    conflicted = {c["field"] for c in conf}
    pending = [s for s in data.get("suggestions", []) if s.get("status") == "pending" and s.get("field") not in conflicted]
    if pending:
        warnings.append({"field": "suggestions",
                         "message": f"{len(pending)} document suggestion(s) were not used or dismissed."})
    ready = not (missing or invalid or clause_problems or conf)
    return {
        "ready": ready,
        "missing": missing,
        "invalid": invalid,
        "clauses": clause_problems,
        "conflicts": conf,
        "warnings": warnings,
    }


def payment_text(payment: dict) -> str | None:
    m = payment.get("method")
    if m == "cheques":
        n = payment.get("cheque_count")
        if not n:
            return None
        return f"{int(n)} cheque" + ("" if int(n) == 1 else "s")
    if m == "bank_transfer":
        return "Bank transfer"
    if m == "cash":
        return "Cash"
    if m == "custom":
        return (payment.get("custom_text") or "").strip() or None
    return None


def sanitize_incoming(old: dict, new: dict) -> dict:
    """Merge a client update into stored draft data, keeping server-owned keys."""
    out = copy.deepcopy(new)
    out["schema_version"] = SCHEMA_VERSION
    out["doc_type"] = old.get("doc_type", "tenancy")
    out["confirm"] = copy.deepcopy(old.get("confirm", {}))  # legacy per-item confirmations; no longer used
    # The sign-off is recorded only by the server (POST /signoff), never by a client save.
    out.pop("signoff", None)
    if old.get("signoff"):
        out["signoff"] = copy.deepcopy(old["signoff"])
    # Suggestions/uploads come only from the extraction pipeline; the client may change statuses.
    old_sugg = {s["id"]: s for s in old.get("suggestions", [])}
    merged = []
    for s in new.get("suggestions", []):
        o = old_sugg.get(s.get("id"))
        if o is not None:
            o = dict(o)
            if s.get("status") in ("pending", "accepted", "rejected"):
                o["status"] = s["status"]
            merged.append(o)
    out["suggestions"] = merged
    old_up = {u["id"]: u for u in old.get("uploads", [])}
    out["uploads"] = [old_up[u["id"]] for u in new.get("uploads", []) if u.get("id") in old_up]
    # fields: only known keys, keep structure
    fields = {}
    for f in FIELDS:
        item = (new.get("fields") or {}).get(f.key) or {}
        v = item.get("v")
        if f.kind == "money" and v not in (None, ""):
            v = parse_money_to_fils(v)
        if isinstance(v, str):
            v = v.strip() if f.kind != "text" else v.strip()
            if v == "":
                v = None
        src = item.get("src") if isinstance(item.get("src"), dict) else None
        fields[f.key] = {"v": v, "src": src}
    out["fields"] = fields
    base = empty_draft(out["doc_type"])
    for k in ("parties", "property", "inventory", "payment", "page3"):
        merged_obj = dict(base[k])
        merged_obj.update(new.get(k) or {})
        out[k] = merged_obj
    if out["parties"].get("lessor_same_as_owner") is True:
        fields["lessor_name"] = {"v": fields["owner_name"]["v"], "src": fields["owner_name"]["src"]}
    if out["parties"].get("lessor_kind") not in ("person", "company"):
        out["parties"]["lessor_kind"] = "person"
    if out["parties"].get("tenant_kind") not in ("person", "company"):
        out["parties"]["tenant_kind"] = "person"
    for role in ("lessor", "tenant"):
        p = out["parties"]
        if p.get(f"{role}_id_type") not in ID_TYPES:
            p[f"{role}_id_type"] = "emirates_id"
        if p.get(f"{role}_id_doc") not in ID_DOCS:
            p[f"{role}_id_doc"] = "passport"
        country = str(p.get(f"{role}_id_country") or "").strip()[:40]
        p[f"{role}_id_country"] = "" if has_arabic(country) else country
    if out["property"].get("furnishing") not in FURNISHING:
        out["property"]["furnishing"] = "unknown"
    from .clauses import sanitize_clauses

    out["clauses"] = sanitize_clauses(new.get("clauses") or [])
    lines = list((out["page3"].get("lines") or []) + [""] * 5)[:5]
    out["page3"]["lines"] = [str(x or "") for x in lines]
    if out["page3"].get("mode") not in ("note", "lines", "blank"):
        out["page3"]["mode"] = "note"
    if "addendum" in new or "addendum" in old:
        pack = (new.get("addendum") or {}).get("pack")
        out["addendum"] = {"pack": pack if pack in ("furnished", "unfurnished", "empty", "standard") else None}
    if out.get("intake_mode") not in (None, "manual", "upload", "both"):
        out["intake_mode"] = None
    # Set only by the server: which workflow the draft belongs to, and what it renews.
    for k in ("flow", "renewal_of", "renewal"):
        out.pop(k, None)
        if k in old:
            out[k] = copy.deepcopy(old[k])
    if old.get("flow") == "quick":
        from . import standard_addendum as std

        out["quick"] = std.sanitize_quick(old.get("quick"), new.get("quick"))
    else:
        out.pop("quick", None)
    return out


def reset_for_duplicate(data: dict) -> dict:
    d = copy.deepcopy(data)
    d["confirm"] = {}
    d.pop("signoff", None)
    d["suggestions"] = []
    d["uploads"] = []
    for c in d["clauses"]:
        c.pop("confirmed", None)
    return d
