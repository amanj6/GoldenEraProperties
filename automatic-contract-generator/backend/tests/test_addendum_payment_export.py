"""Acceptance 6, 7 and 8: addendum content, payment, exports and incomplete drafts."""
import io

import pymupdf
from conftest import confirm_all, new_draft
from docx import Document
from synthetic import filled_draft

from app import domain
from app.clauses import LIBRARY, clause_from_library, render_clause
from app.pdf import render
from app.pdf.docx_export import build_docx

RISKY = ["evict", "cancellation receipt", "cancellation certificate", "vacate immediately", "three months",
         "immediately vacate", "personal use"]


def pdf_text(pdf: bytes) -> list[str]:
    return [p.get_text() for p in pymupdf.open(stream=pdf, filetype="pdf")]


def test_library_has_no_risky_defaults_or_preset_amounts():
    for c in LIBRARY:
        low = c["text"].lower()
        assert not any(r in low for r in RISKY), c["key"]
        assert "500" not in c["text"] and "750" not in c["text"] and "1,500" not in c["text"]
        assert "60 days" not in low and "two months" not in low
    viewings = next(c for c in LIBRARY if c["key"] == "viewings")
    assert viewings["text"] == "{{reviewed_viewing_wording}}" and not viewings["default"]
    ejari = next(c for c in LIBRARY if c["key"] == "ejari_fees")
    assert ejari["text"] == "{{reviewed_ejari_wording}}" and not ejari["default"]


def test_defaults_render_without_risky_language():
    data = filled_draft()
    for t in pdf_text(render.render(data, "print").pdf)[3:]:
        low = t.lower()
        assert not any(r in low for r in RISKY)


def test_clause_with_unknown_values_cannot_be_confirmed(make_client):
    c = make_client()
    data = filled_draft()
    data["clauses"].append(clause_from_library("maintenance_threshold", included=True))
    data["clauses"].append(clause_from_library("renewal_fee", included=True))
    d = new_draft(c, data)
    mt = next(x for x in d["data"]["clauses"] if x["key"] == "maintenance_threshold" and x["included"])
    r = c.post(f"/api/drafts/{d['id']}/confirm", json={"revision": d["revision"], "clauses": [mt["id"]]})
    assert r.status_code == 422 and "Threshold per item" in r.json()["detail"]
    assert any(p["clause"] == mt["id"] for p in d["issues"]["clauses"])
    # Fill the deal-specific variables: the text updates consistently.
    data = d["data"]
    for x in data["clauses"]:
        if x["key"] == "maintenance_threshold":
            x["vars"] = {"threshold": "1,000", "below_payer": "Tenant", "above_payer": "Landlord", "labour": "excluded"}
        if x["key"] == "renewal_fee":
            x["vars"] = {"renewal_fee": "1,250", "renewal_fee_payer": "tenant"}
    d = c.put(f"/api/drafts/{d['id']}", json={"revision": d["revision"], "data": data}).json()
    mt = next(x for x in d["data"]["clauses"] if x["key"] == "maintenance_threshold" and x["included"])
    text, missing = render_clause(mt, d["data"])
    assert not missing
    assert text.count("AED 1,000") == 2 and "(excluding labour charges)" in text
    rf = next(x for x in d["data"]["clauses"] if x["key"] == "renewal_fee" and x["included"])
    assert render_clause(rf, d["data"])[0].startswith("AED 1,250 will be paid by the tenant")
    # Renewal fee is separate from rent and deposit.
    assert d["data"]["fields"]["security_deposit"]["v"] == 425000
    assert d["data"]["fields"]["annual_rent"]["v"] == 8500000


