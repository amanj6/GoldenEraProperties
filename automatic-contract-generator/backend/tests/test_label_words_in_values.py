"""Values that contain words which look like form labels (Tenant, Owner, Property, Building ...)
are kept whole; a genuinely separate label on the same line still ends the value.
Synthetic names only."""
import io

import pymupdf
import pytest
from conftest import new_draft

from app.ocr.extract import ocr_available
from app.ocr.parsers import _strip_next_label

LABELLY = {
    "tenant_name": "Dummy O'Neil Tenant",
    "owner_name": "Owner Properties Holding LLC",
    "lessor_name": "Tenant Owner Building Trading LLC",
    "building_name": "Property Tower Owner Residence",
    "location": "Tenant Gardens",
}


@pytest.mark.parametrize("raw,want", [
    ("Dummy O'Neil Tenant", "Dummy O'Neil Tenant"),
    ("Owner Properties Holding LLC", "Owner Properties Holding LLC"),
    ("Property Tower", "Property Tower"),
    ("Sample Building Contracting", "Sample Building Contracting"),
    ("Annual Plot Ventures", "Annual Plot Ventures"),
    # A separate label on the same line still ends the value.
    ("Sample Q Tenantson Owner Name: Testa Ownerly", "Sample Q Tenantson"),
    ("Sample Q Tenantson | Owner Name Testa Ownerly", "Sample Q Tenantson"),
    ("Dummy O'Neil Tenant  Nationality: Testland", "Dummy O'Neil Tenant"),
    ("Property Tower Location: Sample District", "Property Tower"),
    ("Owner Properties LLC Building Name Example Tower A", "Owner Properties LLC"),
])
def test_only_a_real_label_ends_a_value(raw, want):
    assert _strip_next_label(raw) == want


def _text_pdf(lines):
    doc = pymupdf.open()
    p = doc.new_page()
    for i, t in enumerate(lines):
        if "|" in t:
            a, b = t.split("|")
            p.insert_text((50, 60 + i * 20), a.strip(), fontsize=10)
            p.insert_text((320, 60 + i * 20), b.strip(), fontsize=10)
        else:
            p.insert_text((50, 60 + i * 20), t, fontsize=10)
    return doc.tobytes()


def _upload(c, pdf, doc_type, role=""):
    d = new_draft(c)
    r = c.post(f"/api/drafts/{d['id']}/documents", data={"doc_type": doc_type, "role": role},
               files=[("files", ("doc.pdf", pdf, "application/pdf"))])
    assert r.status_code == 200, r.text
    return {s["field"]: s["value"] for s in r.json()["draft"]["data"]["suggestions"]}


def test_label_parser_keeps_names_with_label_words(make_client):
    c = make_client()
    lines = ["SYNTHETIC EJARI CERTIFICATE (TEST ONLY)",
             f"Tenant Name: {LABELLY['tenant_name']} | Owner Name: {LABELLY['owner_name']}",
             f"Building Name: {LABELLY['building_name']} | Unit No: 0907",
             f"Location: {LABELLY['location']}"]
    got = _upload(c, _text_pdf(lines), "ejari")
    for k in ("tenant_name", "owner_name", "building_name", "location"):
        assert got.get(k) == LABELLY[k], (k, got.get(k))
    assert got.get("property_no") == "0907"
    # Same, all on one line with single spaces (as OCR often joins two columns).
    one = [f"Tenant Name: {LABELLY['tenant_name']} Owner Name: {LABELLY['owner_name']}"]
    got = _upload(c, _text_pdf(one), "ejari")
    assert got.get("tenant_name") == LABELLY["tenant_name"] and got.get("owner_name") == LABELLY["owner_name"]


def test_id_card_name_with_label_words(make_client):
    c = make_client()
    pdf = _text_pdf(["SYNTHETIC TEST IDENTITY CARD", "ID Number: 784-1990-0000002-2",
                     "Name: Sample Owner Tenant", "Nationality: Testland"])
    got = _upload(c, pdf, "emirates_id", "tenant")
    assert got["tenant_name"] == "Sample Owner Tenant"


def test_tenancy_form_boxes_keep_names_with_label_words(make_client):
    """The form is read box by box; names that repeat the form's own label words stay whole."""
    from synthetic import filled_draft

    from app.pdf.render import render

    data = filled_draft()
    for k, v in LABELLY.items():
        data["fields"][k] = {"v": v, "src": {"type": "manual"}}
    doc = pymupdf.open(stream=render(data, mode="print").pdf, filetype="pdf")
    out = pymupdf.open()
    out.insert_pdf(doc, from_page=0, to_page=0)
    got = _upload(make_client(), out.tobytes(), "tenancy_contract")
    for k, v in LABELLY.items():
        assert got.get(k) == v, (k, got.get(k))


@pytest.mark.skipif(not ocr_available(), reason="Tesseract is not installed")
def test_photo_of_an_id_card_with_label_words_in_the_name(make_client):
    from PIL import Image, ImageDraw, ImageFont

    font = ImageFont.truetype(io.BytesIO(pymupdf.Font("notos").buffer), 44)
    img = Image.new("RGB", (1400, 700), "white")
    d = ImageDraw.Draw(img)
    for i, t in enumerate(["SYNTHETIC TEST IDENTITY CARD", "ID Number: 784-1990-0000002-2",
                           "Name: Dummy O'Neil Tenant", "Nationality: Testland"]):
        d.text((60, 60 + i * 120), t, fill="black", font=font)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=90)
    c = make_client()
    dr = new_draft(c)
    r = c.post(f"/api/drafts/{dr['id']}/documents", data={"doc_type": "emirates_id", "role": "tenant"},
               files=[("files", ("id.jpg", buf.getvalue(), "image/jpeg"))])
    got = {s["field"]: s["value"] for s in r.json()["draft"]["data"]["suggestions"]}
    assert got["tenant_name"] == "Dummy O'Neil Tenant"


@pytest.mark.parametrize("read,want", [
    ("2-0000002-1990-784", "784-1990-0000002-2"),  # read right to left (seen with Tesseract on Intel/AMD)
    ("784-1990-0000002-2", "784-1990-0000002-2"),
    ("2 - 0000002 - 1990 - 784", "784-1990-0000002-2"),
    ("2-0000002-1990-7845", None),  # not the exact reversed shape: refused, never guessed
    ("12-0000002-1990-784", None),
    ("2-000002-1990-784", None),
])
def test_emirates_id_read_right_to_left_is_put_back_in_order(read, want):
    """Made-up numbers. Only the group order is fixed; no digit is changed or invented."""
    from app.ocr.parsers import normalise_eid

    assert normalise_eid(read) == want
