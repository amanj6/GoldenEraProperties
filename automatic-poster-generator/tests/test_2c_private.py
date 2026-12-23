"""Milestone 2C, correction: waiting artwork, decisions, suggestions, their answers and cleaned areas are private files, and
what a picture is (stand-in or genuine) comes from its own request in the ledger, never from the file beside it.
Real files and permissions in a temporary folder; every answer is an offline stand-in."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import sys

import pytest

from app import ai_budget, ai_jobs, ai_trial, cleanup, cleanup_ai, config, creative, creative_ai as ca, creative_box as box, db, flyer_openai as fo, posts
from app.creative import ART
from app.providers import openai_mock
from tests.creative_helpers import art_png, fake_ai, ledger
from tests.test_2a_private_files import broad_files, no_chmod
from tests.test_2a_recovery import UNSAFE, spoil
from tests.test_2b_permits import nothing_gets_out, press, start, switches_on
from tests.test_2c_artwork import ROW, SHAPE, TICKS, billable, deal_with, made, use
from tests.test_2c_cleanup import accept, cleaned, look, planned

mac = pytest.mark.skipif(sys.platform == "win32", reason="private files are for the Mac only")


@pytest.fixture(autouse=True)
def _on(tmp_path, monkeypatch):
    switches_on(tmp_path, monkeypatch)
    monkeypatch.setattr(config, "CREATIVE_DESIGN", True)


@pytest.fixture
def ai(monkeypatch):
    return fake_ai(monkeypatch)


def desk(key, ext="json", folder="waiting"):
    return config.ai_trial_dir() / "creative" / folder / f"{key}.{ext}"


def put_private(f, data: bytes):
    """What another program of the same user could do: a perfectly private file with other contents."""
    f.unlink(missing_ok=True)
    fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as h:
        h.write(data)


def asked(ai, **kw):
    r = ca.ask_picture(ART, "geometric", "navy_gold", **kw)
    assert r["ok"], r
    for b in list(ai.batches):
        ai.finish(b)
    return r["key"]


def not_accepted(client, key, sha=None):
    r = client.post(f"/api/artwork/waiting/{key}", json={"use": True, "sha256": sha, "confirmed": TICKS[ART]})
    assert r.status_code in (400, 404) and creative.library() == [] and not db.query("SELECT 1 FROM assets WHERE kind='deco_art'")


def suggested(ai):
    ai.copy_output = {"designs": [ROW]}
    assert ca.ask_recipe("deal", SHAPE)["ok"]
    (f,) = (config.ai_trial_dir() / "creative" / "recipes").glob("*.json")
    return f


# ------------------------------------------------------------------ private from the first moment

@mac
def test_every_artwork_file_and_folder_is_private_from_creation(client, ai, monkeypatch):
    """Under the usual careless default (022). Temporary files are looked at too, at the moment they get their final name."""
    seen, real = [], os.replace

    def replace(src, dst, **k):
        d = k.get("src_dir_fd")
        s, folder = os.stat(src, dir_fd=d), os.fstat(d) if d is not None else os.stat(os.path.dirname(src))
        seen.append((str(dst), stat.S_IMODE(s.st_mode), stat.S_IMODE(folder.st_mode)))
        return real(src, dst, **k)
    old = os.umask(0o022)
    try:
        with monkeypatch.context() as m:
            m.setattr(os, "replace", replace)
            key = made(ai)
            suggested(ai)
        assert use(client, key).status_code == 200
    finally:
        os.umask(old)
    assert len(seen) >= 6 and all((f, d) == (0o600, 0o700) for _, f, d in seen), seen
    root = config.ai_trial_dir()
    for top in ("creative", "results", "jobs"):
        for f in [root / top, *(root / top).rglob("*")]:
            if f == root / "jobs":
                continue                                             # shared with ordinary jobs; every job's own folder is private
            assert stat.S_IMODE(os.lstat(f).st_mode) == (0o700 if f.is_dir() else 0o600), f


@mac
def test_nothing_is_kept_when_a_new_file_cannot_be_private(client, ai, monkeypatch):
    asked(ai)
    ai_jobs.resume(settings=db.get_settings())
    broad_files(monkeypatch)
    assert ca.recover()["held"] == 1 and box.waiting() == []
    folder = config.ai_trial_dir() / "creative" / "waiting"
    assert not folder.exists() or list(folder.iterdir()) == []


# ------------------------------------------------------------------ unsafe files

@mac
@pytest.mark.parametrize("ext", ["json", "png"])
@pytest.mark.parametrize("how", UNSAFE)
def test_unsafe_waiting_files_are_refused_and_nothing_is_bought_again(client, ai, monkeypatch, tmp_path, how, ext):
    key = made(ai)
    sha = box.waiting()[0]["sha256"]
    with monkeypatch.context() as m:
        fix = spoil(m, desk(key, ext), how, tmp_path / "elsewhere")
        assert client.get(f"/api/artwork/waiting/{key}").status_code in (400, 404)
        not_accepted(client, key, sha)
        for batch in (True, False):
            assert ca.ask_picture(ART, "geometric", "navy_gold", batch=batch).get("sent") is False
        ca.recover()
        assert len(billable(ai)) == 1 and len(ledger("SELECT * FROM ai_spend")) == 1
    fix()
    if how == "open folder":
        assert client.get(f"/api/artwork/waiting/{key}").status_code == 200      # its own folder is simply closed again
    assert use(client, key).status_code == 200 and creative.find(key)["meta"]["stand_in"] is True      # legitimate use afterwards


@mac
@pytest.mark.parametrize("how", ["others can read", "link", "broken link", "pipe"])
def test_an_unsafe_decision_never_reopens_or_repeats_anything(client, ai, monkeypatch, tmp_path, how):
    key = made(ai)
    assert use(client, key, ok=False, confirmed=[]).status_code == 200
    with monkeypatch.context() as m:
        fix = spoil(m, desk(key, folder="decided"), how, tmp_path / "elsewhere")
        assert ca.ask_picture(ART, "geometric", "navy_gold")["sent"] is False
        assert ca.recover()["now_waiting"] == 0 and not box.waiting() and len(billable(ai)) == 1
    fix()
    assert ca.ask_picture(ART, "geometric", "navy_gold")["code"] == "decided"


@mac
@pytest.mark.parametrize("how", UNSAFE)
def test_an_unsafe_suggestion_is_not_used_and_the_free_designs_remain(client, ai, monkeypatch, tmp_path, how):
    f = suggested(ai)
    assert box.recipe("deal", SHAPE)["stand_in"] is True
    n = len(billable(ai))
    with monkeypatch.context() as m:
        fix = spoil(m, f, how, tmp_path / "elsewhere")
        assert box.recipe("deal", SHAPE) is None
        assert ca.ask_recipe("deal", SHAPE).get("sent") is False and len(billable(ai)) == n
        pid = start(client, None, price="AED 1 million")
        assert client.get(f"/api/deals/{pid}/designs").json()["designs"]
    fix()
    assert box.recipe("deal", SHAPE)


@mac
@pytest.mark.parametrize("how", UNSAFE)
def test_an_unsafe_collected_picture_does_not_start_waiting(client, ai, monkeypatch, tmp_path, how):
    asked(ai)
    ai_jobs.resume(settings=db.get_settings())
    (r,) = ai_trial.results()
    with monkeypatch.context() as m:
        fix = spoil(m, config.ai_trial_dir() / r["file"], how, tmp_path / "elsewhere")
        got = ca.recover()
        assert (got["now_waiting"], got["held"]) == (0, 1) and not box.waiting()
    fix()
    assert ca.recover()["now_waiting"] == 1 and len(billable(ai)) == 1


@mac
def test_a_collected_picture_with_other_contents_is_not_used(client, ai):
    asked(ai)
    ai_jobs.resume(settings=db.get_settings())
    (r,) = ai_trial.results()
    put_private(config.ai_trial_dir() / r["file"], art_png(9))
    assert ca.recover()["held"] == 1 and not box.waiting()


@mac
@pytest.mark.parametrize("ext", ["json", "png"])
def test_a_file_swapped_between_the_check_and_the_read_is_not_followed(client, ai, monkeypatch, tmp_path, ext):
    """The swap happens right after the check of the opened file: what was checked is what is read."""
    key = made(ai)
    f, right = desk(key, ext), desk(key, ext).read_bytes()
    other = tmp_path / "other"
    other.write_bytes(json.dumps(json.loads(right) | {"stand_in": False}).encode() if ext == "json" else art_png(9))
    real, swapped = fo._own, []

    def own(fd, kind, mode):
        ok = real(fd, kind, mode)
        if kind is stat.S_ISREG and os.fstat(fd).st_ino == f.lstat().st_ino and not swapped:
            swapped.append(1)
            f.unlink()
            f.symlink_to(other)
        return ok
    monkeypatch.setattr(fo, "_own", own)
    assert box._read(f) == right and swapped                           # the checked file itself
    monkeypatch.setattr(fo, "_own", real)
    not_accepted(client, key, hashlib.sha256(art_png(9)).hexdigest())


# ------------------------------------------------------------------ stand-in or genuine: the request decides

@mac
@pytest.mark.parametrize("via", ["link", "private file"])
@pytest.mark.parametrize("change", [{"stand_in": False}, {"stand_in": None}, {"theme": "waves"}, {"role": "scene", "theme": "keys"}, {"palette": "ivory_ink"}, {"request_ref": "other"},
                                    {"request_ref": None}, {"requested_at": "2020-01-01"}, {"variant": 2}, {"key": "a" * 24}, {"sha256": "0" * 64}])
def test_replaced_details_beside_a_picture_are_never_believed(client, ai, tmp_path, change, via):
    key = made(ai)
    f = desk(key)
    new = json.loads(f.read_bytes()) | change
    if via == "link":
        (tmp_path / "forged").write_text(json.dumps(new))
        f.unlink()
        f.symlink_to(tmp_path / "forged")
    else:
        put_private(f, json.dumps(new).encode())
    assert box.waiting() == []
    not_accepted(client, key, new["sha256"])


@mac
def test_another_picture_with_matching_details_is_not_the_requested_one(client, ai):
    key = made(ai)
    data = art_png(9)
    put_private(desk(key, "png"), data)
    put_private(desk(key), json.dumps(json.loads(desk(key).read_bytes()) | {"sha256": hashlib.sha256(data).hexdigest()}).encode())
    not_accepted(client, key, hashlib.sha256(data).hexdigest())


@mac
def test_a_stand_in_stays_a_stand_in_beside_a_live_ledger(client, ai):
    """The case that the ledger's own kind cannot tell: an offline answer recorded in a (synthetic) live ledger."""
    shutil.rmtree(config.ai_trial_dir(), ignore_errors=True)
    ai_budget.init_ledger("live")
    key = made(ai)
    assert ai_budget.ledger_state()["kind"] == "live"
    assert box.waiting()[0]["stand_in"] is True
    assert use(client, key).status_code == 200 and creative.find(key)["meta"]["stand_in"] is True
    pid = deal_with(client, creative.find(key)["id"])
    nothing_gets_out(client, pid)
    assert press(client, pid).status_code >= 400
    suggested(ai)
    assert box.recipe("deal", SHAPE)["stand_in"] is True


