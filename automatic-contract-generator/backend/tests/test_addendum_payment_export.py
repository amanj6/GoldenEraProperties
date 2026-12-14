"""Acceptance 6, 7 and 8: addendum content, payment, exports and incomplete drafts."""
import io

import pymupdf
from conftest import new_draft, review, sign_off
from docx import Document
from synthetic import filled_draft

from app import domain
from app.clauses import LIBRARY, VAR_RE, clause_from_library, render_clause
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


def test_clause_with_unknown_values_blocks_signoff(make_client):
    c = make_client()
    data = filled_draft()
    data["clauses"].append(clause_from_library("maintenance_threshold", included=True))
    data["clauses"].append(clause_from_library("renewal_fee", included=True))
    d = new_draft(c, data)
    mt = next(x for x in d["data"]["clauses"] if x["key"] == "maintenance_threshold" and x["included"])
    assert any(p["clause"] == mt["id"] for p in d["issues"]["clauses"])
    rv = review(c, d)
    blk = next(b for b in rv["blockers"] if b["target"] == f"clause:{mt['id']}")
    assert "Threshold per item" in blk["message"]
    r = c.post(f"/api/drafts/{d['id']}/signoff", json={"revision": rv["revision"], "review_hash": rv["review_hash"]})
    assert r.status_code == 409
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
    assert render_clause(rf, d["data"])[0].startswith("The tenant will pay AED 1,250 in administration charges")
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
    blockers = r.json()["detail"]["blockers"]
    assert any(b["target"] == "tenant_eid" and b["kind"] == "missing" for b in blockers)
    r = c.post(f"/api/drafts/{d['id']}/export/print", json={"allow_incomplete": True})
    assert r.status_code == 200
    assert r.headers["x-filename"].startswith("INCOMPLETE-DRAFT_")
    pages = pdf_text(r.content)
    assert all("INCOMPLETE DRAFT" in t for t in pages)
    # The missing ID is left blank, not invented.
    assert "784-1990-0000002-2" not in pages[0]


def test_complete_export_all_formats_and_docx_is_editable(make_client):
    c = make_client()
    d = sign_off(c, new_draft(c, filled_draft()))
    for kind, ctype in (("print", "application/pdf"), ("editable", "application/pdf"),
                        ("docx", "application/vnd.openxmlformats")):
        r = c.post(f"/api/drafts/{d['id']}/export/{kind}", json={"revision": d["revision"]})
        assert r.status_code == 200, (kind, r.text)
        assert r.headers["content-type"].startswith(ctype)
        assert "784" not in r.headers["content-disposition"]
        assert r.headers["cache-control"] == "no-store"
        if kind != "docx":
            assert not any("INCOMPLETE" in t for t in pdf_text(r.content))
    doc = Document(io.BytesIO(r.content))
    body = "\n".join(p.text for p in doc.paragraphs)
    assert "ADDENDUM TO TENANCY CONTRACT" in body and "security deposit of AED 4,250" in body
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


def test_complete_but_not_signed_off_is_not_final(make_client):
    c = make_client()
    d = new_draft(c, filled_draft())
    # Nothing missing, but nobody has signed it off: no final download.
    r = c.post(f"/api/drafts/{d['id']}/export/print", json={"revision": d["revision"]})
    assert r.status_code == 409 and "Confirm the final review" in r.json()["detail"]["message"]
    # A look at the pages before signing off is fine (no download, no watermark).
    r = c.post(f"/api/drafts/{d['id']}/preview", json={"revision": d["revision"]})
    assert r.status_code == 200 and not r.json()["incomplete"] and not r.json()["signed"]
    # After sign-off, an export for an older revision than the current one is refused.
    d = sign_off(c, d)
    r = c.post(f"/api/drafts/{d['id']}/export/print", json={"revision": d["revision"] - 1})
    assert r.status_code == 409
    # All three outputs carry the same version stamp and the "not synced back" note.
    stamps = set()
    for kind in ("print", "editable"):
        r = c.post(f"/api/drafts/{d['id']}/export/{kind}", json={"revision": d["revision"]})
        meta = pymupdf.open(stream=r.content, filetype="pdf").metadata
        assert "not copied back" in meta["subject"]
        stamps.add(meta["keywords"])
    r = c.post(f"/api/drafts/{d['id']}/export/docx", json={"revision": d["revision"]})
    cp = Document(io.BytesIO(r.content)).core_properties
    assert "not copied back" in cp.comments
    stamps.add(cp.keywords)
    assert len(stamps) == 1 and f"Draft version {d['revision']}, signed off" in stamps.pop()


