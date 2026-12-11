"""Draft addendum clause library (from CLAUSE_REFERENCE.md, sanitized).

These are editable working drafts, NOT approved legal wording. Wording follows
the business's own furnished sample as supplied, with every deal-specific value
turned into a variable. No amount, date, notice period, penalty or provider is
pre-filled: a clause with an empty variable cannot be confirmed, and an
unconfirmed clause blocks a final (non-DRAFT) export.

Text uses {{variable}} placeholders. A variable either has its own per-contract
value, or is *bound* to draft data (e.g. the deposit amount), so changing the
source updates the clause everywhere and un-confirms it.

Sample clauses 8 (sale/eviction) and 23 (Ejari cancellation receipt) are not
reproduced: they are placeholders for business-reviewed wording only.
"""
from __future__ import annotations

import copy
import re
import uuid

VAR_RE = re.compile(r"\{\{\s*([a-z0-9_]+)\s*\}\}")

# Variable kinds: text | money | date | choice | bound
LIBRARY: list[dict] = [
    {
        "key": "deposit", "title": "Security deposit", "sensitive": True, "default": True,
        "text": "{{deposit}} Security Deposit held by the Landlord and will be refundable after all bills are "
                "cleared including {{bills_list}}, or any other government charges levied on Tenant as per "
                "government policies.",
        "vars": {
            "deposit": {"kind": "bound", "source": "security_deposit", "label": "Security deposit (from Tenancy terms)"},
            "bills_list": {"kind": "text", "label": "Bills that must be cleared",
                           "hint": "List only the providers/charges that apply to this unit."},
        },
    },
    {
        "key": "furnishing", "title": "Furnishing and damage", "sensitive": True, "default": True,
        "text": "property is {{furnishing}} and after expiration the contract if found any things then owner "
                "have right to deduct the amount from security deposit.",
        "vars": {"furnishing": {"kind": "bound", "source": "furnishing", "label": "Furnishing status (from Property)"}},
    },
    {
        "key": "early_termination", "title": "Early termination", "sensitive": True, "default": False,
        "text": "If the tenant would like to leave the property before expiry of tenancy or would like to terminate "
                "tenancy contract should give the prior written notice to the Landlord and {{penalty}} as a "
                "penalty will be charged.",
        "vars": {"penalty": {"kind": "text", "label": "Agreed penalty",
                             "hint": "Agreed for this deal only. Have the legal effect reviewed."}},
    },
    {
        "key": "renewal_notice", "title": "Renewal / vacating notice", "sensitive": True, "default": False,
        "text": "The Tenant has to submit in advance {{notice_period}} notice prior to the end of contract period "
                "in writing to the Landlord about whether the Tenant wants to vacate or renew the contract.",
        "vars": {"notice_period": {"kind": "text", "label": "Agreed notice period",
                                   "hint": "Not a legal default. Check against current rules."}},
    },
    {
        "key": "alterations", "title": "Alterations", "sensitive": False, "default": True,
        "text": "If the Tenant wishes to carry out repairs or adjustment to the subject of tenancy, Tenant has to do "
                "it at his/her own expense, also, tenant has to take permission in advance with the Landlord in "
                "writing prior doing any changes in the apartment premises.",
        "vars": {},
    },
    {
        "key": "item_loss", "title": "Supplied items: loss or damage", "sensitive": False, "default": False,
        "text": "If any item is lost or damage during the tenancy period, the Tenant has to replace it with the "
                "same quality & same brand or otherwise will have to pay full for it.",
        "vars": {}, "note": "Use together with a confirmed inventory.",
    },
    {
        "key": "final_bills", "title": "Final utility bills", "sensitive": False, "default": False,
        "text": "At the time of vacating the premises, Tenant must provide a copy of {{final_bills}} final bills "
                "to the Landlord or Landlord's representing agent.",
        "vars": {"final_bills": {"kind": "text", "label": "Which final bills",
                                 "hint": "Only services that apply to this unit."}},
    },
    {
        "key": "viewings", "title": "Viewings (business-reviewed wording only)", "sensitive": True, "default": False,
        "text": "{{reviewed_viewing_wording}}",
        "vars": {"reviewed_viewing_wording": {
            "kind": "text", "multiline": True, "label": "Paste the reviewed viewing wording",
            "hint": "The samples' sale/eviction sentences are deliberately not offered (one says immediate "
                    "departure, the other three months). Paste only wording your adviser has reviewed."}},
    },
    {
        "key": "utilities", "title": "Utility charges", "sensitive": False, "default": False,
        "text": "The Tenant is responsible for {{tenant_utilities}} and all other directly invoice charges for the "
                "duration of tenancy.",
        "vars": {"tenant_utilities": {"kind": "text", "label": "Charges paid by the tenant",
                                      "hint": "Choose providers for this property; none are assumed."}},
    },
    {
        "key": "exit_works", "title": "Cleaning, repaint, pest control, A/C", "sensitive": True, "default": False,
        "text": "The Tenant will be responsible for {{exit_works}} upon vacating the apartment.",
        "vars": {"exit_works": {"kind": "text", "label": "Work the tenant pays for on exit",
                                "hint": "The furnished sample listed repaint, pest control and A/C duct cleaning "
                                        "and service. Confirm what applies and have it reviewed."}},
    },
    {
        "key": "carpets", "title": "Carpets", "sensitive": False, "default": False,
        "text": "Carpet must not be laid using glue or wooden gripper. A charge will be imposed if these are used.",
        "vars": {},
    },
    {
        "key": "balconies", "title": "Balconies and community rules", "sensitive": False, "default": False,
        "text": "No laundry or satellite dish to be hung over balconies. If any penalties for non-abiding of "
                "government authorities (including {{community_manager}} community management) rules, "
                "regulations then any fines or fees imposed by authorities has to be completely paid by tenant.",
        "vars": {"community_manager": {"kind": "text", "label": "Community manager / developer",
                                       "hint": "The one for this building."}},
    },
    {
        "key": "return_condition", "title": "Return condition", "sensitive": True, "default": True,
        "text": "The property should be returned in a clean working condition as it was handed over clean to the "
                "tenant at the time of occupying it. Failure to abide by the conditions contained herein shall "
                "result in deduction from the refundable security deposit.",
        "vars": {},
    },
    {
        "key": "service_charges", "title": "Building service charges", "sensitive": False, "default": False,
        "text": "The payment of apartment service charges to {{community_manager}} is the responsibility of the "
                "{{service_charge_payer}}.",
        "vars": {
            "community_manager": {"kind": "text", "label": "Community manager / developer"},
            "service_charge_payer": {"kind": "choice", "label": "Who pays", "options": ["Landlord", "Tenant"]},
        },
    },
    {
        "key": "use_inspections", "title": "Use and inspections", "sensitive": False, "default": False,
        "text": "The property shall be used for \"{{usage}}\" purpose only and Tenant is strictly not allowed to "
                "sublet or sublease the property. The Landlord with a reasonable notice to the tenant, can visit "
                "the apartment for inspection as to check the maintenance and cleanliness of the apartment. If any "
                "penalties for non-abiding of government authorities (including {{community_manager}} or anyone) "
                "rules, regulations then any fines or fees imposed by authorities has to be completely paid by "
                "tenant.",
        "vars": {
            "usage": {"kind": "bound", "source": "property_usage", "label": "Property usage (from Property)"},
            "community_manager": {"kind": "text", "label": "Community manager / developer"},
        },
    },
    {
        "key": "keys", "title": "Keys and access devices", "sensitive": False, "default": False,
        "text": "All keys are to be returned to the Landlord at the end of tenancy, along with {{access_items}}, "
                "if any, failure to do so will result in replacement charges.",
        "vars": {"access_items": {"kind": "text", "label": "Access items issued",
                                  "hint": "List what is actually handed over (see Property > Keys)."}},
    },
    {
        "key": "developer_maintenance", "title": "Developer maintenance", "sensitive": False, "default": False,
        "text": "Developer maintenance to be handled by the {{developer_maintenance_party}}",
        "vars": {"developer_maintenance_party": {"kind": "choice", "label": "Handled by",
                                                 "options": ["Landlord", "Tenant"]}},
    },
    {
        "key": "maintenance_threshold", "title": "Maintenance threshold", "sensitive": True, "default": False,
        "text": "Maintenance and repair costs up to {{threshold}} per item shall be paid by the {{below_payer}}; "
                "costs above {{threshold}} per item shall be paid by the {{above_payer}}{{labour}}. Any damage "
                "caused by the Tenant's misuse or negligence shall be repaired at the Tenant's cost.",
        "note": "Built from your inputs. Both samples used one amount per item but treated labour differently; "
                "nothing here is a default.",
        "vars": {
            "threshold": {"kind": "money", "label": "Threshold per item"},
            "below_payer": {"kind": "choice", "label": "Pays up to the threshold", "options": ["Tenant", "Landlord"]},
            "above_payer": {"kind": "choice", "label": "Pays above the threshold", "options": ["Landlord", "Tenant"]},
            "labour": {"kind": "choice", "label": "Labour charges", "options": [
                {"value": "excluded", "label": "Threshold excludes labour", "text": " (excluding labour charges)"},
                {"value": "included", "label": "Threshold includes labour", "text": " (including labour charges)"},
                {"value": "not_stated", "label": "Don't mention labour", "text": ""},
            ]},
        },
    },
    {
        "key": "maintenance_start", "title": "Maintenance arrangement start date", "sensitive": True, "default": False,
        "text": "The maintenance arrangement in this addendum applies from {{effective_date}}.",
        "vars": {"effective_date": {"kind": "date", "label": "Effective date"}},
    },
    {
        "key": "renewal_fee", "title": "Renewal administration charge", "sensitive": True, "default": False,
        "text": "{{renewal_fee}} will be paid by the {{renewal_fee_payer}} for the administration charges at the "
                "yearly renewal of the contract.",
        "note": "Separate from rent and deposit. The two samples used different figures; enter this deal's figure.",
        "vars": {
            "renewal_fee": {"kind": "money", "label": "Renewal administration charge"},
            "renewal_fee_payer": {"kind": "choice", "label": "Paid by", "options": ["tenant", "landlord"]},
        },
    },
    {
        "key": "liability", "title": "Liability", "sensitive": True, "default": False,
        "text": "The landlord is not responsible for any damages arising from any accident occurring while using "
                "the property's facilities (electrical/mechanical, fire, swimming pool, any other community "
                "facilities or any other cause) during the time of occupancy of tenant.",
        "vars": {},
    },
    {
        "key": "insurance", "title": "Contents insurance", "sensitive": False, "default": False,
        "text": "Insurance of the contents of the property are the responsibility of the tenant.",
        "vars": {},
    },
    {
        "key": "ejari_fees", "title": "Ejari fees (business-reviewed wording only)", "sensitive": True,
        "default": False,
        "text": "{{reviewed_ejari_wording}}",
        "vars": {"reviewed_ejari_wording": {
            "kind": "text", "multiline": True, "label": "Paste the reviewed Ejari fee wording",
            "hint": "Don't require an Ejari cancellation receipt: the DLD FAQ says it doesn't issue one."}},
    },
]
LIBRARY_BY_KEY = {c["key"]: c for c in LIBRARY}
FURNISHING_WORDS = {"furnished": "furnished", "unfurnished": "unfurnished", "partly_furnished": "partly furnished"}


