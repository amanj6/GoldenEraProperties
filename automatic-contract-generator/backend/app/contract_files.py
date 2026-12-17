"""Files kept with a contract record: the PDF stored at sign-off, uploaded originals and
renewed outputs. Stored in DATA_DIR/contract-files/<record id>/, readable by the app's own
account only, never named in logs. Deleting the record deletes its folder."""
from __future__ import annotations

import hashlib
import os
import re
import shutil
from pathlib import Path

from . import config

_ID = re.compile(r"^[a-f0-9]{8,64}$")
_NAME = re.compile(r"^[a-z0-9][a-z0-9._-]{0,80}$")


def root() -> Path:
    p = config.settings.data_dir / "contract-files"
    p.mkdir(parents=True, exist_ok=True)
    _private(p, 0o700)
    return p


def _private(p: Path, mode: int) -> None:
    try:
        os.chmod(p, mode)
    except OSError:
        pass


def folder(record_id: str) -> Path:
    if not _ID.match(record_id):
        raise ValueError("Bad record id.")
    return root() / record_id


def _path(record_id: str, name: str) -> Path:
    if not _NAME.match(name):
        raise ValueError("Bad file name.")
    return folder(record_id) / name


def save(record_id: str, name: str, content: bytes) -> dict:
    d = folder(record_id)
    d.mkdir(exist_ok=True)
    _private(d, 0o700)
    p = _path(record_id, name)
    tmp = p.with_suffix(p.suffix + ".part")
    tmp.write_bytes(content)
    _private(tmp, 0o600)
    os.replace(tmp, p)
    return {"name": name, "sha256": hashlib.sha256(content).hexdigest(), "size": len(content)}


def read(record_id: str, name: str) -> bytes | None:
    try:
        p = _path(record_id, name)
    except ValueError:
        return None
    return p.read_bytes() if p.is_file() else None


def remove(record_id: str, name: str) -> None:
    try:
        _path(record_id, name).unlink(missing_ok=True)
    except ValueError:
        pass


def delete_all(record_id: str) -> None:
    try:
        shutil.rmtree(folder(record_id), ignore_errors=True)
    except ValueError:
        pass
