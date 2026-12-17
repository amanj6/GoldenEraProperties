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


# --- the real (bilingual) tenancy form, read by position -----------------------------------

def _filled_form_pdf(blank=("tenant_email", "makani_no")) -> tuple[bytes, dict]:
    """Our own renderer fills the blank Dubai form with synthetic values: the same layout as a
    typing-centre copy. Returns the PDF and the values that were written."""
    from synthetic import filled_draft

    from app.pdf.render import render

    data = filled_draft()
    for k in blank:
        data["fields"][k] = {"v": None, "src": None}
    pdf = render(data, mode="print")
    pdf = pdf.pdf
    doc = pymupdf.open(stream=pdf, filetype="pdf")
    out = pymupdf.open()
    out.insert_pdf(doc, from_page=0, to_page=2)  # the three form pages, no addendum
    return out.tobytes(), {k: v["v"] for k, v in data["fields"].items()}


def _expected(values):
    from app.ocr.template_read import CURRENT

    return {k: v for k, v in values.items() if k in CURRENT.fields and v not in (None, "")}


def test_digital_tenancy_form_is_read_box_by_box(make_client):
    pdf, values = _filled_form_pdf()
    c = make_client()
    d = new_draft(c)
    r = upload(c, d, [("form.pdf", pdf, "application/pdf")], "tenancy_contract")
    assert r.status_code == 200, r.text
    sugg = {s["field"]: s for s in r.json()["draft"]["data"]["suggestions"]}
    expected = _expected(values)
    right = [k for k, v in expected.items() if k in sugg and sugg[k]["value"] == v]
    wrong = {k: (sugg[k]["value"], v) for k, v in expected.items() if k in sugg and sugg[k]["value"] != v}
    assert not wrong, wrong
    assert len(right) == len(expected), sorted(set(expected) - set(right))
    # Empty boxes stay empty: nothing invented, and no printed label read as a value.
    assert "tenant_email" not in sugg and "makani_no" not in sugg
    for s in sugg.values():
        assert s["match"] == "box" and "box of the tenancy form" in s["where"] and s["read"] == "digital text"
        assert s["confidence"] < 0.99  # a match, not a certainty


def test_page_that_is_not_the_form_uses_the_label_parser(make_client):
    c = make_client()
    d = new_draft(c)
    r = upload(c, d, [("old.pdf", synthetic_contract_pdf(), "application/pdf")], "tenancy_contract")
    sugg = r.json()["draft"]["data"]["suggestions"]
    assert any(s["field"] == "tenant_name" for s in sugg)
    assert all(s["match"] in ("label", "row", "pattern") for s in sugg)
    assert all(s["confidence"] <= 0.8 for s in sugg)  # never shown as near-certain


@pytest.mark.skipif(not ocr_available(), reason="Tesseract not installed")
def test_photo_of_the_tenancy_form_is_aligned_and_read(make_client):
    pdf, values = _filled_form_pdf()
    doc = pymupdf.open(stream=pdf, filetype="pdf")
    pix = doc[0].get_pixmap(dpi=200)
    img = Image.open(io.BytesIO(pix.tobytes("png"))).convert("L")
    # A slightly shifted, scaled, tilted and noisy "photo" of page 1.
    canvas = Image.new("L", (int(img.width * 1.1), int(img.height * 1.08)), 235)
    canvas.paste(img.resize((int(img.width * 0.97), int(img.height * 0.97))), (60, 45))
    canvas = canvas.rotate(0.6, fillcolor=235)
    import random

    rnd = random.Random(7)
    px = canvas.load()
    for _ in range(40000):
        x, y = rnd.randrange(canvas.width), rnd.randrange(canvas.height)
        px[x, y] = rnd.choice((180, 255))
    buf = io.BytesIO()
    canvas.save(buf, "JPEG", quality=80)
    c = make_client()
    d = new_draft(c)
    r = upload(c, d, [("photo.jpg", buf.getvalue(), "image/jpeg")], "tenancy_contract")
    assert r.status_code == 200, r.text
    from app.ocr.template_read import CURRENT

    sugg = r.json()["draft"]["data"]["suggestions"]
    by = {s["field"]: s for s in sugg}
    page1 = {k: v for k, v in _expected(values).items() if CURRENT.fields[k].page == 0}
    right = [k for k, v in page1.items() if k in by and by[k]["value"] == v]
    print({k: (by[k]["snippet"], by[k]["confidence"], by[k]["value"] == page1.get(k)) for k in by})
    assert all(s["match"] == "box" for s in sugg), "the photo should line up with the form"
    assert len(right) >= 0.6 * len(page1), (len(right), len(page1))
    # Blank boxes still give nothing, even through OCR noise.
    assert "tenant_email" not in by and "makani_no" not in by
    assert all(s["read"] == "photo or scan" for s in sugg)


