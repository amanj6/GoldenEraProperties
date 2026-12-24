"""Milestone 2C, readiness for a first genuine artwork (offline corrections). Everything is made up: a synthetic ledger, key,
provider and picture in this test's temporary folder. In the delivered app every live lock and switch stays closed."""
from __future__ import annotations

import json
import os
import random
import shutil
import subprocess
import sys

import httpx
import pytest

from app import ai_budget, ai_jobs, ai_trial, config, creative, creative_ai as ca, creative_box as box, db, posts, suggest
from app.content import library
from app.content.checks import checklist_for
from app.creative import ART
from app.providers import openai_api, secrets
from tests.creative_helpers import art_png, fake_ai, ledger
from tests.helpers import contacts_seen
from tests.test_2a_openai import Stop, _cli, _Wire, stop_at
from tests.test_2a_readiness import disk, later
from tests.test_2a_recovery import spoil
from tests.test_2b_permits import switches_on

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="private files are for the Mac only")
TICKS = list(creative.CONFIRM[ART])
NOTE = "Usage page checked today; it shows no charge for this request."
HOLD = {"batch": 180_958, "standard": 361_915}
MODES = pytest.mark.parametrize("mode", ["batch", "standard"])
SPENT = ("/v1/files", "/v1/batches", "/v1/images/generations", "/v1/images/edits", "/v1/responses")


@pytest.fixture(autouse=True)
def _on(tmp_path, monkeypatch):
    switches_on(tmp_path, monkeypatch)
    monkeypatch.setattr(config, "CREATIVE_DESIGN", True)


@pytest.fixture
def ai(monkeypatch):
    import base64
    fake = fake_ai(monkeypatch)
    fake.draw = lambda body: base64.b64encode(art_png(3)).decode()          # drawn by this test, not made by AI
    return fake


def entry(mode="batch", theme="geometric", palette="navy_gold"):
    """The reviewed approval, written out here so that it does not depend on the command that prints it."""
    ep, (p,) = ai_jobs._prepare("generate", mode, [{"target": f"creative:{ART}:{theme}:{palette}:1", "target_version": ca.VERSION, "prompt": ca.prompt(ART, theme, palette)}],
                                ai_jobs.BATCH_IMAGE_MODEL, "medium")
    return {"name": "artwork", "envelope": "pilot", "purpose": "image", "kind": "generate", "mode": mode, "endpoint": ep, "model": ai_jobs.BATCH_IMAGE_MODEL,
            "target": p["spec"]["target"], "target_version": ca.VERSION, "payload_sha256": ai_jobs.payload_digest(p["body"]), "count": 1, "max_micro": p["authorised"]}


@pytest.fixture
def live(monkeypatch, ai):
    monkeypatch.setattr(ai_budget, "AUTO_MOCK_LEDGER", False)
    ai_budget.init_ledger("live")
    secrets.save_openai_key("sk-dummy-not-real")
    db.set_settings({"openai_enabled": True, "openai_live": True})
    monkeypatch.setenv("GEP_OPENAI_LIVE", "1")
    monkeypatch.setattr(openai_api, "TRANSPORT", _Wire(ai))
    monkeypatch.setattr(openai_api, "LIVE_AUTHORISED", True)
    monkeypatch.setattr(ai_budget, "CREATIVE_APPROVED", True)

    def approve(*entries):
        monkeypatch.setattr(openai_api, "PILOT_MANIFEST", {"id": "test-only", "identity": ai_budget.verify_live(), "items": list(entries)})
    approve(entry("batch"), entry("standard"))
    return approve


def closed(m, retrieval=None):
    """After the request: no live permission is left. ``retrieval``: the separate permission to collect what was already asked for."""
    m.setattr(openai_api, "LIVE_AUTHORISED", False)
    m.setattr(openai_api, "PILOT_MANIFEST", None)
    m.setattr(ai_budget, "CREATIVE_APPROVED", False)
    m.setattr(openai_api, "RETRIEVAL_IDENTITY", retrieval, raising=False)
    db.set_settings({"openai_enabled": False})


def ask(mode="batch", theme="geometric", palette="navy_gold", **kw):
    return ca.ask_picture(ART, theme, palette, batch=mode == "batch", **kw)


def spends():
    return [(r["state"], r["reserved"], r["actual"]) for r in ledger("SELECT * FROM ai_spend ORDER BY rowid")]


def posted(ai):
    """Everything that uploads, creates or asks (cancelling is not one of them)."""
    return [c[1] for c in ai.calls if c[0] == "POST" and not c[1].endswith("/cancel")]


def finish(ai):
    for b in list(ai.batches):
        ai.finish(b)


def run(capsys, *a):
    capsys.readouterr()
    try:
        code = _cli().main([str(x) for x in a])
    except SystemExit as e:
        code = e.code
    o = capsys.readouterr()
    return code, (json.loads(o.out) if o.out.startswith("{") else {}), o.out + o.err


def use(client, key, ok=True, **kw):
    w = next(a for a in client.get("/api/artwork").json()["waiting"] if a["key"] == key)
    return client.post(f"/api/artwork/waiting/{key}", json={"use": ok, "sha256": w["sha256"], "confirmed": TICKS} | kw)


def arrived(ai, mode="batch"):
    r = ask(mode)
    assert r["ok"], r
    finish(ai)
    ca.recover()
    return r["key"]


def guide(client, topic="ed-buying-steps"):
    i = suggest.topic_idea(library.TOPICS[topic], suggest._Picker(random.Random(1)), random.Random(1), "")
    return posts.create({k: i[k] for k in ("kind", "title", "category", "topic_id", "composition", "caption", "hashtags")} |
                        {"source": i.get("source") or {}, "review": i.get("review") or {}})["id"]


def pattern(client, pid):
    """Every built-in guide comes with a photo, and a photo is never replaced by artwork. So a person first chooses a plain pattern in the editor."""
    p = posts.get(pid)
    assert p["composition"]["background"]["kind"] == "photo" and dress(client, pid).status_code == 400
    return client.put(f"/api/posts/{pid}", json={"version": p["version"], "composition": p["composition"] | {"background": {"kind": "generated", "gen": "geometric", "seed": 1}}})


def dress(client, pid):
    """The guide in a design with the accepted artwork behind it."""
    p = posts.get(pid)
    layout = next((n for n in creative.regular_shape(p)["layouts"] if creative.suits(n, "library", False)), "insight")
    return client.post(f"/api/posts/{pid}/design", json={"layout": layout, "palette": "navy_gold", "background": "library", "version": p["version"]})


