"""Milestone 2A, readiness for a first genuine token count (Change A). Everything is made up: a synthetic ledger, key, flyer and
provider in this test's temporary folder. In the delivered app every live lock stays closed."""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
from datetime import timedelta

import httpx
import pytest

from app import ai_budget, ai_jobs, config, db, deals, flyer_openai as fo, posts
from app.providers import openai_api, secrets
from tests.test_2a_openai import Stop, _cli, _on, _Wire, ai, counted, live, readable, reconcile, rows, spends, stop_at  # noqa: F401
from tests.test_2a_reading import cover
from tests.test_2a_single_flyer import start

mac = pytest.mark.skipif(sys.platform == "win32", reason="flyer reading is for the Mac only")
NOTE = "Help Centre rechecked today; the usage page shows no charge for this request."
SECRET = "Demo Tower call +971 50 000 0000 sk-secret-value"


def run(capsys, *a):
    capsys.readouterr()
    if a[0] in ("status", "preflight", "ledger-identity"):
        db.reset_connection()                                            # really a window of its own, with the app closed
    try:
        code = _cli().main([str(x) for x in a])
    except SystemExit as e:
        code = e.code
    o = capsys.readouterr()
    return code, (json.loads(o.out) if o.out.startswith("{") else {}), o.out + o.err


def disk(root):
    """Every file and folder below, with its bytes, rights and time of change."""
    return {str(p.relative_to(root)): (p.lstat().st_mode, p.lstat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else "")
            for p in sorted(root.rglob("*"))}


def closed(monkeypatch):
    """The app as delivered: nothing live, no stand-in either."""
    monkeypatch.setattr(openai_api, "TRANSPORT", None)
    monkeypatch.setattr(openai_api, "LIVE_AUTHORISED", False)
    monkeypatch.setattr(openai_api, "PILOT_MANIFEST", None)
    monkeypatch.delenv("GEP_OPENAI_LIVE", raising=False)


def later(monkeypatch, minutes=16):
    real = ai_budget.now
    monkeypatch.setattr(ai_budget, "now", lambda: real() + timedelta(minutes=minutes))


def interrupted(client, monkeypatch, point):
    pid = start(client)
    pic = fo.prepare(pid)["picture"]
    with monkeypatch.context() as m:
        stop_at(m, point)
        with pytest.raises(Stop):
            fo.count(pid, pic)
    db.reset_connection()
    return pid, pic


# ------------------------------------------------------------------ B1: the full fingerprint of the ledger

def test_the_full_fingerprint_is_shown_without_anything_private(monkeypatch, capsys, isolated):
    monkeypatch.setattr(ai_budget, "AUTO_MOCK_LEDGER", False)
    ai_budget.init_ledger("live")
    secrets.save_openai_key("sk-dummy-not-real")
    ids, before = json.loads(ai_budget.installation_file().read_text()), disk(isolated)
    code, out, said = run(capsys, "ledger-identity")
    assert code == 0 and re.fullmatch("[0-9a-f]{64}", out["identity"]) and disk(isolated) == before
    assert not [x for x in (ids["installation_id"], ids["ledger_id"], ids["created_at"], "sk-dummy", str(isolated), "ledger.db") if x in said]
    assert out["identity"] == ai_budget.verify_live()                    # exactly what a reviewed approval has to name


@pytest.mark.parametrize("case", ["missing", "mock", "blank", "no installation", "other installation"])
def test_no_fingerprint_for_a_ledger_that_is_not_trusted(monkeypatch, capsys, isolated, case):
    monkeypatch.setattr(ai_budget, "AUTO_MOCK_LEDGER", False)
    if case != "missing":
        ai_budget.init_ledger("mock" if case == "mock" else "live")
    if case == "blank":
        ai_budget.db_path().write_bytes(b"")
    elif case == "no installation":
        ai_budget.installation_file().unlink()
    elif case == "other installation":
        ai_budget.installation_file().write_text('{"installation_id": "x", "ledger_id": "x"}')
    before = disk(isolated)
    code, out, said = run(capsys, "ledger-identity")
    assert code == 2 and said.startswith("Refused: ") and not out and not re.search("[0-9a-f]{12}", said) and str(isolated) not in said
    assert disk(isolated) == before


