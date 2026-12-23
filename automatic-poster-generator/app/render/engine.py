"""Deterministic poster renderer (Pillow).

A *composition* is a small JSON document describing one poster: layout, palette,
background, texts, logo placement, contact details and an optional permit QR.
The same function renders previews and the final 1080 x 1350 export, so what the
user sees is exactly what is downloaded.
"""
from __future__ import annotations

import contextvars
import copy
import re
import threading
from functools import lru_cache

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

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
    # swipe-post (carousel) slides
    "cover": "Swipe post: cover",
    "step": "Swipe post: step",
    "stat": "Swipe post: figure",
    "end": "Swipe post: last slide",
    # trust posts
    "testimonial": "Client testimonial",
    "review": "Google review",
    "team": "Meet the team",
    "deal": "Deal closed",
    # round 3
    "listing": "Property we have (photo)",
    "listing_photo": "Swipe post: property photo",
    "bigword": "Big word",
    "ask_expert": "Ask the expert",
    "market_notes": "Market Notes",
}
SLIDE_LAYOUTS = ("cover", "step", "stat", "end", "listing_photo")
TRUST_LAYOUTS = ("testimonial", "review", "team", "deal")
# layouts whose main text is not a scroll-stopping headline (no "keep it short" nudge)
NO_HEADLINE_NUDGE = {"step", "end", "testimonial", "review", "team", "stat", "listing_photo", "ask_expert"}

# "light" brand level: a small logo badge instead of the full logo and wordmark. It no longer
# hides anything: every poster and every slide has the same contact footer (see draw_footer).
FULL_FRAME_LAYOUTS = {"end", "listing", "developer"}
COMPACT_LOGO_LAYOUTS = {"listing", "listing_photo"}   # only a small logo badge

# The shared contact footer. Text size is in pixels at 1080 px wide: 40 px (chosen from the R1
# samples) is about 12 px on a phone showing the poster 328 px wide. Contacts always come from
# Settings (the company profile), never from a single post, and are never shrunk to make a layout fit.
FOOTER_TYPE_PX = 40

# Stamped on every approval. Posters approved with an older renderer (or with no stamp at all)
# were made before the shared contact footer and are treated as "needs a fresh check".
RENDER_VERSION = 2
BRANDED_RENDER_VERSION = 2
FOOTER_SAFE_W = 1012        # central width kept clear of the profile-grid crop
SLIDE_DOTS_H = 48           # room above the footer for the swipe-post progress dots
COVER_LAYOUTS = {"cover", "skyline", "editorial", "insight", "lifestyle", "neighbourhood", "question", "bigword",
                 "listing", "market_notes"}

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
        self.overlay = bool(comp.get("_overlay"))   # video mode: leave the full-bleed photo out
        self.under: Image.Image | None = None       # the photo that goes under the overlay (video mode)
        self.under_src: tuple | None = None
        self.canvas = Image.new("RGBA", size, hex_rgb(self.pal["bg"]) + (0 if self.overlay else 255,))
        self.draw = ImageDraw.Draw(self.canvas)
        self.warnings: list[dict] = []
        self.min_px: int | None = None
        self.light = comp.get("brand_level") == "light" and comp.get("layout") not in FULL_FRAME_LAYOUTS
        self.compact_logo = self.light or comp.get("layout") in COMPACT_LOGO_LAYOUTS
        # the footer is always drawn: old "show_footer": false and light-frame flags no longer hide it
        self.footer = footer_layout(settings, self.W)
        self.footer_h = self.footer["h"]
        self.content_bottom = self.H - self.footer_h
        if comp.get("_slide"):
            self.content_bottom -= SLIDE_DOTS_H   # swipe slides: progress dots sit just above the footer
        self.boxes: list[tuple[str, tuple[int, int, int, int]]] = []   # placed elements (for overlap checks)
        self.qrs: list[dict] = []
        self.footer_texts: list[str] = []
        self.drawn_texts: list[str] = []     # every text the layout drew (before shortening), for validation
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


# What a layout actually drew, recorded per thread while one poster is rendered (see _render_one).
_DRAWN = threading.local()


def _log_drawn(text) -> None:
    log = getattr(_DRAWN, "log", None)
    if log is not None and text:
        log.append(str(text))


if not getattr(ImageDraw.ImageDraw.text, "_gep_logged", False):
    _plain_text = ImageDraw.ImageDraw.text

    def _text_logged(self, xy, text, *a, **k):
        _log_drawn(text)
        return _plain_text(self, xy, text, *a, **k)
    _text_logged._gep_logged = True
    ImageDraw.ImageDraw.text = _text_logged


def draw_tracked(draw: ImageDraw.ImageDraw, xy, text, f, fill, tracking=0):
    _log_drawn(text)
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
    region = ctx.canvas.crop((x0, y0, x1, y1))
    if ctx.under is not None:
        region = Image.alpha_composite(ctx.under.crop((x0, y0, x1, y1)).convert("RGBA"), region)
    region = region.convert("RGB").resize((8, 8))
    px = list(getattr(region, "get_flattened_data", region.getdata)())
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
    ctx.drawn_texts.append(text)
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


# Milestone 1A: the picture for a {"kind": "trial"} background, set only while
# app.ai_trial.render_trial draws into the isolated trial folder. Anywhere else such a background
# is refused (drawn background plus a blocking "trial_background" warning).
TRIAL_IMAGE: contextvars.ContextVar = contextvars.ContextVar("TRIAL_IMAGE", default=None)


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
            return _maybe_under(ctx, im, size, focus)
        ctx.warn("missing_background", "The chosen photo could not be found, so a drawn background is used.")
    if bg.get("kind") == "trial":
        im = TRIAL_IMAGE.get()
        if im is not None:                 # only inside app.ai_trial.render_trial
            return _maybe_under(ctx, im, size, focus)
        ctx.warn("trial_background", "A trial picture can never be used in a real post, so a drawn background is used.")
    if bg.get("kind") == "asset" and bg.get("asset_id"):
        im = storage.load_asset_image(bg["asset_id"])
        if im is not None:
            if bg.get("enhance"):
                im = _enhanced_asset(bg["asset_id"], im)
            return _maybe_under(ctx, im, size, focus)
        ctx.warn("missing_background", "The chosen picture could not be found, so a drawn background is used.")
    gen = bg.get("gen") or "skyline_dusk"
    seed = int(bg.get("seed") or 1)
    # Generate at canvas size for crispness, then crop to the requested box.
    base = backgrounds.generate(gen, ctx.comp.get("palette") or "navy_gold", seed, (ctx.W, ctx.H))
    return cover(base, size, focus)


_ENHANCED: dict[str, Image.Image] = {}


def _enhanced_asset(asset_id: str, im: Image.Image) -> Image.Image:
    if asset_id not in _ENHANCED:
        if len(_ENHANCED) > 6:
            _ENHANCED.pop(next(iter(_ENHANCED)))
        _ENHANCED[asset_id] = enhance_photo(im)
    return _ENHANCED[asset_id]


def enhance_photo(im: Image.Image) -> Image.Image:
    """Gentle automatic correction for phone photos of homes: levels, a little colour,
    warmth and sharpness. Nothing is added or removed from the picture."""
    rgb = ImageOps.exif_transpose(im).convert("RGB")
    rgb = ImageOps.autocontrast(rgb, cutoff=0.6, preserve_tone=True) if _AUTOCONTRAST_TONE else \
        ImageOps.autocontrast(rgb, cutoff=0.6)
    rgb = ImageEnhance.Color(rgb).enhance(1.07)
    r, g, b = rgb.split()
    r = r.point(lambda v: min(255, int(v * 1.02 + 2)))     # a touch warmer
    b = b.point(lambda v: int(v * 0.98))
    return ImageEnhance.Sharpness(Image.merge("RGB", (r, g, b))).enhance(1.15)


try:
    ImageOps.autocontrast(Image.new("RGB", (2, 2)), preserve_tone=True)
    _AUTOCONTRAST_TONE = True
except TypeError:   # older Pillow
    _AUTOCONTRAST_TONE = False


def _maybe_under(ctx: Ctx, im: Image.Image, size, focus) -> Image.Image:
    """Normally the cropped photo. In video mode a full-canvas photo is left out
    (transparent) so the video can move it slowly behind the words."""
    out = cover(im, size, focus)
    if ctx.overlay and tuple(int(v) for v in size) == (ctx.W, ctx.H) and ctx.under is None:
        ctx.under = out
        ctx.under_src = (im, focus)
        return Image.new("RGBA", (ctx.W, ctx.H), (0, 0, 0, 0))
    return out


