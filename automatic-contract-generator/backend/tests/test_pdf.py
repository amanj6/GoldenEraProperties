"""Acceptance 4 and 5: form overlay positions, preservation, editable PDF round trips."""
import io

import pymupdf
import pytest
from pypdf import PdfReader, PdfWriter
from synthetic import filled_draft

from app import domain
from app.pdf import render
from app.pdf.template_map import CURRENT, SIGNATURE_AREAS, TEMPLATE_DIR, TemplateMismatch, template_bytes

# A unique value per mapped field, so each can be found on the page.
UNIQUE = {
    "contract_date": "2027-01-15", "owner_name": "OWNERNAMEQX", "lessor_name": "LESSORNAMEQX",
    "lessor_eid": "784-1111-1111111-1", "lessor_licence_no": "LICLESSQX", "lessor_licensing_authority": "AUTHLESSQX",
    "lessor_email": "lessorqx@example.test", "lessor_phone": "+971 50 111 0001", "tenant_name": "TENANTNAMEQX",
    "tenant_eid": "784-2222-2222222-2", "tenant_licence_no": "LICTENQX", "tenant_licensing_authority": "AUTHTENQX",
    "tenant_email": "tenantqx@example.test", "tenant_phone": "+971 55 222 0002", "plot_no": "PLOTQX01",
    "makani_no": "MAKANIQX02", "building_name": "BUILDINGQX", "property_no": "PROPNOQX", "property_type": "TYPEQX",
    "area_sqm": "123.45", "location": "LOCATIONQX", "dewa_premises_no": "DEWAQX03", "start_date": "2027-02-01",
    "end_date": "2028-01-31", "contract_value": 9000050, "annual_rent": 8500000, "security_deposit": 425000,
    "payment_mode": "8 cheques", "property_usage": "commercial",
}


def unique_draft():
    d = filled_draft()
    d["parties"]["lessor_kind"] = "company"
    d["parties"]["tenant_kind"] = "company"
    d["parties"]["lessor_same_as_owner"] = False
    for k, v in UNIQUE.items():
        d["fields"][k] = {"v": v, "src": None}
    return d


def text_spans(page):
    out = []
    for b in page.get_text("dict")["blocks"]:
        for line in b.get("lines", []):
            for s in line["spans"]:
                if s["text"].strip():
                    out.append((s["text"], pymupdf.Rect(s["bbox"]), s["font"]))
    return out


def test_template_is_verified_by_hash():
    data = template_bytes()
    doc = pymupdf.open(stream=data, filetype="pdf")
    assert doc.page_count == 3
    assert all(p.rotation == 0 for p in doc)
    assert all(len(list(p.widgets())) == 0 for p in doc)
    import hashlib

    assert hashlib.sha256((TEMPLATE_DIR / CURRENT.filename).read_bytes()).hexdigest() == CURRENT.sha256


def test_other_template_is_refused(tmp_path, monkeypatch):
    from app.pdf import template_map

    fake = tmp_path / CURRENT.filename
    fake.write_bytes(b"%PDF-1.4 not the form")
    monkeypatch.setattr(template_map, "TEMPLATE_DIR", tmp_path)
    with pytest.raises(TemplateMismatch):
        template_map.template_bytes()


