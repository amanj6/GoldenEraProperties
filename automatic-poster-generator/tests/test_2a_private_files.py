"""Milestone 2A: a flyer's pictures, requests and answers are private from the moment they exist, or are not written.
Real files and real permissions in a temporary folder; every answer comes from a local stand-in."""
from __future__ import annotations

import json
import os
import stat
import sys

import pytest

from app import ai_budget, ai_jobs, ai_trial, deals, flyer_openai as fo
from tests.test_2a_openai import _cli, _on, ai, counted, reconcile, readable, readings, rows, spends, stop_at  # noqa: F401
from tests.test_2a_reading import deal
from tests.test_2a_single_flyer import NAMES, press, save, start, view

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="flyer reading is for the Mac only")


def mode(p):
    return stat.S_IMODE(os.lstat(p).st_mode)


def job_folders():
    return [d for d in ai_trial.jobs_dir().iterdir()] if ai_trial.jobs_dir().exists() else []


def flyer_files():
    return [f for d in (fo.folder(), *job_folders()) if d.exists() for f in d.iterdir()]


def open_folder(path):
    """A folder that others can look into, as an earlier version or another program could have left it."""
    path.mkdir(parents=True, exist_ok=True)
    os.chmod(path, 0o755)


def no_chmod(monkeypatch, how="error"):
    """The computer refuses to change permissions, or says yes and does nothing."""
    def refuse(*a, **k):
        if how == "error":
            raise PermissionError("not allowed")
    for name in ("chmod", "fchmod"):
        monkeypatch.setattr(os, name, refuse)


def broad_files(monkeypatch):
    """A disk that ignores the permissions asked for: every new file can be read by others, and stays that way."""
    real, real_chmod = os.open, os.chmod
    monkeypatch.setattr(os, "fchmod", lambda *a: None)
    monkeypatch.setattr(os, "chmod", lambda *a, **k: None)

    def opened(path, flags, m=0o777, *, dir_fd=None):
        fd = real(path, flags, m, dir_fd=dir_fd)
        if flags & os.O_CREAT:
            real_chmod(fd, 0o644)
        return fd
    monkeypatch.setattr(os, "open", opened)


# ------------------------------------------------------------------ private from the beginning

def test_everything_is_private_from_the_first_moment(client, ai, monkeypatch):
    """Positive control: the whole way works, under the most careless default permissions, temporary files included."""
    seen, real = [], os.replace

    def replace(src, dst, **k):
        d = k.get("src_dir_fd")
        s = os.stat(src, dir_fd=d) if d is not None else os.stat(src)
        folder = os.fstat(d) if d is not None else os.stat(os.path.dirname(src))
        seen.append((stat.S_IMODE(s.st_mode), stat.S_IMODE(folder.st_mode), s.st_size > 0))
        return real(src, dst, **k)
    old = os.umask(0)
    try:
        monkeypatch.setattr(os, "replace", replace)
        pid, pic = counted(client, ai)
        seen_private = list(seen)
        seen.clear()
        assert fo.read_deal(pid, pic)["ok"]
        seen_private += seen
    finally:
        os.umask(old)
    assert {s[:2] for s in seen_private} == {(0o600, 0o700)} and sum(s[2] for s in seen_private) == 5          # the others are empty trial files
    assert {mode(f) for f in flyer_files()} == {0o600} and {mode(d) for d in (fo.folder(), *job_folders())} == {0o700}
    names = sorted(f.name.split("-")[0].split(".")[-1] for f in flyer_files())
    assert names == ["json", "json", "jsonl", "jsonl", "look"] and view(client, pid)["facts"]["plan"] == "60/40"


def test_the_permissions_exist_before_any_byte_is_written(client, monkeypatch):
    """Looks at the very first write, not at the finished file."""
    first, real = [], os.open

    def opened(path, flags, m=0o777, *, dir_fd=None):
        fd = real(path, flags, m, dir_fd=dir_fd)
        if flags & os.O_CREAT:
            s = os.fstat(fd)
            first.append((stat.S_IMODE(s.st_mode), s.st_size, bool(flags & os.O_EXCL), m))
        return fd
    monkeypatch.setattr(os, "open", opened)
    old = os.umask(0)
    try:
        fo.prepare(start(client))
    finally:
        os.umask(old)
    assert first and set(first) == {(0o600, 0, True, 0o600)}


def test_permission_changes_are_not_needed_when_everything_starts_private(client, ai, monkeypatch):
    """Positive control for the failure tests below: a failing chmod alone does not stop files that are private already."""
    no_chmod(monkeypatch)
    pid, pic = counted(client, ai)
    assert fo.read_deal(pid, pic)["ok"] and {mode(f) for f in flyer_files()} == {0o600}