def _new_id() -> str:
    return uuid.uuid4().hex[:12]


def clause_from_library(key: str, included: bool | None = None) -> dict:
    src = LIBRARY_BY_KEY[key]
    return {
        "id": _new_id(),
        "key": key,
        "title": src["title"],
        "text": src["text"],
        "vars_def": copy.deepcopy(src["vars"]),
        "vars": {},
        "included": src["default"] if included is None else included,
        "sensitive": src["sensitive"],
        "note": src.get("note", ""),
    }


def custom_clause(title: str, text: str, sensitive: bool = False, key: str = "custom") -> dict:
    return {"id": _new_id(), "key": key, "title": title or "Custom clause", "text": text,
            "vars_def": {}, "vars": {}, "included": True, "sensitive": bool(sensitive), "note": ""}


def default_clauses() -> list[dict]:
    return [clause_from_library(c["key"]) for c in LIBRARY]


def _bound_value(source: str, data: dict) -> str | None:
    from .domain import field_value, format_aed

    if source == "furnishing":
        return FURNISHING_WORDS.get(data["property"].get("furnishing"))
    if source == "property_usage":
        v = field_value(data, "property_usage")
        return v.upper() if v else None
    if source == "security_deposit":
        v = field_value(data, "security_deposit")
        return format_aed(v) if v not in (None, "") else None
    return None


