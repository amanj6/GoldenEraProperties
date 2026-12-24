"""Paths and defaults. Everything the app stores lives under DATA_DIR (an obvious
folder next to the app called ``data``), except the optional Cloudflare token which
is kept in the user's private settings folder outside the project."""
from __future__ import annotations

import hashlib
import os
import sys
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parent.parent
STATIC_DIR = APP_ROOT / "static"
FONT_DIR = STATIC_DIR / "fonts"
DEFAULT_LOGO = STATIC_DIR / "defaults" / "golden-era-logo.png"

DATA_DIR = Path(os.environ.get("GEP_DATA_DIR", APP_ROOT / "data")).resolve()

# True only inside the phone's offline engine (the same Python code running in the
# phone's browser while the laptop is off). See app/phone.py.
PHONE_MODE = os.environ.get("GEP_PHONE") == "1"

# Milestone 2A, first increment: one screen to check and approve a one-picture developer deal.
# Off unless this is set before the app starts; it is not a setting, so it never travels with a
# backup or to the phone. It stays off for daily use until Milestone 2B is accepted.
SINGLE_FLYER_DEALS = os.environ.get("GEP_SINGLE_FLYER_DEALS") == "1"

# Stage 1a of flyer reading: the deal's details (price, payment plan, conditions) and the offline half of reading
# them from the picture. Needs the switch above as well. It cannot switch on any AI: the app has no reader.
FLYER_READING = os.environ.get("GEP_FLYER_READING") == "1"

# Milestone 2B: Golden Era's own advert permits, their QR codes and the clean advert. Needs SINGLE_FLYER_DEALS as well.
# A deal started with it keeps the permit rule for good, also when this is switched off again.
DEAL_PERMITS = os.environ.get("GEP_DEAL_PERMITS") == "1"
# Allows sample permits, for a demonstration in a separate data folder. Refused in the app's normal data folder.
PERMIT_DEMO = os.environ.get("GEP_PERMIT_DEMO") == "1"
# Milestone 2C: more advert designs, the artwork library and marked-area clean-up. For developer deals it needs both deal
# switches above as well. It cannot switch on any AI or spending: the web app never sends a request.
CREATIVE_DESIGN = os.environ.get("GEP_CREATIVE_DESIGN") == "1"


def secrets_dir() -> Path:
    """Private, per-Windows-user folder for the optional Cloudflare token."""
    override = os.environ.get("GEP_SECRETS_DIR")
    if override:
        return Path(override)
    if sys.platform.startswith("win"):
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
        return base / "GoldenEraPoster"
    return Path.home() / ".config" / "golden-era-poster"


def ai_trial_dir() -> Path:
    """Milestone 1A: the OpenAI spending ledger and every trial result. Deliberately outside
    DATA_DIR, so it is never in backups, the phone snapshot, sync, Today, Saved posts or
    downloads, and a restored backup can never roll the ledger back or lose a reservation."""
    override = os.environ.get("GEP_AI_TRIAL_DIR")
    return Path(override) if override else secrets_dir() / "ai-trial"


def data_folder_mark() -> str:
    """A fingerprint of where this app keeps its data (the folder's place, not its contents), so that a request can remember it."""
    return hashlib.sha256(str(DATA_DIR.resolve()).encode()).hexdigest()[:24]


def data_path(*parts: str) -> Path:
    p = DATA_DIR.joinpath(*parts)
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


SUBDIRS = ["originals", "assets", "exports", "previews", "cache", "backgrounds", "backups"]


def ensure_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    for d in SUBDIRS:
        (DATA_DIR / d).mkdir(exist_ok=True)


PORT = int(os.environ.get("GEP_PORT", "8765"))

# Upload limits
MAX_UPLOAD_BYTES = 15 * 1024 * 1024
MAX_IMAGE_PIXELS = 40_000_000  # ~ 6300 x 6300
MAX_STORED_EDGE = 4000          # originals larger than this are kept, working copy is reduced
ALLOWED_TYPES = {"JPEG", "PNG", "WEBP"}

EXPORT_SIZES = {"portrait": (1080, 1350), "square": (1080, 1080)}

DEFAULT_SETTINGS = {
    "company_name": "Golden Era Properties LLC",
    "company_short": "Golden Era Properties",
    "city": "Dubai",
    "phone": "+971 50 150 8601",
    "email": "info@goldeneraproperties.com",
    "website": "https://goldeneraproperties.com",
    "onboarding_done": False,
    "news_fresh_days": 14,
    "news_timeout_seconds": 8,
    "news_sources_enabled": {},      # adapter id -> bool (overrides adapter default)
    "ranking_weights": {"relevance": 1.0, "recency": 1.0, "trust": 0.6, "novelty": 0.8},
    "audience_notes": "",
    "customer_questions": "",
    "preferred_areas": "",
    "ai_daily_cap": 8,
    "ai_max_per_action": 4,
    "ai_auto_generate": False,
    # Milestone 1A (optional OpenAI, off by default). openai_enabled allows new paid work to be
    # reserved; openai_live is the laptop half of the two live switches (GEP_OPENAI_LIVE=1 is the
    # other). Live work is additionally refused in code until separately authorised.
    "openai_enabled": False,
    "openai_live": False,
    "export_format": "png",
    # Brand look: suggestions use only these colour schemes (others stay in the editor)
    "signature_palettes": ["navy_gold", "burgundy_cream", "sand_charcoal", "slate_cream", "charcoal_gold"],
    "orn": "",                 # RERA office registration number, shown small in the footer when set
    "whatsapp": "",            # number for "Scan to chat on WhatsApp" (empty = no WhatsApp code)
    "google_review_url": "",   # link for "Read our reviews on Google"
    "show_whatsapp_qr": False, # WhatsApp QR corner on single posters (end slides always get it)
}
