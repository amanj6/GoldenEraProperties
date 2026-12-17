"""Fill the verified blank template and build the English addendum.

Two outputs from the same draft data:

* print    - values drawn as vector text in an embedded Unicode font (Noto Sans)
             on the untouched original pages; the form is never rasterised.
* editable - the same values as AcroForm widgets (with saved values *and*
             appearance streams, NeedAppearances false), plus one multi-line
             text field per addendum clause and per inventory cell.

Nothing is drawn in the signature or signature-date areas. Text that does not
fit at the minimum font size raises a FitIssue for the user to fix, instead of
clipping or shrinking to illegibility.
"""
from __future__ import annotations

import io
import re
from dataclasses import dataclass, field

import pymupdf

from .. import domain
from .. import standard_addendum as std
from ..clauses import render_clause
from .template_map import CURRENT, Box, TemplateMap, template_bytes

INK = (0.04, 0.09, 0.30)  # dark navy, distinct from the form's printed black
GREY = (0.35, 0.35, 0.40)
RED = (0.75, 0.08, 0.08)
PAGE_W, PAGE_H = 596.0, 842.0
L, R = 50.0, 546.0
CONTENT_TOP = 56.0
SIG_TOP = PAGE_H - 132.0
CONTENT_BOTTOM = SIG_TOP - 14.0
BODY_SIZE = 10.0
LEADING = 13.4
MIN_LEGIBLE = 6.5


@dataclass
class FitIssue:
    field: str
    label: str
    message: str


@dataclass
class Fonts:
    regular: pymupdf.Font
    bold: pymupdf.Font
    reg_name: str
    bold_name: str
    embed: bool  # True for the print output (Noto, embedded); False for widgets (Helv)

    @staticmethod
    def print_fonts() -> "Fonts":
        return Fonts(pymupdf.Font("notos"), pymupdf.Font("notosbo"), "NotoS", "NotoSB", True)

    @staticmethod
    def widget_fonts() -> "Fonts":
        return Fonts(pymupdf.Font("helv"), pymupdf.Font("hebo"), "helv", "hebo", False)


@dataclass
class RenderResult:
    pdf: bytes
    pages: int
    addendum_pages: int
    issues: list[FitIssue] = field(default_factory=list)


class LayoutError(Exception):
    def __init__(self, issues: list[FitIssue]):
        super().__init__("; ".join(i.message for i in issues))
        self.issues = issues


# --- text measurement -------------------------------------------------------------

def fit_size(text: str, width: float, font: pymupdf.Font, max_size: float, min_size: float) -> float | None:
    size = max_size
    while size >= min_size - 1e-6:
        if font.text_length(text, fontsize=size) <= width:
            return round(size, 2)
        size -= 0.25
    return None


def wrap(text: str, font: pymupdf.Font, size: float, width: float) -> list[str]:
    """Word-wrap preserving the user's explicit line breaks; very long words are split."""
    out: list[str] = []
    for para in text.replace("\r\n", "\n").split("\n"):
        words = para.split(" ")
        line = ""
        for w in words:
            candidate = w if not line else f"{line} {w}"
            if font.text_length(candidate, fontsize=size) <= width:
                line = candidate
                continue
            if line:
                out.append(line)
                line = ""
            # word longer than the line: split by characters
            while font.text_length(w, fontsize=size) > width:
                cut = len(w)
                while cut > 1 and font.text_length(w[:cut], fontsize=size) > width:
                    cut -= 1
                out.append(w[:cut])
                w = w[cut:]
            line = w
        out.append(line)
    return out


# --- form values -------------------------------------------------------------------

def form_values(data: dict) -> dict[str, str]:
    vals = {}
    for f in domain.FIELDS:
        if f.kind == "usage":
            continue
        if not domain.is_field_relevant(data, f.key):
            vals[f.key] = ""
            continue
        vals[f.key] = domain.field_display(data, f.key)
    return vals


def is_quick(data: dict) -> bool:
    return data.get("flow") == "quick"