def _text_pdf(lines: list[str], two_columns: bool = False) -> bytes:
    doc = pymupdf.open()
    p = doc.new_page()
    for i, t in enumerate(lines):
        if two_columns and "|" in t:
            a, b = t.split("|")
            p.insert_text((50, 60 + i * 20), a.strip(), fontsize=10)
            p.insert_text((320, 60 + i * 20), b.strip(), fontsize=10)
        else:
            p.insert_text((50, 60 + i * 20), t, fontsize=10)
    return doc.tobytes()


@pytest.mark.parametrize("doc_type,lines,expected,absent", [
    ("ejari", ["SYNTHETIC EJARI CERTIFICATE (TEST ONLY)", "Tenant Name: Sample Q Tenantson | Owner Name: Testa Ownerly",
               "Contract Start Date: 01/02/2027 | Contract End Date: 31/01/2028", "Annual Rent: AED 85,000",
               "Property Usage: Residential", "Building Name: Example Tower A | Unit No: 0907"],
     {"tenant_name": "Sample Q Tenantson", "owner_name": "Testa Ownerly", "start_date": "2027-02-01",
      "end_date": "2028-01-31", "annual_rent": 8500000, "property_usage": "residential", "building_name": "Example Tower A",
      "property_no": "0907"}, {"security_deposit", "tenant_eid"}),
    ("title_deed", ["SYNTHETIC TITLE DEED (TEST ONLY)", "Owners and their shares: Testa Ownerly (100%)",
                    "Plot No: 0012-345 | Building Name: Example Tower A", "Property No: 0907 | Area in sq meters: 85.47",
                    "Community: Sample District"],
     {"plot_no": "0012-345", "building_name": "Example Tower A", "property_no": "0907", "area_sqm": "85.47",
      "location": "Sample District"}, {"tenant_name", "annual_rent", "makani_no"}),
])
def test_other_document_layouts(make_client, doc_type, lines, expected, absent):
    c = make_client()
    for two in (False, True):
        d = new_draft(c)
        r = upload(c, d, [("doc.pdf", _text_pdf(lines, two), "application/pdf")], doc_type)
        assert r.status_code == 200, r.text
        sugg = {s["field"]: s for s in r.json()["draft"]["data"]["suggestions"]}
        for k, v in expected.items():
            assert k in sugg and sugg[k]["value"] == v, (two, k, sugg.get(k, {}).get("value"))
        assert not (absent & set(sugg)), "nothing invented for fields the document doesn't have"
        assert all(s["confidence"] <= 0.8 and s["where"] for s in sugg.values())


def test_passport_name_comes_from_the_machine_readable_lines(make_client):
    pdf = _text_pdf(["SYNTHETIC PASSPORT (TEST ONLY)", "Surname / Given names shown in the photo page",
                     "P<XXXTENANTSON<<SAMPLE<Q<<<<<<<<<<<<<<<<<<<<<<<<",
                     "X000000004XXX9001014M3001014<<<<<<<<<<<<<<02"])
    c = make_client()
    d = new_draft(c)
    r = upload(c, d, [("pp.pdf", pdf, "application/pdf")], "passport", "tenant")
    sugg = {s["field"]: s for s in r.json()["draft"]["data"]["suggestions"]}
    assert sugg["tenant_name"]["value"] == "SAMPLE Q TENANTSON"
    assert sugg["tenant_name"]["match"] == "mrz" and "machine-readable" in sugg["tenant_name"]["where"]
    assert set(sugg) == {"tenant_name", "tenant_eid"}
    assert sugg["tenant_eid"]["value"] == "X00000000" and sugg["tenant_eid"]["id_type"] == "other"


# --- passports and ID cards from any country; English only -------------------------------