@mac
def test_a_cleaned_area_stays_a_stand_in_beside_a_live_ledger(client, ai):
    shutil.rmtree(config.ai_trial_dir(), ignore_errors=True)
    ai_budget.init_ledger("live")
    pid = cleaned(client, ai)
    assert client.get(f"/api/deals/{pid}/cleanup").json()["result"]["stand_in"] is True


def mark_genuine(kind="live"):
    """Test only: a request recorded as really sent. The delivered app cannot do this."""
    with ai_budget.tx() as c:
        c.execute("UPDATE ai_events SET detail=? WHERE kind='creative_origin'", (kind,))


@mac
def test_only_a_recorded_live_request_in_the_trusted_ledger_counts_as_genuine(client, ai, monkeypatch):
    """Positive control, and every single missing proof."""
    shutil.rmtree(config.ai_trial_dir(), ignore_errors=True)
    ai_budget.init_ledger("live")
    asked(ai)
    ai_jobs.resume(settings=db.get_settings())
    (item,) = ledger("SELECT id FROM ai_job_items")
    assert ai_trial.origin(item["id"])["genuine"] is False
    mark_genuine()
    assert ai_trial.origin(item["id"])["genuine"] is True
    ca.recover()
    assert box.waiting()[0]["stand_in"] is False
    record = ai_budget.installation_file()
    text = record.read_text()
    record.write_text(json.dumps(json.loads(text) | {"ledger_id": "other"}))
    assert ai_trial.origin(item["id"]) is None and box.waiting() == []
    record.write_text(text)
    mark_genuine("")
    assert ai_trial.origin(item["id"])["genuine"] is False and box.waiting() == []      # the file still says genuine
    mark_genuine()
    with ai_budget.tx() as c:
        ai_budget.event(c, "creative_origin", ledger("SELECT spend_id FROM ai_job_items")[0]["spend_id"], "stand-in")
    assert ai_trial.origin(item["id"])["genuine"] is False