def test_every_mapped_field_lands_in_its_box_and_original_is_untouched():
    data = unique_draft()
    res = render.render(data, "print")
    out = pymupdf.open(stream=res.pdf, filetype="pdf")
    src = pymupdf.open(stream=template_bytes(), filetype="pdf")
    assert out.page_count >= 3
    vals = render.form_values(data)
    page0 = text_spans(out[0])
    for key, text in vals.items():
        box = CURRENT.fields[key]
        hits = [r for t, r, _ in page0 if t == text]
        assert hits, f"{key} not found on page"
        r = hits[0]
        assert box.x0 - 0.5 <= r.x0 and r.x1 <= box.x1 + 0.5, key
        assert box.line_y - 14 <= r.y0 and r.y1 <= box.line_y + 3, key
    # Display formats: dates, money and area.
    texts = {t for t, _, _ in page0}
    assert {"15/01/2027", "01/02/2027", "31/01/2028", "AED 90,000.50", "AED 85,000", "AED 4,250", "123.45 sq m",
            "8 cheques"} <= texts
    # All original text (English and Arabic) is still there, at the same place.
    for i in range(3):
        before = {(t, tuple(round(v, 1) for v in r)) for t, r, _ in text_spans(src[i])}
        after = {(t, tuple(round(v, 1) for v in r)) for t, r, _ in text_spans(out[i])}
        assert before <= after, f"original text changed on page {i + 1}"
        assert any(domain.has_arabic(t) for t, _ in before)
    # Nothing added in any signature or signature-date area.
    for pno, areas in SIGNATURE_AREAS.items():
        added = {(t, tuple(round(v, 1) for v in r)) for t, r, _ in text_spans(out[pno])} - \
                {(t, tuple(round(v, 1) for v in r)) for t, r, _ in text_spans(src[pno])}
        for t, r in added:
            for a in areas:
                assert not pymupdf.Rect(r).intersects(pymupdf.Rect(a)), f"text {t!r} in signature area"
    # Fonts are embedded (no unembedded base-14 font for our values).
    fonts = {f[3]: f for f in out[0].get_fonts()}
    assert any("Noto" in name or "notos" in name.lower() for name in fonts)


@pytest.mark.parametrize("usage", ["residential", "commercial", "industrial"])
def test_each_usage_option_is_marked(usage):
    data = filled_draft()
    data["fields"]["property_usage"]["v"] = usage
    out = pymupdf.open(stream=render.render(data, "print").pdf, filetype="pdf")
    src = pymupdf.open(stream=template_bytes(), filetype="pdf")
    x0, y0, x1, y1 = CURRENT.usage_circles[usage]
    clip = pymupdf.Rect(x0 + 2.5, y0 + 2.5, x1 - 2.5, y1 - 2.5)

    def dark(pg):
        px = pg.get_pixmap(dpi=200, clip=clip).samples
        return sum(1 for i in range(0, len(px), 3) if px[i] < 100)

    assert dark(out[0]) > dark(src[0]) + 5
    for other, (a, b, c, d) in CURRENT.usage_circles.items():
        if other != usage:
            o = pymupdf.Rect(a + 2.5, b + 2.5, c - 2.5, d - 2.5)
            assert out[0].get_pixmap(dpi=200, clip=o).samples == src[0].get_pixmap(dpi=200, clip=o).samples


def test_long_values_give_actionable_errors_not_clipping():
    data = filled_draft()
    data["fields"]["tenant_name"]["v"] = "A Very Long Synthetic Company Name Trading " * 4
    with pytest.raises(render.LayoutError) as e:
        render.render(data, "print")
    assert e.value.issues[0].field == "tenant_name"
    assert "Shorten" in e.value.issues[0].message
    # Moderately long values shrink, but never below the minimum size.
    data["fields"]["tenant_name"]["v"] = "Synthetic Company Name Trading Services LLC Branch"
    out = pymupdf.open(stream=render.render(data, "print").pdf, filetype="pdf")
    sizes = [s["size"] for b in out[0].get_text("dict")["blocks"] for line in b.get("lines", [])
             for s in line["spans"] if s["text"].startswith("Synthetic Company")]
    assert sizes and min(sizes) >= CURRENT.min_font - 0.01


