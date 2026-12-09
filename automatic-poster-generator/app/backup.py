"""Backups and restore.

* make_backup(): one zip with the database (consistent SQLite snapshot) and every
  picture. The optional Cloudflare token is NOT included: it lives in a separate
  private folder (see providers/secrets.py).
* auto_daily(): at most one automatic backup per day in data/backups, keeping the
  newest 14. This protects against mistakes, not against losing the laptop: copy a
  backup to a USB stick or cloud drive now and then.
* restore(): python -m app.backup restore <zip>  (the app must be closed). The
  current data folder is first renamed to data_before_restore_<time>, so nothing
  is ever lost by restoring.
"""
from __future__ import annotations

import shutil
import sqlite3
import sys
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

from . import config, db

KEEP_AUTO = 14
PARTS = ("originals", "assets", "exports", "previews")


def _my_photos_dir() -> Path:
    from .content import photos
    return photos.MY_DIR


def make_backup(dest_dir: Path, prefix: str = "golden-era-backup") -> Path:
    dest_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        snap = Path(tmp) / "golden_era.db"
        src = sqlite3.connect(str(config.DATA_DIR / "golden_era.db"))
        dst = sqlite3.connect(str(snap))
        with db._lock:
            src.backup(dst)
        src.close()
        dst.close()
        zpath = dest_dir / f"{prefix}_{datetime.now().strftime('%Y-%m-%d_%H%M%S')}.zip"
        with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(snap, "golden_era.db")
            for sub in PARTS:
                for f in (config.DATA_DIR / sub).glob("*"):
                    if f.is_file():
                        z.write(f, f"{sub}/{f.name}")
            my = _my_photos_dir()
            if my.exists():
                for f in my.rglob("*"):
                    if f.is_file() and not f.name.startswith("."):
                        z.write(f, "my-photos/" + f.relative_to(my).as_posix())
    return zpath


def auto_daily() -> Path | None:
    folder = config.DATA_DIR / "backups"
    today = datetime.now().strftime("%Y-%m-%d")
    if any(folder.glob(f"auto_{today}_*.zip")):
        return None
    if not (config.DATA_DIR / "golden_era.db").exists():
        return None
    path = make_backup(folder, "auto")
    for old in sorted(folder.glob("auto_*.zip"))[:-KEEP_AUTO]:
        old.unlink(missing_ok=True)
    return path


def restore(zip_path: Path) -> Path:
    zip_path = Path(zip_path).resolve()
    with zipfile.ZipFile(zip_path) as z:
        names = z.namelist()
        if "golden_era.db" not in names:
            raise SystemExit("This is not a Golden Era Posters backup (golden_era.db is missing).")
        for n in names:
            p = Path(n)
            if p.is_absolute() or ".." in p.parts or (p.parts[0] not in PARTS + ("my-photos",) and n != "golden_era.db"):
                raise SystemExit(f"Unexpected file in backup: {n}")
        db.reset_connection()
        data = config.DATA_DIR
        kept = None
        if data.exists():
            kept = data.with_name(f"data_before_restore_{datetime.now().strftime('%Y-%m-%d_%H%M%S')}")
            data.rename(kept)
        config.ensure_dirs()
        for n in names:
            if n.startswith("my-photos/"):
                continue
            z.extract(n, data)
        # own photos go back into photos/my-photos (existing files are kept, nothing deleted)
        my = _my_photos_dir()
        for n in names:
            if n.startswith("my-photos/") and not n.endswith("/"):
                target = my / n[len("my-photos/"):]
                if not target.exists():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(z.read(n))
        if kept and (kept / "backups").exists():   # keep the automatic backups too
            shutil.copytree(kept / "backups", data / "backups", dirs_exist_ok=True)
    return kept


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "restore":
        before = restore(Path(sys.argv[2]))
        print("Restore finished.")
        if before:
            print(f"Your previous data was kept in: {before}")
    elif len(sys.argv) == 2 and sys.argv[1] == "backup":
        print(make_backup(config.DATA_DIR / "backups", "manual"))
    else:
        print("Usage: python -m app.backup restore <backup.zip>   |   python -m app.backup backup")
        sys.exit(2)