@mac
def test_a_live_mark_in_a_synthetic_ledger_is_not_genuine(client, ai):
    key = made(ai)
    mark_genuine()
    assert box.waiting()[0]["stand_in"] is True and use(client, key).status_code == 200
    assert creative.find(key)["meta"]["stand_in"] is True


@mac
def test_without_its_ledger_nothing_waiting_can_be_used(client, ai):
    key = made(ai)
    sha = box.waiting()[0]["sha256"]
    for f in config.ai_trial_dir().glob("ledger.db*"):
        f.unlink()
    not_accepted(client, key, sha)


@pytest.mark.parametrize("meta", [{}, {"stand_in": None}, {"stand_in": 0}, {"stand_in": ""}, {"stand_in": "no"}])
def test_artwork_of_unclear_origin_in_the_library_is_never_approved(client, meta):
    from tests.creative_helpers import add_art
    a = add_art()
    pid = deal_with(client, a["id"])
    assert creative.hold(posts.get(pid)) is None                       # control: a clear answer
    db.update("assets", "id", a["id"], {"meta": {k: v for k, v in a["meta"].items() if k != "stand_in"} | meta})
    assert creative.hold(posts.get(pid))[0] == "art_stand_in"
    nothing_gets_out(client, pid)
    assert press(client, pid).status_code >= 400


