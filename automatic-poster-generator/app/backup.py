"""Backups and restore.

* make_backup(): one zip with the database (consistent SQLite snapshot), every picture
  in every sub-folder (including the slides of swipe posts, which live in their own
  folder) and the user's own photos, plus manifest.json listing every file with its
  SHA-256 and size. Files a post refers to but that were already missing on this
  computer are listed in the manifest ("missing_at_backup") so a restore can say so.
  The optional Cloudflare token is NOT included: it lives in a separate private folder
  (see providers/secrets.py).
* auto_daily(): at most one automatic backup per day in data/backups, keeping the
  newest 14. This protects against mistakes, not against losing the laptop: copy a
  backup to a USB stick or cloud drive now and then.
* restore(): python -m app.backup restore <zip>  (the app must be closed). The whole
  backup is unpacked into a temporary folder next to the data folder and checked first:
  every file against the manifest, the database's own integrity check, and every
  picture the database refers to. Only when all of that passes is the current data
  folder renamed to data_before_restore_<time> (so nothing is ever lost) and the
  checked copy moved into place. Anything wrong stops the restore before any existing
  data is touched.
  Backups made before manifests existed still restore, but if a picture the database
  needs is not in the backup (older backups left out swipe-post slides), the restore
  stops and lists what is missing; `--accept-missing` restores anyway and those posts
  then show "the saved picture is missing" until they are checked again.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import sys
import zipfile
from datetime import datetime
from pathlib import Path, PurePosixPath

from . import config, db

KEEP_AUTO = 14
PARTS = ("originals", "assets", "exports", "previews")
MANIFEST = "manifest.json"
FORMAT = 2
MAX_FILE = 512 * 1024 * 1024          # one file inside a backup
MAX_TOTAL = 20 * 1024 * 1024 * 1024   # everything inside a backup
MAX_RATIO = 200                       # unpacked size / packed size (zip bombs)
IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg")


class RestoreError(SystemExit):
    """The backup cannot be restored. Nothing was changed."""


def _my_photos_dir() -> Path:
    from .content import photos
    return photos.MY_DIR


def _skip(path: Path) -> bool:
    return any(part.startswith(".") for part in path.parts) or path.suffix == ".part"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _slide_count(composition) -> int:
    if isinstance(composition, str):
        try:
            composition = json.loads(composition)
        except ValueError:
            return 1
    slides = composition.get("slides") if isinstance(composition, dict) else None
    return len(slides) if slides else 1


def missing_references(data_dir: Path, have: set[str] | None = None, conn: sqlite3.Connection | None = None) -> list[dict]:
    """Files the database refers to that are not there: finished pictures (every slide of a
    swipe post) and uploaded pictures (developer flyers, the logo, photos used in posts).
    `have` is a set of relative paths (for checking an unpacked backup); otherwise the
    folder itself is checked."""
    def exists(rel: str) -> bool:
        return rel in have if have is not None else (data_dir / rel).is_file()

    def folder_files(rel: str) -> list[str]:
        if have is not None:
            pre = rel.rstrip("/") + "/"
            return sorted(n for n in have if n.startswith(pre) and "/" not in n[len(pre):])
        d = data_dir / rel
        return sorted(f"{rel}/{f.name}" for f in d.iterdir() if f.is_file()) if d.is_dir() else []

    own = conn is None
    if own:
        conn = sqlite3.connect(str(data_dir / "golden_era.db"))
    try:
        out: list[dict] = []
        for pid, title, status, export, comp in conn.execute(
                "SELECT id, title, status, export_file, composition FROM posts WHERE export_file IS NOT NULL "
                "AND export_file != ''"):
            if Path(export).suffix.lower() in IMAGE_SUFFIXES:
                if not exists(export):
                    out.append({"kind": "export", "post_id": pid, "title": title, "status": status, "path": export})
                continue
            slides = [f for f in folder_files(export) if Path(f).suffix.lower() in IMAGE_SUFFIXES]
            want = _slide_count(comp)
            if len(slides) < want:
                out.append({"kind": "export", "post_id": pid, "title": title, "status": status, "path": export,
                            "slides_found": len(slides), "slides_expected": want})
        for aid, kind, fname in conn.execute("SELECT id, kind, filename FROM assets"):
            if fname and not exists(fname):
                out.append({"kind": "asset", "asset_id": aid, "asset_kind": kind, "path": fname})
        return out
    finally:
        if own:
            conn.close()


def make_backup(dest_dir: Path, prefix: str = "golden-era-backup") -> Path:
    dest_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime('%Y-%m-%d_%H%M%S')
    zpath = dest_dir / f"{prefix}_{stamp}.zip"
    n = 2
    while zpath.exists():                              # two backups in the same second
        zpath = dest_dir / f"{prefix}_{stamp}_{n}.zip"
        n += 1
    tmp_zip = zpath.with_name("." + zpath.name + ".part")
    stage = dest_dir / f".tmp-backup-{db.new_id()}"
    stage.mkdir()
    try:
        snap = stage / "golden_era.db"
        src = sqlite3.connect(str(config.DATA_DIR / "golden_era.db"))
        dst = sqlite3.connect(str(snap))
        with db._lock:
            src.backup(dst)
        src.close()
        files: list[tuple[Path, str]] = [(snap, "golden_era.db")]
        for sub in PARTS:
            root = config.DATA_DIR / sub
            if root.exists():
                for f in sorted(root.rglob("*")):
                    if f.is_file() and not _skip(f.relative_to(config.DATA_DIR)):
                        files.append((f, f.relative_to(config.DATA_DIR).as_posix()))
        my = _my_photos_dir()
        if my.exists():
            for f in sorted(my.rglob("*")):
                if f.is_file() and not _skip(f.relative_to(my)):
                    files.append((f, "my-photos/" + f.relative_to(my).as_posix()))
        manifest = {"format": FORMAT, "created_at": db.now_iso(), "app": "golden-era-posters", "files": {},
                    "missing_at_backup": missing_references(config.DATA_DIR, conn=dst)}
        dst.close()
        with zipfile.ZipFile(tmp_zip, "w", zipfile.ZIP_DEFLATED) as z:
            for f, arc in files:
                manifest["files"][arc] = {"sha256": _sha256(f), "size": f.stat().st_size}
                z.write(f, arc)
            z.writestr(MANIFEST, json.dumps(manifest, indent=1, ensure_ascii=False))
        with zipfile.ZipFile(tmp_zip) as z:            # read it back before calling it a backup
            if z.testzip() is not None:
                raise OSError("The backup file could not be read back.")
        tmp_zip.replace(zpath)
    finally:
        shutil.rmtree(stage, ignore_errors=True)
        tmp_zip.unlink(missing_ok=True)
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


def _check_names(z: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
    infos = [i for i in z.infolist() if not i.is_dir()]
    names = [i.filename for i in infos]
    if len(set(names)) != len(names):
        raise RestoreError("This backup is damaged: it contains the same file twice. Nothing was changed.")
    if "golden_era.db" not in names:
        raise RestoreError("This is not a Golden Era Posters backup (golden_era.db is missing).")
    total = 0
    for i in infos:
        n = i.filename
        p = PurePosixPath(n)
        if ("\\" in n or ":" in n or p.is_absolute() or ".." in p.parts or
                (p.parts[0] not in PARTS + ("my-photos",) and n not in ("golden_era.db", MANIFEST))):
            raise RestoreError(f"Unexpected file in backup: {n}")
        if i.file_size > MAX_FILE:
            raise RestoreError(f"A file in this backup is too large to be genuine: {n}")
        if i.compress_size and i.file_size > 10 * 1024 * 1024 and i.file_size / i.compress_size > MAX_RATIO:
            raise RestoreError(f"A file in this backup looks unsafe (it would unpack to a huge size): {n}")
        total += i.file_size
    if total > MAX_TOTAL:
        raise RestoreError("This backup is too large to restore.")
    return infos


def check_backup(zip_path: Path, stage: Path) -> dict:
    """Unpack and check a backup into `stage` (an empty folder). Returns what was found;
    raises RestoreError if the backup is damaged or does not match its own list of files."""
    zip_path = Path(zip_path).resolve()
    try:
        z = zipfile.ZipFile(zip_path)
    except (zipfile.BadZipFile, OSError) as e:
        raise RestoreError(f"This backup file cannot be opened ({type(e).__name__}). Nothing was changed.") from None
    with z:
        infos = _check_names(z)
        names = {i.filename for i in infos}
        manifest = None
        if MANIFEST in names:
            try:
                manifest = json.loads(z.read(MANIFEST))
                listed = manifest["files"]
                assert isinstance(listed, dict)
            except (ValueError, KeyError, TypeError, AssertionError, zipfile.BadZipFile):
                raise RestoreError("This backup is damaged: its list of files cannot be read. Nothing was changed.") from None
            absent = set(listed) - names
            unlisted = names - set(listed) - {MANIFEST}
            if absent:
                raise RestoreError(f"This backup is incomplete: {len(absent)} file(s) are missing, "
                                   f"for example {sorted(absent)[0]}. Nothing was changed.")
            if unlisted:
                raise RestoreError(f"This backup contains files it does not list, for example {sorted(unlisted)[0]}. "
                                   "Nothing was changed.")
        for i in infos:
            if i.filename == MANIFEST:
                continue
            target = stage / i.filename
            target.parent.mkdir(parents=True, exist_ok=True)
            h = hashlib.sha256()
            size = 0
            try:
                with z.open(i) as src, open(target, "wb") as out:
                    for chunk in iter(lambda: src.read(1 << 20), b""):
                        size += len(chunk)
                        if size > MAX_FILE:
                            raise RestoreError(f"A file in this backup is too large to be genuine: {i.filename}")
                        h.update(chunk)
                        out.write(chunk)
            except (zipfile.BadZipFile, OSError, EOFError, ValueError) as e:
                raise RestoreError(f"This backup is damaged: {i.filename} cannot be read ({type(e).__name__}). "
                                   "Nothing was changed.") from None
            if manifest is not None:
                want = manifest["files"][i.filename]
                if want.get("sha256") != h.hexdigest() or int(want.get("size", -1)) != size:
                    raise RestoreError(f"This backup is damaged: {i.filename} does not match its checksum. "
                                       "Nothing was changed.")
    dbfile = stage / "golden_era.db"
    try:
        c = sqlite3.connect(f"file:{dbfile}?mode=ro", uri=True)
        try:
            ok = c.execute("PRAGMA integrity_check").fetchone()[0]
            tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if ok != "ok" or "posts" not in tables or "assets" not in tables:
                raise RestoreError("The database inside this backup is damaged. Nothing was changed.")
            have = {p.relative_to(stage).as_posix() for p in stage.rglob("*") if p.is_file()}
            missing = missing_references(stage, have=have, conn=c)
        finally:
            c.close()
    except sqlite3.DatabaseError:
        raise RestoreError("The database inside this backup is damaged. Nothing was changed.") from None
    known = {(m.get("kind"), m.get("path")) for m in (manifest or {}).get("missing_at_backup", [])}
    return {"format": (manifest or {}).get("format", 1), "manifest": manifest is not None,
            "missing": [m for m in missing if (m["kind"], m["path"]) not in known],
            "missing_at_backup": [m for m in missing if (m["kind"], m["path"]) in known],
            "files": len(names - {MANIFEST})}


def restore_with_report(zip_path: Path, accept_missing: bool = False) -> dict:
    data = config.DATA_DIR
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    data.parent.mkdir(parents=True, exist_ok=True)
    stage: Path | None = data.with_name(f".restore-{stamp}-{db.new_id()[:6]}")   # same disk as the data folder
    stage.mkdir()
    try:
        report = check_backup(zip_path, stage)
        if report["missing"] and not accept_missing:
            first = report["missing"][0]
            what = (f"the post “{first.get('title') or 'Untitled'}”" if first["kind"] == "export"
                    else f"an uploaded picture ({first.get('asset_kind')})")
            raise RestoreError(
                f"This backup does not contain {len(report['missing'])} picture(s) the saved posts need, for example "
                f"{what} ({first['path']}). Nothing was changed. Use a newer backup, or restore anyway with "
                f"--accept-missing (those posts will then need to be checked again).")
        db.reset_connection()
        kept = None
        if data.exists():
            kept = data.with_name(f"data_before_restore_{stamp}")
            data.rename(kept)
        stage.rename(data)
        stage = None
        config.ensure_dirs()
        # own photos go back into photos/my-photos: existing files are never overwritten. A photo with
        # the same name but different content is put beside them in a "restored-<time>" folder.
        my = _my_photos_dir()
        conflicts, added = [], 0
        restored_photos = data / "my-photos"
        if restored_photos.exists():
            for f in sorted(restored_photos.rglob("*")):
                if not f.is_file():
                    continue
                rel = f.relative_to(restored_photos)
                target = my / rel
                if target.exists():
                    if _sha256(target) != _sha256(f):
                        alt = my / f"restored-{stamp}" / rel
                        alt.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(f, alt)
                        conflicts.append({"name": rel.as_posix(), "kept": str(target), "backup_copy": str(alt)})
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, target)
                added += 1
            shutil.rmtree(restored_photos)
        if kept and (kept / "backups").exists():   # keep the automatic backups too
            shutil.copytree(kept / "backups", data / "backups", dirs_exist_ok=True)
        report.update({"kept": kept, "photos_added": added, "photo_conflicts": conflicts})
        return report
    finally:
        if stage is not None:
            shutil.rmtree(stage, ignore_errors=True)


def restore(zip_path: Path, accept_missing: bool = False) -> Path | None:
    return restore_with_report(zip_path, accept_missing)["kept"]


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--accept-missing"]
    if len(args) == 2 and args[0] == "restore":
        rep = restore_with_report(Path(args[1]), accept_missing="--accept-missing" in sys.argv)
        print("Restore finished.")
        if rep["kept"]:
            print(f"Your previous data was kept in: {rep['kept']}")
        for m in rep["missing"] + rep["missing_at_backup"]:
            print(f"Missing picture: {m['path']} (that post needs to be checked again)")
        for c in rep["photo_conflicts"]:
            print(f"Your photo {c['name']} was kept; the backup's different copy is at {c['backup_copy']}")
    elif len(args) == 1 and args[0] == "backup":
        print(make_backup(config.DATA_DIR / "backups", "manual"))
    else:
        print("Usage: python -m app.backup restore <backup.zip> [--accept-missing]   |   python -m app.backup backup")
        sys.exit(2)
