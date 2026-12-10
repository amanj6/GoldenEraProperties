"""Every test gets its own empty data folder and secrets folder, and no real
network access: news feeds and Cloudflare are replaced by httpx MockTransports."""
from __future__ import annotations

import io
from email.utils import format_datetime
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from PIL import Image

from app import auth, config, db
from app.news import service
from app.providers import images


def _no_network(request: httpx.Request) -> httpx.Response:
    raise AssertionError(f"Unexpected real network call in a test: {request.url}")


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    from app.content import photos
    monkeypatch.setattr(photos, "MY_DIR", tmp_path / "my-photos")  # never touch the real photos folder
    monkeypatch.setenv("GEP_SECRETS_DIR", str(tmp_path / "secrets"))
    monkeypatch.delenv("GEP_CF_ACCOUNT_ID", raising=False)
    monkeypatch.delenv("GEP_CF_API_TOKEN", raising=False)
    db.reset_connection()
    config.ensure_dirs()
    service._last_fetch.clear()
    auth._attempts.clear()
    images._inflight.clear()
    monkeypatch.setattr(service, "TRANSPORT", httpx.MockTransport(_no_network))
    monkeypatch.setattr(images, "TRANSPORT", httpx.MockTransport(_no_network))
    yield tmp_path
    db.reset_connection()


@pytest.fixture
def client():
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as c:
        yield c


def rfc822(days_ago: float = 0.5) -> str:
    return format_datetime(datetime.now(timezone.utc) - timedelta(days=days_ago))


def rss(items: list[dict]) -> bytes:
    parts = []
    for it in items:
        date = f"<pubDate>{it['date']}</pubDate>" if it.get("date") else ""
        parts.append(f"<item><title>{it['title']}</title><link>{it['link']}</link>{date}"
                     f"<description>{it.get('summary', '')}</description></item>")
    return (f'<?xml version="1.0"?><rss version="2.0"><channel><title>t</title>{"".join(parts)}'
            f"</channel></rss>").encode()


def jpeg_bytes(size=(64, 80), color=(30, 60, 90)) -> bytes:
    b = io.BytesIO()
    Image.new("RGB", size, color).save(b, "JPEG")
    return b.getvalue()
