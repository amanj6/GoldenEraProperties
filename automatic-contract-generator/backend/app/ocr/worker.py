"""Isolated extraction worker: `python -m app.ocr.worker <file> <kind>`.

Runs in its own process (with CPU/memory limits set by the parent where the OS
supports it) so a malformed file can't take the web server down. Prints JSON:
{"pages": [{"page": 1, "method": "pdf-text"|"ocr", "rotation": 0,
            "lines": [{"text": str, "conf": float}],
            "size": [w, h], "words": [[x0, y0, x1, y1, text, conf], ...]}]} or {"error": str}.
Word boxes are in page points for digital PDFs and in pixels for OCR (the template
reader fits its own scale, so the unit doesn't matter).
Only English (Latin-script) text is returned. An optional third argument "id" adds the
passport / ID-card passes (machine-readable lines).
Never prints document text anywhere except that JSON on stdout.
"""
from __future__ import annotations

import io
import json
import os
import re
import sys

MAX_PAGES = int(os.environ.get("MAX_PDF_PAGES", "8"))
MAX_PIXELS = int(os.environ.get("MAX_IMAGE_PIXELS", "40000000"))
TESSERACT = os.environ.get("TESSERACT_CMD", "tesseract")
OCR_TIMEOUT = int(os.environ.get("OCR_TIMEOUT_S", "60"))
ENGINE = os.environ.get("OCR_ENGINE", "tesseract")
LANG = os.environ.get("OCR_LANG", "en")
PADDLE_TIMEOUT = int(os.environ.get("OCR_PADDLE_TIMEOUT_S", "240"))
# Arabic text found when the "Arabic and English" option is used: for reference only.
ARABIC: list[str] = []
NOTES: list[str] = []


# --- English only ---------------------------------------------------------------------
# The app collects English (Latin-script) information only. Arabic and other scripts are removed
# from digital text, and the gibberish an English OCR model makes of Arabic print is dropped
# (low-confidence words and tokens that are mostly symbols).
_NON_LATIN = re.compile(r"[^\x00-\u024F\u2010-\u2027\u20AC]")
MIN_WORD_CONF = 45  # percent


_ARABIC = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]")


def has_arabic(text: str) -> bool:
    return bool(_ARABIC.search(text))


def english_only(text: str) -> str:
    return re.sub(r"\s{2,}", " ", _NON_LATIN.sub(" ", text)).strip()


def _plausible(word: str) -> bool:
    alnum = sum(c.isalnum() for c in word)
    return alnum > 0 and alnum / len(word) >= 0.5


# --- image preparation -----------------------------------------------------------------

def _prepare(img):
    from PIL import Image, ImageOps

    img = ImageOps.exif_transpose(img).convert("L")
    w, h = img.size
    long_side = max(w, h)
    # Small photos (ID cards) are enlarged so letters are ~30 px high; huge ones are reduced.
    target = 2400 if long_side < 2400 else min(long_side, 4200)
    if target != long_side:
        f = target / long_side
        img = img.resize((int(w * f), int(h * f)), Image.LANCZOS)
    return img


def _otsu(img) -> int:
    hist = img.histogram()
    total = sum(hist)
    sum_all = sum(i * h for i, h in enumerate(hist))
    w0 = s0 = 0
    best, thr = -1.0, 128
    for t in range(256):
        w0 += hist[t]
        if w0 == 0:
            continue
        w1 = total - w0
        if w1 == 0:
            break
        s0 += t * hist[t]
        m0, m1 = s0 / w0, (sum_all - s0) / w1
        between = w0 * w1 * (m0 - m1) ** 2
        if between > best:
            best, thr = between, t
    return thr


def _variants(img):
    """Cleaned-up versions of the page: plain contrast, and one with uneven light and shadows
    flattened then turned into clean black-on-white text."""
    from PIL import ImageChops, ImageFilter, ImageOps

    contrast = ImageOps.autocontrast(img, cutoff=1).filter(ImageFilter.UnsharpMask(radius=2, percent=120, threshold=3))
    background = img.filter(ImageFilter.GaussianBlur(max(img.size) / 60))
    flat = ImageOps.autocontrast(ImageChops.invert(ImageChops.subtract(background, img)), cutoff=1)
    thr = _otsu(flat)
    binary = flat.point(lambda v: 255 if v > thr else 0)
    return {"contrast": contrast, "flat": flat, "binary": binary}