def _background_asset(ctx: Ctx) -> dict:
    bg = ctx.comp.get("background") or {}
    if bg.get("kind") != "asset" or not bg.get("asset_id"):
        return {}
    from .. import db
    return db.one("SELECT kind, meta FROM assets WHERE id=?", (bg["asset_id"],)) or {}


def _background_kind(ctx: Ctx) -> str | None:
    return _background_asset(ctx).get("kind")


def background_is_ai(ctx: Ctx) -> bool:
    return _background_kind(ctx) in ("ai", "scene")


def draw_stand_in(ctx: Ctx) -> None:
    """Offline demonstration artwork says so across the picture (and can never be approved)."""
    a = _background_asset(ctx)
    if a.get("kind") not in ("deco_art", "scene") or (a.get("meta") or {}).get("stand_in") is False:
        return
    y = ctx.H // 2
    ImageDraw.Draw(ctx.canvas).rectangle([0, y - 40, ctx.W, y + 40], fill=(176, 22, 22))
    text_box(ctx, "STAND-IN ARTWORK — NOT FOR POSTING", "sans_k", (20, y - 34, ctx.W - 40, 68), max_size=48, min_size=30, color=(255, 255, 255),
             align="center", valign="middle", max_lines=1, auto_contrast=False)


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
    if bg.get("kind") == "trial":
        return TRIAL_IMAGE.get() is not None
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
    if ctx.compact_logo:
        lw = min(lw, 0.095)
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
    if ctx.compact_logo:
        _compact_wordmark(ctx, x, y, w, lh, on_photo)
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


def _compact_wordmark(ctx: Ctx, x: int, y: int, w: int, lh: int, on_photo: bool) -> None:
    """Light frame: the company name on one quiet line next to the logo badge."""
    s = ctx.settings
    name = " ".join(p for p in (s.get("wordmark_1", "GOLDEN ERA"), "PROPERTIES") if p)
    color = (255, 255, 255) if on_photo else ctx.c("ink")
    f = font("sans_b", 28)
    tw = _width(name, f, 6)
    left = x + w / 2 < ctx.W / 2
    bx = x + w + 26 if left else x - 26 - tw
    by = y + (lh - 30) // 2
    ensure_contrast(ctx, (bx, by, bx + tw, by + 34), color, False)
    draw_tracked(ImageDraw.Draw(ctx.canvas), (bx, by), name, f, color, 6)
    ctx.track_size(28)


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


def footer_contacts(settings: dict) -> dict:
    """The company contacts for the footer, from Settings only (the trusted company profile)."""
    return {k: str(settings.get(k) or "").strip() for k in ("phone", "email", "website", "orn")}


# "phone_first" and "phone_email_row" are comparison designs only, never the default.
FOOTER_STYLES = ("uniform", "phone_first", "phone_email_row")
FOOTER_STYLE = "uniform"
FOOTER_PHONE_PX = 51       # phone_first only: bold phone digits on their own row
FOOTER_SECOND_PX = 38      # phone_first only: email, website and ORN
# phone_email_row: row 1 = bold 51 px phone | thin gold divider | 38 px email (no icons);
# row 2 = 38 px website and the optional ORN, centred. Never shrunk: if it cannot fit, it says so.
FOOTER_ROW_GAP = 46
FOOTER_ROW_LINE = 1.38


def _gap(it: dict) -> float:
    return it.get("gap", it["px"] * 1.9)


def _item_w(it: dict, icons: bool) -> float:
    return _width(it["text"], font(it["font"], it["px"])) + (it["px"] * 1.55 if icons and it["icon"] else 0)


def _footer_rows(items: list[dict], icons: bool, max_w: float, breaks: set[int] = frozenset()) -> tuple[list[list[dict]], bool]:
    rows: list[list[dict]] = []
    cur, cur_w = [], 0.0
    for n, it in enumerate(items):
        iw = _item_w(it, icons)
        gap = _gap(it)
        if cur and (n in breaks or cur_w + gap + iw > max_w):
            rows.append(cur)
            cur, cur_w = [], 0.0
        cur_w = cur_w + (gap if cur else 0) + iw
        cur.append(it)
    if cur:
        rows.append(cur)
    fits = all(sum(_item_w(it, icons) for it in r) + sum(_gap(it) for it in r[1:]) <= max_w for r in rows)
    return rows, fits


def footer_layout(settings: dict, W: int = 1080, type_px: int | None = None, style: str | None = None) -> dict:
    """How the shared footer is laid out: the rows of contact items, the text sizes and the
    band height. Rows are packed in order (phone, email / website, ORN). Small icons are used
    only when they fit without making an extra row. Text is never made smaller than chosen:
    if something cannot fit, it is drawn smaller only so nothing is cut off, and the layout
    reports fits=False (shown as the footer_too_long warning, which blocks approval)."""
    c = footer_contacts(settings)
    style = style or FOOTER_STYLE
    scale = W / 1080
    base = max(12, round((type_px or FOOTER_TYPE_PX) * scale))
    max_w = min(W - 2 * int(W * 0.03), FOOTER_SAFE_W * scale)
    if style == "phone_first":
        p1, p2 = max(12, round(FOOTER_PHONE_PX * scale)), max(12, round(FOOTER_SECOND_PX * scale))
        spec = [(_icon_phone, c["phone"], "sans_b", p1), (_icon_mail, c["email"], "sans", p2),
                (_icon_globe, c["website"], "sans", p2)]
    elif style == "phone_email_row":
        p1, p2 = max(12, round(FOOTER_PHONE_PX * scale)), max(12, round(FOOTER_SECOND_PX * scale))
        spec = [(None, c["phone"], "sans_b", p1), (None, c["email"], "sans", p2), (_icon_globe, c["website"], "sans", p2)]
    else:
        spec = [(_icon_phone, c["phone"], "sans", base), (_icon_mail, c["email"], "sans", base),
                (_icon_globe, c["website"], "sans", base)]
    items = [{"icon": i, "text": t, "font": f, "px": px, "want": px} for i, t, f, px in spec if t]
    if c["orn"]:
        px = items[-1]["px"] if items else base
        items.append({"icon": None, "text": f"RERA ORN {c['orn']}", "font": "sans", "px": px, "want": px})
    breaks = {1} if style == "phone_first" and items and items[0]["font"] == "sans_b" else set()
    if style == "phone_email_row":
        if c["phone"] and c["email"]:
            items[1]["gap"] = round(FOOTER_ROW_GAP * scale)
        site = next((n for n, it in enumerate(items) if it["text"] == c["website"] and c["website"]), None)
        if site:
            breaks = {site}
    rows, fits = _footer_rows(items, True, max_w, breaks)
    icons = True
    plain, plain_fits = _footer_rows(items, False, max_w, breaks)
    if len(plain) < len(rows) or (plain_fits and not fits):
        rows, fits, icons = plain, plain_fits, False
    if style == "phone_email_row" and (not fits or len(rows) > 2 or (c["phone"] and c["email"] and len(rows[0]) != 2)):
        layout_fits = False                                  # comparison design: report, never shrink
    else:
        layout_fits = None
    while layout_fits is None and not fits and min(it["px"] for it in items) > 16:   # only so nothing is cut off (reported)
        for it in items:
            it["px"] -= 1
        rows, fits = _footer_rows(items, icons, max_w, breaks)
    pad = round(base * 0.5)
    rule = max(4, round(5 * scale))
    line_f = FOOTER_ROW_LINE if style == "phone_email_row" else 1.42
    line_hs = [round(max(it["px"] for it in r) * line_f) for r in rows] or [round(base * 1.42)]
    return {"size": base, "draw_size": min((it["px"] for it in items), default=base), "style": style,
            "rows": [[it["text"] for it in r] for r in rows], "_rows": rows, "icons": icons,
            "line_hs": line_hs, "pad": pad, "rule": rule, "h": rule + 2 * pad + sum(line_hs),
            "fits": all(it["px"] == it["want"] for it in items) if layout_fits is None else layout_fits,
            "missing": [k for k in ("phone", "email", "website") if not c[k]], "max_w": max_w,
            "px": {it["text"]: it["px"] for it in items}}


