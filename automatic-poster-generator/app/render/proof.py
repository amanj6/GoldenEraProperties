"""Looking at the finished picture itself for the words every property advert must show.

The renderer's own notes ("I drew this") prove nothing: a line can be covered, faint, cut off or never drawn. Here each
expected line is drawn again on its own, by separate code, and compared letter by letter with the picture, in full size
and in a smaller compressed copy like the ones people see. This is no text recognition: the app knows what must be there
and where, and only asks whether it is."""
from __future__ import annotations

from typing import NamedTuple

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageStat

from .. import company, permit_qr
from . import developer, engine
from .palettes import get_palette, hex_rgb

NAMES = {"company": "our company name", "number": "the permit number", "names": "the project, developer and location", "project_no": "the project number",
         "escrow_no": "the escrow account number"}
LETTER, LINE = 0.22, 0.17                 # how much of a letter, and of a whole line, may differ in full size (measured: good files
                                          # up to 0.17 after compression and resizing, an 8 printed as a 3 at least 0.28)
SMALL_LETTER, SMALL_LINE = 0.4, 0.28      # and in the smaller compressed copy


class NotShown(ValueError):
    """What cannot be seen on the finished picture, in plain words."""


class Row(NamedTuple):
    key: str
    lines: list          # [(text, x, y)]
    font: tuple          # (name, size)
    ink: tuple
    paper: tuple
    box: tuple           # the room the letters take: left, top, right, bottom


def _row(key: str, text: str, place: tuple, ink, paper) -> Row:
    """Where this text must be: place is (font name, size, x, y, width, height), its words in the middle of that height."""
    fname, size, x, y, w, h = place
    odd = developer._undrawable(text, fname)
    if odd:
        raise NotShown(f"Our advert cannot show these letters: {odd[:12]}. Type {NAMES[key]} in English letters, as on the permit.")
    f = engine.font(fname, size)
    rows, step = engine._wrap(text, f, w), sum(f.getmetrics())
    if step * len(rows) > h or any(f.getlength(r) > w for r in rows):
        raise NotShown(f"There are too many words to show {NAMES[key]} in full, and nothing may be left out.")
    top = y + (h - step * len(rows)) // 2
    lines = [(r, x, top + i * step) for i, r in enumerate(rows)]
    boxes = [f.getbbox(r) for r in rows]
    return Row(key, lines, (fname, size), ink, paper, (x + min(b[0] for b in boxes), int(lines[0][2] + boxes[0][1]), int(x + max(b[2] for b in boxes)) + 1, int(lines[-1][2] + boxes[-1][3]) + 1))


def rows(size, comp: dict, shown: list, settings: dict) -> list[Row]:
    """Every expected line with its place on a finished advert of this size."""
    W, H = size
    pal = get_palette(comp.get("palette") or "navy_gold")
    room = developer.strip_rows(comp, W)
    strip = {k: v for k, v in zip(("number", "names", "project_no", "escrow_no") if (comp.get("permit") or {}).get("number") else ("names",), room.places)}
    y0 = H - engine.footer_layout(settings, W)["h"] - room.height
    out = []
    for key, text in shown:
        if key == "company":
            out.append(_row(key, text, developer.name_place(W, text), hex_rgb(pal["ink"]), hex_rgb(pal["bg"])))
        elif key not in strip:
            raise NotShown(f"The finished advert does not show {NAMES[key]}, so it cannot be used.")
        else:
            fname, px, x, y, w, h = strip[key]
            out.append(_row(key, text, (fname, px, x, y0 + y, w, h), developer.STRIP_INK, (255, 255, 255)))
    return out


def _grey(colour) -> float:
    return Image.new("RGB", (1, 1), tuple(colour[:3])).convert("L").getpixel((0, 0))


def _ink(im: Image.Image, ink, paper) -> Image.Image:
    """The picture as ink (255) and paper (0), measured with the colours the line must have. Too faint stays faint."""
    a, b = _grey(paper), _grey(ink)
    return im.convert("L").point([max(0, min(255, round((v - a) * 255 / ((b - a) or 1)))) for v in range(256)])


def _differs(row: Row, im: Image.Image) -> tuple[float, float]:
    """(worst letter, whole line): how much of the expected ink is missing, or how much there is too much."""
    x0, y0, x1, y1 = row.box
    pad = 4
    frame = (x0 - pad, y0 - pad, x1 + pad, y1 + pad)
    f = engine.font(*row.font)
    want = Image.new("L", (frame[2] - frame[0], frame[3] - frame[1]), 0)
    d = ImageDraw.Draw(want)
    letters = []
    for text, x, y in row.lines:
        d.text((x - frame[0], y - frame[1]), text, font=f, fill=255)
        for i, ch in enumerate(text):
            if not ch.isspace():
                a, b = f.getlength(text[:i]), f.getlength(text[:i + 1])
                letters.append((int(x - frame[0] + a) - 1, int(y - frame[1]) - 1, int(x - frame[0] + b) + 2, int(y - frame[1] + sum(f.getmetrics())) + 1))
    soft = ImageFilter.GaussianBlur(0.8)
    want = want.filter(soft)
    amounts = [sum(ImageStat.Stat(want.crop(b)).sum) for b in letters]
    usual = sorted(amounts)[len(amounts) // 2] * 0.8              # a hyphen or full stop is measured like a usual letter
    best = (9.0, 9.0)
    for dx in (0, -1, 1):                                        # resizing can move a line by a pixel
        for dy in (0, -1, 1):
            got = _ink(im.crop((frame[0] + dx, frame[1] + dy, frame[2] + dx, frame[3] + dy)), row.ink, row.paper).filter(soft)
            off = ImageChops.difference(want, got)
            total = sum(ImageStat.Stat(off).sum) / max(1.0, sum(ImageStat.Stat(want).sum))
            worst = max((sum(ImageStat.Stat(off.crop(b)).sum) / max(1.0, usual, n) for b, n in zip(letters, amounts)), default=9.0)
            best = min(best, (worst, total))
            if worst < LETTER / 2 and total < LINE / 2:
                return best
    return best


def check(im: Image.Image, comp: dict, shown: list, settings: dict) -> None:
    """Raise NotShown unless every expected line can be seen on this finished picture, whole and in its place."""
    im = im.convert("RGB")
    small = permit_qr.small_copy(im).convert("RGB").resize(im.size, Image.LANCZOS)
    for row in rows(im.size, comp, shown, settings):
        for picture, letter, line in ((im, LETTER, LINE), (small, SMALL_LETTER, SMALL_LINE)):
            worst, total = _differs(row, picture)
            if worst > letter or total > line:
                raise NotShown(f"The finished advert does not clearly show {NAMES[row.key]}, so it cannot be used. Please try again or choose another design.")


def expected(d: dict | None, m: dict | None, rec: dict) -> list[tuple[str, str]]:
    """Every line this deal's advert must show, made from the saved permit and never from the design."""
    out = [("company", company.LEGAL_NAME)]
    number = (m or {}).get("number") or (rec.get("number") if rec.get("choice") == "exempt" else "")
    if number:
        out.append(("number", f"Advert permit {number}"))
    if m:
        out.append(("names", f"{m['project']} by {m['developer']}, {m['location']}"))
        if m["off_plan"]:
            out += [("project_no", f"Project no. {m['project_no']}"), ("escrow_no", f"Escrow account {m['escrow_no']}")]
    elif rec.get("choice") == "exempt":
        place = ((d or {}).get("facts") or {}).get("location")
        out.append(("names", f"{d.get('project')} by {d.get('developer')}" + (f", {place}" if place else "")))
    return out
