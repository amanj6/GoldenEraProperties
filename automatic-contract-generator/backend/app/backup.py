"""Protected backups, safe restore and moving data to PostgreSQL. Works on Windows, Mac and Linux.

    python -m app.cli backup [--out FOLDER]                 # encrypted, owner-only file
    python -m app.cli verify-backup FILE                    # check it opens and is complete
    python -m app.cli restore FILE --into NEW_FOLDER        # a separate copy (default, safe)
    python -m app.cli restore FILE --database-url URL       # into an EMPTY PostgreSQL database
    python -m app.cli restore FILE --replace                # replace the live data (asks first;
                                                            #   backs up the current data first)
    python -m app.cli copy-to-postgres --target URL         # live SQLite -> EMPTY PostgreSQL

What a backup contains: the account (email, password hash, recovery-code hash, two-step
secret, so signing in works after a restore), people, properties, drafts and created contracts'
data, saved clauses, settings and the saved standard additional terms; the files kept with
contracts (uploaded originals, renewed and created PDFs, page pictures: DATA_DIR/contract-files);
plus the non-secret app settings (names only for secrets) and counts/checksums.
What it leaves out on purpose: sign-in sessions and password-reset links (sign in again after a
restore), temporary uploads, and secret values from .env (database and email passwords).

The file is encrypted (AES-256-GCM; key from the passphrase with scrypt) and written so only the
Windows/Mac/Linux account that made it can open it. Without the passphrase it can't be read:
store the passphrase separately (e.g. a password manager).
"""
from __future__ import annotations

import base64
import getpass
import hashlib
import json
import os
import secrets
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import JSON, Boolean, Integer, create_engine, delete, func, insert, select

from . import config
from .db import Base, TZDateTime

MAGIC = b"GEP-CONTRACTS-BACKUP 1\n"
SKIP_TABLES = {"sessions", "password_resets"}
SECRET_ENV = {"SMTP_PASSWORD", "POSTGRES_PASSWORD", "BACKUP_PASSPHRASE", "OCR_PADDLE_KEY"}
SETTINGS_ENV = ["APP_ENV", "PUBLIC_URL", "DOMAIN", "TRUST_PROXY", "ALLOW_REGISTRATION", "SESSION_DAYS",
                "MAX_UPLOAD_MB", "MAX_PDF_PAGES", "SMTP_HOST", "SMTP_PORT", "SMTP_USER", "SMTP_FROM",
                "OCR_DEFAULT_ENGINE", "OCR_PADDLE_ENABLED", "OCR_IDLE_MINUTES"]
SCRYPT = {"n": 2 ** 15, "r": 8, "p": 1}


class BackupError(Exception):
    pass


# --- encryption --------------------------------------------------------------------------

def _key(passphrase: str, salt: bytes, kdf: dict) -> bytes:
    if len(passphrase) < 8:
        raise BackupError("Use a backup passphrase of at least 8 characters.")
    return hashlib.scrypt(passphrase.encode(), salt=salt, n=kdf["n"], r=kdf["r"], p=kdf["p"],
                          maxmem=128 * 1024 * 1024, dklen=32)


def encrypt(payload: bytes, passphrase: str) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    salt, nonce = secrets.token_bytes(16), secrets.token_bytes(12)
    header = {"kdf": "scrypt", **SCRYPT, "salt": base64.b64encode(salt).decode(),
              "nonce": base64.b64encode(nonce).decode(), "cipher": "AES-256-GCM"}
    h = json.dumps(header).encode()
    ct = AESGCM(_key(passphrase, salt, SCRYPT)).encrypt(nonce, payload, h)  # header is authenticated too
    return MAGIC + h + b"\n" + ct


def decrypt(blob: bytes, passphrase: str) -> bytes:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    if not blob.startswith(MAGIC):
        raise BackupError("This isn't a Golden Era contracts backup file.")
    rest = blob[len(MAGIC):]
    h, ct = rest.split(b"\n", 1)
    header = json.loads(h)
    try:
        return AESGCM(_key(passphrase, base64.b64decode(header["salt"]), header)).decrypt(
            base64.b64decode(header["nonce"]), ct, h)
    except InvalidTag as exc:
        raise BackupError("Wrong passphrase, or the file is damaged.") from exc


