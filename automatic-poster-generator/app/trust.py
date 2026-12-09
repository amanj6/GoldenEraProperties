"""Trust library: client testimonials, team members and closed deals.

Everything here is typed in by the user. Nothing is published without the person's
consent being recorded, and "Check before posting" asks again."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from . import db

SOURCES = {"in_person": "Told us in person", "whatsapp": "WhatsApp / message", "google": "Google review",
           "email": "Email"}
DEAL_KINDS = {"sold": "Sold", "bought": "Bought (we helped the buyer)", "rented": "Rented", "handover": "Handed over"}
TABLES = {"testimonials", "team", "deals"}
FIELDS = {
    "testimonials": {"quote": 600, "name": 80, "context": 140, "source": 20},
    "team": {"name": 80, "role": 80, "languages": 120, "brn": 30, "photo_id": 200},
    "deals": {"area": 80, "property_type": 80, "month": 40, "kind": 20},
}
REQUIRED = {"testimonials": "quote", "team": "name", "deals": "area"}
REUSE_DAYS = {"testimonials": 60, "team": 30, "deals": 30}


class Invalid(ValueError):
    pass


def _clean(table: str, data: dict) -> dict:
    out = {}
    for k, n in FIELDS[table].items():
        if k in data:
            v = data[k]
            out[k] = ("" if v is None else str(v)).strip()[:n]
    if table == "testimonials":
        if "source" in out and out["source"] not in SOURCES:
            out["source"] = "in_person"
        if "rating" in data:
            try:
                r = float(data["rating"]) if data["rating"] not in (None, "") else None
            except (TypeError, ValueError):
                r = None
            out["rating"] = max(1.0, min(5.0, r)) if r else None
    if table == "deals" and "kind" in out and out["kind"] not in DEAL_KINDS:
        out["kind"] = "sold"
    if "consent" in data:
        out["consent"] = 1 if data["consent"] else 0
        out["consent_date"] = datetime.now(timezone.utc).date().isoformat() if data["consent"] else None
    return out


def list_items(table: str) -> list[dict]:
    if table not in TABLES:
        raise KeyError(table)
    return db.query(f"SELECT * FROM {table} WHERE deleted=0 ORDER BY created_at DESC")


def get(table: str, iid: str) -> dict | None:
    if table not in TABLES:
        raise KeyError(table)
    return db.one(f"SELECT * FROM {table} WHERE id=? AND deleted=0", (iid,))


def save(table: str, data: dict, iid: str | None = None) -> dict:
    if table not in TABLES:
        raise KeyError(table)
    row = _clean(table, data)
    if iid:
        if not get(table, iid):
            raise KeyError(iid)
        if REQUIRED[table] in row and not row[REQUIRED[table]]:
            raise Invalid("Please fill in the main field.")
        db.update(table, "id", iid, row)
        return get(table, iid)
    if not row.get(REQUIRED[table]):
        raise Invalid({"testimonials": "Please type what the client said.", "team": "Please type the name.",
                       "deals": "Please type the area."}[table])
    row.update({"id": db.new_id(), "created_at": db.now_iso()})
    db.insert(table, row)
    return get(table, row["id"])


def delete(table: str, iid: str) -> None:
    if table not in TABLES:
        raise KeyError(table)
    db.update(table, "id", iid, {"deleted": 1})


def mark_used(table: str, iid: str) -> None:
    if table in TABLES:
        db.update(table, "id", iid, {"last_used": db.now_iso()})


def available(table: str) -> list[dict]:
    """Items with consent that have not been used recently, least recently used first."""
    cutoff = (datetime.now(timezone.utc) - timedelta(days=REUSE_DAYS[table])).isoformat()
    rows = db.query(f"SELECT * FROM {table} WHERE deleted=0 AND consent=1 AND (last_used IS NULL OR last_used < ?) "
                    "ORDER BY COALESCE(last_used, '') ASC, created_at ASC", (cutoff,))
    return rows


def deal_headline(d: dict) -> str:
    area = d.get("area") or "Dubai"
    return {"sold": f"Sold in {area}", "bought": f"A new home in {area}", "rented": f"Rented in {area}",
            "handover": f"Handed over in {area}"}.get(d.get("kind") or "sold", f"Sold in {area}")


def summary() -> dict:
    return {t: db.one(f"SELECT COUNT(*) AS n, SUM(consent) AS c FROM {t} WHERE deleted=0") for t in TABLES}