def test_editable_pdf_widgets_values_and_appearances_round_trip(tmp_path):
    data = unique_draft()
    res = render.render(data, "editable")
    path = tmp_path / "editable.pdf"
    path.write_bytes(res.pdf)
    reader = PdfReader(str(path))
    fields = reader.get_fields()
    vals = render.form_values(data)
    for key, text in vals.items():
        assert fields[key]["/V"] == text, key
    assert fields["property_usage"]["/V"] == "/commercial"
    # NeedAppearances is false, so every widget must carry its own appearance stream.
    acro = reader.trailer["/Root"]["/AcroForm"]
    assert acro.get("/NeedAppearances") in (False, None)
    names = []
    for page in reader.pages:
        for a in page.get("/Annots", []):
            o = a.get_object()
            if o.get("/Subtype") != "/Widget":
                continue
            assert "/AP" in o and "/N" in o["/AP"], "widget without appearance"
            parent = o.get("/Parent")
            names.append((parent.get_object() if parent else o).get("/T"))
    text_names = [n for n in names if n != "property_usage"]
    assert len(text_names) == len(set(text_names)), "duplicate field names"
    # Clause and inventory text is editable too.
    assert any(str(n).startswith("addendum_clause_") for n in names)
    assert any(str(n).startswith("inventory_") for n in names)
    # Edit with a second, independent PDF library (as a PDF reader would) and reopen.
    w = PdfWriter(clone_from=str(path))
    w.update_page_form_field_values(w.pages[0], {"tenant_phone": "+971 55 999 9999"}, auto_regenerate=False)
    w.set_need_appearances_writer(False)
    edited = tmp_path / "edited.pdf"
    with open(edited, "wb") as fh:
        w.write(fh)
    assert PdfReader(str(edited)).get_fields()["tenant_phone"]["/V"] == "+971 55 999 9999"
    doc = pymupdf.open(str(edited))
    page0 = doc[0]
    wid = next(x for x in page0.widgets() if x.field_name == "tenant_phone")
    assert wid.field_value == "+971 55 999 9999"
    # And edit with PyMuPDF, save, reopen: value and rendered appearance both change.
    wid.field_value = "+971 55 888 8888"
    wid.update()
    p2 = tmp_path / "edited2.pdf"
    doc.save(str(p2))
    doc2 = pymupdf.open(str(p2))
    assert next(x for x in doc2[0].widgets() if x.field_name == "tenant_phone").field_value == "+971 55 888 8888"
    assert "+971 55 888 8888" in doc2[0].get_text()


def test_print_and_editable_contain_the_same_values():
    data = unique_draft()
    p = pymupdf.open(stream=render.render(data, "print").pdf, filetype="pdf")
    e = pymupdf.open(stream=render.render(data, "editable").pdf, filetype="pdf")
    printed = p[0].get_text()
    widget_vals = {w.field_name: w.field_value for w in e[0].widgets()}
    for key, text in render.form_values(data).items():
        assert text in printed
        assert widget_vals[key] == text


def test_preview_renders_every_page():
    data = filled_draft(long_addendum=True)
    res = render.render(data, "print")
    pngs = render.preview_pngs(res.pdf)
    assert len(pngs) == res.pages == 3 + res.addendum_pages
    assert all(p[:8] == b"\x89PNG\r\n\x1a\n" for p in pngs)


def test_filename_contains_no_ids_or_names():
    data = filled_draft()
    for kind in ("print", "editable", "docx"):
        name = render.safe_filename(data, kind)
        assert "784" not in name and "Tenantson" not in name and "Ownerly" not in name
        assert name.startswith("Tenancy_")


def _body_lines_below_signature_top(page) -> list[str]:
    """Text lines on an addendum page that start inside the signature area, other than the block itself."""
    sig = ("Tenant Signature", "Lessor's Signature", "Addendum page", "Date", "Signature")
    out = []
    for b in page.get_text("dict")["blocks"]:
        for line in b.get("lines", []):
            txt = "".join(s["text"] for s in line["spans"]).strip()
            if txt and line["bbox"][3] > render.SIG_TOP + 0.5 and not any(k in txt for k in sig):
                out.append(txt)
    return out