def approve(client, pid):
    p = posts.get(pid)
    return client.post(f"/api/posts/{pid}/approve", json={"checked": [i["id"] for i in checklist_for(p, db.get_settings())], "version": p["version"], "contacts_token": contacts_seen()})


# ------------------------------------------------------------------ 1: the exact approval, offline

@MODES
def test_the_approval_entry_is_exactly_what_would_be_sent(client, ai, live, capsys, mode):
    code, out, said = run(capsys, "art-approval", "art", "geometric", "navy_gold", "--mode", mode)
    assert code == 0 and out["entry"] | {"name": "artwork"} == entry(mode) and out["entry"]["max_micro"] == HOLD[mode] and out["reservation"] == ai_budget.usd(HOLD[mode])
    live(out["entry"])
    assert ask(mode)["ok"]
    (job,) = ledger("SELECT i.body, j.mode, j.endpoint, s.reserved FROM ai_job_items i JOIN ai_jobs j ON j.id=i.job_id JOIN ai_spend s ON s.id=i.spend_id")
    assert ai_jobs.payload_digest(json.loads(job["body"])) == out["entry"]["payload_sha256"] and job["reserved"] == HOLD[mode] and json.loads(job["body"]) == out["request"]
    sent = json.loads(next(iter(ai.files.values())).splitlines()[0])["body"] if mode == "batch" else ai.sent[0]
    assert sent == out["request"]


@pytest.mark.parametrize("switched", ["1", "0"])
def test_printing_the_approval_touches_nothing_at_all(tmp_path, switched):
    """A real window of its own, in folders that do not exist yet: no ledger, no settings, no key, no network and no file."""
    env = {"PATH": "/usr/bin", "HOME": str(tmp_path / "h"), "GEP_DATA_DIR": str(tmp_path / "d"), "GEP_SECRETS_DIR": str(tmp_path / "s"), "GEP_AI_TRIAL_DIR": str(tmp_path / "t"), "GEP_CREATIVE_DESIGN": switched}
    code = ("import socket, sqlite3, sys, runpy\ndef no(*a, **k): raise SystemExit('touched')\nsocket.socket.connect = socket.getaddrinfo = sqlite3.connect = no\n"
            "sys.argv = ['x', 'art-approval', 'art', 'geometric', 'navy_gold', '--mode', 'batch']\nrunpy.run_path('scripts/openai_trial.py', run_name='__main__')")
    r = subprocess.run([sys.executable, "-B", "-c", code], cwd=config.APP_ROOT, env=env, capture_output=True, text=True)
    assert r.returncode == 0 and json.loads(r.stdout)["entry"]["max_micro"] == HOLD["batch"], r.stderr
    assert not [p for n in "hdst" for p in [tmp_path / n] if p.exists()]


@pytest.mark.parametrize("a", [["art", "geometric", "navy_gold"], ["art", "geometric", "navy_gold", "--mode", "both"], ["art", "skyline", "navy_gold", "--mode", "batch"], ["art", "geometric", "pink", "--mode", "batch"],
                               ["picture", "geometric", "navy_gold", "--mode", "batch"], ["art", "geometric", "navy_gold", "--mode", "batch", "--variant", "2"], ["--mode", "batch"]])
def test_an_unclear_or_unsupported_approval_is_refused(capsys, isolated, a):
    before = disk(isolated)
    code, out, said = run(capsys, "art-approval", *a)
    assert code == 2 and not out and disk(isolated) == before


# ------------------------------------------------------------------ 2: the last checks before anything leaves

WITHDRAW = {"creative": lambda m: m.setattr(ai_budget, "CREATIVE_APPROVED", False), "code": lambda m: m.setattr(openai_api, "LIVE_AUTHORISED", False),
            "approval": lambda m: m.setattr(openai_api, "PILOT_MANIFEST", None), "setting": lambda m: db.set_settings({"openai_live": False}),
            "spending": lambda m: db.set_settings({"openai_enabled": False}), "window": lambda m: m.delenv("GEP_OPENAI_LIVE"), "key": lambda m: secrets.remove_openai_key(),
            "frozen": lambda m: _freeze(), "installation": lambda m: ai_budget.installation_file().unlink()}


def _freeze():
    with ai_budget.tx() as c:
        ai_budget.freeze(c, "synthetic")


@MODES
@pytest.mark.parametrize("what", WITHDRAW)
@pytest.mark.parametrize("point", ["after_reserve", "before_create", "after_attempt"])
def test_a_permission_withdrawn_at_the_last_moment_stops_the_request(client, ai, live, monkeypatch, mode, what, point):
    """After the money was reserved, after the upload, and even after the attempt was recorded (a laptop that slept there)."""
    if point == "before_create" and mode == "standard":
        pytest.skip("a standard request has no upload")
    stop_at(monkeypatch, point, lambda: WITHDRAW[what](monkeypatch))
    r = ask(mode)
    assert not r["ok"] and r["code"] == "stopped" and r["sent"] is False
    assert not [u for u in posted(ai) if not u.endswith("/v1/files")] and not (point == "after_reserve" and posted(ai))
    assert spends() == [("released", HOLD[mode], 0)]


@MODES
@pytest.mark.parametrize("change", [{"target": "creative:deco_art:waves:navy_gold:1"}, {"target": None}, {"target_version": "creative-0"}, {"max_micro": 1}, {"kind": "edit"}, {"mode": "other"}])
def test_an_approval_covers_only_its_own_artwork(client, ai, live, mode, change):
    live({k: v for k, v in (entry(mode) | change).items() if v is not None})
    assert not ask(mode)["ok"] and not ai.calls and not spends()


def test_approved_artwork_cannot_go_another_way(client, ai, live):
    """The same words under another name would skip the artwork lock, the private files and the record of where it came from."""
    spec = {"target": "trial:other", "target_version": "v1", "prompt": ca.prompt(ART, "geometric", "navy_gold")}
    for send in (lambda **k: ai_jobs.submit_batch("generate", [spec], **k), lambda **k: ai_jobs.submit_standard("generate", spec, **k)):
        assert send(envelope="pilot", settings=db.get_settings())["code"] == "not_approved"
    assert not ai.calls and not spends()


@MODES
@pytest.mark.parametrize("hours", [0, 600])
def test_a_sleeping_window_cannot_be_written_off_and_then_send(client, ai, live, monkeypatch, capsys, mode, hours):
    """The laptop slept after the attempt was recorded. While that window lives, nobody can call the request lost or close its amount."""
    seen = {}

    def asleep():
        with monkeypatch.context() as m:
            later(m, 60 * hours)
            seen["here"] = [j["state"] for j in ca.recover()["jobs"]]
            seen["offline"] = [j["state"] for j in ca.recover(retrieve=False, by_hand=True)["jobs"]]
            seen["spend"] = spends()
            (sid,) = [x["id"] for x in ledger("SELECT id FROM ai_spend")]
            seen["close"] = run(capsys, "reconcile", sid, "--unbilled", "--note", NOTE)[0]
    stop_at(monkeypatch, "after_attempt", asleep)
    assert ask(mode)["ok"]
    assert seen == {"here": ["waiting"], "offline": ["waiting"], "spend": [("reserved", HOLD[mode], None)], "close": 2}
    assert not list((config.ai_trial_dir() / "jobs").rglob("sending"))


