"""The designs a developer deal's clean advert may use (Milestone 2C): a closed list, drawn by the app.

* The words are always the deal's own names and details, the permit strip and the contact footer the app's own.
* The property picture is only cropped and resized. Frames are drawn around it, never over it.
* Artwork is a quiet, abstract backdrop. It is faded until every word on it is easy to read.
* Nothing is shortened or left out: a design without room for every word reports it, and that blocks approval.
* ``verify`` looks at the finished file itself: the words, their room, and the property picture.
"""
from __future__ import annotations

import math
import random

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageStat

from .. import db, storage
from . import backgrounds, developer, engine
from .palettes import PALETTES, contrast, get_palette, hex_rgb

LAYOUTS = {"top": "Picture on top", "framed": "Framed picture", "story": "Name first", "panel": "Details in a panel", "side": "Picture at the side"}
FRAMES = {"plain": "No frame", "line": "Gold line", "double": "Double line", "corners": "Gold corners", "rounded": "Rounded"}
PATTERNS = {"plain": "Plain", "geometric": "Geometric", "lines": "Gold lines", "marble": "Marble", "rays": "Fine rays"}
KEYS = {"layout", "frame", "art"}
ART_KIND = "deco_art"
STAND_IN_WORDS = "STAND-IN ARTWORK — NOT FOR POSTING"
TOP, GAP, ROUND = 150, 28, 30
FRAME_ROOM = {"plain": 0, "line": 16, "double": 24, "corners": 20, "rounded": 14}
READABLE = 4.5


class DesignError(ValueError):
    """The finished advert is not what it must be, in plain words."""


def known(design) -> bool:
    """Exactly the known parts, each from its closed list. Anything else is refused, never guessed."""
    if not isinstance(design, dict) or set(design) != KEYS or not isinstance(design["art"], dict):
        return False
    art = design["art"]
    return all(isinstance(design[k], str) for k in ("layout", "frame")) and design["layout"] in LAYOUTS and design["frame"] in FRAMES and (
        (set(art) == {"pattern"} and isinstance(art["pattern"], str) and art["pattern"] in PATTERNS)
        or (set(art) == {"asset_id"} and isinstance(art["asset_id"], str) and bool(art["asset_id"])))


# ------------------------------------------------------------------ the backdrop

def _rays(size, palette: str) -> Image.Image:
    p = get_palette(palette)
    im = backgrounds.vgradient(size, [hex_rgb(p["bg2"]), hex_rgb(p["bg"])])
    d, (w, h) = ImageDraw.Draw(im), size
    for i in range(0, 91, 3):
        a = math.radians(i)
        d.line([(w, 0), (w - math.cos(a) * w * 2, math.sin(a) * w * 2)], fill=hex_rgb(p["gold"]), width=2)
    return im


def pattern(name: str, palette: str, size) -> Image.Image:
    if name == "rays":
        return _rays(size, palette)
    gen = {"geometric": "geometric", "lines": "gold_waves", "marble": "marble"}.get(name, "")
    return backgrounds.generate(gen, palette, 7, size)


