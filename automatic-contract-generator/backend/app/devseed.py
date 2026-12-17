"""Seed the local test copy with a test admin account and synthetic sample data.

Development only. Everything here is made up: no real person, company, ID or property.
It goes through the app's own API (in-process), so the data is exactly what the screens make.

    python -m app.cli seed-test-copy

Refuses to run in production, and refuses to touch a database that holds any account
other than the test admin, so it can never write into real data.
"""
from __future__ import annotations

from sqlalchemy import select

from . import config
from .db import User, get_db, migrate

TEST_EMAIL = "admin@example.test"
TEST_PASSWORD = "test"

_PEOPLE = [
    {"kind": "person", "data": {"name": "Testa Ownerly", "emirates_id": "784-1900-0000001-1",
                                "email": "owner@example.test", "phone": "+971 50 000 0001"}},
    {"kind": "person", "data": {"name": "Sample Q. Tenantson", "emirates_id": "784-1990-0000002-2",
                                "email": "tenant@example.test", "phone": "+971 55 000 0002"}},
    {"kind": "person", "data": {"name": "Demo R. Renter", "emirates_id": "784-1988-0000003-3",
                                "email": "renter@example.test", "phone": "+971 52 000 0003"}},
    {"kind": "company", "data": {"name": "Example Holdings Test LLC", "email": "info@example.test",
                                 "phone": "+971 4 000 0004"}},
]

_PROPERTIES = [
    {"data": {"label": "Example Tower A · 0907", "fields": {
        "property_usage": "residential", "plot_no": "0012-345", "makani_no": "0123456789",
        "building_name": "Example Tower A", "property_no": "0907", "property_type": "Apartment",
        "area_sqm": "85.47", "location": "Sample District", "dewa_premises_no": "0099887766"}}},
    {"data": {"label": "Sample Residences · 1204", "fields": {
        "property_usage": "residential", "plot_no": "0034-567", "makani_no": "0987654321",
        "building_name": "Sample Residences", "property_no": "1204", "property_type": "Apartment",
        "area_sqm": "120.10", "location": "Demo Marina", "dewa_premises_no": "0011223344"}}},
]

_READY_FIELDS = {
    "contract_date": "2027-01-15", "start_date": "2027-02-01", "end_date": "2028-01-31",
    "contract_value": 9000000, "annual_rent": 9000000, "security_deposit": 450000,
    "payment_mode": "4 cheques",
}


# Made-up answers for the deal questions in the starting sets (test copy only).
_VAR_SAMPLES = {
    "bills_list": "the electricity, water and cooling bills",
    "penalty": "two months' rent",
    "notice_period": "60 days",
    "tenant_utilities": "electricity, water, cooling and internet",
    "final_bills": "electricity, water and cooling",
    "community_manager": "Example Community Management",
    "access_items": "2 door keys and 1 parking card",
    "exit_works": "repainting walls marked beyond normal wear",
    "threshold": 50000,
    "renewal_fee": 105000,
}


def _answer_clauses(data: dict) -> None:
    for c in data["clauses"]:
        if not c.get("included", True):
            continue
        for k, spec in (c.get("vars_def") or {}).items():
            if c["vars"].get(k) not in (None, "") or spec["kind"] == "bound":
                continue
            if spec["kind"] == "choice":
                first = spec["options"][0]
                c["vars"][k] = first["value"] if isinstance(first, dict) else first
            elif k in _VAR_SAMPLES:
                c["vars"][k] = _VAR_SAMPLES[k]


class SeedRefused(RuntimeError):
    pass