def _td3(number="N1234567", nat="IND", surname="TENANTSON", given="SAMPLE<Q"):
    from app.ocr.mrz import check_digit as cd

    l1 = (f"P<{nat}{surname}<<{given}" + "<" * 44)[:44]
    num = (number + "<" * 9)[:9]
    birth, expiry = "900101", "300101"
    l2 = f"{num}{cd(num)}{nat}{birth}{cd(birth)}M{expiry}{cd(expiry)}" + "<" * 14 + "0"
    return l1, (l2 + "0")[:44]


def test_mrz_check_digits_correct_ocr_mistakes():
    from app.ocr import mrz

    l1, l2 = _td3()
    good = mrz.find([l1, l2])
    assert good["number"] == "N1234567" and good["number_ok"] and good["checks_ok"]
    assert mrz.full_name(good) == "SAMPLE Q TENANTSON" and mrz.country(good["issuer"]) == "India"
    # OCR read the zero-free number's 1 as I and the birth date's 0 as O: the check digits fix both.
    bad = mrz.find([l1, l2.replace("N1234567", "NI234567", 1).replace("900101", "9OO101", 1)])
    assert bad["number"] == "N1234567" and bad["number_ok"] and bad["birth"] == "900101"
    # A number that no single fix can explain is reported as unchecked, never guessed.
    worse = mrz.find([l1, l2.replace("N1234567", "N9934567", 1)])
    assert not worse["number_ok"]


def test_foreign_passport_fills_number_type_and_country(make_client):
    l1, l2 = _td3()
    c = make_client()
    d = new_draft(c)
    r = upload(c, d, [("pp.pdf", _text_pdf(["SYNTHETIC PASSPORT (TEST ONLY)", l1, l2]), "application/pdf")],
               "passport", "tenant")
    data = r.json()["draft"]
    s = next(x for x in data["data"]["suggestions"] if x["field"] == "tenant_eid")
    assert (s["value"], s["id_type"], s["id_doc"], s["id_country"]) == ("N1234567", "other", "passport", "India")
    assert s["confidence"] >= 0.85
    r = c.post(f"/api/drafts/{d['id']}/suggestions/{s['id']}/accept", json={"revision": data["revision"]})
    assert r.status_code == 200, r.text
    p = r.json()["data"]["parties"]
    assert (p["tenant_id_type"], p["tenant_id_doc"], p["tenant_id_country"]) == ("other", "passport", "India")
    rv = c.get(f"/api/drafts/{d['id']}/review").json()
    item = next(i for i in rv["items"] if i["key"] == "f:tenant_eid")
    assert item["label"] == "Tenant's passport / ID no." and item["value"] == "Passport N1234567 (India)"
    assert not any(b["target"] == "tenant_eid" for b in rv["blockers"])


def test_emirates_id_back_machine_readable_lines(make_client):
    from app.ocr.mrz import check_digit as cd

    doc = "123456789"
    l1 = (f"ILARE{doc}{cd(doc)}784199000000022" + "<" * 30)[:30]
    l2 = (f"900101{cd('900101')}M300101{cd('300101')}IND" + "<" * 30)[:29] + "0"
    l3 = ("TENANTSON<<SAMPLE<Q" + "<" * 30)[:30]
    c = make_client()
    d = new_draft(c)
    r = upload(c, d, [("eid.pdf", _text_pdf(["SYNTHETIC ID CARD BACK (TEST ONLY)", l1, l2, l3]), "application/pdf")],
               "emirates_id", "tenant")
    sugg = {s["field"]: s for s in r.json()["draft"]["data"]["suggestions"]}
    assert sugg["tenant_eid"]["value"] == "784-1990-0000002-2" and sugg["tenant_eid"]["id_type"] == "emirates_id"
    assert sugg["tenant_name"]["value"] == "SAMPLE Q TENANTSON"


def test_other_country_id_number_checked_and_printed(make_client):
    from app import domain

    assert domain.validate_field("tenant_eid", "784-1990-0000002-2") is None
    assert domain.validate_field("tenant_eid", "N1234567") is not None  # not an Emirates ID
    assert domain.validate_field("tenant_eid", "N1234567", "other") is None
    assert domain.validate_field("tenant_eid", "١٢٣٤٥٦٧", "other") is not None  # English only


