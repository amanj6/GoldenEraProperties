"""A synthetic signed 'old contract' PDF for renewal tests: the official form filled with
synthetic values (real text, as in a digitally made contract), plus a differently worded
addendum page, signature pictures, a stamp, a dated note, a logo and document metadata."""
from __future__ import annotations

import io

import pymupdf
from PIL import Image, ImageDraw

from app.pdf import render as R
from app.pdf.template_map import SIGNATURE_AREAS
from synthetic import quick_draft

ADDENDUM = [
    "ADDENDUM - APT NO 0907, EXAMPLE TOWER A, SAMPLE DISTRICT, DUBAI, UAE",
    "1. AED 4250/- Security Deposit held by the Landlord and refundable after all bills are cleared.",
    "2. The tenancy runs from 01/02/2027 to 31/01/2028 as agreed by both parties.",
    "3. Annual rent AED 85,000 is paid by 4 cheques.",
    "4. Parking is AED 500 per year, paid separately.",
    "5. Building file reference 4250 must be quoted in letters.",
    "We understand and accept all the terms and conditions mentioned above.",
]


def _png(w: int, h: int, ink=(20, 40, 160), scribble=True) -> bytes:
    im = Image.new("RGBA", (w, h), (255, 255, 255, 0))
    d = ImageDraw.Draw(im)
    if scribble:
        pts = [(int(w * x / 10), int(h * (0.3 + 0.4 * ((x * 7) % 3) / 2))) for x in range(1, 10)]
        d.line(pts, fill=ink + (255,), width=max(2, h // 12))
    else:
        d.rectangle([2, 2, w - 3, h - 3], outline=(200, 120, 0, 255), width=3)
        d.text((8, h // 3), "LOGO", fill=(200, 120, 0, 255))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def old_contract_pdf(widget_variant: bool = False) -> bytes:
    form = pymupdf.open(stream=R.render(quick_draft(True), "print").pdf, filetype="pdf")
    doc = pymupdf.open()
    doc.insert_pdf(form, from_page=0, to_page=2)
    page = doc.new_page(width=form[0].rect.width, height=form[0].rect.height)
    y = 70
    for i, line in enumerate(ADDENDUM):
        page.insert_text((46, y), line, fontsize=10 if i else 11, fontname="hebo" if i == 0 else "helv")
        y += 24
    y += 30
    page.insert_text((46, y), "TENANT SIGNATURE:", fontsize=10, fontname="hebo")
    page.insert_text((320, y), "LANDLORD SIGNATURE:", fontsize=10, fontname="hebo")
    page.insert_text((150, y + 22), "20/01/2027", fontsize=9)
    sig = _png(240, 70)
    for pi, areas in SIGNATURE_AREAS.items():
        for x0, y0, x1, y1 in areas:
            doc[pi].insert_image(pymupdf.Rect(x0 + 40, y0 + 18, x0 + 140, y0 + 48), stream=sig)
    page.insert_image(pymupdf.Rect(150, y - 40, 260, y - 6), stream=sig)
    page.insert_image(pymupdf.Rect(430, y - 40, 540, y - 6), stream=sig)
    page.insert_image(pymupdf.Rect(470, 20, 560, 50), stream=_png(180, 60, scribble=False))  # logo, kept
    x0, y0, _x1, _y1 = SIGNATURE_AREAS[0][1]
    doc[0].insert_image(pymupdf.Rect(x0 - 30, y0 + 8, x0 + 30, y0 + 30), stream=_png(120, 44, scribble=False))  # straddles
    note = doc[0].add_freetext_annot(pymupdf.Rect(40, 790, 140, 806), "16/01/2027", fontsize=8)
    note.update()
    stamp = page.add_stamp_annot(pymupdf.Rect(330, y - 50, 420, y + 10), stamp=pymupdf.STAMP_Approved)
    stamp.update()
    if widget_variant:
        w = pymupdf.Widget()
        w.field_name, w.field_type = "security_deposit", pymupdf.PDF_WIDGET_TYPE_TEXT
        w.rect, w.field_value = pymupdf.Rect(46, 400, 200, 420), "4,250"
        page.add_widget(w)
    doc.set_metadata({"author": "Synthetic Agent", "title": "Synthetic old contract", "producer": "synthetic"})
    doc.set_xml_metadata("<x:xmpmeta xmlns:x='adobe:ns:meta/'><synthetic/></x:xmpmeta>")
    return doc.tobytes()


def scanned(pdf: bytes, dpi: int = 150, tilt: float = 0.0) -> bytes:
    """The same contract as a scan: every page a picture only (optionally slightly tilted)."""
    src = pymupdf.open(stream=pdf, filetype="pdf")
    out = pymupdf.open()
    for page in src:
        pix = page.get_pixmap(dpi=dpi, alpha=False)
        im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
        if tilt:
            im = im.rotate(tilt, resample=Image.BICUBIC, expand=False, fillcolor=(255, 255, 255))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=88)
        p = out.new_page(width=page.rect.width, height=page.rect.height)
        p.insert_image(p.rect, stream=buf.getvalue())
    return out.tobytes()
