"""Find the laptop's address on the home Wi-Fi and make a QR code for the phone."""
from __future__ import annotations

import base64
import io
import socket

import qrcode

from . import config


def lan_ips() -> list[str]:
    ips: list[str] = []
    try:
        # No packet is sent: connecting a UDP socket just picks the outgoing interface.
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ips.append(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip not in ips and not ip.startswith("127."):
                ips.append(ip)
    except OSError:
        pass
    return [ip for ip in ips if not ip.startswith("127.")]


def urls(port: int | None = None) -> list[str]:
    port = port or config.PORT
    return [f"http://{ip}:{port}" for ip in lan_ips()]


def qr_data_uri(text: str) -> str:
    img = qrcode.make(text, box_size=8, border=3)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


_ts_cache: dict = {}


def _tailscale_exe() -> str | None:
    import shutil
    import sys
    from pathlib import Path
    exe = shutil.which("tailscale")
    if exe:
        return exe
    for p in ([r"C:\Program Files\Tailscale\tailscale.exe"] if sys.platform.startswith("win")
              else ["/Applications/Tailscale.app/Contents/MacOS/Tailscale"]):
        if Path(p).exists():
            return p
    return None


def tailscale_url() -> str | None:
    """The laptop's secure https address on the free Tailscale app, if it is installed
    and signed in (it works once 'tailscale serve' is turned on, see the README)."""
    import json
    import subprocess
    import time
    if time.time() - _ts_cache.get("at", 0) < 60:
        return _ts_cache.get("url")
    url = None
    exe = _tailscale_exe()
    if exe:
        try:
            out = subprocess.run([exe, "status", "--json"], capture_output=True, timeout=4,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            name = (json.loads(out.stdout or b"{}").get("Self") or {}).get("DNSName", "").rstrip(".")
            if name.endswith(".ts.net"):
                url = f"https://{name}"
        except (OSError, ValueError, subprocess.SubprocessError):
            url = None
    _ts_cache.update(at=time.time(), url=url)
    return url
