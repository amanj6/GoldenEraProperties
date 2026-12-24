"""Milestone 2A: a saved flyer answer is used again only if it is still this user's own private file; and a count's cost
is settled by a person with a note. Real files in a temporary folder; every answer comes from a local stand-in."""
from __future__ import annotations

import json
import os
import sys

import pytest

from app import ai_budget, ai_jobs, ai_trial, db, deals, flyer_openai as fo, posts
from tests.test_2a_openai import Stop, _cli, _on, ai, counted, readings, reconcile, rows, spends, stop_at  # noqa: F401
from tests.test_2a_private_files import mode, no_chmod
from tests.test_2a_reading import deal
from tests.test_2a_single_flyer import NAMES, press, save, start, view
from tests.test_ai_1a import spec

mac = pytest.mark.skipif(sys.platform == "win32", reason="flyer reading is for the Mac only")
UNSAFE = ["others can read", "others can change", "link", "broken link", "link to folder", "open folder", "pipe", "another user", "not a mac"]


def stopped(client, ai, monkeypatch, state, kind="read"):
    """The laptop stopped after the answer was saved: before (submitting) or after (submitted) that was recorded."""
    if kind == "read":
        pid, pic = counted(client, ai)
    else:
        pid = start(client)
        pic = fo.prepare(pid)["picture"]
    with monkeypatch.context() as m:
        if state == "submitting":
            stop_at(m, "after_answer")
        else:
            def stop(*a):
                raise Stop
            m.setattr(ai_jobs, "_complete_standard", stop)
        with pytest.raises(Stop):
            (fo.read_deal if kind == "read" else fo.count)(pid, pic)
    db.reset_connection()
    (job,) = rows("SELECT id, status FROM ai_jobs WHERE kind=? AND status IN ('submitting','submitted')", kind)
    assert job["status"] == state
    return pid, pic, ai_trial.jobs_dir() / job["id"] / "output.jsonl"


def foreign(m):
    """Every private file and folder that is opened now seems to belong to someone else. (The ledger is looked at by name, has its
    own rule and its own tests, and stays this user's: otherwise it would stop everything first.)"""
    real = os.fstat

    def other(fd):
        r = real(fd)
        return os.stat_result((*r[:4], r.st_uid + 1, *r[5:10]))
    m.setattr(os, "fstat", other)


def spoil(m, f, how, elsewhere):
    """Make the saved answer unsafe; returns how the owner puts it right."""
    def move():
        f.rename(elsewhere)
        return lambda: (f.unlink(), elsewhere.rename(f))
    if how in ("others can read", "others can change"):
        os.chmod(f, 0o644 if how == "others can read" else 0o666)
        return lambda: os.chmod(f, 0o600)
    if how in ("link", "broken link"):
        back = move()
        f.symlink_to(elsewhere if how == "link" else elsewhere.with_name("nothing"))
        return back
    if how == "link to folder":
        real = elsewhere.with_name("folder")
        f.parent.rename(real)
        f.parent.symlink_to(real)
        return lambda: (f.parent.unlink(), real.rename(f.parent))
    if how == "open folder":
        os.chmod(f.parent, 0o755)
        no_chmod(m)
        return lambda: None
    if how == "pipe":
        back = move()
        os.mkfifo(f, 0o600)
        return back
    if how == "another user":
        foreign(m)
    else:
        m.setattr(fo, "PRIVATE_STORAGE", False)
    return lambda: None


# ------------------------------------------------------------------ a private answer