def addendum_blocks(data: dict) -> dict:
    if is_quick(data):
        b = std.build(data) if std.wording_for(data) is not None else None
        return {"clauses": b["clauses"] if b else [], "inventory": [], "schedule": [], "condition_notes": "",
                "quick": b}
    clauses = []
    for c in data["clauses"]:
        if c["included"]:
            text, _missing = render_clause(c, data)
            clauses.append(text)
    inv = data["inventory"]
    items = [i for i in inv.get("items", []) if (i.get("item") or "").strip()] if inv.get("include") else []
    pay = data["payment"]
    schedule = [s for s in pay.get("schedule", []) if s.get("date") or s.get("amount")] \
        if pay.get("schedule_in_addendum") else []
    notes = (data["property"].get("handover_notes") or "").strip() if inv.get("include") else ""
    return {"clauses": clauses, "inventory": items, "schedule": schedule, "condition_notes": notes}


def has_addendum(data: dict) -> bool:
    if is_quick(data):
        return std.wording_for(data) is not None
    b = addendum_blocks(data)
    return bool(b["clauses"] or b["inventory"] or b["schedule"])


def page3_lines(data: dict, addendum_pages: int, n_clauses: int) -> list[str]:
    p3 = data["page3"]
    if p3["mode"] == "blank":
        return ["", "", "", "", ""]
    if p3["mode"] == "lines":
        return list(p3["lines"])
    if is_quick(data):
        # The sample's own note, word for word, whenever the addendum is attached.
        return [std.PAGE3_NOTE if addendum_pages else "", "", "", "", ""]
    if addendum_pages:
        parts = []
        if n_clauses:
            parts.append(f"{n_clauses} additional clause" + ("s" if n_clauses != 1 else ""))
        note = (f"See the attached addendum ({', '.join(parts) + ', ' if parts else ''}"
                f"{addendum_pages} page{'s' if addendum_pages != 1 else ''}), to be signed by all parties.")
        return [note, "", "", "", ""]
    return ["", "", "", "", ""]


def check_form_fit(data: dict, tmap: TemplateMap = CURRENT, lines3: list[str] | None = None) -> list[FitIssue]:
    """Every value must fit its box at >= min font size in both output fonts."""
    issues = []
    vals = form_values(data)
    for fonts in (Fonts.print_fonts(), Fonts.widget_fonts()):
        for key, text in vals.items():
            if not text:
                continue
            box = tmap.fields[key]
            if fit_size(text, box.width - 4, fonts.regular, tmap.max_font, tmap.min_font) is None:
                avg = fonts.regular.text_length("a" * 20, fontsize=tmap.min_font) / 20
                limit = int((box.width - 4) / avg)
                issues.append(FitIssue(key, domain.FIELD_BY_KEY[key].label,
                                       f"{domain.FIELD_BY_KEY[key].label} is too long for its space on the form "
                                       f"(about {limit} characters fit). Shorten or abbreviate it, or move "
                                       f"detail into the addendum."))
        for i, text in enumerate(lines3 or []):
            if text and fit_size(text, tmap.additional_terms[i].width - 4, fonts.regular, tmap.max_font,
                                 tmap.min_font) is None:
                issues.append(FitIssue(f"page3_line_{i + 1}", f"Additional terms line {i + 1}",
                                       f"Additional terms line {i + 1} on page 3 is too long. Shorten it or "
                                       f"put the wording in the addendum."))
    # de-duplicate (both fonts may flag the same field)
    seen, out = set(), []
    for i in issues:
        if i.field not in seen:
            seen.add(i.field)
            out.append(i)
    return out


# --- addendum layout ---------------------------------------------------------------

@dataclass
class Placed:
    page: int
    kind: str  # text | clause | cell | rule
    x: float
    y: float  # baseline of first line (text) or top (rect)
    lines: list[str]
    size: float = BODY_SIZE
    bold: bool = False
    color: tuple = (0, 0, 0)
    width: float = 0.0
    name: str = ""
    height: float = 0.0
    value: str | None = None  # widget value when it differs from the joined lines
    lead: float = 0.0  # line spacing for multi-line items (0: the default for the kind)