def test_furnished_and_unfurnished_with_inventory_and_unknown_providers():
    furnished = filled_draft(furnished=True)
    pages = pdf_text(render.render(furnished, "print").pdf)
    add = "\n".join(pages[3:])
    assert "property is furnished" in add
    assert "Sofa, three-seat" in add and "Inventory" in add
    # Unfurnished unit can still list fixtures.
    unf = filled_draft(furnished=False)
    unf["inventory"] = {"include": True, "items": [{"id": "x", "item": "Built-in oven", "qty": 1, "condition": "Working"}]}
    add = "\n".join(pdf_text(render.render(unf, "print").pdf)[3:])
    assert "property is unfurnished" in add and "Built-in oven" in add
    # Unknown furnishing: the clause can't silently claim either status.
    unk = filled_draft()
    unk["property"]["furnishing"] = "unknown"
    furn_clause = next(c for c in unk["clauses"] if c["key"] == "furnishing")
    text, missing = render_clause(furn_clause, unk)
    assert missing and "[Furnishing status (from Property)]" in text
    # No provider name is inserted that the user didn't enter.
    add = "\n".join(pdf_text(render.render(filled_draft(), "print").pdf)[3:])
    for provider in ("DEWA", "Empower", "Etisalat", "Lootah", " du "):
        assert provider not in add
    # No handover is asserted.
    assert "handed over to the tenant on" not in add.lower()


def test_long_addendum_paginates_with_signature_block_on_every_page():
    data = filled_draft(long_addendum=True)
    res = render.render(data, "print")
    assert res.addendum_pages >= 3
    doc = pymupdf.open(stream=res.pdf, filetype="pdf")
    for i in range(3, doc.page_count):
        t = doc[i].get_text()
        assert "Tenant Signature" in t and "Lessor's Signature" in t
        assert f"Addendum page {i - 2} of {res.addendum_pages}" in t
        # Body text never runs into the signature block.
        sig_top = render.SIG_TOP
        for b in doc[i].get_text("dict")["blocks"]:
            for line in b.get("lines", []):
                txt = "".join(s["text"] for s in line["spans"])
                if "Synthetic long clause" in txt:
                    assert line["bbox"][3] <= sig_top
    # Page 3 note mentions the addendum only because one exists, and fits.
    p3 = doc[2].get_text()
    assert "See the attached addendum" in p3
    # Editable version paginates the same way and keeps clause fields per page part.
    e = pymupdf.open(stream=render.render(data, "editable").pdf, filetype="pdf")
    names = [w.field_name for p in e for w in p.widgets()]
    assert any(n.endswith("_part2") for n in names)


def test_page3_modes():
    data = filled_draft()
    data["page3"] = {"mode": "lines", "lines": ["Synthetic short term one.", "", "", "", ""]}
    assert "Synthetic short term one." in pdf_text(render.render(data, "print").pdf)[2]
    data["page3"]["lines"][1] = "x" * 200
    try:
        render.render(data, "print")
        raise AssertionError("expected a fit error")
    except render.LayoutError as e:
        assert e.issues[0].field == "page3_line_2"
    data = filled_draft(furnished=False)
    for c in data["clauses"]:
        c["included"] = False
    assert not render.has_addendum(data)
    res = render.render(data, "print")
    assert res.pages == 3 and "See the attached addendum" not in pdf_text(res.pdf)[2]


def test_payment_mode_amounts_independent_and_no_manufactured_schedule():
    assert domain.payment_text({"method": "cheques", "cheque_count": 8}) == "8 cheques"
    assert domain.payment_text({"method": "cheques", "cheque_count": 1}) == "1 cheque"
    assert domain.payment_text({"method": "bank_transfer"}) == "Bank transfer"
    assert domain.payment_text({"method": "custom", "custom_text": "As agreed"}) == "As agreed"
    data = filled_draft()
    data["fields"]["payment_mode"]["v"] = "8 cheques"
    data["payment"]["schedule"] = [{"date": "2027-02-01", "amount": 1062500, "note": "Synthetic"}]
    pages = pdf_text(render.render(data, "print").pdf)
    assert "8 cheques" in pages[0]
    # Rent and contract value printed as entered, independently.
    assert "AED 85,000" in pages[0] and "AED 90,000.50" in pages[0]
    joined = "\n".join(pages)
    assert "Payment schedule" not in joined  # only when explicitly selected
    for word in ("commission", "VAT", "agency fee", "invoice"):
        assert word.lower() not in joined.lower()
    data["payment"]["schedule_in_addendum"] = True
    joined = "\n".join(pdf_text(render.render(data, "print").pdf))
    assert "Payment schedule" in joined and "AED 10,625" in joined


