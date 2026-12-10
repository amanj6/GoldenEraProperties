"""Real Dubai photos used as poster backgrounds. They live in the visible
``photos`` folder next to the app:

* photos/landmarks/  - bundled photos of Dubai landmarks from Wikimedia Commons, only
  CC0, public domain or CC BY (no share-alike). credits.json lists the photographer
  and licence of each; CC BY photos are credited on the poster and in the caption.
* photos/my-photos/  - your own pictures. Put JPG/PNG/WEBP files here, optionally in
  a sub-folder named after the area (e.g. "Dubai Marina"). They are picked up
  automatically and need no credit line.
"""
from __future__ import annotations

import json
import os
import random
import re
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageOps

from .. import config

PHOTOS_ROOT = config.APP_ROOT / "photos"
LANDMARK_DIR = PHOTOS_ROOT / "landmarks"
MANIFEST = LANDMARK_DIR / "credits.json"
MY_DIR = Path(os.environ.get("GEP_MY_PHOTOS_DIR") or PHOTOS_ROOT / "my-photos")
MY_PREFIX = "my--"
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp"}
WORKING_SHORT_SIDE = 1600

# Words in a headline or topic -> photo tags, most specific first.
KEYWORDS = [
    (r"\bpalm\b|palm jumeirah", "palm"),
    (r"\bjbr\b|jumeirah beach residence", "jbr"),
    (r"\bmarina\b", "marina"),
    (r"business bay", "business-bay"),
    (r"creek harbour", "creek"),
    (r"\bcreek\b|deira|bur dubai|al maktoum bridge|\bbridge", "creek"),
    (r"\bdifc\b|financial centre", "difc"),
    (r"downtown|burj khalifa|dubai mall|opera", "downtown"),
    (r"sheikh zayed|\bszr\b", "szr"),
    (r"\bmetro\b|\brta\b|blue line|\broad|transport|infrastructure", "szr"),
    (r"museum of the future", "museum"),
    (r"canal", "canal"),
    (r"heritage|al fahidi|old dubai", "heritage"),
    (r"villa|townhouse|family|community|communities|emirates hills|dubai hills|golf", "community"),
    (r"waterfront|beach|sea view|seafront", "beach"),
    (r"yacht|lifestyle", "lifestyle"),
    (r"investor|investment|yield|price|prices|transactions|sales|market", "market"),
]


@lru_cache(maxsize=1)
def _manifest() -> dict:
    return json.loads(MANIFEST.read_text("utf-8"))


def _my_id(rel: str) -> str:
    return MY_PREFIX + re.sub(r"[^a-z0-9]+", "-", rel.lower()).strip("-")


def my_photos() -> list[dict]:
    """The user's own photos, re-read each time so new files appear without a restart."""
    out = []
    if not MY_DIR.exists():
        return out
    for f in sorted(MY_DIR.rglob("*")):
        if not f.is_file() or f.suffix.lower() not in IMAGE_EXT or f.name.startswith("."):
            continue
        rel = f.relative_to(MY_DIR).as_posix()
        folder = f.parent.name if f.parent != MY_DIR else ""
        words = f"{folder} {f.stem}".replace("_", " ").replace("-", " ")
        tags = ["own"] + tags_for_text(words)
        title = folder or f.stem.replace("_", " ").replace("-", " ")
        out.append({"id": _my_id(rel), "title": title, "area": folder, "tags": tags, "focus": [0.5, 0.5],
                    "night": False, "author": "Golden Era Properties", "license": "Own photo",
                    "license_url": "", "source_url": "", "source": "Own photo", "file": str(f), "own": True})
    return out


def all_photos() -> list[dict]:
    return my_photos() + _manifest()["photos"]


def get(photo_id: str) -> dict | None:
    return next((p for p in all_photos() if p["id"] == photo_id), None)


def path(photo_id: str) -> Path | None:
    p = get(photo_id)
    if not p:
        return None
    f = Path(p["file"]) if p.get("own") else LANDMARK_DIR / f"{p['id']}.jpg"
    root = MY_DIR if p.get("own") else LANDMARK_DIR
    try:
        f.resolve().relative_to(root.resolve())
    except ValueError:
        return None
    return f if f.exists() else None


@lru_cache(maxsize=12)
def _load(f: str, mtime: float) -> Image.Image:
    im = Image.open(f)
    im = ImageOps.exif_transpose(im).convert("RGB")
    scale = WORKING_SHORT_SIDE / min(im.size)
    if scale < 1:
        im = im.resize((round(im.width * scale), round(im.height * scale)), Image.LANCZOS)
    return im


def load(photo_id: str) -> Image.Image | None:
    f = path(photo_id)
    if not f:
        return None
    try:
        return _load(str(f), f.stat().st_mtime)
    except Exception:
        return None


def thumb_bytes(photo_id: str, width: int = 360) -> bytes | None:
    im = load(photo_id)
    if im is None:
        return None
    import io
    t = im.copy()
    t.thumbnail((width, width))
    b = io.BytesIO()
    t.save(b, "JPEG", quality=80)
    return b.getvalue()


def needs_credit(p: dict) -> bool:
    if p.get("own"):
        return False
    lic = (p.get("license") or "").upper()
    return lic.startswith("CC BY")


def credit_line(p: dict) -> str | None:
    if p.get("own"):
        return None
    if needs_credit(p):
        return f"Photo: {p['author']} · {p['license']} · Wikimedia Commons"
    return f"Photo: {p['author']} ({p['license']})"


def caption_credit(p: dict) -> str | None:
    if p.get("own"):
        return None
    if needs_credit(p):
        return (f"Photo: {p['title']} by {p['author']}, {p['license']} ({p['license_url']}), "
                f"via Wikimedia Commons – cropped, text added.")
    return f"Photo: {p['title']} by {p['author']} ({p['license']}), via Wikimedia Commons."


def tags_for_text(text: str) -> list[str]:
    t = (text or "").lower()
    out = []
    for pat, tag in KEYWORDS:
        if re.search(pat, t) and tag not in out:
            out.append(tag)
    return out


CATEGORY_TAGS = {
    "company": ["company", "skyline"],
    "education": ["education", "downtown", "business-bay"],
    "location": ["lifestyle", "skyline"],
    "market": ["market", "investor"],
    "news": ["market", "skyline"],
    "developer": ["offplan", "skyline"],
}


def choose(text: str, category: str | None, rng: random.Random, avoid: set[str] | None = None,
           night_ok: bool = True) -> dict:
    """Best matching landmark photo for a headline/topic, avoiding ones already used."""
    avoid = avoid or set()
    wanted = tags_for_text(text)
    pool = [p for p in all_photos() if p["id"] not in avoid and (night_ok or not p.get("night"))] or all_photos()
    for tag in wanted:
        hits = [p for p in pool if tag in p["tags"]]
        own = [p for p in hits if p.get("own")]
        if own or hits:
            return rng.choice(own or hits)
    for tag in CATEGORY_TAGS.get(category or "", []):
        hits = [p for p in pool if tag in p["tags"]]
        if hits:
            return rng.choice(hits)
    return rng.choice(pool)


def public_list() -> list[dict]:
    keys = ("id", "title", "area", "tags", "author", "license", "license_url", "source_url", "night", "own")
    return [{k: p.get(k) for k in keys} for p in all_photos()]