# --- private files -----------------------------------------------------------------------

def make_private_dir(p: Path) -> None:
    p.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        user = os.environ.get("USERNAME", "")
        if user:  # only this Windows account (and the system) can open the folder
            subprocess.run(["icacls", str(p), "/inheritance:r", "/grant:r", f"{user}:(OI)(CI)F",
                            "/grant:r", "SYSTEM:(OI)(CI)F"], capture_output=True, check=False)
    else:
        os.chmod(p, 0o700)


def write_private(path: Path, data: bytes) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)


def passphrase(confirm: bool) -> str:
    p = os.environ.get("BACKUP_PASSPHRASE")
    if p:
        return p
    p = getpass.getpass("Backup passphrase (not shown): ")
    if confirm and getpass.getpass("Same passphrase again: ") != p:
        raise BackupError("The passphrases didn't match.")
    return p


# --- table data --------------------------------------------------------------------------

def _tables():
    return [t for t in Base.metadata.sorted_tables if t.name not in SKIP_TABLES]


def _plain(v):
    if isinstance(v, datetime):
        # SQLite returns these without a time zone; they are stored in UTC.
        return (v if v.tzinfo else v.replace(tzinfo=timezone.utc)).astimezone(timezone.utc).isoformat()
    return v


def _typed(col, v):
    if v is None:
        return None
    if isinstance(col.type, TZDateTime):
        d = datetime.fromisoformat(v)
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    if isinstance(col.type, Boolean):
        return bool(v)
    if isinstance(col.type, Integer):
        return int(v)
    return v


def read_tables(url: str) -> dict:
    eng = _engine(url, read_only=True)
    try:
        with eng.connect() as conn:
            if url.startswith("sqlite"):
                # One read transaction: every table comes from the same moment, even while the app
                # keeps saving (write-ahead log).
                conn.exec_driver_sql("BEGIN")
            out = {}
            for t in _tables():
                rows = conn.execute(select(t).order_by(*t.primary_key.columns)).mappings().all()
                out[t.name] = [{k: _plain(v) for k, v in r.items()} for r in rows]
            rev = conn.exec_driver_sql("SELECT version_num FROM alembic_version").scalar()
        return {"tables": out, "schema_revision": rev}
    finally:
        eng.dispose()


def _engine(url: str, read_only: bool = False):
    if url.startswith("sqlite:///") and read_only:
        path = url[len("sqlite:///"):]
        if not Path(path).exists():
            raise BackupError(f"No database at {path}.")
        # Opened read-only: a backup or copy can never change the original.
        return create_engine(f"sqlite:///file:{Path(path).as_posix()}?mode=ro&uri=true",
                             connect_args={"uri": True})
    return create_engine(url)


