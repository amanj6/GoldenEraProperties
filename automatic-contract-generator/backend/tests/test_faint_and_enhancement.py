"""Pale watermarks vs genuinely faint values, and the photo editor's enhancement on and off.
Synthetic documents only."""
import io

import numpy as np
import pymupdf
import pytest
from conftest import new_draft
from PIL import Image, ImageDraw, ImageFont

from app.ocr.extract import ocr_available

pytestmark = pytest.mark.skipif(not ocr_available(), reason="Tesseract is not installed")


def _font(px):
    return ImageFont.truetype(io.BytesIO(pymupdf.Font("notos").buffer), px)


def _form_with_picture(key: str, parts: list[tuple[str, int]]) -> tuple[bytes, dict]:
    """The digital form with one value replaced by a picture made of (text, grey) parts, drawn
    left to right on one line: e.g. a dark value followed by a pale watermark word."""
    from synthetic import filled_draft

    from app.ocr.template_read import CURRENT
    from app.pdf.render import render

    data = filled_draft()
    values = {k: v["v"] for k, v in data["fields"].items()}
    doc = pymupdf.open(stream=render(data, mode="print").pdf, filetype="pdf")
    box = CURRENT.fields[key]
    page = doc[box.page]
    area = pymupdf.Rect(box.x0, box.line_y - 13, box.x1, box.line_y + 3)
    words = [w for w in page.get_text("words") if area.contains(pymupdf.Rect(w[:4]).tl + (0.5, 0.5))]
    r = pymupdf.Rect(min(w[0] for w in words), min(w[1] for w in words), max(w[2] for w in words),
                     max(w[3] for w in words))
    page.add_redact_annot(r)
    page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE)
    k = 300 / 72
    font = _font(int(r.height * k * 0.8))
    width = int(sum(font.getlength(t + "  ") for t, _ in parts)) + 24
    img = Image.new("L", (width, int(r.height * k) + 12), 255)
    d = ImageDraw.Draw(img)
    x = 10
    for t, grey in parts:
        d.text((x, 4), t, fill=grey, font=font)
        x += int(font.getlength(t + "  "))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    page.insert_image(pymupdf.Rect(r.x0 - 2.4, r.y0 - 1.4, r.x0 - 2.4 + img.width / k, r.y0 - 1.4 + img.height / k),
                      stream=buf.getvalue())
    out = pymupdf.open()
    out.insert_pdf(doc, from_page=box.page, to_page=box.page)
    return out.tobytes(), values


def _read(c, pdf):
    d = new_draft(c)
    r = c.post(f"/api/drafts/{d['id']}/documents", data={"doc_type": "tenancy_contract", "role": ""},
               files=[("files", ("form.pdf", pdf, "application/pdf"))])
    assert r.status_code == 200, r.text
    return {s["field"]: s for s in r.json()["draft"]["data"]["suggestions"]}


@pytest.mark.parametrize("words,kept", [
    ([("Sample", 5), ("Tenantson", 6), ("LEASE", 215), ("MANAGEMENT", 214)], ["Sample", "Tenantson"]),
    ([("Sample", None), ("Tenantson", None), ("LEASE", 205)], ["Sample", "Tenantson"]),  # digital + OCR'd watermark
    ([("Sample", 175), ("Tenantson", 176)], ["Sample", "Tenantson"]),  # faint all over: kept
    ([("Sample", 60), ("Tenantson", 120)], ["Sample", "Tenantson"]),  # two greys in one value
    ([("Sample", 40), ("Tenantson", 140)], ["Sample", "Tenantson"]),  # lighter, but not pale
])
def test_only_pale_background_next_to_dark_ink_is_dropped(words, kept):
    from app.ocr.template_read import drop_pale_background

    ws = [[0, 0, 10, 10, t, 0.9] + ([ink] if ink is not None else []) for t, ink in words]
    assert [w[4] for w in drop_pale_background(ws)] == kept


def test_pale_watermark_beside_a_dark_value_is_left_out(make_client):
    pdf, values = _form_with_picture("tenant_name", [("Sample Q. Tenantson", 0), ("LEASE MANAGEMENT", 195)])
    got = _read(make_client(), pdf)
    assert got["tenant_name"]["value"] == values["tenant_name"]
    assert "faint" not in got["tenant_name"]["note"].lower()


