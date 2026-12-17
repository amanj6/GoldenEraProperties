"""The native (Windows/Mac) start reads .env without overriding what's already set."""
import os

from app import envfile


def test_parse_and_load(tmp_path, monkeypatch):
    text = ("# comment\nAPP_ENV=production\nPUBLIC_URL=\"https://192.168.1.50\"\n"
            "TESSERACT_CMD=C:\\Program Files\\Tesseract-OCR\\tesseract.exe\n"
            "OCR_DEFAULT_ENGINE=tesseract   # change later\nexport SESSION_DAYS=30\nnot a line\nEMPTY=\n")
    got = envfile.parse(text)
    assert got["PUBLIC_URL"] == "https://192.168.1.50"
    assert got["TESSERACT_CMD"] == "C:\\Program Files\\Tesseract-OCR\\tesseract.exe"
    assert got["OCR_DEFAULT_ENGINE"] == "tesseract" and got["SESSION_DAYS"] == "30" and got["EMPTY"] == ""
    f = tmp_path / ".env"
    f.write_text("SESSION_DAYS=30\nMAX_PDF_PAGES=4\n", encoding="utf-8")
    monkeypatch.setenv("ENV_FILE", str(f))
    monkeypatch.setenv("SESSION_DAYS", "7")
    monkeypatch.delenv("MAX_PDF_PAGES", raising=False)
    assert envfile.load() == ["MAX_PDF_PAGES"]
    assert os.environ["SESSION_DAYS"] == "7"  # already set: kept
    monkeypatch.delenv("MAX_PDF_PAGES")
