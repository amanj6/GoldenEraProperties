"""Isolated extraction worker: `python -m app.ocr.worker <file> <kind>`.

Runs in its own process (with CPU/memory limits set by the parent where the OS
supports it) so a malformed file can't take the web server down. Prints JSON:
{"pages": [{"page": 1, "method": "pdf-text"|"ocr", "rotation": 0,
            "lines": [{"text": str, "conf": float}],
            "size": [w, h], "words": [[x0, y0, x1, y1, text, conf], ...]}]} or {"error": str}.
Word boxes are in page points for digital PDFs and in pixels for OCR (the template
reader fits its own scale, so the unit doesn't matter).
Never prints document text anywhere except that JSON on stdout.
"""
from __future__ import annotations

import io
import json
import os
import sys

MAX_PAGES = int(os.environ.get("MAX_PDF_PAGES", "8"))
MAX_PIXELS = int(os.environ.get("MAX_IMAGE_PIXELS", "40000000"))
TESSERACT = os.environ.get("TESSERACT_CMD", "tesseract")
OCR_TIMEOUT = int(os.environ.get("OCR_TIMEOUT_S", "60"))


def _ocr_image(img) -> tuple[list[dict], int, list, list]:
    import pytesseract
    from PIL import Image, ImageOps

    pytesseract.pytesseract.tesseract_cmd = TESSERACT
    img = ImageOps.exif_transpose(img).convert("L")
    # Scale small photos up and huge ones down for stable OCR.
    w, h = img.size
    long_side = max(w, h)
    if long_side < 1600:
        f = 1600 / long_side
        img = img.resize((int(w * f), int(h * f)), Image.LANCZOS)
    elif long_side > 4200:
        f = 4200 / long_side
        img = img.resize((int(w * f), int(h * f)), Image.LANCZOS)
    rotation = 0
    try:
        osd = pytesseract.image_to_osd(img, config="--psm 0", timeout=OCR_TIMEOUT)
        for line in osd.splitlines():
            if line.startswith("Rotate:"):
                rotation = int(line.split(":")[1].strip())
            if line.startswith("Orientation confidence:"):
                if float(line.split(":")[1].strip()) < 1.5:
                    rotation = 0
    except Exception:  # not enough text for orientation detection; keep as is
        rotation = 0
    if rotation:
        img = img.rotate(-rotation, expand=True)
    data = pytesseract.image_to_data(img, lang="eng", config="--psm 3", timeout=OCR_TIMEOUT,
                                     output_type=pytesseract.Output.DICT)
    lines: dict[tuple, list] = {}
    words = []
    for i, word in enumerate(data["text"]):
        if not word or not word.strip():
            continue
        conf = float(data["conf"][i])
        if conf < 0:
            continue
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
    return out, rotation, words, list(img.size)


def extract(path: str, kind: str) -> dict:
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
                lines = [{"text": t.strip(), "conf": 1.0} for t in text.splitlines() if t.strip()]
                words = [[round(w[0], 2), round(w[1], 2), round(w[2], 2), round(w[3], 2), w[4], 1.0]
                         for w in p.get_text("words")]
                pages.append({"page": p.number + 1, "method": "pdf-text", "rotation": 0, "lines": lines,
                              "size": [round(p.rect.width, 2), round(p.rect.height, 2)], "words": words})
            else:
                pix = p.get_pixmap(dpi=300)
                img = Image.open(io.BytesIO(pix.tobytes("png")))
                lines, rot, words, size = _ocr_image(img)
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
            lines, rot, words, size = _ocr_image(img.copy())
        pages.append({"page": 1, "method": "ocr", "rotation": rot, "lines": lines, "size": size, "words": words})
    return {"pages": pages}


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
        result = extract(sys.argv[1], sys.argv[2])
    except Exception as exc:  # report the type only: never echo document content
        result = {"error": f"The file couldn't be read ({type(exc).__name__}). Try another photo or enter the details manually."}
    sys.stdout.write(json.dumps(result))