# ------------------------------------------------------------------ B2: an interrupted count, with every live lock closed

@mac
def test_an_interrupted_count_that_was_answered_is_kept_for_a_person(client, ai, monkeypatch, capsys):
    pid, pic = interrupted(client, monkeypatch, "after_answer")
    with monkeypatch.context() as m:
        closed(m)
        code, out, _ = run(capsys, "count-recover", pid)
        (r,) = out["counts"]
        assert code == 0 and (r["state"], r["input_tokens"]) == ("cost open", 6_000) and spends() == [("unresolved", 27_500, None)]
        assert "free" in r["next"] and r["spend_id"] in r["next"]
        assert run(capsys, "count-recover", pid)[1] == out                 # asked twice: the same, and nothing moves
        assert run(capsys, "reconcile", r["spend_id"], "--actual-usd", "0", "--note", NOTE)[0] == 0
        assert run(capsys, "count-recover", pid)[1]["state"] == "nothing to recover"
    assert len(ai.sent) == 1 and spends() == [("settled", 27_500, 0)] and fo.count(pid, pic)["sent"] is False
    assert fo.read_deal(pid, pic)["ok"] and len(ai.sent) == 2


@mac
def test_an_interrupted_count_without_an_answer_is_never_free_by_itself(client, ai, monkeypatch, capsys):
    pid, pic = interrupted(client, monkeypatch, "after_attempt")
    with monkeypatch.context() as m:
        closed(m)
        (r,) = run(capsys, "count-recover", pid)[1]["counts"]
        assert r["state"] == "waiting" and spends() == [("reserved", 27_500, None)]        # another window may still be waiting
        later(m)
        (r,) = run(capsys, "count-recover", pid)[1]["counts"]
        assert (r["state"], r["input_tokens"]) == ("cost open", None) and spends() == [("unresolved", 27_500, None)]
        assert "--actual-usd 0" not in r["next"] and "usage" in r["next"]
        for how in (["--actual-usd", "0"], ["--unbilled"], ["--unbilled", "--note", "ok"], ["--actual-usd", "0.01"]):
            code, _, said = run(capsys, "reconcile", r["spend_id"], *how)
            assert code == 2 and "--note" in said and spends() == [("unresolved", 27_500, None)]
        assert run(capsys, "reconcile", r["spend_id"], "--unbilled", "--note", NOTE)[0] == 0
    assert not ai.sent and spends()[0][0] == "released"
    r = fo.count(pid, pic)                                               # decided or not: this exact request is over
    assert r["code"] in ("already_attempted", "duplicate") and r["sent"] is False and not ai.sent
    with pytest.raises(deals.DealError, match="were not counted"):
        fo.read_deal(pid, pic)


@mac
def test_a_count_that_provably_never_left_is_given_back_and_can_be_asked_once(client, ai, monkeypatch, capsys):
    pid, pic = interrupted(client, monkeypatch, "after_reserve")
    with monkeypatch.context() as m:
        closed(m)
        (r,) = run(capsys, "count-recover", pid)[1]["counts"]
        assert r["state"] == "not sent" and spends()[0][0] == "released"
    assert fo.count(pid, pic)["ok"] and len(ai.sent) == 1


@mac
def test_recovery_in_a_second_window_cannot_race_the_sending_one(client, ai, monkeypatch):
    pid = start(client)
    pic = fo.prepare(pid)["picture"]
    stop_at(monkeypatch, "after_reserve", lambda: fo.recover_count(pid))
    r = fo.count(pid, pic)
    assert r["sent"] is False and not ai.sent and spends() == [("released", 27_500, 0)]


