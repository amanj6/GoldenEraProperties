"""Renewing an uploaded contract PDF that has real text: change old values in place, on a copy.

The stored original is never touched: everything here works on bytes and returns new bytes.

For each old value:
  * every place it appears is found with its exact position (page text, form fields, notes);
  * a place is *confident* when it is in the official form's own box for that value, or when it
    is exactly the old value on the same line as that value's specific wording (for example
    "AED 3000/- Security Deposit"). Anything else is left for the user to decide and is never
    changed on its own;
  * an edit removes the old characters properly (PDF redaction, keeping lines and drawings, and
    blanking picture pixels only when a picture lies under the value), then writes the new value
    in the same place, size and colour, in the old value's format;
  * every edit is checked: the page is drawn before and after and must be unchanged outside the
    value's box, the old value must be gone from that spot and the new one readable there.
    An edit that fails a check is not applied, and the reason is given.

Signature areas (the form's known areas; elsewhere the space around "SIGNATURE" labels) lose
only pictures and notes that lie wholly inside them, and handwritten-style dates typed there.
The result is saved clean: no earlier revisions, no document information or XMP metadata, no
embedded files or scripts.
"""
from __future__ import annotations

import hashlib
import io
import re
from dataclasses import asdict, dataclass, field

import pymupdf
from PIL import Image, ImageChops

from .. import renewal as rn
from ..ocr.template_read import read_page
from .template_map import CURRENT, SIGNATURE_AREAS

DPI = 110
PAD = 2.5  # points around a value that may change (anti-aliasing)
DIFF_LEVEL = 48  # 0-255: smaller per-pixel differences are rendering noise
MAX_STRAY_PIXELS = 6
MIN_FONT = 6.0

# Words that make an exact old value on the same line a confident match.
PHRASES = {
    "contract_date": (r"contract\s+date|date\s+of\s+(the\s+)?contract|dated", "before"),
    "start_date": (r"start(ing)?(\s+date)?|from|commenc\w*|w\.?e\.?f\.?", "before"),
    "end_date": (r"end(ing)?(\s+date)?|to|until|till|expir\w*", "before"),
    "annual_rent": (r"annual\s+rent|yearly\s+rent|rent\s+amount", "line"),
    "contract_value": (r"contract\s+value", "line"),
    "security_deposit": (r"security\s+deposit|deposit", "line"),
    "admin_charge": (r"admin\w*\s+charges?|administration", "line"),
}
FORM_KEYS = ("contract_date", "start_date", "end_date", "annual_rent", "contract_value", "security_deposit")
_DATE_WORD = re.compile(r"\b\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}\b|\b\d{4}-\d{2}-\d{2}\b")


@dataclass
class Occurrence:
    id: str
    key: str
    page: int  # 0-based
    rect: tuple[float, float, float, float]
    found: str
    style: str
    where: str  # "form box", "text", "form field", "note"
    context: str
    confident: bool
    reason: str = ""


@dataclass
class Result:
    id: str
    key: str
    page: int
    status: str  # "changed", "skipped", "failed"
    reason: str = ""
    new_text: str = ""


@dataclass
class Report:
    results: list[Result] = field(default_factory=list)
    signatures: list[dict] = field(default_factory=list)
    kept: list[dict] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"results": [asdict(r) for r in self.results], "signatures": self.signatures, "kept": self.kept}


# --- reading ------------------------------------------------------------------------------

def _words(page) -> list[tuple]:
    return [(w[0], w[1], w[2], w[3], w[4], 1.0, w[5], w[6]) for w in page.get_text("words")]


def form_pages(doc) -> dict[int, dict]:
    """Pages that line up with the official form: {page index: read_page result}."""
    out = {}
    for i, page in enumerate(doc):
        words = [(w[0], w[1], w[2], w[3], w[4], 1.0) for w in page.get_text("words")]
        r = read_page({"words": words, "method": "pdf-text"})
        if r:
            out[i] = r
    return out


def _fit(r: dict):
    from ..ocr.template_read import Affine

    f = r["fit"]
    a = Affine.__new__(Affine)
    for k in "abcdef":
        setattr(a, k, f[k])
    a.det = a.a * a.e - a.b * a.d
    a.scale = abs(a.det) ** 0.5
    return a