@MODES
@pytest.mark.parametrize("point", ["after_reserve", "before_create"])
def test_a_window_that_slept_before_its_last_checks_sends_nothing_once_it_was_closed(client, ai, live, monkeypatch, mode, point):
    """Here the mark is gone (as after a crash of the first window), so recovery may give the reservation back. The old window then stops."""
    if point == "before_create" and mode == "standard":
        pytest.skip("a standard request has no upload")
    from app import flyer_openai
    monkeypatch.setattr(flyer_openai, "is_sending", lambda job: False)
    stop_at(monkeypatch, point, lambda: ca.recover(retrieve=False))
    r = ask(mode)
    assert not r["ok"] and r["sent"] is False and not [u for u in posted(ai) if not u.endswith("/v1/files")] and spends() == [("released", HOLD[mode], 0)]


@pytest.mark.parametrize("error", [httpx.DecodingError("private words"), RuntimeError("private words")])
@pytest.mark.parametrize("path", ["/v1/files", "/v1/batches"])
def test_an_unexpected_fault_in_a_batch_is_held_or_proven_unsent(client, ai, live, monkeypatch, caplog, error, path):
    real = ai.handle

    def handle(request):
        if request.method == "POST" and request.url.path == path:
            ai.calls.append(("POST", str(request.url)))
            raise error
        request.read()
        return real(request)
    monkeypatch.setattr(openai_api, "TRANSPORT", type("W", (httpx.BaseTransport,), {"handle_request": lambda self, r: handle(r)})())
    r = ask()
    assert not r["ok"] and "private words" not in json.dumps(r) + caplog.text + json.dumps(ledger("SELECT * FROM ai_jobs"))
    assert spends() == [("released", HOLD["batch"], 0) if path == "/v1/files" else ("reserved", HOLD["batch"], None)]
    assert not ask()["ok"] and len([u for u in posted(ai) if u.endswith("/v1/batches")]) == (path == "/v1/batches")


# ------------------------------------------------------------------ 3: the whole journey, with a stop in the middle

@MODES
def test_the_whole_journey_of_one_artwork(client, ai, live, monkeypatch, capsys, mode):
    """Exact approval, one reservation, one request, a lost connection or stop, every sending permission withdrawn, recovery,
    the settled cost, a person's yes, a guide with the artwork, and free reuse."""
    ident = ai_budget.verify_live()
    live(run(capsys, "art-approval", "art", "geometric", "navy_gold", "--mode", mode)[1]["entry"])
    if mode == "batch":
        ai.lose_answer.add("POST /v1/batches")                                       # it started, but the answer never came
        assert not ask(mode)["ok"]
    else:
        with monkeypatch.context() as m:
            stop_at(m, "after_answer")                                               # answered and kept, then the laptop stopped
            with pytest.raises(Stop):
                ask(mode)
    sent = posted(ai)
    assert len([u for u in sent if not u.endswith("/v1/files")]) == 1 and spends() == [("reserved", HOLD[mode], None)]
    assert not ask(mode)["ok"] and not ask("standard" if mode == "batch" else "batch")["ok"] and posted(ai) == sent

    closed(monkeypatch)
    later(monkeypatch)
    n = len(ai.calls)
    got = ca.recover(retrieve=False)
    assert len(ai.calls) == n                                                        # no contact at all
    if mode == "batch":
        assert got["now_waiting"] == 0 and spends() == [("reserved", HOLD[mode], None)] and got["jobs"][0]["state"] == "at OpenAI"
        assert ca.recover()["provider"].startswith("Not asked") and len(ai.calls) == n
        closed(monkeypatch, retrieval=ident)
        finish(ai)
        got = ca.recover()
    assert got["now_waiting"] == 1 and posted(ai) == sent
    (s,) = spends()
    assert s[0] == "settled" and 0 < s[2] <= HOLD[mode] and len(ledger("SELECT * FROM ai_events WHERE kind='settle'")) == 1

    key = creative.art_key(ART, "geometric", "navy_gold", "tall", ca.VERSION)
    assert not creative.library()                                                    # nothing without a person
    assert use(client, key, confirmed=TICKS[:1]).status_code == 400 and use(client, key).status_code == 200
    (a,) = creative.library()
    assert a["meta"]["stand_in"] is False and a["source"] == "AI artwork, accepted by a person"

    pid = guide(client)
    words = {k: posts.get(pid)[k] for k in ("title", "caption", "hashtags", "topic_id")}
    assert pattern(client, pid).status_code == 200
    r = dress(client, pid)
    assert r.status_code == 200, r.text
    p = posts.get(pid)
    assert p["composition"]["background"] == {"kind": "asset", "asset_id": a["id"]} and {k: p[k] for k in words} == words
    assert posts.clearance_hold(p) is None and p["status"] == "draft"                # an unchanged guide needs no question, but still a person
    r = approve(client, pid)
    assert r.status_code == 200 and posts.get(pid)["export_file"], r.text

    two = guide(client, "ed-costs")
    assert pattern(client, two).status_code == 200 and dress(client, two).status_code == 200 and posts.get(two)["composition"]["background"]["asset_id"] == a["id"]
    for m in ("batch", "standard"):
        assert ask(m)["reused"] == a["id"]
    assert posted(ai) == sent and len(ledger("SELECT * FROM ai_spend")) == 1


# ------------------------------------------------------------------ 4: collecting is not asking

@MODES
@pytest.mark.parametrize("point", ["after_reserve", "before_create"])
def test_a_request_that_provably_never_left_is_given_back_offline(client, ai, live, monkeypatch, mode, point):
    if point == "before_create" and mode == "standard":
        pytest.skip("a standard request has no upload")
    with monkeypatch.context() as m:
        stop_at(m, point)
        with pytest.raises(Stop):
            ask(mode)
    n = len(ai.calls)
    with monkeypatch.context() as m:
        closed(m)
        got = ca.recover(retrieve=False)
    assert got["jobs"][0]["state"] == "refused" and len(ai.calls) == n and spends() == [("released", HOLD[mode], 0)]
    db.set_settings({"openai_enabled": True})
    assert ask(mode)["ok"]                                                           # never sent, so still allowed once