@pytest.mark.parametrize("grey", [150, 175])
def test_value_printed_faintly_is_kept_and_flagged_never_cut(make_client, grey):
    """A value that is faint all over is not treated as a watermark: it is shown for careful review
    (or reported as unreadable), never silently dropped, shortened or merged."""
    pdf, values = _form_with_picture("tenant_name", [("Sample Q. Tenantson", grey)])
    got = _read(make_client(), pdf)
    s = got.get("tenant_name")
    assert s is not None, "a faint value must not disappear"
    if s["value"] is not None:
        assert s["value"] == values["tenant_name"], s["value"]
        assert "faint" in s["note"].lower() and s["confidence"] < 0.6
    else:
        assert "couldn't be read" in s["note"]


def test_faint_word_inside_a_value_of_similar_darkness_is_kept(make_client):
    """Two parts of one value printed at slightly different greys are both kept (no fixed cut-off)."""
    pdf, values = _form_with_picture("tenant_name", [("Sample Q.", 60), ("Tenantson", 120)])
    got = _read(make_client(), pdf)
    assert got["tenant_name"]["value"] == values["tenant_name"]


# --- enhancement on and off -------------------------------------------------------------------

def test_gentle_leaves_an_evenly_lit_scan_unchanged():
    from app.ocr import scan

    img = Image.new("RGB", (1600, 1000), (250, 250, 250))
    ImageDraw.Draw(img).text((80, 80), "SYNTHETIC 784-1990-0000002-2", fill=(20, 20, 20), font=_font(60))
    rnd = np.random.default_rng(1)
    noisy = np.clip(np.asarray(img).astype(np.float32) + rnd.normal(0, 7, (1000, 1600, 1)), 0, 255).astype(np.uint8)
    img = Image.fromarray(noisy)
    out = scan.enhance_gentle(img)
    assert np.array_equal(np.asarray(out), np.asarray(img.convert("L")))


@pytest.mark.parametrize("kind", ["scan", "photo"])
@pytest.mark.parametrize("enhance", ["off", "gentle"])
def test_id_read_with_enhancement_on_and_off(make_client, kind, enhance):
    """Both settings, on a flat scan and an angled shadowed photo: no wrong values either way."""
    from test_ocr import synthetic_id_card
    from test_scan import phone_photo

    card = synthetic_id_card()
    content = phone_photo(card) if kind == "photo" else card
    c = make_client()
    d = new_draft(c)
    up = c.post(f"/api/drafts/{d['id']}/scans", files=[("file", ("p.jpg", content, "image/jpeg"))])
    assert up.status_code == 200, up.text
    u = up.json()
    edit = {"corners": u["corners"], "rotate": 0, "tilt": 0, "enhance": enhance}
    r = c.post(f"/api/drafts/{d['id']}/scans/{u['hold_id']}/read",
               json={"doc_type": "emirates_id", "role": "tenant", "language": "en", "engine": "tesseract", "edit": edit})
    assert r.status_code == 200, r.text
    got = {s["field"]: s["value"] for s in r.json()["draft"]["data"]["suggestions"] if s["value"]}
    want = {"tenant_eid": "784-1990-0000002-2", "tenant_name": "Sample Q Tenantson"}
    assert all(got.get(k) == v for k, v in want.items() if k in got), got  # nothing wrong
    assert got.get("tenant_eid") == want["tenant_eid"]


def _word_crop(parts):
    img = Image.new("L", (40 + 40 * sum(len(t) for t, _ in parts), 60), 255)
    d = ImageDraw.Draw(img)
    x = 10
    for t, grey in parts:
        d.text((x, 8), t, fill=grey, font=_font(40))
        x += int(_font(40).getlength(t))
    return np.asarray(img)


@pytest.mark.parametrize("parts,mixed", [
    ([("Tenantson", 0), ("LEASE", 210)], True),  # value + watermark joined into one word
    ([("Tenantson", 0)], False),
    ([("Tenantson", 175)], False),  # faint all over: flagged as faint, not mixed
    ([("Tenant", 40), ("son", 110)], False),  # two dark-ish greys
])
def test_word_mixing_dark_and_pale_print_is_detected(parts, mixed):
    from app.ocr.worker import _mixed_ink

    assert _mixed_ink(_word_crop(parts)) is mixed


def test_mixed_value_is_flagged_not_trimmed():
    from app.ocr.parsers import _box_suggestions

    boxed = {"fields": {"tenant_name": {"text": "Sample Q. TenantsonLEASE", "conf": 0.45, "mixed": True}}}
    s = _box_suggestions(boxed, 1, "doc", "ocr")[0]
    assert s["value"] == "Sample Q. TenantsonLEASE"  # shown as read, never cut by guesswork
    assert "background print" in s["note"] and s["confidence"] < 0.6
