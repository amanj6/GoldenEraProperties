"""The secured one-computer production setup (SQLite on the host's own disk). Synthetic data only."""
import os
import sqlite3

import pytest
from fastapi.testclient import TestClient

from app import config


@pytest.fixture()
def sc_env(tmp_path, monkeypatch):
    if os.environ.get("TEST_DATABASE_URL"):
        pytest.skip("SQLite-only tests")
    data = tmp_path / "data"
    from app.backup import make_private_dir

    make_private_dir(data)  # owner-only, as scripts/setup-windows.ps1 does (icacls on Windows)
    for k, v in {"APP_ENV": "production", "DEPLOYMENT": "single-computer", "PUBLIC_URL": "https://192.168.1.50",
                 "TRUST_PROXY": "true", "HOST": "127.0.0.1", "ALLOW_REGISTRATION": "false", "DATA_DIR": str(data),
                 "DATABASE_URL": f"sqlite:///{(data / 'app.db').as_posix()}"}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("TEST_COPY", raising=False)
    from app import db

    config.reload_settings()
    db.reset_engine()
    yield data
    db.reset_engine()


def test_secured_sqlite_setup_passes_and_starts(sc_env):
    assert config.settings.production_problems() == []
    from app.main import app

    with TestClient(app, base_url="https://testserver") as c:
        assert c.get("/api/health").json() == {"ok": True}
        # Authentication stays on: nothing is readable without signing in.
        assert c.get("/api/drafts").status_code == 401
    con = sqlite3.connect(sc_env / "app.db")
    assert con.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    con.close()
    from app import db

    with db.engine().connect() as conn:
        assert conn.exec_driver_sql("PRAGMA synchronous").scalar() == 2  # FULL
        assert conn.exec_driver_sql("PRAGMA busy_timeout").scalar() == 5000


def test_sqlite_without_the_explicit_setup_is_still_refused(sc_env, monkeypatch):
    monkeypatch.delenv("DEPLOYMENT")
    assert any("PostgreSQL" in p for p in config.Settings().production_problems())
    monkeypatch.setenv("DEPLOYMENT", "single-computer")
    monkeypatch.delenv("DATABASE_URL")  # the implicit default file isn't enough either
    assert any("PostgreSQL" in p for p in config.Settings().production_problems())


@pytest.mark.parametrize("key,value,expect", [
    ("HOST", "0.0.0.0", "HOST must be 127.0.0.1"),
    ("TRUST_PROXY", "false", "TRUST_PROXY"),
    ("PUBLIC_URL", "http://192.168.1.50", "https://"),
    ("PUBLIC_URL", "https://localhost", "localhost"),
    ("ALLOW_REGISTRATION", "true", "ALLOW_REGISTRATION"),
    ("DATABASE_URL", "sqlite:///relative/app.db", "full path"),
    # A full path on this system: Windows needs a drive letter, or the path isn't absolute at all.
    ("DATABASE_URL", "sqlite:///C:/nonexistent-folder-xyz/app.db" if os.name == "nt"
     else "sqlite:////nonexistent-folder-xyz/app.db", "doesn't exist"),
])
def test_each_protection_is_checked(sc_env, monkeypatch, key, value, expect):
    monkeypatch.setenv(key, value)
    probs = " ".join(config.Settings().production_problems())
    assert expect in probs, probs


@pytest.mark.skipif(os.name == "nt", reason="POSIX permissions")
def test_folder_open_to_other_accounts_is_refused(sc_env):
    os.chmod(sc_env, 0o755)
    assert any("other accounts" in p for p in config.Settings().production_problems())
    from app.main import app

    with pytest.raises(RuntimeError):
        with TestClient(app):
            pass


def test_damaged_database_file_stops_start_up(sc_env):
    from app import db
    from app.main import app

    with TestClient(app, base_url="https://testserver"):
        pass
    db.reset_engine()
    f = sc_env / "app.db"
    raw = bytearray(f.read_bytes())
    raw[100:4096] = b"\xff" * (4096 - 100)  # overwrite the start of the schema page
    f.write_bytes(bytes(raw))
    for extra in ("app.db-wal", "app.db-shm"):
        (sc_env / extra).unlink(missing_ok=True)
    with pytest.raises(RuntimeError, match="integrity"):
        with TestClient(app):
            pass


def test_backup_reads_one_moment_while_the_app_is_writing(sc_env, monkeypatch):
    """A save in progress (not yet committed) neither blocks the backup nor half-appears in it."""
    from app import backup, db
    from app.main import app

    with TestClient(app, base_url="https://testserver"):
        pass
    writer = sqlite3.connect(sc_env / "app.db", isolation_level=None)
    writer.execute("BEGIN IMMEDIATE")
    writer.execute("INSERT INTO saved_clauses (id, user_id, title, text, sensitive, created_at, updated_at) "
                   "SELECT 'c1', id, 'T', 'Synthetic clause', 0, '2027-01-01', '2027-01-01' FROM users")
    writer.execute("INSERT INTO users (id, email, password_hash, mfa_enabled, failed_logins, created_at, updated_at) "
                   "VALUES ('u1', 'pending@example.test', 'x', 0, 0, '2027-01-01', '2027-01-01')")
    try:
        data = backup.read_tables(config.settings.db_url)
        assert data["tables"]["users"] == []  # only committed data
        p = backup.make_backup(sc_env.parent / "bk", "synthetic-backup-passphrase")
        assert backup.load_backup(p, "synthetic-backup-passphrase")["counts"]["users"] == 0
    finally:
        writer.execute("ROLLBACK")
        writer.close()
    assert "Latest encrypted backup" in backup.last_backup_note(sc_env.parent / "bk")
    assert "No encrypted backup" in backup.last_backup_note(sc_env.parent / "none")
    db.reset_engine()