def form_box(r: dict, key: str) -> pymupdf.Rect | None:
    """Where the form's own box for this value lies on the uploaded page."""
    box = CURRENT.fields.get(key)
    if box is None or box.page != r["template_page"]:
        return None
    fit = _fit(r)
    pts = [fit.fwd(x, y) for x, y in ((box.x0 - 2, box.line_y - 13), (box.x1 + 2, box.line_y + 3))]
    return pymupdf.Rect(min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts))


def read_values(pdf: bytes, ocr: bool = True) -> dict:
    """The old values the form's boxes hold, with where they are: read from the text, or with
    OCR on scanned pages (marked so: those must be checked)."""
    from ..ocr.parsers import _clean_value
    from ..ocr.template_read import read_page
    from . import amend_scan as sc

    doc = pymupdf.open(stream=pdf, filetype="pdf")
    pages = form_pages(doc)
    scanned: dict[int, dict] = {}
    if ocr:
        for i, pg in enumerate(doc):
            if i not in pages and sc.is_scan(pg):
                try:
                    words = sc.ocr_words(sc.render(pg))
                except Exception:  # Tesseract missing or failing: the values are typed instead
                    break
                r = read_page({"words": [w[:6] for w in words], "method": "ocr"})
                if r:
                    scanned[i] = r
    found: dict[str, dict] = {}
    about: dict[str, str] = {}
    for i, r in sorted({**pages, **scanned}.items()):
        for k in ("tenant_name", "property_no", "building_name"):
            if k in r["fields"] and k not in about:
                about[k] = r["fields"][k]["text"][:80]
        for key, v in r["fields"].items():
            if key not in FORM_KEYS or key in found:
                continue
            value = _clean_value(key, v["text"])
            if value not in (None, ""):
                found[key] = {"value": value, "text": v["text"], "page": i + 1, **({"ocr": True} if i in scanned else {})}
    return {"pages": doc.page_count, "form_pages": sorted(p + 1 for p in {**pages, **scanned}),
            "text_pages": sum(1 for p in doc if p.get_text("text").strip()), "values": found, "about": about}


def _lines(page) -> list[tuple[str, list[tuple[int, int, tuple]]]]:
    """Each text line as a string, with the character range of each word in it."""
    groups: dict[tuple[int, int], list] = {}
    for w in page.get_text("words"):
        groups.setdefault((w[5], w[6]), []).append(w)
    out = []
    for ws in groups.values():
        ws.sort(key=lambda w: w[0])
        text, spans = "", []
        for w in ws:
            if text:
                text += " "
            spans.append((len(text), len(text) + len(w[4]), w))
            text += w[4]
        out.append((text, spans))
    return out


def _phrase_ok(key: str, line: str, a: int) -> bool:
    pat, where = PHRASES.get(key, (None, None))
    if not pat:
        return False
    if where == "before":
        before = line[max(0, a - 28):a].lower()
        return re.search(r"(?:^|\W)(?:" + pat + r")\W*$", before) is not None
    return re.search(r"\b(?:" + pat + r")\b", line, re.I) is not None


def _variants(ch: dict) -> list[tuple[str, str]]:
    return rn.date_variants(ch["old"]) if ch["kind"] == "date" else rn.money_variants(ch["old"])


def match_lines(pi: int, line_list, changes: list[dict], box_of, rect_of, where: str) -> list[Occurrence]:
    """Occurrences of the old values in one page's lines (text or OCR), with the confidence rule:
    in the form's own box for the value, or the exact value next to its own wording."""
    out = []
    for ch in changes:
        variants = _variants(ch)
        if not variants:
            continue
        style_of = {t.lower(): st for t, st in variants}
        forms = [t for t, _s in variants]
        box = box_of(ch["key"])
        for line, spans in line_list:
            for a, b in rn._find(line, forms):
                rect = rect_of(line, spans, a, b)
                text = line[a:b]
                in_box = box is not None and box.contains(pymupdf.Point((rect.x0 + rect.x1) / 2, (rect.y0 + rect.y1) / 2))
                phrase = _phrase_ok(ch["key"], line, a)
                reason = ("In the form's own box for this value." if in_box else
                          "The exact old value, next to its own wording on the same line." if phrase else
                          "The same date or amount, but not next to wording that says what it is.")
                out.append(Occurrence(
                    id=f"{ch['key']}@{pi}:{round(rect.x0)}:{round(rect.y0)}", key=ch["key"], page=pi,
                    rect=tuple(round(v, 2) for v in rect), found=text, style=style_of.get(text.lower(), ""),
                    where="form box" if in_box and where == "text" else where, context=line[max(0, a - 60):b + 60],
                    confident=in_box or phrase, reason=reason))
    return out


