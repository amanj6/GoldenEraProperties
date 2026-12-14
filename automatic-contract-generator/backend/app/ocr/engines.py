"""Which reading engine to use for a scan.

Tesseract is the initial default. PaddleOCR is optional: it is used only when installed,
switched on (OCR_PADDLE_ENABLED=true) and chosen, either as the server default
(OCR_DEFAULT_ENGINE=paddle) or under Settings > Advanced. If it isn't available, Tesseract reads
the document instead and the user is told why in one line. Only one engine runs per scan.
"""
from __future__ import annotations

from .. import config
from .extract import ocr_available


def paddle_status() -> tuple[bool, str]:
    s = config.settings
    if not s.ocr_paddle_enabled:
        return False, "PaddleOCR is switched off on this computer."
    from . import paddle_client

    return paddle_client.available()


def choose(requested: str) -> tuple[str | None, str]:
    """Returns (engine, note). engine is None when nothing can read documents."""
    s = config.settings
    want = requested if requested in ("tesseract", "paddle") else s.ocr_default_engine
    if want not in ("tesseract", "paddle"):
        want = "tesseract"
    if want == "paddle":
        ok, why = paddle_status()
        if ok:
            return "paddle", ""
        if ocr_available():
            return "tesseract", f"{why} Read with Tesseract instead."
        return None, f"{why} Tesseract isn't installed either. You can still type everything in."
    if ocr_available():
        return "tesseract", ""
    ok, _ = paddle_status()
    if ok:
        return "paddle", "Tesseract isn't installed; read with PaddleOCR instead."
    return None, "Text recognition (Tesseract) isn't installed on the server. You can still type everything in manually."


def summary() -> dict:
    """For Settings > Advanced: what's installed and which engine is the default."""
    ok, why = paddle_status()
    return {"default": config.settings.ocr_default_engine if config.settings.ocr_default_engine in ("tesseract", "paddle")
            else "tesseract", "tesseract": ocr_available(), "paddle": ok, "paddle_note": "" if ok else why}
