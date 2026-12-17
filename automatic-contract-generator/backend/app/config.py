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
    # An uploaded old contract (kept unchanged; renewed on a copy)
    max_contract_mb: int = field(default_factory=lambda: _int("MAX_CONTRACT_MB", 25))
    max_contract_pages: int = field(default_factory=lambda: _int("MAX_CONTRACT_PAGES", 12))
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
    # "single-computer": the secured one-computer setup (SQLite on the host's own disk, reached only
    # through the local HTTPS proxy). Empty: the standard setup (PostgreSQL in production).
    deployment: str = field(default_factory=lambda: os.environ.get("DEPLOYMENT", "").strip().lower())
    # Where `serve` listens. In the single-computer setup only the HTTPS proxy on the same computer
    # may reach the app, so it must be this computer only.
    host: str = field(default_factory=lambda: os.environ.get("HOST", "127.0.0.1"))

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
        if self.database_url.startswith("sqlite") and self.deployment == "single-computer":
            problems += self.single_computer_problems()
        elif not self.database_url.startswith("postgresql"):
            problems.append("DATABASE_URL must point to PostgreSQL in production (or, on one computer, set "
                            "DEPLOYMENT=single-computer with DATABASE_URL=sqlite:///<full path>: see docs/WINDOWS.md).")
        if "localhost" in self.public_url or "127.0.0.1" in self.public_url:
            problems.append("PUBLIC_URL is a localhost address; the iPhone cannot reach it.")
        if self.allow_registration:
            problems.append("ALLOW_REGISTRATION should be off in production (single private account).")
        if self.test_copy:
            problems.append("TEST_COPY must be off in production: it is for the local test copy only.")
        return problems

    def sqlite_path(self) -> Path | None:
        u = self.database_url
        if not u.startswith("sqlite:///") or "?" in u or ":memory:" in u:
            return None
        return Path(u[len("sqlite:///"):])

    def single_computer_problems(self) -> list[str]:
        """Extra checks for SQLite in production: the database file stays private on this computer's
        own disk and the app is reachable only through the HTTPS proxy on the same computer."""
        probs: list[str] = []
        path = self.sqlite_path()
        if path is None or not path.is_absolute():
            return ["DATABASE_URL must be sqlite:/// followed by the database file's full path (e.g. "
                    "sqlite:///C:/GoldenEra/contracts/data/app.db)."]
        if str(path).startswith(("\\\\", "//")) or str(self.data_dir).startswith(("\\\\", "//")):
            probs.append("The database must be on this computer's own disk, not a network share.")
        if self.host not in ("127.0.0.1", "::1", "localhost"):
            probs.append("HOST must be 127.0.0.1: only the HTTPS proxy on this computer may reach the app.")
        if not self.trust_proxy:
            probs.append("TRUST_PROXY must be true: HTTPS is provided by the proxy (Caddy) on this computer.")
        folder = path.parent
        if not folder.is_dir():
            probs.append(f"The database folder {folder} doesn't exist.")
        else:
            open_to = folder_open_to_others(folder)
            if open_to:
                probs.append(f"The database folder can be opened by {open_to}. Run scripts\\setup-windows.ps1 again, "
                             "or limit it to this account.")
        return probs


def folder_open_to_others(folder: Path) -> str:
    """'' when only this account (and the system) can open the folder; otherwise who else can."""
    if os.name == "nt":
        import subprocess

        try:
            out = subprocess.run(["icacls", str(folder)], capture_output=True, text=True, timeout=20).stdout
        except Exception:
            return "unknown accounts (its permissions couldn't be checked)"
        wide = ("Everyone", "BUILTIN\\Users", "Authenticated Users", "NT AUTHORITY\\INTERACTIVE")
        found = [w for w in wide if w.lower() in out.lower()]
        return ", ".join(found)
    mode = folder.stat().st_mode & 0o077
    return "other accounts on this computer" if mode else ""


settings = Settings()


def reload_settings() -> Settings:
    global settings
    settings = Settings()
    return settings