def _dedupe(out: list[Occurrence]) -> list[Occurrence]:
    """One place can't be claimed by two values with different new figures."""
    seen: dict[tuple, Occurrence] = {}
    for o in out:
        k = (o.page, o.rect)
        if k in seen and seen[k].key != o.key:
            for x in (o, seen[k]):
                if x.where != "form box":
                    x.confident = False
                    x.reason = "This figure matches more than one value; choose which it is."
        seen.setdefault(k, o)
    return out


def find(pdf: bytes, changes: list[dict], skip: set[int] | frozenset = frozenset()) -> list[Occurrence]:
    """Every place each old value appears on pages with real text (skip: scanned pages).
    changes: [{key, kind, old}]"""
    doc = pymupdf.open(stream=pdf, filetype="pdf")
    pages = form_pages(doc)
    out: list[Occurrence] = []
    for pi, page in enumerate(doc):
        if pi in skip:
            continue

        def rect_of(line, spans, a, b, page=page):
            ws = [w for s0, s1, w in spans if s0 < b and a < s1]
            union = pymupdf.Rect(min(w[0] for w in ws), min(w[1] for w in ws), max(w[2] for w in ws), max(w[3] for w in ws))
            hits = page.search_for(line[a:b], clip=union + (-1, -1, 1, 1))
            return hits[0] if hits else union

        out += match_lines(pi, _lines(page), changes,
                           lambda key, pi=pi: form_box(pages[pi], key) if pi in pages else None, rect_of, "text")
        for ch in changes:
            style_of = dict(_variants(ch))
            box = form_box(pages[pi], ch["key"]) if pi in pages else None
            for wdg in page.widgets() or []:
                v = (wdg.field_value or "").strip() if isinstance(wdg.field_value, str) else ""
                if v and v in style_of:
                    r = wdg.rect
                    out.append(Occurrence(
                        id=f"{ch['key']}@{pi}:w:{wdg.xref}", key=ch["key"], page=pi, rect=tuple(r), found=v,
                        style=style_of[v], where="form field", context=f"Form field “{wdg.field_name}”",
                        confident=_phrase_ok(ch["key"], (wdg.field_name or "").replace("_", " "), 0) or
                        (box is not None and box.intersects(r)),
                        reason="A fillable field holding the old value."))
    return _dedupe(out)


def new_text(ch: dict, style: str) -> str:
    if ch["kind"] == "date":
        return rn.format_date_as(ch["new"], style or "dd/mm/yyyy")
    return rn.format_money_as(int(ch["new"]), style or "comma")


# --- editing --------------------------------------------------------------------------------

def _render(page) -> Image.Image:
    """The page's own content, without annotations or form fields: MuPDF may redraw an empty
    signature field differently after any change to the page, so those are checked apart."""
    pix = page.get_pixmap(dpi=DPI, alpha=False, annots=False)
    return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)


def _annot_list(page) -> list[tuple]:
    """Each annotation and form field, by type and place: an edit must leave all of them."""
    items = [("a", a.type[0], tuple(round(x, 1) for x in a.rect)) for a in page.annots()]
    items += [("w", w.field_type, tuple(round(x, 1) for x in w.rect)) for w in page.widgets() or []]
    return sorted(items)


def _stray(before: Image.Image, after: Image.Image, allowed: list[pymupdf.Rect]) -> int:
    """How many pixels differ outside the allowed boxes."""
    k = DPI / 72
    diff = ImageChops.difference(before, after).convert("L").point(lambda v: 255 if v > DIFF_LEVEL else 0)
    if allowed:
        from PIL import ImageDraw

        dr = ImageDraw.Draw(diff)
        for r in allowed:
            dr.rectangle([int(r.x0 * k) - 1, int(r.y0 * k) - 1, int(r.x1 * k) + 1, int(r.y1 * k) + 1], fill=0)
    return sum(1 for v in diff.getdata() if v)


