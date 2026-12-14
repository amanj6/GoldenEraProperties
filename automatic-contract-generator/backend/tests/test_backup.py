"""Protected backups, restore into a separate copy, and SQLite -> PostgreSQL. Synthetic data only.
The original data must be byte-for-byte unchanged by every one of these."""
import os
import stat
from pathlib import Path

import pytest
from conftest import new_draft

PASS = "synthetic-backup-passphrase"


def _seed(c):
    c.post("/api/people", json={"kind": "person", "data": {"name": "Sample Q Tenantson", "eid": "784-1990-0000002-2"}})
    c.post("/api/properties", json={"data": {"building_name": "Example Tower A", "property_no": "0907"}})
    d = new_draft(c)
    c.put(f"/api/drafts/{d['id']}", json={"revision": d["revision"], "data": {
        **d["data"], "fields": {**d["data"]["fields"], "tenant_name": {"v": "Sample Q Tenantson", "src": {"type": "manual"}}}}})
    c.put("/api/settings", {"contract_date_default": "today"})


def _counts(c):
    return {"people": len(c.get("/api/people").json()), "properties": len(c.get("/api/properties").json()),
            "drafts": len(c.get("/api/drafts").json())}


def _sha(p: Path) -> str:
    from app.backup import file_sha256

    return file_sha256(p)


@pytest.fixture()
def sqlite_only(app_env):
    if os.environ.get("TEST_DATABASE_URL"):
        pytest.skip("this test makes its own SQLite source")
    return app_env


def test_backup_is_encrypted_private_and_restores_into_a_separate_copy(make_client, sqlite_only, monkeypatch):
    from app import backup, config, db

    c = make_client()
    _seed(c)
    before = _counts(c)
    live = Path(config.settings.data_dir) / "app.db"
    db.reset_engine()  # the app's own connections close and fold the write-ahead log into the file
    sha_before = _sha(live)
    monkeypatch.setenv("SMTP_PASSWORD", "synthetic-secret-value")

    out = sqlite_only / "backups"
    path = backup.make_backup(out, PASS)
    raw = path.read_bytes()
    assert raw.startswith(backup.MAGIC)
    for plain in (b"Tenantson", b"784-1990", b"Example Tower", b"synthetic-secret-value", b"user@example.test"):
        assert plain not in raw  # encrypted: nothing readable
    if os.name != "nt":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        assert stat.S_IMODE(out.stat().st_mode) == 0o700

    with pytest.raises(backup.BackupError):
        backup.load_backup(path, "wrong-passphrase")
    tampered = path.with_name("t.gepbak")
    tampered.write_bytes(raw[:-5] + b"xxxxx")
    with pytest.raises(backup.BackupError):
        backup.load_backup(tampered, PASS)

    pl = backup.load_backup(path, PASS)
    assert "sessions" not in pl["tables"] and "password_resets" not in pl["tables"]
    assert pl["secrets_not_included"] == ["SMTP_PASSWORD"] and "SMTP_PASSWORD" not in pl["settings"]
    assert pl["counts"]["users"] == 1 and pl["counts"]["drafts"] == before["drafts"]

    # Restore into a separate folder; refuse a folder that already has data.
    copy_dir = sqlite_only / "restored"
    _, counts = backup.restore_into(pl, into=copy_dir)
    assert counts["people"] == before["people"] and counts["drafts"] == before["drafts"]
    with pytest.raises(backup.BackupError):
        backup.restore_into(pl, into=copy_dir)
    assert _sha(live) == sha_before, "the original database changed"

    # The copy works as an app: same password signs in, same contents; sessions weren't copied.
    monkeypatch.setenv("DATA_DIR", str(copy_dir))
    config.reload_settings()
    db.reset_engine()
    c2 = make_client(register=False)
    assert _counts(c2) == before
    assert c2.get("/api/people").json()[0]["data"]["name"] == "Sample Q Tenantson"
    assert c2.get("/api/settings").json()["contract_date_default"] == "today"
    assert _sha(live) == sha_before


def test_copy_sqlite_to_postgres(make_client, sqlite_only, monkeypatch):
    target = os.environ.get("TEST_PG_TARGET_URL") or os.environ.get("TEST_PG_URL")
    if not target:
        pytest.skip("set TEST_PG_TARGET_URL to an empty, throwaway PostgreSQL database")
    import sqlalchemy as sa

    from app import backup, config, db

    eng = sa.create_engine(target)
    with eng.begin() as conn:
        conn.execute(sa.text("DROP SCHEMA public CASCADE; CREATE SCHEMA public"))
    eng.dispose()
    c = make_client()
    _seed(c)
    before = _counts(c)
    live = Path(config.settings.data_dir) / "app.db"
    db.reset_engine()  # the app's own connections close and fold the write-ahead log into the file
    sha_before = _sha(live)
    counts = backup.copy_to_postgres(target)
    assert counts["drafts"] == before["drafts"] and counts["users"] == 1
    assert _sha(live) == sha_before
    with pytest.raises(backup.BackupError):  # never into a database that has data
        backup.copy_to_postgres(target)
    # The app runs on the PostgreSQL copy: same sign-in, same contents.
    monkeypatch.setenv("DATABASE_URL", target)
    config.reload_settings()
    db.reset_engine()
    c2 = make_client(register=False)
    assert _counts(c2) == before
    assert _sha(live) == sha_before
