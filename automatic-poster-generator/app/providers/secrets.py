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
