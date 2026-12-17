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


def read_values(pdf: bytes) -> dict:
    """The old values the form's boxes hold, read from the text, with where they are."""
    from ..ocr.parsers import _clean_value

    doc = pymupdf.open(stream=pdf, filetype="pdf")
    pages = form_pages(doc)
    found: dict[str, dict] = {}
    for i, r in pages.items():
        for key, v in r["fields"].items():
            if key not in FORM_KEYS or key in found:
                continue
            value = _clean_value(key, v["text"])
            if value not in (None, ""):
                found[key] = {"value": value, "text": v["text"], "page": i + 1}
    return {"pages": doc.page_count, "form_pages": sorted(p + 1 for p in pages),
            "text_pages": sum(1 for p in doc if p.get_text("text").strip()), "values": found}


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


def find(pdf: bytes, changes: list[dict]) -> list[Occurrence]:
    """Every place each old value appears. changes: [{key, kind, old}]"""
    doc = pymupdf.open(stream=pdf, filetype="pdf")
    pages = form_pages(doc)
    out: list[Occurrence] = []
    for ch in changes:
        variants = rn.date_variants(ch["old"]) if ch["kind"] == "date" else rn.money_variants(ch["old"])
        if not variants:
            continue
        style_of = dict(variants)
        forms = [t for t, _s in variants]
        for pi, page in enumerate(doc):
            box = form_box(pages[pi], ch["key"]) if pi in pages else None
            for line, spans in _lines(page):
                for a, b in rn._find(line, forms):
                    ws = [w for s0, s1, w in spans if s0 < b and a < s1]
                    union = pymupdf.Rect(min(w[0] for w in ws), min(w[1] for w in ws),
                                         max(w[2] for w in ws), max(w[3] for w in ws))
                    text = line[a:b]
                    hits = page.search_for(text, clip=union + (-1, -1, 1, 1))
                    rect = hits[0] if hits else union
                    style = style_of.get(text) or style_of.get(next((f for f in forms if f.lower() == text.lower()),
                                                                    ""), "")
                    in_box = box is not None and box.contains(pymupdf.Point((rect.x0 + rect.x1) / 2,
                                                                           (rect.y0 + rect.y1) / 2))
                    phrase = _phrase_ok(ch["key"], line, a)
                    conf = in_box or phrase
                    reason = ("In the form's own box for this value." if in_box else
                              "The exact old value, next to its own wording on the same line." if phrase else
                              "The same date or amount, but not next to wording that says what it is.")
                    out.append(Occurrence(
                        id=f"{ch['key']}@{pi}:{round(rect.x0)}:{round(rect.y0)}", key=ch["key"], page=pi,
                        rect=tuple(round(v, 2) for v in rect), found=text, style=style,
                        where="form box" if in_box else "text", context=line[max(0, a - 60):b + 60],
                        confident=conf, reason=reason))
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
    # One place can't be claimed by two values with different new figures.
    seen: dict[tuple, Occurrence] = {}
    for o in out:
        k = (o.page, o.rect)
        if k in seen and seen[k].key != o.key:
            for x in (o, seen[k]):
                if not (x.where == "form box"):
                    x.confident = False
                    x.reason = "This figure matches more than one value; choose which it is."
        seen.setdefault(k, o)
    return out


def new_text(ch: dict, style: str) -> str:
    if ch["kind"] == "date":
        return rn.format_date_as(ch["new"], style or "dd/mm/yyyy")
    return rn.format_money_as(int(ch["new"]), style or "comma")


# --- editing --------------------------------------------------------------------------------

def _render(page) -> Image.Image:
    pix = page.get_pixmap(dpi=DPI, alpha=False, annots=True)
    return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)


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
    if stray > MAX_STRAY_PIXELS:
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


def clear_signatures(pdf: bytes, extra: dict[int, list[tuple]] | None = None) -> tuple[bytes, list[dict], list[dict]]:
    """Remove pictures, notes and typed dates lying wholly inside signature areas.
    Returns (bytes, removed [{page, what}], kept [{page, what, why}])."""
    doc = pymupdf.open(stream=pdf, filetype="pdf")
    areas = signature_areas(doc)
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

def renew(pdf: bytes, changes: list[dict], decisions: dict[str, str] | None = None,
          extra_signature_areas: dict[int, list[tuple]] | None = None) -> tuple[bytes, dict]:
    """changes: [{key, kind, old, new}] (only those whose value changes). decisions: {occurrence id:
    "change"|"keep"} for places that weren't confident. Returns (new PDF bytes, report)."""
    decisions = decisions or {}
    by_key = {c["key"]: c for c in changes}
    occs = find(pdf, changes)
    rep = Report()
    cur = pdf
    for o in sorted(occs, key=lambda x: (x.page, -x.rect[1], -x.rect[0])):
        ch = by_key[o.key]
        if not o.confident and decisions.get(o.id) != "change":
            rep.results.append(Result(o.id, o.key, o.page + 1, "skipped", o.reason))
            continue
        text = new_text(ch, o.style)
        fn = edit_widget if o.where == "form field" else edit_text
        nxt, why = fn(cur, o, text)
        if nxt is None:
            rep.results.append(Result(o.id, o.key, o.page + 1, "failed", why, text))
        else:
            cur = nxt
            rep.results.append(Result(o.id, o.key, o.page + 1, "changed", "", text))
    cur, rep.signatures, rep.kept = clear_signatures(cur, extra_signature_areas)
    out = clean_save(cur)
    # Check the saved file again: every change must still read as the new value.
    doc = pymupdf.open(stream=out, filetype="pdf")
    for r, o in zip(rep.results, sorted(occs, key=lambda x: (x.page, -x.rect[1], -x.rect[0]))):
        if r.status == "changed" and o.where != "form field":
            got = doc[o.page].get_text("text", clip=pymupdf.Rect(o.rect) + (-1, -1, 60, 1))
            if r.new_text not in " ".join(got.split()):
                r.status, r.reason = "failed", "The saved file didn't read back as the new value."
    occ_list = [asdict(o) for o in occs]
    return out, {**rep.as_dict(), "occurrences": occ_list, "sha256": hashlib.sha256(out).hexdigest()}
