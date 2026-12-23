"""Re-branding a developer's poster.

The original upload is never modified. The user marks rectangles over the
individual sales contact details; each rectangle is covered with a flat colour or
a two-colour gradient sampled from just outside it (no pretend "AI removal").
Optionally the bottom strip can be cut off entirely. The poster is then fitted,
without cropping, inside the chosen format with a Golden Era header and footer.
"""
from __future__ import annotations

import statistics
from typing import NamedTuple

from PIL import Image, ImageDraw, ImageFilter, ImageOps

from .. import company, permit_qr, storage
from . import engine
from .palettes import hex_rgb


HEADER = 150


def flyer_comp(asset_id: str, **choices) -> dict:
    """The standard design for one developer flyer: our header and contact footer around the untouched artwork."""
    return {"layout": "developer", "source_asset": asset_id, "format": "portrait", "patches": [], "cut_bottom": None,
            "palette": "navy_gold", "logo_mode": "bar", "padding_style": "blur", "show_footer": True, "contact": {}, "qr": {},
            "logo": {"x": 0.04, "y": 0.02, "w": 0.12}} | choices


def _ring_colors(im: Image.Image, box, side: str) -> tuple[int, int, int]:
    x0, y0, x1, y1 = box
    w, h = im.size
    band = 6
    if side == "top":
        region = (x0, max(0, y0 - band), x1, max(1, y0))
    elif side == "bottom":
        region = (x0, min(h - 1, y1), x1, min(h, y1 + band))
    elif side == "left":
        region = (max(0, x0 - band), y0, max(1, x0), y1)
    else:
        region = (min(w - 1, x1), y0, min(w, x1 + band), y1)
    r = im.crop(region).convert("RGB")
    if r.width == 0 or r.height == 0:
        return (0, 0, 0)
    px = list(r.resize((max(1, min(r.width, 64)), max(1, min(r.height, 6)))).getdata())
    return tuple(int(statistics.median(p[i] for p in px)) for i in range(3))  # type: ignore[return-value]


def _smooth_fill(im: Image.Image, box) -> Image.Image:
    """Blend the pixels just outside all four edges across the box (bilinear).
    Good for plain or gently graded backgrounds; it does NOT recreate detail."""
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    W, H = im.size
    g = 4

    def strip(region, size):
        r = im.crop(region).convert("RGB")
        return r.resize(size, Image.BILINEAR).filter(ImageFilter.BoxBlur(3))

    ty0 = y0 - g if y0 - g >= 0 else y1
    by0 = y1 if y1 + g <= H else max(0, y0 - g)
    top = strip((x0, ty0, x1, ty0 + g), (w, 1)).resize((w, h), Image.BILINEAR)
    bot = strip((x0, by0, x1, by0 + g), (w, 1)).resize((w, h), Image.BILINEAR)
    lx0 = x0 - g if x0 - g >= 0 else x1
    rx0 = x1 if x1 + g <= W else max(0, x0 - g)
    left = strip((lx0, y0, lx0 + g, y1), (1, h)).resize((w, h), Image.BILINEAR)
    right = strip((rx0, y0, rx0 + g, y1), (1, h)).resize((w, h), Image.BILINEAR)
    vmask = Image.linear_gradient("L").resize((w, h), Image.BILINEAR)
    hmask = Image.linear_gradient("L").rotate(90, expand=True).transpose(Image.FLIP_LEFT_RIGHT).resize((w, h), Image.BILINEAR)
    vert = Image.composite(bot, top, vmask)
    horiz = Image.composite(right, left, hmask)
    # weight vertical blend more for wide boxes, horizontal for tall ones
    wv = 0.75 if w >= h else 0.35
    return Image.blend(horiz, vert, wv).filter(ImageFilter.GaussianBlur(2))