def test_regeneration_uses_clean_template_each_time(make_client):
    c = make_client()
    d = sign_off(c, new_draft(c, filled_draft()))
    a = c.post(f"/api/drafts/{d['id']}/export/print", json={}).content
    data = d["data"]
    data["fields"]["tenant_phone"]["v"] = "+971 55 777 7777"
    d = c.put(f"/api/drafts/{d['id']}", json={"revision": d["revision"], "data": data}).json()
    d = sign_off(c, d)
    b = c.post(f"/api/drafts/{d['id']}/export/print", json={}).content
    tb = pdf_text(b)[0]
    assert "+971 55 777 7777" in tb and "+971 55 000 0002" not in tb
    assert pdf_text(a)[0].count("+971") == pdf_text(b)[0].count("+971")


def test_docx_marks_incomplete():
    data = filled_draft()
    doc = Document(io.BytesIO(build_docx(data, draft_watermark=True)))
    assert "INCOMPLETE DRAFT" in doc.paragraphs[0].text


def test_plain_wording_keeps_the_original_and_no_risky_text():
    from app.clauses import GROUPS, PACKS

    for c in LIBRARY:
        assert c["original_text"] and c["group"] in GROUPS
        # Same blanks as the sample wording: nothing dropped, nothing invented.
        assert set(VAR_RE.findall(c["text"])) == set(VAR_RE.findall(c["original_text"])), c["key"]
        low = c["text"].lower()
        assert not any(r in low for r in RISKY), c["key"]
    for pack in PACKS.values():
        assert "viewings" not in pack["clauses"] and "ejari_fees" not in pack["clauses"]
    assert "item_loss" in PACKS["furnished"]["clauses"] and "item_loss" not in PACKS["unfurnished"]["clauses"]


def test_packs_choose_clauses_and_inventory_explicitly(make_client):
    from app.clauses import PACKS

    c = make_client()
    d = c.post("/api/drafts", json={"doc_type": "tenancy"}).json()
    # A new contract starts with no additional terms chosen, and that has to be decided.
    assert not any(x["included"] for x in d["data"]["clauses"])
    assert any(p["clause"] == "pack" for p in d["issues"]["clauses"])
    r = c.post(f"/api/drafts/{d['id']}/addendum/pack", json={"revision": d["revision"], "pack": "furnished"})
    assert r.status_code == 200, r.text
    d = r.json()
    included = [x["key"] for x in d["data"]["clauses"] if x["included"]]
    assert included == PACKS["furnished"]["clauses"]
    # Everything else is listed, not included, so nothing is dropped silently.
    assert len(d["data"]["clauses"]) == len(LIBRARY)
    assert d["data"]["inventory"]["include"] is True and d["data"]["addendum"]["pack"] == "furnished"
    assert not any(p["clause"] == "pack" for p in d["issues"]["clauses"])
    # Answers already typed survive a change of pack.
    data = d["data"]
    for x in data["clauses"]:
        if x["key"] == "early_termination":
            x["vars"]["penalty"] = "one month's rent"
    d = c.put(f"/api/drafts/{d['id']}", json={"revision": d["revision"], "data": data}).json()
    d = c.post(f"/api/drafts/{d['id']}/addendum/pack", json={"revision": d["revision"], "pack": "unfurnished"}).json()
    et = next(x for x in d["data"]["clauses"] if x["key"] == "early_termination")
    assert et["included"] and et["vars"]["penalty"] == "one month's rent"
    assert not next(x for x in d["data"]["clauses"] if x["key"] == "item_loss")["included"]
    # Unfurnished leaves the inventory choice to the user (it was on, it stays on).
    assert d["data"]["inventory"]["include"] is True
    # "Empty" really is empty.
    d = c.post(f"/api/drafts/{d['id']}/addendum/pack", json={"revision": d["revision"], "pack": "empty"}).json()
    assert not any(x["included"] for x in d["data"]["clauses"])
    assert all(p["clause"] != "pack" for p in d["issues"]["clauses"])  # an explicit choice, so not a blocker


