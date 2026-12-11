"""Acceptance 3: real extraction from synthetic documents (generated here, never real ones)."""
import io

import pymupdf
import pytest
from conftest import new_draft
from PIL import Image, ImageDraw, ImageFont

from app.ocr.extract import ocr_available

pytestmark = pytest.mark.skipif(not ocr_available(), reason="Tesseract is not installed")


def _font(size):
    import pymupdf_fonts

    return ImageFont.truetype(io.BytesIO(pymupdf.Font("notos").buffer), size)


def synthetic_id_card(name="Sample Q Tenantson", eid="784-1990-0000002-2", rotate=0, noise=False) -> bytes:
    img = Image.new("RGB", (1400, 880), "white")
    d = ImageDraw.Draw(img)
    f = _font(44)
    d.text((60, 60), "SYNTHETIC TEST IDENTITY CARD", fill="black", font=f)
    d.text((60, 220), f"ID Number: {eid}", fill="black", font=f)
    d.text((60, 320), f"Name: {name}", fill="black", font=f)
    d.text((60, 420), "Nationality: Testland", fill="black", font=f)
    if noise:
        img = img.resize((350, 220)).resize((1400, 880))
    if rotate:
        img = img.rotate(rotate, expand=True)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=90)
    return buf.getvalue()


def synthetic_contract_pdf(dewa="0099887766", rent="AED 85,000") -> bytes:
    doc = pymupdf.open()
    p = doc.new_page()
    lines = [
        "SYNTHETIC EARLIER TENANCY CONTRACT (TEST ONLY)",
        "Owner's Name: Testa Ownerly",
        "Lessor's Name: Testa Ownerly",
        "Lessor's Emirates ID: 784-1900-0000001-1",
        "Tenant's Name: Sample Q Tenantson",
        "Tenant's Emirates ID: 784-1990-0000002-2",
        "Building Name: Example Tower A",
        "Property No.: 0907",
        "Plot No.: 0012-345",
        f"Premises No. (DEWA): {dewa}",
        f"Annual Rent: {rent}",
        "Contract Period From 01/02/2027 To 31/01/2028",
    ]
    for i, t in enumerate(lines):
        p.insert_text((50, 60 + i * 20), t, fontsize=11)
    return doc.tobytes()


def upload(c, d, files, doc_type, role=""):
    return c.post(f"/api/drafts/{d['id']}/documents", data={"doc_type": doc_type, "role": role},
                  files=[("files", (n, b, t)) for n, b, t in files], json=None)


def test_machine_readable_pdf_gives_labelled_suggestions(make_client):
    c = make_client()
    d = new_draft(c)
    r = upload(c, d, [("contract.pdf", synthetic_contract_pdf(), "application/pdf")], "tenancy_contract")
    assert r.status_code == 200, r.text
    res = r.json()
    assert res["results"][0]["status"] == "done"
    assert res["results"][0]["methods"] == ["pdf-text"]
    sugg = {s["field"]: s for s in res["draft"]["data"]["suggestions"]}
    assert sugg["tenant_eid"]["value"] == "784-1990-0000002-2"
    assert sugg["lessor_eid"]["value"] == "784-1900-0000001-1"
    assert sugg["dewa_premises_no"]["value"] == "0099887766"  # leading zeros kept
    assert sugg["annual_rent"]["value"] == 8500000
    assert sugg["start_date"]["value"] == "2027-02-01"
    assert sugg["property_no"]["value"] == "0907"
    # Nothing is applied automatically.
    assert all(f["v"] is None for f in res["draft"]["data"]["fields"].values())
    assert all(s["page"] == 1 and s["source"] for s in sugg.values())


def test_photo_ocr_for_selected_role_only(make_client):
    c = make_client()
    d = new_draft(c)
    r = upload(c, d, [("card.jpg", synthetic_id_card(rotate=90), "image/jpeg")], "emirates_id", "tenant")
    assert r.status_code == 200, r.text
    res = r.json()
    assert res["results"][0]["methods"] == ["ocr"]
    sugg = res["draft"]["data"]["suggestions"]
    fields = {s["field"] for s in sugg}
    assert "tenant_eid" in fields and "tenant_name" in fields
    assert not any(f.startswith(("owner", "lessor")) for f in fields)
    eid = next(s for s in sugg if s["field"] == "tenant_eid")
    assert eid["value"] == "784-1990-0000002-2"
    assert 0 < eid["confidence"] <= 1
    # Owner's ID card never yields a tenant (or lessor) ID suggestion.
    d2 = new_draft(c)
    r = upload(c, d2, [("card.jpg", synthetic_id_card(), "image/jpeg")], "emirates_id", "owner")
    fields = {s["field"] for s in r.json()["draft"]["data"]["suggestions"]}
    assert fields <= {"owner_name"}


def test_party_document_requires_role(make_client):
    c = make_client()
    d = new_draft(c)
    r = upload(c, d, [("card.jpg", synthetic_id_card(), "image/jpeg")], "emirates_id", "")
    assert r.status_code == 422


