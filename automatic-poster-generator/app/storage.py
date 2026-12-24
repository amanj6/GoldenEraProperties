"""Safe handling of uploaded images and generated files."""
from __future__ import annotations

import io
import re
import unicodedata
from datetime import date
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

from . import config, db

Image.MAX_IMAGE_PIXELS = config.MAX_IMAGE_PIXELS


class UploadError(ValueError):
    """Raised with a polite, plain-English message for the user."""


def slugify(text: str, max_len: int = 40) -> str:
    text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode()
    text = re.sub(r"[^a-zA-Z0-9]+", "-", text).strip("-").lower()
    return (text[:max_len].rstrip("-")) or "post"


def export_filename(title: str, post_id: str, ext: str = "png") -> str:
    return f"golden-era_{date.today().isoformat()}_{slugify(title)}_{post_id[:6]}.{ext}"


def read_upload(data: bytes) -> Image.Image:
    """Validate bytes as a JPG/PNG/WEBP image and return an upright RGB/RGBA image."""
    if not data:
        raise UploadError("The file was empty. Please choose a photo or image file.")
    if len(data) > config.MAX_UPLOAD_BYTES:
        mb = config.MAX_UPLOAD_BYTES // (1024 * 1024)
        raise UploadError(f"That file is too large. Please use an image smaller than {mb} MB.")
    try:
        probe = Image.open(io.BytesIO(data))
        fmt = probe.format
        probe.verify()
    except Image.DecompressionBombError:
        raise UploadError("That image is too large (too many pixels). Please use a smaller image.")
    except (UnidentifiedImageError, OSError, SyntaxError):
        raise UploadError("Sorry, that file is not a picture this app can read. Please use JPG, PNG or WEBP.")
    if fmt not in config.ALLOWED_TYPES:
        raise UploadError("Please use a JPG, PNG or WEBP image.")
    im = Image.open(io.BytesIO(data))
    im.load()
    im = ImageOps.exif_transpose(im)  # phones store rotation separately
    if im.mode not in ("RGB", "RGBA"):
        im = im.convert("RGBA" if "A" in im.getbands() or im.mode == "P" else "RGB")
    return im


def save_asset(im: Image.Image, kind: str, *, source: str = "", license: str = "",
               permission: bool = False, prompt: str = "", label: str = "",
               meta=None, keep_alpha: bool = False, original_bytes: bytes | None = None) -> dict:
    """Store an image under data/assets (and the untouched upload under data/originals)."""
    asset_id = db.new_id()
    sub = "originals" if kind == "developer_original" else "assets"
    if keep_alpha or im.mode == "RGBA":
        fname = f"{kind}_{asset_id}.png"
        path = config.data_path(sub, fname)
        im.save(path, "PNG", optimize=True)
    else:
        fname = f"{kind}_{asset_id}.jpg"
        path = config.data_path(sub, fname)
        im.convert("RGB").save(path, "JPEG", quality=93)
    if original_bytes is not None:
        # The exact uploaded bytes, never modified.
        config.data_path("originals", f"upload_{asset_id}.bin").write_bytes(original_bytes)
    row = {
        "id": asset_id, "kind": kind, "filename": f"{sub}/{fname}",
        "width": im.width, "height": im.height, "source": source, "license": license,
        "permission": 1 if permission else 0, "prompt": prompt, "label": label,
        "created_at": db.now_iso(), "meta": meta(path) if callable(meta) else meta or {},      # callable: facts about the finished file
    }
    db.insert("assets", row)
    return db.one("SELECT * FROM assets WHERE id=?", (asset_id,))


def save_flyer(data: bytes, label: str) -> dict:
    """Keep a developer's flyer: the exact bytes, untouched, and a working copy to show and draw from."""
    work = read_upload(data).convert("RGB")
    if max(work.size) > config.MAX_STORED_EDGE:
        work.thumbnail((config.MAX_STORED_EDGE, config.MAX_STORED_EDGE))
    return save_asset(work, "developer_original", original_bytes=data, label=(label or "developer")[:80],
                      source="Developer material uploaded by user", permission=False)


def asset_path(asset: dict) -> Path:
    p = (config.DATA_DIR / asset["filename"]).resolve()
    if config.DATA_DIR not in p.parents:
        raise UploadError("Invalid file location.")
    return p


def load_asset_image(asset_id: str) -> Image.Image | None:
    a = db.one("SELECT * FROM assets WHERE id=?", (asset_id,))
    if not a:
        return None
    p = asset_path(a)
    if not p.exists():
        return None
    im = Image.open(p)
    im.load()
    return im


def get_logo() -> tuple[Image.Image | None, bool]:
    """Return (logo image, is_user_uploaded). Falls back to the bundled crest file
    supplied by the business; returns (None, False) if neither exists."""
    s = db.get_settings()
    if s.get("logo_asset_id"):
        im = load_asset_image(s["logo_asset_id"])
        if im is not None:
            return im.convert("RGBA"), True
    if s.get("use_bundled_logo", True) and config.DEFAULT_LOGO.exists():
        im = Image.open(config.DEFAULT_LOGO)
        im.load()
        return im.convert("RGBA"), False
    return None, False
