"""The single final review of a draft, and its one sign-off.

`build(data)` lists everything that will be printed (form values, payment wording and
schedule, addendum text exactly as rendered, inventory rows, page-3 lines), what still
blocks a final contract, and whether the current content is the content that was signed off.

The sign-off stores a hash per review item. Any later change shows up as a list of exactly
the items that changed (old and new value), and needs one new sign-off; nothing else is
asked again.
"""
from __future__ import annotations

import copy
from datetime import datetime, timezone

from . import domain
from .clauses import render_clause
from .pdf import render as pdf_render
from .pdf.template_map import TemplateMismatch

SECTION_LABEL = {"parties": "People", "property": "Property", "terms": "Dates, rent & payment",
                 "addendum": "Additional terms"}
KIND_LABEL = {"person": "An individual", "company": "A company"}
PAID_BY = {"tenant": "paid by the tenant", "landlord": "paid by the landlord", "unset": "payer not stated"}


def _item(section, key, label, value, target=None, source=None, multiline=False):
    return {"section": section, "key": key, "label": label, "value": value, "target": target or key,
            "source": source, "multiline": multiline}


def _source(data: dict, key: str) -> dict | None:
    """Where an extracted value came from (for the review), or None for typed values."""
    src = (data["fields"].get(key) or {}).get("src") or {}
    if src.get("type") != "document":
        return None
    s = next((x for x in data.get("suggestions", []) if x.get("field") == key and x.get("status") == "accepted"), None)
    return {"label": src.get("label"), "page": src.get("page"), "edited": bool(src.get("edited")),
            "excerpt": (s or {}).get("snippet"), "match": (s or {}).get("match")}


def addendum_layout(data: dict) -> tuple[int, list[str]]:
    """Number of addendum pages and the page-3 lines exactly as they'll print."""
    add_pages = 0
    if pdf_render.has_addendum(data):
        add_pages = pdf_render.make_addendum_layout(data, pdf_render.Fonts.print_fonts()).build()
    blocks = pdf_render.addendum_blocks(data)
    return add_pages, pdf_render.page3_lines(data, add_pages, len(blocks["clauses"]))