def test_a_standard_request_without_an_answer_is_held_for_a_person(client, ai, live, monkeypatch, capsys):
    with monkeypatch.context() as m:
        stop_at(m, "after_attempt")
        with pytest.raises(Stop):
            ask("standard")
    closed(monkeypatch)
    assert ca.recover(retrieve=False)["jobs"][0]["state"] == "waiting" and spends() == [("reserved", HOLD["standard"], None)]
    later(monkeypatch)
    assert ca.recover(retrieve=False)["jobs"][0]["state"] == "unknown" and spends() == [("unresolved", HOLD["standard"], None)]
    (sid,) = [x["id"] for x in ledger("SELECT id FROM ai_spend")]
    for how in (["--unbilled"], ["--actual-usd", "0"], ["--actual-usd", "0.1"]):     # it brought nothing, so a person says what was checked
        assert run(capsys, "reconcile", sid, *how)[0] == 2 and spends()[0][0] == "unresolved"
    assert run(capsys, "reconcile", sid, "--actual-usd", "0.1", "--note", NOTE)[0] == 0 and spends() == [("settled", HOLD["standard"], 100_000)]
    assert not ask("standard")["ok"] and len(posted(ai)) == 0


def test_a_batch_that_is_not_found_at_once_is_not_called_lost(client, ai, live, monkeypatch):
    """The answer was lost a moment ago: OpenAI's list may not show the batch yet."""
    ai.lose_answer.add("POST /v1/batches")
    ask()
    kept, ai.batches = ai.batches, {}
    assert ca.recover()["jobs"][0]["state"] == "waiting" and spends()[0][0] == "reserved"
    later(monkeypatch)
    assert ca.recover()["jobs"][0]["state"] == "lost" and spends()[0][0] == "unresolved"
    ai.batches = kept
    finish(ai)
    assert ca.recover()["now_waiting"] == 1 and spends()[0][0] == "settled"


@pytest.mark.parametrize("identity", [None, "", "other", True])
def test_collecting_needs_its_own_permission_for_this_ledger(client, ai, live, monkeypatch, identity):
    ask()
    finish(ai)
    n = len(ai.calls)
    closed(monkeypatch, retrieval=identity)
    got = ca.recover()
    assert got["provider"].startswith("Not asked") and len(ai.calls) == n and spends()[0][0] == "submitted" and got["now_waiting"] == 0


@pytest.mark.parametrize("missing", ["setting", "window", "key", "installation"])
def test_collecting_still_needs_the_ordinary_live_conditions(client, ai, live, monkeypatch, missing):
    ident = ai_budget.verify_live()
    ask()
    finish(ai)
    n = len(ai.calls)
    closed(monkeypatch, retrieval=ident)
    WITHDRAW[missing](monkeypatch)
    ca.recover()
    assert len(ai.calls) == n and spends()[0][0] == "submitted"


def test_permission_to_collect_can_never_send(client, ai, live, monkeypatch):
    ident = ai_budget.verify_live()
    closed(monkeypatch, retrieval=ident)
    db.set_settings({"openai_enabled": True})
    monkeypatch.setattr(ai_budget, "CREATIVE_APPROVED", True)
    assert not ask()["ok"] and not ask("standard")["ok"]
    with pytest.raises(openai_api.LiveRefused):
        openai_api.Client(db.get_settings())
    c = openai_api.Client(db.get_settings(), purpose="recover")
    for send in (lambda: c.upload_batch_file(b"x"), lambda: c.create_batch("f", "/v1/images/generations", {}), lambda: c.image("/v1/images/generations", {}), lambda: c.response({}),
                 lambda: c.flyer("/v1/responses", {}, "i"), *[lambda p=p: c._call("POST", p, json_body={}) for p in (*SPENT, "/v1/batches/x/other", "/v1/batches/../files/cancel", "/v1/files/x/cancel")],
                 lambda: c._call("DELETE", "/v1/files/x")):
        with pytest.raises(openai_api.LiveRefused):
            send()
    assert not ai.calls and not spends()


def test_the_permission_to_collect_stands_on_its_own(client, ai, live, monkeypatch):
    """Each safeguard by itself, not only the ones behind it: it is a full text, and it never counts as permission to send."""
    ident = ai_budget.verify_live()
    closed(monkeypatch, retrieval=ident)
    why = list(openai_api.live_blockers(db.get_settings(), "dispatch", lambda: None, lambda: ident))
    assert any("not authorised" in w for w in why) and any("no reviewed pilot approval" in w for w in why)
    assert list(openai_api.live_blockers(db.get_settings(), "recover", lambda: None, lambda: ident)) == []
    for value in (True, 1, [ident], "", None):
        monkeypatch.setattr(openai_api, "RETRIEVAL_IDENTITY", value)
        assert openai_api.may_collect() is False


def test_looking_again_refuses_a_picture_that_was_turned_down_by_itself(client, ai, live):
    key = arrived(ai)
    (item,) = ledger("SELECT id FROM ai_job_items")
    about = box.about_of(item["id"])
    use(client, key, ok=False, confirmed=[])
    (f,) = (config.ai_trial_dir() / "results").glob("*.png")
    assert box.look_again(about, f.read_bytes()) is False and box.decision(key) == "turned_down"


def test_an_answer_that_was_already_collected_is_finished_offline(client, ai, live, monkeypatch):
    ask()
    finish(ai)
    with monkeypatch.context() as m:
        stop_at(m, "after_settle")
        with pytest.raises(Stop):
            ca.recover()
    (s,) = spends()
    n = len(ai.calls)
    closed(monkeypatch)
    assert ca.recover(retrieve=False)["now_waiting"] == 1 and len(ai.calls) == n and spends() == [s]


def test_a_saved_batch_answer_is_settled_offline(client, ai, live, monkeypatch):
    """Stopped after the answer file was saved, before its cost was recorded."""
    ask()
    finish(ai)
    with monkeypatch.context() as m:
        m.setattr(ai_jobs, "_apply_files", lambda *a: (_ for _ in ()).throw(Stop()))
        with pytest.raises(Stop):
            ca.recover()
    n = len(ai.calls)
    closed(monkeypatch)
    assert ca.recover(retrieve=False)["now_waiting"] == 1 and len(ai.calls) == n and spends()[0][0] == "settled"


