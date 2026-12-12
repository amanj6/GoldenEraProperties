"""Acceptance 1 and 2: accounts, profiles, roles, snapshots, cross-device access, isolation."""
import copy

from conftest import new_draft, review, sign_off
from synthetic import filled_draft

from app import domain


def test_new_account_has_no_prefilled_people_properties_or_values(make_client):
    c = make_client()
    assert c.get("/api/people").json() == []
    assert c.get("/api/properties").json() == []
    assert c.get("/api/saved-clauses").json() == []
    d = new_draft(c)
    values = [f["v"] for f in d["data"]["fields"].values()]
    assert all(v is None for v in values)
    blob = str(d).lower()
    assert "yash" not in blob


def test_person_can_fill_any_role_with_overwrite_prompt_and_snapshot(make_client):
    c = make_client()
    p = c.post("/api/people", json={"kind": "person", "data": {
        "name": "Sample Person A", "emirates_id": "784-1985-1234567-1", "email": "a@example.test",
        "phone": "+971 50 111 1111"}}).json()
    d = new_draft(c)
    for role in ("owner", "lessor", "tenant"):
        r = c.post(f"/api/drafts/{d['id']}/apply-person", json={"revision": d["revision"], "role": role,
                                                                  "person_id": p["id"]})
        assert r.status_code == 200, r.text
        d = r.json()
    f = d["data"]["fields"]
    assert f["owner_name"]["v"] == "Sample Person A"
    assert f["lessor_eid"]["v"] == "784-1985-1234567-1"
    assert f["tenant_email"]["v"] == "a@example.test"
    # Owner role only receives the name (the form has nothing else for the owner).
    assert f["owner_name"]["src"]["type"] == "profile"

    # A different person into a filled role: refused until the overwrite is confirmed.
    q = c.post("/api/people", json={"kind": "person", "data": {"name": "Sample Person B"}}).json()
    r = c.post(f"/api/drafts/{d['id']}/apply-person", json={"revision": d["revision"], "role": "tenant",
                                                              "person_id": q["id"]})
    assert r.status_code == 409
    assert r.json()["detail"]["overwrites"][0]["field"] == "tenant_name"
    r = c.post(f"/api/drafts/{d['id']}/apply-person", json={"revision": d["revision"], "role": "tenant",
                                                              "person_id": q["id"], "overwrite": True})
    assert r.status_code == 200
    body = r.json()
    assert body["data"]["fields"]["tenant_name"]["v"] == "Sample Person B"
    # Undo restores the previous state.
    undo = body["undo_data"]
    r = c.put(f"/api/drafts/{d['id']}", json={"revision": body["revision"], "data": undo})
    assert r.json()["data"]["fields"]["tenant_name"]["v"] == "Sample Person A"
    d = r.json()

    # Editing the saved profile later does not change the draft.
    c.put(f"/api/people/{p['id']}", json={"kind": "person", "data": {"name": "Renamed Person"}})
    again = c.get(f"/api/drafts/{d['id']}").json()
    assert again["data"]["fields"]["owner_name"]["v"] == "Sample Person A"
    c.delete(f"/api/people/{p['id']}")
    assert c.get(f"/api/drafts/{d['id']}").json()["data"]["fields"]["owner_name"]["v"] == "Sample Person A"


def test_company_fields_are_conditional(make_client):
    c = make_client()
    data = filled_draft()
    d = new_draft(c, data)
    # As a person, licence fields are irrelevant: not required, not printed.
    iss = c.get(f"/api/drafts/{d['id']}").json()["issues"]
    assert not any(m["field"].endswith("licence_no") for m in iss["missing"])
    data["parties"]["tenant_kind"] = "company"
    d = c.put(f"/api/drafts/{d['id']}", json={"revision": d["revision"], "data": data}).json()
    missing = {m["field"] for m in d["issues"]["missing"]}
    assert {"tenant_licence_no", "tenant_licensing_authority"} <= missing
    # Company profile keeps licence fields; person profile drops them.
    co = c.post("/api/people", json={"kind": "company", "data": {"name": "Example Trading LLC",
                                                                 "licence_no": "000123", "licensing_authority": "Sample Authority"}}).json()
    assert co["data"]["licence_no"] == "000123"
    pe = c.post("/api/people", json={"kind": "person", "data": {"name": "X Y", "licence_no": "1"}}).json()
    assert "licence_no" not in pe["data"]


def test_lessor_same_as_owner_must_be_explicit(make_client):
    c = make_client()
    data = filled_draft()
    data["parties"]["lessor_same_as_owner"] = None
    d = new_draft(c, data)
    assert any(m["field"] == "lessor_same_as_owner" for m in d["issues"]["missing"])