def items(data: dict, page3: list[str]) -> list[dict]:
    out: list[dict] = []
    p = data["parties"]
    same = p.get("lessor_same_as_owner")
    out.append(_item("parties", "parties.lessor_same", "Lessor is the same as the owner",
                     "Yes" if same is True else "No" if same is False else "", target="lessor_same_as_owner"))
    out.append(_item("parties", "parties.lessor_kind", "Lessor is", KIND_LABEL.get(p.get("lessor_kind"), ""),
                     target="lessor_kind"))
    out.append(_item("parties", "parties.tenant_kind", "Tenant is", KIND_LABEL.get(p.get("tenant_kind"), ""),
                     target="tenant_kind"))
    for sec in ("parties", "property", "terms"):
        for f in domain.FIELDS:
            if f.section != sec or not domain.is_field_relevant(data, f.key):
                continue
            if sec == "parties" and f.key == "lessor_name" and same is True:
                continue  # printed, but it is the owner's name shown above
            v = domain.field_value(data, f.key)
            out.append(_item(sec, f"f:{f.key}", domain.field_label(data, f.key), domain.field_display(data, f.key),
                             target=f.key,
                             source=_source(data, f.key)))
        if sec == "property":
            prop = data["property"]
            out.append(_item("property", "property.furnishing", "Furnishing",
                             (domain.FURNISHING.get(prop.get("furnishing")) or "Not stated").capitalize(),
                             target="furnishing"))
            utils = [u for u in prop.get("utilities", []) if (u.get("service") or "").strip()]
            if utils:
                lines = [" – ".join(x for x in [u["service"].strip(), (u.get("provider") or "").strip(),
                                                  PAID_BY.get(u.get("responsible") or "unset", "")] if x)
                         for u in utils]
                out.append(_item("property", "property.utilities", "Utilities", "\n".join(lines),
                                 target="utilities", multiline=True))
            keys = [k for k in prop.get("keys", []) if (k.get("item") or "").strip()]
            if keys:
                out.append(_item("property", "property.keys", "Keys and access devices",
                                 "\n".join(f"{k['item'].strip()} × {k.get('qty') or '?'}" for k in keys),
                                 target="keys", multiline=True))
        if sec == "terms":
            pay = data["payment"]
            sched = [s for s in pay.get("schedule", []) if s.get("date") or s.get("amount")]
            if sched:
                rows = []
                for s in sched:
                    amt = domain.format_aed(s["amount"]) if isinstance(s.get("amount"), int) else ""
                    rows.append(" – ".join(x for x in [domain.format_date(s.get("date")), amt,
                                                       (s.get("note") or "").strip()] if x))
                where = "Printed in the addendum" if pay.get("schedule_in_addendum") else "Not printed (your notes only)"
                out.append(_item("terms", "payment.schedule", f"Payment schedule ({where.lower()})",
                                 "\n".join(rows), target="schedule", multiline=True))
    if data.get("flow") == "quick":
        out += _quick_items(data)
        out.append(_item("addendum", "page3", "Page 3 “Additional Terms” box",
                         "\n".join(x for x in page3 if x), target="page3", multiline=True))
        return out
    n = 0
    for c in data["clauses"]:
        if not c["included"]:
            continue
        n += 1
        text, _missing = render_clause(c, data)
        out.append(_item("addendum", f"clause:{c['id']}", f"{n}. {c['title']}", text, target=f"clause:{c['id']}",
                         multiline=True))
    inv = data["inventory"]
    if inv.get("include"):
        rows = [i for i in inv.get("items", []) if (i.get("item") or "").strip()]
        out.append(_item("addendum", "inventory", "Inventory",
                         "\n".join(" – ".join(x for x in [r["item"].strip(), f"qty {r['qty']}" if r.get("qty") else "",
                                                           (r.get("condition") or "").strip()] if x) for r in rows),
                         target="inventory", multiline=True))
        notes = (data["property"].get("handover_notes") or "").strip()
        if notes:
            out.append(_item("addendum", "inventory.notes", "Condition notes", notes, target="inventory",
                             multiline=True))
    out.append(_item("addendum", "page3", "Page 3 “Additional Terms” box",
                     "\n".join(x for x in page3 if x), target="page3", multiline=True))
    return out


def _quick_items(data: dict) -> list[dict]:
    """The Quick contract's addendum exactly as it prints: address line, admin charge, each
    numbered clause, and the item list (all covered by the one sign-off)."""
    from . import standard_addendum as std

    out = []
    q = std.quick(data)
    if std.wording_for(data) is None:
        return out
    b = std.build(data)
    out.append(_item("addendum", "quick.header", "Addendum heading" + (" (address typed in)" if
                     (q.get("address_override") or "").strip() else ""), b["header"], target="q-address"))
    out.append(_item("addendum", "quick.admin_charge", "Admin charge at yearly renewal",
                     domain.format_aed(q["admin_charge"]) if q.get("admin_charge") not in (None, "") else "",
                     target="q-admin_charge"))
    for n, text in enumerate(b["clauses"], start=1):
        out.append(_item("addendum", f"quick.clause.{n}", f"Clause {n}", text, target="q-wording", multiline=True))
        if n == b["items_after"]:
            items = std.item_list(data)
            value = ", ".join(items) if items else ("Left blank, to write by hand" if q.get("no_item_list") else "")
            src = "From the saved property: check it's still right" if q.get("items_from_profile") and items else None
            out.append(_item("addendum", "quick.items", "Items handed over", value, target="q-items",
                             source={"label": src} if src else None))
    return out


def _hashes(its: list[dict]) -> dict[str, str]:
    return {i["key"]: domain.h([i["label"], i["value"]]) for i in its}


