"""'A property we have': the user's own listings (sale or rent) and the posts made from them.

Everything here is typed in by the user. A sale or rent advert needs its DLD/RERA advert
permit: the number is required, and "Check before posting" will not finish without the
permit QR code. The app cannot check that a permit is valid."""
from __future__ import annotations

import json
import re

from . import db

PURPOSES = {"sale": "For sale", "rent": "For rent"}
TYPES = ["Apartment", "Villa", "Townhouse", "Penthouse", "Office", "Shop", "Plot", "Other"]
BEDS = ["Studio", "1", "2", "3", "4", "5+"]
STATUSES = {"available": "Available", "sold": "Sold", "rented": "Rented", "withdrawn": "No longer available"}
FIELDS = {"purpose": 10, "area": 80, "property_type": 40, "bedrooms": 10, "size_sqft": 20, "price": 40,
          "permit": 40, "permit_qr_id": 40, "features": 200, "status": 20}


class Invalid(ValueError):
    pass


def _clean(data: dict) -> dict:
    out = {k: ("" if data.get(k) is None else str(data[k])).strip()[:n] for k, n in FIELDS.items() if k in data}
    if "photo_ids" in data:
        ids = [str(x)[:40] for x in (data.get("photo_ids") or []) if x][:10]
        out["photo_ids"] = json.dumps(ids)
    if out.get("purpose") and out["purpose"] not in PURPOSES:
        raise Invalid("Please choose sale or rent.")
    if out.get("status") and out["status"] not in STATUSES:
        out["status"] = "available"
    return out


def _out(row: dict | None) -> dict | None:
    if row is None:
        return None
    row = dict(row)
    if isinstance(row.get("photo_ids"), str):
        try:
            row["photo_ids"] = json.loads(row["photo_ids"] or "[]")
        except json.JSONDecodeError:
            row["photo_ids"] = []
    return row


def list_items() -> list[dict]:
    return [_out(r) for r in db.query("SELECT * FROM listings WHERE deleted=0 ORDER BY updated_at DESC")]


def get(lid: str) -> dict | None:
    return _out(db.one("SELECT * FROM listings WHERE id=? AND deleted=0", (lid,)))


def save(data: dict, lid: str | None = None) -> dict:
    row = _clean(data)
    row["updated_at"] = db.now_iso()
    if lid:
        if not get(lid):
            raise KeyError(lid)
        db.update("listings", "id", lid, row)
        return get(lid)
    missing = [label for k, label in (("purpose", "sale or rent"), ("area", "the area"), ("permit", "the permit number"))
               if not row.get(k)]
    if not json.loads(row.get("photo_ids") or "[]"):
        missing.insert(0, "at least one photo")
    if missing:
        raise Invalid("Please add " + ", ".join(missing) + ".")
    row.update({"id": db.new_id(), "created_at": row["updated_at"], "status": row.get("status") or "available"})
    db.insert("listings", row)
    return get(row["id"])


def delete(lid: str) -> None:
    db.update("listings", "id", lid, {"deleted": 1})


# ------------------------------------------------------------------ wording

def type_line(li: dict) -> str:
    """'2-bed apartment', 'Studio apartment', 'Villa'."""
    t = (li.get("property_type") or "Home").strip()
    beds = (li.get("bedrooms") or "").strip()
    if beds.lower() == "studio":
        return f"Studio {t.lower()}"
    if beds:
        return f"{beds}-bed {t.lower()}"
    return t


def price_line(li: dict) -> str:
    p = (li.get("price") or "").strip()
    if not p:
        return ""
    digits = re.sub(r"[^\d]", "", p)
    if digits and re.fullmatch(r"(AED\s*)?[\d,.\s]+", p, re.I):
        p = f"AED {int(digits):,}"
    if li.get("purpose") == "rent" and "year" not in p.lower() and "month" not in p.lower():
        p += " a year"
    return p


def details_line(li: dict) -> str:
    bits = []
    size = re.sub(r"[^\d]", "", li.get("size_sqft") or "")
    if size:
        bits.append(f"{int(size):,} sq ft")
    feats = [f.strip() for f in re.split(r"[,;\n]", li.get("features") or "") if f.strip()][:2]
    return " · ".join(bits + feats)


def hashtags(li: dict) -> list[str]:
    area = re.sub(r"[^A-Za-z0-9]", "", li.get("area") or "")
    tags = ["#Dubai", "#DubaiRealEstate", "#DubaiProperty"]
    if area:
        tags.append("#" + area)
    tags.append("#DubaiRent" if li.get("purpose") == "rent" else "#PropertyForSale")
    return tags


def caption(li: dict, kind: str = "listed") -> str:
    area = li.get("area") or "Dubai"
    head = {"listed": f"{'For rent' if li.get('purpose') == 'rent' else 'Just listed'} in {area}: {type_line(li).lower()}",
            "sold": f"Sold in {area}: {type_line(li).lower()}",
            "rented": f"Rented in {area}: {type_line(li).lower()}"}[kind]
    lines = [head + "."]
    det = details_line(li)
    if det and kind == "listed":
        lines.append(det + ".")
    if kind == "listed":
        if price_line(li):
            lines.append(price_line(li) + ".")
        lines.append("\n[Add one or two true sentences about this home: the view, the layout, what is nearby]")
        if li.get("permit"):
            lines.append(f"\nAdvert permit no. {li['permit']}")
    else:
        lines.append("\nThank you to our client for their trust. Thinking of selling or renting out your home? "
                     "Message us for an honest opinion of its value.")
    return "\n".join(lines)