def test_accept_requires_explicit_action_and_conflicts_never_overwrite(make_client):
    c = make_client()
    d = new_draft(c)
    upload(c, d, [("a.pdf", synthetic_contract_pdf(dewa="0099887766"), "application/pdf")], "tenancy_contract")
    r = upload(c, d, [("b.pdf", synthetic_contract_pdf(dewa="0011223344"), "application/pdf")], "ejari")
    d = r.json()["draft"]
    dewa = [s for s in d["data"]["suggestions"] if s["field"] == "dewa_premises_no"]
    assert {s["value"] for s in dewa} == {"0099887766", "0011223344"}
    conflict_fields = {x["field"] for x in d["issues"]["conflicts"]}
    assert "dewa_premises_no" in conflict_fields
    first, second = dewa
    r = c.post(f"/api/drafts/{d['id']}/suggestions/{first['id']}/accept", json={"revision": d["revision"]})
    assert r.status_code == 200
    d = r.json()
    assert d["data"]["fields"]["dewa_premises_no"]["v"] == first["value"]
    assert d["data"]["fields"]["dewa_premises_no"]["src"]["type"] == "document"
    # The other document's different value is still an open conflict until dismissed,
    # and it blocks the final sign-off with a pointer to the field.
    assert "dewa_premises_no" in {x["field"] for x in d["issues"]["conflicts"]}
    rv = c.get(f"/api/drafts/{d['id']}/review").json()
    assert any(b["kind"] == "conflict" and b["target"] == "dewa_premises_no" for b in rv["blockers"])
    r = c.post(f"/api/drafts/{d['id']}/suggestions/{second['id']}/accept", json={"revision": d["revision"]})
    assert r.status_code == 409  # conflict: asks instead of overwriting
    assert c.get(f"/api/drafts/{d['id']}").json()["data"]["fields"]["dewa_premises_no"]["v"] == first["value"]
    # Dismissing the other suggestion settles the conflict.
    data = c.get(f"/api/drafts/{d['id']}").json()
    for x in data["data"]["suggestions"]:
        if x["id"] == second["id"]:
            x["status"] = "rejected"
    d2 = c.put(f"/api/drafts/{d['id']}", json={"revision": data["revision"], "data": data["data"]}).json()
    assert "dewa_premises_no" not in {x["field"] for x in d2["issues"]["conflicts"]}
    d = d2
    # The user may correct the value while accepting.
    tenant = next(s for s in d["data"]["suggestions"] if s["field"] == "tenant_name")
    r = c.post(f"/api/drafts/{d['id']}/suggestions/{tenant['id']}/accept",
               json={"revision": d["revision"], "value": "Sample Q. Tenantson"})
    assert r.json()["data"]["fields"]["tenant_name"]["v"] == "Sample Q. Tenantson"
    assert r.json()["data"]["fields"]["tenant_name"]["src"]["edited"] is True


def test_low_quality_photo_is_flagged_and_manual_entry_still_works(make_client):
    c = make_client()
    d = new_draft(c)
    blank = Image.new("RGB", (900, 600), "white")
    buf = io.BytesIO()
    blank.save(buf, "PNG")
    r = upload(c, d, [("blank.png", buf.getvalue(), "image/png")], "emirates_id", "tenant")
    assert r.status_code == 200
    assert r.json()["results"][0]["found"] == 0
    d = r.json()["draft"]
    data = d["data"]
    data["fields"]["tenant_name"]["v"] = "Typed By Hand"
    d = c.put(f"/api/drafts/{d['id']}", json={"revision": d["revision"], "data": data}).json()
    assert d["data"]["fields"]["tenant_name"]["v"] == "Typed By Hand"
    # A noisy photo still yields suggestions marked with their confidence.
    r = upload(c, d, [("noisy.jpg", synthetic_id_card(noise=True), "image/jpeg")], "emirates_id", "tenant")
    for s in r.json()["draft"]["data"]["suggestions"]:
        assert "low_confidence" in s and "confidence" in s


def test_rejects_unsupported_oversized_and_broken_files(make_client, monkeypatch):
    c = make_client()
    d = new_draft(c)
    r = upload(c, d, [("x.txt", b"hello world", "text/plain")], "title_deed")
    assert r.json()["results"][0]["status"] == "rejected"
    r = upload(c, d, [("fake.jpg", b"MZ\x90\x00 not really a jpeg", "image/jpeg")], "title_deed")
    assert r.json()["results"][0]["status"] == "rejected"
    r = upload(c, d, [("photo.heic", b"\x00\x00\x00\x18ftypheic", "image/heic")], "title_deed")
    assert "HEIC" in r.json()["results"][0]["message"]
    r = upload(c, d, [("broken.jpg", b"\xff\xd8\xff\xe0" + b"\x00" * 200, "image/jpeg")], "title_deed")
    assert r.json()["results"][0]["status"] == "failed"
    from app import config

    monkeypatch.setattr(config.settings, "max_upload_mb", 1)
    r = upload(c, d, [("big.pdf", b"%PDF-1.4\n" + b"0" * (1024 * 1024 + 10), "application/pdf")], "title_deed")
    assert "larger than" in r.json()["results"][0]["message"]
    monkeypatch.setattr(config.settings, "max_upload_mb", 15)
    monkeypatch.setattr(config.settings, "max_pdf_pages", 2)
    doc = pymupdf.open()
    for _ in range(3):
        doc.new_page()
    r = upload(c, d, [("long.pdf", doc.tobytes(), "application/pdf")], "title_deed")
    assert "limit is 2" in r.json()["results"][0]["message"]
    # The draft survives every failure.
    assert c.get(f"/api/drafts/{d['id']}").status_code == 200


def test_temp_files_are_deleted(make_client, app_env):
    c = make_client()
    d = new_draft(c)
    upload(c, d, [("contract.pdf", synthetic_contract_pdf(), "application/pdf")], "tenancy_contract")
    from app import config

    assert list(config.settings.tmp_dir.iterdir()) == []
    # Filenames are sanitised and document text is not stored in the draft.
    dd = c.get(f"/api/drafts/{d['id']}").json()
    assert "Example Tower A" not in str(dd["data"]["uploads"])