@pytest.mark.parametrize("how", ["billed", "unbilled"])
def test_a_batch_can_be_closed_by_hand_without_any_permission(client, ai, live, monkeypatch, capsys, how):
    """Nobody has to allow new spending, or any contact, only to put an old amount right. The amount stays held until a person decides."""
    ident = ai_budget.verify_live()
    ask()
    closed(monkeypatch)
    n = len(ai.calls)
    assert ca.recover(retrieve=False, by_hand=True)["jobs"][0]["state"] == "at OpenAI" and spends()[0][0] == "submitted"      # it may still be running
    later(monkeypatch, 60 * 25)
    assert ca.recover(retrieve=False)["jobs"][0]["state"] == "at OpenAI" and spends()[0][0] == "submitted"                    # only on purpose
    r = ca.recover(retrieve=False, by_hand=True)["jobs"][0]
    assert spends() == [("unresolved", HOLD["batch"], None)] and r["spend_id"] in json.dumps(r["next"]) and len(ai.calls) == n
    billed = ["--actual-usd", "0.06"] if how == "billed" else ["--unbilled"]
    assert run(capsys, "reconcile", r["spend_id"], *billed)[0] == 2 and run(capsys, "reconcile", r["spend_id"], *billed, "--note", NOTE)[0] == 0
    was = spends()
    closed(monkeypatch, retrieval=ident)                                             # collected after all: the picture is kept, the person's amount too
    finish(ai)
    assert ca.recover()["now_waiting"] == 1 and spends() == was and len([u for u in posted(ai) if u.endswith("/v1/batches")]) == 1
    assert bool(ai_budget.status()["frozen"]) is (how == "unbilled")                 # "not billed" and yet a picture: somebody has to look again


@pytest.mark.parametrize("state", ["settled", "released"])
def test_a_later_failed_batch_leaves_the_persons_amount_alone(client, ai, live, monkeypatch, capsys, state):
    ask()
    later(monkeypatch, 60 * 25)
    sid = ca.recover(retrieve=False, by_hand=True)["jobs"][0]["spend_id"]
    run(capsys, "reconcile", sid, *(["--actual-usd", "0.06"] if state == "settled" else ["--unbilled"]), "--note", NOTE)
    was = spends()
    assert was[0][0] == state
    for b in ai.batches.values():
        b["status"] = "failed"
    ca.recover()
    assert spends() == was


@pytest.mark.parametrize("how", [["--unbilled"], ["--actual-usd", "0"]])
def test_a_batch_that_may_still_be_running_is_not_closed_at_zero(client, ai, live, monkeypatch, capsys, how):
    """Its answer was lost and the list did not show it. It can still run and be billed until its 24 hours are over."""
    ai.lose_answer.add("POST /v1/batches")
    ask()
    kept, ai.batches = ai.batches, {}
    with monkeypatch.context() as m:
        later(m)
        assert ca.recover()["jobs"][0]["state"] == "lost"
        (sid,) = [x["id"] for x in ledger("SELECT id FROM ai_spend")]
        code, _, said = run(capsys, "reconcile", sid, *how, "--note", NOTE)
        assert code == 2 and "still" in said and spends() == [("unresolved", HOLD["batch"], None)]
    with monkeypatch.context() as m:
        later(m, 60 * 26)
        assert run(capsys, "reconcile", sid, *how, "--note", NOTE)[0] == 0 and spends()[0][0] in ("settled", "released")


def test_a_real_amount_can_be_entered_at_any_time(client, ai, live, monkeypatch, capsys):
    ai.lose_answer.add("POST /v1/batches")
    ask()
    ai.batches = {}
    later(monkeypatch)
    ca.recover()
    (sid,) = [x["id"] for x in ledger("SELECT id FROM ai_spend")]
    assert run(capsys, "reconcile", sid, "--actual-usd", "0.06", "--note", NOTE)[0] == 0 and spends() == [("settled", HOLD["batch"], 60_000)]


@pytest.mark.parametrize("status", ["expired", "cancelled"])
def test_only_openais_own_word_that_it_never_ran_gives_the_amount_back(client, ai, live, status):
    """Expired with nothing about our request in its files, or with files that cannot be read now: held, not given back."""
    ask()
    (b,), (it,) = list(ai.batches), ledger("SELECT custom_id FROM ai_job_items")
    ai.finish(b, status)
    ai.fail("GET /v1/files", 500)
    assert ca.recover()["jobs"][0]["state"] == "not_checked" and spends()[0][0] == "submitted"
    ai.drop = {it["custom_id"]}
    ai.batches[b] |= {"output_file_id": None, "error_file_id": None}
    ai.finish(b, status)
    ca.recover()
    assert spends() == [("unresolved", HOLD["batch"], None)]


def test_the_command_only_contacts_openai_when_told(client, ai, live, monkeypatch, capsys):
    ask()
    finish(ai)
    n = len(ai.calls)
    code, out, _ = run(capsys, "art-recover")
    assert code == 0 and len(ai.calls) == n and out["now_waiting"] == 0 and "--retrieve" in out["jobs"][0]["next"]
    assert run(capsys, "art-recover", "--retrieve")[1]["now_waiting"] == 1 and len(ai.calls) > n


def test_offline_recovery_leaves_flyers_and_other_work_alone(client, ai, live, monkeypatch):
    with ai_budget.tx() as c:
        for kind, target in (("count", "deal1"), ("generate", "trial:x")):
            sid = ai_budget.reserve(c, "pilot", "writing", 1000, "synthetic")
            c.execute("INSERT INTO ai_jobs(id, kind, mode, endpoint, model, status, created_at, updated_at) VALUES (?,?,'standard','e','m','submitting',?,?)", (kind, kind, "2020-01-01T00:00:00+00:00", "2020-01-01T00:00:00+00:00"))
            c.execute("INSERT INTO ai_job_items(id, job_id, custom_id, request_key, spend_id, target, target_version, status, body, created_at, updated_at) VALUES (?,?,?,?,?,?,'v','reserved','{}','x','x')", (kind, kind, kind, kind, sid, target))
    assert ca.recover(retrieve=False)["jobs"] == [] and [s[0] for s in spends()] == ["reserved", "reserved"]


# ------------------------------------------------------------------ 5: no second version of the same request

@MODES
def test_another_version_is_refused_before_any_money_is_reserved(client, ai, live, mode):
    r = ask(mode, variant=2)
    assert r["code"] == "variant" and r["sent"] is False and "same request" in r["reason"] and not spends() and not ai.calls