@mac
@pytest.mark.parametrize("what", ["deleted", "switched off", "recorded", "unsafe"])
def test_recovery_needs_only_the_ledger_and_a_private_answer(client, ai, monkeypatch, what):
    pid, _ = interrupted(client, monkeypatch, "after_answer")
    if what == "deleted":
        client.delete(f"/api/posts/{pid}")
    elif what == "switched off":
        monkeypatch.setattr(config, "SINGLE_FLYER_DEALS", False)
        monkeypatch.setattr(config, "FLYER_READING", False)
    (job,) = rows("SELECT id FROM ai_jobs")
    if what == "recorded":
        with ai_budget.tx() as c:
            ai_jobs._mark_submitted(c, job["id"], "standard")
    elif what == "unsafe":
        os.chmod(fo.answer_file(job["id"]), 0o644)
    closed(monkeypatch)
    (r,) = fo.recover_count(pid)["counts"]
    assert r["state"] == "cost open" and r["input_tokens"] == (None if what == "unsafe" else 6_000) and spends() == [("unresolved", 27_500, None)]
    assert ("--actual-usd 0" in r["next"]) is (what != "unsafe")


@mac
@pytest.mark.parametrize("fail", ["timeout", 400, 408, 429, 500])
def test_a_lost_or_refused_count_says_what_is_open(client, ai, capsys, fail):
    pid = start(client)
    pic = fo.prepare(pid)["picture"]
    ai.fail(f"POST {fo.COUNT}", fail)
    r = fo.count(pid, pic)
    (sid,) = [x["id"] for x in rows("SELECT id FROM ai_spend")]
    assert not r["ok"] and sid in r["next"] and "--actual-usd 0" not in r["next"]
    (again,) = run(capsys, "count-recover", pid)[1]["counts"]
    assert again["state"] == "cost open" and spends() == [("unresolved", 27_500, None)]
    assert run(capsys, "reconcile", sid, "--unbilled")[0] == 2 and fo.count(pid, pic)["sent"] is False


@mac
@pytest.mark.parametrize("error", [httpx.DecodingError(SECRET), httpx.TooManyRedirects(SECRET), httpx.InvalidURL(SECRET), RuntimeError(SECRET), UnicodeError(SECRET)])
@pytest.mark.parametrize("kind", ["count", "read"])
def test_an_unexpected_connection_error_is_held_and_never_repeated(client, ai, monkeypatch, caplog, error, kind):
    pid, pic = counted(client, ai) if kind == "read" else (start(client), None)
    pic = pic or fo.prepare(pid)["picture"]
    n = []

    def broken(request):
        n.append(1)
        raise error
    monkeypatch.setattr(openai_api, "TRANSPORT", httpx.MockTransport(broken))
    r = (fo.count if kind == "count" else fo.read_deal)(pid, pic)
    assert not r["ok"] and len(n) == 1 and spends()[-1] == ("unresolved", 27_500 if kind == "count" else 152_500, None)
    kept = json.dumps([r, posts.get(pid), rows("SELECT * FROM ai_spend"), rows("SELECT * FROM ai_jobs"), rows("SELECT * FROM ai_job_items"), rows("SELECT * FROM ai_events")], default=str)
    assert "Demo Tower call" not in kept + caplog.text and "sk-secret" not in kept + caplog.text
    if kind == "count":
        assert fo.count(pid, pic)["sent"] is False
    else:
        with pytest.raises(deals.DealError):
            fo.prepare(pid)
    assert len(n) == 1


@mac
def test_a_paid_reading_that_was_interrupted_is_not_settled_by_counting_recovery(client, ai, monkeypatch):
    pid, pic = counted(client, ai)
    with monkeypatch.context() as m:
        stop_at(m, "after_attempt")
        with pytest.raises(Stop):
            fo.read_deal(pid, pic)
    before = spends()
    assert fo.recover_count(pid)["state"] == "nothing to recover" and spends() == before


# ------------------------------------------------------------------ B3: is this one request ready, and is it allowed?

@pytest.fixture
def ready(client, ai, live, monkeypatch):
    """Everything approved, in this test's memory only."""
    monkeypatch.setattr(ai_budget, "READING_APPROVED", True)
    pid = start(client)
    return pid, live(pid)


def flight(capsys, kind, pid, pic):
    code, out, said = run(capsys, "preflight", kind, pid, "--picture", pic)
    assert code == 0, said
    assert out["dispatch_possible"] is (out["offline_ready"] and out["permission_to_dispatch"]) and out["blocking"] == out["to_prepare"] + out["not_permitted"]
    return out