@mac
def test_a_suggestion_with_other_contents_is_not_shown_as_the_answer(client, ai):
    f = suggested(ai)
    for change in ({"stand_in": False}, {"designs": [ROW | {"layout": "story"}]}, {"request_ref": "x"}):
        was = f.read_bytes()
        put_private(f, json.dumps(json.loads(was) | change).encode())
        assert box.recipe("deal", SHAPE) is None, change
        put_private(f, was)
    assert box.recipe("deal", SHAPE)


@mac
@pytest.mark.parametrize("change", [{"stand_in": False}, {"request_ref": "x"}, None])
def test_a_cleaned_area_with_replaced_details_is_not_used(client, ai, change):
    pid = cleaned(client, ai)
    key = posts.get(pid)["review"]["deal"]["cleanup"]["key"]
    png, note = cleanup.result_file(key), cleanup.result_file(key).with_suffix(".json")
    if change:
        put_private(note, json.dumps(json.loads(note.read_bytes()) | change).encode())
    else:
        data = art_png(3)
        put_private(png, data)
        put_private(note, json.dumps(json.loads(note.read_bytes()) | {"sha256": hashlib.sha256(data).hexdigest()}).encode())
    assert client.get(f"/api/deals/{pid}/cleanup").json()["result"] is None


# ------------------------------------------------------------------ money: once, whatever happens to the files

