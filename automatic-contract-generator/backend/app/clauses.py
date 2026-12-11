"""Draft addendum clause library (from CLAUSE_REFERENCE.md, sanitized).

These are editable working drafts, NOT approved legal wording. Wording follows
the business's own furnished sample as supplied, with every deal-specific value
turned into a variable. No amount, date, notice period, penalty or provider is
pre-filled: an included clause with an empty variable blocks the final sign-off.

Text uses {{variable}} placeholders. A variable either has its own per-contract
value, or is *bound* to draft data (e.g. the deposit amount), so changing the
source updates the clause everywhere.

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

# --- plain-English wording -------------------------------------------------------------
# Each library clause keeps the sample's wording as `original_text` (shown for comparison)
# and uses a plain-English rewrite as its starting text. The rewrite aims to keep the same
# meaning, but it has NOT been legally reviewed and may not have identical legal effect.

GROUPS = {
    "money": "Deposit, fees and payments",
    "condition": "Condition, repairs and maintenance",
    "utilities": "Utilities and charges",
    "use": "Use of the property and access",
    "ending": "Renewal and ending the tenancy",
    "other": "Other",
}

_PLAIN = {
    "deposit": ("money", True,
                "The security deposit of {{deposit}} is held by the Landlord. It will be refunded once all bills "
                "have been cleared, including {{bills_list}}, together with any other government charges levied "
                "on the Tenant under government policies."),
    "furnishing": ("condition", True,
                   "The property is {{furnishing}}. If, at the end of the contract, anything is found missing or "
                   "damaged, the Landlord may deduct the cost from the security deposit."),
    "early_termination": ("ending", True,
                          "If the Tenant wishes to leave the property or end this contract before it expires, the "
                          "Tenant must give the Landlord prior written notice and pay {{penalty}} as a penalty."),
    "renewal_notice": ("ending", False,
                       "At least {{notice_period}} before the end of the contract period, the Tenant must tell the "
                       "Landlord in writing whether the Tenant will renew the contract or vacate the property."),
    "alterations": ("condition", False,
                    "The Tenant must get the Landlord's written permission before making any repairs, adjustments "
                    "or other changes to the property. Any such work is at the Tenant's own expense."),
    "item_loss": ("condition", True,
                  "If any supplied item is lost or damaged during the tenancy, the Tenant must replace it with an "
                  "item of the same quality and brand, or pay its full cost."),
    "final_bills": ("utilities", False,
                    "When vacating the property, the Tenant must give the Landlord, or the Landlord's agent, a copy "
                    "of the final bills for {{final_bills}}."),
    "viewings": ("use", True, "{{reviewed_viewing_wording}}"),
    "utilities": ("utilities", False,
                  "The Tenant is responsible for {{tenant_utilities}} and for all other charges invoiced directly "
                  "to the Tenant during the tenancy."),
    "exit_works": ("ending", True, "When vacating the property, the Tenant is responsible for {{exit_works}}."),
    "carpets": ("condition", False,
                "Carpets must not be laid using glue or wooden grippers. A charge will be made if either is used."),
    "balconies": ("use", False,
                  "No laundry or satellite dishes may be hung over the balconies. The Tenant must pay in full any "
                  "fines or fees imposed for breaking the rules and regulations of government authorities, including "
                  "those of {{community_manager}} community management."),
    "return_condition": ("ending", True,
                         "The Tenant must return the property clean and in working condition, as it was handed over "
                         "at the start of the tenancy. If the Tenant does not, the cost will be deducted from the "
                         "refundable security deposit."),
    "service_charges": ("utilities", False,
                        "The {{service_charge_payer}} is responsible for paying the building service charges to "
                        "{{community_manager}}."),
    "use_inspections": ("use", False,
                        "The property may be used for {{usage}} purposes only, and the Tenant may not sublet or "
                        "sublease it. After giving the Tenant reasonable notice, the Landlord may visit the property "
                        "to check its maintenance and cleanliness. The Tenant must pay in full any fines or fees "
                        "imposed for breaking the rules and regulations of government authorities, including "
                        "{{community_manager}}."),
    "keys": ("use", False,
             "At the end of the tenancy, the Tenant must return all keys to the Landlord, together with "
             "{{access_items}}, if any. Replacement charges apply to anything not returned."),
    "developer_maintenance": ("condition", False,
                              "Developer maintenance will be handled by the {{developer_maintenance_party}}."),
    "maintenance_threshold": ("condition", True, None),  # already written from inputs; unchanged
    "maintenance_start": ("condition", False, None),
    "renewal_fee": ("money", True,
                    "The {{renewal_fee_payer}} will pay {{renewal_fee}} in administration charges at each yearly "
                    "renewal of the contract."),
    "liability": ("other", True,
                  "The Landlord is not responsible for any damage arising from an accident while the Tenant is "
                  "using the property's facilities (electrical or mechanical equipment, fire, the swimming pool, "
                  "other community facilities or any other cause) during the tenancy."),
    "insurance": ("other", False, "The Tenant is responsible for insuring the contents of the property."),
    "ejari_fees": ("money", True, "{{reviewed_ejari_wording}}"),
}

for _c in LIBRARY:
    _group, _money, _plain = _PLAIN[_c["key"]]
    _c["original_text"] = _c["text"]
    if _plain is not None:
        _c["text"] = _plain
    _c["group"] = _group
    # The "check with a professional" mark is kept for clauses about money, deductions or penalties.
    _c["sensitive"] = _money

# Standard starting sets. Both samples cover nearly the same topics; the unfurnished one
# has no supplied-items clause. Placeholder-only clauses (viewings, Ejari fees) and the
# optional maintenance start date are never in a pack.
_COMMON = ["deposit", "furnishing", "early_termination", "renewal_notice", "alterations", "utilities",
           "final_bills", "service_charges", "use_inspections", "balconies", "carpets", "keys",
           "developer_maintenance", "maintenance_threshold", "exit_works", "return_condition", "renewal_fee",
           "liability", "insurance"]
PACKS = {
    "furnished": {"label": "Furnished apartment", "inventory": True,
                  "clauses": _COMMON[:6] + ["item_loss"] + _COMMON[6:]},
    "unfurnished": {"label": "Unfurnished apartment", "inventory": False, "clauses": list(_COMMON)},
    "empty": {"label": "Start with an empty addendum", "inventory": False, "clauses": []},
}
MAX_CLAUSE_CHARS = 20000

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


def pack_clauses(pack: str, current: list[dict] | None = None, standard: dict | None = None) -> list[dict]:
    """The clause list for a pack: its clauses first (included, in order), then the rest of the library
    (not included). Answers already typed in this draft are kept for clauses with the same key."""
    prev = {c["key"]: c for c in (current or []) if c.get("key") in LIBRARY_BY_KEY}
    out: list[dict] = []
    if pack == "standard":
        if not standard:
            raise ValueError("You haven't saved a standard set yet.")
        for sc in standard.get("clauses", []):
            key = sc.get("key")
            if key in LIBRARY_BY_KEY:
                c = clause_from_library(key, included=bool(sc.get("included")))
                if sc.get("text"):
                    c["text"] = str(sc["text"])
                if sc.get("title"):
                    c["title"] = str(sc["title"])[:200]
            else:
                c = custom_clause(str(sc.get("title") or "Custom clause"), str(sc.get("text") or ""),
                                  bool(sc.get("sensitive")))
                c["included"] = bool(sc.get("included"))
            c["vars"] = {k: v for k, v in (sc.get("vars") or {}).items() if k in c["vars_def"]}
            if key in prev:
                c["vars"] = {**c["vars"], **prev[key].get("vars", {})}
            out.append(c)
        keys = {c["key"] for c in out}
        out += [clause_from_library(k["key"], included=False) for k in LIBRARY if k["key"] not in keys]
        return out
    if pack not in PACKS:
        raise ValueError("Unknown pack.")
    chosen = PACKS[pack]["clauses"]
    for key in chosen + [c["key"] for c in LIBRARY if c["key"] not in chosen]:
        c = clause_from_library(key, included=key in chosen)
        if key in prev:
            c["vars"] = dict(prev[key].get("vars", {}))
        out.append(c)
    return out


def standard_from_clauses(clauses: list[dict]) -> list[dict]:
    """What "save as my standard" keeps: selection, order, wording and the yes/no style choices.
    Amounts, dates and names typed for one deal are not kept."""
    out = []
    for c in clauses:
        keep = {k: v for k, v in (c.get("vars") or {}).items()
                if (c.get("vars_def") or {}).get(k, {}).get("kind") == "choice"}
        out.append({"key": c.get("key"), "title": c.get("title"), "text": c.get("text"),
                    "included": bool(c.get("included")), "sensitive": bool(c.get("sensitive")), "vars": keep})
    return out


def _bound_value(source: str, data: dict) -> str | None:
    from .domain import field_value, format_aed

    if source == "furnishing":
        return FURNISHING_WORDS.get(data["property"].get("furnishing"))
    if source == "property_usage":
        v = field_value(data, "property_usage")
        return v.lower() if v else None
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


def _checked_text(c: dict) -> str:
    text = str(c.get("text") or "")
    if len(text) > MAX_CLAUSE_CHARS:
        raise ValueError(f"The clause “{str(c.get('title') or 'Custom clause')[:60]}” is too long "
                         f"({len(text):,} characters; the limit is {MAX_CLAUSE_CHARS:,}). Shorten it or split it "
                         "into two clauses.")
    return text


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
            "text": _checked_text(c),
            "vars_def": vars_def,
            "vars": vars_clean,
            "included": bool(c.get("included")),
            "sensitive": bool(c.get("sensitive", lib["sensitive"] if lib else False)),
            "note": str(c.get("note") or (lib.get("note", "") if lib else ""))[:500],
        })
    return out


def library_public() -> list[dict]:
    return [{k: v for k, v in c.items()} for c in LIBRARY]