@mac
def test_a_fully_approved_count_is_reported_ready_and_then_really_goes(client, ai, ready, capsys):
    out = flight(capsys, "count", *ready)
    assert out["dispatch_possible"] and not out["blocking"] and out["request"]["hold"] == "USD 0.0275" and not ai.calls
    assert flight(capsys, "read", *ready)["offline_ready"] is False       # not counted yet
    assert fo.count(*ready)["ok"]
    out = flight(capsys, "count", *ready)
    assert not out["dispatch_possible"] and any("already sent" in x for x in out["to_prepare"])
    assert any("reconciled" in x for x in flight(capsys, "read", *ready)["to_prepare"])
    reconcile(actual=0)
    assert flight(capsys, "read", *ready)["dispatch_possible"] and len(ai.sent) == 1


@mac
def test_prepared_offline_is_not_permission_to_send(client, ai, ready, monkeypatch, capsys):
    closed(monkeypatch)
    monkeypatch.setattr(ai_budget, "READING_APPROVED", False)
    db.set_settings({"openai_enabled": False, "openai_live": False})
    out = flight(capsys, "count", *ready)
    assert out["offline_ready"] and not out["permission_to_dispatch"] and not out["dispatch_possible"]
    said = " ".join(out["not_permitted"])
    for part in ("not authorised", "setting for live", "GEP_OPENAI_LIVE", "no reviewed pilot approval", "provisional", "switched off"):
        assert part in said, part                                         # every reason at once, not only the first


PREPARE = ["no picture", "other picture", "cover", "reading switch", "deal switch", "frozen", "open pilot item", "pilot room", "ceiling", "storage", "folder link"]
PERMIT = ["amounts", "code", "live setting", "environment", "environment key", "key", "manifest", "empty manifest", "other request", "other kind", "cap", "two",
          "other ledger", "disabled"]


@mac
@pytest.mark.parametrize("what", PREPARE + PERMIT)
def test_each_missing_condition_is_reported_and_really_refuses(client, ai, ready, live, monkeypatch, capsys, isolated, what):
    pid, pic = ready
    m = openai_api.PILOT_MANIFEST

    def manifest(**change):
        monkeypatch.setattr(openai_api, "PILOT_MANIFEST", dict(m, items=[i | change for i in m["items"]]))
    if what in ("no picture", "other picture"):
        pic = {"no picture": "", "other picture": "0" * 64}[what]
    elif what == "cover":
        cover(client, pid)
    elif what in ("reading switch", "deal switch"):
        monkeypatch.setattr(config, "FLYER_READING" if what == "reading switch" else "SINGLE_FLYER_DEALS", False)
    elif what == "frozen":
        with ai_budget.tx() as c:
            ai_budget.freeze(c, "test")
    elif what == "open pilot item":
        with ai_budget.tx() as c:
            ai_budget.reserve(c, "pilot", "writing", 1_000, "x", 0, db.get_settings())
    elif what in ("pilot room", "ceiling"):
        monkeypatch.setattr(ai_budget, "PILOT" if what == "pilot room" else "CEILING", 27_499)
    elif what == "storage":
        monkeypatch.setattr(fo, "PRIVATE_STORAGE", False)
    elif what == "folder link":
        fo.folder().rename(isolated / "elsewhere")
        fo.folder().symlink_to(isolated / "elsewhere")
    elif what == "amounts":
        monkeypatch.setattr(ai_budget, "READING_APPROVED", False)
    elif what == "code":
        monkeypatch.setattr(openai_api, "LIVE_AUTHORISED", False)
    elif what in ("live setting", "disabled"):
        db.set_settings({"openai_live" if what == "live setting" else "openai_enabled": False})
    elif what == "environment":
        monkeypatch.setenv("GEP_OPENAI_LIVE", "0")
    elif what == "environment key":
        monkeypatch.setenv("GEP_OPENAI_API_KEY", "sk-dummy-not-real")
    elif what == "key":
        secrets.remove_openai_key()
    elif what == "manifest":
        monkeypatch.setattr(openai_api, "PILOT_MANIFEST", None)
    elif what == "other ledger":
        monkeypatch.setattr(openai_api, "PILOT_MANIFEST", dict(m, identity="0" * 64))
    else:
        manifest(**{"empty manifest": {}, "other request": {"payload_sha256": "0" * 64}, "other kind": {"kind": "copy"}, "cap": {"max_micro": 27_499}, "two": {"count": 2}}[what])
        if what == "empty manifest":
            monkeypatch.setattr(openai_api, "PILOT_MANIFEST", dict(m, items=[]))
    db.reset_connection()
    before = disk(isolated)
    out = flight(capsys, "count", pid, pic)
    assert disk(isolated) == before
    assert not out["dispatch_possible"] and out["to_prepare" if what in PREPARE else "not_permitted"], out
    assert not out["not_permitted" if what in PREPARE else "to_prepare"], out        # and it is not confused with the other half
    try:
        assert fo.count(pid, pic).get("sent") is False
    except (deals.DealError, posts.Conflict):
        pass
    assert not ai.calls