def test_cross_device_sessions_and_isolation(make_client, anon):
    laptop = make_client("owner@example.test")
    prop = laptop.post("/api/properties", json={"data": {"label": "Unit 1", "fields": {
        "building_name": "Example Tower A", "property_no": "0101", "dewa_premises_no": "0011"}}}).json()
    d = new_draft(laptop, filled_draft())
    # Second device: a separate signed-in session for the same account.
    phone = make_client("owner@example.test", register=False)
    assert phone.get(f"/api/drafts/{d['id']}").status_code == 200
    assert phone.get(f"/api/properties").json()[0]["id"] == prop["id"]
    # Edits from the phone are visible on the laptop.
    dd = phone.get(f"/api/drafts/{d['id']}").json()
    dd["data"]["fields"]["tenant_phone"]["v"] = "+971 55 999 9999"
    phone.put(f"/api/drafts/{d['id']}", json={"revision": dd["revision"], "data": dd["data"]})
    assert laptop.get(f"/api/drafts/{d['id']}").json()["data"]["fields"]["tenant_phone"]["v"] == "+971 55 999 9999"
    # A stale revision from the other device is rejected, not silently overwritten.
    r = laptop.put(f"/api/drafts/{d['id']}", json={"revision": d["revision"], "data": d["data"]})
    assert r.status_code == 409
    # Anonymous access is refused.
    assert anon.get(f"/api/drafts/{d['id']}").status_code == 401
    assert anon.get("/api/people").status_code == 401
    # Another account can't see or touch it.
    other = make_client("other@example.test")
    assert other.get(f"/api/drafts/{d['id']}").status_code == 404
    assert other.delete(f"/api/drafts/{d['id']}").status_code == 404
    assert other.put(f"/api/properties/{prop['id']}", json={"data": {"label": "x"}}).status_code == 404
    assert other.get("/api/drafts").json() == []


def test_draft_save_reopen_duplicate_delete_export_import(make_client):
    c = make_client()
    d = sign_off(c, new_draft(c, filled_draft()))
    assert d["progress"]["state"] == "created"
    dup = c.post(f"/api/drafts/{d['id']}/duplicate").json()
    assert dup["id"] != d["id"]
    # A renewal copy starts without a sign-off: it has to be reviewed and confirmed again.
    assert "signoff" not in dup["data"]
    assert dup["progress"]["state"] == "ready"
    listed = c.get("/api/drafts").json()
    assert {x["id"] for x in listed} == {d["id"], dup["id"]}
    backup = c.get("/api/account/export")
    assert backup.status_code == 200 and "attachment" in backup.headers["content-disposition"]
    payload = backup.json()
    assert len(payload["drafts"]) == 2
    assert c.delete(f"/api/drafts/{dup['id']}").status_code == 200
    assert c.get(f"/api/drafts/{dup['id']}").status_code == 404
    r = c.post("/api/account/import", json=payload).json()
    assert r["restored"]["drafts"] == 2
    restored = [x for x in c.get("/api/drafts").json() if x["id"] not in (d["id"],)]
    assert restored and all(x["progress"]["state"] != "created" for x in restored)


def test_delete_all_and_account(make_client, anon):
    c = make_client()
    new_draft(c, filled_draft())
    c.post("/api/people", json={"kind": "person", "data": {"name": "Sample"}})
    assert c.post("/api/account/delete", json={"password": "wrong-Password1"}).status_code == 401
    assert c.post("/api/account/delete", json={"password": "Synthetic-pass-123"}).status_code == 200
    assert c.get("/api/drafts").json() == [] and c.get("/api/people").json() == []
    assert c.post("/api/account/delete", json={"password": "Synthetic-pass-123", "delete_account": True}).json()["account_deleted"]
    assert anon.post("/api/auth/login", json={"email": "user@example.test", "password": "Synthetic-pass-123"}).status_code == 401


def test_property_duplicate_identifiers_ask_instead_of_overwrite(make_client):
    c = make_client()
    base = {"label": "A", "fields": {"building_name": "Example Tower A", "property_no": "0907", "dewa_premises_no": "0011"}}
    assert c.post("/api/properties", json={"data": base}).status_code == 200
    other = {"label": "A again", "fields": {"building_name": "example tower a", "property_no": "0907", "dewa_premises_no": "0022"}}
    r = c.post("/api/properties", json={"data": other})
    assert r.status_code == 409
    diffs = r.json()["detail"]["duplicates"][0]["differences"]
    assert any(x["field"] == "dewa_premises_no" and x["existing"] == "0011" and x["new"] == "0022" for x in diffs)
    assert c.post("/api/properties", json={"data": other, "confirm_duplicate": True}).status_code == 200
    # Leading zeros are kept as text.
    assert c.get("/api/properties").json()[0]["data"]["fields"]["property_no"] == "0907"

    # Applying a property to a draft with different identifiers asks first.
    data = filled_draft()
    d = new_draft(c, data)
    pid = c.get("/api/properties").json()[0]["id"]
    r = c.post(f"/api/drafts/{d['id']}/apply-property", json={"revision": d["revision"], "property_id": pid})
    assert r.status_code == 409
    assert c.get(f"/api/drafts/{d['id']}").json()["data"]["fields"]["dewa_premises_no"]["v"] == "0099887766"


