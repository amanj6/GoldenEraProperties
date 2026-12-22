"""Re-branding a developer's poster.

The original upload is never modified. The user marks rectangles over the
individual sales contact details; each rectangle is covered with a flat colour or
a two-colour gradient sampled from just outside it (no pretend "AI removal").
Optionally the bottom strip can be cut off entirely. The poster is then fitted,
without cropping, inside the chosen format with a Golden Era header and footer.
"""
from __future__ import annotations

import statistics

from PIL import Image, ImageDraw, ImageFilter, ImageOps

from .. import storage
from . import engine
from .palettes import hex_rgb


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
    name = f'{s.get("wordmark_1", "GOLDEN ERA")} {s.get("wordmark_2", "PROPERTIES LLC")}'.strip()
    engine.text_box(ctx, name, "serif", (x, y0 + 22, ctx.W - x - ctx.M, 54), max_size=46, min_size=26,
                    color=ctx.c("ink"), max_lines=1, auto_contrast=False)
    engine.text_box(ctx, s.get("wordmark_3", "DUBAI"), "sans_b", (x, y0 + 80, ctx.W - x - ctx.M, 34), max_size=24,
                    min_size=20, color=ctx.gold_text, tracking=12, max_lines=1, auto_contrast=False)


def render_developer(comp: dict, settings: dict, size=None):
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
    if fmt == "original":
        img_w = W - 2 * pad
        img_h = int(src.height * img_w / src.width)
        H = header_h + img_h + 2 * pad + footer_h
    else:
        H = 1350 if fmt == "portrait" else 1080
    if size:
        W, H = size
    ctx = engine.Ctx(comp, settings, (W, H))
    ctx.footer_h = footer_h
    ctx.content_bottom = H - footer_h
    area = (pad, header_h + pad, W - pad, H - footer_h - pad)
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