def _rotation(img) -> int:
    import pytesseract

    try:
        osd = pytesseract.image_to_osd(img, config="--psm 0", timeout=OCR_TIMEOUT)
    except Exception:  # not enough text for orientation detection; keep as is
        return 0
    rotation, sure = 0, False
    for line in osd.splitlines():
        if line.startswith("Rotate:"):
            rotation = int(line.split(":")[1].strip())
        if line.startswith("Orientation confidence:"):
            sure = float(line.split(":")[1].strip()) >= 1.5
    return rotation if sure else 0


def _read(img, psm: int) -> tuple[list[dict], list, float, list[str]]:
    """One OCR pass. Returns lines, word boxes and a score (sum of confident English words)."""
    import pytesseract

    data = pytesseract.image_to_data(img, lang=_tess_lang(), config=f"--oem 1 --psm {psm} -c preserve_interword_spaces=1",
                                     timeout=OCR_TIMEOUT, output_type=pytesseract.Output.DICT)
    lines: dict[tuple, list] = {}
    words = []
    score = 0.0
    arabic_lines: dict[tuple, list] = {}
    for i, word in enumerate(data["text"]):
        raw = word or ""
        if LANG == "ar_en" and has_arabic(raw) and float(data["conf"][i]) >= MIN_WORD_CONF:
            key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
            arabic_lines.setdefault(key, []).append((data["left"][i], raw))
        word = english_only(raw)
        if not word:
            continue
        conf = float(data["conf"][i])
        if conf < MIN_WORD_CONF or not _plausible(word):
            continue
        score += conf / 100.0 * min(len(word), 12)
        key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
        lines.setdefault(key, []).append((data["left"][i], word, conf))
        x, y, w, h = data["left"][i], data["top"][i], data["width"][i], data["height"][i]
        words.append([x, y, x + w, y + h, word, round(conf / 100.0, 3)])
    out = []
    for key in sorted(lines):
        line_words = sorted(lines[key])
        text = " ".join(w for _, w, _ in line_words)
        conf = sum(c for *_, c in line_words) / len(line_words) / 100.0
        out.append({"text": text, "conf": round(conf, 3)})
    arabic = [" ".join(w for _, w in sorted(v, reverse=True)) for _, v in sorted(arabic_lines.items())]
    return out, words, score, arabic


def _read_mrz(img) -> list[dict]:
    """Passports and ID cards: read the machine-readable lines at the bottom with only the
    characters they can contain."""
    import pytesseract

    w, h = img.size
    out = []
    for crop in (img.crop((0, int(h * 0.55), w, h)), img):
        txt = pytesseract.image_to_string(
            crop, lang="eng", timeout=OCR_TIMEOUT,
            config="--oem 1 --psm 6 -c tessedit_char_whitelist=ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789<")
        lines = [t.strip() for t in txt.splitlines() if len(t.strip().replace(" ", "")) >= 26]
        if sum(t.count("<") for t in lines) >= 4:
            out = [{"text": t, "conf": 0.6, "mrz": True} for t in lines]
            break
    return out


def _tess_lang() -> str:
    if LANG != "ar_en":
        return "eng"
    import pytesseract

    try:
        if "ara" in pytesseract.get_languages(config=""):
            return "eng+ara"
    except Exception:
        pass
    note = "Arabic wasn't read: the Tesseract Arabic language pack isn't installed (scripts/setup-ocr adds it)."
    if note not in NOTES:
        NOTES.append(note)
    return "eng"


def _tesseract_ok() -> bool:
    import shutil

    return shutil.which(TESSERACT) is not None


