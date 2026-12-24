"""Optional Cloudflare credentials, stored OUTSIDE the project and outside backups,
in the Windows user's own AppData folder (or ~/.config on Mac/Linux).

Security note: anyone who can log in to this Windows account can read this file.
Use a token that ONLY has 'Workers AI' permission, and revoke it in the Cloudflare
dashboard if the laptop is shared or lost."""
from __future__ import annotations

import json
import os
import stat

from .. import config

FILE = "cloudflare.json"


def _path():
    return config.secrets_dir() / FILE


def load() -> dict | None:
    env_acct, env_tok = os.environ.get("GEP_CF_ACCOUNT_ID"), os.environ.get("GEP_CF_API_TOKEN")
    if env_acct and env_tok:
        return {"account_id": env_acct, "api_token": env_tok}
    p = _path()
    if not p.exists():
        return None
    try:
        data = json.loads(p.read_text("utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if data.get("account_id") and data.get("api_token"):
        return data
    return None


def save(account_id: str, api_token: str) -> None:
    account_id, api_token = account_id.strip(), api_token.strip()
    if not account_id or not api_token:
        raise ValueError("Both the account ID and the API token are needed.")
    d = config.secrets_dir()
    d.mkdir(parents=True, exist_ok=True)
    p = _path()
    p.write_text(json.dumps({"account_id": account_id, "api_token": api_token}), "utf-8")
    try:
        os.chmod(p, stat.S_IRUSR | stat.S_IWUSR)  # owner only (no effect on Windows ACLs)
    except OSError:
        pass


def remove() -> bool:
    p = _path()
    if p.exists():
        p.unlink()
        return True
    return False


def public_status() -> dict:
    """Safe to send to the browser: never includes the token."""
    s = load()
    if not s:
        return {"configured": False}
    acct = s["account_id"]
    return {"configured": True, "account_hint": "…" + acct[-4:] if len(acct) >= 4 else "set",
            "stored_in": "environment" if os.environ.get("GEP_CF_API_TOKEN") else str(config.secrets_dir())}


# ---- Milestone 1A: optional OpenAI project key (server-side, laptop only) -------------------
# Kept in the same private folder, never in the browser, Git, logs, backups, sync or the phone.
# It is set from a terminal with `python scripts/openai_trial.py set-key` (getpass), never typed
# into a web page or chat. A key alone never enables anything: see app/providers/openai_api.py.
OPENAI_FILE = "openai.json"


def load_openai_key() -> str | None:
    env = os.environ.get("GEP_OPENAI_API_KEY")
    if env and env.strip():
        return env.strip()
    p = config.secrets_dir() / OPENAI_FILE
    if not p.exists():
        return None
    try:
        key = json.loads(p.read_text("utf-8")).get("api_key")
    except (OSError, json.JSONDecodeError, AttributeError):
        return None
    return key.strip() if isinstance(key, str) and key.strip() else None


def openai_key_state() -> str:
    """Whether a key is stored, from the file's name, size and rights only. The file is never opened here, so this cannot
    say that the key is right."""
    try:
        s = os.lstat(config.secrets_dir() / OPENAI_FILE)
    except OSError:
        return "missing"
    if not stat.S_ISREG(s.st_mode) or not s.st_size:
        return "missing"
    if os.name == "posix" and (s.st_uid != os.getuid() or s.st_mode & 0o077):
        return "stored, but others could open it"
    return "stored, not opened"


def save_openai_key(api_key: str) -> None:
    api_key = (api_key or "").strip()
    if not api_key:
        raise ValueError("No key was entered.")
    d = config.secrets_dir()
    d.mkdir(parents=True, exist_ok=True)
    p = d / OPENAI_FILE
    p.write_text(json.dumps({"api_key": api_key}), "utf-8")
    try:
        os.chmod(p, stat.S_IRUSR | stat.S_IWUSR)
    except OSError:
        pass


def remove_openai_key() -> bool:
    p = config.secrets_dir() / OPENAI_FILE
    if p.exists():
        p.unlink()
        return True
    return False
