"""Reading QR codes, for one purpose: is the code on our finished advert exactly the code that was issued?

* The reader (zxing-cpp) is loaded only when a code is read. Where it is missing, and always on the phone's own
  copy of the app, nothing is guessed: the advert waits.
* A code is never drawn, repaired or replaced here, and its link is never opened. A person opens it with a phone.
"""
from __future__ import annotations

import hashlib
import io
import ipaddress
import re
from typing import NamedTuple
from urllib.parse import urlsplit

from PIL import Image

from . import config

MISSING = "QR codes cannot be checked on this computer yet, because its QR reader is not installed. The deal is kept safely."
AWAY = "QR codes are checked on the laptop. The deal is kept safely: finish it when the laptop is on."
NO_CODE = "No QR code could be read in this picture. Use the file or screenshot you were given, straight and sharp."
SEVERAL = "There is more than one code in this picture. Crop it to the permit’s QR code only."
ANOTHER = ("There is another QR code on our advert. If it opens a chat, a contact or an agent’s page, cover it. "
           "If it is the developer’s own permit code, do not cover it: use the clean advert, or finish later.")
TWICE = "The permit’s QR code is on our advert more than once. Cover the extra one on the flyer, or use the clean advert."
TILTED = "The code is tilted. Use a straight screenshot or the original file, not a photo taken at an angle."
SAMPLE_TEXT = "GOLDEN ERA SAMPLE - NOT A PERMIT"       # what a demonstration code says; it is no web address

# Starting points chosen by us, not an official size. Replace them if DLD gives dimensions.
MIN_SIDE, MAX_SIDE, SIDE_STEP, MODULE_PX = 180, 300, 12, 4
QUIET = 4                       # clear margin around a QR code, in its own squares (the QR standard)
SMALL, SMALL_QUALITY = 2 / 3, 70          # a smaller, compressed copy, like one passed on by phone


class QrError(ValueError):
    """Why a code cannot be used, in plain words."""


class ReaderMissing(QrError):
    pass


class Code(NamedTuple):
    text: str
    box: tuple[int, int, int, int]       # left, top, right, bottom
    straight: bool = True


READER = None                   # tests put a stand-in here: READER(picture) -> [Code]


def _zxing(im: Image.Image) -> list[Code]:
    try:
        import zxingcpp
    except ImportError as e:
        raise ReaderMissing(MISSING) from e
    out = []
    for r in zxingcpp.read_barcodes(im.convert("L")):
        if not re.search(r"qr|matrix|aztec", str(r.format), re.I):
            continue                      # striped product codes are not what this is about
        p = r.position                    # its corners lie on the code's outer edges, so right and bottom need no extra pixel
        pts = [(c.x, c.y) for c in (p.top_left, p.top_right, p.bottom_right, p.bottom_left)]
        xs, ys = [x for x, _ in pts], [y for _, y in pts]
        size = max(max(xs) - min(xs), max(ys) - min(ys), 1)
        slant = max(abs(pts[0][1] - pts[1][1]), abs(pts[1][0] - pts[2][0]), abs(pts[2][1] - pts[3][1]), abs(pts[3][0] - pts[0][0]))
        out.append(Code(r.text, (min(xs), min(ys), max(xs), max(ys)), slant <= max(2, size * 0.03) and pts[0][0] < pts[1][0]))
    return out


def read(im: Image.Image) -> list[Code]:
    """Every QR-like code that can be read. Raises rather than returning nothing when reading is not possible here."""
    if config.PHONE_MODE:
        raise ReaderMissing(AWAY)
    try:
        return list((READER or _zxing)(im.convert("RGB")))
    except ReaderMissing:
        raise
    except Exception as e:
        raise QrError("The QR codes on this picture could not be checked. Please try again.") from e


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


_CONTACT = re.compile(r"^\s*(?:tel|sms|smsto|mms|mailto|mecard|matmsg|bizcard|begin:v(?:card|event)|wifi|geo|bitcoin|whatsapp|tg|upi):?", re.I)
_CONTACT_SITES = ("wa.me", "whatsapp.com", "wa.link", "t.me", "telegram.me", "m.me", "messenger.com", "instagram.com", "facebook.com",
                  "fb.com", "tiktok.com", "linktr.ee", "linkedin.com")


