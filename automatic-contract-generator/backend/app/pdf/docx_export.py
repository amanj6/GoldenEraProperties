"""Editable Word (.docx) addendum, the companion to the fillable form PDF.

Word re-flows text itself, so the signature/date lines are placed in the page
footer: they appear on every page however long the addendum becomes.
"""
from __future__ import annotations

import io

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt, RGBColor

from .. import domain
from .render import NOT_SYNCED, addendum_blocks, form_values, stamp_text


def build_docx(data: dict, draft_watermark: bool = False, stamp: dict | None = None) -> bytes:
    vals = form_values(data)
    blocks = addendum_blocks(data)
    doc = Document()
    sec = doc.sections[0]
    sec.page_height, sec.page_width = int(842 * 12700), int(595 * 12700)
    style = doc.styles["Normal"]
    style.font.name = "Arial"
    style.font.size = Pt(10)

    if draft_watermark:
        p = doc.add_paragraph()
        r = p.add_run("INCOMPLETE DRAFT: not complete or not signed off in the app. Not for signing.")
        r.bold = True
        r.font.color.rgb = RGBColor(0xB0, 0x10, 0x10)

    if blocks.get("quick") is not None or data.get("flow") == "quick":
        _quick_docx(doc, blocks.get("quick"))
        return _finish(doc, sec, blocks.get("quick")["header"] if blocks.get("quick") else "", stamp, quick=True)
    h = doc.add_paragraph()
    r = h.add_run("ADDENDUM TO TENANCY CONTRACT")
    r.bold = True
    r.font.size = Pt(14)
    unit = ", ".join(x for x in [f"Unit {vals['property_no']}" if vals["property_no"] else "",
                                 vals["building_name"], vals["location"]] if x) or "[property not entered]"
    lines = [
        f"Property: {unit}",
        f"Tenancy period: {vals['start_date'] or '[start date not entered]'} to "
        f"{vals['end_date'] or '[end date not entered]'}",
    ]
    if vals["contract_date"]:
        lines.append(f"Tenancy contract dated: {vals['contract_date']}")
    lines += [f"Lessor: {vals['lessor_name'] or '[not entered]'}", f"Tenant: {vals['tenant_name'] or '[not entered]'}"]
    for line in lines:
        p = doc.add_paragraph(line)
        p.paragraph_format.space_after = Pt(0)
    doc.add_paragraph("This addendum forms part of the tenancy contract for the property above. "
                      "The following additional terms apply:")
    for i, text in enumerate(blocks["clauses"], start=1):
        p = doc.add_paragraph(f"{i}.\t{text}")
        pf = p.paragraph_format
        pf.left_indent = Pt(22)
        pf.first_line_indent = Pt(-22)
        pf.space_after = Pt(6)

    def table(title, headers, rows):
        p = doc.add_paragraph()
        rr = p.add_run(title)
        rr.bold = True
        rr.font.size = Pt(11)
        t = doc.add_table(rows=1, cols=len(headers))
        t.style = "Table Grid"
        for c, hd in zip(t.rows[0].cells, headers):
            c.text = hd
            c.paragraphs[0].runs[0].bold = True
        for row in rows:
            cells = t.add_row().cells
            for c, v in zip(cells, row):
                c.text = str(v)

    if blocks["schedule"]:
        table("Payment schedule", ["No.", "Date", "Amount", "Note"],
              [[i, domain.format_date(s.get("date")) if s.get("date") else "",
                domain.format_aed(s.get("amount")) if s.get("amount") not in (None, "") else "", s.get("note") or ""]
               for i, s in enumerate(blocks["schedule"], start=1)])
    if blocks["inventory"]:
        doc.add_paragraph()
        table("Inventory", ["No.", "Item", "Qty", "Condition"],
              [[i, it.get("item", ""), it.get("qty") or "", it.get("condition", "")]
               for i, it in enumerate(blocks["inventory"], start=1)])
    if blocks["condition_notes"]:
        p = doc.add_paragraph()
        p.add_run("Condition notes").bold = True
        doc.add_paragraph(blocks["condition_notes"])

    return _finish(doc, sec, unit, stamp)


def _quick_docx(doc, b: dict | None) -> None:
    """The Quick contract's addendum, as in the PDF: header, numbered clauses, item list,
    closing sentence and blank signature lines."""
    if not b:
        doc.add_paragraph("No addendum yet: choose furnished or unfurnished in the app.")
        return
    h = doc.add_paragraph()
    r = h.add_run(b["header"])
    r.bold = True
    for i, text in enumerate(b["clauses"], start=1):
        p = doc.add_paragraph(f"{i}.\t{text}")
        pf = p.paragraph_format
        pf.left_indent = Pt(18)
        pf.first_line_indent = Pt(-18)
        pf.space_after = Pt(3)
        if i == b["items_after"] and b["item_line"]:
            q = doc.add_paragraph(b["item_line"])
            q.paragraph_format.left_indent = Pt(18)
    doc.add_paragraph(b["closing"])
    sig = doc.add_paragraph()
    sig.add_run("TENANT SIGNATURE: ").bold = True
    sig.add_run("______________________        ")
    sig.add_run("LANDLORD SIGNATURE: ").bold = True
    sig.add_run("______________________")


def _finish(doc, sec, unit: str, stamp: dict | None, quick: bool = False) -> bytes:
    footer = sec.footer
    if quick:
        note = footer.paragraphs[0]
        note.text = unit
        for run in note.runs:
            run.font.size = Pt(7.5)
        return _save(doc, stamp)
    fp = footer.paragraphs[0]
    fp.text = ("Tenant signature: ____________________  Date: ____________        "
               "Lessor's signature: ____________________  Date: ____________")
    fp.alignment = WD_ALIGN_PARAGRAPH.LEFT
    for run in fp.runs:
        run.font.size = Pt(8.5)
    note = footer.add_paragraph(f"Addendum to tenancy contract | {unit}")
    for run in note.runs:
        run.font.size = Pt(7.5)
        run.font.color.rgb = RGBColor(0x60, 0x60, 0x66)
    return _save(doc, stamp)


def _save(doc, stamp: dict | None) -> bytes:
    cp = doc.core_properties
    cp.title = "Addendum to tenancy contract"
    cp.author = ""
    cp.comments = NOT_SYNCED
    cp.keywords = stamp_text(stamp)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
