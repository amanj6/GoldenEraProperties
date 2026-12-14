"""Session, CSRF, request-origin, lockout and production configuration checks."""
import pyotp
from conftest import new_draft

from app import config


def test_csrf_token_required_for_changes(make_client):
    c = make_client()
    d = new_draft(c)
    r = c.tc.put(f"/api/drafts/{d['id']}", json={"revision": d["revision"], "data": d["data"]})
    assert r.status_code == 403
    r = c.tc.post("/api/people", json={"kind": "person", "data": {"name": "X"}},
                  headers={"X-CSRF-Token": "wrong"})
    assert r.status_code == 403


def test_cross_site_requests_refused(make_client):
    c = make_client()
    r = c.tc.post("/api/people", content="kind=person", headers={"Content-Type": "application/x-www-form-urlencoded",
                                                                  "X-CSRF-Token": c.csrf})
    assert r.status_code == 415
    r = c.tc.post("/api/people", json={"kind": "person", "data": {"name": "X"}},
                  headers={"X-CSRF-Token": c.csrf, "Origin": "https://evil.example"})
    assert r.status_code == 403


def test_session_cookie_flags_and_logout(make_client):
    c = make_client()
    r = c.tc.post("/api/auth/login", json={"email": "user@example.test", "password": "Synthetic-pass-123"})
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie
    c.csrf = r.json()["csrf_token"]
    assert c.post("/api/auth/logout").status_code == 200
    assert c.get("/api/drafts").status_code == 401


def test_registration_closed_after_first_account(app_env, make_client, monkeypatch):
    make_client()
    monkeypatch.setattr(config.settings, "allow_registration", False)
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as tc:
        r = tc.post("/api/auth/register", json={"email": "second@example.test", "password": "Synthetic-pass-123"})
        assert r.status_code == 403


def test_lockout_after_repeated_failures(make_client, anon):
    make_client()
    for _ in range(8):
        anon.post("/api/auth/login", json={"email": "user@example.test", "password": "Wrong-pass-123"})
    r = anon.post("/api/auth/login", json={"email": "user@example.test", "password": "Synthetic-pass-123"})
    assert r.status_code in (423, 429)


def test_mfa_flow(make_client, anon):
    c = make_client()
    setup = c.post("/api/auth/mfa/setup").json()
    totp = pyotp.TOTP(setup["secret"])
    assert c.post("/api/auth/mfa/enable", json={"code": "000000"}).status_code == 422
    assert c.post("/api/auth/mfa/enable", json={"code": totp.now()}).status_code == 200
    r = anon.post("/api/auth/login", json={"email": "user@example.test", "password": "Synthetic-pass-123"})
    assert r.json()["mfa_required"] is True
    csrf = r.json()["csrf_token"]
    assert anon.get("/api/drafts").status_code == 401  # not signed in until the code is given
    r = anon.post("/api/auth/login/mfa", json={"code": totp.now()}, headers={"X-CSRF-Token": csrf})
    assert r.status_code == 200
    assert anon.get("/api/drafts").status_code == 200


def test_password_reset_flow(make_client, anon, app_env):
    make_client()
    r = anon.post("/api/auth/reset/request", json={"email": "user@example.test"})
    assert r.status_code == 200
    mail = list(config.settings.dev_mail_dir.iterdir())
    assert len(mail) == 1
    token = mail[0].read_text().split("token=")[1].strip()
    r = anon.post("/api/auth/reset/confirm", json={"token": token, "new_password": "Brand-new-pass-456"})
    assert r.status_code == 200
    assert anon.post("/api/auth/reset/confirm", json={"token": token, "new_password": "Other-pass-789x"}).status_code == 400
    assert anon.post("/api/auth/login", json={"email": "user@example.test", "password": "Brand-new-pass-456"}).status_code == 200
    # Unknown email gets the same answer.
    r2 = anon.post("/api/auth/reset/request", json={"email": "nobody@example.test"})
    assert r2.status_code == 200