def draw_footer(ctx: Ctx) -> None:
    """The one shared contact footer: brand-coloured band, gold rule, phone, email, website
    (and the RERA ORN when set). Drawn on every poster and every slide."""
    lay = ctx.footer
    y0 = ctx.H - ctx.footer_h
    d = ImageDraw.Draw(ctx.canvas)
    d.rectangle([0, y0, ctx.W, ctx.H], fill=ctx.c("footer"))
    d.rectangle([0, y0, ctx.W, y0 + lay["rule"]], fill=ctx.c("gold"))
    col = ctx.c("footer_ink")
    gold = ctx.c("gold_light")
    y = y0 + lay["rule"] + lay["pad"]
    for items, line_h in zip(lay["_rows"], lay["line_hs"]):
        widths = [_item_w(it, lay["icons"]) for it in items]
        gaps = [_gap(it) for it in items[1:]]
        x = (ctx.W - (sum(widths) + sum(gaps))) / 2
        cy = y + line_h / 2
        for k, (it, iw) in enumerate(zip(items, widths)):
            size = it["px"]
            f = font(it["font"], size)
            ctx.track_size(size)
            asc, desc = f.getmetrics()
            tx = x
            if lay["icons"] and it["icon"] is not None:
                it["icon"](d, x + size * 0.55, cy, size * 0.55, gold)
                tx = x + size * 1.55
            d.text((tx, cy - (asc + desc) / 2 + size * 0.06), it["text"], font=f, fill=col)
            ctx.footer_texts.append(it["text"])
            x += iw
            if k < len(items) - 1:
                g = gaps[k]
                d.line([(x + g / 2, cy - size * 0.5), (x + g / 2, cy + size * 0.5)], fill=gold, width=2)
                x += g
        y += line_h
    if lay["missing"]:
        ctx.warn("footer_incomplete", "The company " + ", ".join(lay["missing"]) + " is missing in Settings → "
                 "Company, so the poster's contact footer is incomplete.")
    if not lay["fits"]:
        ctx.warn("footer_too_long", "A company contact in Settings is too long to fit the footer at the normal "
                 "size. Please shorten it in Settings → Company.")


def draw_qr(ctx: Ctx) -> None:
    qr = ctx.comp.get("qr") or {}
    if not qr.get("asset_id"):
        if qr.get("ref"):
            text_box(ctx, qr["ref"], "sans_b", (ctx.M, ctx.content_bottom - 52, ctx.W - 2 * ctx.M, 40),
                     max_size=26, min_size=20, color=ctx.c("ink"), align="right")
        return
    try:
        im = storage.load_asset_image(qr["asset_id"])
    except Exception:              # the file is there but is not a readable picture
        im = None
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
    ctx.boxes.append(("qr:permit", (x, y, x + cw, y + ch)))
    if ref:
        keep = ctx.min_px   # the permit number is a reference for scanning, not reading text: not counted as small text
        text_box(ctx, ref, "sans_b", (x + 6, y + pad + qim.height + 6, cw - 12, ref_h - 4),
                 max_size=22, min_size=14, color=(20, 20, 20), align="center", auto_contrast=False)
        ctx.min_px = keep
    if side < 150:
        ctx.warn("qr_small", "The permit QR code may be too small to scan. Make it larger.")


def draw_illustrative_tag(ctx: Ctx) -> None:
    scene = _background_kind(ctx) == "scene"          # an accepted made-up scene always says so; no setting hides it
    if not scene and (not ctx.comp.get("illustrative_tag", True) or not background_is_ai(ctx)):
        return
    if scene:                                          # on its own dark label beside the logo, where no design puts words
        x = ctx.M if float((ctx.comp.get("logo") or {}).get("x") or 0) > 0.5 else ctx.W - ctx.M - 290
        ImageDraw.Draw(ctx.canvas).rounded_rectangle([x, 44, x + 290, 96], radius=10, fill=(20, 20, 20))
        text_box(ctx, "Illustrative image", "sans_b", (x + 10, 48, 270, 44), max_size=28, min_size=26, color=(255, 255, 255), align="center",
                 valign="middle", max_lines=1, auto_contrast=False)
        ctx.boxes.append(("tag", (x, 44, x + 290, 96)))
        return
    text_box(ctx, "Illustrative image", "sans_i", (ctx.M, ctx.content_bottom - 44, 360, 32),
             max_size=22, min_size=20, color=(255, 255, 255))
    ctx.boxes.append(("tag", (ctx.M, ctx.content_bottom - 44, ctx.M + 360, ctx.content_bottom - 12)))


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
    ctx.boxes.append(("credit", (x, y, x + strip.width, y + strip.height)))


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
    points = list_points(ctx, t, "neighbourhood")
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
    # the arch shrinks (same shape) by the room the contact footer needs, so the words keep theirs
    shift = max(0, (H - 64) - ctx.content_bottom)
    f = max(0.6, (H * 0.34 - shift) / (H * 0.34))
    arch_h = int(H * 0.34 * f)
    aw = min(int(W * 0.72 * f), 2 * (arch_h - 40))   # the round top must fit inside the arch (square format)
    ax0 = (W - aw) // 2
    ax1 = ax0 + aw
    ay0 = int(H * 0.2)
    ay1 = ay0 + arch_h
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
    points = list_points(ctx, t, "checklist")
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
    points = list_points(ctx, t, "services")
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


# ------------------------------------------------------- WhatsApp QR and stars

def whatsapp_digits(raw) -> str:
    """The number as wa.me expects it: digits only, international, no leading 00 or +."""
    digits = re.sub(r"\D", "", str(raw or ""))
    return digits[2:] if digits.startswith("00") else digits


def whatsapp_valid(digits: str) -> bool:
    return 8 <= len(digits) <= 15 and not digits.startswith("0")


def whatsapp_status(settings: dict) -> str:
    """'absent', 'invalid', 'unconfirmed' or 'confirmed'. Only the company WhatsApp number in
    Settings counts (never the public phone or an old per-post value), and only once the family
    has confirmed that exact number. The confirmation is stored as the number's digits, so a
    different number, or the same number entered again after a change, is not confirmed."""
    raw = str(settings.get("whatsapp") or "").strip()
    if not raw:
        return "absent"
    digits = whatsapp_digits(raw)
    if not whatsapp_valid(digits):
        return "invalid"
    return "confirmed" if str(settings.get("whatsapp_confirmed") or "") == digits else "unconfirmed"


def whatsapp_number(settings: dict, comp: dict | None = None) -> str:
    # `comp` is kept for compatibility: a per-post composition.contact.whatsapp is ignored, so a
    # lead can never be sent to a stale or different number.
    return whatsapp_digits(settings.get("whatsapp")) if whatsapp_status(settings) == "confirmed" else ""


def whatsapp_url(settings: dict, comp: dict | None = None) -> str:
    n = whatsapp_number(settings, comp)
    return f"https://wa.me/{n}" if n else ""