class AddendumLayout:
    def __init__(self, data: dict, fonts: Fonts):
        self.data = data
        self.fonts = fonts
        self.items: list[Placed] = []
        self.page = 0
        self.y = CONTENT_TOP
        vals = form_values(data)
        unit = ", ".join(x for x in [f"Unit {vals['property_no']}" if vals["property_no"] else "",
                                     vals["building_name"], vals["location"]] if x)
        self.unit = unit or "[property not entered]"

    def _new_page(self) -> None:
        self.page += 1
        self.y = CONTENT_TOP
        self._continuation_header()

    def _continuation_header(self) -> None:
        text = f"Addendum to tenancy contract - {self.unit} (continued)"
        lines = wrap(text, self.fonts.regular, 8.5, R - L)
        self.items.append(Placed(self.page, "text", L, self.y + 8, lines[:1], 8.5, color=GREY))
        self.y += 22

    def _ensure(self, height: float) -> None:
        if self.y + height > CONTENT_BOTTOM:
            self._new_page()

    def text(self, text: str, size: float = BODY_SIZE, bold: bool = False, color=(0, 0, 0),
             gap_after: float = 4.0, x: float = L, width: float = R - L) -> None:
        font = self.fonts.bold if bold else self.fonts.regular
        lead = size * 1.34
        for line in wrap(text, font, size, width):
            self._ensure(lead)
            self.items.append(Placed(self.page, "text", x, self.y + size, [line], size, bold, color))
            self.y += lead
        self.y += gap_after

    def clause(self, number: int, text: str) -> None:
        indent = 22.0
        width = R - L - indent
        lines = wrap(text, self.fonts.regular, BODY_SIZE, width)
        part = 0
        whole = len(lines)
        while lines:
            self._ensure(LEADING)
            room = int((CONTENT_BOTTOM - self.y) // LEADING)
            chunk, lines = lines[:room], lines[room:]
            if part == 0:
                self.items.append(Placed(self.page, "text", L, self.y + BODY_SIZE, [f"{number}."], BODY_SIZE))
            name = f"addendum_clause_{number}" + (f"_part{part + 1}" if part or lines else "")
            self.items.append(Placed(self.page, "clause", L + indent, self.y + BODY_SIZE, chunk, BODY_SIZE,
                                     width=width, name=name, height=len(chunk) * LEADING,
                                     value=text if len(chunk) == whole else None))
            self.y += len(chunk) * LEADING
            part += 1
            if lines:
                self._new_page()
        self.y += 6

    def table(self, title: str, intro: str, headers: list[str], widths: list[float], rows: list[list[str]],
              name_prefix: str) -> None:
        self._ensure(60)
        self.y += 6
        self.text(title, 11, bold=True, gap_after=2)
        if intro:
            self.text(intro, 9, color=GREY, gap_after=4)
        size = 9.0
        lead = 12.0

        def header_row():
            x = L
            self.items.append(Placed(self.page, "rule", L, self.y, [], width=R - L, height=0))
            for h, w in zip(headers, widths):
                self.items.append(Placed(self.page, "text", x + 3, self.y + 11, [h], size, True))
                x += w
            self.y += 16
            self.items.append(Placed(self.page, "rule", L, self.y, [], width=R - L, height=0))

        header_row()
        page_room = CONTENT_BOTTOM - (CONTENT_TOP + 22 + 16)  # a fresh page after its header lines
        for ri, row in enumerate(rows, start=1):
            wrapped = [wrap(str(c or ""), self.fonts.regular, size, w - 6) for c, w in zip(row, widths)]
            h = max(len(wl) for wl in wrapped) * lead + 5
            if self.y + h > CONTENT_BOTTOM and h <= page_room:
                self._new_page()
                header_row()
            # A row taller than a whole page is split line by line across pages, so nothing ever
            # runs into the signature area.
            part = 0
            while any(wrapped):
                room = int((CONTENT_BOTTOM - self.y - 5) // lead)
                if room < 1:
                    self._new_page()
                    header_row()
                    continue
                chunk = [wl[:room] for wl in wrapped]
                wrapped = [wl[room:] for wl in wrapped]
                ch = max(max(len(c) for c in chunk), 1) * lead + 5
                more = any(wrapped)
                x = L
                for ci, (wl, w) in enumerate(zip(chunk, widths)):
                    col = headers[ci].lower().replace(" ", "_").replace(".", "")
                    suffix = f"_part{part + 1}" if part or more else ""
                    self.items.append(Placed(self.page, "cell", x + 3, self.y + 3 + size, wl, size, width=w - 6,
                                             name=f"{name_prefix}_{ri}_{col}{suffix}", height=ch - 4))
                    x += w
                self.y += ch
                self.items.append(Placed(self.page, "rule", L, self.y, [], width=R - L, height=0,
                                         color=(0.8, 0.8, 0.8)))
                part += 1
                if more:
                    self._new_page()
                    header_row()
        self.y += 8

    def build(self) -> int:
        d = self.data
        vals = form_values(d)
        blocks = addendum_blocks(d)
        self.text("ADDENDUM TO TENANCY CONTRACT", 14, bold=True, gap_after=6)
        period = (f"{vals['start_date'] or '[start date not entered]'} to "
                  f"{vals['end_date'] or '[end date not entered]'}")
        self.text(f"Property: {self.unit}", 10, gap_after=1)
        self.text(f"Tenancy period: {period}", 10, gap_after=1)
        if vals["contract_date"]:
            self.text(f"Tenancy contract dated: {vals['contract_date']}", 10, gap_after=1)
        self.text(f"Lessor: {vals['lessor_name'] or '[not entered]'}", 10, gap_after=1)
        self.text(f"Tenant: {vals['tenant_name'] or '[not entered]'}", 10, gap_after=6)
        self.text("This addendum forms part of the tenancy contract for the property above. "
                  "The following additional terms apply:", 10, gap_after=8)
        for i, t in enumerate(blocks["clauses"], start=1):
            self.clause(i, t)
        if blocks["schedule"]:
            rows = []
            for s in blocks["schedule"]:
                amt = domain.format_aed(s.get("amount")) if s.get("amount") not in (None, "") else ""
                rows.append([str(len(rows) + 1), domain.format_date(s.get("date")) if s.get("date") else "",
                             amt, s.get("note") or ""])
            self.table("Payment schedule", "Supplementary details as agreed by the parties.",
                       ["No.", "Date", "Amount", "Note"], [36, 110, 130, R - L - 276], rows, "payment")
        if blocks["inventory"]:
            rows = [[str(i), it.get("item", ""), str(it.get("qty") or ""), it.get("condition", "")]
                    for i, it in enumerate(blocks["inventory"], start=1)]
            self.table("Inventory", "Items supplied with the property, as listed by the parties.",
                       ["No.", "Item", "Qty", "Condition"], [36, 230, 50, R - L - 316], rows, "inventory")
        if blocks["condition_notes"]:
            self.text("Condition notes", 11, bold=True, gap_after=2)
            self.text(blocks["condition_notes"], 9.5, gap_after=6)
        return self.page + 1


class StandardAddendumLayout:
    """The Quick contract's addendum, laid out like the sample: a bold address header, the
    numbered clauses, the item list under the hand-over clause, the closing sentence and blank
    TENANT / LANDLORD SIGNATURE areas at the end.

    Body text is 9 pt. If everything doesn't fit on one page it tries 8.5 and 8 pt (never
    smaller); if it still doesn't fit, it goes back to 9 pt and continues onto more pages, with
    the header repeated. Nothing is clipped."""

    TOP = 44.0
    LEFT, RIGHT = 46.0, 550.0
    BOTTOM = PAGE_H - 34.0
    SIG_H = 30.0
    INDENT = 18.0
    SIZES = (9.0, 8.5, 8.0)

    def __init__(self, data: dict, fonts: Fonts):
        self.data = data
        self.fonts = fonts
        self.b = std.build(data)
        self.unit = self.b["header"]
        self.items: list[Placed] = []
        self.size = self.SIZES[0]

    def _layout(self, size: float, multipage: bool) -> int | None:
        items: list[Placed] = []
        lead = round(size * 1.28, 2)
        gap = size * 0.45
        page, y = 0, self.TOP
        reg, bold = self.fonts.regular, self.fonts.bold
        width = self.RIGHT - self.LEFT

        def header(cont: bool):
            nonlocal y
            text = self.b["header"] + (" (continued)" if cont else "")
            for line in wrap(text, bold, size + 1, width):
                items.append(Placed(page, "text", self.LEFT, y + size + 1, [line], size + 1, True))
                y += (size + 1) * 1.3
            y += gap * 2

        def room(h: float, last: bool = False) -> bool:
            limit = self.BOTTOM - (self.SIG_H if last else 0)
            return y + h <= limit

        def new_page() -> bool:
            nonlocal page, y
            if not multipage:
                return False
            page += 1
            y = self.TOP
            header(True)
            return True

        header(False)
        tw = width - self.INDENT
        for n, text in enumerate(self.b["clauses"], start=1):
            lines = wrap(text, reg, size, tw)
            first = True
            while lines:
                fit = int((self.BOTTOM - y) // lead)
                if fit < 1 or (first and fit < min(2, len(lines))):
                    if not new_page():
                        return None
                    continue
                chunk, lines = lines[:fit], lines[fit:]
                if first:
                    items.append(Placed(page, "text", self.LEFT, y + size, [f"{n}."], size))
                items.append(Placed(page, "clause", self.LEFT + self.INDENT, y + size, chunk, size, width=tw,
                                    name=f"addendum_clause_{n}" + ("" if first and not lines else f"_p{page}"),
                                    height=len(chunk) * lead, value=text if first and not lines else None,
                                    lead=lead))
                y += len(chunk) * lead
                first = False
                if lines and not new_page():
                    return None
            y += gap
            if n == self.b["items_after"] and self.b["item_line"]:
                il = wrap(self.b["item_line"], reg, size, tw)
                while il:
                    fit = int((self.BOTTOM - y) // lead)
                    if fit < 1:
                        if not new_page():
                            return None
                        continue
                    chunk, il = il[:fit], il[fit:]
                    items.append(Placed(page, "clause", self.LEFT + self.INDENT, y + size, chunk, size, width=tw,
                                        name=f"addendum_items_p{page}", height=len(chunk) * lead, lead=lead))
                    y += len(chunk) * lead
                    if il and not new_page():
                        return None
                y += gap
        closing = wrap(self.b["closing"], reg, size, width)
        need = len(closing) * lead + gap
        if not room(need, last=True):
            if not new_page():
                return None
        y += gap
        for line in closing:
            items.append(Placed(page, "text", self.LEFT, y + size, [line], size))
            y += lead
        self.sig_y = y + 20
        self.items = items
        self.size = size
        return page + 1

    def build(self) -> int:
        for size in self.SIZES:
            pages = self._layout(size, multipage=False)
            if pages:
                return pages
        return self._layout(self.SIZES[0], multipage=True) or 1

    def decorate(self, page: pymupdf.Page, number: int, total: int, fonts: Fonts) -> None:
        """Blank signature areas after the closing sentence on the last page; page numbers when
        the addendum runs to more than one page. Nothing is written in the signature areas."""
        if total > 1:
            page.insert_text((self.LEFT, PAGE_H - 22), f"Addendum page {number} of {total}", fontsize=7.5,
                             fontname=fonts.reg_name, color=GREY)
        if number != total:
            return
        y = self.sig_y
        half = (self.RIGHT - self.LEFT) / 2
        for i, label in enumerate(("TENANT SIGNATURE:", "LANDLORD SIGNATURE:")):
            x = self.LEFT + i * half
            page.insert_text((x, y), label, fontsize=self.size + 0.5, fontname=fonts.bold_name, color=(0, 0, 0))
            lx = x + fonts.bold.text_length(label, fontsize=self.size + 0.5) + 6
            page.draw_line((lx, y + 1.5), (x + half - 14, y + 1.5), color=(0.6, 0.6, 0.6), width=0.5)


def make_addendum_layout(data: dict, fonts: Fonts):
    return StandardAddendumLayout(data, fonts) if is_quick(data) else AddendumLayout(data, fonts)


def _signature_block(page: pymupdf.Page, fonts: Fonts, number: int, total: int, unit: str) -> None:
    top = SIG_TOP
    navy = (0.145, 0.173, 0.314)
    page.draw_rect(pymupdf.Rect(L, top, R, top + 18), color=None, fill=navy)
    page.insert_text((L + 6, top + 12.5), "Signatures", fontsize=10, fontname=fonts.bold_name, color=(1, 1, 1))
    half = (R - L - 8) / 2
    for i, label in enumerate(("Tenant Signature", "Lessor's Signature")):
        x0 = L + i * (half + 8)
        r = pymupdf.Rect(x0, top + 24, x0 + half, top + 84)
        page.draw_rect(r, color=(0.8, 0.8, 0.8), width=0.6)
        page.insert_text((x0 + 6, top + 78), label, fontsize=8.5, fontname=fonts.bold_name, color=(0, 0, 0))
        page.insert_text((x0 + half - 100, top + 78), "Date", fontsize=8.5, fontname=fonts.reg_name)
        page.draw_line((x0 + half - 78, top + 79), (x0 + half - 8, top + 79), color=(0.6, 0.6, 0.6),
                       width=0.5, dashes="[1 1] 0")
    footer = f"Addendum page {number} of {total}  |  {unit}"
    footer = wrap(footer, fonts.regular, 7.5, R - L)[0]
    page.insert_text((L, PAGE_H - 30), footer, fontsize=7.5, fontname=fonts.reg_name, color=GREY)


def _setup_fonts(page: pymupdf.Page, fonts: Fonts) -> None:
    if fonts.embed:
        page.insert_font(fontname=fonts.reg_name, fontbuffer=fonts.regular.buffer)
        page.insert_font(fontname=fonts.bold_name, fontbuffer=fonts.bold.buffer)


def _watermark(page: pymupdf.Page, fonts: Fonts) -> None:
    w, h = page.rect.width, page.rect.height
    text = "INCOMPLETE DRAFT - NOT FOR SIGNING"
    size = 34
    tl = fonts.bold.text_length(text, fontsize=size)
    c = pymupdf.Point(w / 2, h / 2)
    m = pymupdf.Matrix(1, 0, 0, 1, 0, 0).prerotate(-35)
    page.insert_text(pymupdf.Point(c.x - tl / 2, c.y + size / 3), text, fontsize=size,
                     fontname=fonts.bold_name, color=RED, fill_opacity=0.18, morph=(c, m))
    page.insert_text((28, 22), "INCOMPLETE DRAFT: not complete or not signed off in the app. "
                     "Not for signing.", fontsize=8, fontname=fonts.bold_name, color=RED)


def _add_text_widget(page: pymupdf.Page, name: str, rect: pymupdf.Rect, value: str, size: float,
                     multiline: bool = False, color: tuple = INK) -> None:
    w = pymupdf.Widget()
    w.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
    w.field_name = name
    w.rect = rect
    w.field_value = value
    w.text_font = "Helv"
    w.text_fontsize = size
    w.text_color = color
    w.border_width = 0
    w.border_color = None
    w.fill_color = None
    if multiline:
        w.field_flags = pymupdf.PDF_TX_FIELD_IS_MULTILINE
    page.add_widget(w)


def _add_usage_radios(doc: pymupdf.Document, page: pymupdf.Page, tmap: TemplateMap, usage: str | None) -> None:
    """A real radio group: one field 'property_usage', one kid per option with its own on-state."""
    xrefs = []
    for opt, (x0, y0, x1, y1) in tmap.usage_circles.items():
        w = pymupdf.Widget()
        w.field_type = pymupdf.PDF_WIDGET_TYPE_RADIOBUTTON
        w.field_name = "property_usage"
        w.rect = pymupdf.Rect(x0 + 1.2, y0 + 1.2, x1 - 1.2, y1 - 1.2)
        w.border_width = 0
        w.border_color = None
        w.fill_color = None
        w.text_color = INK
        w.field_value = opt == usage
        page.add_widget(w)
        xrefs.append((opt, w.xref))
    parent = None
    for opt, xref in xrefs:
        ap = doc.xref_get_key(xref, "AP/N")
        on_ref = re.findall(r"/(?!Off)(\w+)\s+(\d+ 0 R)", ap[1])
        off_ref = re.findall(r"/Off\s+(\d+ 0 R)", ap[1])
        on = on_ref[0][1] if on_ref else None
        if on is None:
            continue
        new_n = f"<</Off {off_ref[0]}/{opt} {on}>>" if off_ref else f"<</{opt} {on}>>"
        doc.xref_set_key(xref, "AP/N", new_n)
        dkey = doc.xref_get_key(xref, "AP/D")
        if dkey[0] != "null":
            d_on = re.findall(r"/(?!Off)(\w+)\s+(\d+ 0 R)", dkey[1])
            d_off = re.findall(r"/Off\s+(\d+ 0 R)", dkey[1])
            if d_on:
                doc.xref_set_key(xref, "AP/D", f"<</Off {d_off[0]}/{opt} {d_on[0][1]}>>" if d_off
                                 else f"<</{opt} {d_on[0][1]}>>")
        doc.xref_set_key(xref, "AS", f"/{opt}" if opt == usage else "/Off")
        par = doc.xref_get_key(xref, "Parent")
        if par[0] == "xref":
            parent = int(par[1].split()[0])
    if parent:
        doc.xref_set_key(parent, "V", f"/{usage}" if usage else "/Off")
        doc.xref_set_key(parent, "Ff", str(49152))  # radio + no-toggle-to-off


NOT_SYNCED = ("Changes made inside this file are not copied back into the app. To change the contract, "
              "edit it in the app and download it again.")


def stamp_text(stamp: dict | None) -> str:
    if not stamp:
        return ""
    s = f"Draft version {stamp.get('revision')}"
    if stamp.get("signed_at"):
        s += f", signed off in the app {stamp['signed_at']}"
    return s


def render(data: dict, mode: str = "print", draft_watermark: bool = False,
           tmap: TemplateMap = CURRENT, stamp: dict | None = None) -> RenderResult:
    if mode not in ("print", "editable"):
        raise ValueError(mode)
    fonts = Fonts.print_fonts() if mode == "print" else Fonts.widget_fonts()
    doc = pymupdf.open(stream=template_bytes(tmap), filetype="pdf")

    # Lay out the addendum first so page 3 can state its length.
    add_pages = 0
    layout = None
    if has_addendum(data):
        layout = make_addendum_layout(data, fonts)
        add_pages = layout.build()
    blocks = addendum_blocks(data)
    lines3 = page3_lines(data, add_pages, len(blocks["clauses"]))
    issues = check_form_fit(data, tmap, lines3)
    if issues:
        raise LayoutError(issues)

    vals = form_values(data)
    for p in doc:
        _setup_fonts(p, fonts)
    for key, text in vals.items():
        if not text and mode == "print":
            continue
        box = tmap.fields[key]
        page = doc[box.page]
        # Blank fields still get an (empty) editable box, so they can be filled in the PDF.
        size = fit_size(text, box.width - 4, fonts.regular, tmap.max_font, tmap.min_font) if text else tmap.max_font
        if mode == "print":
            page.insert_text((box.x0 + 2, box.line_y - 2.4), text, fontsize=size, fontname=fonts.reg_name, color=INK)
        else:
            _add_text_widget(page, key, pymupdf.Rect(box.x0 + 0.5, box.line_y - 12.5, box.x1 - 0.5, box.line_y + 0.4),
                             text, size)
    usage = domain.field_value(data, "property_usage")
    if mode == "print":
        if usage in tmap.usage_circles:
            x0, y0, x1, y1 = tmap.usage_circles[usage]
            doc[0].draw_circle(((x0 + x1) / 2, (y0 + y1) / 2), 2.7, color=None, fill=INK)
    else:
        _add_usage_radios(doc, doc[0], tmap, usage)
    for i, text in enumerate(lines3):
        box = tmap.additional_terms[i]
        page = doc[box.page]
        if mode == "print":
            if text:
                size = fit_size(text, box.width - 4, fonts.regular, tmap.max_font, tmap.min_font)
                page.insert_text((box.x0 + 2, box.line_y - 2.4), text, fontsize=size, fontname=fonts.reg_name,
                                 color=INK)
        else:
            size = fit_size(text, box.width - 4, fonts.regular, tmap.max_font, tmap.min_font) if text else tmap.max_font
            _add_text_widget(page, f"additional_terms_{i + 1}",
                             pymupdf.Rect(box.x0 + 0.5, box.line_y - 12.5, box.x1 - 0.5, box.line_y + 0.4), text, size)

    if layout is not None:
        base = doc.page_count
        for _ in range(add_pages):
            pg = doc.new_page(width=PAGE_W, height=PAGE_H)
            _setup_fonts(pg, fonts)
        for it in layout.items:
            page = doc[base + it.page]
            if it.kind == "rule":
                page.draw_line((it.x, it.y), (it.x + it.width, it.y), color=it.color if it.color != (0, 0, 0)
                               else (0.55, 0.55, 0.6), width=0.5)
            elif it.kind == "text":
                fn = fonts.bold_name if it.bold else fonts.reg_name
                page.insert_text((it.x, it.y), it.lines[0], fontsize=it.size, fontname=fn, color=it.color)
            elif it.kind in ("clause", "cell"):
                lead = it.lead or (LEADING if it.kind == "clause" else 12.0)
                if mode == "print":
                    for n, line in enumerate(it.lines):
                        page.insert_text((it.x, it.y + n * lead), line, fontsize=it.size, fontname=fonts.reg_name,
                                         color=(0, 0, 0))
                else:
                    rect = pymupdf.Rect(it.x - 2, it.y - it.size - 0.8, it.x + it.width + 2,
                                        it.y - it.size + max(len(it.lines), 1) * lead + 3)
                    value = it.value if it.value is not None else (
                        "\n".join(it.lines) if it.kind == "cell" else " ".join(it.lines))
                    _add_text_widget(page, it.name, rect, value, it.size, multiline=True, color=(0, 0, 0))
        for n in range(add_pages):
            if isinstance(layout, StandardAddendumLayout):
                layout.decorate(doc[base + n], n + 1, add_pages, fonts)
            else:
                _signature_block(doc[base + n], fonts, n + 1, add_pages, layout.unit)
    if draft_watermark:
        for p in doc:
            _watermark(p, fonts)
    if mode == "editable":
        cat = doc.pdf_catalog()
        doc.xref_set_key(cat, "AcroForm/NeedAppearances", "false")
    doc.set_metadata({"title": "Tenancy contract draft", "producer": "Golden Era contract generator",
                      "creator": "Golden Era contract generator", "author": "", "subject": NOT_SYNCED,
                      "keywords": stamp_text(stamp)})
    if mode == "print":
        doc.subset_fonts()
    buf = io.BytesIO()
    doc.save(buf, garbage=3, deflate=True)
    pages = doc.page_count
    doc.close()
    return RenderResult(buf.getvalue(), pages, add_pages)


def preview_pngs(pdf: bytes, dpi: int = 72) -> list[bytes]:
    doc = pymupdf.open(stream=pdf, filetype="pdf")
    try:
        return [p.get_pixmap(dpi=dpi, annots=True).tobytes("png") for p in doc]
    finally:
        doc.close()


def safe_filename(data: dict, kind: str) -> str:
    """No ID numbers, names or emails: only property number/building and start date."""
    parts = ["Tenancy"]
    prop = domain.field_value(data, "property_no") or ""
    bld = domain.field_value(data, "building_name") or ""
    for p in (bld, prop):
        s = re.sub(r"[^A-Za-z0-9]+", "-", p).strip("-")[:30]
        if s:
            parts.append(s)
    start = domain.field_value(data, "start_date")
    if start:
        parts.append(start)
    parts.append({"print": "print", "editable": "editable", "docx": "addendum"}[kind])
    ext = "docx" if kind == "docx" else "pdf"
    return "_".join(parts) + f".{ext}"
