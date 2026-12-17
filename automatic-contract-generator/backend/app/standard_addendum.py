"""The standard addendum used by Quick contracts.

The wording is Golden Era's own addendum, taken word for word from its 515 sample contract
(clause numbers below are that sample's). Only generic clause text is kept here: the apartment
number and amounts are placeholders filled from each contract, and sample clause 19 (a one-off
start date for clause 18) is left out, as the user asked. Spelling and punctuation are kept
exactly; nothing has been rewritten. This is not legally reviewed wording.

Placeholders, written {like_this}:
  {deposit}       the contract's one security-deposit amount (the page-1 field)
  {admin_charge}  the administration charge at yearly renewal
  {apartment_no}  the property no. from page 1
  {items}         furnished only: ends the hand-over clause; the item list prints under it

Two lists, furnished and unfurnished. The user can edit both on the Standard addendum page
(stored per account); every Quick draft keeps a copy of the wording it was started with, so
later edits never change an existing draft or contract unless the user chooses to.
"""
from __future__ import annotations

import copy
import re

from . import domain

PLACEHOLDERS = {
    "deposit": "security deposit amount",
    "admin_charge": "admin charge amount",
    "apartment_no": "apartment no.",
    "items": "item list follows",
}
_PH = re.compile(r"\{([a-z_]+)\}")

S1 = ("AED {deposit}/- Security Deposit held by the Landlord and will be refundable after all bills are cleared "
      "including Dewa, Empower Etisalat, DU, Gas, or any other government charges levied on Tenant as per "
      "government policies.")
S2 = ("property is furnished and after expiration the contract if found any things then owner have right to "
      "deduct the amount from security deposit.")
S3_18 = [
    "If the tenant would like to leave the property before expiry of tenancy or would like to terminate tenancy "
    "contract should give the prior written notice to the Landlord and TWO month Rent as a penalty will be charged.",
    "The Tenant has to submit in advance Two months (60 days) notice prior to the end of contract period in "
    "writing to the Landlord about whether the Tenant wants to vacate or renew the contract.",
    "If the Tenant wishes to carry out repairs or adjustment to the subject of tenancy, Tenant has to do it at "
    "his/her own expense, also, tenant has to take permission in advance with the Landlord in writing prior "
    "doing any changes in the apartment premises.",
    "If any item is lost or damage during the tenancy period, the Tenant has to replace it with the same quality "
    "& same brand or otherwise will have to pay full for it.",
    "At the time of vacating the premises, Tenant must provide a copy of dewa , empower, Gas & Internet final "
    "bills to the Landlord or Landlord's representing agent.",
    "Should the Landlord wish to sell the property during the lease period, Tenant agrees to accommodate the "
    "Landlord's request for viewing of the property to prospective Buyers. It is mandatory for the Landlord to "
    "provide at least 24 hours advance notice to the Tenant for viewing of the property and if property is sold "
    "out and new buyer want to vacant the property then the eviction notice due to property sale or personal use "
    "shall follow Dubai Rental Law requirements (3 months notary notice)",
    "The Tenant is responsible for all DEWA (including Government fee and Housing fee),EMPOWER Cooling "
    "(Consumption and Capacity Charges), Lootah Gas (if installed), Telephone, Internet and all other directly "
    "invoice charges for the duration of tenancy.",
    "The Tenant will be responsible for repaint, pest control, for the service of A/C (Duct cleaning and complete "
    "service of AC unit) upon vacating the apartment.",
    "Carpet must not be laid using glue or wooden gripper. A charge will be imposed if these are used.",
    "No laundry or satellite dish to be hung over balconies. If any penalties for non-abiding of government "
    "authorities (including Nakheel community management) rules, regulations then any fines or fees imposed by "
    "authorities has to be completely paid by tenant.",
    "The property should be returned in a clean working condition as it was handed over clean to the tenant at "
    "the time of occupying it. Failure to abide by the conditions contained herein shall result in deduction "
    "from the refundable security deposit.",
    "The payment of apartment service charges to Nakheel is the responsibility of the Landlord.",
    "The property shall be used for \"RESIDENTIAL\" purpose only and Tenant is strictly not allowed to sublet or "
    "sublease the property. The Landlord with a reasonable notice to the tenant, can visit the apartment for "
    "inspection as to check the maintenance and cleanliness of the apartment. If any penalties for non-abiding "
    "of government authorities (including Nakheel or anyone) rules, regulations then any fines or fees imposed "
    "by authorities has to be completely paid by tenant.",
    "All keys are to be returned to the Landlord at the end of tenancy, along with building access & parking "
    "access/remote, if any, failure to do so will result in replacement charges.",
    "Developer maintenance to be handled by the Landlord",
    "all repair & maintenance is the responsibility of tenant up to AED 500 to pay for each separate item "
    "(excluding labor charges) and above AED 500 for repair & maintenance is the responsibility of the landlord. "
    "However any repair & maintenance which arises due to miss-handling of the tenant, irrespective of the cost "
    "has to be taken care by tenant. For example: if repair and maintenance charges are 700 AED for each separate "
    "item (excluding labor charges) then tenant has to pay 500 AED and rest 200 AED has to be paid by landlord. "
    "Similarly, if it’s 2000 AED for each separate item (excluding labor charges) then tenant has to pay 500 "
    "AED and remaining 1500 AED has to be paid by landlord.",
]
S20 = ("AED {admin_charge} will be paid by the tenant for the administration charges at the yearly renewal of the "
       "contract.")