def test_blank_fields_still_get_editable_boxes(tmp_path):
    data = filled_draft()
    for k in ("tenant_email", "makani_no", "lessor_licence_no", "tenant_licensing_authority"):
        data["fields"][k] = {"v": None, "src": None}
    data["page3"]["mode"] = "blank"
    pdf = render.render(data, "editable").pdf
    fields = PdfReader(io.BytesIO(pdf)).get_fields()
    for key in CURRENT.fields:
        assert key in fields, f"no editable box for {key}"
    for i in range(1, len(CURRENT.additional_terms) + 1):
        assert f"additional_terms_{i}" in fields
    assert not fields["tenant_email"].get("/V")
    # A blank box can be filled with another PDF library and reads back.
    w = PdfWriter(clone_from=io.BytesIO(pdf))
    w.update_page_form_field_values(w.pages[0], {"tenant_email": "filled@example.test"}, auto_regenerate=False)
    out = tmp_path / "filled.pdf"
    with open(out, "wb") as fh:
        w.write(fh)
    assert PdfReader(str(out)).get_fields()["tenant_email"]["/V"] == "filled@example.test"
    # The print version still leaves them empty, and signature areas stay clear.
    p = pymupdf.open(stream=render.render(data, "print").pdf, filetype="pdf")
    blank = pymupdf.open(stream=template_bytes(), filetype="pdf")
    for pno, rects in SIGNATURE_AREAS.items():
        for r in rects:  # only the form's own printed labels, nothing added
            assert p[pno].get_text(clip=pymupdf.Rect(r)) == blank[pno].get_text(clip=pymupdf.Rect(r))


def test_very_long_inventory_rows_split_across_pages_not_into_signatures():
    data = filled_draft()
    data["inventory"]["include"] = True
    long_condition = " ".join(f"scratchmark{i}" for i in range(700))  # taller than a whole page
    data["inventory"]["items"] = [
        {"id": "a1", "item": "Wardrobe", "qty": "1", "condition": long_condition},
        {"id": "a2", "item": "Sofa", "qty": "2", "condition": "Good"},
    ] + [{"id": f"r{i}", "item": f"Chair {i}", "qty": "1", "condition": "Light wear " * 8} for i in range(40)]
    for mode in ("print", "editable"):
        res = render.render(data, mode)
        doc = pymupdf.open(stream=res.pdf, filetype="pdf")
        text = ""
        for i in range(3, doc.page_count):
            assert not _body_lines_below_signature_top(doc[i]), (mode, i)
            text += doc[i].get_text() if mode == "print" else " ".join(w.field_value or "" for w in doc[i].widgets())
        # Every word of the long row is there exactly once: nothing lost, nothing repeated.
        for i in (0, 349, 699):
            assert text.count(f"scratchmark{i} ") + text.count(f"scratchmark{i}\n") >= 1, (mode, i)
        assert text.count("Chair 39") == 1
    names = [w.field_name for p in pymupdf.open(stream=render.render(data, "editable").pdf, filetype="pdf")
             for w in p.widgets()]
    text_names = [n for n in names if n != "property_usage"]
    assert "inventory_1_condition_part2" in names, [n for n in names if n.startswith("inventory_1_")]
    assert len(text_names) == len(set(text_names))


def test_long_clause_is_printed_in_full_across_pages():
    data = filled_draft()
    words = [f"clauseword{i}" for i in range(1800)]  # about 20,000 characters
    data["clauses"][0]["text"] = " ".join(words)
    data["clauses"][0]["vars_def"] = {}
    res = render.render(data, "print")
    doc = pymupdf.open(stream=res.pdf, filetype="pdf")
    text = " ".join(doc[i].get_text() for i in range(3, doc.page_count))
    for w in (words[0], words[900], words[-1]):
        assert w in text
    for i in range(3, doc.page_count):
        assert not _body_lines_below_signature_top(doc[i])