def _style(page, rect: pymupdf.Rect) -> dict:
    best = None
    for b in page.get_text("dict", clip=rect + (-1, -1, 1, 1))["blocks"]:
        for ln in b.get("lines", []):
            for sp in ln["spans"]:
                r = pymupdf.Rect(sp["bbox"])
                if r.intersects(rect) and sp["text"].strip():
                    area = (r & rect).get_area()
                    if best is None or area > best[0]:
                        best = (area, sp)
    if not best:
        return {"size": max(MIN_FONT, rect.height * 0.8), "color": (0, 0, 0), "font": "helv", "origin_y": rect.y1 - rect.height * 0.22}
    sp = best[1]
    c = sp["color"]
    name = (sp.get("font") or "").lower()
    bold = "bold" in name or bool(sp.get("flags", 0) & 16)
    serif = any(s in name for s in ("times", "serif", "roman", "georgia", "garamond"))
    font = ("tibo" if bold else "tiro") if serif else ("hebo" if bold else "helv")
    return {"size": float(sp["size"]), "color": ((c >> 16 & 255) / 255, (c >> 8 & 255) / 255, (c & 255) / 255),
            "font": font, "origin_y": float(sp["origin"][1])}


def _room_right(page, rect: pymupdf.Rect) -> float:
    """How far a longer value can grow to the right before touching other text or the edge."""
    limit = page.rect.x1 - 18
    for w in page.get_text("words"):
        if w[0] >= rect.x1 - 0.5 and w[1] < rect.y1 - 1 and w[3] > rect.y0 + 1:
            limit = min(limit, w[0] - 1.5)
    return limit


def _tj_numbers(stream: bytes) -> list[tuple[int, int, float]]:
    """(start, end, value) of every number inside TJ arrays of a content stream."""
    out = []
    for m in re.finditer(rb"\[", stream):
        i, n = m.end(), len(stream)
        found = []
        while i < n and stream[i:i + 1] != b"]":
            c = stream[i:i + 1]
            if c == b"(":
                depth, i = 1, i + 1
                while i < n and depth:
                    if stream[i:i + 1] == b"\\":
                        i += 2
                        continue
                    depth += {b"(": 1, b")": -1}.get(stream[i:i + 1], 0)
                    i += 1
            elif c == b"<":
                i = stream.find(b">", i) + 1 or n
            else:
                num = re.match(rb"[-+]?(?:\d+\.?\d*|\.\d+)", stream[i:])
                if num:
                    found.append((i, i + num.end(), float(num.group())))
                    i += num.end()
                else:
                    i += 1
        if re.match(rb"\]\s*TJ", stream[i:i + 8]):
            out += found
    return out


def _fix_gap(doc, page, removed_width: float, dx: float, size: float) -> bool:
    """MuPDF's redaction leaves a gap one glyph too narrow, so the rest of the line moves left
    by dx. Widen that gap (the one TJ number of the expected size) back to the removed width."""
    want = -(removed_width + dx) * 1000 / size
    hits = []
    for xref in page.get_contents():
        st = doc.xref_stream(xref)
        hits += [(xref, a, b, v) for a, b, v in _tj_numbers(st) if abs(v - want) <= max(2.0, abs(want) * 0.002)]
    if len(hits) != 1:
        return False
    xref, a, b, v = hits[0]
    st = doc.xref_stream(xref)
    doc.update_stream(xref, st[:a] + f"{v + dx * 1000 / size:.4f}".encode() + st[b:])
    return True


def _right_words(page, rect: pymupdf.Rect) -> list[tuple[str, float]]:
    return [(w[4], w[0]) for w in sorted(page.get_text("words"), key=lambda w: w[0])
            if w[0] >= rect.x1 - 0.5 and w[1] < rect.y1 - 1 and w[3] > rect.y0 + 1]