S21_23 = [
    "The landlord is not responsible for any damages arising from any accident occurring while using the "
    "property’s facilities (electrical/mechanical, fire, swimming pool, any other community facilities or any "
    "other cause) during the time of occupancy of tenant.",
    "Insurance of the contents of the property are the responsibility of the tenant.",
    "Ejari registration & cancellation charges to be paid by the tenant. Ejari cancellation receipt should be "
    "provided at the time of vacating the unit along with the final DEWA, Empower, Etisalat, Du, Gas bills.",
]
S24 = "The apartment {apartment_no} handed over with the following item to the tenant: {items}"

DEFAULT = {
    "furnished": [S1, S2, *S3_18, S20, *S21_23, S24],  # 23 clauses
    "unfurnished": [S1, *S3_18, S20, *S21_23],  # 21 clauses
}
CLOSING = "We understand and accept all the terms and conditions mentioned above."
PAGE3_NOTE = "ADDENDUM ATTACHED FOR ADDITIONAL TERMS WHICH BOTH PARTIES AGREED & ABIDE TOO"

# Common furniture and appliances for the furnished checklist (printed in this order).
ITEMS = [
    "TV", "Gas cooker", "Refrigerator", "Washing machine", "Sofa cum bed", "Sofa", "Centre table",
    "Dining table and chairs", "Double bed", "Single bed", "Mattress", "Wardrobe", "Curtains", "Microwave",
    "Oven", "Dishwasher", "Water dispenser", "Air conditioners", "Bedside tables", "Dressing table", "TV unit",
    "Study desk and chair", "Iron and ironing board", "Vacuum cleaner", "Kitchen utensils", "Lights",
]
MAX_LINES = 60
MAX_CUSTOM_ITEMS = 100
MAX_LINE_CHARS = 2000


def default_wording() -> dict:
    return copy.deepcopy(DEFAULT)


