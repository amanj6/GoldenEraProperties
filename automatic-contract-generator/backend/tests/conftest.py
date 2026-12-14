"""Test fixtures. Synthetic data only; every test run uses a fresh temporary database."""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


@pytest.fixture()
def app_env(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("ALLOW_REGISTRATION", "true")  # tests need a second account
    pg_url = os.environ.get("TEST_DATABASE_URL", "")
    if pg_url:
        # Optional: run against a throwaway PostgreSQL database, wiped before each test.
        import sqlalchemy as sa

        monkeypatch.setenv("DATABASE_URL", pg_url)
        eng = sa.create_engine(pg_url)
        with eng.begin() as conn:
            conn.execute(sa.text("DROP SCHEMA public CASCADE; CREATE SCHEMA public"))
        eng.dispose()
    else:
        monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("APP_ENV", "test")
    from app import auth, config, db

    config.reload_settings()
    db.reset_engine()
    auth.reset_rate_limits()
    yield tmp_path
    db.reset_engine()


class Client:
    """A signed-in browser session (cookies + CSRF header), e.g. 'the laptop'."""

    def __init__(self, tc, csrf):
        self.tc = tc
        self.csrf = csrf

    def _h(self):
        return {"X-CSRF-Token": self.csrf} if self.csrf else {}

    def get(self, url, **kw):
        return self.tc.get(url, **kw)

    def post(self, url, json=None, **kw):
        return self.tc.post(url, json={} if json is None and "files" not in kw and "data" not in kw else json,
                            headers=self._h(), **kw)

    def put(self, url, json=None):
        return self.tc.put(url, json=json, headers=self._h())

    def delete(self, url):
        return self.tc.delete(url, headers=self._h())


def _new_tc():
    from fastapi.testclient import TestClient

    from app.main import app

    return TestClient(app)


@pytest.fixture()
def make_client(app_env):
    clients = []

    def make(email="user@example.test", password="Synthetic-pass-123", register=True):
        tc = _new_tc()
        tc.__enter__()
        clients.append(tc)
        url = "/api/auth/register" if register else "/api/auth/login"
        r = tc.post(url, json={"email": email, "password": password})
        assert r.status_code == 200, r.text
        return Client(tc, r.json()["csrf_token"])

    yield make
    for tc in clients:
        tc.__exit__(None, None, None)


@pytest.fixture()
def anon(app_env):
    tc = _new_tc()
    tc.__enter__()
    yield tc
    tc.__exit__(None, None, None)


def new_draft(c: Client, data: dict | None = None) -> dict:
    d = c.post("/api/drafts", json={"doc_type": "tenancy"}).json()
    if data is not None:
        r = c.put(f"/api/drafts/{d['id']}", json={"revision": d["revision"], "data": data})
        assert r.status_code == 200, r.text
        d = r.json()
    return d


def review(c: Client, d: dict) -> dict:
    r = c.get(f"/api/drafts/{d['id']}/review")
    assert r.status_code == 200, r.text
    return r.json()


def sign_off(c: Client, d: dict) -> dict:
    """The one final sign-off, as the Review & create page does it."""
    rv = review(c, d)
    assert rv["ready"], rv["blockers"]
    r = c.post(f"/api/drafts/{d['id']}/signoff", json={"revision": rv["revision"], "review_hash": rv["review_hash"]})
    assert r.status_code == 200, r.text
    return r.json()


confirm_all = sign_off  # older name used in some tests
