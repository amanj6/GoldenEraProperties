"""Read values from an uploaded copy of the Dubai tenancy form by position.

The bilingual form puts English labels on the left, Arabic labels on the right and
the typed value on a dashed line in between, so reading it line by line mixes
labels and values. Instead:

1. Find the form's own printed English label words on the uploaded page and fit
   a scale-and-shift from the blank template to the upload (works for digital
   PDFs and, less precisely, for scans and photos after OCR).
2. Read only the words that sit on each value line from `template_map`.
3. Drop any word that is the template's own printed text at that position, so a
   label is never returned as a value.

If the page isn't this form (too few labels line up), nothing is returned and the
caller falls back to the label parser. Nothing is ever guessed for an empty box.
"""
from __future__ import annotations

import itertools
import random
import re
import statistics
from functools import lru_cache

from ..pdf.template_map import CURRENT, TemplateMap, template_bytes

_NORM = re.compile(r"[^0-9a-z]+")
MIN_ANCHORS = 10
# Ink darkness (0 black .. 255 white) of OCR words, see worker._with_ink.
DARK_INK, PALE_INK, INK_GAP = 120, 150, 70
FAINT_INK = 150  # every word in the box at least this pale: show the value for careful review
# A fit is accepted when the matched labels land within this many points of the template.
MAX_RESIDUAL = {"pdf-text": 2.0, "pdf-text+ocr": 4.0, "ocr": 6.0}


def _norm(t: str) -> str:
    return _NORM.sub("", t.lower())


@lru_cache(maxsize=2)
def _template_words(version: str = CURRENT.version) -> list[list[tuple]]:
    import pymupdf

    doc = pymupdf.open(stream=template_bytes(CURRENT), filetype="pdf")
    try:
        return [[(w[0], w[1], w[2], w[3], w[4]) for w in p.get_text("words")] for p in doc]
    finally:
        doc.close()


def _solve3(rows: list[tuple[float, float, float]], target: list[float]) -> tuple[float, float, float]:
    """Least squares for target = a*x + b*y + c (normal equations, 3x3)."""
    m = [[0.0] * 3 for _ in range(3)]
    v = [0.0] * 3
    for r, t in zip(rows, target):
        for i in range(3):
            v[i] += r[i] * t
            for j in range(3):
                m[i][j] += r[i] * r[j]
    # Gaussian elimination with partial pivoting.
    for i in range(3):
        piv = max(range(i, 3), key=lambda k: abs(m[k][i]))
        if abs(m[piv][i]) < 1e-9:
            raise ZeroDivisionError
        m[i], m[piv] = m[piv], m[i]
        v[i], v[piv] = v[piv], v[i]
        for k in range(i + 1, 3):
            f = m[k][i] / m[i][i]
            for j in range(i, 3):
                m[k][j] -= f * m[i][j]
            v[k] -= f * v[i]
    x = [0.0] * 3
    for i in (2, 1, 0):
        x[i] = (v[i] - sum(m[i][j] * x[j] for j in range(i + 1, 3))) / m[i][i]
    return x[0], x[1], x[2]


class Affine:
    """Template point -> upload point, allowing shift, scale, a slight tilt and shear."""

    def __init__(self, pairs: list[tuple[tuple[float, float], tuple[float, float]]]):
        rows = [(t[0], t[1], 1.0) for t, _ in pairs]
        self.a, self.b, self.c = _solve3(rows, [u[0] for _, u in pairs])
        self.d, self.e, self.f = _solve3(rows, [u[1] for _, u in pairs])
        self.det = self.a * self.e - self.b * self.d
        if abs(self.det) < 1e-9:
            raise ZeroDivisionError
        # Average scale (upload units per template point), to express errors in points.
        self.scale = abs(self.det) ** 0.5

    def fwd(self, x: float, y: float) -> tuple[float, float]:
        return self.a * x + self.b * y + self.c, self.d * x + self.e * y + self.f

    def inv(self, u: float, v: float) -> tuple[float, float]:
        u, v = u - self.c, v - self.f
        return (self.e * u - self.b * v) / self.det, (-self.d * u + self.a * v) / self.det

    def as_dict(self) -> dict:
        return {k: round(getattr(self, k), 4) for k in "abcdef"}


def _centre(w) -> tuple[float, float]:
    return (w[0] + w[2]) / 2, (w[1] + w[3]) / 2


