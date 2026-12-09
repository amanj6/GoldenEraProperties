"""Deterministic poster renderer (Pillow).

A *composition* is a small JSON document describing one poster: layout, palette,
background, texts, logo placement, contact details and an optional permit QR.
The same function renders previews and the final 1080 x 1350 export, so what the
user sees is exactly what is downloaded.
"""
from __future__ import annotations

import copy
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

from .. import config, storage
from . import backgrounds
from .palettes import contrast, get_palette, hex_rgb

FONT_FILES = {
    "serif": "DMSerifDisplay-Regular.ttf",
    "serif_i": "DMSerifDisplay-Italic.ttf",
    "sans": "Lato-Regular.ttf",
    "sans_b": "Lato-Bold.ttf",
    "sans_k": "Lato-Black.ttf",
    "sans_i": "Lato-Italic.ttf",
}

LAYOUTS = {
    "skyline": "Photo-led skyline",
    "editorial": "Minimal editorial",
    "insight": "Market insight / news",
    "neighbourhood": "Neighbourhood explainer",
    "lifestyle": "Lifestyle arch",
    "checklist": "Checklist",
    "services": "Trust & services",
    "question": "Buyer question",
}

SMALL_TEXT_PX = 26  # at 1080 px wide; below this text is hard to read on a phone


@lru_cache(maxsize=256)
def font(name: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(config.FONT_DIR / FONT_FILES[name]), max(6, int(size)))


class Ctx:
    def __init__(self, comp: dict, settings: dict, size: tuple[int, int]):
        self.comp = comp
        self.settings = settings
        self.W, self.H = size
        self.pal = get_palette(comp.get("palette"))
        self.canvas = Image.new("RGBA", size, hex_rgb(self.pal["bg"]) + (255,))
        self.draw = ImageDraw.Draw(self.canvas)
        self.warnings: list[dict] = []
        self.min_px: int | None = None
        self.footer_h = int(self.H * 0.105) if comp.get("show_footer", True) else 0
        self.content_bottom = self.H - self.footer_h
        self.M = int(self.W * 0.065)  # side margin
        self.used_photo: dict | None = None

    def warn(self, code: str, message: str) -> None:
        if not any(w["code"] == code for w in self.warnings):
            self.warnings.append({"code": code, "message": message})

    def track_size(self, px: int) -> None:
        self.min_px = px if self.min_px is None else min(self.min_px, px)

    def c(self, key: str) -> tuple[int, int, int]:
        return hex_rgb(self.pal[key])

    @property
    def gold_text(self) -> tuple[int, int, int]:
        """Gold that stays readable on this palette's background."""
        return hex_rgb(self.pal["gold_light"] if self.pal["dark"] else self.pal.get("gold_text", self.pal["gold"]))


# ---------------------------------------------------------------- text helpers

def _wrap(text: str, f: ImageFont.FreeTypeFont, max_w: float, tracking: int = 0) -> list[str]:
    lines: list[str] = []
    for para in (text or "").split("\n"):
        words = para.split()
        if not words:
            lines.append("")
            continue
        cur = words[0]
        for w in words[1:]:
            trial = cur + " " + w
            if _width(trial, f, tracking) <= max_w:
                cur = trial
            else:
                lines.append(cur)
                cur = w
        lines.append(cur)
    return lines


def _width(text: str, f: ImageFont.FreeTypeFont, tracking: int = 0) -> float:
    return f.getlength(text) + tracking * max(0, len(text) - 1)


def fit_size(text: str, fname: str, w: int, h: int, max_size: int, min_size: int, line_h: float = 1.12) -> int:
    size = max_size
    while size > min_size:
        f = font(fname, size)
        asc, desc = f.getmetrics()
        lines = _wrap(text, f, w)
        if int((asc + desc) * line_h) * len(lines) <= h:
            return size
        size -= 1
    return min_size


def draw_tracked(draw: ImageDraw.ImageDraw, xy, text, f, fill, tracking=0):
    x, y = xy
    if not tracking:
        draw.text((x, y), text, font=f, fill=fill)
        return
    for ch in text:
        draw.text((x, y), ch, font=f, fill=fill)
        x += f.getlength(ch) + tracking