def _choice_text(vdef: dict, value) -> str | None:
    for opt in vdef.get("options", []):
        if isinstance(opt, dict):
            if opt["value"] == value:
                return opt["text"]
        elif opt == value:
            return opt
    return None


def resolve_var(name: str, clause: dict, data: dict) -> str | None:
    from .domain import format_aed, format_date

    vdef = clause.get("vars_def", {}).get(name)
    raw = clause.get("vars", {}).get(name)
    if vdef is None:
        # Free-typed {{name}} in custom text: value comes from the clause's own vars.
        return str(raw).strip() if raw not in (None, "") else None
    kind = vdef["kind"]
    if kind == "bound":
        return _bound_value(vdef["source"], data)
    if raw in (None, ""):
        return None
    if kind == "money":
        try:
            return format_aed(int(raw))
        except (TypeError, ValueError):
            return None
    if kind == "date":
        try:
            return format_date(raw)
        except ValueError:
            return None
    if kind == "choice":
        return _choice_text(vdef, raw)
    return str(raw).strip() or None


def render_clause(clause: dict, data: dict) -> tuple[str, list[str]]:
    """Return (text with variables filled, list of missing variable labels)."""
    missing: list[str] = []

    def sub(m: re.Match) -> str:
        name = m.group(1)
        val = resolve_var(name, clause, data)
        if val is None:
            label = clause.get("vars_def", {}).get(name, {}).get("label", name)
            if label not in missing:
                missing.append(label)
            return f"[{label}]"
        return val

    text = VAR_RE.sub(sub, clause.get("text", ""))
    if not text.strip():
        missing.append("clause text")
    return text, missing