def test_my_standard_keeps_wording_and_choices_but_not_deal_values(make_client):
    c = make_client()
    d = c.post("/api/drafts", json={"doc_type": "tenancy"}).json()
    assert c.post(f"/api/drafts/{d['id']}/addendum/pack",
                  json={"revision": d["revision"], "pack": "standard"}).status_code == 422  # none saved yet
    d = c.post(f"/api/drafts/{d['id']}/addendum/pack", json={"revision": d["revision"], "pack": "unfurnished"}).json()
    clauses = d["data"]["clauses"]
    for x in clauses:
        if x["key"] == "alterations":
            x["text"] = "Our own alterations wording."
        if x["key"] == "maintenance_threshold":
            x["included"] = True
            x["vars"] = {"threshold": 100000, "below_payer": "Tenant", "above_payer": "Landlord", "labour": "excluded"}
        if x["key"] == "carpets":
            x["included"] = False
    r = c.put("/api/addendum-standard", json={"clauses": clauses, "inventory": False})
    assert r.status_code == 200, r.text
    # The settings page saving its own options keeps the standard.
    c.put("/api/settings", json={"page3_mode_default": "blank"})
    std = c.get("/api/addendum-standard").json()["standard"]
    mt = next(x for x in std["clauses"] if x["key"] == "maintenance_threshold")
    assert mt["vars"] == {"below_payer": "Tenant", "above_payer": "Landlord", "labour": "excluded"}  # no amount

    d2 = c.post("/api/drafts", json={"doc_type": "tenancy"}).json()
    d2 = c.post(f"/api/drafts/{d2['id']}/addendum/pack", json={"revision": d2["revision"], "pack": "standard"}).json()
    by = {x["key"]: x for x in d2["data"]["clauses"]}
    assert by["alterations"]["text"] == "Our own alterations wording."
    assert by["maintenance_threshold"]["included"] and "threshold" not in by["maintenance_threshold"]["vars"]
    assert not by["carpets"]["included"]


def test_long_clause_is_refused_not_cut(make_client):
    c = make_client()
    d = new_draft(c, filled_draft())
    data = d["data"]
    data["clauses"][0]["text"] = "x " * 15000  # 30,000 characters
    r = c.put(f"/api/drafts/{d['id']}", json={"revision": d["revision"], "data": data})
    assert r.status_code == 422 and "too long" in r.text
    # Up to the limit is kept in full (no silent truncation at 8,000 any more).
    data["clauses"][0]["text"] = "Long but allowed. " * 600  # 10,800 characters
    r = c.put(f"/api/drafts/{d['id']}", json={"revision": d["revision"], "data": data})
    assert r.status_code == 200 and r.json()["data"]["clauses"][0]["text"] == data["clauses"][0]["text"]


def test_all_formats_carry_the_same_clause_wording(make_client):
    c = make_client()
    d = sign_off(c, new_draft(c, filled_draft()))
    data = d["data"]
    clauses = [render_clause(x, data)[0] for x in data["clauses"] if x["included"]]
    norm = lambda t: " ".join(t.split())  # noqa: E731  (line wrapping differs by format)
    outs = {}
    for kind in ("print", "editable", "docx"):
        r = c.post(f"/api/drafts/{d['id']}/export/{kind}", json={"revision": d["revision"]})
        assert r.status_code == 200
        if kind == "print":
            outs[kind] = norm(" ".join(pdf_text(r.content)))
        elif kind == "editable":
            doc = pymupdf.open(stream=r.content, filetype="pdf")
            outs[kind] = norm(" ".join(w.field_value or "" for p in doc for w in p.widgets()))
        else:
            outs[kind] = norm(" ".join(p.text for p in Document(io.BytesIO(r.content)).paragraphs))
    for t in clauses:
        for kind, body in outs.items():
            assert norm(t) in body, (kind, t[:60])