def signoff_state(data: dict, its: list[dict]) -> dict:
    so = data.get("signoff")
    if not so:
        return {"signed": False, "at": None, "changed": []}
    now = _hashes(its)
    then = so.get("items", {})
    old_vals = so.get("values", {})
    by_key = {i["key"]: i for i in its}
    changed = []
    for k in list(dict.fromkeys([*then.keys(), *now.keys()])):
        if then.get(k) == now.get(k):
            continue
        cur = by_key.get(k)
        old = old_vals.get(k) or {}
        changed.append({"key": k, "label": (cur or old).get("label", k), "section": (cur or old).get("section"),
                        "target": (cur or old).get("target"), "before": old.get("value", ""),
                        "after": cur["value"] if cur else "(removed)"})
    return {"signed": not changed, "at": so.get("at"), "changed": changed}


def blockers(data: dict, fit: list[dict]) -> list[dict]:
    """Everything that must be fixed before a final contract, each with where to fix it."""
    iss = domain.issues(data)
    out = []
    for m in iss["missing"]:
        out.append({"kind": "missing", "section": m["section"], "target": m["field"],
                    "message": f"{m['label']}: not entered yet."})
    for m in iss["invalid"]:
        out.append({"kind": "invalid", "section": m["section"], "target": m["field"],
                    "message": f"{m['label']}: {m['message']}"})
    for c in iss["clauses"]:
        tgt = c.get("target") or ("inventory" if c["clause"] == "inventory" else f"clause:{c['clause']}")
        out.append({"kind": "clause", "section": "addendum", "target": tgt, "message": f"{c['title']}: {c['message']}"})
    for c in iss["conflicts"]:
        out.append({"kind": "conflict", "section": domain.FIELD_BY_KEY[c["field"]].section, "target": c["field"],
                    "message": f"{c['label']}: your documents disagree. Choose the right value or dismiss the "
                               f"suggestion.", "values": c["values"]})
    for f in fit:
        sec = domain.FIELD_BY_KEY[f["field"]].section if f["field"] in domain.FIELD_BY_KEY else "addendum"
        out.append({"kind": "fit", "section": sec, "target": f["field"], "message": f["message"]})
    return out


def fit_issues(data: dict, page3: list[str]) -> list[dict]:
    try:
        return [i.__dict__ for i in pdf_render.check_form_fit(data, lines3=page3)]
    except TemplateMismatch as exc:
        return [{"field": "template", "label": "Template", "message": str(exc)}]


def build(data: dict) -> dict:
    try:
        add_pages, page3 = addendum_layout(data)
        layout_error = None
    except pdf_render.LayoutError as exc:
        add_pages, page3, layout_error = 0, ["", "", "", "", ""], [i.__dict__ for i in exc.issues]
    its = items(data, page3)
    fit = layout_error or fit_issues(data, page3)
    blk = blockers(data, fit)
    so = signoff_state(data, its)
    warnings = domain.issues(data)["warnings"]
    return {
        "items": its,
        "sections": SECTION_LABEL,
        "blockers": blk,
        "warnings": warnings,
        "ready": not blk,
        "signoff": so,
        "complete": not blk and so["signed"],
        "review_hash": domain.h(_hashes(its)),
        "addendum_pages": add_pages,
    }


def sign(data: dict, review_hash: str, revision: int) -> dict:
    """Record the one final sign-off. Raises ValueError if it can't be signed as shown."""
    r = build(data)
    if r["blockers"]:
        raise ValueError("Some things still need fixing before the contract can be created.")
    if review_hash != r["review_hash"]:
        raise ValueError("The draft changed while you were reviewing it. Check the updated review and confirm again.")
    out = copy.deepcopy(data)
    out["signoff"] = {
        "hash": r["review_hash"],
        "items": _hashes(r["items"]),
        "values": {i["key"]: {k: i[k] for k in ("label", "value", "section", "target")} for i in r["items"]},
        "revision": revision,
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    return out