def _rect_px(p: dict, size) -> tuple[int, int, int, int]:
    w, h = size
    x0 = int(max(0.0, min(1.0, float(p.get("x", 0)))) * w)
    y0 = int(max(0.0, min(1.0, float(p.get("y", 0)))) * h)
    x1 = int(max(0.0, min(1.0, float(p.get("x", 0)) + float(p.get("w", 0)))) * w)
    y1 = int(max(0.0, min(1.0, float(p.get("y", 0)) + float(p.get("h", 0)))) * h)
    return x0, y0, max(x0 + 1, x1), max(y0 + 1, y1)


def apply_patches(src: Image.Image, patches: list[dict]) -> Image.Image:
    im = src.convert("RGB").copy()
    for p in patches or []:
        x0, y0, x1, y1 = _rect_px(p, im.size)
        mode = p.get("mode", "smooth")
        d = ImageDraw.Draw(im)
        if mode == "clean":                       # an area cleaned and compared before; its rule is creative.hold
            new = storage.load_asset_image(p.get("asset_id") or "")
            if new is not None and new.size == (x1 - x0, y1 - y0):
                im.paste(new.convert("RGB"), (x0, y0))
                continue
            mode = "smooth"
        if mode == "colour" and p.get("color"):
            d.rectangle([x0, y0, x1, y1], fill=hex_rgb(p["color"]))
            continue
        if mode == "smooth":
            im.paste(_smooth_fill(im, (x0, y0, x1, y1)), (x0, y0))
            continue
        top = _ring_colors(im, (x0, y0, x1, y1), "top" if y0 > 0 else "bottom")
        bottom = _ring_colors(im, (x0, y0, x1, y1), "bottom" if y1 < im.height else "top")
        if mode == "solid":
            col = tuple((top[i] + bottom[i]) // 2 for i in range(3))
            d.rectangle([x0, y0, x1, y1], fill=col)
        else:  # vertical gradient between the colours just above and below
            h = y1 - y0
            for yy in range(h):
                t = yy / max(1, h - 1)
                col = tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3))
                d.line([(x0, y0 + yy), (x1, y0 + yy)], fill=col)
        if p.get("soften", True):
            # feather the edges slightly so the patch does not look like a sticker
            pad = 3
            reg = (max(0, x0 - pad), max(0, y0 - pad), min(im.width, x1 + pad), min(im.height, y1 + pad))
            crop = im.crop(reg).filter(ImageFilter.GaussianBlur(1.2))
            mask = Image.new("L", crop.size, 0)
            md = ImageDraw.Draw(mask)
            md.rectangle([0, 0, crop.width - 1, crop.height - 1], outline=255, width=pad * 2)
            im.paste(crop, reg[:2], mask)
    return im


def prepared_source(comp: dict) -> Image.Image | None:
    src = storage.load_asset_image(comp.get("source_asset", ""))
    if src is None:
        return None
    im = apply_patches(src, comp.get("patches") or [])
    cut = comp.get("cut_bottom")
    if cut:
        cut = max(0.5, min(1.0, float(cut)))
        im = im.crop((0, 0, im.width, int(im.height * cut)))
    return im


def _name_x(W: int) -> int:
    logo = engine._logo_image()
    lh = HEADER - 30
    return int(W * 0.065) + (int(lh * logo.width / logo.height) + 28 if logo is not None else 178)


def name_place(W: int, name: str) -> tuple:
    """(font, size, x, y, width, height) of the registered company name in the header. The brand settings never change it."""
    x = _name_x(W)
    w = W - x - int(W * 0.065)
    size = next((n for n in range(46, 25, -1) if engine.font("serif", n).getlength(name) <= w), 26)
    return "serif", size, x, 20, w, 66


