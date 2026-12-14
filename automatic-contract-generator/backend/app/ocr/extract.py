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


def sniff(head: bytes) -> str | None:
    for sig, kind in SIGNATURES.items():
        if head.startswith(sig):
            return kind
    return None


def check_upload(content: bytes, declared_name: str) -> str:
    s = config.settings
    if not content:
        raise UploadRejected("The file is empty.")
    if len(content) > s.max_upload_mb * 1024 * 1024:
        raise UploadRejected(f"The file is larger than {s.max_upload_mb} MB. Use a smaller photo or fewer pages.")
    kind = sniff(content[:16])
    if kind is None:
        lower = (declared_name or "").lower()
        if lower.endswith((".heic", ".heif")):
            raise UploadRejected("HEIC photos aren't supported. On iPhone, use 'Take photo' in this app, or set "
                                 "Camera > Formats > Most Compatible.")
        raise UploadRejected("Only PDF, JPEG and PNG files are accepted.")
    if kind == "pdf" and b"/JavaScript" in content[:2_000_000] and b"/OpenAction" in content[:2_000_000]:
        raise UploadRejected("This PDF contains active content and was refused. Print it to a new PDF or take a photo.")
    return kind


def safe_display_name(name: str) -> str:
    base = os.path.basename(name or "document")
    cleaned = "".join(c if c.isalnum() or c in " ._-()" else "_" for c in base).strip() or "document"
    return cleaned[:80]


def run_extraction(content: bytes, kind: str, hint: str = "") -> dict:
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
            "PYTHONPATH": str(Path(config.BASE_DIR).parent),
        }
        if "TESSDATA_PREFIX" in os.environ:
            env["TESSDATA_PREFIX"] = os.environ["TESSDATA_PREFIX"]
        try:
            proc = subprocess.run(
                [sys.executable, "-m", "app.ocr.worker", str(tmp), "pdf" if kind == "pdf" else "image", hint],
                capture_output=True, timeout=s.ocr_timeout_s * (s.max_pdf_pages if kind == "pdf" else 2) * 2 + 30,
                env=env, cwd=str(Path(config.BASE_DIR).parent),
            )
        except subprocess.TimeoutExpired:
            return {"error": "Reading the document took too long. Try a clearer photo, fewer pages, or type the details."}
        if proc.returncode != 0 or not proc.stdout:
            return {"error": "The document couldn't be read. Try another photo or enter the details manually."}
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
