"""Who may use the app.

* The laptop itself (127.0.0.1) is always trusted.
* Other devices must be on a private home network (192.168.x.x, 10.x.x.x, ...)
  AND have entered the 6-digit pairing PIN once. Public internet addresses are refused.
* Admin actions (Cloudflare token, PIN, backups) are laptop-only.
* "The laptop itself" means: a loopback address, a localhost Host header and no
  proxy headers. Requests that come through ``tailscale serve`` (the secure
  https address used for the phone's away mode) also arrive from 127.0.0.1, but
  they carry forwarding headers and the *.ts.net host name, so they are treated
  as a phone and need the PIN like any other device.
* Tailscale's own addresses (100.64.0.0/10) count as the private network.
* Inside the phone's offline engine (config.PHONE_MODE) the phone is trusted but
  is never "the laptop", so laptop-only settings stay locked there.
"""
from __future__ import annotations

import ipaddress
import secrets as pysecrets
import time

from fastapi import Request

from . import config, db

COOKIE = "gep_session"
_attempts: dict[str, list[float]] = {}


TAILSCALE_NET = ipaddress.ip_network("100.64.0.0/10")
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
PROXY_HEADERS = ("x-forwarded-for", "x-forwarded-host", "x-forwarded-proto", "forwarded", "x-real-ip",
                 "tailscale-user-login", "tailscale-user-name", "tailscale-headers-info")


def client_ip(request: Request) -> str:
    return request.client.host if request.client else ""


def is_proxied(request: Request) -> bool:
    return any(h in request.headers for h in PROXY_HEADERS)


def _host_name(request: Request) -> str:
    host = (request.headers.get("host") or "").strip().lower()
    if host.startswith("["):
        return host[1:host.find("]")] if "]" in host else host
    return host.rsplit(":", 1)[0] if host.count(":") == 1 else host


def is_local(request: Request) -> bool:
    if config.PHONE_MODE:
        return False
    ip = client_ip(request)
    if ip in ("testclient",):
        return request.headers.get("x-test-remote") is None
    try:
        loopback = ipaddress.ip_address(ip).is_loopback
    except ValueError:
        return False
    return loopback and not is_proxied(request) and _host_name(request) in LOCAL_HOSTS


def is_private_lan(request: Request) -> bool:
    if config.PHONE_MODE:
        return True
    ip = client_ip(request)
    if ip == "testclient":
        fake = request.headers.get("x-test-remote")
        if fake:
            try:
                a = ipaddress.ip_address(fake)
                return a.is_private and not a.is_loopback
            except ValueError:
                return False
        return True
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return a.is_private or a.is_link_local or (a.version == 4 and a in TAILSCALE_NET)


def get_pin() -> str:
    s = db.get_settings()
    pin = s.get("pairing_pin")
    if not pin:
        pin = f"{pysecrets.randbelow(10**6):06d}"
        db.set_settings({"pairing_pin": pin})
    return pin


def reset_pin() -> str:
    pin = f"{pysecrets.randbelow(10**6):06d}"
    db.set_settings({"pairing_pin": pin})
    db.execute("DELETE FROM sessions")
    return pin


def is_paired(request: Request) -> bool:
    tok = request.cookies.get(COOKIE)
    if not tok:
        return False
    return db.one("SELECT token FROM sessions WHERE token=?", (tok,)) is not None


def allowed(request: Request) -> bool:
    if config.PHONE_MODE:
        return True
    return is_local(request) or (is_private_lan(request) and is_paired(request))


def try_pair(request: Request, pin: str) -> str | None:
    """Returns a session token on success. Limits guesses to 5 per 5 minutes per device."""
    ip = client_ip(request) + (request.headers.get("x-test-remote") or "")
    if is_proxied(request):  # behind tailscale serve every phone arrives from 127.0.0.1
        ip += "|" + (request.headers.get("x-forwarded-for") or request.headers.get("tailscale-user-login") or "")
    now = time.time()
    recent = [t for t in _attempts.get(ip, []) if now - t < 300]
    if len(recent) >= 5:
        raise PermissionError("Too many tries. Please wait 5 minutes and try again.")
    recent.append(now)
    _attempts[ip] = recent
    if not pysecrets.compare_digest((pin or "").strip(), get_pin()):
        return None
    _attempts.pop(ip, None)
    tok = pysecrets.token_urlsafe(32)
    db.insert("sessions", {"token": tok, "created_at": db.now_iso(),
                           "label": (request.headers.get("user-agent") or "device")[:80]})
    return tok