def _compact_header(ctx: engine.Ctx, y0: int, height: int) -> None:
    d = ImageDraw.Draw(ctx.canvas)
    d.rectangle([0, y0, ctx.W, y0 + height], fill=ctx.c("bg"))
    d.rectangle([0, y0 + height - 4, ctx.W, y0 + height], fill=ctx.c("gold"))
    logo = engine._logo_image()
    x = ctx.M
    lh = height - 30
    if logo is not None:
        lw = int(lh * logo.width / logo.height)
        ctx.canvas.alpha_composite(logo.resize((lw, lh), Image.LANCZOS), (x, y0 + 13))
        x += lw + 28
    else:
        engine.text_box(ctx, "LOGO PLACEHOLDER", "sans_b", (x, y0 + 20, 150, lh - 10), max_size=20, min_size=12,
                        color=(200, 160, 70), align="center", valign="middle", auto_contrast=False)
        ctx.warn("logo_placeholder", "No logo uploaded yet: a placeholder is shown. Upload the logo in Settings.")
        x += 178
    s = ctx.settings
    fname, size, x, y, w, h = name_place(ctx.W, company.LEGAL_NAME)
    engine.text_box(ctx, company.LEGAL_NAME, fname, (x, y, w, h), max_size=size, min_size=size, color=ctx.c("ink"), max_lines=1, auto_contrast=False,
                    valign="middle", line_h=1.0)
    engine.text_box(ctx, s.get("wordmark_3", "DUBAI"), "sans_b", (x, y0 + 80, ctx.W - x - ctx.M, 34), max_size=24,
                    min_size=20, color=ctx.gold_text, tracking=12, max_lines=1, auto_contrast=False)


STRIP_PAD = 14
STRIP_INK = (24, 32, 48)
SAMPLE_WORDS = "SAMPLE — NOT FOR POSTING"


class StripRoom(NamedTuple):
    height: int                       # 0: this advert has no strip
    card: Image.Image | None          # the permit's QR code on white
    places: list                      # one (font, size, x, y from the strip's top, width, height) for each line


def _strip_words(s: dict) -> list[str]:
    return ([f"Advert permit {s['number']}"] if s.get("number") else []) + list(s.get("lines") or [])


def strip_rows(comp: dict, W: int = 1080) -> StripRoom:
    """Room for every word of the permit strip above the footer: a long line gets two or more rows, never fewer words."""
    s = comp.get("permit") or {}
    words = _strip_words(s)
    if not (words or s.get("asset_id")):
        return StripRoom(0, None, [])
    card = None
    if s.get("asset_id"):
        try:
            im = storage.load_asset_image(s["asset_id"])
        except Exception:
            im = None
        if im is not None:
            card = permit_qr.card(im, int(s["side"]), int(s.get("modules") or 0))
    M = int(W * 0.065)
    w = W - 2 * M - (card.width + 20 if card is not None else 0)
    fitted = []
    for i, text in enumerate(words):
        first = bool(s.get("number")) and i == 0
        fname, big, low, h = ("sans_b", 36, 28, 56) if first else ("sans", 30, 25, 44)
        size = next((n for n in range(big, low - 1, -1) if engine.font(fname, n).getlength(text) <= w), 26)
        f = engine.font(fname, size)
        fitted.append((fname, size, max(h, sum(f.getmetrics()) * len(engine._wrap(text, f, w)) + 8)))
    total = 2 * STRIP_PAD + sum(h for *_, h in fitted)
    height = max(card.height + 2 if card is not None else 0, total)
    spare, y, places = (height - total) // max(1, len(fitted)), STRIP_PAD, []
    for fname, size, h in fitted:
        places.append((fname, size, M, y, w, h + spare))
        y += h + spare
    return StripRoom(height, card, places)


def _permit_strip(ctx: engine.Ctx, y0: int, room: StripRoom) -> None:
    """Our own permit: its number and details on the left, its code bottom right. It has its own white band, so it never
    lies over the flyer, the words or the contact footer."""
    s, height, card = ctx.comp["permit"], room.height, room.card
    d = ImageDraw.Draw(ctx.canvas)
    d.rectangle([0, y0, ctx.W, y0 + height - 1], fill=(255, 255, 255))
    if card is not None:
        x, y = ctx.W - ctx.M - card.width, y0 + (height - card.height) // 2
        ctx.canvas.paste(card, (x, y))
        ctx.boxes.append(("qr:permit", (x, y, x + card.width, y + card.height)))
    elif s.get("asset_id"):
        ctx.warn("qr_missing", "The permit QR image could not be found. Please add the permit again.")
    for text, (fname, size, x, y, w, h) in zip(_strip_words(s), room.places):
        engine.text_box(ctx, text, fname, (x, y0 + y, w, h), max_size=size, min_size=size, color=STRIP_INK, valign="middle", auto_contrast=False, line_h=1.0)
    ctx.boxes.append(("permit", (0, y0, ctx.W, y0 + height)))


