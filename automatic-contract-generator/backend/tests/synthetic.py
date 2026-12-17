"""Synthetic sample data only. No real person, company, ID, or property."""
from app import domain
from app.clauses import clause_from_library, custom_clause


def filled_draft(furnished: bool = True, long_addendum: bool = False) -> dict:
    d = domain.empty_draft()
    v = {
        "contract_date": "2027-01-15",
        "owner_name": "Testa Ownerly",
        "lessor_name": "Testa Ownerly",
        "lessor_eid": "784-1900-0000001-1",
        "lessor_email": "owner@example.test",
        "lessor_phone": "+971 50 000 0001",
        "tenant_name": "Sample Q. Tenantson",
        "tenant_eid": "784-1990-0000002-2",
        "tenant_email": "tenant@example.test",
        "tenant_phone": "+971 55 000 0002",
        "property_usage": "residential",
        "plot_no": "0012-345",
        "makani_no": "0123456789",
        "building_name": "Example Tower A",
        "property_no": "0907",
        "property_type": "Apartment",
        "area_sqm": "85.47",
        "location": "Sample District",
        "dewa_premises_no": "0099887766",
        "start_date": "2027-02-01",
        "end_date": "2028-01-31",
        "contract_value": 9000050,
        "annual_rent": 8500000,
        "security_deposit": 425000,
        "payment_mode": "4 cheques",
    }
    for k, val in v.items():
        d["fields"][k] = {"v": val, "src": {"type": "manual"}}
    d["parties"]["lessor_same_as_owner"] = True
    d["property"]["furnishing"] = "furnished" if furnished else "unfurnished"
    d["payment"].update({"method": "cheques", "cheque_count": 4})
    for c in d["clauses"]:
        if c["key"] == "deposit":
            c["vars"]["bills_list"] = "the electricity, water and cooling bills"
    if furnished:
        d["inventory"] = {"include": True, "items": [
            {"id": "i1", "item": "Sofa, three-seat", "qty": 1, "condition": "Good"},
            {"id": "i2", "item": "Dining chairs", "qty": 4, "condition": "Light wear"},
        ]}
    if long_addendum:
        for i in range(30):
            d["clauses"].append(custom_clause(f"Extra {i}", "Synthetic long clause text for pagination testing. " * 8))
    return d


def quick_draft(furnished: bool = True, items: list[str] | None = None, custom: list[str] | None = None) -> dict:
    """A complete synthetic Quick contract (standard addendum)."""
    from app import standard_addendum as std

    d = filled_draft(furnished=furnished)
    d["flow"] = "quick"
    d["quick"] = std.sanitize_quick({}, {
        "admin_charge": 75000,
        "items": (["TV", "Refrigerator", "Double bed", "Mattress"] if items is None else items) if furnished else [],
        "custom_items": custom or [],
    })
    return d