@MODES
def test_the_ledger_itself_refuses_a_second_version(client, ai, live, mode):
    """Also when somebody calls past the command: the other sending mode has a mark of its own, so that mark alone is not enough."""
    assert ask(mode)["ok"]
    finish(ai)
    ca.recover()
    live(entry("batch") | {"target": f"creative:{ART}:geometric:navy_gold:2"}, entry("standard") | {"target": f"creative:{ART}:geometric:navy_gold:2"})
    n, was = len(posted(ai)), spends()
    spec = {"target": f"creative:{ART}:geometric:navy_gold:2", "target_version": ca.VERSION, "prompt": ca.prompt(ART, "geometric", "navy_gold")}
    for send in (lambda **k: ai_jobs.submit_batch("generate", [spec], **k), lambda **k: ai_jobs.submit_standard("generate", spec, **k)):
        assert not send(envelope="pilot", settings=db.get_settings())["ok"]
    assert len(posted(ai)) == n and spends() == was


def test_artwork_that_was_turned_down_points_to_another_kind(client, ai, live):
    key = arrived(ai)
    assert use(client, key, ok=False, confirmed=[]).status_code == 200
    r = ask()
    assert r["code"] == "decided" and "theme or palette" in r["reason"]


# ------------------------------------------------------------------ 6: looking where a picture came from changes nothing

def test_asking_where_a_picture_came_from_changes_no_byte(client, ai, live):
    arrived(ai)
    (item,) = ledger("SELECT id FROM ai_job_items")
    root = config.ai_trial_dir()
    names, before = sorted(p.name for p in root.iterdir()), disk(root)
    assert ai_trial.origin(item["id"])["genuine"] is True and box.waiting() and ai_trial.origin("nothing") is None
    assert client.get("/api/artwork").json()["waiting"][0]["stand_in"] is False
    assert disk(root) == before and sorted(p.name for p in root.iterdir()) == names


def test_a_ledger_in_use_is_not_opened_and_the_picture_waits(client, ai, live):
    key = arrived(ai)
    (item,) = ledger("SELECT id FROM ai_job_items")
    c = ai_budget.connect()
    try:
        c.execute("INSERT INTO ai_events(at, kind) VALUES ('x', 'synthetic')")
        before = disk(config.ai_trial_dir())
        assert ai_trial.origin(item["id"]) is None and client.get("/api/artwork").json()["waiting"] == []
        r = client.post(f"/api/artwork/waiting/{key}", json={"use": True, "sha256": "x", "confirmed": TICKS})
        assert r.status_code == 400 and disk(config.ai_trial_dir()) == before
    finally:
        c.close()
    assert box.waiting()[0]["key"] == key and use(client, key).status_code == 200


@pytest.mark.parametrize("state", ["none", "live", "mock", "blank"])
def test_ordinary_web_use_never_makes_or_changes_a_ledger_and_never_sends(client, ai, monkeypatch, state):
    """Not in test mode: no synthetic ledger may be created here, and everything that could send ends the test."""
    shutil.rmtree(config.ai_trial_dir(), ignore_errors=True)
    monkeypatch.setattr(ai_budget, "AUTO_MOCK_LEDGER", False)
    if state in ("live", "mock"):
        ai_budget.init_ledger(state)
    if state == "blank":
        config.ai_trial_dir().mkdir(parents=True)
        ai_budget.db_path().write_bytes(b"")
    monkeypatch.setattr(secrets, "load_openai_key", lambda: pytest.fail("the key was opened"))
    for name in ("submit_batch", "submit_standard", "run_standard_request", "resume", "cancel"):
        monkeypatch.setattr(ai_jobs, name, lambda *a, **k: pytest.fail("a sending path ran"))
    key, about = "a" * 24, {"key": "a" * 24, "role": ART, "request_ref": "x", "stand_in": False, "sha256": "0" * 64}
    if state != "none":                                                              # a file somebody put there makes the app ask the ledger
        box._write(box._path(key, "waiting", "json"), json.dumps(about).encode())
    before, there = disk(config.ai_trial_dir()) if state != "none" else {}, config.ai_trial_dir().exists()
    pid = guide(client)
    for path in ("/api/artwork", f"/api/artwork/waiting/{key}", f"/api/posts/{pid}/designs", f"/api/posts/{pid}", "/api/today", "/api/status", "/api/posts"):
        assert client.get(path).status_code < 500, path
    client.post(f"/api/artwork/waiting/{key}", json={"use": True, "sha256": "0" * 64, "confirmed": TICKS})
    client.post(f"/api/posts/{pid}/design", json={"layout": "insight", "palette": "navy_gold", "background": "geometric", "version": posts.get(pid)["version"]})
    assert config.ai_trial_dir().exists() is there and (state == "none" or disk(config.ai_trial_dir()) == before) and not ai.calls and creative.library() == []


def test_a_ledger_and_its_helper_files_are_private(monkeypatch, isolated):
    monkeypatch.setattr(ai_budget, "AUTO_MOCK_LEDGER", False)
    old = os.umask(0o022)
    try:
        ai_budget.init_ledger("live")
        p = ai_budget.db_path()
        assert p.stat().st_mode & 0o777 == 0o600
        p.chmod(0o644)                                                               # as made by an earlier version
        c = ai_budget.connect()
        try:
            c.execute("INSERT INTO ai_events(at, kind) VALUES ('x', 'synthetic')")
            files = sorted(f.name for f in p.parent.iterdir())
            assert files == ["ledger.db", "ledger.db-shm", "ledger.db-wal"] and all(f.stat().st_mode & 0o777 == 0o600 for f in p.parent.iterdir())
        finally:
            c.close()
    finally:
        os.umask(old)


SIDE = ["ledger.db", "ledger.db-wal", "ledger.db-shm", "ledger.db-journal"]


def _spoil_ledger(m, tmp_path, name, how):
    """One ledger file (or its folder) made unsafe. Returns the file that must stay as it was."""
    f = ai_budget.db_path().with_name(name) if name != "folder" else config.ai_trial_dir()
    if name != "ledger.db" and name != "folder" and not f.exists():
        f.write_bytes(b"")
    if how == "link":
        real = tmp_path / "elsewhere"
        f.rename(real)
        f.symlink_to(real)
        return real
    if how == "dangling link":
        f.unlink()
        f.symlink_to(tmp_path / "nowhere")
    if how == "not a file":
        f.unlink()
        f.mkdir()
    if how == "someone else's":
        mine, real = f.stat().st_ino, os.stat

        def other(p, *a, **k):
            r = real(p, *a, **k)
            return os.stat_result((*r[:4], r.st_uid + 1, *r[5:10])) if r.st_ino == mine else r
        m.setattr(os, "stat", other)
        m.setattr(os, "lstat", lambda p, **k: other(p, follow_symlinks=False, **k))
        m.setattr(os, "fstat", other)
    if how in ("change refused", "change ignored"):
        f.chmod(0o777 if name == "folder" else 0o644)

        def no(*a, **k):
            if how == "change refused":
                raise PermissionError("synthetic")
        for n in ("chmod", "fchmod", "lchmod"):
            m.setattr(os, n, no, raising=False)
    return f