def test_any_password_is_accepted(anon):
    r = anon.post("/api/auth/register", json={"email": "simple@example.test", "password": "abc"})
    assert r.status_code == 200, r.text
    assert anon.post("/api/auth/login", json={"email": "simple@example.test", "password": "abc"}).status_code == 200
    r = anon.post("/api/auth/register", json={"email": "empty@example.test", "password": ""})
    assert r.status_code in (403, 422)  # registration is closed after the first account, and empty is refused anyway


def test_forgot_password_with_recovery_code(anon, make_client, app_env):
    r = anon.post("/api/auth/register", json={"email": "owner@example.test", "password": "first"})
    code = r.json()["recovery_code"]
    assert len(code) == 19 and code.count("-") == 3
    assert r.json()["has_recovery_code"] is True
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as other:
        # A wrong code is refused and changes nothing.
        bad = other.post("/api/auth/reset/recovery", json={"email": "owner@example.test",
                                                            "recovery_code": "AAAA-BBBB-CCCC-DDDD", "new_password": "x"})
        assert bad.status_code == 400
        assert other.post("/api/auth/login", json={"email": "owner@example.test", "password": "first"}).status_code == 200
        # The right code, typed in lower case without dashes, works and signs in.
        ok = other.post("/api/auth/reset/recovery", json={"email": "Owner@example.test",
                                                           "recovery_code": code.replace("-", "").lower(),
                                                           "new_password": "second"})
        assert ok.status_code == 200, ok.text
        body = ok.json()
        assert body["signed_in"] is True and body["recovery_code"] != code
        assert other.get("/api/drafts").status_code == 200
    # Every other device was signed out, the old password and the old code no longer work.
    assert anon.get("/api/drafts").status_code == 401
    assert anon.post("/api/auth/login", json={"email": "owner@example.test", "password": "first"}).status_code == 401
    again = anon.post("/api/auth/reset/recovery", json={"email": "owner@example.test", "recovery_code": code,
                                                        "new_password": "third"})
    assert again.status_code == 400
    # The new code works.
    r = anon.post("/api/auth/reset/recovery", json={"email": "owner@example.test",
                                                    "recovery_code": body["recovery_code"], "new_password": "third"})
    assert r.status_code == 200


def test_recovery_code_can_be_remade_with_password(make_client, anon):
    c = make_client()
    assert c.post("/api/auth/recovery-code", json={"password": "wrong"}).status_code == 401
    r = c.post("/api/auth/recovery-code", json={"password": "Synthetic-pass-123"})
    code = r.json()["recovery_code"]
    r = anon.post("/api/auth/reset/recovery", json={"email": "user@example.test", "recovery_code": code,
                                                    "new_password": "new"})
    assert r.status_code == 200


def test_recovery_reset_keeps_two_step_check(make_client, anon):
    c = make_client()
    setup = c.post("/api/auth/mfa/setup").json()
    totp = pyotp.TOTP(setup["secret"])
    c.post("/api/auth/mfa/enable", json={"code": totp.now()})
    code = c.post("/api/auth/recovery-code", json={"password": "Synthetic-pass-123"}).json()["recovery_code"]
    r = anon.post("/api/auth/reset/recovery", json={"email": "user@example.test", "recovery_code": code,
                                                    "new_password": "new"})
    assert r.status_code == 200 and r.json()["signed_in"] is False
    assert anon.get("/api/drafts").status_code == 401
    assert anon.post("/api/auth/login", json={"email": "user@example.test", "password": "new"}).json()["mfa_required"]


def test_production_configuration_checks(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("PUBLIC_URL", "http://localhost:8000")
    monkeypatch.setenv("DATABASE_URL", "sqlite:///x.db")
    s = config.Settings()
    probs = " ".join(s.production_problems())
    assert "https" in probs and "PostgreSQL" in probs and "localhost" in probs
    monkeypatch.setenv("PUBLIC_URL", "https://contracts.example.com")
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@db/contracts")
    monkeypatch.setenv("ALLOW_REGISTRATION", "false")
    assert config.Settings().production_problems() == []


def test_security_headers(anon):
    r = anon.get("/api/health")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert r.headers["cache-control"] == "no-store"