def seed() -> str:
    s = config.settings
    if s.is_production:
        raise SeedRefused("Refusing to seed: APP_ENV is production. The test copy is for this computer only.")
    if not s.test_copy:
        raise SeedRefused("Refusing to seed: TEST_COPY is not on. Start the test copy with scripts/test-copy.sh.")
    migrate()
    db = next(get_db())
    try:
        emails = list(db.scalars(select(User.email)))
    finally:
        db.close()
    if any(e != TEST_EMAIL for e in emails):
        raise SeedRefused("Refusing to seed: this database has a real account in it. Use the test copy's own "
                          "data folder (scripts/test-copy.sh), never the real one.")
    if emails:
        return "already"

    from fastapi.testclient import TestClient  # dev dependency (httpx)

    from .main import app

    with TestClient(app) as tc:
        r = tc.post("/api/auth/register", json={"email": TEST_EMAIL, "password": TEST_PASSWORD})
        r.raise_for_status()
        h = {"X-CSRF-Token": r.json()["csrf_token"]}

        def post(url, body):
            res = tc.post(url, json=body, headers=h)
            res.raise_for_status()
            return res.json()

        def put(url, body):
            res = tc.put(url, json=body, headers=h)
            res.raise_for_status()
            return res.json()

        people = [post("/api/people", p) for p in _PEOPLE]
        props = [post("/api/properties", p) for p in _PROPERTIES]

        def draft(owner, tenant, prop, pack, fields=None, inventory=None):
            d = post("/api/drafts", {"doc_type": "tenancy", "intake_mode": "manual"})
            for role, person in (("owner", owner), ("lessor", owner), ("tenant", tenant)):
                d = post(f"/api/drafts/{d['id']}/apply-person",
                         {"revision": d["revision"], "role": role, "person_id": person["id"]})
            d = post(f"/api/drafts/{d['id']}/apply-property", {"revision": d["revision"], "property_id": prop["id"]})
            if pack:
                d = post(f"/api/drafts/{d['id']}/addendum/pack", {"revision": d["revision"], "pack": pack})
            data = d["data"]
            for k, v in (fields or {}).items():
                data["fields"][k] = {"v": v, "src": {"type": "manual"}}
            data["parties"]["lessor_same_as_owner"] = True
            if pack:
                data["property"]["furnishing"] = pack
            if fields:
                data["payment"].update({"method": "cheques", "cheque_count": 4})
                _answer_clauses(data)
            if inventory:
                data["inventory"] = {"include": True, "items": inventory}
            return put(f"/api/drafts/{d['id']}", {"revision": d["revision"], "data": data})

        # 1. Just started: people and property in, dates and rent still to add.
        draft(people[0], people[2], props[1], None)
        # 2. Filled in and ready for "Review & create".
        ready = draft(people[0], people[1], props[0], "furnished", _READY_FIELDS, [
            {"id": "i1", "item": "Sofa, three-seat", "qty": 1, "condition": "Good"},
            {"id": "i2", "item": "Dining chairs", "qty": 4, "condition": "Light wear"},
        ])
        # 3. A second, already created (signed-off) contract, to try downloads and "edit after sign-off".
        done = draft(people[0], people[2], props[1], "unfurnished", {**_READY_FIELDS, "contract_date": "2027-03-01",
                                                                    "start_date": "2027-03-15",
                                                                    "end_date": "2028-03-14"})
        rv = tc.get(f"/api/drafts/{done['id']}/review", headers=h).json()
        if not rv.get("ready"):
            raise RuntimeError("Sample contract isn't complete: " + "; ".join(b["message"] for b in rv["blockers"]))
        post(f"/api/drafts/{done['id']}/signoff", {"revision": rv["revision"], "review_hash": rv["review_hash"]})
        rv = tc.get(f"/api/drafts/{ready['id']}/review", headers=h).json()
        if not rv.get("ready"):
            raise RuntimeError("Sample draft isn't complete: " + "; ".join(b["message"] for b in rv["blockers"]))
        # 4. An "uploaded old contract" to try renewing a copy: the created sample's own PDF (synthetic).
        pdf = tc.get(f"/api/drafts/{done['id']}/kept/contract.pdf", headers=h)
        if pdf.status_code == 200:
            res = tc.post("/api/contracts/upload", headers=h,
                          files=[("files", ("sample-old-contract.pdf", pdf.content, "application/pdf"))])
            res.raise_for_status()
    return "seeded"