UNSAFE = [(n, h) for n in SIDE for h in ("link", "dangling link", "not a file", "someone else's", "change refused", "change ignored")] + \
    [("folder", h) for h in ("link", "someone else's", "change refused", "change ignored")]


@pytest.mark.parametrize("name,how", UNSAFE)
def test_a_live_ledger_that_is_not_certainly_private_is_never_opened(client, ai, live, monkeypatch, tmp_path, name, how):
    """Nothing is read, written, reserved or sent, and SQLite does not even get the file."""
    with monkeypatch.context() as m:
        _spoil_ledger(m, tmp_path, name, how)
        opened = []
        m.setattr(ai_budget, "_open", lambda p, mode: opened.append(str(p)) or pytest.fail("the ledger was opened"))
        for use_it in (ai_budget.connect, ai_budget.read, ai_budget.verify_live):
            with pytest.raises(ai_budget.LedgerUntrusted, match="private"):
                use_it()
        for mode in ("batch", "standard"):
            assert not ask(mode)["ok"]
    assert not opened and not ai.calls


def test_loose_rights_are_put_right_before_the_ledger_is_opened(client, ai, live, monkeypatch):
    p, real, seen = ai_budget.db_path(), ai_budget._open, []
    for n in SIDE[:3]:
        if not p.with_name(n).exists():
            p.with_name(n).write_bytes(b"")
        p.with_name(n).chmod(0o666)
    p.parent.chmod(0o777)

    def spy(path, mode):
        seen.append([p.with_name(n).stat().st_mode & 0o077 for n in SIDE[:3] if p.with_name(n).exists()] + [p.parent.stat().st_mode & 0o022])
        return real(path, mode)
    monkeypatch.setattr(ai_budget, "_open", spy)
    ai_budget.connect().close()
    assert seen == [[0, 0, 0, 0]] and ask()["ok"] and not any(map(any, seen))


def test_checking_the_rights_does_not_drop_the_locks_of_an_open_ledger(client, ai, live):
    """Opening and closing a database file drops this process's own SQLite locks on it, so the check may only look at names."""
    c = ai_budget.connect()
    try:
        c.execute("BEGIN IMMEDIATE")
        ai_budget.connect().close()
        code = ("import sqlite3,sys\nc=sqlite3.connect(sys.argv[1],timeout=0,isolation_level=None)\n"
                "try: c.execute('BEGIN IMMEDIATE'); print('taken')\nexcept sqlite3.OperationalError: print('locked')")
        r = subprocess.run([sys.executable, "-c", code, str(ai_budget.db_path())], capture_output=True, text=True)
        assert r.stdout.strip() == "locked", r.stderr
    finally:
        c.close()


@pytest.mark.parametrize("name,how", [("ledger.db", "link"), ("ledger.db", "someone else's"), ("ledger.db-wal", "link"), ("folder", "link"), ("folder", "someone else's")])
def test_looking_refuses_an_unsafe_ledger_and_changes_nothing(client, ai, live, monkeypatch, tmp_path, name, how):
    arrived(ai)
    (item,) = ledger("SELECT id FROM ai_job_items")
    with monkeypatch.context() as m:
        _spoil_ledger(m, tmp_path, name, how)
        assert ai_trial.origin(item["id"]) is None and ai_budget.ledger_state()["state"] == "untrusted"
        assert client.get("/api/artwork").json()["waiting"] == []


def test_looking_never_corrects_loose_rights(client, ai, live):
    arrived(ai)
    (item,) = ledger("SELECT id FROM ai_job_items")
    ai_budget.db_path().chmod(0o644)
    config.ai_trial_dir().chmod(0o777)
    before = disk(config.ai_trial_dir())
    assert ai_trial.origin(item["id"])["genuine"] is True and ai_budget.ledger_state()["state"] == "ok"
    assert disk(config.ai_trial_dir()) == before and config.ai_trial_dir().stat().st_mode & 0o777 == 0o777


@pytest.mark.parametrize("name", ["ledger.db", "folder"])
def test_the_commands_stop_quietly_at_an_unsafe_ledger(client, ai, live, monkeypatch, tmp_path, capsys, name):
    ask()
    n = len(ai.calls)
    _spoil_ledger(monkeypatch, tmp_path, name, "link")
    for a in (["art-recover"], ["art-recover", "--retrieve"], ["reconcile", "x", "--unbilled", "--note", NOTE]):
        code, _, said = run(capsys, *a)
        assert code == 2 and "not certainly private" in said, (a, said)
    db.reset_connection()
    code, out, said = run(capsys, "status")
    assert "not certainly private" in said and len(ai.calls) == n


@pytest.mark.parametrize("how", ["folder is a link", "dangling link"])
def test_the_one_time_setup_stops_before_it_writes_anything_in_an_unsafe_place(monkeypatch, tmp_path, isolated, how):
    monkeypatch.setattr(ai_budget, "AUTO_MOCK_LEDGER", False)
    folder = config.ai_trial_dir()
    shutil.rmtree(folder, ignore_errors=True)
    if how == "folder is a link":
        (tmp_path / "other").mkdir()
        folder.parent.mkdir(parents=True, exist_ok=True)
        folder.symlink_to(tmp_path / "other")
    else:
        folder.mkdir(parents=True)
        ai_budget.db_path().symlink_to(tmp_path / "nowhere")
    with pytest.raises(ai_budget.LedgerUntrusted, match="private"):
        ai_budget.init_ledger("live")
    assert not ai_budget.installation_file().exists() and not (tmp_path / "nowhere").exists()


# ------------------------------------------------------------------ 7: the folder where the artwork belongs

def elsewhere(m, tmp_path):
    db.reset_connection()
    m.setattr(config, "DATA_DIR", (tmp_path / "throwaway").resolve())
    config.ensure_dirs()
    db.set_settings({})


@pytest.mark.parametrize("ok", [True, False])
def test_a_genuine_picture_is_decided_only_where_it_was_asked_for(client, ai, live, monkeypatch, tmp_path, ok):
    """A yes in a throwaway folder would keep the decision and lose the picture. A no there would delete it."""
    key = arrived(ai)
    with monkeypatch.context() as m:
        elsewhere(m, tmp_path)
        (w,) = box.waiting()
        with pytest.raises(creative.CreativeError, match="another data folder"):
            box.decide(key, ok, TICKS, w["sha256"])
        assert creative.library() == [] and box.is_waiting(key) and box.decision(key) is None
        db.reset_connection()
    assert use(client, key).status_code == 200 and len(creative.library()) == 1