def _mixed_ink(crop) -> bool:
    """True when one OCR word holds dark letters AND a separate run of only-pale letters (the
    engine joined a value and a watermark into one word). Such a word is never cut apart here:
    where the value ends would be a guess. The form reader flags it for review instead."""
    import numpy as np

    if crop.size == 0 or crop.shape[1] < 8:
        return False
    cols = crop.min(axis=0).astype(int)
    dark = cols <= 120
    pale = (cols >= 150) & (cols <= 235)  # some ink in the column, but only pale ink
    if dark.sum() < 3 or pale.sum() < 3:
        return False
    # A run of pale-only columns at least ~ one letter wide, apart from the dark ones.
    run = best = 0
    for p in pale:
        run = run + 1 if p else 0
        best = max(best, run)
    return best >= max(4, crop.shape[0] // 3) and int(cols[dark].mean()) + 70 <= int(cols[pale].mean())


def _with_ink(img, words: list) -> list:
    """Add how dark each word's ink is (0 black .. 255 white: the 10th-percentile grey inside its box)
    as a 7th item. The form reader uses it to tell a pale watermark behind a value from the value,
    and to flag values printed faintly, without dropping either just for being grey."""
    import numpy as np

    arr = np.asarray(img.convert("L"))
    h, w = arr.shape
    out = []
    for wd in words:
        x0, y0, x1, y1 = (int(round(v)) for v in wd[:4])
        crop = arr[max(0, y0):min(h, y1 + 1), max(0, x0):min(w, x1 + 1)]
        ink = int(np.percentile(crop, 10)) if crop.size else 0
        out.append(list(wd[:6]) + [ink, int(_mixed_ink(crop))])
    return out


def _ocr_image(img, hint: str = "") -> tuple[list[dict], int, list, list]:
    if ENGINE == "paddle":
        return _paddle_image(img, hint)
    import pytesseract

    pytesseract.pytesseract.tesseract_cmd = TESSERACT
    img = _prepare(img)
    rotation = _rotation(img)
    if rotation:
        # Orientation detection is sometimes wrong on cards with little text: keep the turn only
        # if the turned image actually reads better.
        from PIL import ImageOps

        quick = lambda im: _read(ImageOps.autocontrast(im, cutoff=1), 3)[2]  # noqa: E731
        turned = img.rotate(-rotation, expand=True)
        if quick(turned) > quick(img):
            img = turned
        else:
            rotation = 0
    v = _variants(img)
    # Several passes; the one that reads the most confident English text wins.
    passes = [(v["contrast"], 3), (v["binary"], 3)]
    if hint == "id":
        passes += [(v["binary"], 11), (v["contrast"], 11)]  # cards: scattered short lines
    best = None
    for im, psm in passes:
        res = _read(im, psm)
        if best is None or res[2] > best[2]:
            best = res
    lines, words, _, arabic = best
    ARABIC.extend(arabic)
    if hint == "id":
        lines = lines + _read_mrz(v["binary"])
    return lines, rotation, _with_ink(img, words), list(img.size)


def _paddle_image(img, hint: str = "") -> tuple[list[dict], int, list, list]:
    """Read one image with the PaddleOCR service. Same cleaned-up page as Tesseract gets
    (upright, sized); PaddleOCR does its own detection, so no black-and-white variants."""
    import secrets
    from multiprocessing.connection import Client

    from PIL import ImageOps

    img = _prepare(img)
    rotation = 0
    if _tesseract_ok():
        import pytesseract

        pytesseract.pytesseract.tesseract_cmd = TESSERACT
        rotation = _rotation(img)
        if rotation:
            img = img.rotate(-rotation, expand=True)
    tmp = os.path.join(os.environ.get("TMPDIR", "."), f"pp-{secrets.token_hex(10)}.png")
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as fh:
            ImageOps.autocontrast(img, cutoff=0.5).convert("RGB").save(fh, "PNG", compress_level=3)
        addr = ("127.0.0.1", int(os.environ["OCR_PADDLE_PORT"]))
        with Client(addr, authkey=bytes.fromhex(os.environ["OCR_PADDLE_KEY"])) as conn:
            conn.send_bytes(json.dumps({"image": tmp, "lang": LANG}).encode())
            if not conn.poll(PADDLE_TIMEOUT):
                raise TimeoutError("paddle")
            res = json.loads(conn.recv_bytes())
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass
    if "error" in res:
        raise RuntimeError("paddle:" + res["error"])
    lines, words = [], []
    for ln in res["lines"]:
        t = ln["text"]
        if has_arabic(t):
            if LANG == "ar_en":
                ARABIC.append(t)
            t = english_only(t)
            if not t or not _plausible(t):
                continue
        lines.append({"text": t, "conf": ln["conf"]})
    for x0, y0, x1, y1, t, c in res["words"]:
        e = english_only(t)
        if e and _plausible(e) and c * 100 >= MIN_WORD_CONF:
            words.append([x0, y0, x1, y1, e, round(float(c), 3)])
    if hint == "id" and _tesseract_ok():
        from PIL import ImageChops, ImageFilter

        background = img.filter(ImageFilter.GaussianBlur(max(img.size) / 60))
        flat = ImageOps.autocontrast(ImageChops.invert(ImageChops.subtract(background, img)), cutoff=1)
        thr = _otsu(flat)
        mrz = _read_mrz(flat.point(lambda v: 255 if v > thr else 0))
        # PaddleOCR often reads the machine-readable lines itself; Tesseract's whitelisted pass is
        # added only when PaddleOCR's version isn't there.
        if mrz and not any(ln["text"].replace(" ", "") == m["text"].replace(" ", "") for m in mrz for ln in lines):
            lines += mrz
    return lines, rotation, _with_ink(img, words), list(img.size)


def _has_image_content(page) -> bool:
    """True when part of the page is an image of some size, or many filled outline shapes
    (text converted to outlines)."""
    area = page.rect.width * page.rect.height
    for info in page.get_image_info():
        x0, y0, x1, y1 = info["bbox"]
        if (x1 - x0) * (y1 - y0) >= 0.002 * area and (x1 - x0) > 20 and (y1 - y0) > 6:
            return True
    try:
        curvy = sum(1 for d in page.get_drawings() if d.get("fill") is not None and any(it[0] == "c" for it in d["items"]))
    except Exception:
        curvy = 0
    return curvy >= 40


SMALL_PICTURE_PT = 60  # a picture at most this tall (points) holds a few lines: a pasted-in value


def _small_pictures(page) -> list | None:
    """The page's pictures as rectangles (points, with a margin, overlapping ones merged) when all
    of them are small pasted-in values; None when there's a larger picture (a scanned page under
    digital text, an ID card, a stamp) or text turned into outlines: those are read as a whole page."""
    import pymupdf

    rects: list = []
    for info in page.get_image_info():
        r = pymupdf.Rect(info["bbox"])
        if r.width < 8 or r.height < 5:  # specks and rules; a short number still counts
            continue
        if r.height > SMALL_PICTURE_PT:
            return None
        rects.append((r + (-6, -6, 6, 6)) & page.rect)
    if not rects:
        return None
    merged: list = []
    for r in sorted(rects, key=lambda r: (r.y0, r.x0)):
        for i, m in enumerate(merged):
            if m.intersects(r):
                merged[i] = m | r
                break
        else:
            merged.append(r)
    return merged


def _read_picture(crop) -> tuple[list[dict], list]:
    """One small picture on its own: its black-and-white version is worked out from the picture
    alone (so faint grey text stays dark rather than being judged against the whole page), and the
    best of the passes is chosen for this picture, not for the page."""
    from PIL import ImageOps

    pad = 24
    crop = ImageOps.expand(crop, border=pad, fill=255)
    v = _variants(crop)
    best = None
    for im, psm in ((v["contrast"], 6), (v["binary"], 6), (v["contrast"], 7), (v["binary"], 7)):
        res = _read(im, psm)
        if best is None or res[2] > best[2]:
            best = res
    lines, words, _score, arabic = best
    ARABIC.extend(arabic)
    return lines, [[x0 - pad, y0 - pad, x1 - pad, y1 - pad, *rest] for x0, y0, x1, y1, *rest in _with_ink(crop, words)]


def _ocr_beyond_text(page, hint: str) -> tuple[list[dict], list]:
    """OCR what the digital text doesn't cover. Returns lines and word boxes in page points;
    words overlapping digital text are dropped."""
    import pymupdf
    from PIL import Image, ImageDraw

    dpi = 300
    pix = page.get_pixmap(dpi=dpi)
    img = Image.open(io.BytesIO(pix.tobytes("png"))).convert("L")
    k = dpi / 72.0
    digital = [w[:4] for w in page.get_text("words")]
    draw = ImageDraw.Draw(img)
    for x0, y0, x1, y1 in digital:
        draw.rectangle([x0 * k - 2, y0 * k - 2, x1 * k + 2, y1 * k + 2], fill=255)
    pictures = _small_pictures(page) if ENGINE != "paddle" else None
    if pictures:
        # Pasted-in values: each picture is read on its own, so one value's result doesn't depend
        # on what the rest of the page looks like.
        import pytesseract

        pytesseract.pytesseract.tesseract_cmd = TESSERACT
        lines, words = [], []
        for r in pictures:
            box = (int(r.x0 * k), int(r.y0 * k), int(r.x1 * k), int(r.y1 * k))
            pl, pw = _read_picture(img.crop(box))
            lines += pl
            words += [[x0 + box[0], y0 + box[1], x1 + box[0], y1 + box[1], *rest] for x0, y0, x1, y1, *rest in pw]
        size = list(img.size)
    else:
        lines, _rot, words, size = _ocr_image(img, hint)
    if not words:
        return [], []
    f = page.rect.width / size[0]
    out = []
    for x0, y0, x1, y1, t, c, *ink in words:
        bx = (x0 * f, y0 * f, x1 * f, y1 * f)
        cx, cy = (bx[0] + bx[2]) / 2, (bx[1] + bx[3]) / 2
        if any(d[0] - 1 <= cx <= d[2] + 1 and d[1] - 1 <= cy <= d[3] + 1 for d in digital):
            continue
        # OCR confidence is kept below 1.0 so later steps can tell these words from digital ones.
        out.append([round(bx[0], 2), round(bx[1], 2), round(bx[2], 2), round(bx[3], 2), t, min(float(c), 0.99), *ink])
    del pymupdf
    return [{**ln, "conf": min(ln["conf"], 0.99)} for ln in lines], out


def extract(path: str, kind: str, hint: str = "") -> dict:
    pages = []
    if kind == "pdf":
        import pymupdf
        from PIL import Image

        doc = pymupdf.open(path, filetype="pdf")
        if doc.needs_pass or doc.is_encrypted:
            return {"error": "This PDF is password-protected. Remove the password or upload a photo instead."}
        if doc.page_count > MAX_PAGES:
            return {"error": f"This PDF has {doc.page_count} pages; the limit is {MAX_PAGES}. Upload only the pages you need."}
        for p in doc:
            text = p.get_text("text") or ""
            if len(text.strip()) >= 40:
                # Digital text is read exactly; "conf" here is the read quality, not how sure
                # we are that a value belongs to a field (that is decided by the parser).
                lines = [{"text": e, "conf": 1.0} for t in text.splitlines() if (e := english_only(t))]
                words = [[round(w[0], 2), round(w[1], 2), round(w[2], 2), round(w[3], 2), e, 1.0]
                         for w in p.get_text("words") if (e := english_only(w[4]))]
                method = "pdf-text"
                # A mixed page: digital text plus values that are pictures (a scanned page under
                # typed text, pasted-in values, stamps) or text turned into outlines. The digital
                # words are masked out and only what's left is read with OCR.
                if _has_image_content(p):
                    extra_lines, extra_words = _ocr_beyond_text(p, hint)
                    if extra_words:
                        lines += extra_lines
                        words += extra_words
                        method = "pdf-text+ocr"
                pages.append({"page": p.number + 1, "method": method, "rotation": 0, "lines": lines,
                              "size": [round(p.rect.width, 2), round(p.rect.height, 2)], "words": words})
            else:
                pix = p.get_pixmap(dpi=300)
                img = Image.open(io.BytesIO(pix.tobytes("png")))
                lines, rot, words, size = _ocr_image(img, hint)
                pages.append({"page": p.number + 1, "method": "ocr", "rotation": rot, "lines": lines,
                              "size": size, "words": words})
        doc.close()
    else:
        from PIL import Image

        Image.MAX_IMAGE_PIXELS = MAX_PIXELS
        with Image.open(path) as img:
            img.verify()
        with Image.open(path) as img:
            if img.width * img.height > MAX_PIXELS:
                return {"error": "The photo is too large. Take it at a lower resolution."}
            frames = getattr(img, "n_frames", 1)
            if frames > 1:
                return {"error": "Animated or multi-frame images aren't supported."}
            lines, rot, words, size = _ocr_image(img.copy(), hint)
        pages.append({"page": 1, "method": "ocr", "rotation": rot, "lines": lines, "size": size, "words": words})
    out = {"pages": pages, "engine": ENGINE}
    if ARABIC:
        out["arabic"] = ARABIC[:200]
    if NOTES:
        out["engine_note"] = " ".join(NOTES)
    return out


def _limit_resources() -> None:
    try:
        import resource

        resource.setrlimit(resource.RLIMIT_CPU, (OCR_TIMEOUT * 3, OCR_TIMEOUT * 3))
        if sys.platform.startswith("linux"):
            resource.setrlimit(resource.RLIMIT_AS, (2_500_000_000, 2_500_000_000))
    except Exception:
        pass


if __name__ == "__main__":
    _limit_resources()
    try:
        result = extract(sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else "")
    except TimeoutError:
        result = {"error": "PaddleOCR took too long with this document. Try again, or choose Tesseract under Settings > Advanced.",
                  "paddle_failed": True}
    except Exception as exc:  # report the type only: never echo document content
        result = {"error": f"The file couldn't be read ({type(exc).__name__}). Try another photo or enter the details manually."}
        if ENGINE == "paddle":
            result["paddle_failed"] = True
    sys.stdout.write(json.dumps(result))