@mac
def test_the_same_artwork_is_not_bought_a_second_way(client, ai):
    """While a batch is open, or after its files are gone, the ledger alone stops a second request."""
    assert ca.ask_picture(ART, "geometric", "navy_gold")["ok"]
    assert ca.ask_picture(ART, "geometric", "navy_gold", batch=False).get("sent") is False
    for b in list(ai.batches):
        ai.finish(b)
    ca.recover()
    shutil.rmtree(config.ai_trial_dir() / "creative")
    shutil.rmtree(config.ai_trial_dir() / "results")
    for batch in (True, False):
        assert ca.ask_picture(ART, "geometric", "navy_gold", batch=batch).get("sent") is False
    assert len(billable(ai)) == 1 and len(ledger("SELECT * FROM ai_spend")) == 1
    assert ca.ask_picture(ART, "geometric", "navy_gold", variant=2)["ok"]             # control: only on purpose


@mac
def test_a_cleaned_area_is_not_bought_again_when_its_files_are_gone_or_the_flyer_was_covered(client, ai):
    pid = cleaned(client, ai)
    assert cleanup_ai.tidy(pid)["deleted"] == 3
    p = posts.get(pid)
    posts.update(pid, {"composition": p["composition"] | {"patches": [{"x": 0.3, "y": 0.79, "w": 0.2, "h": 0.02, "mode": "smooth"}]}}, p["version"])
    assert look(client, pid).status_code == 200
    r = cleanup_ai.ask(pid, cleanup_ai.prepare(pid)["picture"])
    assert r["sent"] is False and len(billable(ai)) == 1


@mac
@pytest.mark.parametrize("what", ["batch", "standard", "suggestion"])
@pytest.mark.parametrize("why", ["not a mac", "folder"])
def test_nothing_is_sent_when_the_answer_could_not_be_kept_private(client, ai, monkeypatch, what, why):
    def ask():
        return ca.ask_recipe("deal", SHAPE) if what == "suggestion" else ca.ask_picture(ART, "geometric", "navy_gold", batch=what == "batch")
    ai.copy_output = {"designs": [ROW]}
    with monkeypatch.context() as m:
        if why == "folder":
            m.setattr(os, "getuid", lambda real=os.getuid(): real + 1)
        else:
            m.setattr(fo, "PRIVATE_STORAGE", False)
        r = ask()
        assert not r["ok"] and r["sent"] is False and not ai.calls
        assert all(s["state"] == "released" for s in ledger("SELECT * FROM ai_spend"))
    assert ask()["ok"]                                                 # nothing was used up


def fail_writes(m, when):
    real = fo.private_write

    def write(path, data):
        if when(path) and path.name != "probe":
            raise fo._refuse("file")
        return real(path, data)
    m.setattr(fo, "private_write", write)


@mac
@pytest.mark.parametrize("what", ["standard", "suggestion"])
def test_an_answer_that_cannot_be_kept_is_held_in_full_and_never_repeated(client, ai, monkeypatch, what):
    def ask():
        return ca.ask_recipe("deal", SHAPE) if what == "suggestion" else ca.ask_picture(ART, "geometric", "navy_gold", batch=False)
    ai.copy_output = {"designs": [ROW]}
    with monkeypatch.context() as m:
        fail_writes(m, lambda p: p.name == "output.jsonl")
        assert not ask()["ok"]
    (s,) = ledger("SELECT * FROM ai_spend")
    assert s["state"] == "unresolved" and s["reserved"] > 0
    n = len(billable(ai))
    ca.recover()
    assert not ask()["ok"] and len(billable(ai)) == n == 1 and not box.waiting()


@mac
@pytest.mark.parametrize("where", ["jobs", "results", "waiting"])
def test_a_batch_answer_that_cannot_be_kept_is_recovered_later_without_asking_again(client, ai, monkeypatch, where):
    key = asked(ai)
    with monkeypatch.context() as m:
        fail_writes(m, lambda p: where in p.parts)
        ca.recover()
        assert not box.waiting()
        assert ca.ask_picture(ART, "geometric", "navy_gold").get("sent") is False
    assert sum(s["reserved"] for s in ledger("SELECT * FROM ai_spend")) > 0
    assert ca.recover()["now_waiting"] == 1 and box.is_waiting(key)
    (s,) = ledger("SELECT * FROM ai_spend")
    assert s["state"] == "settled" and len(billable(ai)) == 1


