"""Upload checks and the call into the isolated extraction worker.

* Only PDF, JPEG and PNG are accepted, checked by file signature (not by name
  or browser-declared type). Size, page count and pixel limits apply.
* The upload is written under a random name in a private temp folder, never
  under the user's filename, and deleted as soon as extraction ends,
  successful or not.
* Processing happens on this server only. Nothing is sent to an outside
  OCR or AI service.
"""
from __future__ import annotations

import json
import os
import secrets
import subprocess
import sys
from pathlib import Path

from .. import config

SIGNATURES = {
    b"%PDF-": "pdf",
    b"\xff\xd8\xff": "jpeg",
    b"\x89PNG\r\n\x1a\n": "png",
}


class UploadRejected(Exception):
    pass


_HEIF_BRANDS = {b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"mif1", b"msf1", b"avif"}

HEIC_MESSAGE = ("This is an iPhone HEIC photo, which can't be read here. Either: on the iPhone, choose the photo "
                "with 'Take photo' or from Photos in this app (it's converted automatically), or set Settings > "
                "Camera > Formats > Most Compatible; or on Windows, open it in Photos and use Save as / Export "
                "as JPEG, then upload the JPEG.")


def sniff(head: bytes) -> str | None:
    for sig, kind in SIGNATURES.items():
        if head.startswith(sig):
            return kind
    if head[4:8] == b"ftyp" and head[8:12] in _HEIF_BRANDS:
        return "heic"
    return None


def check_upload(content: bytes, declared_name: str) -> str:
    s = config.settings
    if not content:
        raise UploadRejected("The file is empty.")
    if len(content) > s.max_upload_mb * 1024 * 1024:
        raise UploadRejected(f"The file is larger than {s.max_upload_mb} MB. Use a smaller photo or fewer pages.")
    kind = sniff(content[:16])
    if kind == "heic" or (kind is None and (declared_name or "").lower().endswith((".heic", ".heif"))):
        raise UploadRejected(HEIC_MESSAGE)
    if kind is None:
        raise UploadRejected("Only PDF, JPEG and PNG files are accepted. Save the file as PDF or JPEG, or take a "
                             "photo instead.")
    if kind == "pdf" and b"/JavaScript" in content[:2_000_000] and b"/OpenAction" in content[:2_000_000]:
        raise UploadRejected("This PDF contains active content and was refused. Print it to a new PDF or take a photo.")
    return kind


def safe_display_name(name: str) -> str:
    base = os.path.basename(name or "document")
    cleaned = "".join(c if c.isalnum() or c in " ._-()" else "_" for c in base).strip() or "document"
    return cleaned[:80]


def run_extraction(content: bytes, kind: str, hint: str = "", lang: str = "en", engine: str = "tesseract") -> dict:
    """Read one file in the isolated worker. With engine "paddle", the PaddleOCR service is
    used for photos and scanned pages; if it can't be used or fails, Tesseract reads the
    document instead (when installed) and the result says so."""
    note = ""
    if engine == "paddle":
        from . import paddle_client

        ep = paddle_client.endpoint()
        if isinstance(ep, str):
            if not ocr_available():
                return {"error": ep + " You can still type the details in."}
            note, engine = ep + " Read with Tesseract instead.", "tesseract"
        else:
            res = _run_worker(content, kind, hint, lang, "paddle", ep)
            if not res.get("paddle_failed"):
                return res
            paddle_client.stop()  # started fresh next time
            if not ocr_available():
                return res
            note, engine = "PaddleOCR couldn't read this document, so Tesseract read it instead.", "tesseract"
    res = _run_worker(content, kind, hint, lang, engine, None)
    if note and "error" not in res:
        res["engine_note"] = (note + " " + res.get("engine_note", "")).strip()
    return res


def _run_worker(content: bytes, kind: str, hint: str, lang: str, engine: str, ep) -> dict:
    s = config.settings
    tmp = s.tmp_dir / f"up-{secrets.token_hex(12)}.{ 'pdf' if kind == 'pdf' else 'img'}"
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as fh:
            fh.write(content)
        env = {
            "PATH": os.environ.get("PATH", ""),
            "MAX_PDF_PAGES": str(s.max_pdf_pages),
            "MAX_IMAGE_PIXELS": str(s.max_image_pixels),
            "TESSERACT_CMD": s.tesseract_cmd,
            "OCR_TIMEOUT_S": str(s.ocr_timeout_s),
            "OMP_THREAD_LIMIT": "2",
            "LANG": "C.UTF-8",
            "LC_ALL": "C.UTF-8",
            "PYTHONUTF8": "1",
            "PYTHONIOENCODING": "utf-8",
            # pytesseract's own scratch images go to the app's private (0700) temp folder.
            "TMPDIR": str(s.tmp_dir),
            "TEMP": str(s.tmp_dir),
            "TMP": str(s.tmp_dir),
            "PYTHONPATH": str(Path(config.BASE_DIR).parent),
            "OCR_LANG": lang if lang in ("en", "ar_en") else "en",
            "OCR_ENGINE": engine,
        }
        for k in ("SYSTEMROOT", "SystemRoot", "WINDIR"):
            if k in os.environ:
                env[k] = os.environ[k]
        if ep is not None:
            (_host, port), key = ep
            env["OCR_PADDLE_PORT"] = str(port)
            env["OCR_PADDLE_KEY"] = key
            env["OCR_PADDLE_TIMEOUT_S"] = str(s.ocr_paddle_timeout_s)
        if "TESSDATA_PREFIX" in os.environ:
            env["TESSDATA_PREFIX"] = os.environ["TESSDATA_PREFIX"]
        app_tess = s.ocr_models_dir / "tessdata"
        if (app_tess / "eng.traineddata").exists():
            env["TESSDATA_PREFIX"] = str(app_tess)  # the app's own copy, with the Arabic pack
        per_page = s.ocr_paddle_timeout_s if engine == "paddle" else s.ocr_timeout_s * 2
        try:
            proc = subprocess.run(
                [sys.executable, "-m", "app.ocr.worker", str(tmp), "pdf" if kind == "pdf" else "image", hint],
                capture_output=True, timeout=per_page * (s.max_pdf_pages if kind == "pdf" else 1) + 60,
                env=env, cwd=str(Path(config.BASE_DIR).parent),
            )
        except subprocess.TimeoutExpired:
            return {"error": "Reading the document took too long. Try a clearer photo, fewer pages, or type the details.",
                    "paddle_failed": engine == "paddle"}
        if proc.returncode != 0 or not proc.stdout:
            return {"error": "The document couldn't be read. Try another photo or enter the details manually.",
                    "paddle_failed": engine == "paddle"}
        try:
            return json.loads(proc.stdout.decode("utf-8"))
        except ValueError:
            return {"error": "The document couldn't be read. Try another photo or enter the details manually."}
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


def ocr_available() -> bool:
    import shutil

    return shutil.which(config.settings.tesseract_cmd) is not None