def _region_mean(ctx: Ctx, box) -> tuple[int, int, int]:
    x0, y0, x1, y1 = [int(v) for v in box]
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(ctx.W, max(x0 + 1, x1)), min(ctx.H, max(y0 + 1, y1))
    region = ctx.canvas.crop((x0, y0, x1, y1)).convert("RGB").resize((8, 8))
    px = list(region.getdata())
    n = len(px)
    return tuple(sum(p[i] for p in px) // n for i in range(3))  # type: ignore[return-value]


def ensure_contrast(ctx: Ctx, box, color, large: bool) -> None:
    """If text would be hard to read on what is underneath, add a soft shade."""
    bg = _region_mean(ctx, box)
    need = 3.0 if large else 4.5
    if contrast(color, bg) >= need:
        return
    dark_text = sum(color) < 380
    shade = (255, 255, 255) if dark_text else (0, 0, 0)
    pad = 18
    x0, y0, x1, y1 = box
    layer = Image.new("RGBA", ctx.canvas.size, (0, 0, 0, 0))
    ImageDraw.Draw(layer).rounded_rectangle([x0 - pad, y0 - pad // 2, x1 + pad, y1 + pad // 2], radius=16,
                                            fill=shade + (150,))
    layer = layer.filter(ImageFilter.GaussianBlur(10))
    ctx.canvas.alpha_composite(layer)


def text_box(ctx: Ctx, text: str, fname: str, box, *, max_size: int, min_size: int, color,
             align: str = "left", valign: str = "top", line_h: float = 1.12, tracking: int = 0,
             max_lines: int | None = None, upper: bool = False, auto_contrast: bool = True) -> int:
    """Fit text into box (x, y, w, h). Returns the y coordinate under the text."""
    if not text or not str(text).strip():
        return box[1]
    text = str(text).strip()
    if upper:
        text = text.upper()
    x, y, w, h = box
    size = max_size
    while True:
        f = font(fname, size)
        lines = _wrap(text, f, w, tracking)
        asc, desc = f.getmetrics()
        lh = int((asc + desc) * line_h)
        total = lh * len(lines) - int((asc + desc) * (line_h - 1))
        fits = total <= h and (max_lines is None or len(lines) <= max_lines)
        if fits or size <= min_size:
            break
        size = max(min_size, int(size * 0.93))
    if not fits:
        allowed = max(1, min(max_lines or 99, (h + int((asc + desc) * (line_h - 1))) // max(1, lh)))
        if len(lines) > allowed:
            lines = lines[:allowed]
            last = lines[-1]
            while last and _width(last + "…", f, tracking) > w:
                last = last[:-1].rstrip()
            lines[-1] = last + "…"
            total = lh * len(lines)
            ctx.warn("truncated", "Some text was too long and has been shortened with “…”. Please shorten it.")
    ctx.track_size(size)
    ty = y + (h - total) // 2 if valign == "middle" else (y + h - total if valign == "bottom" else y)
    widths = [_width(ln, f, tracking) for ln in lines]
    if auto_contrast:
        bx0 = min(x + (w - wd) / 2 if align == "center" else (x + w - wd if align == "right" else x) for wd in widths)
        bx1 = max(x + (w + wd) / 2 if align == "center" else (x + w if align == "right" else x + wd) for wd in widths)
        ensure_contrast(ctx, (bx0, ty, bx1, ty + total), color, size >= 44)
    draw = ImageDraw.Draw(ctx.canvas)
    for i, ln in enumerate(lines):
        wd = widths[i]
        lx = x + (w - wd) / 2 if align == "center" else (x + w - wd if align == "right" else x)
        draw_tracked(draw, (lx, ty + i * lh), ln, f, color, tracking)
    return ty + total


# ------------------------------------------------------------- image helpers

def cover(im: Image.Image, size, focus=(0.5, 0.5)) -> Image.Image:
    return ImageOps.fit(im.convert("RGB"), (int(size[0]), int(size[1])), Image.LANCZOS, centering=focus)


def background_image(ctx: Ctx, size) -> Image.Image:
    bg = ctx.comp.get("background") or {}
    focus = tuple(bg.get("focus") or (0.5, 0.5))
    if bg.get("kind") == "photo" and bg.get("photo_id"):
        from ..content import photos
        im = photos.load(bg["photo_id"])
        meta = photos.get(bg["photo_id"])
        if im is not None:
            if "focus" not in bg and meta:
                focus = tuple(meta.get("focus") or (0.5, 0.5))
            ctx.used_photo = meta
            return cover(im, size, focus)
        ctx.warn("missing_background", "The chosen photo could not be found, so a drawn background is used.")
    if bg.get("kind") == "asset" and bg.get("asset_id"):
        im = storage.load_asset_image(bg["asset_id"])
        if im is not None:
            return cover(im, size, focus)
        ctx.warn("missing_background", "The chosen picture could not be found, so a drawn background is used.")
    gen = bg.get("gen") or "skyline_dusk"
    seed = int(bg.get("seed") or 1)
    # Generate at canvas size for crispness, then crop to the requested box.
    base = backgrounds.generate(gen, ctx.comp.get("palette") or "navy_gold", seed, (ctx.W, ctx.H))
    return cover(base, size, focus)


def background_is_ai(ctx: Ctx) -> bool:
    bg = ctx.comp.get("background") or {}
    if bg.get("kind") != "asset" or not bg.get("asset_id"):
        return False
    from .. import db
    a = db.one("SELECT kind FROM assets WHERE id=?", (bg["asset_id"],))
    return bool(a and a["kind"] == "ai")


def vertical_fade(size, top_alpha: int, bottom_alpha: int, color) -> Image.Image:
    w, h = size
    col = Image.new("L", (1, 256))
    for y in range(256):
        col.putpixel((0, y), int(top_alpha + (bottom_alpha - top_alpha) * (y / 255)))
    mask = col.resize((w, h), Image.BILINEAR)
    layer = Image.new("RGBA", size, color + (0,))
    layer.putalpha(mask)
    return layer


def is_photo(ctx: Ctx) -> bool:
    bg = ctx.comp.get("background") or {}
    return bg.get("kind") in ("photo", "asset") and bool(bg.get("photo_id") or bg.get("asset_id"))


def eased_fade(size, stops: list[tuple[float, int]], color) -> Image.Image:
    """Overlay whose opacity follows (position 0..1, alpha) stops with smooth easing."""
    w, h = size
    col = Image.new("L", (1, 512))
    for y in range(512):
        t = y / 511
        a = stops[-1][1]
        for (p0, a0), (p1, a1) in zip(stops, stops[1:]):
            if p0 <= t <= p1:
                u = (t - p0) / max(1e-6, p1 - p0)
                u = u * u * (3 - 2 * u)
                a = a0 + (a1 - a0) * u
                break
        else:
            if t < stops[0][0]:
                a = stops[0][1]
        col.putpixel((0, y), int(a))
    layer = Image.new("RGBA", size, color + (0,))
    layer.putalpha(col.resize((w, h), Image.BILINEAR))
    return layer


def photo_wash(ctx: Ctx, top: float = 0.16, solid: float = 0.42, a_top: int = 95, a_solid: int = 236) -> None:
    """Real photo visible at the top, fading into a calm panel for the text."""
    ctx.canvas.alpha_composite(eased_fade((ctx.W, ctx.H), [(0.0, a_top), (top, a_top), (solid, a_solid), (1.0, a_solid)],
                                          ctx.c("bg")))


def gold_gradient(size, pal) -> Image.Image:
    w, h = size
    a, b = hex_rgb(pal["gold_light"]), hex_rgb(pal["gold"])
    row = Image.new("RGB", (256, 1))
    for x in range(256):
        t = x / 255
        t = 1 - abs(t - 0.35) / 0.65 if t > 0.35 else t / 0.35
        row.putpixel((x, 0), tuple(int(b[i] + (a[i] - b[i]) * t) for i in range(3)))
    return row.resize((w, h), Image.BILINEAR)


def cta_pill(ctx: Ctx, text: str, x: int, y: int, *, max_w: int | None = None, center: bool = False) -> int:
    if not text:
        return y
    text = text.upper()
    size = 38
    max_w = max_w or int(ctx.W * 0.7)
    while size > 24:
        f = font("sans_k", size)
        tw = _width(text, f, 2)
        if tw + size * 3.2 <= max_w:
            break
        size -= 2
    f = font("sans_k", size)
    tw = _width(text, f, 2)
    ph = int(size * 2.1)
    pw = int(tw + size * 3.4)
    if center:
        x = (ctx.W - pw) // 2
    ctx.track_size(size)
    shadow = Image.new("RGBA", ctx.canvas.size, (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle([x + 4, y + 8, x + pw + 4, y + ph + 8], radius=ph // 2, fill=(0, 0, 0, 90))
    ctx.canvas.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(10)))
    mask = Image.new("L", (pw, ph), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, pw - 1, ph - 1], radius=ph // 2, fill=255)
    ctx.canvas.paste(gold_gradient((pw, ph), ctx.pal), (x, y), mask)
    d = ImageDraw.Draw(ctx.canvas)
    asc, desc = f.getmetrics()
    ty = y + (ph - (asc + desc)) // 2 + 2
    draw_tracked(d, (x + size * 1.1, ty), text, f, (24, 22, 20), 2)
    ax = x + size * 1.1 + tw + size * 0.7
    ay = y + ph // 2
    d.line([(ax, ay), (ax + size * 0.9, ay)], fill=(24, 22, 20), width=max(3, size // 10))
    d.line([(ax + size * 0.55, ay - size * 0.33), (ax + size * 0.9, ay), (ax + size * 0.55, ay + size * 0.33)],
           fill=(24, 22, 20), width=max(3, size // 10), joint="curve")
    return y + ph


def cta_text(ctx: Ctx, text: str, x: int, y: int, color, *, center=False, max_w: int | None = None) -> int:
    """Call to action as underlined capitals; wraps within max_w."""
    if not text:
        return y
    max_w = max_w or (ctx.W - 2 * ctx.M)
    if center:
        x = ctx.M
        max_w = ctx.W - 2 * ctx.M
    bottom = text_box(ctx, text, "sans_k", (x, y, max_w, 96), max_size=34, min_size=26, color=color,
                      tracking=3, upper=True, max_lines=2, align="center" if center else "left", line_h=1.2)
    d = ImageDraw.Draw(ctx.canvas)
    lx = (ctx.W - 90) // 2 if center else x
    d.line([(lx, bottom + 14), (lx + 90, bottom + 14)], fill=hex_rgb(ctx.pal["gold"]), width=4)
    return bottom + 24


# --------------------------------------------------------------- brand blocks

def _logo_image():
    logo, _ = storage.get_logo()
    if logo is None:
        return None
    bbox = logo.getchannel("A").getbbox()
    return logo.crop(bbox) if bbox else logo


def draw_logo_and_wordmark(ctx: Ctx, on_photo: bool = False) -> None:
    lg = ctx.comp.get("logo") or {}
    lx, ly, lw = float(lg.get("x", 0.06)), float(lg.get("y", 0.03)), float(lg.get("w", 0.13))
    x, y, w = int(lx * ctx.W), int(ly * ctx.H), max(40, int(lw * ctx.W))
    logo = _logo_image()
    if logo is None:
        h = int(w * 1.25)
        d = ImageDraw.Draw(ctx.canvas)
        for i in range(0, w, 16):
            d.line([(x + i, y), (x + min(i + 8, w), y)], fill=(200, 160, 70), width=3)
            d.line([(x + i, y + h), (x + min(i + 8, w), y + h)], fill=(200, 160, 70), width=3)
        for j in range(0, h, 16):
            d.line([(x, y + j), (x, y + min(j + 8, h))], fill=(200, 160, 70), width=3)
            d.line([(x + w, y + j), (x + w, y + min(j + 8, h))], fill=(200, 160, 70), width=3)
        text_box(ctx, "LOGO PLACEHOLDER – upload logo in Settings", "sans_b", (x + 8, y + 8, w - 16, h - 16),
                 max_size=22, min_size=12, color=(200, 160, 70), align="center", valign="middle", auto_contrast=False)
        ctx.warn("logo_placeholder", "No logo uploaded yet: a placeholder box is shown. Upload the logo in Settings before posting.")
        lh = h
    else:
        lh = int(w * logo.height / logo.width)
        lim = logo.resize((w, lh), Image.LANCZOS)
        if on_photo:
            glow = Image.new("RGBA", ctx.canvas.size, (0, 0, 0, 0))
            alpha = Image.new("L", ctx.canvas.size, 0)
            alpha.paste(lim.getchannel("A"), (x, y))
            glow.putalpha(alpha.point(lambda v: v // 3).filter(ImageFilter.GaussianBlur(12)))
            ctx.canvas.alpha_composite(glow)
        ctx.canvas.alpha_composite(lim, (x, y))
    if not ctx.comp.get("show_wordmark", True):
        return
    s = ctx.settings
    l1 = s.get("wordmark_1", "GOLDEN ERA")
    l2 = s.get("wordmark_2", "PROPERTIES LLC")
    l3 = s.get("wordmark_3", "DUBAI")
    color = (255, 255, 255) if on_photo else ctx.c("ink")
    gold = ctx.c("gold_light") if (on_photo or ctx.pal["dark"]) else ctx.c("gold")
    f1, f2, f3 = font("serif", 66), font("sans_b", 27), font("sans_b", 27)
    w1, w2, w3 = _width(l1, f1, 5), _width(l2, f2, 9), _width(l3, f3, 16)
    block_w = max(w1, w2, w3 + 180)
    block_h = 66 + 12 + 30 + 14 + 30
    cx_logo = x + w / 2
    bx = x + w + 40 if cx_logo < ctx.W / 2 else x - 40 - block_w
    bx = max(ctx.M // 2, min(bx, ctx.W - ctx.M // 2 - block_w))
    by = y + (lh - block_h) // 2
    ensure_contrast(ctx, (bx, by, bx + block_w, by + block_h), color, True)
    d = ImageDraw.Draw(ctx.canvas)
    mid = bx + block_w / 2
    draw_tracked(d, (mid - w1 / 2, by), l1, f1, color, 5)
    draw_tracked(d, (mid - w2 / 2, by + 78), l2, f2, color, 9)
    y3 = by + 122
    draw_tracked(d, (mid - w3 / 2, y3), l3, f3, color, 16)
    ly3 = y3 + 16
    d.line([(mid - w3 / 2 - 90, ly3), (mid - w3 / 2 - 22, ly3)], fill=gold, width=3)
    d.line([(mid + w3 / 2 + 22, ly3), (mid + w3 / 2 + 90, ly3)], fill=gold, width=3)


def _icon_phone(d, cx, cy, r, col):
    w, h = r * 0.9, r * 1.5
    d.rounded_rectangle([cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2], radius=r * 0.22, outline=col, width=3)
    d.line([(cx - w * 0.18, cy + h * 0.33), (cx + w * 0.18, cy + h * 0.33)], fill=col, width=3)


def _icon_mail(d, cx, cy, r, col):
    w, h = r * 1.6, r * 1.1
    d.rectangle([cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2], outline=col, width=3)
    d.line([(cx - w / 2, cy - h / 2), (cx, cy + h * 0.1), (cx + w / 2, cy - h / 2)], fill=col, width=3)


def _icon_globe(d, cx, cy, r, col):
    d.ellipse([cx - r * 0.75, cy - r * 0.75, cx + r * 0.75, cy + r * 0.75], outline=col, width=3)
    d.ellipse([cx - r * 0.32, cy - r * 0.75, cx + r * 0.32, cy + r * 0.75], outline=col, width=2)
    d.line([(cx - r * 0.75, cy), (cx + r * 0.75, cy)], fill=col, width=2)


def draw_footer(ctx: Ctx) -> None:
    if not ctx.footer_h:
        return
    contact = ctx.comp.get("contact") or {}
    s = ctx.settings
    phone = contact.get("phone", s.get("phone", ""))
    email = contact.get("email", s.get("email", ""))
    web = contact.get("website", s.get("website", ""))
    y0 = ctx.H - ctx.footer_h
    d = ImageDraw.Draw(ctx.canvas)
    d.rectangle([0, y0, ctx.W, ctx.H], fill=ctx.c("footer"))
    d.rectangle([0, y0, ctx.W, y0 + 4], fill=ctx.c("gold"))
    col = ctx.c("footer_ink")
    gold = ctx.c("gold_light")
    row_h = (ctx.footer_h - 4) / 2
    items_top = [(i, t) for i, t in ((_icon_phone, phone), (_icon_mail, email)) if t]
    items_bot = [(_icon_globe, web)] if web else []
    for row, items in enumerate((items_top, items_bot)):
        if not items:
            continue
        size = 33
        while size > 20:
            f = font("sans", size)
            total = sum(_width(t, f) + size * 1.9 for _, t in items) + (len(items) - 1) * size * 2.2
            if total <= ctx.W - 2 * ctx.M:
                break
            size -= 1
        f = font("sans", size)
        ctx.track_size(size)
        total = sum(_width(t, f) + size * 1.9 for _, t in items) + (len(items) - 1) * size * 2.2
        x = (ctx.W - total) / 2
        cy = y0 + 4 + row_h * row + row_h / 2 + (6 if row == 0 else -6)
        asc, desc = f.getmetrics()
        for k, (icon, t) in enumerate(items):
            icon(d, x + size * 0.6, cy, size * 0.6, gold)
            d.text((x + size * 1.6, cy - (asc + desc) / 2 + 2), t, font=f, fill=col)
            x += _width(t, f) + size * 1.9
            if k < len(items) - 1:
                d.line([(x + size * 1.1, cy - size * 0.6), (x + size * 1.1, cy + size * 0.6)], fill=gold, width=2)
                x += size * 2.2


def draw_qr(ctx: Ctx) -> None:
    qr = ctx.comp.get("qr") or {}
    if not qr.get("asset_id"):
        if qr.get("ref"):
            text_box(ctx, qr["ref"], "sans_b", (ctx.M, ctx.content_bottom - 52, ctx.W - 2 * ctx.M, 40),
                     max_size=26, min_size=20, color=ctx.c("ink"), align="right")
        return
    im = storage.load_asset_image(qr["asset_id"])
    if im is None:
        ctx.warn("qr_missing", "The permit QR image could not be found. Please upload it again.")
        return
    side = int(ctx.W * float(qr.get("size", 0.17)))
    im = im.convert("RGB")
    scale = side / max(im.width, im.height)
    resample = Image.NEAREST if scale >= 1 else Image.LANCZOS
    qim = im.resize((max(1, int(im.width * scale)), max(1, int(im.height * scale))), resample)
    pad = 14
    ref = qr.get("ref", "")
    ref_h = 34 if ref else 0
    cw, ch = qim.width + 2 * pad, qim.height + 2 * pad + ref_h
    corner = qr.get("pos", "bottom-right")
    x = ctx.W - ctx.M - cw if corner.endswith("right") else ctx.M
    y = ctx.content_bottom - ch - 24 if corner.startswith("bottom") else int(ctx.H * 0.2)
    d = ImageDraw.Draw(ctx.canvas)
    d.rounded_rectangle([x, y, x + cw, y + ch], radius=12, fill=(255, 255, 255))
    ctx.canvas.paste(qim, (x + pad, y + pad))
    if ref:
        text_box(ctx, ref, "sans_b", (x + 6, y + pad + qim.height + 6, cw - 12, ref_h - 4),
                 max_size=22, min_size=14, color=(20, 20, 20), align="center", auto_contrast=False)
    if side < 150:
        ctx.warn("qr_small", "The permit QR code may be too small to scan. Make it larger.")


def draw_illustrative_tag(ctx: Ctx) -> None:
    if not ctx.comp.get("illustrative_tag", True) or not background_is_ai(ctx):
        return
    text_box(ctx, "Illustrative image", "sans_i", (ctx.M, ctx.content_bottom - 44, 360, 32),
             max_size=22, min_size=20, color=(255, 255, 255))


def draw_photo_credit(ctx: Ctx) -> None:
    """Small vertical credit along the right edge (required for CC BY photos)."""
    p = ctx.used_photo
    if not p:
        return
    from ..content import photos
    text = photos.credit_line(p)
    if not text:
        return
    size = 20
    f = font("sans", size)
    tw = int(_width(text, f)) + 24
    th = size + 14
    strip = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
    sd = ImageDraw.Draw(strip)
    sd.rounded_rectangle([0, 0, tw - 1, th - 1], radius=th // 2, fill=(0, 0, 0, 120))
    sd.text((12, 5), text, font=f, fill=(255, 255, 255, 235))
    strip = strip.rotate(90, expand=True)
    x = ctx.W - strip.width - 10
    y = max(int(ctx.H * 0.16), ctx.content_bottom - strip.height - 16)
    ctx.canvas.alpha_composite(strip, (x, y))  # credit is meant to be small: not counted as small text


def source_line(ctx: Ctx, y: int | None = None, color=None) -> None:
    src = (ctx.comp.get("text") or {}).get("source_line")
    if not src:
        return
    yy = y if y is not None else ctx.content_bottom - 70
    text_box(ctx, src, "sans_i", (ctx.M, yy, ctx.W - 2 * ctx.M, 56), max_size=26, min_size=20,
             color=color or ctx.c("muted"), max_lines=2)


# ---------------------------------------------------------------------- layouts

def L_skyline(ctx: Ctx):
    t = ctx.comp.get("text", {})
    bg = background_image(ctx, (ctx.W, ctx.H))
    ctx.canvas.paste(bg, (0, 0))
    tint = ctx.c("bg")
    if is_photo(ctx):   # let the real photo show: darken only behind the words
        ctx.canvas.alpha_composite(eased_fade((ctx.W, ctx.H), [(0.0, 205), (0.27, 160), (0.55, 35), (0.72, 0), (1.0, 0)], tint))
    else:
        ctx.canvas.alpha_composite(vertical_fade((ctx.W, int(ctx.H * 0.8)), 238, 0, tint))
    ctx.canvas.alpha_composite(vertical_fade((ctx.W, int(ctx.H * 0.35)), 0, 200, (0, 0, 0)), (0, ctx.content_bottom - int(ctx.H * 0.35)))
    side = Image.new("L", (256, 1))
    for x in range(256):
        side.putpixel((x, 0), int(170 * max(0.0, 1 - x / 200)))
    shade = Image.new("RGBA", (ctx.W, ctx.H), tint + (0,))
    shade.putalpha(side.resize((ctx.W, ctx.H), Image.BILINEAR))
    ctx.canvas.alpha_composite(shade)
    draw_logo_and_wordmark(ctx, on_photo=True)
    M, W, H = ctx.M, ctx.W, ctx.H
    y = int(H * 0.215)
    y = text_box(ctx, t.get("headline"), "serif", (M, y, int(W * 0.86), int(H * 0.2)), max_size=116, min_size=58,
                 color=(255, 255, 255), line_h=1.02)
    if t.get("accent"):
        y = text_box(ctx, t["accent"], "serif_i", (M, y + 6, int(W * 0.86), int(H * 0.1)), max_size=104, min_size=54,
                     color=ctx.c("gold_light"), line_h=1.0)
    if t.get("body"):
        y = text_box(ctx, t["body"], "sans", (M, y + 30, int(W * 0.72), int(H * 0.12)), max_size=38, min_size=28,
                     color=(245, 240, 230), line_h=1.25)
    cta_pill(ctx, t.get("cta", ""), M, ctx.content_bottom - int(H * 0.11))
    source_line(ctx, ctx.content_bottom - 46, (230, 230, 230))


def L_editorial(ctx: Ctx):
    t = ctx.comp.get("text", {})
    pal, M, W, H = ctx.pal, ctx.M, ctx.W, ctx.H
    base = backgrounds.generate("marble", ctx.comp.get("palette"), 3, (W, H)) if not pal["dark"] else \
        backgrounds.vgradient((W, H), [ctx.c("bg2"), ctx.c("bg")])
    ctx.canvas.paste(base, (0, 0))
    draw_logo_and_wordmark(ctx)
    d = ImageDraw.Draw(ctx.canvas)
    y = int(H * 0.205)
    d.line([(M, y), (M + 120, y)], fill=ctx.c("gold"), width=4)
    if t.get("kicker"):
        text_box(ctx, t["kicker"], "sans_b", (M + 140, y - 16, W - 2 * M - 140, 34), max_size=26, min_size=22,
                 color=ctx.gold_text, tracking=5, upper=True, max_lines=1)
    y = text_box(ctx, t.get("headline"), "serif", (M, y + 40, W - 2 * M, int(H * 0.2)), max_size=98, min_size=54,
                 color=ctx.c("ink"), line_h=1.04)
    if t.get("accent"):
        y = text_box(ctx, t["accent"], "serif_i", (M, y + 4, W - 2 * M, int(H * 0.08)), max_size=80, min_size=44,
                     color=ctx.gold_text)
    # image window on the right, text column on the left
    img_top = max(y + 50, int(H * 0.5))
    ix0, ix1 = int(W * 0.47), W - M
    iy1 = ctx.content_bottom - M
    if iy1 - img_top > 200:
        d.rectangle([ix0 + 18, img_top + 18, ix1 + 18, iy1 + 18], outline=ctx.c("gold"), width=3)
        ctx.canvas.paste(background_image(ctx, (ix1 - ix0, iy1 - img_top)), (ix0, img_top))
    col_w = ix0 - M - 40
    yb = text_box(ctx, t.get("body"), "sans", (M, img_top, col_w, int(H * 0.2)), max_size=36, min_size=27,
                  color=ctx.c("muted"), line_h=1.3)
    cta_text(ctx, t.get("cta", ""), M, max(yb + 40, iy1 - 100), ctx.c("ink"), max_w=col_w)
    source_line(ctx, ctx.content_bottom - 42)


def L_insight(ctx: Ctx):
    t = ctx.comp.get("text", {})
    M, W, H = ctx.M, ctx.W, ctx.H
    ctx.canvas.paste(background_image(ctx, (W, H)), (0, 0))
    if is_photo(ctx):
        photo_wash(ctx, 0.14, 0.4, 140, 228)
    else:
        ctx.canvas.alpha_composite(Image.new("RGBA", (W, H), ctx.c("bg") + (150,)))
    draw_logo_and_wordmark(ctx)
    ink, gold = ctx.c("ink"), ctx.gold_text
    y = int(H * 0.215)
    if t.get("kicker"):
        y = text_box(ctx, t["kicker"], "sans_b", (M, y, W - 2 * M, 36), max_size=27, min_size=22, color=gold,
                     tracking=5, upper=True, max_lines=1) + 26
    if t.get("figure"):
        y = text_box(ctx, t["figure"], "serif", (M, y, W - 2 * M, int(H * 0.15)), max_size=190, min_size=90,
                     color=gold, line_h=1.0, max_lines=1)
        if t.get("figure_label"):
            y = text_box(ctx, t["figure_label"], "sans_b", (M, y + 12, W - 2 * M, 90), max_size=38, min_size=28,
                         color=ink, max_lines=2) + 20
        y = text_box(ctx, t.get("headline"), "serif", (M, y + 20, W - 2 * M, int(H * 0.14)), max_size=64,
                     min_size=40, color=ink, line_h=1.08)
    else:
        y = text_box(ctx, t.get("headline"), "serif", (M, y, W - 2 * M, int(H * 0.24)), max_size=92, min_size=50,
                     color=ink, line_h=1.05)
    if t.get("body"):
        y = text_box(ctx, t["body"], "sans", (M, y + 26, W - 2 * M, int(H * 0.12)), max_size=36, min_size=27,
                     color=ctx.c("muted"), line_h=1.28)
    # source card
    src = t.get("source_line")
    cta_y = ctx.content_bottom - int(H * 0.105)
    if src:
        card_h = 112
        cy = cta_y - card_h - 34
        d = ImageDraw.Draw(ctx.canvas)
        d.rounded_rectangle([M, cy, W - M, cy + card_h], radius=14, fill=ctx.c("panel"))
        d.rectangle([M, cy, M + 8, cy + card_h], fill=ctx.c("gold"))
        text_box(ctx, src, "sans", (M + 34, cy + 16, W - 2 * M - 60, card_h - 32), max_size=27, min_size=21,
                 color=ink, max_lines=3, valign="middle")
    cta_pill(ctx, t.get("cta", ""), M, cta_y)


def L_neighbourhood(ctx: Ctx):
    t = ctx.comp.get("text", {})
    M, W, H = ctx.M, ctx.W, ctx.H
    split = int(H * 0.5)
    ctx.canvas.paste(background_image(ctx, (W, split)), (0, 0))
    ctx.canvas.alpha_composite(eased_fade((W, int(H * 0.3)), [(0.0, 215), (0.45, 150), (1.0, 0)], (8, 12, 22)))
    d = ImageDraw.Draw(ctx.canvas)
    d.rectangle([0, split, W, H], fill=ctx.c("bg"))
    d.rectangle([0, split, W, split + 5], fill=ctx.c("gold"))
    draw_logo_and_wordmark(ctx, on_photo=True)
    area = t.get("area") or ""
    if area:
        f = font("sans_k", 34)
        tw = _width(area.upper(), f, 3)
        cx0, cy0 = M, split - 40
        mask = Image.new("L", (int(tw + 70), 80), 0)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, int(tw + 69), 79], radius=40, fill=255)
        ctx.canvas.paste(gold_gradient(mask.size, ctx.pal), (cx0, cy0), mask)
        draw_tracked(ImageDraw.Draw(ctx.canvas), (cx0 + 35, cy0 + 20), area.upper(), f, (24, 22, 20), 3)
        ctx.track_size(34)
    ink = ctx.c("ink")
    gold = ctx.gold_text
    y = split + 70
    if t.get("kicker"):
        y = text_box(ctx, t["kicker"], "sans_b", (M, y, W - 2 * M, 34), max_size=26, min_size=22, color=gold,
                     tracking=5, upper=True, max_lines=1) + 16
    y = text_box(ctx, t.get("headline"), "serif", (M, y, W - 2 * M, int(H * 0.11)), max_size=70, min_size=44,
                 color=ink, line_h=1.05) + 24
    points = [p for p in (t.get("points") or []) if p][:3]
    cta_y = ctx.content_bottom - 76
    if points:
        row_h = min(92, (cta_y - 20 - y) // len(points))
        for i, p in enumerate(points):
            ry = y + i * row_h
            d = ImageDraw.Draw(ctx.canvas)
            d.ellipse([M, ry + 4, M + 48, ry + 52], outline=gold, width=3)
            text_box(ctx, str(i + 1), "serif", (M, ry + 6, 48, 44), max_size=32, min_size=28, color=gold,
                     align="center", valign="middle", auto_contrast=False)
            text_box(ctx, p, "sans", (M + 72, ry + 4, W - 2 * M - 72, row_h - 12), max_size=34, min_size=26,
                     color=ink, valign="middle", line_h=1.15)
    elif t.get("body"):
        text_box(ctx, t["body"], "sans", (M, y, W - 2 * M, cta_y - y - 20), max_size=36, min_size=27,
                 color=ctx.c("muted"), line_h=1.28)
    cta_text(ctx, t.get("cta", ""), M, cta_y, gold)


def L_lifestyle(ctx: Ctx):
    t = ctx.comp.get("text", {})
    M, W, H = ctx.M, ctx.W, ctx.H
    ctx.canvas.paste(backgrounds.vgradient((W, H), [ctx.c("bg2"), ctx.c("bg"), ctx.c("bg")]), (0, 0))
    draw_logo_and_wordmark(ctx)
    ax0, ax1 = int(W * 0.14), int(W * 0.86)
    ay0, ay1 = int(H * 0.2), int(H * 0.54)
    aw = ax1 - ax0
    mask = Image.new("L", (aw, ay1 - ay0), 0)
    md = ImageDraw.Draw(mask)
    md.ellipse([0, 0, aw - 1, aw - 1], fill=255)
    md.rectangle([0, aw // 2, aw - 1, ay1 - ay0], fill=255)
    d = ImageDraw.Draw(ctx.canvas)
    off = 16
    d.arc([ax0 - off, ay0 - off, ax1 + off, ay0 + aw + off], 180, 360, fill=ctx.c("gold"), width=3)
    d.line([(ax0 - off, ay0 + aw // 2), (ax0 - off, ay1 + off)], fill=ctx.c("gold"), width=3)
    d.line([(ax1 + off, ay0 + aw // 2), (ax1 + off, ay1 + off)], fill=ctx.c("gold"), width=3)
    ctx.canvas.paste(background_image(ctx, (aw, ay1 - ay0)), (ax0, ay0), mask)
    y = ay1 + 50
    y = text_box(ctx, t.get("headline"), "serif", (M, y, W - 2 * M, int(H * 0.1)), max_size=84, min_size=48,
                 color=ctx.c("ink"), align="center", line_h=1.04)
    if t.get("accent"):
        y = text_box(ctx, t["accent"], "serif_i", (M, y + 2, W - 2 * M, int(H * 0.075)), max_size=78, min_size=44,
                     color=ctx.gold_text, align="center")
    cta_y = ctx.content_bottom - 92
    if t.get("body") and cta_y - y - 40 > 40:
        y = text_box(ctx, t["body"], "sans", (M + 40, y + 20, W - 2 * M - 80, cta_y - y - 40), max_size=34,
                     min_size=26, color=ctx.c("muted"), align="center", line_h=1.25)
    cta_text(ctx, t.get("cta", ""), 0, cta_y, ctx.c("ink"), center=True)


def L_checklist(ctx: Ctx):
    t = ctx.comp.get("text", {})
    M, W, H = ctx.M, ctx.W, ctx.H
    ctx.canvas.paste(background_image(ctx, (W, H)), (0, 0))
    if is_photo(ctx):
        photo_wash(ctx, 0.12, 0.36, 140, 238)
    else:
        ctx.canvas.alpha_composite(Image.new("RGBA", (W, H), ctx.c("bg") + (120,)))
    draw_logo_and_wordmark(ctx)
    ink, gold = ctx.c("ink"), ctx.gold_text
    y = int(H * 0.21)
    if t.get("kicker"):
        y = text_box(ctx, t["kicker"], "sans_b", (M, y, W - 2 * M, 34), max_size=26, min_size=22, color=gold,
                     tracking=5, upper=True, max_lines=1) + 18
    y = text_box(ctx, t.get("headline"), "serif", (M, y, W - 2 * M, int(H * 0.15)), max_size=82, min_size=46,
                 color=ink, line_h=1.05) + 36
    points = [p for p in (t.get("points") or []) if p][:5]
    cta_y = ctx.content_bottom - int(H * 0.11)
    if points:
        row_h = min(118, (cta_y - 30 - y) // len(points))
        for i, p in enumerate(points):
            ry = y + i * row_h
            text_box(ctx, f"{i + 1:02d}", "serif", (M, ry, 90, row_h - 14), max_size=56, min_size=36, color=gold,
                     valign="middle", auto_contrast=False)
            text_box(ctx, p, "sans", (M + 110, ry, W - 2 * M - 110, row_h - 14), max_size=36, min_size=26,
                     color=ink, valign="middle", line_h=1.15)
            if i < len(points) - 1:
                ImageDraw.Draw(ctx.canvas).line([(M + 110, ry + row_h - 6), (W - M, ry + row_h - 6)],
                                                fill=ctx.c("gold") + (120,), width=1)
    cta_pill(ctx, t.get("cta", ""), M, cta_y)


def L_services(ctx: Ctx):
    t = ctx.comp.get("text", {})
    M, W, H = ctx.M, ctx.W, ctx.H
    ctx.canvas.paste(background_image(ctx, (W, H)), (0, 0))
    if is_photo(ctx):
        photo_wash(ctx, 0.12, 0.38, 140, 236)
    else:
        ctx.canvas.alpha_composite(Image.new("RGBA", (W, H), ctx.c("bg") + (95,)))
    draw_logo_and_wordmark(ctx)
    ink, gold = ctx.c("ink"), ctx.gold_text
    y = int(H * 0.215)
    y = text_box(ctx, t.get("headline"), "serif", (M, y, W - 2 * M, int(H * 0.1)), max_size=86, min_size=48,
                 color=ink, align="center", line_h=1.03)
    if t.get("accent"):
        y = text_box(ctx, t["accent"], "serif_i", (M, y, W - 2 * M, int(H * 0.08)), max_size=80, min_size=44,
                     color=gold, align="center")
    points = [p for p in (t.get("points") or []) if p][:6]
    cta_y = ctx.content_bottom - int(H * 0.11)
    if points:
        cols = 2
        rows = (len(points) + 1) // 2
        gx, gy0 = 26, y + 44
        tile_w = (W - 2 * M - gx) // cols
        tile_h = min(170, (cta_y - 40 - gy0 - (rows - 1) * gx) // rows)
        tile_size = min(fit_size(p, "sans_b", tile_w - 40, tile_h - 66, 34, 26) for p in points)
        for i, p in enumerate(points):
            r, cidx = divmod(i, cols)
            tx = M + cidx * (tile_w + gx)
            ty = gy0 + r * (tile_h + gx)
            layer = Image.new("RGBA", ctx.canvas.size, (0, 0, 0, 0))
            ImageDraw.Draw(layer).rounded_rectangle([tx, ty, tx + tile_w, ty + tile_h], radius=16,
                                                   fill=ctx.c("panel") + (225,))
            ctx.canvas.alpha_composite(layer)
            d = ImageDraw.Draw(ctx.canvas)
            d.rectangle([tx + tile_w // 2 - 40, ty, tx + tile_w // 2 + 40, ty + 5], fill=ctx.c("gold"))
            cx, cy = tx + tile_w // 2, ty + 34
            d.polygon([(cx, cy - 9), (cx + 9, cy), (cx, cy + 9), (cx - 9, cy)], fill=ctx.c("gold"))
            text_box(ctx, p, "sans_b", (tx + 20, ty + 52, tile_w - 40, tile_h - 66), max_size=tile_size, min_size=tile_size,
                     color=ink, align="center", valign="middle", line_h=1.12)
    elif t.get("body"):
        text_box(ctx, t["body"], "sans", (M, y + 40, W - 2 * M, cta_y - y - 80), max_size=36, min_size=27,
                 color=ctx.c("muted"), align="center", line_h=1.3)
    cta_pill(ctx, t.get("cta", ""), 0, cta_y, center=True)


def L_question(ctx: Ctx):
    t = ctx.comp.get("text", {})
    M, W, H = ctx.M, ctx.W, ctx.H
    split = int(W * 0.66)
    d = ImageDraw.Draw(ctx.canvas)
    d.rectangle([0, 0, W, H], fill=ctx.c("bg"))
    ctx.canvas.paste(background_image(ctx, (W - split, ctx.content_bottom)), (split, 0))
    d = ImageDraw.Draw(ctx.canvas)
    d.rectangle([split - 6, 0, split, ctx.content_bottom], fill=ctx.c("gold"))
    comp_logo = ctx.comp.setdefault("logo", {})
    comp_logo.setdefault("w", 0.11)
    draw_logo_and_wordmark(ctx)
    ink, gold = ctx.c("ink"), ctx.gold_text
    col_w = split - M - 50
    y = int(H * 0.2)
    d.text((M - 8, y - 40), "“", font=font("serif", 260), fill=gold)
    y += 150
    if t.get("kicker"):
        y = text_box(ctx, t["kicker"], "sans_b", (M, y, col_w, 34), max_size=26, min_size=22, color=gold,
                     tracking=5, upper=True, max_lines=1) + 18
    y = text_box(ctx, t.get("headline"), "serif", (M, y, col_w, int(H * 0.27)), max_size=84, min_size=46,
                 color=ink, line_h=1.06)
    if t.get("body"):
        y = text_box(ctx, t["body"], "sans", (M, y + 28, col_w, int(H * 0.14)), max_size=34, min_size=26,
                     color=ctx.c("muted"), line_h=1.3)
    cta_pill(ctx, t.get("cta", ""), M, ctx.content_bottom - int(H * 0.11), max_w=col_w)


LAYOUT_FUNCS = {
    "skyline": L_skyline, "editorial": L_editorial, "insight": L_insight, "neighbourhood": L_neighbourhood,
    "lifestyle": L_lifestyle, "checklist": L_checklist, "services": L_services, "question": L_question,
}


def render(comp: dict, settings: dict, size: tuple[int, int] | None = None) -> tuple[Image.Image, dict]:
    """Render a composition. Returns (RGB image, info with warnings)."""
    comp = copy.deepcopy(comp)
    if comp.get("layout") == "developer":
        from .developer import render_developer
        return render_developer(comp, settings, size)
    if size is None:
        size = config.EXPORT_SIZES.get(comp.get("format", "portrait"), config.EXPORT_SIZES["portrait"])
    ctx = Ctx(comp, settings, size)
    LAYOUT_FUNCS.get(comp.get("layout", "skyline"), L_skyline)(ctx)
    draw_qr(ctx)
    draw_illustrative_tag(ctx)
    draw_photo_credit(ctx)
    draw_footer(ctx)
    if ctx.min_px is not None and ctx.min_px < SMALL_TEXT_PX:
        ctx.warn("small_text", "Some text is quite small and may be hard to read on a phone. Consider shortening it.")
    return ctx.canvas.convert("RGB"), {"warnings": ctx.warnings, "min_text_px": ctx.min_px, "size": list(size)}


def preview_bytes(im: Image.Image, width: int = 540, quality: int = 82) -> bytes:
    import io
    h = int(im.height * width / im.width)
    buf = io.BytesIO()
    im.resize((width, h), Image.LANCZOS).save(buf, "JPEG", quality=quality)
    return buf.getvalue()