@mac
@pytest.mark.parametrize("how", ["others can read", "link", "pipe", "another user"])
def test_an_unsafe_saved_batch_answer_is_not_used_and_its_amount_stays_open(client, ai, monkeypatch, tmp_path, how):
    asked(ai)

    def stop(*a):
        raise KeyboardInterrupt
    with monkeypatch.context() as m:
        m.setattr(ai_jobs, "_apply_files", stop)
        with pytest.raises(KeyboardInterrupt):
            ca.recover()
    (job,) = ledger("SELECT id FROM ai_jobs")
    with monkeypatch.context() as m:
        fix = spoil(m, ai_trial.jobs_dir() / job["id"] / "output.jsonl", how, tmp_path / "elsewhere")
        got = ca.recover()
        assert got["jobs"][0]["state"] == "not_checked" and got["now_waiting"] == 0
        assert ledger("SELECT state FROM ai_spend")[0]["state"] == "submitted"
        assert ca.ask_picture(ART, "geometric", "navy_gold").get("sent") is False
    fix()
    assert ca.recover()["now_waiting"] == 1 and ledger("SELECT state FROM ai_spend")[0]["state"] == "settled" and len(billable(ai)) == 1


@mac
@pytest.mark.parametrize("what", ["suggestion", "clean"])
def test_a_result_that_cannot_be_kept_after_payment_is_finished_later(client, ai, monkeypatch, what):
    ai.copy_output = {"designs": [ROW]}
    pid = planned(client) if what == "clean" else None
    if pid:
        look(client, pid)
        pic = cleanup_ai.prepare(pid)["picture"]
    with monkeypatch.context() as m:
        fail_writes(m, lambda p: p.parent.name in ("recipes", "cleanups"))
        ca.ask_recipe("deal", SHAPE) if what == "suggestion" else cleanup_ai.ask(pid, pic)
        assert (box.recipe("deal", SHAPE) if what == "suggestion" else client.get(f"/api/deals/{pid}/cleanup").json()["result"]) is None
        assert ledger("SELECT state FROM ai_spend")[0]["state"] == "settled"
        again = ca.ask_recipe("deal", SHAPE) if what == "suggestion" else cleanup_ai.ask(pid, pic)
        assert again.get("sent") is False
    ca.recover()
    assert box.recipe("deal", SHAPE) if what == "suggestion" else accept(client, pid).status_code == 200
    assert len(billable(ai)) == 1


@mac
def test_a_decision_that_cannot_be_saved_can_be_repeated(client, ai, monkeypatch):
    key = made(ai)
    with monkeypatch.context() as m:
        fail_writes(m, lambda p: "decided" in p.parts)
        assert use(client, key).status_code == 400
    assert client.post(f"/api/artwork/waiting/{key}", json={"use": False}).status_code == 400 or not creative.find(key)
    assert use(client, key).status_code == 200 and len(creative.library()) == 1 and not box.waiting()


@mac
def test_a_decision_stands_when_the_waiting_files_were_left_behind(client, ai, monkeypatch):
    key = made(ai)
    kept = {e: desk(key, e).read_bytes() for e in ("json", "png")}
    assert use(client, key, ok=False).status_code == 200
    for e, data in kept.items():
        put_private(desk(key, e), data)
    assert box.waiting() == []
    not_accepted(client, key, json.loads(kept["json"])["sha256"])


@mac
@pytest.mark.parametrize("text", [b"", b"[]", b"{}", b"broken"])
def test_an_unreadable_decision_still_counts_as_a_decision(client, ai, text):
    key = made(ai)
    assert use(client, key, ok=False).status_code == 200
    put_private(desk(key, folder="decided"), text)
    assert ca.ask_picture(ART, "geometric", "navy_gold")["code"] == "decided"
    assert ca.recover()["now_waiting"] == 0 and not box.waiting() and len(billable(ai)) == 1


