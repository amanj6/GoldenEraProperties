"""Small shared helpers for poster tests: capture the text the renderer draws, compare the
footer band of two images, build compositions for every layout, and make synthetic
developer flyers. No real data and no network."""
from __future__ import annotations

import contextlib
import io

from PIL import Image, ImageChops, ImageDraw

PHONE = "+971 50 150 8601"
EMAIL = "info@goldeneraproperties.com"
WEBSITE = "https://goldeneraproperties.com"
CONTACTS = (PHONE, EMAIL, WEBSITE)

# Plenty of text for every layout, so no layout is drawn empty.
TEXT = {
    "kicker": "Dubai market", "headline": "What buyers should check", "accent": "before they sign",
    "body": "A short explanation that fits on two lines of the poster.",
    "points": ["Check the title deed", "Ask for the service charges", "Visit at different times"],
    "cta": "Message us to learn more", "figure": "5%", "label": "Average yield", "period": "Nov 2026",
    "source_line": "Source: Dubai Land Department, Nov 2026", "quote": "They made it easy from start to finish.",
    "name": "Sara K.", "role": "Property consultant", "languages": "English, Arabic", "brn": "12345",
    "rating": 5, "area": "Dubai Marina", "price": "AED 1,950,000", "beds": "2", "size": "1,250 sq ft",
}

SINGLE_LAYOUTS = ("skyline", "editorial", "insight", "neighbourhood", "lifestyle", "checklist", "services", "question",
                  "testimonial", "review", "team", "deal", "listing", "listing_photo", "bigword", "ask_expert",
                  "market_notes", "cover", "step", "stat", "end")


def comp_for(layout: str, brand_level: str | None = "light", **extra) -> dict:
    c = {"layout": layout, "palette": "navy_gold", "format": "portrait",
         "background": {"kind": "generated", "gen": "skyline_dusk", "seed": 7}, "text": dict(TEXT),
         "logo": {"x": 0.06, "y": 0.03, "w": 0.13}, "show_wordmark": True, "show_footer": True,
         "contact": {}, "qr": {}, "illustrative_tag": True}
    if brand_level:
        c["brand_level"] = brand_level
    c.update(extra)
    return c


def carousel_comp(n: int = 3, brand_level: str | None = "light", **extra) -> dict:
    c = comp_for("cover", brand_level, **extra)
    c["slides"] = ([{"layout": "cover", "text": {"headline": "Three things to check", "kicker": "Swipe"}}] +
                   [{"layout": "step", "text": {"headline": f"Step {k}", "body": "Short and clear."}}
                    for k in range(1, n - 1)] +
                   [{"layout": "end", "text": {"headline": "Questions?", "cta": "Message us"}}])
    return c


@contextlib.contextmanager
def drawn_text():
    """Every string passed to ImageDraw.text while the block runs."""
    seen: list[str] = []
    orig = ImageDraw.ImageDraw.text

    def spy(self, xy, text, *a, **k):
        seen.append(str(text))
        return orig(self, xy, text, *a, **k)

    ImageDraw.ImageDraw.text = spy
    try:
        yield seen
    finally:
        ImageDraw.ImageDraw.text = orig


def band(im: Image.Image, h: int = 230) -> Image.Image:
    return im.convert("RGB").crop((0, im.height - h, im.width, im.height))


def band_differs(a: Image.Image, b: Image.Image, h: int = 230) -> bool:
    return ImageChops.difference(band(a, h), band(b, h)).getbbox() is not None


def flyer(size: int, seed: int = 1) -> bytes:
    """A synthetic square developer flyer: dark art, a big offer line, a QR-like block
    and a 'salesperson card' strip at the bottom. Not real artwork."""
    im = Image.new("RGB", (size, size), (24, 38, 64))
    d = ImageDraw.Draw(im)
    for k in range(0, size, max(8, size // 60)):
        d.line([(0, k), (size, k)], fill=(28 + (k * seed) % 30, 44, 72))
    d.rectangle([size * 0.06, size * 0.06, size * 0.3, size * 0.16], fill=(240, 240, 240))       # developer logo block
    d.rectangle([size * 0.1, size * 0.35, size * 0.9, size * 0.5], fill=(200, 160, 70))         # "UP TO 20%" band
    d.rectangle([size * 0.78, size * 0.62, size * 0.94, size * 0.78], fill=(255, 255, 255))     # permit QR area
    d.rectangle([0, size * 0.88, size, size], fill=(230, 230, 230))                             # salesperson card
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=92)
    return buf.getvalue()


def qr_modules(im: Image.Image, x: int, y: int, k: int, n: int) -> list[list[bool]]:
    """Read an n x n QR module grid from the picture (module size k px, top-left x, y),
    sampling the centre of every module: True = dark."""
    g = im.convert("L")
    return [[g.getpixel((x + c * k + k // 2, y + r * k + k // 2)) < 128 for c in range(n)] for r in range(n)]


def qr_matrix(data: str) -> list[list[bool]]:
    import qrcode
    q = qrcode.QRCode(border=0, error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=1)
    q.add_data(data)
    q.make(fit=True)
    return [list(row) for row in q.get_matrix()]