def _sample_band(ctx: engine.Ctx, top: int, bottom: int, words: str = SAMPLE_WORDS) -> None:
    """A demonstration picture says so, large, right under the header and clear of the names and details."""
    mid = min(top + 80, (top + bottom) // 2)
    ImageDraw.Draw(ctx.canvas).rectangle([0, mid - 62, ctx.W, mid + 62], fill=(176, 22, 22))
    engine.text_box(ctx, words, "sans_k", (20, mid - 52, ctx.W - 40, 104), max_size=74, min_size=30, color=(255, 255, 255),
                    align="center", valign="middle", max_lines=1, auto_contrast=False)


# ------------------------------------------------------------------ the clean advert: one fixed design, no choices

# (detail, font, largest size, smallest size, colour, space above)
CLEAN_LINES = (("project", "serif", 84, 50, "ink", 0), ("developer", "sans_b", 34, 28, "gold", 2), ("location", "sans", 34, 28, "ink", 6),
               ("price", "sans_k", 52, 36, "gold", 20), ("plan", "sans_b", 36, 28, "ink", 12), ("offer", "sans_b", 36, 28, "ink", 12),
               ("conditions", "sans", 28, 24, "ink", 16))
_LABELS = {"developer": "by {}", "plan": "Payment plan: {}", "offer": "Offer: {}"}


def _clean_text(key: str, value: str) -> str:
    name = {"plan": "payment plan", "offer": "offer"}.get(key)
    return value if name and name in value.lower() else _LABELS.get(key, "{}").format(value)


def _undrawable(text: str, fname: str) -> str:
    f = engine.font(fname, 40)
    none = bytes(f.getmask("\uffff"))
    return "".join(dict.fromkeys(ch for ch in text if not ch.isspace() and bytes(f.getmask(ch)) == none))


def _clean_picture(comp: dict) -> tuple[Image.Image | None, bool]:
    """(picture, is one missing): the chosen part of the covered flyer, or the genuine picture someone added."""
    pic = comp.get("picture")
    if not pic:
        return None, False
    if pic.get("asset_id"):
        im = storage.load_asset_image(pic["asset_id"])
        return im, im is None
    src = prepared_source(comp)
    if src is None:
        return None, True
    x, y, w, h = _rect_px(pic, src.size)
    return src.crop((x, y, w, h)), False


def _clean_lines(t: dict) -> list[tuple]:
    return [(_clean_text(k, str(t[k])), f, hi, lo, col, gap) for k, f, hi, lo, col, gap in CLEAN_LINES if t.get(k)]


def _fit_lines(lines: list[tuple], width: int, scale: float) -> tuple[int, list, bool]:
    """(height, lines with their final size and height, does every word fit the width) at this scale."""
    total, out, fits = 0, [], True
    for text, fname, hi, lo, col, gap in lines:
        f = engine.font(fname, max(lo, round(hi * scale)))
        rows, lh = engine._wrap(text, f, width), int(sum(f.getmetrics()) * 1.04)
        fits = fits and all(engine._width(r, f) <= width for r in rows)
        out.append((text, fname, f.size, col, gap, lh * len(rows)))
        total += gap + lh * len(rows)
    return total, out, fits


def _render_clean(comp: dict, settings: dict, size) -> tuple[Image.Image, dict]:
    ctx = engine.Ctx(comp, settings, size)
    room_s = strip_rows(comp, ctx.W)
    strip_h = room_s.height
    bottom = ctx.H - ctx.footer_h - strip_h
    t = comp.get("text") or {}
    lines = _clean_lines(t)
    width, room = ctx.W - 2 * ctx.M, bottom - 150 - 2 * 28
    im, missing = _clean_picture(comp)
    if missing:
        ctx.warn("missing_source", "The picture could not be found. Please choose it again.")

    # the words come first: they shrink a little, then the picture does; nothing is ever shortened or left out
    options = [(s / 100, ph) for s in range(100, 55, -5) for ph in ((400, 330, 260, 200) if im is not None else (0,))]
    for scale, pic_h in sorted(options, key=lambda o: -(o[0] * 1000 + o[1])):
        total, out, fits = _fit_lines(lines, width, scale)
        if fits and total + (pic_h + 24 if pic_h else 0) <= room:
            break
    else:
        ctx.warn("truncated", "There are too many words for the clean advert, and nothing may be left out. Use the flyer design instead.")
    odd = "".join(_undrawable(text, fname) for text, fname, *_ in lines)
    if odd:
        ctx.warn("content_omitted", f"The clean advert cannot show these letters: {odd[:12]}. Use the flyer design instead.")
    _compact_header(ctx, 0, 150)
    box = None
    y = 150
    if pic_h:
        # a little more picture when there is room for it
        pic_h = min(560, pic_h + max(0, room - total - pic_h - 24))
        ctx.canvas.paste(engine.cover(im, (ctx.W, pic_h)), (0, 150))
        box, y = [0, 150, ctx.W, pic_h], 150 + pic_h
        if im.width < 700:
            ctx.warn("low_res", "The picture is small, so it may look soft. Use a larger one if possible.")
    y += 28 + max(0, (bottom - 56 - y - total) // 2)
    for text, fname, px, col, gap, h in out:
        y += gap
        engine.text_box(ctx, text, fname, (ctx.M, y, width, h + 4), max_size=px, min_size=px, line_h=1.04,
                        color=ctx.gold_text if col == "gold" else ctx.c("ink"), auto_contrast=False)
        ctx.boxes.append((f"text:{fname}", (ctx.M, y, ctx.M + width, y + h)))
        y += h
    if strip_h:
        _permit_strip(ctx, bottom, room_s)
    if (comp.get("permit") or {}).get("sample"):
        _sample_band(ctx, 150, bottom)
    engine.draw_footer(ctx)
    info = {"warnings": ctx.warnings, "min_text_px": ctx.min_px, "size": list(size), "footer": engine.footer_info(ctx), "boxes": ctx.boxes, "qr": ctx.qrs, "words": ctx.drawn_texts} | ({"image_box": box} if box else {})
    return ctx.canvas.convert("RGB"), info


def render_developer(comp: dict, settings: dict, size=None):
    if comp.get("style") == "clean" and comp.get("design"):
        from . import deal_design
        return deal_design.render(comp, settings, size or (1080, 1350))
    if comp.get("style") == "clean":
        return _render_clean(comp, settings, size or (1080, 1350))
    src = prepared_source(comp)
    fmt = comp.get("format", "portrait")
    header_mode = comp.get("logo_mode", "bar")
    header_h = 150 if header_mode == "bar" else 0
    W = size[0] if size else 1080
    # the same shared contact footer as every other poster (an old "show_footer": false is ignored)
    footer_h = engine.footer_layout(settings, W)["h"]
    if src is None:
        return _missing_source(comp, settings, size or (W, 1350), header_h)
    pad = int(comp.get("padding", 24))
    room_s = strip_rows(comp, size[0] if size else W)
    strip_h = room_s.height
    if fmt == "original":
        img_w = W - 2 * pad
        img_h = int(src.height * img_w / src.width)
        H = header_h + img_h + 2 * pad + strip_h + footer_h
    else:
        H = 1350 if fmt == "portrait" else 1080
    if size:
        W, H = size
    ctx = engine.Ctx(comp, settings, (W, H))
    ctx.footer_h = footer_h
    ctx.content_bottom = H - footer_h - strip_h
    area = (pad, header_h + pad, W - pad, ctx.content_bottom - pad)
    aw, ah = area[2] - area[0], area[3] - area[1]
    scale = min(aw / src.width, ah / src.height)
    fw, fh = max(1, int(src.width * scale)), max(1, int(src.height * scale))
    # backdrop: softly blurred, darkened copy of the poster, or plain brand colour
    if comp.get("padding_style", "blur") == "blur":
        back = ImageOps.fit(src, (W, H), Image.LANCZOS).filter(ImageFilter.GaussianBlur(28))
        back = Image.blend(back, Image.new("RGB", (W, H), ctx.c("bg")), 0.55)
        ctx.canvas.paste(back, (0, 0))
    fitted = src.resize((fw, fh), Image.LANCZOS)
    fx = area[0] + (aw - fw) // 2
    fy = area[1] + (ah - fh) // 2
    ctx.canvas.paste(fitted, (fx, fy))
    if header_h:
        _compact_header(ctx, 0, header_h)
    else:
        ctx.comp.setdefault("show_wordmark", False)
        engine.draw_logo_and_wordmark(ctx)
    engine.draw_qr(ctx)
    if strip_h:
        _permit_strip(ctx, ctx.content_bottom, room_s)
    if (comp.get("permit") or {}).get("sample"):
        _sample_band(ctx, header_h, ctx.content_bottom)
    engine.draw_footer(ctx)
    # how much smaller the art is shown than it could be at full poster width (a larger source
    # file is not "smaller on screen", so equal designs get equal advice)
    shown = fw / min(src.width, aw)
    if shown < 0.8:
        pct = int(shown * 100)
        ctx.warn("dense_shrunk", f"The developer poster is shown at {pct}% of its size to fit. Small print may be hard "
                                 "to read on a phone; try the 'Original shape' format.")
    if src.width < 800:
        ctx.warn("low_res", "The uploaded image is small (low resolution). Ask the developer for a larger file if possible.")
    ctx.boxes.append(("art", (fx, fy, fx + fw, fy + fh)))
    info = {"warnings": ctx.warnings, "min_text_px": ctx.min_px, "size": [W, H], "scale": round(scale, 3),
            "image_box": [fx, fy, fw, fh], "footer": engine.footer_info(ctx), "boxes": ctx.boxes, "qr": ctx.qrs}
    return ctx.canvas.convert("RGB"), info


def _missing_source(comp: dict, settings: dict, size, header_h: int):
    """The developer picture is gone: a clearly branded 'missing' card (never a plain grey
    image that could pass as a finished poster). The warning blocks approval."""
    W, H = size
    ctx = engine.Ctx(comp, settings, (W, H))
    if header_h:
        _compact_header(ctx, 0, header_h)
    engine.text_box(ctx, "The developer picture is missing. Please upload it again.", "sans_b",
                    (ctx.M, int(H * 0.38), W - 2 * ctx.M, int(H * 0.2)), max_size=52, min_size=30,
                    color=ctx.c("ink"), align="center", valign="middle")
    engine.draw_footer(ctx)
    ctx.warn("missing_source", "The developer picture could not be found. Please upload it again.")
    info = {"warnings": ctx.warnings, "min_text_px": ctx.min_px, "size": [W, H], "footer": engine.footer_info(ctx),
            "boxes": ctx.boxes, "qr": ctx.qrs}
    return ctx.canvas.convert("RGB"), info


def suggest_bottom_strip(asset_id: str | None = None) -> dict:
    """A cautious starting suggestion only: the bottom 12% of the poster, where
    individual sales contacts are often printed. It is NOT detection; the user
    must check it covers only the contact details and adjust it."""
    return {"x": 0.0, "y": 0.88, "w": 1.0, "h": 0.12, "mode": "smooth", "suggested": True}