def ask_any(client, what):
    """One standard request of each kind; returns (ask it, is its result there)."""
    if what == "picture":
        return (lambda: ca.ask_picture(ART, "geometric", "navy_gold", batch=False)), (lambda: bool(box.waiting()))
    if what == "suggestion":
        return (lambda: ca.ask_recipe("deal", SHAPE)), (lambda: bool(box.recipe("deal", SHAPE)))
    pid = planned(client)
    look(client, pid)
    pic = cleanup_ai.prepare(pid)["picture"]
    return (lambda: cleanup_ai.ask(pid, pic)), (lambda: bool(client.get(f"/api/deals/{pid}/cleanup").json()["result"]))


@mac
@pytest.mark.parametrize("what", ["picture", "suggestion", "clean"])
def test_a_paid_result_with_unclear_cost_is_still_finished_later_and_its_amount_stays_open(client, ai, monkeypatch, what):
    ai.copy_output, ai.image_usage, ai.text_usage = {"designs": [ROW]}, {}, {}
    ask, there = ask_any(client, what)
    with monkeypatch.context() as m:
        fail_writes(m, lambda p: "output.jsonl" != p.name and p.parent.name in ("results", "recipes", "cleanups"))
        ask()
        ca.recover()
        assert not there()
    ca.recover()
    assert there() and len(billable(ai)) == 1
    (s,) = ledger("SELECT * FROM ai_spend")
    assert s["state"] == "unresolved" and s["reserved"] > 0 and s["actual"] is None
    ca.recover()
    assert len(ledger("SELECT * FROM ai_trial_results")) == 1


@mac
@pytest.mark.parametrize("what", ["picture", "suggestion", "clean"])
@pytest.mark.parametrize("how", [None, "others can read", "link"])
def test_a_stop_right_after_the_answer_was_kept_loses_nothing(client, ai, monkeypatch, tmp_path, what, how):
    ai.copy_output = {"designs": [ROW]}
    ask, there = ask_any(client, what)

    def stop(name):
        if name == "after_answer":
            raise KeyboardInterrupt
    with monkeypatch.context() as m:
        m.setattr(ai_jobs, "_checkpoint", stop)
        with pytest.raises(KeyboardInterrupt):
            ask()
    db.reset_connection()
    if how:                                                            # meanwhile the kept answer is not private
        with monkeypatch.context() as m:
            (job,) = ledger("SELECT id FROM ai_jobs")
            fix = spoil(m, ai_trial.jobs_dir() / job["id"] / "output.jsonl", how, tmp_path / "elsewhere")
            ca.recover()
            assert not there() and ledger("SELECT state FROM ai_spend")[0]["state"] in ("reserved", "unresolved")
            assert ask().get("sent") is False
        fix()
    ca.recover()
    assert there() and len(billable(ai)) == 1
    assert ledger("SELECT state FROM ai_spend")[0]["state"] == "settled" or how and what == "clean"      # 2A's rule: a person reconciles it


@mac
def test_a_refused_picture_copied_under_another_name_is_not_waiting(client, ai):
    key, other = made(ai), creative.art_key(ART, "waves", "navy_gold", "tall", ca.VERSION, 1)
    kept = {e: desk(key, e).read_bytes() for e in ("json", "png")}
    assert use(client, key, ok=False).status_code == 200
    for e, data in kept.items():
        put_private(desk(other, e), data)
    assert box.waiting() == []
    not_accepted(client, other, json.loads(kept["json"])["sha256"])


@mac
def test_only_the_picture_replaced_is_noticed(client, ai):
    key = made(ai)
    put_private(desk(key, "png"), art_png(9))
    assert client.get(f"/api/artwork/waiting/{key}").status_code == 400
    not_accepted(client, key, box.waiting()[0]["sha256"])


# ------------------------------------------------------------------ elsewhere (Windows): the free designs work

def test_without_private_storage_the_free_designs_and_the_artwork_page_still_work(client, monkeypatch):
    from tests.creative_helpers import add_art
    monkeypatch.setattr(fo, "PRIVATE_STORAGE", False)
    a = add_art()
    assert client.get("/api/artwork").json()["waiting"] == []
    pid = deal_with(client, a["id"])
    got = client.get(f"/api/deals/{pid}/designs").json()["designs"]
    assert got and all(o["by"] == "app" for o in got)
    assert press(client, pid).status_code == 200


__all__ = ["no_chmod", "openai_mock"]
