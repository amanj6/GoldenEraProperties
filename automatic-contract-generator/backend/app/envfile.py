"""Read the project's .env file when the app runs without Docker (Windows, Mac).

Docker Compose reads .env itself; a native start (python -m app.cli serve) calls load() first.
Values already set in the environment win, so nothing set by Windows or a script is overridden.
Simple KEY=VALUE lines; # comments; optional quotes. Never logs values.
"""
from __future__ import annotations

import os
from pathlib import Path

from . import config

DEFAULT = Path(config.BASE_DIR).parent.parent / ".env"


def parse(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip().removeprefix("export ").strip()
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
            val = val[1:-1]
        elif " #" in val:
            val = val.split(" #", 1)[0].rstrip()
        if key.replace("_", "").isalnum():
            out[key] = val
    return out


def load(path: Path | None = None) -> list[str]:
    """Load the file into os.environ (existing values kept). Returns the names it set."""
    p = Path(os.environ.get("ENV_FILE", "")) if os.environ.get("ENV_FILE") else (path or DEFAULT)
    if not p.is_file():
        return []
    set_ = []
    for k, v in parse(p.read_text(encoding="utf-8-sig")).items():
        if k not in os.environ:
            os.environ[k] = v
            set_.append(k)
    config.reload_settings()
    return set_