def test_only_english_text_is_kept(make_client):
    from app.ocr import parsers
    from app.ocr.worker import english_only

    assert english_only("Tenant Name الاسم Sample Tenantson") == "Tenant Name Sample Tenantson"
    assert english_only("اسم المستأجر") == ""
    assert parsers._clean_value("tenant_name", "سامبل") is None
    assert parsers._clean_value("tenant_name", "Sample Tenantson سامبل") == "Sample Tenantson"


def test_emirates_id_number_with_ocr_letter_mistakes():
    from app.ocr.parsers import normalise_eid

    assert normalise_eid("ID Number 784-I99O-OOOOOO2-2") == "784-1990-0000002-2"
    assert normalise_eid("Card 7B4 1990 0000002 2") == "784-1990-0000002-2"


def mixed_form_pdf(as_images=("tenant_name", "tenant_eid", "annual_rent", "premises_no")) -> tuple[bytes, dict, list]:
    """The digital form, but some typed values replaced by pictures of the same text (as when a
    value is pasted in or scanned): digital text everywhere else. Synthetic values only."""
    from app.ocr.template_read import CURRENT

    pdf, values = _filled_form_pdf()
    doc = pymupdf.open(stream=pdf, filetype="pdf")
    swapped = []
    for key in as_images:
        box = CURRENT.fields.get(key)
        if box is None or values.get(key) in (None, ""):
            continue
        page = doc[box.page]
        area = pymupdf.Rect(box.x0, box.line_y - 13, box.x1, box.line_y + 3)
        words = [w for w in page.get_text("words") if area.contains(pymupdf.Rect(w[:4]).tl + (0.5, 0.5))]
        if not words:
            continue
        text = " ".join(w[4] for w in words)
        r = pymupdf.Rect(min(w[0] for w in words), min(w[1] for w in words),
                         max(w[2] for w in words), max(w[3] for w in words))
        page.add_redact_annot(r)
        page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE)
        # A picture of the same text, at 300 dpi.
        k = 300 / 72
        font = _font(int(r.height * k * 0.8))
        img = Image.new("L", (int(font.getlength(text)) + 24, int(r.height * k) + 12), 255)
        ImageDraw.Draw(img).text((10, 4), text, fill=0, font=font)
        buf = io.BytesIO()
        img.save(buf, "PNG")
        page.insert_image(pymupdf.Rect(r.x0 - 2.4, r.y0 - 1.4, r.x0 - 2.4 + img.width / k, r.y0 - 1.4 + img.height / k),
                          stream=buf.getvalue())
        swapped.append(key)
    return doc.tobytes(), values, swapped


def _ocr_words_read(pdf: bytes) -> str:
    """For a failure message: the words OCR read from the pictures (synthetic test data only), so a
    failure on another computer shows what Tesseract actually saw there."""
    from app.ocr.extract import run_extraction

    out = run_extraction(pdf, "pdf")
    words = [f"{w[4]}({w[5]:.2f})" for p in out.get("pages", []) for w in p.get("words", []) if w[5] < 1.0]
    return "OCR words: " + " ".join(words) if words else f"No OCR words; result: {str(out)[:300]}"


def test_mixed_pdf_reads_values_that_are_pictures(make_client):
    pdf, values, swapped = mixed_form_pdf()
    assert len(swapped) >= 3
    c = make_client()
    d = new_draft(c)
    r = upload(c, d, [("mixed.pdf", pdf, "application/pdf")], "tenancy_contract")
    assert r.status_code == 200, r.text
    sugg = {s["field"]: s for s in r.json()["draft"]["data"]["suggestions"]}
    expected = _expected(values)
    for key in swapped:
        assert key in sugg, f"{key} was a picture and wasn't read"
        if sugg[key]["value"] != expected[key]:
            pytest.fail(f"{key}: got {sugg[key]['value']!r}, expected {expected[key]!r}. "
                        f"Note: {sugg[key].get('note')!r}. {_ocr_words_read(pdf)}")
        assert sugg[key]["read"] == "picture inside the PDF"
    # Digital values are still read exactly, and are labelled as digital text.
    digital = [k for k in expected if k not in swapped]
    assert all(sugg[k]["value"] == expected[k] and sugg[k]["read"] == "digital text" for k in digital if k in sugg)
    assert len([k for k in digital if k in sugg]) >= 0.9 * len(digital)
    assert "tenant_email" not in sugg and "makani_no" not in sugg