@mac
@pytest.mark.parametrize("state", ["submitting", "submitted"])
@pytest.mark.parametrize("how", UNSAFE)
def test_an_unsafe_answer_is_not_used_and_its_cost_stays_open(client, ai, monkeypatch, tmp_path, state, how):
    pid, _, f = stopped(client, ai, monkeypatch, state)
    calls = len(ai.calls)
    with monkeypatch.context() as m:
        repair = spoil(m, f, how, tmp_path / "elsewhere")
        r = fo.recover(pid)
        assert r["state"] == "failed" and "private" in r["reason"] and "cost" in r["reason"]
        ai_jobs.resume(settings=db.get_settings())
        assert spends()[-1] == ("unresolved", 152_500, None) and "facts" not in deal(pid) and len(ai.calls) == calls
        assert "private" in rows("SELECT note FROM ai_spend ORDER BY rowid DESC LIMIT 1")[0]["note"]
        with pytest.raises((deals.DealError, ai_budget.BudgetRefused)):
            fo.prepare(pid)
    repair()
    for x in (pid, start(client)):                                       # still never a second one, whatever is uploaded or settled
        with pytest.raises(deals.DealError):
            fo.prepare(x)
    assert save(client, pid, **NAMES).status_code == 200 and press(client, pid).status_code == 200      # by hand always works
    reconcile()
    with pytest.raises(deals.DealError):
        fo.prepare(start(client))
    assert len(readings(ai)) == 1


@mac
@pytest.mark.parametrize("how", ["others can read", "link"])
def test_once_the_owner_makes_the_file_private_again_the_paid_answer_can_be_used(client, ai, monkeypatch, tmp_path, how):
    pid, _, f = stopped(client, ai, monkeypatch, "submitted")
    repair = spoil(monkeypatch, f, how, tmp_path / "elsewhere")
    assert fo.recover(pid)["state"] == "failed"
    repair()
    assert fo.recover(pid)["state"] == "done" and view(client, pid)["facts"]["plan"] == "60/40"
    assert spends()[-1] == ("unresolved", 152_500, None) and len(readings(ai)) == 1          # its cost stays open for a person


@mac
@pytest.mark.parametrize("state", ["submitting", "submitted"])
def test_a_private_answer_is_recovered_as_before(client, ai, monkeypatch, state):
    """Positive control for both ways of recovering, also when only the folder had been opened and can be closed again."""
    pid, _, f = stopped(client, ai, monkeypatch, state)
    os.chmod(f.parent, 0o755)
    assert fo.recover(pid) == {"deal": pid, "state": "done"} and view(client, pid)["facts"]["plan"] == "60/40"
    assert spends()[-1] == ("settled", 152_500, 4_400) and mode(f.parent) == 0o700 and len(readings(ai)) == 1


@mac
def test_an_answer_swapped_after_the_first_look_is_not_used(client, ai, monkeypatch, tmp_path):
    pid, _, f = stopped(client, ai, monkeypatch, "submitting")
    real = ai_jobs._mark_submitted

    def swap(*a):
        real(*a)
        f.rename(tmp_path / "elsewhere")
        f.symlink_to(tmp_path / "elsewhere")
    monkeypatch.setattr(ai_jobs, "_mark_submitted", swap)
    assert fo.recover(pid)["state"] == "failed" and spends()[-1] == ("unresolved", 152_500, None) and "facts" not in deal(pid)


@mac
def test_an_unsafe_answer_without_a_recorded_attempt_is_not_called_unbilled(client, ai, monkeypatch):
    """The ledger says nothing was sent, a file says something came back: that is not proof of anything."""
    pid, pic = counted(client, ai)
    with monkeypatch.context() as m:
        stop_at(m, "after_reserve")
        with pytest.raises(Stop):
            fo.read_deal(pid, pic)
    db.reset_connection()
    (job,) = rows("SELECT id FROM ai_jobs WHERE status='submitting'")
    fo.private_write(fo.answer_file(job["id"]), b"{}\n")
    os.chmod(fo.answer_file(job["id"]), 0o644)
    assert fo.recover(pid)["state"] == "failed" and spends()[-1] == ("unresolved", 152_500, None)
    with pytest.raises(deals.DealError):
        fo.prepare(pid)


@mac
@pytest.mark.parametrize("state", ["submitting", "submitted"])
@pytest.mark.parametrize("how", ["others can read", "link", None])
def test_a_count_is_recovered_only_from_a_private_answer(client, ai, monkeypatch, tmp_path, state, how):
    pid, pic, f = stopped(client, ai, monkeypatch, state, "count")
    if how:
        spoil(monkeypatch, f, how, tmp_path / "elsewhere")
    ai_jobs.resume(settings=db.get_settings())
    assert spends() == [("unresolved", 27_500, None)]
    reconcile(actual=0)
    if how is None:
        assert fo.read_deal(pid, pic)["ok"]
        return
    with pytest.raises(deals.DealError, match="were not counted"):
        fo.read_deal(pid, pic)
    assert fo.count(pid, pic)["code"] in ("already_attempted", "duplicate") and len(ai.sent) == 1


