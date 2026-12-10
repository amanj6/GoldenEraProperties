"""Short vertical video (1080 x 1920, for Reels and Stories) from a poster or swipe post.

Each slide is shown for a few seconds while its Dubai photo moves slowly behind the
words (a gentle zoom), with soft cross-fades between slides. No music is added: add
music inside Instagram / Meta Business Suite, where licensed tracks are available.
Uses the free ffmpeg that comes with the ``imageio-ffmpeg`` package.
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

from . import engine

FRAME = (1080, 1920)
FPS = 24
SLIDE_SECONDS = 3.6
SINGLE_SECONDS = 8.0
FADE_SECONDS = 0.5
ZOOM = 0.16          # the photo zooms in by this much over a slide, and drifts sideways
PAN = 0.06           # sideways drift, as a share of the frame width
POSTER_ZOOM = 0.06   # layouts without a full photo: the whole poster pushes in by this much
CARD = 0.86         # ... and floats at this size in front of the moving photo
ENTER_SECONDS = 0.8  # the words rise and fade in at the start of each slide
RISE = 46            # pixels the words travel upwards while they appear
BAR_Y = 196          # progress bar above the poster, like Instagram Stories
GOLD = (201, 162, 75, 255)


def _ease(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return 1 - (1 - t) ** 3


class VideoUnavailable(RuntimeError):
    pass


def _ffmpeg_writer(path: Path):
    from .. import config
    if config.PHONE_MODE:
        raise VideoUnavailable("Short videos are made by the laptop. When the laptop is on, open this post again and tap Make a short video.")
    try:
        import imageio_ffmpeg
    except ImportError as e:  # pragma: no cover - depends on the install
        raise VideoUnavailable("The video tool is not installed. Run the setup again (it installs imageio-ffmpeg).") from e
    gen = imageio_ffmpeg.write_frames(str(path), FRAME, fps=FPS, codec="libx264", pix_fmt_in="rgb24",
                                      pix_fmt_out="yuv420p", quality=7, macro_block_size=8,
                                      output_params=["-movflags", "+faststart"])
    gen.send(None)
    return gen


class _Slide:
    """Everything needed to draw one slide at any moment."""

    def __init__(self, comp: dict, settings: dict, index: int = 0):
        overlay, _, src = engine.render_overlay(comp, settings)
        self.overlay = overlay                              # 1080 x 1350, RGBA
        self.top = (FRAME[1] - overlay.height) // 2
        self.direction = 1 if index % 2 == 0 else -1        # alternate the drift, slide to slide
        if src is not None:
            im, focus = src
            # photo covering the whole 9:16 frame, larger so it can zoom and drift
            self.photo = engine.cover(im, (int(FRAME[0] * (1 + ZOOM + PAN)), int(FRAME[1] * (1 + ZOOM))), focus)
            self.backdrop = None
        else:
            # no full-bleed photo (e.g. the photo sits in a box): the Dubai photo moves full-screen
            # behind the poster, which floats in front with a soft shadow and pushes in
            src_im = _comp_photo(comp)
            if src_im is not None:
                back = engine.cover(src_im[0], (int(FRAME[0] * 1.2), int(FRAME[1] * 1.2)), src_im[1]).convert("RGB")
                back = back.filter(ImageFilter.GaussianBlur(3))
                self.backdrop = Image.blend(back, Image.new("RGB", back.size, (0, 0, 0)), 0.38)
            else:
                flat = overlay.convert("RGB")
                back = engine.cover(flat, (int(FRAME[0] * 1.2), int(FRAME[1] * 1.2))).filter(ImageFilter.GaussianBlur(40))
                self.backdrop = Image.blend(back, Image.new("RGB", back.size, (0, 0, 0)), 0.45)
            sh = Image.new("RGBA", (overlay.width + 120, overlay.height + 120), (0, 0, 0, 0))
            ImageDraw.Draw(sh).rectangle((60, 70, 60 + overlay.width, 70 + overlay.height), fill=(0, 0, 0, 150))
            self.shadow = sh.filter(ImageFilter.GaussianBlur(26))
            self.photo = None
        # continue the poster's own top and bottom edges into the taller frame, so it reads as one picture
        w, h = overlay.size
        bottom_h = FRAME[1] - self.top - h
        bands = Image.new("RGBA", FRAME, (0, 0, 0, 0))
        bands.paste(overlay.crop((0, 0, w, 1)).resize((w, self.top), Image.NEAREST), (0, 0))
        bands.paste(overlay.crop((0, h - 1, w, h)).resize((w, bottom_h), Image.NEAREST), (0, self.top + h))
        self.layer = bands
        self.layer.alpha_composite(overlay, (0, self.top))   # everything that is not the moving photo

    def _moving(self, img: Image.Image, u: float, zoom: float, pan: float) -> Image.Image:
        """Crop of img for progress u: zooms in by `zoom` and drifts sideways by `pan`."""
        pw, ph = img.size
        z = 1 + zoom * u
        ch = ph / z                                   # the crop keeps the frame's shape and shrinks as z grows
        cw = min(pw, ch * FRAME[0] / FRAME[1])
        room = (pw - cw) / 2
        x0 = room + self.direction * room * 0.85 * (2 * u - 1)
        y0 = (ph - ch) / 2
        return img.resize(FRAME, Image.BILINEAR, box=(x0, y0, x0 + cw, y0 + ch))

    def frame(self, u: float, t: float) -> Image.Image:
        """u: 0..1 progress through this slide; t: seconds since the slide began (for the words' entrance)."""
        u = max(0.0, min(1.0, u))
        e = _ease(t / ENTER_SECONDS)
        if self.photo is not None:
            out = self._moving(self.photo, u, ZOOM, PAN).convert("RGBA")
            layer = self.layer
            if e < 1:
                layer = layer.copy()
                layer.putalpha(layer.getchannel("A").point(lambda a: int(a * e)))
            out.alpha_composite(layer, (0, int(round(RISE * (1 - e)))))
            return out
        out = self._moving(self.backdrop, 1 - u, 0.12, 0.05).convert("RGBA")   # backdrop drifts the other way
        z = CARD * (1 + POSTER_ZOOM * u) * (0.94 + 0.06 * e)
        ow, oh = int(self.overlay.width * z), int(self.overlay.height * z)
        poster = self.overlay.resize((ow, oh), Image.BILINEAR)
        shadow = self.shadow.resize((int(self.shadow.width * z), int(self.shadow.height * z)), Image.BILINEAR)
        if e < 1:
            poster.putalpha(poster.getchannel("A").point(lambda a: int(a * e)))
            shadow.putalpha(shadow.getchannel("A").point(lambda a: int(a * e)))
        x, y = (FRAME[0] - ow) // 2, (FRAME[1] - oh) // 2 + int(round(RISE * (1 - e)))
        out.alpha_composite(shadow, (x - int(60 * z), y - int(60 * z)))
        out.alpha_composite(poster, (x, y))
        return out


def _comp_photo(comp: dict):
    """The Dubai photo chosen for this poster (image, focus), if it is one of our photos."""
    bg = comp.get("background") or {}
    if bg.get("kind") != "photo" or not bg.get("photo_id"):
        return None
    from ..content import photos
    im = photos.load(bg["photo_id"])
    if im is None:
        return None
    meta = photos.get(bg["photo_id"]) or {}
    return im, tuple(bg.get("focus") or meta.get("focus") or (0.5, 0.5))


def _progress(n: int, i: int, part: float) -> Image.Image:
    """Story-style progress bar: one segment per slide, the current one filling up."""
    bar = Image.new("RGBA", (FRAME[0], 10), (0, 0, 0, 0))
    d = ImageDraw.Draw(bar)
    gap, x, right = 10, 60, FRAME[0] - 60
    seg = (right - x - gap * (n - 1)) / n
    for k in range(n):
        a = x + k * (seg + gap)
        d.rounded_rectangle((a, 2, a + seg, 8), radius=3, fill=(255, 255, 255, 90))
        fill = 1.0 if k < i else (part if k == i else 0.0)
        if fill > 0:
            d.rounded_rectangle((a, 2, a + max(6, seg * fill), 8), radius=3, fill=GOLD)
    return bar


def plan(n_slides: int) -> list[float]:
    return [SINGLE_SECONDS] if n_slides <= 1 else [SLIDE_SECONDS] * n_slides


def make_video(comp: dict, settings: dict, out: Path) -> Path:
    if comp.get("layout") == "developer":
        raise VideoUnavailable("Videos are not available for developer posters yet.")
    comps = [engine.slide_comp(comp, i) for i in range(len(comp["slides"]))] if engine.is_carousel(comp) else [comp]
    slides = [_Slide(c, settings, k) for k, c in enumerate(comps)]
    durs = plan(len(slides))
    starts = [sum(durs[:i]) for i in range(len(durs))]
    total = sum(durs)
    n_frames = int(round(total * FPS))
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".part.mp4")
    writer = _ffmpeg_writer(tmp)
    try:
        for k in range(n_frames):
            g = k / FPS
            i = max(j for j, s0 in enumerate(starts) if s0 <= g + 1e-9)
            local = g - starts[i]
            # each slide's motion runs a little past its own time, so the cross-fade keeps moving
            span = durs[i] + FADE_SECONDS
            im = slides[i].frame(local / span, local + (FADE_SECONDS if i else 0.25))
            if i + 1 < len(slides) and local > durs[i] - FADE_SECONDS:
                a = (local - (durs[i] - FADE_SECONDS)) / FADE_SECONDS
                nxt = slides[i + 1].frame(0.0, a * FADE_SECONDS)
                im = Image.blend(im, nxt, a)
            im.alpha_composite(_progress(len(slides), i, min(1.0, local / durs[i])), (0, BAR_Y))
            writer.send(im.convert("RGB").tobytes())
        writer.close()
    except Exception:
        writer.close()
        tmp.unlink(missing_ok=True)
        raise
    tmp.replace(out)
    return out
