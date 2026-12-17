"""Scanner-style photo editing: suggested document edges, perspective correction,
rotation and gentle enhancement.

Everything runs on this server; nothing is sent to an outside service.

Corners are passed around as four [x, y] pairs in the 0..1 range of the (EXIF-upright)
original image, in the order top-left, top-right, bottom-right, bottom-left.

"Gentle" enhancement evens out lighting and stretches contrast a little. It never
turns the page into hard black-and-white, so faint text, punctuation and digits
survive. The OCR step still makes its own cleaned-up variants afterwards.
"""
from __future__ import annotations

import io

import numpy as np
from PIL import Image, ImageFilter, ImageOps

PREVIEW_SIDE = 1400
FULL = [[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0]]


class ScanError(Exception):
    pass


def load(content: bytes, max_pixels: int) -> Image.Image:
    """Open an uploaded photo upright (EXIF rotation applied), as RGB."""
    Image.MAX_IMAGE_PIXELS = max_pixels
    try:
        with Image.open(io.BytesIO(content)) as im:
            im.verify()
        im = Image.open(io.BytesIO(content))
        if im.width * im.height > max_pixels:
            raise ScanError("The photo is too large. Take it at a lower resolution.")
        if getattr(im, "n_frames", 1) > 1:
            raise ScanError("Animated or multi-frame images aren't supported.")
        im = ImageOps.exif_transpose(im)
        return im.convert("RGB")
    except ScanError:
        raise
    except Exception as exc:  # never echo content
        raise ScanError("This image couldn't be opened. Try another photo or a JPEG/PNG file.") from exc


def jpeg(img: Image.Image, side: int = PREVIEW_SIDE, quality: int = 82) -> bytes:
    im = img.copy()
    im.thumbnail((side, side), Image.LANCZOS)
    buf = io.BytesIO()
    im.convert("RGB").save(buf, "JPEG", quality=quality)
    return buf.getvalue()


def _order(pts: np.ndarray) -> np.ndarray:
    s = pts.sum(axis=1)
    d = np.diff(pts, axis=1).ravel()
    return np.array([pts[np.argmin(s)], pts[np.argmin(d)], pts[np.argmax(s)], pts[np.argmax(d)]], dtype=np.float32)


def suggest_corners(img: Image.Image) -> tuple[list[list[float]], bool]:
    """Find the document's four corners. Returns (corners, found). When nothing convincing is
    found, the whole image is suggested and found is False."""
    import cv2

    small = img.copy()
    small.thumbnail((900, 900))
    w, h = small.size
    gray = cv2.cvtColor(np.asarray(small), cv2.COLOR_RGB2GRAY)
    gray = cv2.GaussianBlur(gray, (5, 5), 0)
    best = None
    for lo, hi in ((30, 100), (50, 150), (75, 200)):
        edges = cv2.dilate(cv2.Canny(gray, lo, hi), np.ones((3, 3), np.uint8), iterations=2)
        contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        for c in sorted(contours, key=cv2.contourArea, reverse=True)[:8]:
            area = cv2.contourArea(c)
            if area < 0.15 * w * h:
                break
            if area > 0.98 * w * h:
                continue  # the photo's own border
            peri = cv2.arcLength(c, True)
            approx = cv2.approxPolyDP(c, 0.02 * peri, True)
            if len(approx) == 4 and cv2.isContourConvex(approx):
                cand = (area, approx.reshape(4, 2).astype(np.float32))
            else:
                hull = cv2.convexHull(c)
                if cv2.contourArea(hull) < 0.25 * w * h:
                    continue
                approx = cv2.approxPolyDP(hull, 0.03 * cv2.arcLength(hull, True), True)
                if len(approx) != 4:
                    continue
                cand = (area * 0.9, approx.reshape(4, 2).astype(np.float32))
            if best is None or cand[0] > best[0]:
                best = cand
    if best is None:
        return [list(p) for p in FULL], False
    pts = _order(best[1])
    return [[round(float(x) / w, 4), round(float(y) / h, 4)] for x, y in pts], True