def sanitize_clauses(items: list) -> list[dict]:
    out = []
    seen = set()
    for c in items:
        if not isinstance(c, dict):
            continue
        cid = str(c.get("id") or _new_id())[:40]
        if cid in seen:
            cid = _new_id()
        seen.add(cid)
        key = str(c.get("key") or "custom")
        lib = LIBRARY_BY_KEY.get(key)
        vars_def = copy.deepcopy(lib["vars"]) if lib else {}
        # Any {{name}} the user typed that isn't a library variable becomes a plain text variable.
        for name in VAR_RE.findall(str(c.get("text") or "")):
            vars_def.setdefault(name, {"kind": "text", "label": name.replace("_", " ")})
        vars_in = c.get("vars") if isinstance(c.get("vars"), dict) else {}
        vars_clean = {}
        for k, v in vars_in.items():
            if k not in vars_def or vars_def[k]["kind"] == "bound":
                continue
            if vars_def[k]["kind"] == "money" and v not in (None, ""):
                from .domain import parse_money_to_fils

                try:
                    v = parse_money_to_fils(v)
                except ValueError:
                    v = None
            vars_clean[k] = v
        out.append({
            "id": cid,
            "key": key,
            "title": str(c.get("title") or (lib["title"] if lib else "Custom clause"))[:200],
            "text": str(c.get("text") or "")[:8000],
            "vars_def": vars_def,
            "vars": vars_clean,
            "included": bool(c.get("included")),
            "sensitive": bool(c.get("sensitive", lib["sensitive"] if lib else False)),
            "note": str(c.get("note") or (lib.get("note", "") if lib else ""))[:500],
        })
    return out


def library_public() -> list[dict]:
    return [{k: v for k, v in c.items()} for c in LIBRARY]