@pytest.mark.parametrize("how", ["others can read", "link"])
def test_ordinary_picture_requests_recover_as_before(ai, monkeypatch, tmp_path, how):
    def stop(*a):
        raise Stop
    with monkeypatch.context() as m:
        m.setattr(ai_jobs, "_complete_standard", stop)
        with pytest.raises(Stop):
            ai_jobs.submit_standard("generate", spec(), envelope="pilot", settings=db.get_settings())
    db.reset_connection()
    (job,) = rows("SELECT id FROM ai_jobs WHERE status='submitted'")
    f, calls = ai_trial.jobs_dir() / job["id"] / "output.jsonl", len(ai.calls)
    os.chmod(f, 0o644)
    if how == "link":
        f.rename(tmp_path / "elsewhere")
        f.symlink_to(tmp_path / "elsewhere")
    ai_jobs.resume(settings=db.get_settings())
    assert spends()[0][0] == "settled" and len(ai_trial.results()) == 1 and len(ai.calls) == calls


# ------------------------------------------------------------------ settling a count

NOTE = "Help Centre rechecked on the day: counting input tokens is free. Usage page shows nothing else."


def _run(cli, capsys, *a):
    code = cli.main(list(a))
    o = capsys.readouterr()
    return code, o.out + o.err


def test_a_count_is_settled_at_zero_with_a_note_from_the_command_window(client, ai, capsys):
    cli = _cli()
    pid = start(client)
    pic = fo.prepare(pid)["picture"]
    r = fo.count(pid, pic)
    (sid,) = [x["id"] for x in rows("SELECT id FROM ai_spend")]
    assert spends() == [("unresolved", 27_500, None)]                    # never by itself, although it is free
    assert "free" in r["next"] and "--note" in r["next"] and "--actual-usd 0" in r["next"] and sid in r["next"] and "billing" in r["next"]
    code, out = _run(cli, capsys, "reconcile", sid, "--actual-usd", "0", "--note", NOTE)
    assert code == 0 and json.loads(out)["state"] == "settled"
    (row,) = rows("SELECT state, actual, reserved, note FROM ai_spend")
    assert (row["state"], row["actual"], row["reserved"]) == ("settled", 0, 27_500) and row["note"].endswith("family reconciled. " + NOTE)
    assert fo.read_deal(pid, pic)["ok"]


def test_the_note_also_goes_with_not_billed_and_is_needed_for_zero(client, ai, capsys):
    cli = _cli()
    for n, args in enumerate((["--unbilled", "--note", NOTE], ["--unbilled"], ["--actual-usd", "0.01"])):
        pid = start(client, seed=20 + n)
        fo.count(pid, fo.prepare(pid)["picture"])
        (sid,) = [x["id"] for x in rows("SELECT id FROM ai_spend WHERE state='unresolved'")]
        assert _run(cli, capsys, "reconcile", sid, *args)[0] == (2 if args == ["--unbilled"] else 0)
        assert (NOTE in rows("SELECT note FROM ai_spend WHERE id=?", sid)[0]["note"]) is ("--note" in args)
        if args == ["--unbilled"]:                                       # nothing was changed; with a note it can be closed
            assert _run(cli, capsys, "reconcile", sid, *args, "--note", NOTE)[0] == 0


@pytest.mark.parametrize("fail", ["timeout", 400, 500, None])
def test_a_failed_or_unclear_count_is_never_called_free(client, ai, fail):
    pid = start(client)
    pic = fo.prepare(pid)["picture"]
    if fail:
        ai.fail(f"POST {fo.COUNT}", fail)
    else:
        ai.count_tokens = 0
    r = fo.count(pid, pic)
    assert "--actual-usd 0" not in json.dumps(r) and spends() == [("unresolved", 27_500, None)]
    ai_jobs.resume(settings=db.get_settings())
    assert spends() == [("unresolved", 27_500, None)]
    if not fail:
        assert "not" in r["next"] and "usage" in r["next"]