def align(words: list, tpl_words: list[tuple], method: str) -> dict | None:
    """Fit template -> upload coordinates from matching printed English words.
    Returns {"fit": Affine, "anchors", "residual"} or None if this isn't the page."""
    def uniq(ws):
        seen: dict[str, list] = {}
        for w in ws:
            k = _norm(w[4])
            if len(k) >= 4 and k.isascii() and k.isalpha():
                seen.setdefault(k, []).append(w)
        return {k: v[0] for k, v in seen.items() if len(v) == 1}

    t_u = uniq(tpl_words)
    u_u = uniq(words)
    keep = [(_centre(t_u[k]), _centre(u_u[k])) for k in t_u.keys() & u_u.keys()]
    if len(keep) < MIN_ANCHORS:
        return None

    def errors(fit):
        out = []
        for t, u in keep:
            x, y = fit.fwd(*t)
            out.append(((x - u[0]) ** 2 + (y - u[1]) ** 2) ** 0.5 / fit.scale)
        return out

    # Start from the largest group of labels that agree with one another: fits from three labels
    # at a time, keeping the one most labels land close to. A few wrongly paired words (a label
    # OCR read only once, a misread) then can't pull the whole fit off and reject a real form.
    tol = 2 * MAX_RESIDUAL.get(method, 6.0)
    trials = list(itertools.combinations(range(len(keep)), 3))
    if len(trials) > 600:
        trials = random.Random(0).sample(trials, 600)
    best: list = []
    for tri in trials:
        try:
            f3 = Affine([keep[i] for i in tri])
        except ZeroDivisionError:
            continue
        if f3.det <= 0:
            continue
        inl = [p for p, r in zip(keep, errors(f3)) if r <= tol]
        if len(inl) > len(best):
            best = inl
    if len(best) >= MIN_ANCHORS:
        keep = best
    try:
        for _ in range(4):  # refit without outliers (an OCR misread, a repeated word)
            fit = Affine(keep)
            res = errors(fit)
            med = statistics.median(res)
            nxt = [p for p, r in zip(keep, res) if r <= max(3 * med, 1.5)]
            if len(nxt) == len(keep) or len(nxt) < MIN_ANCHORS:
                break
            keep = nxt
        fit = Affine(keep)
    except ZeroDivisionError:
        return None
    # It must look like the same page: similar scale on both axes, little tilt, not mirrored.
    sx, sy = (fit.a ** 2 + fit.d ** 2) ** 0.5, (fit.b ** 2 + fit.e ** 2) ** 0.5
    if fit.det <= 0 or not (0.92 < sx / sy < 1.08) or abs(fit.d) / sx > 0.1 or len(keep) < MIN_ANCHORS:
        return None
    residual = statistics.median(errors(fit))
    if residual > MAX_RESIDUAL.get(method, 6.0):
        return None
    # Enough of the form's labels must be present, not just a few common words.
    if len(keep) < 0.4 * len(t_u):
        return None
    return {"fit": fit, "anchors": len(keep), "residual": round(residual, 2)}


@lru_cache(maxsize=2)
def _template_glyphs(version: str = CURRENT.version) -> list[list[tuple]]:
    """Boxes of every printed letter (any script) on each template page."""
    import pymupdf

    doc = pymupdf.open(stream=template_bytes(CURRENT), filetype="pdf")
    try:
        out = []
        for p in doc:
            g = []
            for b in p.get_text("rawdict")["blocks"]:
                for ln in b.get("lines", []):
                    for sp in ln["spans"]:
                        for ch in sp["chars"]:
                            if ch["c"].isalpha():
                                g.append(tuple(ch["bbox"]))
            out.append(g)
        return out
    finally:
        doc.close()


def _printed_index(tpl_words: list[tuple]) -> list[tuple]:
    return [(w[0], w[1], w[2], w[3], _norm(w[4])) for w in tpl_words]


def _print_coverage(x0: float, y0: float, x1: float, y1: float, glyphs: list[tuple]) -> float:
    """Share of a word's width that lies on the template's own printed letters."""
    if x1 <= x0:
        return 0.0
    spans = sorted((max(g[0], x0), min(g[2], x1)) for g in glyphs
                   if g[2] > x0 and g[0] < x1 and min(g[3], y1) - max(g[1], y0) > 0.4 * min(y1 - y0, g[3] - g[1]))
    covered, end = 0.0, x0
    for a, b in spans:
        a = max(a - 1.5, end)  # letters have small gaps between them
        b = min(b + 1.5, x1)
        if b > a:
            covered += b - a
            end = b
    return covered / (x1 - x0)


def _ink(w) -> int:
    return w[6] if len(w) > 6 else 0  # digital text carries no measurement and counts as dark


def drop_pale_background(words: list) -> list:
    """Words of one value box, minus pale words sitting next to clearly darker ones (a watermark
    behind the value). If nothing in the box is dark, everything is kept: a faint value is
    flagged for review by the caller, never removed."""
    if not words or min(_ink(w) for w in words) > DARK_INK:
        return list(words)
    darkest = min(_ink(w) for w in words)
    return [w for w in words if not (_ink(w) >= PALE_INK and _ink(w) - darkest >= INK_GAP)]