def site_of(text: str) -> tuple[str, bool]:
    """(site name to show, is it a Dubai Land Department address). Raises for anything that cannot be a permit page.
    Which address a genuine permit code opens is not confirmed, so an unknown site is shown for a person to judge."""
    text = text.strip()
    if _CONTACT.match(text):
        raise QrError("This code opens a contact or chat, not an advert permit.")
    try:
        u = urlsplit(text)
        host = (u.hostname or "").rstrip(".").lower()
    except ValueError:
        host, u = "", None
    if not u or u.scheme.lower() not in ("https", "http") or not host:
        raise QrError("This code does not open a web page, so it cannot be recognised as an advert permit.")
    if any(host == s or host.endswith("." + s) for s in _CONTACT_SITES):
        raise QrError("This code opens a chat or social page, not an advert permit.")
    try:
        ipaddress.ip_address(host)
        named = False
    except ValueError:
        named = "." in host and re.fullmatch(r"[a-z0-9.-]+", host) and not host.endswith((".local", ".localhost", ".internal", ".lan"))
    if not named:
        raise QrError("This code opens a private or unusual address, so it cannot be used as an advert permit.")
    return host, u.scheme.lower() == "https" and (host == "dubailand.gov.ae" or host.endswith(".dubailand.gov.ae"))


# ------------------------------------------------------------------ the issued picture

def _modules(im: Image.Image, box) -> int:
    """How many squares wide the code is, measured on its top left corner mark (7 squares wide). 0: unknown."""
    g = im.convert("L")
    x0, y0, x1, y1 = box
    y, run = min(g.height - 1, y0 + max(1, (y1 - y0) // 150)), 0
    cut = sum(g.crop(box).getextrema()) / 2
    while x0 + run < x1 and g.getpixel((x0 + run, y)) < cut:
        run += 1
    n = round((x1 - x0) * 7 / run) if run else 0
    near = 17 + 4 * round((n - 17) / 4)
    return near if 21 <= near <= 177 and abs(near - n) <= 2 else 0


def card(code: Image.Image, side: int, modules: int) -> Image.Image:
    """The issued code, only made larger or smaller, on white with its clear margin."""
    quiet = -(-QUIET * side // (modules or 21))
    out = Image.new("RGB", (side + 2 * quiet, side + 2 * quiet), (255, 255, 255))
    out.paste(code.convert("RGB").resize((side, side), Image.LANCZOS), (quiet, quiet))
    return out


def small_copy(im: Image.Image) -> Image.Image:
    buf = io.BytesIO()
    im.convert("RGB").resize((max(1, round(im.width * SMALL)), max(1, round(im.height * SMALL))), Image.LANCZOS).save(buf, "JPEG", quality=SMALL_QUALITY)
    return Image.open(io.BytesIO(buf.getvalue()))


def issued(im: Image.Image) -> dict:
    """The one code in an uploaded picture: {text, code (cut out, unchanged), side, modules}."""
    found = read(im)
    if len(found) != 1:
        raise QrError(SEVERAL if found else NO_CODE)
    c = found[0]
    if not c.straight:
        raise QrError(TILTED)
    x0, y0, x1, y1 = (int(v) for v in c.box)
    x0, y0, x1, y1 = max(0, x0), max(0, y0), min(im.width, x1), min(im.height, y1)
    if min(x1 - x0, y1 - y0) < 21 or abs((x1 - x0) - (y1 - y0)) > 0.06 * (x1 - x0):
        raise QrError(TILTED)
    cut, n = im.convert("RGB").crop((x0, y0, x1, y1)), _modules(im, (x0, y0, x1, y1))
    step = n or SIDE_STEP                 # whole pixels for each square, where their number is known
    side = -(-max(MIN_SIDE, MODULE_PX * n) // step) * step
    while side <= MAX_SIDE:
        on = Image.new("RGB", (side * 2, side * 2), (20, 30, 50))
        shown = card(cut, side, n)
        on.paste(shown, ((on.width - shown.width) // 2, (on.height - shown.height) // 2))
        if all([x.text for x in read(v)] == [c.text] for v in (on, small_copy(on))):
            return {"text": c.text, "code": cut, "side": side, "modules": n}
        side += step
    raise QrError("This code is too small or blurred to stay readable on an advert. Ask for a sharper file.")


def check(im: Image.Image, want: str | None) -> None:
    """The finished picture, and its smaller copy, must each show exactly the issued code once (want: the digest of its
    text), or no code at all when the advert has none (want: None)."""
    for picture in (im, small_copy(im)):
        found = [digest(c.text) for c in read(picture)]
        if any(d != want for d in found):
            raise QrError(ANOTHER)
        if want and not found:
            raise QrError("The permit QR code cannot be read on the finished advert, so it cannot be used.")
        if len(found) > 1:
            raise QrError(TWICE)
