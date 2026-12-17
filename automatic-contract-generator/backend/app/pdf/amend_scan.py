"""Renewing scanned or photographed pages: the page is a picture, so values are changed in pixels.

  * the page is drawn at DPI and read with Tesseract, keeping each word's box;
  * old values are found as on text pages (amend.find_in_lines): confident only in the form's own
    box (the scan is lined up with the official form) or next to the value's own wording;
  * a change fills the value's box with the paper colour around it and draws the new value in the
    old ink colour at the same height; a box whose surroundings aren't plain paper (other print,
    lines, shading touching it) is not patched;
  * every change is read again with OCR. One that doesn't read back as the new value is kept but
    marked "check", never shown as verified;
  * signatures: on form pages, ink inside the signature areas that isn't part of the printed
    form (compared with the blank form lined up on the scan) is removed; on other pages only
    blue or red ink (pen, stamps) near "SIGNATURE" labels is removed, and black ink is left for
    the user to blank by hand;
  * the page in the output is the edited picture only: no text layer, so no old values hidden
    underneath.
Nothing here promises an invisible patch: paper texture, shadows and fonts differ.
"""
from __future__ import annotations

import io
import os
import re

import pymupdf
from PIL import Image, ImageChops, ImageFilter, ImageOps

DPI = 200
K = DPI / 72  # pixels per point
PAD = 3  # px


def is_scan(page) -> bool:
    """No visible text, and a picture on the page (an invisible OCR layer doesn't count as text)."""
    for b in page.get_text("dict")["blocks"]:
        for ln in b.get("lines", []):
            for sp in ln["spans"]:
                if sp["text"].strip() and sp.get("alpha", 255) > 0:
                    return False
    return bool(page.get_image_info())


def render(page) -> Image.Image:
    pix = page.get_pixmap(dpi=DPI, alpha=False, annots=True)
    return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)


# --- OCR -----------------------------------------------------------------------------------

def _tess():
    import pytesseract

    pytesseract.pytesseract.tesseract_cmd = os.environ.get("TESSERACT_CMD", "tesseract")
    return pytesseract


def _ocr_pass(img, psm: int, tag: str) -> list[tuple]:
    t = _tess()
    d = t.image_to_data(img, lang="eng", config=f"--oem 1 --psm {psm}", output_type=t.Output.DICT,
                        timeout=int(os.environ.get("OCR_TIMEOUT_S", "60")))
    out = []
    for i, w in enumerate(d["text"]):
        w = (w or "").strip()
        if not w or float(d["conf"][i]) < 30:
            continue
        x, y, ww, hh = d["left"][i], d["top"][i], d["width"][i], d["height"][i]
        out.append((x, y, x + ww, y + hh, w, float(d["conf"][i]) / 100,
                    (tag, d["block_num"][i], d["par_num"][i]), d["line_num"][i]))
    return out


def ocr_words(img: Image.Image) -> list[tuple]:
    """[(x0, y0, x1, y1, text, conf, block, line)] in pixels of img. A page-layout pass, then a
    sparse-text pass for small words on shaded bands that the first pass skips."""
    g = ImageOps.autocontrast(img.convert("L"), cutoff=1)
    words = _ocr_pass(g, 3, "a")
    extra = [w for w in _ocr_pass(g, 11, "b")
             if not any(w[0] < v[2] and v[0] < w[2] and w[1] < v[3] and v[1] < w[3] for v in words)]
    return words + extra


def lines(words: list[tuple]) -> list[tuple[str, list]]:
    groups: dict = {}
    for w in words:
        groups.setdefault((w[6], w[7]), []).append(w)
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


def read_box(img: Image.Image, box: tuple) -> str:
    """OCR one small area (a single line), enlarged for a better read."""
    t = _tess()
    x0, y0, x1, y1 = (int(v) for v in box)
    crop = img.crop((max(0, x0 - 8), max(0, y0 - 6), x1 + 8, y1 + 6)).convert("L")
    crop = ImageOps.autocontrast(crop.resize((crop.width * 2, crop.height * 2), Image.LANCZOS), cutoff=1)
    return t.image_to_string(crop, lang="eng", config="--oem 1 --psm 7").strip()