def _worst(im: Image.Image, colours) -> float:
    """The weakest contrast between any of these text colours and the lightest or darkest part of the picture."""
    small = im.convert("RGB").resize((max(1, im.width // 6), max(1, im.height // 6)), Image.BILINEAR)
    grey = small.convert("L")
    px = sorted(zip(grey.getdata(), small.getdata()), key=lambda v: v[0])
    ends = [px[len(px) // 200][1], px[-1 - len(px) // 200][1]]
    return min(contrast(c, e) for c in colours for e in ends)


def quiet(art: Image.Image, palette: str, size) -> Image.Image:
    """The artwork, faded into the brand colour until all text on it is easy to read."""
    p = get_palette(palette)
    base = Image.new("RGB", size, hex_rgb(p["bg"]))
    inks = (hex_rgb(p["ink"]), hex_rgb(p["gold_light"] if p["dark"] else p.get("gold_text", p["gold"])))
    art = engine.cover(art, size)
    for strength in (0.6, 0.45, 0.35, 0.25, 0.18, 0.12, 0.07):
        out = Image.blend(base, art, strength)
        if _worst(out, inks) >= READABLE:
            return out
    return base


def _backdrop(ctx: engine.Ctx, art: dict, bottom: int) -> None:
    size = (ctx.W, bottom - TOP)
    palette = ctx.comp.get("palette") if ctx.comp.get("palette") in PALETTES else "navy_gold"
    if art.get("asset_id"):
        row = db.one("SELECT kind FROM assets WHERE id=?", (art["asset_id"],))
        im = storage.load_asset_image(art["asset_id"]) if row and row["kind"] == ART_KIND else None
        if im is None:
            ctx.warn("missing_background", "The artwork of this design could not be found. Choose another design.")
            return
    else:
        im = pattern(art["pattern"], palette, size)
    ctx.canvas.paste(quiet(im, palette, size), (0, TOP))


# ------------------------------------------------------------------ the picture and its frame

def _round_mask(size) -> Image.Image:
    m = Image.new("L", (size[0] * 2, size[1] * 2), 0)
    ImageDraw.Draw(m).rounded_rectangle([0, 0, m.width - 1, m.height - 1], radius=ROUND * 2, fill=255)
    return m.resize(size, Image.LANCZOS)


def _picture(ctx: engine.Ctx, im: Image.Image, box, frame: str) -> None:
    x, y, w, h = box
    shown = engine.cover(im, (w, h))
    ctx.canvas.paste(shown, (x, y), _round_mask((w, h)) if frame == "rounded" else None)
    d, gold = ImageDraw.Draw(ctx.canvas), ctx.c("gold")

    def outline(gap: int, width: int) -> None:                     # entirely outside the picture
        d.rectangle([x - gap - width, y - gap - width, x + w + gap + width - 1, y + h + gap + width - 1], outline=gold, width=width)
    if frame in ("line", "double"):
        outline(8, 3)
    if frame == "double":
        outline(16, 2)
    if frame == "rounded":
        d.rounded_rectangle([x - 11, y - 11, x + w + 10, y + h + 10], radius=ROUND + 10, outline=gold, width=3)
    if frame == "corners":
        g, n, t = 14, 70, 5
        for cx, sx in ((x - g, 1), (x + w + g - 1, -1)):
            for cy, sy in ((y - g, 1), (y + h + g - 1, -1)):
                d.rectangle([min(cx, cx + sx * n), min(cy, cy + sy * (t - 1)), max(cx, cx + sx * n), max(cy, cy + sy * (t - 1))], fill=gold)
                d.rectangle([min(cx, cx + sx * (t - 1)), min(cy, cy + sy * n), max(cx, cx + sx * (t - 1)), max(cy, cy + sy * n)], fill=gold)
    ctx.boxes.append(("picture", (x, y, x + w, y + h)))


# ------------------------------------------------------------------ the layouts

NAMES = ("project", "developer", "location")


def _stack(layout: str, t: dict, has_pic: bool) -> list[tuple[str, list]]:
    """The parts from top to bottom: ("pic", []), ("lines", [...]) or ("panel", [...])."""
    names = developer._clean_lines({k: v for k, v in t.items() if k in NAMES})
    terms = developer._clean_lines({k: v for k, v in t.items() if k not in NAMES})
    pic = [("pic", [])] if has_pic else []
    if layout == "story":
        parts = [("lines", names), *pic, ("lines", terms)]
    elif layout == "panel":
        parts = [*pic, ("lines", names), ("panel", terms)]
    else:
        parts = [*pic, ("lines", names + terms)]
    return [x for x in parts if x[0] == "pic" or x[1]]


def _words(ctx: engine.Ctx, fitted: list, x: int, y: int, width: int, align: str) -> int:
    for text, fname, px, col, gap, h in fitted:
        y += gap
        engine.text_box(ctx, text, fname, (x, y, width, h + 4), max_size=px, min_size=px, line_h=1.04, align=align,
                        color=ctx.gold_text if col == "gold" else ctx.c("ink"), auto_contrast=False)
        ctx.boxes.append((f"text:{fname}", (x, y, x + width, y + h)))
        y += h
    return y


PANEL_PAD = 24


def render(comp: dict, settings: dict, size) -> tuple[Image.Image, dict]:
    ctx = engine.Ctx(comp, settings, size)
    room_s = developer.strip_rows(comp, ctx.W)
    strip_h = room_s.height
    bottom = ctx.H - ctx.footer_h - strip_h
    design, t = comp.get("design"), comp.get("text") or {}
    if not known(design):
        ctx.warn("design_unknown", "This design is not one the app knows. Choose another design.")
        design = {"layout": "top", "frame": "plain", "art": {"pattern": "plain"}}
    layout, frame = design["layout"], design["frame"]
    im, missing = developer._clean_picture(comp)
    if missing:
        ctx.warn("missing_source", "The picture could not be found. Please choose it again.")
    _backdrop(ctx, design["art"], bottom)
    developer._compact_header(ctx, 0, TOP)

    edge, box = FRAME_ROOM[frame], None
    side = layout == "side" and im is not None
    full = im is not None and frame == "plain" and layout in ("top", "panel")          # the picture touches the sides and the header
    col = int(ctx.W * 0.42)
    left = ctx.M - 30 + col + 2 * edge + 30 if side else ctx.M
    width = ctx.W - ctx.M - left
    parts = _stack(layout if not side else "top", t, im is not None and not side)
    align = "center" if layout == "framed" else "left"
    room = bottom - TOP - 2 * GAP
    result = None
    heights = (420, 350, 280, 220) if any(k == "pic" for k, _ in parts) else (0,)
    for scale, pic_h in sorted(((s / 100, h) for s in range(100, 55, -5) for h in heights), key=lambda o: -(o[0] * 1000 + o[1])):
        placed, total, fits = [], 0, True
        for i, (kind, lines) in enumerate(parts):
            if kind == "pic":
                h, fitted = pic_h + 2 * edge, []
            else:
                pad = PANEL_PAD if kind == "panel" else 0
                h, fitted, ok = developer._fit_lines(lines, width - 2 * pad, scale)
                fits = fits and ok
                h += 2 * pad
            total += h + (GAP if i else 0)
            placed.append((kind, h, fitted))
        if full:
            total -= GAP
        result = placed, total, pic_h
        if fits and total <= room:
            break
    else:
        ctx.warn("truncated", "There are too many words for this design, and nothing may be left out. Choose another design, or keep the flyer.")
    odd = "".join(developer._undrawable(line[0], line[1]) for _, lines in parts for line in lines)
    if odd:
        ctx.warn("content_omitted", f"This design cannot show these letters: {odd[:12]}. Keep the flyer instead.")

    placed, total, pic_h = result
    grow = min(max(0, room - total), max(0, 600 - pic_h)) if pic_h else 0            # spare room goes to the picture first
    if side:
        box = [ctx.M - 30 + edge, TOP + GAP + edge, col, bottom - TOP - 2 * GAP - 2 * edge]
        _picture(ctx, im, box, frame)
    y = TOP if full else TOP + GAP + max(0, (room - total - grow) // 2)
    for kind, h, fitted in placed:
        if kind == "pic":
            h += grow
            inset = 0 if full else ctx.M + edge - (30 if layout == "framed" else 0)
            box = [inset, y + edge, ctx.W - 2 * inset, h - 2 * edge]
            if layout == "framed" and frame != "plain":             # a narrower frame rather than a picture cut to a thin strip
                slim = max(box[3], min(box[2], int(box[3] * im.width / im.height * 1.5)))
                box[0], box[2] = (ctx.W - slim) // 2, slim
            _picture(ctx, im, box, frame)
        elif kind == "panel":
            ImageDraw.Draw(ctx.canvas).rounded_rectangle([left, y, left + width, y + h], radius=18, fill=ctx.c("panel"), outline=ctx.c("gold"), width=3)
            _words(ctx, fitted, left + PANEL_PAD, y + PANEL_PAD, width - 2 * PANEL_PAD, align)
        else:
            _words(ctx, fitted, left, y, width, align)
        y += h + GAP
    if im is not None and im.width < 700:
        ctx.warn("low_res", "The picture is small, so it may look soft. Use a larger one if possible.")
    if strip_h:
        developer._permit_strip(ctx, bottom, room_s)
    if (comp.get("permit") or {}).get("sample"):
        developer._sample_band(ctx, TOP, bottom)
    if stand_in(design["art"].get("asset_id")):
        developer._sample_band(ctx, TOP + 150, bottom, STAND_IN_WORDS)
    engine.draw_footer(ctx)
    info = {"warnings": ctx.warnings, "min_text_px": ctx.min_px, "size": list(size), "footer": engine.footer_info(ctx), "boxes": ctx.boxes,
            "qr": ctx.qrs, "words": ctx.drawn_texts, "frame": frame, "picture_shown": _shown(im, box)} | ({"image_box": box} if box else {})
    return ctx.canvas.convert("RGB"), info


def _shown(im: Image.Image | None, box) -> float:
    """How much of the chosen picture is visible after cropping it to this design (1: all of it)."""
    if im is None or not box:
        return 1.0
    a, b = im.width / im.height, box[2] / box[3]
    return round(min(a, b) / max(a, b), 3)


def stand_in(asset_id: str | None) -> bool:
    row = db.one("SELECT kind, meta FROM assets WHERE id=?", (asset_id,)) if asset_id else None
    return bool(row and row["kind"] in ("deco_art", "scene") and (row["meta"] or {}).get("stand_in") is not False)


# ------------------------------------------------------------------ the finished file, looked at again

def _overlap(a, b) -> bool:
    return min(a[2], b[2]) > max(a[0], b[0]) and min(a[3], b[3]) > max(a[1], b[1])


def verify(im: Image.Image, comp: dict, info: dict, text: dict) -> None:
    """Raise unless this finished clean advert shows every one of the deal's words, each readable in its own room, and
    the property picture exactly as chosen, only cropped and resized. ``text`` comes from the deal, not the design."""
    want = [line[0] for line in developer._clean_lines(text)]
    drawn = list(info.get("words") or [])
    if any(drawn.count(w) < want.count(w) for w in want) or any(w["code"] in ("truncated", "content_omitted", "design_unknown") for w in info.get("warnings") or []):
        raise DesignError("The finished advert does not show every detail of the deal, so it was not saved.")
    boxes = info.get("boxes") or []
    words = [b for n, b in boxes if n.startswith("text:")]
    x, y, w, h = info.get("image_box") or (0, 0, 0, 0)
    kept = [b for n, b in boxes if n == "permit"] + [(x, y, x + w, y + h), (0, im.height - info["footer"]["h"], im.width, im.height)]
    if len(words) != len(want) or any(_overlap(a, b) for i, a in enumerate(words) for b in words[i + 1:] + kept):
        raise DesignError("Some words on the finished advert lie over something else, so it was not saved.")
    if any(b[0] < 0 or b[1] < TOP or b[2] > im.width or b[3] > im.height for b in words):
        raise DesignError("Some words are outside the finished advert, so it was not saved.")
    for b in words:
        lo, hi = im.crop(tuple(int(v) for v in b)).convert("L").getextrema()
        if hi - lo < 60:
            raise DesignError("Some words cannot be seen on the finished advert, so it was not saved.")
    source, missing = developer._clean_picture(comp)
    if missing or bool(source) != bool(info.get("image_box")):
        raise DesignError("The property picture is missing from the finished advert, so it was not saved.")
    if source is not None:
        diff = ImageChops.difference(im.convert("RGB").crop((x, y, x + w, y + h)), engine.cover(source, (w, h)))
        if info.get("frame") == "rounded":
            diff.paste((0, 0, 0), (0, 0), ImageChops.invert(_round_mask((w, h)).point(lambda v: 255 if v == 255 else 0)).filter(ImageFilter.MaxFilter(3)))
        blocks = diff.resize((max(1, w // 16), max(1, h // 16)), Image.BOX)              # small additions count as well
        if max(hi for _, hi in blocks.getextrema()) > 14 or max(ImageStat.Stat(diff).mean) > 4:
            raise DesignError("The property picture on the finished advert is not the one that was chosen, so it was not saved.")


def shuffled(items, seed: str) -> list:
    out = list(items)
    random.Random(seed).shuffle(out)
    return out