@mac
def test_the_general_report_never_calls_an_unchecked_flyer_request_ready(client, ai, ready, monkeypatch, capsys):
    """Without a named flyer the exact picture cannot be compared, so the answer is no, and it says how to ask."""
    out = run(capsys, "preflight")[1]
    assert out["dispatch_possible"] is False and any("preflight count" in x for x in out["blocking"])
    monkeypatch.setattr(ai_budget, "READING_APPROVED", False)
    assert any("provisional" in x for x in run(capsys, "preflight")[1]["blocking"])


@pytest.mark.parametrize("a", [["count"], ["count", "nope"], ["other", "x"]])
def test_an_unclear_question_gets_no_ready_answer(client, ai, capsys, a):
    code, out, said = run(capsys, "preflight", *a, "--picture", "0" * 64)
    assert (code == 2 and "Refused" in said) or out["dispatch_possible"] is False


# ------------------------------------------------------------------ B4: looking changes nothing

LOOKS = [["preflight"], ["preflight", "count"], ["status"], ["ledger-identity"]]


@mac
@pytest.mark.parametrize("state", ["new ledger", "used ledger", "nothing at all"])
@pytest.mark.parametrize("a", LOOKS, ids=" ".join)
def test_looking_changes_no_byte_and_never_opens_the_key(client, ai, monkeypatch, capsys, isolated, state, a):
    monkeypatch.setattr(ai_budget, "AUTO_MOCK_LEDGER", False)
    pid = start(client)
    if state != "nothing at all":
        ai_budget.init_ledger("live")
        secrets.save_openai_key("sk-dummy-not-real")
        pic = fo.prepare(pid)["picture"]
        if state == "used ledger":
            fo.count(pid, pic)
        extra = [pid, "--picture", pic]
    else:
        extra = [pid, "--picture", "0" * 64]
        monkeypatch.setattr(config, "DATA_DIR", isolated / "not-there")
    db.reset_connection()

    def opened():
        raise AssertionError("the key was read")
    monkeypatch.setattr(secrets, "load_openai_key", opened)
    before = disk(isolated)
    code, out, said = run(capsys, *a, *(extra if len(a) == 2 else []))
    assert disk(isolated) == before and "sk-dummy" not in said and "Traceback" not in said
    assert code == (2 if a == ["ledger-identity"] and state == "nothing at all" else 0)
    if a[0] == "preflight":
        assert out["key"] == ("stored, not opened" if state != "nothing at all" else "missing")


KILLED = """
import os, sqlite3, sys
c = sqlite3.connect(sys.argv[1], isolation_level=None)
c.execute("PRAGMA journal_mode=WAL")
c.execute(sys.argv[2])
os._exit(9)
"""


SPEND = ("INSERT INTO ai_spend(id, envelope, purpose, reserved, state, opened_month, created_at, updated_at) "
         "VALUES ('a','pilot','writing',27500,'reserved','2026-12','2026-12-24','2026-12-24')")
WRITER = KILLED.replace("os._exit(9)", "print('ready', flush=True); sys.stdin.read(1); c.close()")