def test_one_signoff_then_changes_are_listed(make_client):
    c = make_client()
    d = new_draft(c, filled_draft())
    rv = review(c, d)
    assert rv["ready"] and not rv["signoff"]["signed"]
    # The review shows what will print, including inventory rows and page-3 lines.
    keys = {i["key"]: i for i in rv["items"]}
    assert keys["f:tenant_name"]["value"] == "Sample Q. Tenantson"
    assert "Sofa" in keys["inventory"]["value"] and "Good" in keys["inventory"]["value"]
    assert keys["page3"]["value"].startswith("See the attached addendum")
    # One action signs off everything.
    d = sign_off(c, d)
    assert d["review"]["complete"] and d["progress"]["state"] == "created"
    signed_phone = d["data"]["fields"]["tenant_phone"]["v"]
    signed_deposit = d["data"]["fields"]["security_deposit"]["v"]

    # A later edit lists exactly what changed, with the old and new value.
    data = copy.deepcopy(d["data"])
    data["fields"]["tenant_phone"]["v"] = "+971 50 000 0099"
    d2 = c.put(f"/api/drafts/{d['id']}", json={"revision": d["revision"], "data": data}).json()
    rv2 = review(c, d2)
    assert not rv2["signoff"]["signed"] and not rv2["complete"]
    assert [x["key"] for x in rv2["signoff"]["changed"]] == ["f:tenant_phone"]
    ch = rv2["signoff"]["changed"][0]
    assert ch["before"] != ch["after"] and ch["after"] == "+971 50 000 0099"
    assert d2["progress"]["state"] == "changed" and d2["progress"]["changed"] == 1

    # A bound clause variable (the deposit) shows both the field and the clause as changed.
    data = d2["data"]
    data["fields"]["security_deposit"]["v"] = 500000
    d3 = c.put(f"/api/drafts/{d['id']}", json={"revision": d2["revision"], "data": data}).json()
    changed = {x["key"] for x in review(c, d3)["signoff"]["changed"]}
    dep = next(x for x in d3["data"]["clauses"] if x["key"] == "deposit")
    assert {"f:tenant_phone", "f:security_deposit", f"clause:{dep['id']}"} <= changed

    # Changing it back to what was signed clears that item.
    data = d3["data"]
    data["fields"]["security_deposit"]["v"] = signed_deposit
    data["fields"]["tenant_phone"]["v"] = signed_phone
    d4 = c.put(f"/api/drafts/{d['id']}", json={"revision": d3["revision"], "data": data}).json()
    assert review(c, d4)["signoff"]["signed"]


def test_signoff_is_bound_to_the_version_shown(make_client):
    c = make_client()
    d = new_draft(c, filled_draft())
    rv = review(c, d)
    # Edited on another device after the review page was loaded: refused.
    data = d["data"]
    data["fields"]["tenant_phone"]["v"] = "+971 50 000 0077"
    c.put(f"/api/drafts/{d['id']}", json={"revision": d["revision"], "data": data})
    r = c.post(f"/api/drafts/{d['id']}/signoff", json={"revision": rv["revision"], "review_hash": rv["review_hash"]})
    assert r.status_code == 409
    # Right revision but a hash for different content: refused.
    cur = c.get(f"/api/drafts/{d['id']}").json()
    r = c.post(f"/api/drafts/{d['id']}/signoff", json={"revision": cur["revision"], "review_hash": rv["review_hash"]})
    assert r.status_code == 409
    # The client can't forge a sign-off through a save.
    data = cur["data"]
    data["signoff"] = {"hash": "forged", "items": {}, "values": {}, "at": "2026-01-01"}
    cur = c.put(f"/api/drafts/{d['id']}", json={"revision": cur["revision"], "data": data}).json()
    assert "signoff" not in cur["data"]
    assert not review(c, cur)["signoff"]["signed"]
    # Incomplete drafts can't be signed off.
    data = cur["data"]
    data["fields"]["tenant_name"]["v"] = None
    cur = c.put(f"/api/drafts/{d['id']}", json={"revision": cur["revision"], "data": data}).json()
    rv = review(c, cur)
    assert not rv["ready"] and any(b["target"] == "tenant_name" for b in rv["blockers"])
    r = c.post(f"/api/drafts/{d['id']}/signoff", json={"revision": rv["revision"], "review_hash": rv["review_hash"]})
    assert r.status_code == 409


def test_money_and_identifier_storage():
    assert domain.parse_money_to_fils("120,000.50") == 12000050
    assert domain.format_aed(12000050) == "AED 120,000.50"
    assert domain.format_date("2027-02-01") == "01/02/2027"
    assert domain.validate_field("tenant_eid", "784-1990-0000002-2") is None
    assert domain.validate_field("tenant_eid", "784-1990") is not None
    assert "Arabic" in domain.validate_field("tenant_name", "اسم")
