"""Short vertical video (1080 x 1920, for Reels and Stories) from a poster or swipe post.

Each slide is shown for a few seconds while its Dubai photo moves slowly behind the
words (a gentle zoom), with soft cross-fades between slides. No music is added: add
music inside Instagram / Meta Business Suite, where licensed tracks are available.
Uses the free ffmpeg that comes with the ``imageio-ffmpeg`` package.
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageFilter

from . import engine

FRAME = (1080, 1920)
FPS = 24
SLIDE_SECONDS = 3.6
SINGLE_SECONDS = 8.0
FADE_SECONDS = 0.5
ZOOM = 0.08


class VideoUnavailable(RuntimeError):
    pass


def _ffmpeg_writer(path: Path):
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

    def __init__(self, comp: dict, settings: dict):
        overlay, _, src = engine.render_overlay(comp, settings)
        self.overlay = overlay                              # 1080 x 1350, RGBA
        self.top = (FRAME[1] - overlay.height) // 2
        if src is not None:
            im, focus = src
            # photo covering the whole 9:16 frame, a little larger so it can zoom
            self.photo = engine.cover(im, (int(FRAME[0] * (1 + ZOOM)), int(FRAME[1] * (1 + ZOOM))), focus)
            self.backdrop = None
        else:
            # no separate photo: blurred, darkened copy of the poster behind it, poster pushes in gently
            flat = overlay.convert("RGB")
            back = engine.cover(flat, FRAME).filter(ImageFilter.GaussianBlur(40))
            self.backdrop = Image.blend(back, Image.new("RGB", FRAME, (0, 0, 0)), 0.45)
            self.photo = None
        # continue the poster's own top and bottom edges into the taller frame, so it reads as one picture
        w, h = overlay.size
        bottom_h = FRAME[1] - self.top - h
        bands = Image.new("RGBA", FRAME, (0, 0, 0, 0))
        bands.paste(overlay.crop((0, 0, w, 1)).resize((w, self.top), Image.NEAREST), (0, 0))
        bands.paste(overlay.crop((0, h - 1, w, h)).resize((w, bottom_h), Image.NEAREST), (0, self.top + h))
        self.bands = bands

    def frame(self, u: float) -> Image.Image:
        """u: 0..1 progress through this slide."""
        u = max(0.0, min(1.0, u))
        if self.photo is not None:
            z = 1 + ZOOM * u                                 # slow push-in on the photo
            pw, ph = self.photo.size
            cw, ch = pw / z, ph / z                           # crop shrinks as z grows
            x0, y0 = (pw - cw) / 2, (ph - ch) / 2
            bg = self.photo.resize(FRAME, Image.BILINEAR, box=(x0, y0, x0 + cw, y0 + ch)).convert("RGBA")
            bg.alpha_composite(self.bands)
            bg.alpha_composite(self.overlay, (0, self.top))
            return bg.convert("RGB")
        z = 1 + 0.035 * u                                    # whole poster pushes in a little
        ow, oh = int(self.overlay.width * z), int(self.overlay.height * z)
        poster = self.overlay.convert("RGB").resize((ow, oh), Image.BILINEAR)
        out = self.backdrop.copy()
        out.paste(poster, ((FRAME[0] - ow) // 2, (FRAME[1] - oh) // 2))
        return out


def plan(n_slides: int) -> list[float]:
    return [SINGLE_SECONDS] if n_slides <= 1 else [SLIDE_SECONDS] * n_slides


def make_video(comp: dict, settings: dict, out: Path) -> Path:
    if comp.get("layout") == "developer":
        raise VideoUnavailable("Videos are not available for developer posters yet.")
    comps = [engine.slide_comp(comp, i) for i in range(len(comp["slides"]))] if engine.is_carousel(comp) else [comp]
    slides = [_Slide(c, settings) for c in comps]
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
            im = slides[i].frame(local / span)
            if i + 1 < len(slides) and local > durs[i] - FADE_SECONDS:
                a = (local - (durs[i] - FADE_SECONDS)) / FADE_SECONDS
                nxt = slides[i + 1].frame(0.0)
                im = Image.blend(im, nxt, a)
            writer.send(im.tobytes())
        writer.close()
    except Exception:
        writer.close()
        tmp.unlink(missing_ok=True)
        raise
    tmp.replace(out)
    return out