def wording_problems(wording: dict) -> list[str]:
    """Why an edited standard can't be saved; warnings that don't block are in wording_warnings."""
    out = []
    for kind in ("furnished", "unfurnished"):
        lines = wording.get(kind)
        if not isinstance(lines, list) or not all(isinstance(x, str) for x in lines):
            out.append(f"The {kind} wording is not a list of lines.")
            continue
        if not [x for x in lines if x.strip()]:
            out.append(f"The {kind} wording has no lines.")
        if len(lines) > MAX_LINES:
            out.append(f"The {kind} wording has more than {MAX_LINES} lines.")
        for n, line in enumerate(lines, start=1):
            if len(line) > MAX_LINE_CHARS:
                out.append(f"{kind.capitalize()} line {n} is too long.")
            unknown = sorted({m for m in _PH.findall(line) if m not in PLACEHOLDERS})
            if unknown:
                out.append(f"{kind.capitalize()} line {n} has an unknown placeholder: "
                           + ", ".join("{" + u + "}" for u in unknown)
                           + ". Use only " + ", ".join("{" + k + "}" for k in PLACEHOLDERS) + ".")
            if "{items}" in line and not line.rstrip().endswith("{items}"):
                out.append(f"{kind.capitalize()} line {n}: {{items}} must come at the end of its line.")
        n_items = sum(line.count("{items}") for line in lines)
        if kind == "furnished" and n_items != 1:
            out.append("The furnished wording needs {items} exactly once, at the end of the hand-over line.")
        if kind == "unfurnished" and n_items:
            out.append("The unfurnished wording can't contain {items} (there is no item list).")
    return out


def wording_warnings(wording: dict) -> list[str]:
    out = []
    for kind in ("furnished", "unfurnished"):
        lines = [x for x in wording.get(kind) or [] if x.strip()]
        text = " ".join(lines)
        for ph, what in (("deposit", "security deposit"), ("admin_charge", "admin charge")):
            if "{" + ph + "}" not in text:
                out.append(f"The {kind} wording no longer prints the {what} amount.")
        for n, line in enumerate(lines, start=1):
            for ref in re.findall(r"\b[Cc]lause\s+(\d+)", line):
                out.append(f"{kind.capitalize()} line {n} refers to clause {ref}. Check it still points at the "
                           f"right line, because lines are numbered automatically.")
    return out


def sanitize_wording(wording: dict) -> dict:
    return {k: [str(x).replace("\r\n", "\n").strip() for x in (wording.get(k) or []) if str(x).strip()]
            for k in ("furnished", "unfurnished")}