def _value_words(words, printed, glyphs, fit: Affine, box, method) -> list:
    """Upload words on one value line, minus the template's own printed words."""
    out = []
    for w in words:
        # Digital words have conf 1.0; on a mixed page the OCR'd ones are below that.
        ocr = method != "pdf-text" and (method != "pdf-text+ocr" or float(w[5]) < 1.0)
        tol = 3.0 if not ocr else 8.0
        x, y = fit.inv(*_centre(w))
        if not (box.x0 - 3 <= x <= box.x1 + 3 and box.line_y - 14 <= y <= box.line_y + 4):
            continue
        n = _norm(w[4])
        if not n:  # dashes, dots and other leader characters
            continue
        if any(n == pn and abs(x - (x0 + x1) / 2) < tol and abs(y - (y0 + y1) / 2) < tol
               for x0, y0, x1, y1, pn in printed):
            continue
        if ocr:
            # OCR splits and merges words and turns Arabic print into Latin junk: a word that
            # lies mostly on the template's own lettering is print, not a value.
            ax0, ay0 = fit.inv(w[0], w[1])
            ax1, ay1 = fit.inv(w[2], w[3])
            cover = _print_coverage(ax0, ay0, ax1, ay1, glyphs)
            if cover > 0.5:
                continue
            # A merged or partial copy of nearby print ("aCompany" from "In case of a Company").
            near = "".join(pn for x0, y0, x1, y1, pn in sorted(printed, key=lambda q: q[0])
                           if abs((y0 + y1) / 2 - y) < 10 and x1 > ax0 - 10 and x0 < ax1 + 10)
            if len(n) >= 2 and n in near:
                continue
            # Unsure or very short readings right next to printed letters are almost always
            # mangled print (Arabic read as Latin junk). Confident readings are kept.
            unsure = float(w[5]) < 0.6 or (len(n) <= 2 and float(w[5]) < 0.8)
            if unsure and (cover > 0 or _print_coverage(ax0 - 4, ay0 - 8, ax1 + 4, ay1 + 8, glyphs) > 0):
                continue
        if ocr and float(w[5]) < 0.3:  # specks and smudges
            continue
        out.append((y, x, w))
    # A pale word next to clearly darker ones in the same box is background print (a watermark
    # such as "LEASE MANAGEMENT SOLUTIONS"), not part of the value. Measured per box, so uneven
    # light in a photo doesn't matter; a value that is faint all over is kept (and flagged).
    keep = drop_pale_background([r[2] for r in out])
    out = [r for r in out if any(r[2] is k for k in keep)]
    # Reading order: group into lines (centres within 4 points), then left to right.
    out.sort(key=lambda r: r[0])
    lines: list[list] = []
    for r in out:
        if lines and abs(r[0] - lines[-1][0][0]) <= 4:
            lines[-1].append(r)
        else:
            lines.append([r])
    return [w for line in lines for _, _, w in sorted(line, key=lambda r: r[1])]


def read_page(page: dict, tmap: TemplateMap = CURRENT) -> dict | None:
    """For one extracted page, return {"template_page", "fit", "fields": {key: {"text", "conf"}}}
    or None when the page doesn't line up with any page of the form."""
    words = page.get("words") or []
    if not words:
        return None
    method = page.get("method", "ocr")
    tpl = _template_words(tmap.version)
    best = None
    for ti, tw in enumerate(tpl):
        fit = align(words, tw, method)
        if fit and (best is None or fit["anchors"] > best[1]["anchors"]):
            best = (ti, fit)
    if best is None:
        return None
    ti, found = best
    fit = found["fit"]
    printed = _printed_index(tpl[ti])
    glyphs = _template_glyphs(tmap.version)[ti]
    fields: dict[str, dict] = {}
    for key, box in tmap.fields.items():
        if box.page != ti:
            continue
        vw = _value_words(words, printed, glyphs, fit, box, method)
        if vw:
            faint = all(len(w) > 6 and w[6] >= FAINT_INK for w in vw)
            # Dark and pale print joined into one word, or a faint value read together with
            # paler print: can't be separated safely, so it is shown for review, not trimmed.
            mixed = any(len(w) > 7 and w[7] for w in vw)
            conf = min(float(w[5]) for w in vw)
            fields[key] = {"text": " ".join(w[4] for w in vw), "conf": min(conf, 0.45) if faint or mixed else conf,
                           **({"faint": True} if faint else {}), **({"mixed": True} if mixed else {})}
    if ti == 2:
        lines = []
        for i, box in enumerate(tmap.additional_terms):
            vw = _value_words(words, printed, glyphs, fit, box, method)
            if vw:
                lines.append(" ".join(w[4] for w in vw))
        if lines:
            fields["_additional_terms"] = {"text": " / ".join(lines), "conf": 1.0}
    if ti == 0:
        marked = []
        for usage, (x0, y0, x1, y1) in tmap.usage_circles.items():
            for w in words:
                x, y = fit.inv(*_centre(w))
                if x0 - 4 <= x <= x1 + 4 and y0 - 4 <= y <= y1 + 4 and w[4].strip() in ("X", "x", "✓", "✔", "√", "■", "●"):
                    marked.append((usage, float(w[5])))
        if len(marked) == 1:
            fields["property_usage"] = {"text": marked[0][0], "conf": marked[0][1]}
    return {"template_page": ti, "fit": {**fit.as_dict(), "anchors": found["anchors"],
                                         "residual": found["residual"]}, "fields": fields}