def test_a_picture_without_a_recorded_folder_is_not_decided(client, ai, live):
    key = arrived(ai)
    with ai_budget.tx() as c:
        c.execute("DELETE FROM ai_events WHERE kind='creative_folder'")
    assert use(client, key).status_code == 400 and creative.library() == [] and box.is_waiting(key)


@pytest.mark.parametrize("stop", ["asset row", "decision", "delete"])
def test_an_interrupted_acceptance_can_simply_be_repeated(client, ai, live, monkeypatch, stop):
    key = arrived(ai)
    (w,) = box.waiting()
    with monkeypatch.context() as m:
        if stop == "asset row":
            m.setattr(db, "update", lambda *a, **k: (_ for _ in ()).throw(Stop()))     # the older way: row first, facts later
            m.setattr(creative, "_row", lambda *a: (_ for _ in ()).throw(Stop()))
        elif stop == "decision":
            m.setattr(box, "_write", lambda *a: (_ for _ in ()).throw(Stop()))
        else:
            real = box._safely
            m.setattr(box, "_safely", lambda step, *a: (_ for _ in ()).throw(Stop()) if step == "private_delete" else real(step, *a))
        with pytest.raises(Stop):
            box.decide(key, True, TICKS, w["sha256"])
    n = len(ai.calls)
    if stop != "delete":
        assert use(client, key).status_code == 200
    ca.recover()
    assert box.waiting() == [] and box.decision(key) == "accepted" and len(ai.calls) == n
    rows = db.query("SELECT * FROM assets WHERE kind='deco_art'")
    assert len(rows) == 1 and rows[0]["meta"]["stand_in"] is False and ask()["reused"] == rows[0]["id"]


def test_accepted_artwork_missing_after_an_old_backup_can_be_looked_at_again(client, ai, live, capsys):
    """The app's data was put back to a day before the yes. The picture is still private beside the ledger: free, and a person looks again."""
    key = arrived(ai)
    use(client, key)
    db.execute("DELETE FROM assets WHERE kind='deco_art'")
    n, was = len(ai.calls), spends()
    r = ask()
    assert r["code"] == "decided" and "--look-again" in r["reason"] and ca.recover()["now_waiting"] == 0
    code, out, _ = run(capsys, "art-recover", "--look-again")
    assert code == 0 and out["now_waiting"] == 1 and creative.library() == [] and box.is_waiting(key)
    assert use(client, key).status_code == 200 and len(creative.library()) == 1 and len(ai.calls) == n and spends() == was


def test_looking_again_survives_a_stop_in_the_middle(client, ai, live, monkeypatch):
    key = arrived(ai)
    use(client, key)
    db.execute("DELETE FROM assets WHERE kind='deco_art'")
    with monkeypatch.context() as m:
        m.setattr(box, "put", lambda *a: (_ for _ in ()).throw(Stop()))
        with pytest.raises(Stop):
            ca.recover(retrieve=False, look_again=True)
    assert ca.recover(retrieve=False)["now_waiting"] == 1 and use(client, key).status_code == 200


def test_a_no_after_an_interrupted_yes_never_leaves_a_refused_picture_in_use(client, ai, live, monkeypatch):
    key = arrived(ai)
    (w,) = box.waiting()
    with monkeypatch.context() as m:
        m.setattr(box, "_write", lambda *a: (_ for _ in ()).throw(Stop()))
        with pytest.raises(Stop):
            box.decide(key, True, TICKS, w["sha256"])
    r = use(client, key, ok=False, confirmed=[])
    assert r.status_code == 400 and "already in the library" in r.json()["detail"] and box.decision(key) is None


@pytest.mark.parametrize("case", ["still there", "stopped", "turned down", "elsewhere", "picture changed", "decision unsafe"])
def test_looking_again_is_only_for_accepted_artwork_that_is_really_missing(client, ai, live, monkeypatch, tmp_path, case):
    key = arrived(ai)
    use(client, key, ok=case != "turned down")
    if case == "stopped":
        creative.withdraw(creative.find(key)["id"])
    if case in ("picture changed", "decision unsafe"):
        db.execute("DELETE FROM assets WHERE kind='deco_art'")
    if case == "picture changed":
        (f,) = (config.ai_trial_dir() / "results").glob("*.png")
        f.write_bytes(art_png(9))
    if case == "decision unsafe":
        spoil(monkeypatch, box._path(key, "decided", "json"), "others can read", tmp_path / "x")
    if case == "elsewhere":
        elsewhere(monkeypatch, tmp_path)
    assert ca.recover(retrieve=False, look_again=True)["now_waiting"] == 0 and box.waiting() == []
    if case != "decision unsafe":
        assert box.decision(key) == ("turned_down" if case == "turned down" else "accepted")


# ------------------------------------------------------------------ preflight, and the locks as delivered

def test_the_general_preflight_does_not_call_unapproved_artwork_ready(client, ai, live, monkeypatch, capsys):
    db.reset_connection()
    assert run(capsys, "preflight")[1]["permission_to_dispatch"] is True
    monkeypatch.setattr(ai_budget, "CREATIVE_APPROVED", False)
    out = run(capsys, "preflight")[1]
    assert out["permission_to_dispatch"] is False and out["dispatch_possible"] is False and ca.NOT_APPROVED in out["not_permitted"] and out["creative_amounts_approved"] is False


def test_everything_stays_locked_as_delivered():
    code = ("from app import ai_budget as b, config as c; from app.providers import openai_api as o\n"
            "print([o.LIVE_AUTHORISED, o.PILOT_MANIFEST, o.RETRIEVAL_IDENTITY, b.READING_APPROVED, b.CREATIVE_APPROVED, c.SINGLE_FLYER_DEALS, c.FLYER_READING, c.DEAL_PERMITS, c.PERMIT_DEMO, c.CREATIVE_DESIGN])\n"
            "print([b.MONTHLY_BUDGET, b.CEILING, b.PILOT, b.WRITING, b.IMAGE_OUTPUT_ALLOWANCE])")
    r = subprocess.run([sys.executable, "-B", "-c", code], cwd=config.APP_ROOT, env={"PATH": "/usr/bin"}, capture_output=True, text=True)
    assert r.stdout.splitlines() == ["[False, None, None, False, False, False, False, False, False, False]", "[15000000, 13500000, 1000000, 2000000, 12000]"], r.stderr


def test_the_request_itself_did_not_change():
    e = entry()
    assert e["payload_sha256"] == "4abb6c1fc3bb0b571b471bed57bd8bffe68697f4e85284f7de992235b94e8e12" and e["model"] == "gpt-image-2.5-flare-2026-09-08"
    assert e["max_micro"] == HOLD["batch"] and entry("standard")["max_micro"] == HOLD["standard"]