def same_value(read: str, text: str, old: str = "") -> bool:
    """The new value is read there, and the old one isn't."""
    keep = lambda s: re.sub(r"[^0-9A-Za-z]", "", s).lower()  # noqa: E731
    if keep(text) == "" or keep(text) not in keep(read):
        return False
    return not old or keep(old) in keep(text) or keep(old) not in keep(read)


# --- pixels ---------------------------------------------------------------------------------

def _ring(img: Image.Image, box: tuple, width: int = 3) -> list[tuple]:
    x0, y0, x1, y1 = box
    px = img.load()
    W, H = img.size
    out = []
    for x in range(max(0, x0 - width), min(W, x1 + width)):
        for y in list(range(max(0, y0 - width), max(0, y0))) + list(range(min(H, y1), min(H, y1 + width))):
            out.append(px[x, y])
    for y in range(max(0, y0), min(H, y1)):
        for x in list(range(max(0, x0 - width), max(0, x0))) + list(range(min(W, x1), min(W, x1 + width))):
            out.append(px[x, y])
    return out


def _median(vals: list[tuple]) -> tuple:
    return tuple(sorted(v[i] for v in vals)[len(vals) // 2] for i in range(3))


def _lum(c) -> float:
    return 0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2]


def paper(img: Image.Image, box: tuple) -> tuple[tuple, float]:
    """The paper colour around a box and how much of the surroundings is print (0..1)."""
    ring = _ring(img, box)
    if not ring:
        return (255, 255, 255), 1.0
    bg = _median(ring)
    dark = sum(1 for c in ring if _lum(c) < _lum(bg) - 70) / len(ring)
    return bg, dark


def ink(img: Image.Image, box: tuple, bg: tuple) -> tuple:
    """The old value's ink: the darkest third of its pixels (edges are lighter, anti-aliased)."""
    px = img.crop(box).getdata()
    dark = sorted((c for c in px if _lum(c) < _lum(bg) - 80), key=_lum)
    return _median(dark[: max(1, len(dark) // 3)]) if dark else (20, 20, 20)


def _text_mask(text: str, height_px: float) -> Image.Image:
    """The new value drawn as a grey mask (255 = ink), digits about height_px tall."""
    size = height_px / 0.72  # cap height of Helvetica is about 0.72 em
    width = pymupdf.get_text_length(text, fontname="helv", fontsize=size) + 4
    doc = pymupdf.open()
    p = doc.new_page(width=width, height=size * 1.3)
    p.insert_text((2, size * 1.0), text, fontname="helv", fontsize=size)
    pix = p.get_pixmap(dpi=72, alpha=False)
    g = Image.frombytes("RGB", (pix.width, pix.height), pix.samples).convert("L")
    m = ImageOps.invert(g)
    bbox = m.point(lambda v: 255 if v > 40 else 0).getbbox()
    return m.crop(bbox) if bbox else m


def patch(img: Image.Image, box: tuple, text: str, room_right: int, old_text: str = "") -> tuple[Image.Image | None, tuple, str]:
    """Replace the value in box with text, about as wide per character as the old value. Returns
    (new image, written box, "") or (None, box, why)."""
    x0, y0, x1, y1 = (int(v) for v in box)
    b = (x0 - PAD, y0 - PAD, x1 + PAD, y1 + PAD)
    bg, dark = paper(img, b)
    if dark > 0.12:
        return None, b, "Other print touches this value on the scan, so it couldn't be replaced cleanly."
    colour = ink(img, (x0, y0, x1, y1), bg)
    m = _text_mask(text, (y1 - y0) * 0.92)
    if old_text:
        target = (x1 - x0) * len(text) / max(1, len(old_text))
        if m.width > target * 1.03:
            m = m.resize((max(1, int(target)), max(1, int(m.height * target / m.width))), Image.LANCZOS)
    width = m.width
    if width > (x1 - x0) + room_right:
        scale = ((x1 - x0) + room_right) / width
        if scale < 0.85:
            return None, b, "The new value is longer than the space for it on the scan."
        m = m.resize((int(m.width * scale), max(1, int(m.height * scale))), Image.LANCZOS)
    out = img.copy()
    cover = (b[0], b[1], max(b[2], x0 + m.width + PAD), b[3])
    out.paste(bg, cover)
    ink_layer = Image.new("RGB", m.size, colour)
    top = y1 - m.height
    out.paste(ink_layer, (x0, top), m)
    return out, cover, ""


def fill(img: Image.Image, box: tuple) -> Image.Image:
    bg, _dark = paper(img, tuple(int(v) for v in box))
    out = img.copy()
    out.paste(bg, tuple(int(v) for v in box))
    return out


def room_right(words: list[tuple], box: tuple, width: int) -> int:
    x1 = box[2]
    limit = width - 30
    for w in words:
        if w[0] >= x1 and w[1] < box[3] and w[3] > box[1]:
            limit = min(limit, w[0] - 6)
    return max(0, int(limit - x1))


def changed_outside(before: Image.Image, after: Image.Image, boxes: list[tuple]) -> int:
    diff = ImageChops.difference(before, after).convert("L").point(lambda v: 255 if v > 24 else 0)
    from PIL import ImageDraw

    dr = ImageDraw.Draw(diff)
    for b in boxes:
        dr.rectangle([b[0] - 1, b[1] - 1, b[2] + 1, b[3] + 1], fill=0)
    return sum(1 for v in diff.getdata() if v)


# --- signatures -----------------------------------------------------------------------------

def _template_on_scan(template_page: int, fit, size: tuple[int, int]) -> Image.Image:
    """The blank official form page drawn where it lies on the scan (grey, same size as img)."""
    from .template_map import CURRENT, template_bytes

    tdoc = pymupdf.open(stream=template_bytes(CURRENT), filetype="pdf")
    tk = 2.0  # template drawn at 144 dpi
    pix = tdoc[template_page].get_pixmap(matrix=pymupdf.Matrix(tk, tk), alpha=False)
    t = Image.frombytes("RGB", (pix.width, pix.height), pix.samples).convert("L")
    a, b, c, d, e, f = fit.a, fit.b, fit.c, fit.d, fit.e, fit.f
    det = a * e - b * d
    # output pixel (u, v) -> template point -> template pixel
    coeffs = (tk * e / det, -tk * b / det, tk * (-e * c + b * f) / det,
              -tk * d / det, tk * a / det, tk * (d * c - a * f) / det)
    return t.transform(size, Image.AFFINE, coeffs, resample=Image.BILINEAR, fillcolor=255)


def _local_paper(rgb: Image.Image, keep_out: Image.Image, fallback: tuple) -> tuple:
    """The paper colour inside an area: the median of the pixels away from ink and print."""
    px = [c for c, m in zip(rgb.getdata(), keep_out.getdata()) if not m]
    if len(px) < 50:
        return fallback
    return _median(px)


def _coloured(rgb: Image.Image, bg: tuple) -> Image.Image:
    """Mask of clearly coloured pixels (blue or red pen, stamps), a little darker than the paper."""
    sat = rgb.convert("HSV").split()[1].point(lambda v: 255 if v > 35 else 0)
    darker = rgb.convert("L").point(lambda v: 255 if v < _lum(bg) - 12 else 0)
    return ImageChops.multiply(sat, darker)


def clear_form_signatures(img: Image.Image, areas_px: list[tuple], template_img: Image.Image) -> tuple[Image.Image, int]:
    """Remove ink in the signature areas that isn't part of the printed form."""
    out = img.copy()
    printed = ImageOps.invert(template_img).point(lambda v: 255 if v > 60 else 0).filter(ImageFilter.MaxFilter(9))
    gray = img.convert("L")
    n = 0
    for box in areas_px:
        box = tuple(int(v) for v in box)
        bg, _ = paper(img, box)
        g = gray.crop(box)
        pr = printed.crop(box)
        # Pen, stamps and typed dates: darker than paper (or clearly coloured), not printed form.
        rgb = img.crop(box)
        colour = _coloured(rgb, bg)
        ink_mask = ImageChops.lighter(g.point(lambda v: 255 if v < _lum(bg) - 30 else 0), colour)
        # Widen to take the faint, anti-aliased edges too; the printed form stays protected.
        # Everything close to that ink is paper apart from the form's print (protected), so the
        # faint, blurred edges a scan or JPEG leaves around strokes go too.
        near = ink_mask.filter(ImageFilter.MaxFilter(11))
        mask = ImageChops.multiply(near, ImageOps.invert(pr))
        if mask.getbbox():
            n += 1
            local = _local_paper(rgb, ImageChops.lighter(near, pr), bg)
            out.paste(Image.new("RGB", g.size, local), box[:2], mask)
    return out, n


def clear_coloured_ink(img: Image.Image, areas_px: list[tuple], words: list[tuple] | None = None) -> tuple[Image.Image, int]:
    """Away from the form, only blue or red ink (pen, stamps) and dates read in the area are
    removed automatically. Printed words (labels) touching them are kept."""
    out = img.copy()
    n = 0
    date = re.compile(r"\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}")
    for box in areas_px:
        box = tuple(int(v) for v in box)
        bg, _ = paper(img, box)
        crop = img.crop(box)
        sat = _coloured(crop, bg)
        # Printed words (labels) read by OCR are kept, even where a stamp overlaps them; near the
        # coloured ink everything else is paper, including the faint edges JPEG leaves.
        from PIL import ImageDraw

        printed = Image.new("L", crop.size, 0)
        dr = ImageDraw.Draw(printed)
        for w in words or []:
            wb = (int(w[0] - box[0]), int(w[1] - box[1]), int(w[2] - box[0]), int(w[3] - box[1]))
            in_colour = sat.crop(wb).getdata() if wb[2] > wb[0] and wb[3] > wb[1] else []
            coloured = sum(1 for v in in_colour if v) > 0.15 * max(1, len(in_colour))
            if w[5] >= 0.6 and re.search(r"[A-Za-z]{3}", w[4]) and not coloured:  # a stamp's words aren't print
                dr.rectangle([w[0] - box[0] - 2, w[1] - box[1] - 2, w[2] - box[0] + 2, w[3] - box[1] + 2], fill=255)
        near = sat.filter(ImageFilter.MaxFilter(15))
        mask = ImageChops.multiply(near, ImageOps.invert(printed))
        found = sum(1 for v in sat.getdata() if v) > 40
        if found:
            local = _local_paper(crop, ImageChops.lighter(near, printed), bg)
            out.paste(Image.new("RGB", crop.size, local), box[:2], mask)
        for w in words or []:
            if date.fullmatch(w[4]) and box[0] <= w[0] and w[2] <= box[2] and box[1] <= w[1] and w[3] <= box[3]:
                b = (int(w[0]) - PAD, int(w[1]) - PAD, int(w[2]) + PAD, int(w[3]) + PAD)
                out.paste(paper(out, b)[0], b)
                found = True
        n += found
    return out, n


def to_page(doc, pno: int, img: Image.Image) -> None:
    """Replace page pno with the picture only (no text layer, nothing left underneath)."""
    w, h = doc[pno].rect.width, doc[pno].rect.height
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=90, optimize=True)
    doc.delete_page(pno)
    page = doc.new_page(pno, width=w, height=h)
    page.insert_image(page.rect, stream=buf.getvalue())