def _migrate(url: str) -> None:
    from alembic import command
    from alembic.config import Config

    here = config.BASE_DIR.parent
    cfg = Config(str(here / "alembic.ini"))
    cfg.set_main_option("script_location", str(here / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    command.upgrade(cfg, "head")


def write_tables(url: str, data: dict, *, require_empty: bool = True) -> dict:
    """Create the schema at `url` and insert the rows, keeping their ids. Refuses a database
    that already has data unless require_empty is False (used only by --replace, after a backup)."""
    _migrate(url)
    eng = _engine(url)
    counts = {}
    try:
        with eng.begin() as conn:
            if require_empty:
                busy = [t.name for t in Base.metadata.sorted_tables
                        if conn.execute(select(func.count()).select_from(t)).scalar()]
                if busy:
                    raise BackupError("The target database isn't empty (" + ", ".join(busy) + "). Use a new, empty one.")
            else:
                for t in reversed(Base.metadata.sorted_tables):
                    conn.execute(delete(t))
            for t in _tables():
                rows = data["tables"].get(t.name, [])
                cols = {c.name: c for c in t.columns}
                clean = [{k: _typed(cols[k], v) for k, v in r.items() if k in cols} for r in rows]
                if clean:
                    conn.execute(insert(t), clean)
                counts[t.name] = len(clean)
    finally:
        eng.dispose()
    return counts


def read_files() -> dict:
    """{record id: {file name: base64}} of every kept contract file."""
    from . import contract_files

    out: dict[str, dict[str, str]] = {}
    root = contract_files.root()
    for d in sorted(root.iterdir()):
        if d.is_dir():
            files = {f.name: base64.b64encode(f.read_bytes()).decode() for f in sorted(d.iterdir())
                     if f.is_file() and not f.name.endswith(".part")}
            if files:
                out[d.name] = files
    return out


def files_digest(files: dict) -> str:
    h = hashlib.sha256()
    for rid in sorted(files):
        for name in sorted(files[rid]):
            h.update(f"{rid}/{name}\0".encode())
            h.update(hashlib.sha256(base64.b64decode(files[rid][name])).digest())
    return h.hexdigest()


def write_files(files: dict, into: Path, *, replace: bool = False) -> int:
    """Put kept files back under into/ (a contract-files folder). Existing folders are left alone
    unless replace is set."""
    from . import contract_files

    make_private_dir(into)
    n = 0
    for rid, names in files.items():
        if not contract_files._ID.match(rid):
            continue
        d = into / rid
        if d.exists() and not replace:
            continue
        make_private_dir(d)
        for name, b64 in names.items():
            if contract_files._NAME.match(name):
                (d / name).unlink(missing_ok=True)
                write_private(d / name, base64.b64decode(b64))
                n += 1
    return n


def _digest(tables: dict) -> str:
    return hashlib.sha256(json.dumps(tables, sort_keys=True, default=str).encode()).hexdigest()


# --- commands ----------------------------------------------------------------------------

def make_backup(out_dir: Path, pp: str) -> Path:
    s = config.settings
    data = read_tables(s.db_url)
    settings = {}
    for k in SETTINGS_ENV:
        if k in os.environ:
            settings[k] = os.environ[k]
    secrets_set = sorted(k for k in SECRET_ENV | {"DATABASE_URL"} if os.environ.get(k))
    from .pdf.template_map import CURRENT

    payload = {
        "format": "golden-era-contracts-full-backup", "version": 1,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "database": "postgresql" if s.db_url.startswith("postgresql") else "sqlite",
        "schema_revision": data["schema_revision"], "template_version": CURRENT.version,
        "settings": settings, "secrets_not_included": secrets_set,
        "left_out": ["sign-in sessions", "password-reset links", "temporary uploads", "secret values from .env"],
        "counts": {k: len(v) for k, v in data["tables"].items()},
        "sha256": _digest(data["tables"]),
        "tables": data["tables"],
    }
    files = read_files()
    payload["files"] = files
    payload["files_sha256"] = files_digest(files)
    payload["counts"]["kept files"] = sum(len(v) for v in files.values())
    make_private_dir(out_dir)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    path = out_dir / f"contracts-backup-{stamp}.gepbak"
    write_private(path, encrypt(json.dumps(payload, default=str).encode(), pp))
    return path


def load_backup(path: Path, pp: str) -> dict:
    payload = json.loads(decrypt(Path(path).read_bytes(), pp))
    if payload.get("format") != "golden-era-contracts-full-backup":
        raise BackupError("This isn't a full Golden Era contracts backup.")
    if _digest(payload["tables"]) != payload["sha256"]:
        raise BackupError("The backup's contents don't match its checksum: it may be damaged.")
    if "files" in payload and files_digest(payload["files"]) != payload.get("files_sha256"):
        raise BackupError("The kept files in the backup don't match their checksum: it may be damaged.")
    return payload


def restore_into(payload: dict, into: Path | None = None, database_url: str | None = None) -> tuple[str, dict]:
    if database_url:
        target = database_url
    else:
        assert into is not None
        if (into / "app.db").exists():
            raise BackupError(f"{into} already has a database. Choose a new, empty folder.")
        make_private_dir(into)
        target = f"sqlite:///{(into / 'app.db').as_posix()}"
    counts = write_tables(target, payload)
    if payload.get("files"):
        from . import contract_files

        dest = (into / "contract-files") if into is not None else contract_files.root()
        counts["kept files"] = write_files(payload["files"], dest)
    return target, counts


def copy_to_postgres(target: str) -> dict:
    s = config.settings
    if not s.db_url.startswith("sqlite"):
        raise BackupError("The app isn't using SQLite; nothing to copy.")
    if not target.startswith("postgresql"):
        raise BackupError("The target must be a PostgreSQL address (postgresql+psycopg://…).")
    data = read_tables(s.db_url)  # read-only
    counts = write_tables(target, data)
    # Check: read it back and compare.
    back = read_tables(target)
    if _digest(back["tables"]) != _digest(data["tables"]):
        raise BackupError("The copy doesn't match the original. The original is unchanged; don't use the copy.")
    return counts


def default_dir() -> Path:
    return Path(config.BASE_DIR).parent.parent / "backups"


def last_backup_note(folder: Path | None = None) -> str:
    files = sorted((folder or default_dir()).glob("contracts-backup-*.gepbak"), key=lambda p: p.stat().st_mtime)
    if not files:
        return "No encrypted backup found yet in backups/. Run: python -m app.cli backup"
    age_h = (datetime.now().timestamp() - files[-1].stat().st_mtime) / 3600
    when = f"{age_h:.0f} hours" if age_h < 48 else f"{age_h / 24:.0f} days"
    warn = " - make a new one" if age_h > 7 * 24 else ""
    return f"Latest encrypted backup: {files[-1].name}, {when} ago{warn}."


def file_sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def cli(argv: list[str]) -> int:
    cmd = argv[0]
    arg = lambda name: argv[argv.index(name) + 1] if name in argv and argv.index(name) + 1 < len(argv) else None  # noqa: E731
    try:
        if cmd == "backup":
            out = Path(arg("--out") or default_dir())
            p = make_backup(out, passphrase(confirm=True))
            print(f"Saved {p}\nIt's encrypted: keep the passphrase somewhere safe and separate from the file.")
            return 0
        if cmd == "verify-backup":
            pl = load_backup(Path(argv[1]), passphrase(confirm=False))
            print(f"OK: made {pl['created_at']} from {pl['database']}, schema {pl['schema_revision']}")
            print("Contains: " + ", ".join(f"{v} {k}" for k, v in pl["counts"].items()))
            print("Not included: " + ", ".join(pl["left_out"]))
            if pl["secrets_not_included"]:
                print("Set these again on the new computer: " + ", ".join(pl["secrets_not_included"]))
            return 0
        if cmd == "restore":
            file = Path(argv[1])
            pl = load_backup(file, passphrase(confirm=False))
            if "--replace" in argv:
                s = config.settings
                print("This REPLACES all data in the live database with the backup.")
                if input("Type REPLACE to continue: ").strip() != "REPLACE":
                    print("Nothing changed.")
                    return 1
                safety = make_backup(default_dir(), passphrase(confirm=False))
                print(f"Current data backed up first to {safety}")
                counts = write_tables(s.db_url, pl, require_empty=False)
                if pl.get("files"):
                    from . import contract_files

                    counts["kept files"] = write_files(pl["files"], contract_files.root(), replace=True)
                print("Replaced: " + ", ".join(f"{v} {k}" for k, v in counts.items()))
                return 0
            if arg("--database-url"):
                target, counts = restore_into(pl, database_url=arg("--database-url"))
            elif arg("--into"):
                target, counts = restore_into(pl, into=Path(arg("--into")))
            else:
                print("Say where to restore: --into NEW_FOLDER (a separate copy) or --database-url URL.")
                return 2
            print("Restored into the separate copy: " + ", ".join(f"{v} {k}" for k, v in counts.items()))
            if arg("--into"):
                print(f"To try it: set DATA_DIR={arg('--into')} (and no DATABASE_URL) and start the app on another port.")
            return 0
        if cmd == "copy-to-postgres":
            counts = copy_to_postgres(arg("--target") or "")
            print("Copied and checked: " + ", ".join(f"{v} {k}" for k, v in counts.items()))
            print("The SQLite file was only read, not changed.")
            return 0
    except BackupError as exc:
        print(f"Stopped: {exc}", file=sys.stderr)
        return 1
    print(__doc__)
    return 2