def test_incomplete_draft_needs_explicit_choice_and_is_marked(make_client):
    c = make_client()
    data = filled_draft()
    data["fields"]["tenant_eid"]["v"] = None
    d = new_draft(c, data)
    r = c.post(f"/api/drafts/{d['id']}/export/print", json={})
    assert r.status_code == 409
    missing = r.json()["detail"]["issues"]["missing"]
    assert any(m["field"] == "tenant_eid" for m in missing)
    r = c.post(f"/api/drafts/{d['id']}/export/print", json={"allow_incomplete": True})
    assert r.status_code == 200
    assert r.headers["x-filename"].startswith("INCOMPLETE-DRAFT_")
    pages = pdf_text(r.content)
    assert all("INCOMPLETE DRAFT" in t for t in pages)
    # The missing ID is left blank, not invented.
    assert "784-1990-0000002-2" not in pages[0]


def test_complete_export_all_formats_and_docx_is_editable(make_client):
    c = make_client()
    d = confirm_all(c, new_draft(c, filled_draft()))
    for kind, ctype in (("print", "application/pdf"), ("editable", "application/pdf"),
                        ("docx", "application/vnd.openxmlformats")):
        r = c.post(f"/api/drafts/{d['id']}/export/{kind}", json={})
        assert r.status_code == 200, (kind, r.text)
        assert r.headers["content-type"].startswith(ctype)
        assert "784" not in r.headers["content-disposition"]
        assert r.headers["cache-control"] == "no-store"
        if kind != "docx":
            assert not any("INCOMPLETE" in t for t in pdf_text(r.content))
    doc = Document(io.BytesIO(r.content))
    body = "\n".join(p.text for p in doc.paragraphs)
    assert "ADDENDUM TO TENANCY CONTRACT" in body and "AED 4,250 Security Deposit" in body
    assert "Tenant signature" in doc.sections[0].footer.paragraphs[0].text
    # Editable: it is a real .docx that can be changed and saved.
    doc.paragraphs[0].text = "Edited by a person"
    buf = io.BytesIO()
    doc.save(buf)
    assert Document(io.BytesIO(buf.getvalue())).paragraphs[0].text == "Edited by a person"
    # Preview covers every page.
    r = c.post(f"/api/drafts/{d['id']}/preview", json={})
    assert len(r.json()["pages"]) == 3 + r.json()["addendum_pages"]


def test_no_ejari_registration_or_sale_claims():
    data = filled_draft()
    joined = "\n".join(pdf_text(render.render(data, "print").pdf)[3:]).lower()
    assert "registered with ejari" not in joined and "ejari certificate" not in joined
    import pytest

    with pytest.raises(ValueError):
        domain.empty_draft("sale")


def test_regeneration_uses_clean_template_each_time(make_client):
    c = make_client()
    d = confirm_all(c, new_draft(c, filled_draft()))
    a = c.post(f"/api/drafts/{d['id']}/export/print", json={}).content
    data = d["data"]
    data["fields"]["tenant_phone"]["v"] = "+971 55 777 7777"
    d = c.put(f"/api/drafts/{d['id']}", json={"revision": d["revision"], "data": data}).json()
    d = confirm_all(c, d)
    b = c.post(f"/api/drafts/{d['id']}/export/print", json={}).content
    tb = pdf_text(b)[0]
    assert "+971 55 777 7777" in tb and "+971 55 000 0002" not in tb
    assert pdf_text(a)[0].count("+971") == pdf_text(b)[0].count("+971")


def test_docx_marks_incomplete():
    data = filled_draft()
    doc = Document(io.BytesIO(build_docx(data, draft_watermark=True)))
    assert "INCOMPLETE DRAFT" in doc.paragraphs[0].text