def refused_unchanged(capsys, monkeypatch, root):
    """Every look says no, invents nothing, opens no key and leaves every byte, the helper files' included."""
    def opened():
        raise AssertionError("the key was read")
    with monkeypatch.context() as m:
        m.setattr(secrets, "load_openai_key", opened)
        before = disk(root)
        assert {"ledger.db-wal", "ledger.db-shm"} & {x.rsplit("/")[-1] for x in before}
        st = run(capsys, "status")[1]
        assert st["spending"] == "blocked" and st["ledger"]["state"] == "untrusted" and "in use" in st["ledger"]["detail"] and "pilot" not in st
        out = run(capsys, "preflight")[1]
        assert not out["offline_ready"] and not out["dispatch_possible"] and any("in use" in x for x in out["to_prepare"]) and "open_pilot_items" not in out
        code, _, said = run(capsys, "ledger-identity")
        assert code == 2 and "in use" in said and not re.search("[0-9a-f]{12}", said)
        assert disk(root) == before


@pytest.mark.parametrize("where", ["this process", "another process"])
def test_a_ledger_with_an_open_writer_is_refused_not_read(monkeypatch, capsys, isolated, where):
    """Reading beside a living writer can change its helper file (byte 104 of ledger.db-shm, found by the external review), and
    leaving the side file out would overlook a reservation. So neither is done."""
    monkeypatch.setattr(ai_budget, "AUTO_MOCK_LEDGER", False)
    ai_budget.init_ledger("live")
    secrets.save_openai_key("sk-dummy-not-real")
    p = ai_budget.db_path()
    if where == "this process":
        w = sqlite3.connect(p, isolation_level=None)
        w.execute("PRAGMA journal_mode=WAL")
        w.execute(SPEND)
        close = w.close
    else:
        q = subprocess.Popen([sys.executable, "-c", WRITER, str(p), SPEND], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        assert q.stdout.readline().strip() == "ready"

        def close():
            q.communicate("x", timeout=20)
    try:
        assert p.with_name("ledger.db-wal").stat().st_size
        refused_unchanged(capsys, monkeypatch, isolated)
    finally:
        close()
    assert run(capsys, "status")[1]["pilot"] == 27_500 and run(capsys, "preflight")[1]["open_pilot_items"] == 1        # nothing was lost


def test_a_change_while_looking_is_noticed(isolated):
    from app import readonly
    f = isolated / "x.db"
    w = sqlite3.connect(f, isolation_level=None)
    w.execute("PRAGMA journal_mode=WAL")
    w.execute("CREATE TABLE t(x)")
    w.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    with pytest.raises(readonly.Busy):
        with readonly.opened(f) as c:
            assert c.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 0
            w.execute("INSERT INTO t VALUES (1)")
    w.close()


@pytest.mark.parametrize("helper", ["there", "gone"])
def test_what_a_killed_window_left_behind_is_refused_until_it_is_closed_properly(monkeypatch, capsys, isolated, helper):
    monkeypatch.setattr(ai_budget, "AUTO_MOCK_LEDGER", False)
    ai_budget.init_ledger("live")
    subprocess.run([sys.executable, "-c", KILLED, str(ai_budget.db_path()), SPEND])
    if helper == "gone":
        ai_budget.db_path().with_name("ledger.db-shm").unlink()
    refused_unchanged(capsys, monkeypatch, isolated)
    assert run(capsys, "count-recover", "any")[1]["state"] == "nothing to recover"           # what the message says to do
    assert run(capsys, "status")[1]["pilot"] == 27_500 and spends() == [("reserved", 27_500, None)]


def test_looking_does_not_update_an_older_app_database(capsys, isolated):
    db.get_settings()
    db.reset_connection()
    f = config.DATA_DIR / "golden_era.db"
    c = sqlite3.connect(f)
    c.execute("ALTER TABLE permits DROP COLUMN answers")
    c.commit()
    c.close()
    before = disk(config.DATA_DIR)
    assert run(capsys, "preflight")[0] == 0 and run(capsys, "status")[0] == 0 and disk(config.DATA_DIR) == before


def test_settings_that_cannot_be_read_are_not_reported_as_off(capsys, monkeypatch, isolated):
    """The app stopped badly and its helper file is gone: the settings are unknown, and the report says so."""
    db.reset_connection()
    f = config.DATA_DIR / "golden_era.db"
    subprocess.run([sys.executable, "-c", KILLED, str(f), "CREATE TABLE x(y)"])
    before = disk(isolated / "data")
    out = run(capsys, "preflight")[1]
    assert out["live_setting"] == "unknown" and out["spending_enabled"] == "unknown" and any("own data" in x for x in out["to_prepare"])
    assert run(capsys, "status")[1]["enabled"] == "unknown" and disk(isolated / "data") == before


@mac
def test_a_key_that_others_could_read_is_mentioned(client, ai, ready, capsys):
    os.chmod(config.secrets_dir() / "openai.json", 0o644)
    out = flight(capsys, "count", *ready)
    assert "others" in out["key"] and not out["dispatch_possible"]


# ------------------------------------------------------------------ B5: which of our own fields was refused

def refuse(monkeypatch, status=400, **error):
    monkeypatch.setattr(openai_api, "TRANSPORT", httpx.MockTransport(lambda r: httpx.Response(status, json={"error": {"message": SECRET, "type": SECRET} | error})))


def everything(pid, r, caplog):
    return json.dumps([r, posts.get(pid), *(rows(f"SELECT * FROM {t}") for t in ("ai_spend", "ai_jobs", "ai_job_items", "ai_events", "ai_trial_results"))], default=str) + caplog.text


@mac
@pytest.mark.parametrize("param,field", [("text.format", "text.format"), ("input[0].content[1].detail", "input.content.detail"), ("reasoning.effort", "reasoning.effort"),
                                         ("model", "model"), ("text.format.schema.properties." + SECRET, "text.format.schema"), ("prompt_cache_options", "prompt_cache_options"),
                                         (SECRET, None), ("models", None), ("Model", None), ("model\n" + SECRET, None), (["model"], None), ({"model": 1}, None), (7, None), (None, None),
                                         ("text." * 500, None)])
def test_only_our_own_field_names_are_kept(client, ai, monkeypatch, caplog, param, field):
    caplog.set_level("DEBUG")
    pid = start(client)
    refuse(monkeypatch, param=param, code="unknown_parameter")
    r = fo.count(pid, fo.prepare(pid)["picture"])
    assert r["rejected"] == {"http_status": 400, "field": field, "reason": "unknown_parameter"} and spends() == [("unresolved", 27_500, None)]
    kept = everything(pid, r, caplog)
    assert "Demo Tower call" not in kept and "sk-secret" not in kept and "text.text" not in kept
    note = rows("SELECT note FROM ai_spend")[0]["note"]
    assert "http_400" in note and "unknown_parameter" in note and (not field or f"field {field}" in note)


@mac
@pytest.mark.parametrize("body", [b"not json", b"[1]", b'"x"', b'{"error": "' + SECRET.encode() + b'"}', b'{"error": ["x"]}', b"null", b'{"error": {"code": ["x"], "param": "model"}}'])
def test_an_odd_refusal_is_still_held(client, ai, monkeypatch, caplog, body):
    pid = start(client)
    monkeypatch.setattr(openai_api, "TRANSPORT", httpx.MockTransport(lambda r: httpx.Response(422, content=body)))
    r = fo.count(pid, fo.prepare(pid)["picture"])
    assert r["code"] == "http_422" and r["rejected"]["http_status"] == 422 and r["rejected"]["reason"] is None and spends() == [("unresolved", 27_500, None)]
    assert SECRET not in everything(pid, r, caplog)


@mac
def test_an_unknown_reason_is_dropped_and_a_reading_says_the_same(client, ai, monkeypatch, caplog):
    pid, pic = counted(client, ai)
    refuse(monkeypatch, param="service_tier", code=SECRET)
    r = fo.read_deal(pid, pic)
    assert r["rejected"] == {"http_status": 400, "field": "service_tier", "reason": None} and "Demo Tower call" not in everything(pid, r, caplog)


# ------------------------------------------------------------------ as delivered

def test_everything_stays_locked_as_delivered(isolated):
    assert openai_api.LIVE_AUTHORISED is False and openai_api.PILOT_MANIFEST is None
    assert ai_budget.READING_APPROVED is False and ai_budget.CREATIVE_APPROVED is False
    assert (ai_budget.MONTHLY_BUDGET, ai_budget.CEILING, ai_budget.PILOT) == (15_000_000, 13_500_000, 1_000_000)
    env = {k: v for k, v in os.environ.items() if not k.startswith("GEP_")} | {"GEP_DATA_DIR": str(isolated / "d"), "GEP_SECRETS_DIR": str(isolated / "s")}
    code = "from app import config as c; print([c.SINGLE_FLYER_DEALS, c.FLYER_READING, c.DEAL_PERMITS, c.PERMIT_DEMO, c.CREATIVE_DESIGN])"
    r = subprocess.run([sys.executable, "-B", "-c", code], cwd=config.APP_ROOT, env=env, capture_output=True, text=True)
    assert r.stdout.strip() == str([False] * 5), r.stderr


# ------------------------------------------------------------------ after the independent safety review

@mac
@pytest.mark.parametrize("kind", ["count", "read"])
def test_a_sending_window_that_slept_cannot_be_written_off(client, ai, monkeypatch, capsys, kind):
    """The laptop slept between recording the attempt and sending. However long that takes, while that window lives nobody can
    declare the request lost, so nothing can be closed at zero and then still be sent."""
    pid, pic = counted(client, ai) if kind == "read" else (start(client), None)
    pic = pic or fo.prepare(pid)["picture"]
    seen = {}

    def asleep():
        with monkeypatch.context() as m:
            later(m, 600)
            (job,) = rows("SELECT id FROM ai_jobs WHERE status='submitting'")
            seen["state"] = ai_jobs._resume_one(ai_jobs._job(job["id"]), None)["state"]
            seen["spend"] = spends()[-1][0]
            (sid,) = [x["id"] for x in rows("SELECT id FROM ai_spend WHERE state='reserved'")]
            seen["close"] = run(capsys, "reconcile", sid, "--unbilled", "--note", NOTE)[0]
    stop_at(monkeypatch, "after_attempt", asleep)
    assert (fo.count if kind == "count" else fo.read_deal)(pid, pic)["ok"]
    assert seen == {"state": "waiting", "spend": "reserved", "close": 2}
    assert not list((config.ai_trial_dir() / "jobs").rglob("sending"))


@mac
def test_the_mark_of_a_sending_window_ends_with_its_process(isolated):
    code = "import os, sys; from app import flyer_openai as f; s = f.Sending(); s.hold('job1'); print(f.is_sending('job1'), flush=True); sys.stdin.read(1); os._exit(9)"
    p = subprocess.Popen([sys.executable, "-B", "-c", code], cwd=config.APP_ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                         env={"PATH": "/usr/bin", "GEP_DATA_DIR": str(config.DATA_DIR), "GEP_SECRETS_DIR": str(config.secrets_dir()), "GEP_AI_TRIAL_DIR": str(config.ai_trial_dir())})
    assert p.stdout.readline().strip() == "True" and fo.is_sending("job1")
    p.communicate("x", timeout=20)
    assert not fo.is_sending("job1") and not fo.is_sending("never")


@mac
def test_the_ledger_itself_wants_evidence_for_every_zero(client, ai):
    """Not only the command: whoever calls it. A plain billed amount for an answered request needs no words."""
    pid = start(client)
    fo.count(pid, fo.prepare(pid)["picture"])
    (sid,) = [x["id"] for x in rows("SELECT id FROM ai_spend")]
    for how in ((0, False), (None, True)):
        for note in ("", "ok", " " * 40):
            with pytest.raises(ai_budget.BudgetRefused, match="--note"):
                ai_budget.reconcile_manually(sid, *how, note)
    assert spends() == [("unresolved", 27_500, None)]
    ai_budget.reconcile_manually(sid, 10_000)
    assert spends() == [("settled", 27_500, 10_000)]


def test_an_unfinished_journal_is_refused_too(monkeypatch, capsys, isolated):
    """A new ledger that was being changed when the laptop stopped: the main file may be half written."""
    monkeypatch.setattr(ai_budget, "AUTO_MOCK_LEDGER", False)
    ai_budget.init_ledger("live")
    ai_budget.db_path().with_name("ledger.db-journal").write_bytes(b"x" * 512)
    before = disk(isolated)
    assert run(capsys, "status")[1]["spending"] == "blocked" and run(capsys, "ledger-identity")[0] == 2 and disk(isolated) == before
