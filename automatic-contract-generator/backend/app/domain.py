"""Tenancy draft: field definitions, formatting, confirmation and completeness.

A draft is stored as JSON (`Draft.data`, schema version 1). Every form value
lives in `fields[key] = {"v": value, "src": {...}}`.

Confirmation is tracked *server-side* as a hash of the value the user
confirmed (`confirm["f:<key>"]`). If the value later changes for any reason
(typing, a profile, an OCR suggestion, a changed clause variable) the hash no
longer matches, so the item is automatically back to "unconfirmed". The client
cannot write confirmations directly: only the confirm endpoint can.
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


def validate_field(key: str, value) -> str | None:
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


def section_payload(data: dict, section: str):
    """Everything a section review covers; any change here invalidates its review."""
    if section in ("parties", "property", "terms"):
        payload = {k: field_value(data, k) for k, f in FIELD_BY_KEY.items() if f.section == section}
        if section == "parties":
            payload["_parties"] = {k: v for k, v in data["parties"].items() if k != "applied"}
        if section == "property":
            payload["_property"] = {k: v for k, v in data["property"].items()
                                    if k not in ("profile_id", "profile_label")}
        if section == "terms":
            payload["_payment"] = data["payment"]
        return payload
    if section == "addendum":
        from .clauses import render_clause

        return {
            "clauses": [(c["id"], c["included"], c["title"], render_clause(c, data)[0])
                        for c in data["clauses"]],
            "inventory": data["inventory"],
            "page3": data["page3"],
        }
    raise ValueError(section)


def inventory_hash(data: dict) -> str:
    return h(data["inventory"])


def status(data: dict) -> dict:
    """Derived confirmation state for fields, clauses, inventory and sections."""
    from .clauses import render_clause

    conf = data.get("confirm", {})
    fields = {}
    for f in FIELDS:
        v = field_value(data, f.key)
        fields[f.key] = bool(v not in (None, "") and conf.get(f"f:{f.key}") == h(v))
    clauses = {}
    for c in data["clauses"]:
        text, missing = render_clause(c, data)
        clauses[c["id"]] = bool(not missing and conf.get(f"c:{c['id']}") == h([c["title"], text]))
    sections = {s: conf.get(f"s:{s}") == h(section_payload(data, s)) for s in SECTIONS}
    return {
        "fields": fields,
        "clauses": clauses,
        "inventory": conf.get("inv") == inventory_hash(data),
        "sections": sections,
    }


def confirm(data: dict, *, fields: list[str] | None = None, clauses: list[str] | None = None,
            inventory: bool = False, section: str | None = None, unconfirm: bool = False) -> dict:
    """Record confirmations (or remove them). Returns the updated data."""
    from .clauses import render_clause

    data = copy.deepcopy(data)
    conf = data.setdefault("confirm", {})
    keys = list(fields or [])
    clause_ids = list(clauses or [])
    if section:
        if section in ("parties", "property", "terms"):
            keys += [f.key for f in FIELDS if f.section == section and field_value(data, f.key) not in (None, "")
                     and is_field_relevant(data, f.key)]
        if section == "addendum":
            clause_ids += [c["id"] for c in data["clauses"] if c["included"]]
            if data["inventory"]["include"]:
                inventory = True
    for k in keys:
        if k not in FIELD_BY_KEY:
            raise ValueError(f"Unknown field {k}")
        v = field_value(data, k)
        if unconfirm or v in (None, ""):
            conf.pop(f"f:{k}", None)
        else:
            err = validate_field(k, v)
            if err:
                raise ValueError(f"{FIELD_BY_KEY[k].label}: {err}")
            conf[f"f:{k}"] = h(v)
    by_id = {c["id"]: c for c in data["clauses"]}
    for cid in clause_ids:
        c = by_id.get(cid)
        if c is None:
            raise ValueError("Unknown clause")
        text, missing = render_clause(c, data)
        if unconfirm:
            conf.pop(f"c:{cid}", None)
        elif missing:
            raise ValueError(f"Clause '{c['title']}' still needs: {', '.join(missing)}")
        else:
            conf[f"c:{cid}"] = h([c["title"], text])
    if inventory:
        if unconfirm:
            conf.pop("inv", None)
        else:
            conf["inv"] = inventory_hash(data)
    if section:
        if unconfirm:
            conf.pop(f"s:{section}", None)
        else:
            conf[f"s:{section}"] = h(section_payload(data, section))
    return data


def conflicts(data: dict) -> list[dict]:
    """Fields with more than one differing candidate value (OCR suggestions vs value)."""
    out = []
    by_field: dict[str, set] = {}
    for s in data.get("suggestions", []):
        if s.get("status") == "rejected" or not s.get("field"):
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
    """What stands between this draft and a complete, confirmed export."""
    from .clauses import render_clause

    st = status(data)
    missing, unconfirmed, invalid, warnings = [], [], [], []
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
        err = validate_field(f.key, v)
        if err:
            invalid.append({"field": f.key, "label": f.label, "message": err, "section": f.section})
        if not st["fields"][f.key]:
            unconfirmed.append({"field": f.key, "label": f.label, "section": f.section})
    p = data["parties"]
    if p.get("lessor_same_as_owner") is None:
        missing.append({"field": "lessor_same_as_owner", "label": "Is the lessor the same as the owner?",
                        "section": "parties"})
    for role in ("lessor", "tenant"):
        if (p.get(f"{role}_kind") or "person") == "person" and field_value(data, f"{role}_eid") in (None, ""):
            missing.append({"field": f"{role}_eid", "label": FIELD_BY_KEY[f"{role}_eid"].label,
                            "section": "parties"})
    s, e = field_value(data, "start_date"), field_value(data, "end_date")
    if s and e and e <= s:
        invalid.append({"field": "end_date", "label": "Contract end date",
                        "message": "The end date must be after the start date.", "section": "terms"})
    clause_problems = []
    for c in data["clauses"]:
        if not c["included"]:
            continue
        _text, miss = render_clause(c, data)
        if miss:
            clause_problems.append({"clause": c["id"], "title": c["title"], "message": "Needs: " + ", ".join(miss)})
        elif not st["clauses"][c["id"]]:
            clause_problems.append({"clause": c["id"], "title": c["title"], "message": "Not confirmed yet."})
    inv = data["inventory"]
    if inv["include"]:
        if not inv["items"]:
            clause_problems.append({"clause": "inventory", "title": "Inventory", "message": "Inventory is included but empty."})
        elif not st["inventory"]:
            clause_problems.append({"clause": "inventory", "title": "Inventory", "message": "Inventory not confirmed yet."})
    if data["property"].get("furnishing") == "unknown":
        warnings.append({"field": "furnishing", "message": "Furnishing status is not confirmed (unknown)."})
    if data["property"].get("furnishing") in ("furnished", "partly_furnished") and not inv["include"]:
        warnings.append({"field": "inventory", "message": "The unit is furnished but no inventory is included."})
    pending = [s for s in data.get("suggestions", []) if s.get("status") == "pending"]
    if pending:
        warnings.append({"field": "suggestions",
                         "message": f"{len(pending)} document suggestion(s) were not used or dismissed."})
    sections_unreviewed = [s for s, ok in st["sections"].items() if not ok]
    complete = not (missing or unconfirmed or invalid or clause_problems or sections_unreviewed)
    return {
        "complete": complete,
        "missing": missing,
        "unconfirmed": unconfirmed,
        "invalid": invalid,
        "clauses": clause_problems,
        "sections_unreviewed": sections_unreviewed,
        "conflicts": conflicts(data),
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
    out["confirm"] = copy.deepcopy(old.get("confirm", {}))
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
    if out["property"].get("furnishing") not in FURNISHING:
        out["property"]["furnishing"] = "unknown"
    from .clauses import sanitize_clauses

    out["clauses"] = sanitize_clauses(new.get("clauses") or [])
    lines = list((out["page3"].get("lines") or []) + [""] * 5)[:5]
    out["page3"]["lines"] = [str(x or "") for x in lines]
    if out["page3"].get("mode") not in ("note", "lines", "blank"):
        out["page3"]["mode"] = "note"
    if out.get("intake_mode") not in (None, "manual", "upload", "both"):
        out["intake_mode"] = None
    return out


def reset_for_duplicate(data: dict) -> dict:
    d = copy.deepcopy(data)
    d["confirm"] = {}
    d["suggestions"] = []
    d["uploads"] = []
    for c in d["clauses"]:
        c.pop("confirmed", None)
    return d
