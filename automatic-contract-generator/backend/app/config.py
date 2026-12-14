"""Settings, read from environment variables (see .env.example).

Nothing secret lives in source. In production the app refuses to start when an
unsafe setting is detected (see `production_problems`).
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def _bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    return int(raw) if raw not in (None, "") else default


@dataclass
class Settings:
    env: str = field(default_factory=lambda: os.environ.get("APP_ENV", "development"))
    database_url: str = field(
        default_factory=lambda: os.environ.get("DATABASE_URL", "")
    )
    data_dir: Path = field(
        default_factory=lambda: Path(os.environ.get("DATA_DIR", str(BASE_DIR.parent.parent / "data")))
    )
    # Public origin, e.g. https://contracts.example.com. Used for reset links and
    # to decide whether cookies are marked Secure.
    public_url: str = field(default_factory=lambda: os.environ.get("PUBLIC_URL", "http://localhost:8000"))
    # Registration: the very first account can always be created (one-time setup).
    # After that, new sign-ups are refused unless this is switched on.
    allow_registration: bool = field(default_factory=lambda: _bool("ALLOW_REGISTRATION", False))
    # The local test copy (scripts/test-copy.sh): shows a banner, never for real data.
    test_copy: bool = field(default_factory=lambda: _bool("TEST_COPY", False))
    session_days: int = field(default_factory=lambda: _int("SESSION_DAYS", 180))
    # Uploads
    max_upload_mb: int = field(default_factory=lambda: _int("MAX_UPLOAD_MB", 15))
    max_files_per_upload: int = field(default_factory=lambda: _int("MAX_FILES_PER_UPLOAD", 6))
    max_pdf_pages: int = field(default_factory=lambda: _int("MAX_PDF_PAGES", 8))
    max_image_pixels: int = field(default_factory=lambda: _int("MAX_IMAGE_PIXELS", 40_000_000))
    tesseract_cmd: str = field(default_factory=lambda: os.environ.get("TESSERACT_CMD", "tesseract"))
    ocr_timeout_s: int = field(default_factory=lambda: _int("OCR_TIMEOUT_S", 60))
    # Reading engines. Tesseract is the initial default; PaddleOCR is optional (scripts/setup-ocr) and
    # can be switched off here without a code change if it causes problems.
    ocr_default_engine: str = field(default_factory=lambda: os.environ.get("OCR_DEFAULT_ENGINE", "tesseract"))
    ocr_paddle_enabled: bool = field(default_factory=lambda: _bool("OCR_PADDLE_ENABLED", False))
    # Python interpreter of the separate environment PaddleOCR is installed in (empty: this one).
    ocr_paddle_python: str = field(default_factory=lambda: os.environ.get("OCR_PADDLE_PYTHON", ""))
    ocr_models_dir: Path = field(
        default_factory=lambda: Path(os.environ.get("OCR_MODELS_DIR", str(BASE_DIR.parent.parent / "data" / "ocr-models")))
    )
    ocr_paddle_timeout_s: int = field(default_factory=lambda: _int("OCR_PADDLE_TIMEOUT_S", 240))
    # PaddleOCR frees its memory after this many idle minutes.
    ocr_idle_minutes: int = field(default_factory=lambda: _int("OCR_IDLE_MINUTES", 10))
    # Email (password reset). Optional; without it, see README "Password reset".
    smtp_host: str = field(default_factory=lambda: os.environ.get("SMTP_HOST", ""))
    smtp_port: int = field(default_factory=lambda: _int("SMTP_PORT", 587))
    smtp_user: str = field(default_factory=lambda: os.environ.get("SMTP_USER", ""))
    smtp_password: str = field(default_factory=lambda: os.environ.get("SMTP_PASSWORD", ""))
    smtp_from: str = field(default_factory=lambda: os.environ.get("SMTP_FROM", ""))
    # Set when TLS is terminated by a proxy in front of the app (Caddy, Tailscale Serve).
    trust_proxy: bool = field(default_factory=lambda: _bool("TRUST_PROXY", False))

    @property
    def is_production(self) -> bool:
        return self.env == "production"

    @property
    def secure_cookies(self) -> bool:
        return self.public_url.startswith("https://")

    @property
    def db_url(self) -> str:
        if self.database_url:
            return self.database_url
        self.data_dir.mkdir(parents=True, exist_ok=True)
        return f"sqlite:///{self.data_dir / 'app.db'}"

    @property
    def tmp_dir(self) -> Path:
        p = self.data_dir / "tmp"
        p.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(p, 0o700)
        except OSError:
            pass
        return p

    @property
    def dev_mail_dir(self) -> Path:
        p = self.data_dir / "dev-mail"
        p.mkdir(parents=True, exist_ok=True)
        return p

    def production_problems(self) -> list[str]:
        """Checks that must pass before the app runs with APP_ENV=production."""
        problems: list[str] = []
        if not self.public_url.startswith("https://"):
            problems.append("PUBLIC_URL must start with https:// (iPhone camera and secure cookies need HTTPS).")
        if not self.database_url.startswith("postgresql"):
            problems.append("DATABASE_URL must point to PostgreSQL in production.")
        if "localhost" in self.public_url or "127.0.0.1" in self.public_url:
            problems.append("PUBLIC_URL is a localhost address; the iPhone cannot reach it.")
        if self.allow_registration:
            problems.append("ALLOW_REGISTRATION should be off in production (single private account).")
        if self.test_copy:
            problems.append("TEST_COPY must be off in production: it is for the local test copy only.")
        return problems


settings = Settings()


def reload_settings() -> Settings:
    global settings
    settings = Settings()
    return settings