def _valid(corners) -> np.ndarray:
    try:
        pts = np.array(corners, dtype=np.float64).reshape(4, 2)
    except Exception as exc:
        raise ScanError("The corners weren't understood. Reset them and try again.") from exc
    if not np.all(np.isfinite(pts)) or pts.min() < -0.05 or pts.max() > 1.05:
        raise ScanError("A corner is outside the photo. Move it back inside.")
    pts = np.clip(pts, 0.0, 1.0)
    # Polygon area (shoelace) must be a real shape, not a sliver.
    x, y = pts[:, 0], pts[:, 1]
    area = 0.5 * abs(np.dot(x, np.roll(y, 1)) - np.dot(y, np.roll(x, 1)))
    if area < 0.02:
        raise ScanError("The selected area is too small. Drag the corners around the document.")
    return pts


def straighten(img: Image.Image, corners, rotate: int = 0, tilt: float = 0.0) -> Image.Image:
    """Crop to the four corners with perspective correction at full resolution, then turn by
    `rotate` (0/90/180/270, clockwise) and a fine `tilt` in degrees (-10..10)."""
    import cv2

    pts = _valid(corners)
    W, H = img.size
    src = (pts * np.array([W, H])).astype(np.float32)
    if not np.allclose(pts, np.array(FULL)):
        tl, tr, br, bl = src
        width = int(max(np.linalg.norm(tr - tl), np.linalg.norm(br - bl)))
        height = int(max(np.linalg.norm(bl - tl), np.linalg.norm(br - tr)))
        width, height = max(width, 50), max(height, 50)
        dst = np.array([[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]], dtype=np.float32)
        m = cv2.getPerspectiveTransform(src, dst)
        arr = cv2.warpPerspective(np.asarray(img), m, (width, height), flags=cv2.INTER_CUBIC,
                                  borderMode=cv2.BORDER_REPLICATE)
        img = Image.fromarray(arr)
    rotate = int(rotate) % 360
    if rotate not in (0, 90, 180, 270):
        raise ScanError("Rotation must be a quarter turn.")
    if rotate:
        img = img.rotate(-rotate, expand=True)
    tilt = max(-10.0, min(10.0, float(tilt or 0.0)))
    if abs(tilt) >= 0.1:
        img = img.rotate(-tilt, expand=True, resample=Image.BICUBIC, fillcolor=(255, 255, 255))
    return img


def _paper(g: Image.Image) -> np.ndarray:
    """Estimate the paper's brightness everywhere, ignoring the text on it: on a reduced copy,
    a max filter removes dark strokes, then a blur smooths the result."""
    w, h = g.size
    f = max(1, int(max(w, h) / 500))
    small = g.resize((max(8, w // f), max(8, h // f)), Image.BILINEAR)
    small = small.filter(ImageFilter.MaxFilter(9)).filter(ImageFilter.MaxFilter(5))
    small = small.filter(ImageFilter.GaussianBlur(max(small.size) / 50))
    return np.asarray(small.resize((w, h), Image.BILINEAR)).astype(np.float32)


def enhance_gentle(img: Image.Image) -> Image.Image:
    """Even out lighting and shadows, then a mild contrast stretch. Greyscale, never binarised."""
    g = img.convert("L")
    arr = np.asarray(g).astype(np.float32)
    paper = _paper(g)
    lo, hi = np.percentile(paper, [2, 98])
    if hi - lo < 18 and lo > 200:
        # Already evenly lit and bright (a flatbed scan, a PDF page): there's nothing to even out,
        # and stretching or sharpening would only strengthen the scanner's noise.
        return g
    # Dividing by the paper's own brightness flattens shadows and gradients.
    flat = np.clip(arr / np.maximum(paper, 1.0) * 245.0, 0, 255)
    mixed = 0.85 * flat + 0.15 * arr
    out = Image.fromarray(mixed.astype(np.uint8), "L")
    out = ImageOps.autocontrast(out, cutoff=(0.5, 0.2))
    return out.filter(ImageFilter.UnsharpMask(radius=1.2, percent=40, threshold=2))


def process(img: Image.Image, corners, rotate: int, tilt: float, enhance: str) -> Image.Image:
    out = straighten(img, corners, rotate, tilt)
    if enhance == "gentle":
        out = enhance_gentle(out)
    elif enhance not in ("off", "", None):
        raise ScanError("Unknown enhancement.")
    return out


def png(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=False, compress_level=3)
    return buf.getvalue()