def test_an_open_folder_is_closed_before_it_is_used(client, ai):
    open_folder(fo.folder())
    pid, pic = counted(client, ai)
    assert mode(fo.folder()) == 0o700 and fo.read_deal(pid, pic)["ok"]


# ------------------------------------------------------------------ before anything is sent

@pytest.mark.parametrize("how", ["error", "ignored"])
def test_no_picture_is_prepared_in_a_folder_that_cannot_be_closed(client, ai, monkeypatch, how):
    pid = start(client)
    open_folder(fo.folder())
    no_chmod(monkeypatch, how)
    with pytest.raises(ai_budget.BudgetRefused, match="private"):
        fo.prepare(pid)
    assert not [*fo.folder().iterdir()] and not ai.calls and readable(client, pid)


def test_no_picture_is_left_when_new_files_cannot_be_private(client, ai, monkeypatch):
    pid = start(client)
    with monkeypatch.context() as m:
        broad_files(m)
        with pytest.raises(ai_budget.BudgetRefused, match="private"):
            fo.prepare(pid)
    assert not flyer_files() and fo.prepare(pid)["picture"]


@pytest.mark.parametrize("what", ["link", "file"])
def test_a_folder_that_is_not_a_real_folder_is_refused(client, tmp_path, what):
    pid = start(client)
    fo.folder().parent.mkdir(parents=True, exist_ok=True)
    if what == "link":
        (tmp_path / "elsewhere").mkdir(mode=0o700)
        fo.folder().symlink_to(tmp_path / "elsewhere")
    else:
        fo.folder().write_bytes(b"")
    with pytest.raises(ai_budget.BudgetRefused, match="private"):
        fo.prepare(pid)
    assert what == "file" or not [*(tmp_path / "elsewhere").iterdir()]


def test_a_folder_of_another_user_is_refused(client, monkeypatch):
    pid = start(client)
    monkeypatch.setattr(os, "getuid", lambda real=os.getuid(): real + 1)
    with pytest.raises(ai_budget.BudgetRefused, match="private"):
        fo.prepare(pid)


def test_flyer_files_are_for_the_mac_only(client, ai, monkeypatch):
    pid = start(client)
    monkeypatch.setattr(fo, "PRIVATE_STORAGE", False, raising=False)
    with pytest.raises(ai_budget.BudgetRefused, match="private"):
        fo.prepare(pid)
    assert not flyer_files()


@pytest.mark.parametrize("where", ["request folder", "request file", "answer folder"])
@pytest.mark.parametrize("step", ["count", "read"])
def test_nothing_is_sent_when_storage_cannot_be_made_private(client, ai, monkeypatch, step, where):
    if step == "read":
        pid, pic = counted(client, ai)
    else:
        pid = start(client)
        pic = fo.prepare(pid)["picture"]
    before = len(ai.calls)

    def spoil():
        (job,) = rows("SELECT id FROM ai_jobs WHERE status='submitting'")
        if where == "request folder":
            open_folder(fo.folder())
        elif where == "answer folder":
            open_folder(ai_trial.jobs_dir() / job["id"])
        broad_files(m) if where == "request file" else no_chmod(m)
    with monkeypatch.context() as m:
        stop_at(m, "after_reserve", spoil)
        if step == "read":
            with pytest.raises(deals.DealError, match="Nothing was sent, so this flyer can still be read later"):
                fo.read_deal(pid, pic)
        else:
            r = fo.count(pid, pic)
            assert not r["ok"] and r["sent"] is False and "private" in r["reason"]
    assert len(ai.calls) == before and spends()[-1][0] == "released" and readable(client, pid)
    assert not rows("SELECT 1 FROM ai_events WHERE kind='flyer_read_attempt'") and not [f for f in flyer_files() if mode(f) != 0o600]
    if where != "request file":                                          # the owner closes the folder again
        for d in (fo.folder(), *job_folders()):
            os.chmod(d, 0o700)
    if step == "count":
        assert fo.count(pid, pic)["ok"]
        reconcile()
    assert fo.read_deal(pid, pic)["ok"] and len(readings(ai)) == 1


