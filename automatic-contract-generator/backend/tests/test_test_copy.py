"""The local test copy: seeded test admin and synthetic sample data, with guards around real data."""
import pytest

from app import config, devseed


def test_seed_refused_unless_test_copy(app_env, monkeypatch):
    monkeypatch.setattr(config.settings, "test_copy", False)
    with pytest.raises(devseed.SeedRefused):
        devseed.seed()


def test_seed_refused_on_a_database_with_a_real_account(app_env, monkeypatch, make_client):
    make_client("someone@example.test")
    monkeypatch.setattr(config.settings, "test_copy", True)
    with pytest.raises(devseed.SeedRefused):
        devseed.seed()


def test_seed_makes_admin_and_complete_samples(app_env, monkeypatch, anon):
    monkeypatch.setattr(config.settings, "test_copy", True)
    assert devseed.seed() == "seeded"
    assert devseed.seed() == "already"  # running again changes nothing
    r = anon.post("/api/auth/login", json={"email": devseed.TEST_EMAIL, "password": devseed.TEST_PASSWORD})
    assert r.status_code == 200
    assert anon.get("/api/auth/status").json()["test_copy"] is True
    assert len(anon.get("/api/people").json()) == 4
    assert len(anon.get("/api/properties").json()) == 2
    drafts = anon.get("/api/drafts").json()
    assert len(drafts) == 3
    reviews = [anon.get(f"/api/drafts/{d['id']}/review").json() for d in drafts]
    assert sum(1 for rv in reviews if rv["ready"]) == 2
    assert sum(1 for rv in reviews if rv["complete"]) == 1
    kept = anon.get("/api/contracts").json()
    assert len(kept) == 1
    assert anon.get(f"/api/contracts/{kept[0]['id']}").json()["data"]["values"]  # values were read


def test_test_copy_flag_is_a_production_problem(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("TEST_COPY", "true")
    assert any("TEST_COPY" in p for p in config.Settings().production_problems())