def plain_aed(fils) -> str:
    """Amounts as in the sample: whole dirhams with no separators ("3000"), fils only when present."""
    if fils in (None, ""):
        return ""
    fils = int(fils)
    return str(fils // 100) if fils % 100 == 0 else f"{fils // 100}.{fils % 100:02d}"


def quick(data: dict) -> dict:
    q = data.get("quick") or {}
    return q if isinstance(q, dict) else {}


def is_furnished(data: dict) -> bool | None:
    f = data["property"].get("furnishing")
    if f in ("furnished", "partly_furnished"):
        return True
    if f == "unfurnished":
        return False
    return None


def item_list(data: dict) -> list[str]:
    q = quick(data)
    chosen = [i for i in ITEMS if i in set(q.get("items") or [])]
    extra = [str(x).strip() for x in q.get("custom_items") or [] if str(x).strip()]
    return chosen + extra


def address(data: dict) -> tuple[str, list[str]]:
    """The addendum header's address and the parts that are missing (never guessed)."""
    q = quick(data)
    override = (q.get("address_override") or "").strip()
    if override:
        return override.upper(), []
    vals = {k: (domain.field_display(data, k) or "").strip() for k in ("property_no", "building_name", "location")}
    missing = [domain.FIELD_BY_KEY[k].label for k, v in vals.items() if not v]
    parts = []
    if vals["property_no"]:
        parts.append(f"APT NO {vals['property_no']}")
    parts += [v for v in (vals["building_name"], vals["location"]) if v]
    parts += ["DUBAI", "UAE"]
    return ", ".join(parts).upper(), missing


def wording_for(data: dict) -> list[str] | None:
    """This draft's own copy of the lines for its furnishing (None until furnishing is chosen)."""
    f = is_furnished(data)
    if f is None:
        return None
    w = quick(data).get("wording") or default_wording()
    return list(w.get("furnished" if f else "unfurnished") or [])


def build(data: dict) -> dict:
    """What the addendum prints: header, numbered clauses, the item list (after the hand-over
    clause) and what's missing. Missing values print as [label] and are reported."""
    lines = wording_for(data) or []
    dep = plain_aed(domain.field_value(data, "security_deposit"))
    adm = plain_aed(quick(data).get("admin_charge"))
    apt = (domain.field_display(data, "property_no") or "").strip()
    values = {"deposit": dep, "admin_charge": adm, "apartment_no": apt}
    missing: set[str] = set()
    clauses, items_after = [], None
    items = item_list(data)
    for line in lines:
        has_items = line.rstrip().endswith("{items}")
        line = line.rstrip()[: -len("{items}")].rstrip() if has_items else line

        def sub(m):
            key = m.group(1)
            if values.get(key):
                return values[key]
            missing.add(PLACEHOLDERS.get(key, key))
            return f"[{PLACEHOLDERS.get(key, key)}]"

        clauses.append(_PH.sub(sub, line))
        if has_items:
            items_after = len(clauses)  # 1-based number of the hand-over clause
    head, addr_missing = address(data)
    blank_list = bool(quick(data).get("no_item_list"))
    item_line = None
    if items_after is not None:
        if items:
            item_line = "- " + ", ".join(items) + "."
        elif blank_list:
            item_line = "- " + "_" * 60
    return {
        "header": f"ADDENDUM - {head}",
        "clauses": clauses,
        "items_after": items_after,
        "item_line": item_line,
        "closing": CLOSING,
        "missing": sorted(missing),
        "address_missing": addr_missing,
    }


def problems(data: dict) -> list[dict]:
    """Quick-contract addendum checks for the review (section 'addendum')."""
    out = []
    f = is_furnished(data)
    if f is None:
        return [{"target": "q-furnishing", "message": "Choose whether the property is furnished or unfurnished."}]
    q = quick(data)
    if q.get("admin_charge") in (None, ""):
        out.append({"target": "q-admin_charge", "message": "Enter the admin charge at yearly renewal (clause on "
                                                         "administration charges)."})
    if domain.field_value(data, "security_deposit") in (None, ""):
        out.append({"target": "security_deposit", "message": "Enter the security deposit (printed in clause 1 "
                                                             "and on page 1)."})
    b = build(data)
    if f and b["items_after"] is not None and not item_list(data) and not q.get("no_item_list"):
        out.append({"target": "q-items", "message": "The property is furnished but no items are listed. Tick the "
                                                    "items handed over, or choose to leave the list blank to "
                                                    "write by hand."})
    if b["address_missing"]:
        out.append({"target": "q-address", "message": "The addendum address is missing: "
                                                      + ", ".join(b["address_missing"]) + "."})
    return out


def sanitize_quick(old: dict | None, new: dict | None) -> dict:
    """Client saves may change the answers; the wording copy is changed only by the server."""
    old = old if isinstance(old, dict) else {}
    new = new if isinstance(new, dict) else {}
    adm = new.get("admin_charge")
    if adm not in (None, ""):
        try:
            adm = domain.parse_money_to_fils(adm)
        except Exception:
            adm = None
    else:
        adm = None
    items = [i for i in ITEMS if i in set(new.get("items") or [])]
    custom = []
    for x in new.get("custom_items") or []:
        s = str(x).strip()
        if len(s) > 120:
            raise ValueError("An item name is too long (120 characters at most).")
        if s and s not in custom and not domain.has_arabic(s):
            custom.append(s)
    if len(custom) > MAX_CUSTOM_ITEMS:
        raise ValueError(f"At most {MAX_CUSTOM_ITEMS} extra items can be listed.")
    return {
        "admin_charge": adm,
        "items": items,
        "custom_items": custom,
        "items_from_profile": bool(new.get("items_from_profile")),
        "no_item_list": bool(new.get("no_item_list")),
        "address_override": str(new.get("address_override") or "").strip()[:160],
        "wording": copy.deepcopy(old.get("wording") or default_wording()),
        "wording_hash": old.get("wording_hash") or domain.h(old.get("wording") or default_wording()),
    }