@pytest.mark.parametrize("what", ["file", "folder that cannot be closed", "link"])
def test_a_request_that_others_could_read_meanwhile_is_not_sent(client, ai, monkeypatch, what, tmp_path):
    pid, pic = counted(client, ai)
    load = fo.load

    def opened(rec):
        f = fo._file(rec)
        if what == "file":
            os.chmod(f, 0o644)
        elif what == "folder that cannot be closed":
            os.chmod(fo.folder(), 0o755)
            no_chmod(m)
        else:
            f.rename(tmp_path / "moved")
            f.symlink_to(tmp_path / "moved")
        return load(rec)
    with monkeypatch.context() as m:
        m.setattr(fo, "load", opened)
        with pytest.raises(deals.DealError, match="Nothing was sent"):
            fo.read_deal(pid, pic)
    assert not readings(ai) and spends()[-1][0] == "released" and readable(client, pid)


# ------------------------------------------------------------------ after it was sent

def _spoil_answer(m, how):
    def spoil():
        (job,) = rows("SELECT id FROM ai_jobs WHERE status='submitting'")
        if how == "folder":
            open_folder(ai_trial.jobs_dir() / job["id"])
            no_chmod(m)
        elif how == "file":
            broad_files(m)
        else:
            def full(*a, **k):
                raise OSError("disk full")
            m.setattr(os, "fsync", full)
    stop_at(m, "after_attempt", spoil)


@pytest.mark.parametrize("how", ["folder", "file", "disk"])
def test_an_answer_that_cannot_be_stored_privately_is_held_and_never_repeated(client, ai, monkeypatch, how):
    pid, pic = counted(client, ai)
    with monkeypatch.context() as m:
        _spoil_answer(m, how)
        r = fo.read_deal(pid, pic)
    assert not r["ok"] and r["reading"] == "failed" and r["cost"] == "not_stored" and len(readings(ai)) == 1
    assert spends()[-1] == ("unresolved", 152_500, None) and not [f for d in job_folders() for f in d.iterdir() if f.stat().st_mtime and "Demo Tower" in f.read_text()]
    assert not [f for f in flyer_files() if f.name.endswith(".part") or mode(f) != 0o600]
    assert "facts" not in deal(pid)
    calls = len(ai.calls)
    reconcile()                                                          # settled by a person: still no second one
    for x in (pid, start(client), client.post(f"/api/posts/{pid}/duplicate").json()["id"]):
        with pytest.raises(deals.DealError):
            fo.prepare(x)
    assert fo.recover(pid)["state"] == "failed" and len(ai.calls) == calls
    assert save(client, pid, **NAMES).status_code == 200 and press(client, pid).status_code == 200      # by hand always works


@pytest.mark.parametrize("how", ["folder", "file", "disk"])
def test_a_count_that_cannot_be_stored_privately_is_held_and_never_repeated(client, ai, monkeypatch, how):
    pid = start(client)
    pic = fo.prepare(pid)["picture"]
    with monkeypatch.context() as m:
        _spoil_answer(m, how)
        r = fo.count(pid, pic)
    assert not r["ok"] and r["code"] == "not_stored" and "sent" not in r and spends() == [("unresolved", 27_500, None)] and len(ai.sent) == 1
    reconcile()
    assert fo.count(pid, pic)["code"] in ("already_attempted", "duplicate") and len(ai.sent) == 1
    with pytest.raises(deals.DealError, match="were not counted"):
        fo.read_deal(pid, pic)


def test_another_flyer_is_not_affected(client, ai, monkeypatch):
    pid, pic = counted(client, ai)
    with monkeypatch.context() as m:
        _spoil_answer(m, "folder")
        fo.read_deal(pid, pic)
    reconcile()
    other, pic2 = counted(client, ai, start(client, seed=5))
    assert fo.read_deal(other, pic2)["ok"]


# ------------------------------------------------------------------ leftovers

def test_an_interrupted_write_is_private_and_deleted_with_the_rest(client, ai, monkeypatch):
    pid, pic = counted(client, ai)

    class Power(BaseException):
        pass

    def cut(*a, **k):
        raise Power
    with monkeypatch.context() as m:
        m.setattr(os, "replace", cut)
        m.setattr(os, "unlink", cut)                                     # not even the clean-up runs
        m.setattr(os, "remove", cut)
        with pytest.raises(Power):
            fo.prepare(pid)
    left = [f for f in fo.folder().iterdir() if f.name.endswith(".part")]
    assert len(left) == 1 and mode(left[0]) == 0o600
    assert fo.read_deal(pid, pic)["ok"] and fo.tidy(pid)["deleted_files"] == 6 and not flyer_files()


def test_the_command_says_why_and_shows_no_path_to_a_picture(client, ai, monkeypatch, capsys):
    cli, pid = _cli(), start(client)
    open_folder(fo.folder())
    no_chmod(monkeypatch)
    assert cli.main(["read-prepare", pid]) == 2
    o = capsys.readouterr()
    assert "private" in o.out + o.err and "look_at" not in o.out and not [*fo.folder().iterdir()]