def edit_text(pdf: bytes, occ: Occurrence, text: str) -> tuple[bytes | None, str]:
    """One checked edit. Returns (new bytes, "") or (None, why it wasn't applied)."""
    doc = pymupdf.open(stream=pdf, filetype="pdf")
    page = doc[occ.page]
    rect = pymupdf.Rect(occ.rect)
    st = _style(page, rect)
    size = st["size"]
    width = pymupdf.get_text_length(text, fontname=st["font"], fontsize=size)
    room = _room_right(page, rect) - rect.x0
    while width > room and size > max(MIN_FONT, st["size"] * 0.85):
        size -= 0.25
        width = pymupdf.get_text_length(text, fontname=st["font"], fontsize=size)
    if width > room:
        return None, "The new value is longer than the space for it and can't be written legibly there."
    before = _render(page)
    annots_before = _annot_list(page)
    under_image = any(pymupdf.Rect(i["bbox"]).intersects(rect) for i in page.get_image_info())
    page.add_redact_annot(rect, fill=False)
    right = _right_words(page, rect)
    page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_PIXELS if under_image else pymupdf.PDF_REDACT_IMAGE_NONE,
                          graphics=pymupdf.PDF_REDACT_LINE_ART_NONE, text=pymupdf.PDF_REDACT_TEXT_REMOVE)
    after = {t: x for t, x in _right_words(page, pymupdf.Rect(rect.x0 - 40, rect.y0, rect.x0 - 40, rect.y1))}
    shifts = [after[t] - x for t, x in right if t in after]
    if shifts and abs(dx := sorted(shifts)[len(shifts) // 2]) > 0.05:
        if not _fix_gap(doc, page, rect.width, dx, st["size"]):
            return None, "Removing the old value would move the rest of the line, so it was left as it is."
    page.insert_text((rect.x0, st["origin_y"]), text, fontname=st["font"], fontsize=size, color=st["color"])
    new_rect = pymupdf.Rect(rect.x0, rect.y0, max(rect.x1, rect.x0 + width), rect.y1)
    allowed = [new_rect + (-PAD, -PAD, PAD, PAD)]
    stray = _stray(before, _render(page), allowed)
    if stray > MAX_STRAY_PIXELS or _annot_list(page) != annots_before:
        return None, "Changing it would also change nearby print (lines, text or pictures), so it was left as it is."
    got = page.get_text("text", clip=new_rect + (-0.5, -0.5, 0.5, 0.5))
    norm = lambda t: re.sub(r"\s+", " ", t).strip()  # noqa: E731
    if norm(text) not in norm(got):
        return None, "The new value couldn't be read back after writing it, so it was left as it is."
    if occ.found not in text and occ.found in norm(got):
        return None, "The old value could still be read in that spot, so the change was not applied."
    return doc.tobytes(), ""


def edit_widget(pdf: bytes, occ: Occurrence, text: str) -> tuple[bytes | None, str]:
    doc = pymupdf.open(stream=pdf, filetype="pdf")
    xref = int(occ.id.rsplit(":", 1)[1])
    for w in doc[occ.page].widgets() or []:
        if w.xref == xref:
            w.field_value = text
            w.update()
            return doc.tobytes(), ""
    return None, "The form field could not be found again."


# --- signatures --------------------------------------------------------------------------

def signature_areas(doc) -> dict[int, list[pymupdf.Rect]]:
    out: dict[int, list[pymupdf.Rect]] = {}
    pages = form_pages(doc)
    for pi, page in enumerate(doc):
        areas = []
        if pi in pages:
            fit = _fit(pages[pi])
            for x0, y0, x1, y1 in SIGNATURE_AREAS.get(pages[pi]["template_page"], []):
                pts = [fit.fwd(x, y) for x, y in ((x0, y0), (x1, y1))]
                areas.append(pymupdf.Rect(pts[0][0], pts[0][1], pts[1][0], pts[1][1]))
        else:
            for w in page.get_text("words"):
                if re.fullmatch(r"(?i)signature:?", w[4]):
                    areas.append(pymupdf.Rect(max(0, w[0] - 160), max(0, w[1] - 70), min(page.rect.x1, w[2] + 200),
                                              min(page.rect.y1, w[3] + 40)))
        if areas:
            out[pi] = areas
    return out


def clear_signatures(pdf: bytes, extra: dict[int, list[tuple]] | None = None,
                     skip: set[int] | frozenset = frozenset()) -> tuple[bytes, list[dict], list[dict]]:
    """Remove pictures, notes and typed dates lying wholly inside signature areas (not on the
    skipped, scanned pages). Returns (bytes, removed [{page, what}], kept [{page, what, why}])."""
    doc = pymupdf.open(stream=pdf, filetype="pdf")
    areas = {p: a for p, a in signature_areas(doc).items() if p not in skip}
    for p, rs in (extra or {}).items():
        areas.setdefault(int(p), []).extend(pymupdf.Rect(r) for r in rs)
    removed, kept = [], []
    inside = lambda r, A: any((a + (-1, -1, 1, 1)).contains(pymupdf.Rect(r)) for a in A)  # noqa: E731
    for pi, rs in areas.items():
        page = doc[pi]
        for an in list(page.annots() or []):
            if inside(an.rect, rs):
                removed.append({"page": pi + 1, "what": f"{an.type[1]} note"})
                page.delete_annot(an)
            elif any(an.rect.intersects(a) for a in rs) and an.type[0] in (pymupdf.PDF_ANNOT_STAMP, pymupdf.PDF_ANNOT_INK):
                kept.append({"page": pi + 1, "what": f"{an.type[1]} note", "why": "Only partly inside a signature area."})
        for wdg in list(page.widgets() or []):
            if wdg.field_type == pymupdf.PDF_WIDGET_TYPE_SIGNATURE and inside(wdg.rect, rs):
                removed.append({"page": pi + 1, "what": "signature field"})
                page.delete_widget(wdg)
        infos = page.get_image_info(xrefs=True)
        targets = []
        for im in infos:
            r = pymupdf.Rect(im["bbox"])
            if r.is_empty or not any(r.intersects(a) for a in rs):
                continue
            if not inside(r, rs):
                kept.append({"page": pi + 1, "what": "picture", "why": "Only partly inside a signature area (for example a logo)."})
                continue
            others = [pymupdf.Rect(o["bbox"]) for o in infos if o is not im and pymupdf.Rect(o["bbox"]).intersects(r)
                      and not inside(o["bbox"], rs)]
            if others:
                kept.append({"page": pi + 1, "what": "picture", "why": "It overlaps another picture that must stay."})
                continue
            targets.append(r)
        dates = [pymupdf.Rect(w[:4]) for w in page.get_text("words") if _DATE_WORD.search(w[4]) and inside(w[:4], rs)]
        # Two passes: removing a picture never touches text (a label it overlaps stays whole),
        # and removing a typed date never touches pictures.
        for rects, kw in ((targets, {"images": pymupdf.PDF_REDACT_IMAGE_REMOVE, "text": pymupdf.PDF_REDACT_TEXT_NONE}),
                          (dates, {"images": pymupdf.PDF_REDACT_IMAGE_NONE, "text": pymupdf.PDF_REDACT_TEXT_REMOVE})):
            if rects:
                for r in rects:
                    page.add_redact_annot(r, fill=False)
                page.apply_redactions(graphics=pymupdf.PDF_REDACT_LINE_ART_NONE, **kw)
        removed += [{"page": pi + 1, "what": "picture (signature or stamp)"} for _ in targets]
        removed += [{"page": pi + 1, "what": "date written in a signature area"} for _ in dates]
    return doc.tobytes(), removed, kept


# --- saving ---------------------------------------------------------------------------------

def clean_save(pdf: bytes) -> bytes:
    doc = pymupdf.open(stream=pdf, filetype="pdf")
    doc.scrub(attached_files=True, clean_pages=False, embedded_files=True, hidden_text=False, javascript=True,
              metadata=True, redactions=False, remove_links=False, reset_fields=False, reset_responses=True,
              thumbnails=True, xml_metadata=True)
    doc.set_metadata({})
    buf = io.BytesIO()
    doc.save(buf, garbage=4, deflate=True, clean=True, incremental=False)
    return buf.getvalue()


# --- the whole renewal ----------------------------------------------------------------------

def blank_text_area(pdf: bytes, page: int, rect: tuple) -> bytes:
    """Make an area blank on a text page: text, picture pixels and drawings wholly inside go; notes
    wholly inside are deleted."""
    doc = pymupdf.open(stream=pdf, filetype="pdf")
    pg = doc[page]
    r = pymupdf.Rect(rect)
    for an in list(pg.annots() or []):
        if (r + (-1, -1, 1, 1)).contains(an.rect):
            pg.delete_annot(an)
    pg.add_redact_annot(r, fill=False)
    pg.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_PIXELS, graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_COVERED,
                        text=pymupdf.PDF_REDACT_TEXT_REMOVE)
    return doc.tobytes()


def _manual_occ(m: dict, ch: dict, page, scan: bool) -> Occurrence:
    """A place the user pointed to. Its format follows the old value's if it is there."""
    pi = int(m["page"]) - 1
    r = pymupdf.Rect(m["rect"])
    found, style = "", ""
    if not scan:
        got = " ".join(page.get_text("text", clip=r).split())
        for t, st in _variants(ch):
            if t.lower() in got.lower():
                found, style = t, st
                break
        if found:
            hits = page.search_for(found, clip=r + (-1, -1, 1, 1))
            if hits:
                r = hits[0]
    return Occurrence(id=f"{ch['key']}@{pi}:m:{round(r.x0)}:{round(r.y0)}", key=ch["key"], page=pi,
                      rect=tuple(round(v, 2) for v in r), found=found, style=style, where="pointed",
                      context="", confident=True, reason="You pointed to this place.")


def renew(pdf: bytes, changes: list[dict], decisions: dict[str, str] | None = None,
          extra_signature_areas: dict[int, list[tuple]] | None = None,
          manual: list[dict] | None = None, blank: list[dict] | None = None) -> tuple[bytes, dict]:
    """changes: [{key, kind, old, new}] (only those whose value changes). decisions: {occurrence id:
    "change"|"keep"} for places that weren't confident. manual: [{key, page (1-based), rect (points)}]
    places the user pointed to. blank: [{page, rect}] areas to make blank.
    Returns (new PDF bytes, report)."""
    from . import amend_scan as sc
    from ..ocr.template_read import read_page

    decisions = decisions or {}
    by_key = {c["key"]: c for c in changes}
    doc = pymupdf.open(stream=pdf, filetype="pdf")
    scans = {i for i, pg in enumerate(doc) if sc.is_scan(pg)}
    occs = find(pdf, changes, skip=scans)
    # Scanned pages: OCR with word boxes (pixels), lined up with the form where it is one.
    ctx: dict[int, dict] = {}
    for pi in sorted(scans):
        img = sc.render(doc[pi])
        words = sc.ocr_words(img)
        form = read_page({"words": [w[:6] for w in words], "method": "ocr"})

        def rect_of(line, spans, a, b):
            ws = [(s0, s1, w) for s0, s1, w in spans if s0 < b and a < s1]
            (f0, f1, w0), (l0, l1, w1) = ws[0], ws[-1]
            # Part of a word ("4250/-"): split it by character widths, not by character count.
            tl = lambda s: pymupdf.get_text_length(s, fontname="helv", fontsize=10) or 1.0  # noqa: E731
            x0 = w0[0] + (w0[2] - w0[0]) * tl(w0[4][:max(0, a - f0)]) / tl(w0[4]) if a > f0 else w0[0]
            x1 = w1[2] - (w1[2] - w1[0]) * tl(w1[4][len(w1[4]) - max(0, l1 - b):]) / tl(w1[4]) if l1 > b else w1[2]
            y0, y1 = min(w[1] for *_x, w in ws), max(w[3] for *_x, w in ws)
            return pymupdf.Rect(x0, y0, x1, y1) / sc.K  # pixels -> points

        def box_of(key, form=form):
            if not form:
                return None
            b = form_box(form, key)
            return b / sc.K if b is not None else None

        occs += match_lines(pi, sc.lines(words), changes, box_of, rect_of, "scan")
        ctx[pi] = {"img": img, "words": words, "form": form, "boxes": []}
    occs = _dedupe(occs)
    for m in manual or []:
        ch = by_key.get(m.get("key"))
        pi = int(m.get("page", 0)) - 1
        if ch and 0 <= pi < doc.page_count:
            o = _manual_occ(m, ch, doc[pi], pi in scans)
            occs = [x for x in occs if not (x.page == o.page and pymupdf.Rect(x.rect).intersects(pymupdf.Rect(o.rect)))]
            occs.append(o)

    rep = Report()
    pairs: list[tuple[Result, Occurrence]] = []
    cur = pdf
    for o in sorted(occs, key=lambda x: (x.page, -x.rect[1], -x.rect[0])):
        ch = by_key[o.key]
        if not o.confident and decisions.get(o.id) != "change":
            pairs.append((Result(o.id, o.key, o.page + 1, "skipped", o.reason), o))
            continue
        text = new_text(ch, o.style)
        if o.page in scans:
            c = ctx[o.page]
            box = tuple(v * sc.K for v in o.rect)
            room = sc.room_right(c["words"], box, c["img"].width)
            new, written, why = sc.patch(c["img"], box, text, room, o.found)
            if new is None:
                pairs.append((Result(o.id, o.key, o.page + 1, "failed", why, text), o))
                continue
            if sc.changed_outside(c["img"], new, [written]) > 0:
                pairs.append((Result(o.id, o.key, o.page + 1, "failed",
                                     "Changing it would also change nearby print, so it was left as it is.", text), o))
                continue
            c["img"] = new
            ok = sc.same_value(sc.read_box(new, written), text, o.found)
            pairs.append((Result(o.id, o.key, o.page + 1, "changed" if ok else "check",
                                 "" if ok else "Changed on the scan, but reading it back didn't confirm it: look at it.",
                                 text), o))
            continue
        fn = edit_widget if o.where == "form field" else edit_text
        if o.where == "pointed" and not o.found:
            nxt, why = _replace_pointed(cur, o, text)
        else:
            nxt, why = fn(cur, o, text)
        if nxt is None:
            pairs.append((Result(o.id, o.key, o.page + 1, "failed", why, text), o))
        else:
            cur = nxt
            pairs.append((Result(o.id, o.key, o.page + 1, "changed", "", text), o))

    # Signatures on text pages; areas to blank on text pages.
    cur, rep.signatures, rep.kept = clear_signatures(cur, extra_signature_areas, skip=scans)
    for bl in blank or []:
        pi = int(bl.get("page", 0)) - 1
        if 0 <= pi < doc.page_count and pi not in scans:
            cur = blank_text_area(cur, pi, tuple(bl["rect"]))
            rep.signatures.append({"page": pi + 1, "what": "area you blanked"})
    # Scanned pages: signatures, blanked areas, then the edited picture replaces the page.
    if scans:
        d2 = pymupdf.open(stream=cur, filetype="pdf")
        for pi in sorted(scans):
            c = ctx[pi]
            img = c["img"]
            if c["form"]:
                fit = _fit(c["form"])
                areas = []
                for x0, y0, x1, y1 in SIGNATURE_AREAS.get(c["form"]["template_page"], []):
                    (u0, v0), (u1, v1) = fit.fwd(x0, y0), fit.fwd(x1, y1)
                    areas.append((min(u0, u1), min(v0, v1), max(u0, u1), max(v0, v1)))
                tpl = sc._template_on_scan(c["form"]["template_page"], fit, img.size)
                img, n = sc.clear_form_signatures(img, areas, tpl)
                rep.signatures += [{"page": pi + 1, "what": "ink in a signature area (scan)"}] * n
            else:
                areas = [(max(0, w[0] - 160 * sc.K), max(0, w[1] - 70 * sc.K), w[2] + 200 * sc.K, w[3] + 40 * sc.K)
                         for w in c["words"] if re.fullmatch(r"(?i)signature:?", w[4])]
                img, n = sc.clear_coloured_ink(img, areas, c["words"])
                rep.signatures += [{"page": pi + 1, "what": "coloured ink or a date near a signature label (scan)"}] * n
                if areas:
                    rep.kept.append({"page": pi + 1, "what": "black ink near a signature label",
                                     "why": "On a scan, black ink isn't removed automatically: blank it by hand if needed."})
            for bl in blank or []:
                if int(bl.get("page", 0)) - 1 == pi:
                    img = sc.fill(img, tuple(v * sc.K for v in bl["rect"]))
                    rep.signatures.append({"page": pi + 1, "what": "area you blanked"})
            sc.to_page(d2, pi, img)
        cur = d2.tobytes()
    out = clean_save(cur)
    # Check the saved file again: every change on a text page must still read as the new value.
    doc = pymupdf.open(stream=out, filetype="pdf")
    for r, o in pairs:
        if r.status == "changed" and o.where not in ("form field",) and o.page not in scans:
            got = doc[o.page].get_text("text", clip=pymupdf.Rect(o.rect) + (-1, -1, 60, 1))
            if r.new_text not in " ".join(got.split()):
                r.status, r.reason = "failed", "The saved file didn't read back as the new value."
    rep.results = [r for r, _o in pairs]
    return out, {**rep.as_dict(), "occurrences": [asdict(o) for _r, o in pairs],
                 "scan_pages": sorted(p + 1 for p in scans), "sha256": hashlib.sha256(out).hexdigest()}


def _replace_pointed(pdf: bytes, o: Occurrence, text: str) -> tuple[bytes | None, str]:
    """A pointed place where the old value's text wasn't found inside the box: whatever text is in
    the box is replaced, with the same checks as any edit."""
    doc = pymupdf.open(stream=pdf, filetype="pdf")
    got = " ".join(doc[o.page].get_text("text", clip=pymupdf.Rect(o.rect)).split())
    if not got:
        return None, "There is no text in the box you drew. Draw it around the value."
    words = [w for w in doc[o.page].get_text("words") if pymupdf.Rect(w[:4]).intersects(pymupdf.Rect(o.rect))]
    r = pymupdf.Rect(min(w[0] for w in words), min(w[1] for w in words), max(w[2] for w in words), max(w[3] for w in words))
    o2 = Occurrence(**{**asdict(o), "rect": tuple(r), "found": got})
    return edit_text(pdf, o2, text)