@lru_cache(maxsize=32)
def qr_image(data: str, px: int) -> Image.Image:
    """Crisp QR code (whole pixels per module) no larger than px."""
    import qrcode
    q = qrcode.QRCode(border=0, error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=1)
    q.add_data(data)
    q.make(fit=True)
    im = q.make_image(fill_color="black", back_color="white").convert("RGB")
    k = max(1, px // im.width)
    return im.resize((im.width * k, im.height * k), Image.NEAREST)


@lru_cache(maxsize=32)
def qr_module_count(data: str) -> int:
    import qrcode
    q = qrcode.QRCode(border=0, error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=1)
    q.add_data(data)
    q.make(fit=True)
    return q.modules_count


def qr_card(ctx: Ctx, data: str, x: int, y: int, side: int, label: str = "", *, center: bool = False,
            kind: str = "qr:whatsapp") -> tuple[int, int]:
    """White card with a QR code and a short label. Returns (width, height)."""
    q = qr_image(data, side)
    pad = max(14, side // 12)
    label_h = 44 if label else 0
    f = font("sans_b", 24)
    lw = _width(label, f) + 2 * pad if label else 0
    cw = int(max(q.width + 2 * pad, lw))
    ch = q.height + 2 * pad + label_h
    if center:
        x = (ctx.W - cw) // 2
    shadow = Image.new("RGBA", ctx.canvas.size, (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle([x + 3, y + 6, x + cw + 3, y + ch + 6], radius=16, fill=(0, 0, 0, 90))
    ctx.canvas.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(8)))
    d = ImageDraw.Draw(ctx.canvas)
    d.rounded_rectangle([x, y, x + cw, y + ch], radius=16, fill=(255, 255, 255))
    qx, qy = x + (cw - q.width) // 2, y + pad
    ctx.canvas.paste(q, (qx, qy))
    ctx.boxes.append((kind, (x, y, x + cw, y + ch)))
    ctx.qrs.append({"kind": kind, "x": qx, "y": qy, "k": q.width // qr_module_count(data), "data": data})
    if label:
        tw = _width(label, f)
        d.text((x + (cw - tw) / 2, y + pad + q.height + 8), label, font=f, fill=(20, 20, 20))
    if q.width < 120:
        ctx.warn("qr_small", "A QR code may be too small to scan. Make it larger.")
    return cw, ch


def draw_whatsapp_corner(ctx: Ctx) -> None:
    """Optional 'Chat on WhatsApp' QR in the top-right corner of single posters."""
    if ctx.comp.get("_slide") or ctx.comp.get("layout") in ("end", "review"):
        return
    if not ctx.comp.get("whatsapp_qr", ctx.settings.get("show_whatsapp_qr", False)):
        return
    url = whatsapp_url(ctx.settings, ctx.comp)
    if not url:
        ctx.warn("whatsapp_missing", "Add and confirm the WhatsApp number in Settings to show the WhatsApp QR code.")
        return
    side = 156
    qr_card(ctx, url, ctx.W - ctx.M - side - 28, int(ctx.H * 0.03), side, "Chat on WhatsApp")


def _star(d: ImageDraw.ImageDraw, cx: float, cy: float, r: float, fill, outline=None) -> None:
    import math
    pts = []
    for k in range(10):
        ang = -math.pi / 2 + k * math.pi / 5
        rr = r if k % 2 == 0 else r * 0.45
        pts.append((cx + rr * math.cos(ang), cy + rr * math.sin(ang)))
    d.polygon(pts, fill=fill, outline=outline)


def draw_stars(ctx: Ctx, rating: float, cy: int, r: int = 22) -> None:
    n = max(0, min(5, int(round(float(rating)))))
    gap = r * 2.5
    x0 = ctx.W / 2 - gap * 2
    d = ImageDraw.Draw(ctx.canvas)
    for k in range(5):
        _star(d, x0 + k * gap, cy, r, ctx.c("gold_light") if k < n else None, outline=ctx.c("gold"))


# ---------------------------------------------------------- swipe-post slides

def draw_slide_marks(ctx: Ctx) -> None:
    sl = ctx.comp.get("_slide")
    if not sl:
        return
    i, n = int(sl[0]), int(sl[1])
    text = f"{i + 1} / {n}"
    f = font("sans_b", 26)
    tw = _width(text, f, 2)
    pw, ph = int(tw + 44), 50
    x, y = ctx.W - ctx.M - pw, int(ctx.H * 0.04)
    layer = Image.new("RGBA", ctx.canvas.size, (0, 0, 0, 0))
    ImageDraw.Draw(layer).rounded_rectangle([x, y, x + pw, y + ph], radius=ph // 2, fill=(0, 0, 0, 120),
                                            outline=ctx.c("gold") + (255,), width=2)
    ctx.canvas.alpha_composite(layer)
    asc, desc = f.getmetrics()
    draw_tracked(ImageDraw.Draw(ctx.canvas), (x + 22, y + (ph - asc - desc) / 2 + 1), text, f, (255, 255, 255), 2)
    ctx.track_size(26)
    # progress dots just above the shared footer
    d = ImageDraw.Draw(ctx.canvas)
    gap, r = 30, 7
    x0 = ctx.W / 2 - gap * (n - 1) / 2
    cy = ctx.H - ctx.footer_h - SLIDE_DOTS_H // 2
    ctx.boxes.append(("dots", (int(x0 - r), int(cy - r), int(x0 + gap * (n - 1) + r), int(cy + r))))
    for k in range(n):
        cx = x0 + k * gap
        if k == i:
            d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=ctx.c("gold"))
        else:
            d.ellipse([cx - r + 2, cy - r + 2, cx + r - 2, cy + r - 2], outline=ctx.c("gold"), width=2)


def L_cover(ctx: Ctx):
    """First slide: real photo, big hook, gold 'swipe' cue."""
    t = ctx.comp.get("text", {})
    M, W, H = ctx.M, ctx.W, ctx.H
    ctx.canvas.paste(background_image(ctx, (W, H)), (0, 0))
    tint = ctx.c("bg")
    if is_photo(ctx):
        ctx.canvas.alpha_composite(eased_fade((W, H), [(0.0, 200), (0.2, 70), (0.34, 12), (0.5, 140), (0.66, 228),
                                                        (1.0, 240)], tint))
    else:
        ctx.canvas.alpha_composite(vertical_fade((W, H), 70, 235, tint))
    draw_logo_and_wordmark(ctx, on_photo=True)
    white, gold = (255, 255, 255), ctx.c("gold_light")
    cue_y = ctx.content_bottom - 96
    y = int(H * 0.46)
    if t.get("kicker"):
        d = ImageDraw.Draw(ctx.canvas)
        d.line([(M, y + 15), (M + 70, y + 15)], fill=ctx.c("gold"), width=4)
        y = text_box(ctx, t["kicker"], "sans_b", (M + 90, y, W - 2 * M - 90, 34), max_size=28, min_size=22,
                     color=gold, tracking=6, upper=True, max_lines=1) + 22
    y = text_box(ctx, t.get("headline"), "serif", (M, y, W - 2 * M, int(H * 0.21)), max_size=126, min_size=62,
                 color=white, line_h=1.0, max_lines=3)
    if t.get("accent"):
        y = text_box(ctx, t["accent"], "serif_i", (M, y + 4, W - 2 * M, int(H * 0.08)), max_size=96, min_size=50,
                     color=gold, line_h=1.0, max_lines=1)
    if t.get("body") and cue_y - y - 40 > 50:
        text_box(ctx, t["body"], "sans", (M, y + 24, int(W * 0.8), cue_y - y - 40), max_size=36, min_size=28,
                 color=(240, 236, 228), line_h=1.25, max_lines=2)
    # swipe cue
    cue = (t.get("swipe") or "Swipe").upper()
    f = font("sans_k", 30)
    tw = _width(cue, f, 6)
    d = ImageDraw.Draw(ctx.canvas)
    ax1 = W - M
    ax0 = ax1 - 64
    tx = ax0 - 22 - tw
    cy = cue_y + 26
    d.line([(M, cy), (tx - 30, cy)], fill=ctx.c("gold") + (255,), width=2)
    draw_tracked(d, (tx, cy - 19), cue, f, gold, 6)
    d.line([(ax0, cy), (ax1, cy)], fill=gold, width=4)
    d.line([(ax1 - 18, cy - 14), (ax1, cy), (ax1 - 18, cy + 14)], fill=gold, width=4, joint="curve")
    ctx.track_size(30)


def L_step(ctx: Ctx):
    """Inner slide: one idea, big gold number."""
    t = ctx.comp.get("text", {})
    M, W, H = ctx.M, ctx.W, ctx.H
    ctx.canvas.paste(background_image(ctx, (W, H)), (0, 0))
    if is_photo(ctx):
        photo_wash(ctx, 0.1, 0.34, 150, 242)
    else:
        ctx.canvas.alpha_composite(Image.new("RGBA", (W, H), ctx.c("bg") + (170,)))
    draw_logo_and_wordmark(ctx)
    ink, gold = ctx.c("ink"), ctx.gold_text
    i = int((ctx.comp.get("_slide") or [1, 0])[0])
    num = str(t.get("number") or f"{max(1, i):02d}")
    y = int(H * 0.19)
    y = text_box(ctx, num, "serif", (M - 6, y, W - 2 * M, 220), max_size=220, min_size=120, color=gold, line_h=0.9,
                 max_lines=1, auto_contrast=False) + 26
    d = ImageDraw.Draw(ctx.canvas)
    d.line([(M, y), (M + 150, y)], fill=ctx.c("gold"), width=4)
    y += 40
    if t.get("kicker"):
        y = text_box(ctx, t["kicker"], "sans_b", (M, y, W - 2 * M, 34), max_size=26, min_size=22, color=gold,
                     tracking=5, upper=True, max_lines=1) + 18
    y = text_box(ctx, t.get("headline"), "serif", (M, y, W - 2 * M, int(H * 0.18)), max_size=86, min_size=48,
                 color=ink, line_h=1.05, max_lines=3) + 30
    bottom = ctx.content_bottom - 30
    points = list_points(ctx, t, "step")
    if t.get("body") and bottom - y > 60:
        y = text_box(ctx, t["body"], "sans", (M, y, W - 2 * M, min(bottom - y, int(H * 0.2))), max_size=40,
                     min_size=28, color=ctx.c("muted"), line_h=1.32) + 26
    if points and bottom - y > 60:
        row_h = min(96, (bottom - y) // len(points))
        for k, p in enumerate(points):
            ry = y + k * row_h
            d = ImageDraw.Draw(ctx.canvas)
            cx, cy = M + 12, ry + row_h // 2 - 4
            d.polygon([(cx, cy - 10), (cx + 10, cy), (cx, cy + 10), (cx - 10, cy)], fill=ctx.c("gold"))
            text_box(ctx, p, "sans", (M + 44, ry, W - 2 * M - 44, row_h - 10), max_size=36, min_size=26, color=ink,
                     valign="middle", line_h=1.15)


def L_end(ctx: Ctx):
    """Last slide: what to do next, WhatsApp QR, contacts in the footer."""
    t = ctx.comp.get("text", {})
    M, W, H = ctx.M, ctx.W, ctx.H
    ctx.canvas.paste(background_image(ctx, (W, H)), (0, 0))
    if is_photo(ctx):
        photo_wash(ctx, 0.0, 0.24, 178, 242)
    else:
        ctx.canvas.alpha_composite(Image.new("RGBA", (W, H), ctx.c("bg") + (185,)))
    draw_logo_and_wordmark(ctx)
    ink, gold = ctx.c("ink"), ctx.gold_text
    y = int(H * 0.2)
    y = text_box(ctx, t.get("headline") or "Questions?", "serif", (M, y, W - 2 * M, int(H * 0.1)), max_size=96,
                 min_size=52, color=ink, align="center", line_h=1.02, max_lines=2)
    accent = t.get("accent", "Message us")
    if accent:
        y = text_box(ctx, accent, "serif_i", (M, y + 2, W - 2 * M, int(H * 0.08)),
                     max_size=86, min_size=46, color=gold, align="center", max_lines=1)
    if t.get("body"):
        y = text_box(ctx, t["body"], "sans", (M + 30, y + 22, W - 2 * M - 60, int(H * 0.1)), max_size=36,
                     min_size=27, color=ctx.c("muted"), align="center", line_h=1.28, max_lines=3)
    cta_y = ctx.content_bottom - int(H * 0.105)
    url = whatsapp_url(ctx.settings, ctx.comp)
    room = cta_y - 40 - (y + 34)
    if url and t.get("show_qr", True) and room > 200:
        side = min(250, room - 70)
        qr_card(ctx, url, 0, y + 34, side, "Scan to chat on WhatsApp", center=True)
    cta_pill(ctx, t.get("cta", ""), 0, cta_y, center=True)


# ----------------------------------------------------------------- trust posts

def L_testimonial(ctx: Ctx, review: bool = False):
    t = ctx.comp.get("text", {})
    M, W, H = ctx.M, ctx.W, ctx.H
    if is_photo(ctx):
        ctx.canvas.paste(background_image(ctx, (W, H)), (0, 0))
        photo_wash(ctx, 0.0, 0.22, 190, 246)
    else:
        ctx.canvas.paste(backgrounds.vgradient((W, H), [ctx.c("bg2"), ctx.c("bg"), ctx.c("bg")]), (0, 0))
    draw_logo_and_wordmark(ctx)
    ink, gold = ctx.c("ink"), ctx.gold_text
    y = int(H * 0.2)
    kicker = t.get("kicker") or ("Google review" if review else "What our clients say")
    y = text_box(ctx, kicker, "sans_b", (M, y, W - 2 * M, 34), max_size=27, min_size=22, color=gold, tracking=6,
                 upper=True, align="center", max_lines=1) + 26
    rating = t.get("rating")
    if rating and (review or t.get("rating_source") == "google"):
        draw_stars(ctx, float(rating), y + 22)
        y += 70
    d = ImageDraw.Draw(ctx.canvas)
    qf = font("serif", 200)
    qw = _width("“", qf)
    d.text(((W - qw) / 2, y - 30), "“", font=qf, fill=ctx.c("gold"))
    y += 120
    cta_y = ctx.content_bottom - int(H * 0.105)
    quote = t.get("quote") or t.get("headline") or ""
    qh = max(120, min(int(H * 0.3), cta_y - y - 220))
    y = text_box(ctx, quote, "serif_i", (M + 30, y, W - 2 * M - 60, qh), max_size=66, min_size=34, color=ink,
                 align="center", line_h=1.2) + 34
    d = ImageDraw.Draw(ctx.canvas)
    d.line([(W / 2 - 50, y), (W / 2 + 50, y)], fill=ctx.c("gold"), width=3)
    y += 26
    if t.get("name"):
        y = text_box(ctx, t["name"], "sans_b", (M, y, W - 2 * M, 44), max_size=36, min_size=28, color=ink,
                     align="center", tracking=3, upper=True, max_lines=1) + 8
    if t.get("context"):
        text_box(ctx, t["context"], "sans", (M, y, W - 2 * M, 80), max_size=31, min_size=26, color=ctx.c("muted"),
                 align="center", max_lines=2)
    link = ctx.settings.get("google_review_url") if review else ""
    if link:
        side = 150
        cw = side + 2 * 14
        qr_card(ctx, link, W - M - cw - 10, cta_y - 120, side, "Our reviews", kind="qr:reviews")
        cta_pill(ctx, t.get("cta", ""), M, cta_y, max_w=W - 2 * M - cw - 50)
    else:
        cta_pill(ctx, t.get("cta", ""), 0, cta_y, center=True)


def L_review(ctx: Ctx):
    L_testimonial(ctx, review=True)


def _portrait(ctx: Ctx) -> Image.Image | None:
    pr = ctx.comp.get("portrait") or {}
    if pr.get("photo_id"):
        from ..content import photos
        return photos.load(pr["photo_id"])
    if pr.get("asset_id"):
        return storage.load_asset_image(pr["asset_id"])
    return None


def L_team(ctx: Ctx):
    t = ctx.comp.get("text", {})
    M, W, H = ctx.M, ctx.W, ctx.H
    ctx.canvas.paste(backgrounds.vgradient((W, H), [ctx.c("bg2"), ctx.c("bg"), ctx.c("bg")]), (0, 0))
    draw_logo_and_wordmark(ctx)
    ink, gold = ctx.c("ink"), ctx.gold_text
    y = int(H * 0.19)
    y = text_box(ctx, t.get("kicker") or "Meet the team", "sans_b", (M, y, W - 2 * M, 34), max_size=27, min_size=22,
                 color=gold, tracking=6, upper=True, align="center", max_lines=1) + 82
    dia = int(W * 0.32)
    cx0 = (W - dia) // 2
    d = ImageDraw.Draw(ctx.canvas)
    for k, ring in enumerate((dia // 2 + 26, dia // 2 + 52)):
        c = W // 2, y + dia // 2
        d.ellipse([c[0] - ring, c[1] - ring, c[0] + ring, c[1] + ring], outline=ctx.c("gold") + (255,),
                  width=2 if k else 5)
    im = _portrait(ctx)
    mask = Image.new("L", (dia, dia), 0)
    ImageDraw.Draw(mask).ellipse([0, 0, dia - 1, dia - 1], fill=255)
    if im is not None:
        ctx.canvas.paste(cover(im, (dia, dia), tuple((ctx.comp.get("portrait") or {}).get("focus") or (0.5, 0.3))),
                         (cx0, y), mask)
    else:
        disc = Image.new("RGB", (dia, dia), ctx.c("panel"))
        ctx.canvas.paste(disc, (cx0, y), mask)
        initials = "".join(w[0] for w in (t.get("name") or "?").split()[:2]).upper()
        text_box(ctx, initials, "serif", (cx0, y, dia, dia), max_size=150, min_size=60, color=gold, align="center",
                 valign="middle", auto_contrast=False)
        ctx.warn("team_photo", "No photo chosen for this person yet: initials are shown instead.")
    y += dia + 70
    y = text_box(ctx, t.get("name") or t.get("headline") or "", "serif", (M, y, W - 2 * M, 96), max_size=82,
                 min_size=46, color=ink, align="center", max_lines=1) + 10
    if t.get("role"):
        y = text_box(ctx, t["role"], "sans_b", (M, y, W - 2 * M, 40), max_size=30, min_size=24, color=gold,
                     tracking=5, upper=True, align="center", max_lines=1) + 20
    if t.get("languages"):
        y = text_box(ctx, "Speaks: " + t["languages"], "sans", (M, y, W - 2 * M, 46), max_size=34, min_size=26,
                     color=ink, align="center", max_lines=1) + 8
    if t.get("brn"):
        y = text_box(ctx, f"BRN {t['brn']}", "sans", (M, y, W - 2 * M, 36), max_size=28, min_size=26,
                     color=ctx.c("muted"), align="center", max_lines=1) + 8
    cta_y = ctx.content_bottom - int(H * 0.105)
    if t.get("body") and cta_y - y - 40 > 50:
        text_box(ctx, t["body"], "sans_i", (M + 40, y + 10, W - 2 * M - 80, cta_y - y - 40), max_size=32, min_size=26,
                 color=ctx.c("muted"), align="center", line_h=1.25, max_lines=2)
    cta_pill(ctx, t.get("cta", ""), 0, cta_y, center=True)


def L_deal(ctx: Ctx):
    t = ctx.comp.get("text", {})
    M, W, H = ctx.M, ctx.W, ctx.H
    ctx.canvas.paste(background_image(ctx, (W, H)), (0, 0))
    tint = ctx.c("bg")
    if is_photo(ctx):
        ctx.canvas.alpha_composite(eased_fade((W, H), [(0.0, 200), (0.2, 70), (0.36, 12), (0.52, 150), (0.68, 232),
                                                        (1.0, 242)], tint))
    else:
        ctx.canvas.alpha_composite(vertical_fade((W, H), 70, 235, tint))
    draw_logo_and_wordmark(ctx, on_photo=True)
    y = int(H * 0.5)
    badge = (t.get("kicker") or "Deal closed").upper()
    f = font("sans_k", 32)
    tw = _width(badge, f, 4)
    bw, bh = int(tw + 110), 74
    mask = Image.new("L", (bw, bh), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, bw - 1, bh - 1], radius=bh // 2, fill=255)
    ctx.canvas.paste(gold_gradient((bw, bh), ctx.pal), (M, y), mask)
    d = ImageDraw.Draw(ctx.canvas)
    # tick mark
    d.line([(M + 30, y + 38), (M + 42, y + 50), (M + 64, y + 24)], fill=(24, 22, 20), width=6, joint="curve")
    draw_tracked(d, (M + 84, y + 18), badge, f, (24, 22, 20), 4)
    ctx.track_size(32)
    y += bh + 30
    y = text_box(ctx, t.get("headline"), "serif", (M, y, W - 2 * M, int(H * 0.17)), max_size=100, min_size=54,
                 color=(255, 255, 255), line_h=1.02, max_lines=2) + 14
    if t.get("details"):
        y = text_box(ctx, t["details"], "sans_b", (M, y, W - 2 * M, 50), max_size=36, min_size=28,
                     color=ctx.c("gold_light"), max_lines=1) + 18
    cta_y = ctx.content_bottom - int(H * 0.105)
    if t.get("body") and cta_y - y - 30 > 50:
        text_box(ctx, t["body"], "sans", (M, y, int(W * 0.84), cta_y - y - 30), max_size=34, min_size=27,
                 color=(240, 236, 228), line_h=1.25, max_lines=2)
    cta_pill(ctx, t.get("cta", ""), M, cta_y)


# ------------------------------------------------------------- round 3 layouts

def L_listing(ctx: Ctx):
    """Our own listing: full photo, tag (Just listed / For rent), type and area, key details,
    the permit QR (draw_qr) and the contact bar."""
    t = ctx.comp.get("text", {})
    M, W, H = ctx.M, ctx.W, ctx.H
    ctx.canvas.paste(background_image(ctx, (W, H)), (0, 0))
    tint = (12, 14, 20)
    ctx.canvas.alpha_composite(eased_fade((W, H), [(0.0, 150), (0.13, 30), (0.3, 0), (0.5, 40), (0.66, 190),
                                                    (1.0, 235)], tint))
    draw_logo_and_wordmark(ctx, on_photo=True)
    white, gold = (255, 255, 255), ctx.c("gold_light")
    has_qr = bool((ctx.comp.get("qr") or {}).get("asset_id"))
    qr_w = int(W * float((ctx.comp.get("qr") or {}).get("size", 0.17))) + 60 if has_qr else 0
    text_w = W - 2 * M - qr_w
    y = int(H * 0.56)
    tag = (t.get("kicker") or "Just listed").upper()
    f = font("sans_k", 32)
    tw = _width(tag, f, 4)
    bw, bh = int(tw + 64), 66
    mask = Image.new("L", (bw, bh), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, bw - 1, bh - 1], radius=bh // 2, fill=255)
    ctx.canvas.paste(gold_gradient((bw, bh), ctx.pal), (M, y), mask)
    draw_tracked(ImageDraw.Draw(ctx.canvas), (M + 32, y + 15), tag, f, (24, 22, 20), 4)
    ctx.track_size(32)
    y += bh + 26
    y = text_box(ctx, t.get("headline"), "serif", (M, y, text_w, int(H * 0.15)), max_size=96, min_size=56,
                 color=white, line_h=1.02, max_lines=2) + 6
    if t.get("area"):
        y = text_box(ctx, t["area"], "serif_i", (M, y, text_w, 80), max_size=72, min_size=44, color=gold,
                     max_lines=1) + 18
    if t.get("details"):
        y = text_box(ctx, t["details"], "sans_b", (M, y, text_w, 92), max_size=38, min_size=30,
                     color=(240, 236, 228), line_h=1.2, max_lines=2) + 10
    if t.get("price"):
        y = text_box(ctx, t["price"], "sans_k", (M, y, text_w, 54), max_size=44, min_size=32, color=gold,
                     max_lines=1) + 10
    cta_y = ctx.content_bottom - int(H * 0.1)
    if t.get("cta") and cta_y > y + 10:
        cta_pill(ctx, t["cta"], M, cta_y, max_w=text_w)
    if not has_qr:
        ctx.warn("listing_permit", "Add the advert permit QR code for this property (Permit QR in the editor).")


def L_listing_photo(ctx: Ctx):
    """Inner slide of a listing swipe post: the photo large, one short line about it."""
    t = ctx.comp.get("text", {})
    M, W, H = ctx.M, ctx.W, ctx.H
    ctx.canvas.paste(background_image(ctx, (W, H)), (0, 0))
    ctx.canvas.alpha_composite(eased_fade((W, H), [(0.0, 120), (0.12, 0), (0.7, 0), (0.86, 170), (1.0, 220)],
                                          (12, 14, 20)))
    draw_logo_and_wordmark(ctx, on_photo=True)
    if t.get("headline"):
        text_box(ctx, t["headline"], "sans_b", (M, ctx.content_bottom - 150, W - 2 * M, 100), max_size=48,
                 min_size=32, color=(255, 255, 255), valign="bottom", line_h=1.15, max_lines=2)


def L_bigword(ctx: Ctx):
    """Typography first: one or two big words ("SOLD", "4 checks"), a short line, lots of space."""
    t = ctx.comp.get("text", {})
    M, W, H = ctx.M, ctx.W, ctx.H
    if is_photo(ctx):
        ctx.canvas.paste(background_image(ctx, (W, H)), (0, 0))
        ctx.canvas.alpha_composite(Image.new("RGBA", (W, H), ctx.c("bg") + (222,)))
    else:
        ctx.canvas.paste(backgrounds.vgradient((W, H), [ctx.c("bg2"), ctx.c("bg"), ctx.c("bg")]), (0, 0))
    draw_logo_and_wordmark(ctx)
    ink, gold = ctx.c("ink"), ctx.gold_text
    d = ImageDraw.Draw(ctx.canvas)
    y = int(H * 0.25)
    if t.get("kicker"):
        y = text_box(ctx, t["kicker"], "sans_b", (M, y, W - 2 * M, 36), max_size=30, min_size=24, color=gold,
                     tracking=8, upper=True, max_lines=1) + 26
    y = text_box(ctx, t.get("figure") or t.get("headline") or "", "serif", (M - 8, y, W - 2 * M + 8, int(H * 0.3)),
                 max_size=300, min_size=120, color=gold, line_h=0.92, max_lines=2, auto_contrast=False) + 30
    d.line([(M, y), (M + 160, y)], fill=ctx.c("gold"), width=5)
    y += 46
    if t.get("figure") and t.get("headline"):
        y = text_box(ctx, t["headline"], "serif", (M, y, W - 2 * M, int(H * 0.15)), max_size=78, min_size=48,
                     color=ink, line_h=1.05, max_lines=2) + 24
    cta_y = ctx.content_bottom - int(H * 0.11)
    if t.get("body") and cta_y - y - 30 > 50:
        y = text_box(ctx, t["body"], "sans", (M, y, int(W * 0.84), cta_y - y - 30), max_size=38, min_size=28,
                     color=ctx.c("muted"), line_h=1.28, max_lines=3)
    source_line(ctx, cta_y - 50)
    cta_pill(ctx, t.get("cta", ""), M, cta_y)


def L_ask_expert(ctx: Ctx):
    """A recurring series: a real client question, answered by a named person from our team."""
    t = ctx.comp.get("text", {})
    M, W, H = ctx.M, ctx.W, ctx.H
    ctx.canvas.paste(backgrounds.vgradient((W, H), [ctx.c("bg2"), ctx.c("bg"), ctx.c("bg")]), (0, 0))
    draw_logo_and_wordmark(ctx)
    ink, gold = ctx.c("ink"), ctx.gold_text
    d = ImageDraw.Draw(ctx.canvas)
    name = (t.get("name") or "").strip()
    series = t.get("kicker") or (f"Ask {name.split()[0]}" if name else "Ask the expert")
    y = int(H * 0.16)
    y = text_box(ctx, series, "sans_b", (M, y, W - 2 * M, 40), max_size=32, min_size=24, color=gold, tracking=8,
                 upper=True, max_lines=1) + 30
    # the question, large
    qf = font("serif", 150)
    d.text((M - 6, y - 30), "“", font=qf, fill=ctx.c("gold"))
    y = text_box(ctx, t.get("headline") or "", "serif", (M + 70, y, W - 2 * M - 70, int(H * 0.22)), max_size=84,
                 min_size=48, color=ink, line_h=1.06, max_lines=4) + 36
    d.line([(M, y), (M + 140, y)], fill=ctx.c("gold"), width=4)
    y += 36
    foot_y = ctx.content_bottom - int(H * 0.17)
    if t.get("body") and foot_y - y > 60:
        text_box(ctx, t["body"], "sans", (M, y, W - 2 * M, foot_y - y - 20), max_size=40, min_size=28, color=ink,
                 line_h=1.3, max_lines=6)
    # who answers: small round portrait, name and role
    dia = int(W * 0.15)
    py = foot_y + 10
    im = _portrait(ctx)
    mask = Image.new("L", (dia, dia), 0)
    ImageDraw.Draw(mask).ellipse([0, 0, dia - 1, dia - 1], fill=255)
    if im is not None:
        ctx.canvas.paste(cover(im, (dia, dia), tuple((ctx.comp.get("portrait") or {}).get("focus") or (0.5, 0.3))),
                         (M, py), mask)
        d.ellipse([M - 4, py - 4, M + dia + 3, py + dia + 3], outline=ctx.c("gold"), width=4)
        tx = M + dia + 30
    else:
        tx = M
    if name:
        text_box(ctx, name, "serif", (tx, py + 6, W - tx - M, 64), max_size=56, min_size=36, color=ink,
                 max_lines=1)
    if t.get("role"):
        text_box(ctx, t["role"], "sans_b", (tx, py + 76, W - tx - M, 40), max_size=28, min_size=24, color=gold,
                 tracking=4, upper=True, max_lines=1)


def L_market_notes(ctx: Ctx):
    """Monthly 'Market Notes': one figure with its period and source, never without them."""
    t = ctx.comp.get("text", {})
    M, W, H = ctx.M, ctx.W, ctx.H
    ctx.canvas.paste(backgrounds.vgradient((W, H), [ctx.c("bg"), ctx.c("bg"), ctx.c("bg2")]), (0, 0))
    draw_logo_and_wordmark(ctx)
    ink, gold, muted = ctx.c("ink"), ctx.gold_text, ctx.c("muted")
    d = ImageDraw.Draw(ctx.canvas)
    y = int(H * 0.17)
    d.rectangle([M, y, M + 10, y + 92], fill=ctx.c("gold"))
    text_box(ctx, t.get("kicker") or "Market Notes", "serif", (M + 34, y - 4, W - 2 * M - 34, 64), max_size=58,
             min_size=40, color=ink, max_lines=1)
    text_box(ctx, t.get("period") or "", "sans_b", (M + 34, y + 60, W - 2 * M - 34, 36), max_size=30, min_size=24,
             color=gold, tracking=6, upper=True, max_lines=1)
    y += 150
    y = text_box(ctx, t.get("figure") or "", "serif", (M - 6, y, W - 2 * M, int(H * 0.2)), max_size=250,
                 min_size=110, color=gold, line_h=0.95, max_lines=1, auto_contrast=False) + 14
    if t.get("figure_label"):
        y = text_box(ctx, t["figure_label"], "sans_b", (M, y, W - 2 * M, 90), max_size=40, min_size=30, color=ink,
                     line_h=1.2, max_lines=2) + 30
    d.line([(M, y), (W - M, y)], fill=ctx.c("gold") + (255,), width=2)
    y += 36
    cta_y = ctx.content_bottom - int(H * 0.11)
    if t.get("headline"):
        y = text_box(ctx, t["headline"], "serif", (M, y, W - 2 * M, int(H * 0.12)), max_size=64, min_size=42,
                     color=ink, line_h=1.08, max_lines=2) + 18
    if t.get("body") and cta_y - y - 80 > 50:
        text_box(ctx, t["body"], "sans", (M, y, W - 2 * M, cta_y - y - 80), max_size=36, min_size=28, color=muted,
                 line_h=1.28, max_lines=3)
    if not t.get("source_line") or not t.get("period"):
        ctx.warn("market_source", "Market Notes need the period and the source (publisher and date) of the figure.")
    source_line(ctx, cta_y - 56)
    cta_pill(ctx, t.get("cta", ""), M, cta_y)


LAYOUT_FUNCS = {
    "skyline": L_skyline, "editorial": L_editorial, "insight": L_insight, "neighbourhood": L_neighbourhood,
    "lifestyle": L_lifestyle, "checklist": L_checklist, "services": L_services, "question": L_question,
    "cover": L_cover, "step": L_step, "stat": L_insight, "end": L_end,
    "testimonial": L_testimonial, "review": L_review, "team": L_team, "deal": L_deal,
    "listing": L_listing, "listing_photo": L_listing_photo, "bigword": L_bigword, "ask_expert": L_ask_expert,
    "market_notes": L_market_notes,
}


def is_carousel(comp: dict) -> bool:
    return bool(comp.get("slides"))


def slide_comp(comp: dict, i: int) -> dict:
    """One slide of a swipe post as a normal composition. Palette, logo, contact and
    (unless a slide chooses its own) the photo are shared by every slide."""
    slides = comp.get("slides") or []
    n = len(slides)
    s = slides[i]
    out = {k: copy.deepcopy(v) for k, v in comp.items() if k not in ("slides", "text", "layout", "_slide")}
    for k, v in s.items():
        if k != "text":
            out[k] = copy.deepcopy(v)
    out["text"] = dict(s.get("text") or {})
    out["layout"] = s.get("layout") or ("cover" if i == 0 else "end" if i == n - 1 else "step")
    out["_slide"] = [i, n]
    inner = 0 < i < n - 1
    if inner:
        if "logo" not in s:
            lg = dict(comp.get("logo") or {})
            lg["w"] = min(float(lg.get("w", 0.13)), 0.085)
            out["logo"] = lg
        if "show_wordmark" not in s:
            out["show_wordmark"] = False
        if "qr" not in s:
            out.pop("qr", None)    # permit QR on the first and last slide
    return out


def _render_one(comp: dict, settings: dict, size) -> tuple[Image.Image, dict, Ctx]:
    ctx = Ctx(comp, settings, size)
    _DRAWN.log = ctx.drawn_texts
    try:
        LAYOUT_FUNCS.get(comp.get("layout", "skyline"), L_skyline)(ctx)
        draw_qr(ctx)
        draw_whatsapp_corner(ctx)
        draw_illustrative_tag(ctx)
        draw_photo_credit(ctx)
        draw_stand_in(ctx)
    finally:
        _DRAWN.log = None
    draw_footer(ctx)
    draw_slide_marks(ctx)
    hl = str((comp.get("text") or {}).get("headline") or "")
    cover = comp.get("layout") in COVER_LAYOUTS and (comp.get("_slide") or [0])[0] == 0
    limit = 8 if cover else 9
    if comp.get("layout") not in NO_HEADLINE_NUDGE and (len(hl.split()) > limit or len(hl) > 60):
        ctx.warn("long_headline", f"Tip: short headlines stop the scroll. Try {limit} words or fewer"
                 + (" on the first picture people see." if cover else "."))
    if ctx.min_px is not None and ctx.min_px < SMALL_TEXT_PX:
        ctx.warn("small_text", "Some text is quite small and may be hard to read on a phone. Consider shortening it.")
    own, omitted = own_words_drawn(ctx)
    if omitted:
        names = ", ".join(FIELD_NAMES.get(k, k) for k in omitted)
        ctx.warn("content_omitted", f"There was no room for the {names}, so it is not on the picture. "
                 "Shorten or remove it in the editor, or choose another layout.")
    info = {"warnings": ctx.warnings, "min_text_px": ctx.min_px, "size": list(size), "footer": footer_info(ctx),
            "boxes": ctx.boxes, "qr": ctx.qrs, "own_words_drawn": own, "omitted": omitted}
    return ctx.canvas, info, ctx


# How many list points each list layout can show. More points than this would be left out of
# the picture, so list_points() reports it (content_dropped), which holds the post back from
# "Ready" until a layout with room is chosen or the list is shortened.
LIST_LIMITS = {"neighbourhood": 3, "checklist": 5, "services": 6, "step": 4}


def list_points(ctx: Ctx, t: dict, layout: str) -> list[str]:
    pts = [p for p in (t.get("points") or []) if p]
    n = LIST_LIMITS[layout]
    if len(pts) > n:
        dropped = pts[n:]
        ctx.warn("content_dropped", f"This layout has room for {n} points, so {len(dropped)} would be left out "
                 "of the picture: " + "; ".join(f"“{d}”" for d in dropped) + ". Choose a layout with room "
                 "for every point, or shorten the list.")
    return pts[:n]


def fits_points(layout: str, text: dict) -> bool:
    n = LIST_LIMITS.get(layout)
    return n is None or len([p for p in ((text or {}).get("points") or []) if p]) <= n


def footer_info(ctx: Ctx) -> dict:
    return {"h": ctx.footer_h, "size": ctx.footer["draw_size"], "rows": ctx.footer["rows"],
            "texts": list(ctx.footer_texts), "style": ctx.footer["style"], "px": ctx.footer["px"],
            "fits": ctx.footer["fits"]}


def _size(comp: dict, size):
    return size or config.EXPORT_SIZES.get(comp.get("format", "portrait"), config.EXPORT_SIZES["portrait"])


# Which text fields each layout can draw (read from its own code, so it never goes out of date).
FIELD_NAMES = {"headline": "headline", "body": "text", "accent": "second line", "kicker": "small heading",
               "cta": "call to action", "quote": "quote", "figure": "figure", "label": "label", "name": "name",
               "role": "role", "source_line": "source line", "period": "period", "area": "area", "price": "price"}
_NOT_WORDS = {"points", "number", "show_qr", "rating", "align"}
_FIELDS_CACHE: dict[str, set[str]] = {}


def layout_fields(layout: str) -> set[str]:
    if layout not in _FIELDS_CACHE:
        import inspect
        fn = LAYOUT_FUNCS.get(layout)
        try:
            src = inspect.getsource(fn) if fn else ""
        except (OSError, TypeError):    # no source available (e.g. a packed phone build): check nothing extra
            src = ""
        found = set(re.findall(r'(?<!or )\bt\.get\("(\w+)"', src)) | set(re.findall(r'\bt\["(\w+)"\]', src))  # a field read only as a fallback ("quote or headline") is not expected as well
        _FIELDS_CACHE[layout] = found - _NOT_WORDS
    return _FIELDS_CACHE[layout]


def _norm_words(v: str) -> str:
    return " ".join(str(v).split()).casefold()


def own_words_drawn(ctx: Ctx) -> tuple[int, list[str]]:
    """(characters of the composition's own words that were drawn, fields the layout uses that
    have words but were not drawn at all). A field shortened with "…" counts as drawn (it has
    its own "truncated" warning)."""
    t = ctx.comp.get("text") or {}
    drawn = [_norm_words(d) for d in ctx.drawn_texts]
    values = []
    for k, v in t.items():
        if k in _NOT_WORDS and k != "points":
            continue
        for x in (v if isinstance(v, list) else [v]):
            if isinstance(x, (str, int, float)) and str(x).strip():
                values.append((k, _norm_words(x)))
    own, omitted = 0, []

    def shown(val: str) -> bool:
        for d in drawn:
            if val in d or (d and d in val and len(d) >= 3):
                return True
            if d.endswith("…") and val.startswith(d[:-1].rstrip()[: max(1, len(d) - 1)]):
                return True
        return False
    used = layout_fields(ctx.comp.get("layout", "skyline"))
    for k, val in values:
        if shown(val):
            own += len(val)
        elif k in used and k != "points":
            omitted.append(k)
    return own, sorted(set(omitted))


def render(comp: dict, settings: dict, size: tuple[int, int] | None = None) -> tuple[Image.Image, dict]:
    """Render a composition. Returns (RGB image, info with warnings).
    For a swipe post this is the first slide (the cover), as shown in the feed."""
    comp = copy.deepcopy(comp)
    if comp.get("layout") == "developer":
        from .developer import render_developer
        return render_developer(comp, settings, size)
    if is_carousel(comp) and "_slide" not in comp:
        comp = slide_comp(comp, 0)
    canvas, info, _ = _render_one(comp, settings, _size(comp, size))
    return canvas.convert("RGB"), info


def render_slide(comp: dict, i: int, settings: dict, size=None) -> tuple[Image.Image, dict]:
    if not is_carousel(comp):
        return render(comp, settings, size)
    return render(slide_comp(comp, i), settings, size)


def render_all(comp: dict, settings: dict, size=None) -> tuple[list[Image.Image], dict]:
    """Every slide (or the single poster). Warnings are labelled with their slide."""
    if not is_carousel(comp):
        im, info = render(comp, settings, size)
        return [im], info
    images, warnings, per = [], [], []
    n = len(comp["slides"])
    for i in range(n):
        im, info = render_slide(comp, i, settings, size)
        images.append(im)
        per.append(info)
        for w in info["warnings"]:
            warnings.append({"code": w["code"], "slide": i + 1, "message": f"Slide {i + 1}: {w['message']}"})
    return images, {"warnings": warnings, "slides": n, "per_slide": per}


def render_overlay(comp: dict, settings: dict, size=None) -> tuple[Image.Image, Image.Image | None, tuple | None]:
    """Video mode: the poster without its full-bleed photo (RGBA) plus that photo
    (source image and focus), so the photo can move slowly behind the words.
    If the layout has no full-bleed photo, the photo part is None."""
    comp = copy.deepcopy(comp)
    comp["_overlay"] = True
    canvas, _, ctx = _render_one(comp, settings, _size(comp, size))
    if ctx.under_src is None:   # nothing to move separately: use the finished poster
        flat, _ = render({k: v for k, v in comp.items() if k != "_overlay"}, settings, size)
        return flat.convert("RGBA"), None, None
    return canvas, ctx.under, ctx.under_src


def preview_bytes(im: Image.Image, width: int = 540, quality: int = 82) -> bytes:
    import io
    h = int(im.height * width / im.width)
    buf = io.BytesIO()
    im.resize((width, h), Image.LANCZOS).save(buf, "JPEG", quality=quality)
    return buf.getvalue()
