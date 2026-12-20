"""Milestone 1A acceptance checks: optional OpenAI with spending controls, Batch, recovery and local
fallback. Mocks and synthetic fixtures only: every request goes to app.providers.openai_mock through
an httpx.MockTransport, and conftest makes any real OpenAI lookup fail the test."""
from __future__ import annotations

import io
import json
import os
import socket
import subprocess
import sys
import threading
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest
from PIL import Image

from app import ai_budget, ai_copy, ai_jobs, ai_trial, config, db, posts, today
from app.ai_budget import USD, BudgetRefused
from app.providers import openai_api, openai_mock, secrets
from app.render import engine
from tests.helpers import approve_shown, band, comp_for, six_ideas

ROOT = Path(__file__).resolve().parents[1]
MODEL = ai_jobs.BATCH_IMAGE_MODEL


# ------------------------------------------------------------------ fixtures

@pytest.fixture
def fake():
    return openai_mock.FakeOpenAI()


@pytest.fixture
def on():
    return db.set_settings({"openai_enabled": True})


def at(monkeypatch, *ymd_h):
    dt = datetime(*ymd_h, tzinfo=timezone.utc)
    monkeypatch.setattr(ai_budget, "now", lambda: dt)
    return dt


def spec(target="trial:a", version="v1", prompt="Calm Dubai waterfront at golden hour, no text"):
    return {"target": target, "target_version": version, "prompt": prompt}


def edit_spec(target="trial:flyer"):
    b = io.BytesIO()
    Image.new("RGB", (512, 640), (20, 30, 50)).save(b, "PNG")
    png = b.getvalue()
    return {"target": target, "target_version": "v1", "prompt": "Remove the bottom strip only.",
            "source": {"id": "synthetic-flyer", "sha256": "abc", "png": png}}


def spend_rows() -> list[dict]:
    c = ai_budget.read()
    try:
        return [dict(r) for r in c.execute("SELECT * FROM ai_spend ORDER BY rowid")]
    finally:
        c.close()


def events(kind: str) -> list[dict]:
    c = ai_budget.read()
    try:
        return [dict(r) for r in c.execute("SELECT * FROM ai_events WHERE kind=?", (kind,))]
    finally:
        c.close()


def reserve(envelope, purpose, amount, settings=None):
    with ai_budget.tx() as c:
        return ai_budget.reserve(c, envelope, purpose, amount, "test", 0, settings or db.get_settings())


def batch(fake, kind="generate", specs=None, envelope="pilot", **kw):
    r = ai_jobs.submit_batch(kind, specs or [spec()], envelope=envelope, settings=db.get_settings(),
                             transport=fake.transport(), **kw)
    return r


def openai_calls(fake, path_part=""):
    return [c for c in fake.calls if path_part in c[1]]


# ------------------------------------------------------------------ switches and zero live traffic

def test_live_access_is_off_by_default_and_refused_in_code():
    s = db.get_settings()
    assert s["openai_enabled"] is False and s["openai_live"] is False
    assert openai_api.LIVE_AUTHORISED is False
    ok, why = openai_api.live_gate(s)
    assert not ok and "not authorised" in why


def test_dummy_key_and_both_switches_still_make_no_network_traffic(monkeypatch, on):
    secrets.save_openai_key("sk-dummy-not-real")
    db.set_settings({"openai_live": True})
    monkeypatch.setenv("GEP_OPENAI_LIVE", "1")
    attempts = []
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: attempts.append(a) or (_ for _ in ()).throw(OSError("no")))
    monkeypatch.setattr(socket.socket, "connect", lambda self, *a: attempts.append(a) or (_ for _ in ()).throw(OSError("no")))
    for transport in (None, httpx.HTTPTransport()):          # the real transports, never a mock
        monkeypatch.setattr(openai_api, "TRANSPORT", transport)
        s = db.get_settings()
        assert ai_jobs.submit_batch("generate", [spec()], envelope="pilot", settings=s)["fallback"] == "local"
        assert ai_jobs.submit_standard("generate", spec(), envelope="pilot", settings=s)["fallback"] == "local"
        assert ai_copy.draft({"topic": "x"}, target="t", target_version="v", envelope="pilot", settings=s)["fallback"] == "local"
        assert ai_jobs.resume(settings=s)[0]["state"] == "not_checked"
        with pytest.raises(openai_api.LiveRefused):
            openai_api.Client(s, transport)
    assert attempts == []
    assert spend_rows() == []                                 # nothing reserved either


def test_phone_mode_never_uses_openai(monkeypatch, fake, on):
    monkeypatch.setattr(config, "PHONE_MODE", True)
    assert batch(fake)["fallback"] == "local"
    assert fake.calls == [] and spend_rows() == []


def test_missing_key_unsupported_model_size_or_quality_stay_local(fake, on, monkeypatch):
    assert secrets.load_openai_key() is None
    # even if live work were one day authorised with both switches on, no key means no request
    monkeypatch.setattr(openai_api, "LIVE_AUTHORISED", True)
    monkeypatch.setattr(openai_api, "TRANSPORT", None)
    monkeypatch.setenv("GEP_OPENAI_LIVE", "1")
    s = db.set_settings({"openai_live": True})
    r = ai_jobs.submit_batch("generate", [spec()], envelope="pilot", settings=s)
    assert r["fallback"] == "local" and "No OpenAI key" in r["reason"]
    monkeypatch.setattr(openai_api, "LIVE_AUTHORISED", False)
    assert batch(fake, model="gpt-image-unknown")["code"] == "no_bound"
    assert batch(fake, quality="auto")["code"] == "no_bound"
    assert batch(fake, quality="xhigh")["code"] == "no_bound"
    with pytest.raises(ai_budget.NoSafeBound):
        ai_budget.authorise_image(MODEL, "batch", ai_jobs.GEN, dict(ai_jobs.image_body("generate", MODEL, "p", "medium"), size="auto"))
    with pytest.raises(ai_budget.NoSafeBound):
        ai_budget.authorise_text("gpt-6.1-terra", {"model": "gpt-6.1-terra", "input": "x"})     # no output bound
    assert fake.calls == [] and spend_rows() == []


def test_payloads_send_only_supported_fields():
    g = ai_jobs.image_body("generate", MODEL, "p", "medium")
    e = ai_jobs.image_body("edit", MODEL, "p", "high", b"png")
    assert set(g) == {"model", "prompt", "size", "quality", "n"} and g["n"] == 1 and g["size"] == "1024x1280"
    assert set(e) == set(g) | {"images"}
    assert "complexity" not in e and "input_fidelity" not in e


# ------------------------------------------------------------------ mock flows

def test_matched_standard_batch_pair_and_one_batch_edit(fake, on):
    st = ai_jobs.submit_standard("generate", spec(), envelope="pilot", settings=db.get_settings(), transport=fake.transport())
    assert st["ok"] and st["status"] == "imported"
    b = batch(fake)                                            # same brief, Batch: the one allowed pair
    assert b["ok"]
    ed = batch(fake, "edit", [edit_spec()])
    assert ed["ok"]
    for bid in list(fake.batches):
        fake.finish(bid)
    ai_jobs.resume(settings=db.get_settings(), transport=fake.transport())
    rows = spend_rows()
    assert [r["state"] for r in rows] == ["settled"] * 3
    usage_g = fake._usage(ai_jobs.GEN, {})
    usage_e = fake._usage(ai_jobs.EDIT, {"images": [1]})
    assert rows[0]["actual"] == ai_budget.actual_image(MODEL, "standard", usage_g) == 125_100
    assert rows[1]["actual"] == ai_budget.actual_image(MODEL, "batch", usage_g) == 62_550
    assert rows[2]["actual"] == ai_budget.actual_image(MODEL, "batch", usage_e) == 68_550
    assert all(r["actual"] <= r["reserved"] for r in rows)
    res = ai_trial.results()
    assert len(res) == 3 and {r["mode"] for r in res} == {"standard", "batch"}
    # generations and edits never share a batch
    assert {b["endpoint"] for b in fake.batches.values()} == {ai_jobs.GEN, ai_jobs.EDIT} and len(fake.batches) == 2


def test_repeats_are_refused_even_after_import(fake, on):
    assert batch(fake)["ok"]
    fake.finish(next(iter(fake.batches)))
    ai_jobs.resume(settings=db.get_settings(), transport=fake.transport())
    n = len(fake.calls)
    again = batch(fake)
    assert again["fallback"] == "local" and again["code"] == "duplicate"
    assert batch(fake, specs=[spec(version="v2")])["ok"]      # a new visual version is a new request
    assert len(spend_rows()) == 2 and len(fake.calls) > n


def test_out_of_order_lines_are_matched_by_custom_id(fake, on):
    r = batch(fake, specs=[spec("trial:a"), spec("trial:b"), spec("trial:c")])
    fake.finish(r["batch_id"])
    lines = [json.loads(x) for x in fake.files[fake.batches[r["batch_id"]]["output_file_id"]].decode().splitlines()]
    assert [x["custom_id"] for x in lines] == list(reversed(r["items"]))
    ai_jobs.resume(settings=db.get_settings(), transport=fake.transport())
    job = ai_jobs._job(r["job_id"])
    for item in job["items"]:
        res = next(x for x in ai_trial.results() if x["item_id"] == item["id"])
        assert res["target"] == item["target"]
        with Image.open(config.ai_trial_dir() / res["file"]) as im:
            assert im.convert("RGB").getpixel((5, 5)) == openai_mock.color_for(item["custom_id"])


def test_structured_copy_fixture(fake, on):
    facts = {"topic": "Five costs to budget", "costs": ["transfer fee 4%", "agency fee"], "audience": "buyers"}
    fake.copy_output = {"id": "c1", "audience": "First-time buyers", "takeaway": "Plan the 4% transfer fee.",
                        "headline": "Five costs to budget", "caption": "Plan for the 4% transfer fee and agency fee.",
                        "invitation": "Message us for a cost list for your home.", "hashtags": ["#DubaiProperty"],
                        "visual_brief": "Calm skyline"}
    r = ai_copy.draft(facts, target="trial:copy", target_version="v1", envelope="pilot", settings=db.get_settings(),
                      transport=fake.transport())
    assert r["ok"] and r["draft"]["draft"]["headline"] == "Five costs to budget" and not r["draft"]["rejected"]
    row = spend_rows()[0]
    assert row["purpose"] == "writing" and row["state"] == "settled"
    assert row["actual"] == ai_budget.actual_text("gpt-6.1-terra", "standard", {"input_tokens": 900, "output_tokens": 700})
    assert row["reserved"] >= row["actual"]
    # invented contact, price and date are rejected (still settled: it was billed)
    fake.copy_output = dict(fake.copy_output, caption="Only AED 999,000 until 31 Jan 2027. Call +971 50 000 0000.")
    r2 = ai_copy.draft(facts, target="trial:copy", target_version="v2", envelope="pilot", settings=db.get_settings(),
                       transport=fake.transport())
    assert r2["draft"]["draft"] is None and len(r2["draft"]["rejected"]) >= 3
    assert spend_rows()[1]["state"] == "settled"
    assert ai_jobs._job(r2["job_id"])["items"][0]["status"] == "unusable"


def test_text_bound_covers_the_whole_serialised_request():
    body = ai_copy.request_body({"topic": "x" * 500})
    need = ai_budget.text_bytes(body)
    assert need > len(body["instructions"]) + len(json.dumps(ai_copy.SCHEMA)) + 500
    assert ai_budget.authorise_text("gpt-6.1-terra", body) == -(-need * 100 // 100) + 4_000 * 5


# ------------------------------------------------------------------ recovery

def test_restart_then_resume_imports_once(fake, on):
    r = batch(fake, specs=[spec("trial:a"), spec("trial:b")])
    db.reset_connection()                                      # the laptop restarts: nothing kept in memory
    assert ai_jobs.resume(settings=db.get_settings(), transport=fake.transport())[0]["state"] == "validating"
    fake.finish(r["batch_id"])
    first = ai_jobs.resume(r["job_id"], settings=db.get_settings(), transport=fake.transport())
    assert first[0]["state"] == "done"
    second = ai_jobs.resume(r["job_id"], settings=db.get_settings(), transport=fake.transport())
    assert second[0]["state"] == "done"
    assert len(events("settle")) == 2 and len(ai_trial.results()) == 2
    assert len(openai_calls(fake, "/content")) == 1           # the output file is read once


def test_billed_but_corrupt_picture_is_settled_not_saved(fake, on):
    r = batch(fake)
    fake.corrupt.add(r["items"][0])
    fake.finish(r["batch_id"])
    ai_jobs.resume(settings=db.get_settings(), transport=fake.transport())
    assert spend_rows()[0]["state"] == "settled" and spend_rows()[0]["actual"] > 0
    assert ai_jobs._job(r["job_id"])["items"][0]["status"] == "unusable"
    assert ai_trial.results() == []


@pytest.mark.parametrize("how", ["expired", "cancelled"])
def test_partial_expiry_or_cancellation(fake, on, how):
    r = batch(fake, specs=[spec("trial:a"), spec("trial:b"), spec("trial:c")])
    if how == "cancelled":
        assert ai_jobs.cancel(r["job_id"], settings=db.get_settings(), transport=fake.transport())["state"] == "cancelling"
    fake.expire.add(r["items"][1])
    fake.finish(r["batch_id"], how)
    ai_jobs.resume(settings=db.get_settings(), transport=fake.transport())
    states = {i["id"]: i["status"] for i in ai_jobs._job(r["job_id"])["items"]}
    assert states[r["items"][1]] == "released"
    assert states[r["items"][0]] == states[r["items"][2]] == "imported"   # completed work is billed and kept
    assert [x["state"] for x in spend_rows()].count("settled") == 2


def test_lost_batch_id_is_found_by_metadata(fake, on):
    fake.lose_answer.add("POST /v1/batches")                  # created, but the answer never arrived
    r = batch(fake)
    assert r["fallback"] == "local" and r["job_id"]
    assert spend_rows()[0]["state"] == "reserved"             # kept: it may be running
    assert len(fake.batches) == 1
    rep = ai_jobs.resume(settings=db.get_settings(), transport=fake.transport())
    assert ai_jobs._job(r["job_id"])["batch_id"] == next(iter(fake.batches))
    assert rep[0]["state"] == "validating"
    assert len([c for c in fake.calls if c[0] == "POST" and c[1].endswith("/v1/batches")]) == 1   # never resubmitted


def test_unknown_submission_after_restart_becomes_unresolved(fake, on, monkeypatch):
    def stop(name):
        if name == "before_create":
            raise KeyboardInterrupt("laptop switched off")
    monkeypatch.setattr(ai_jobs, "_checkpoint", stop)
    with pytest.raises(KeyboardInterrupt):
        batch(fake)
    monkeypatch.setattr(ai_jobs, "_checkpoint", lambda name: None)
    db.reset_connection()
    rep = ai_jobs.resume(settings=db.get_settings(), transport=fake.transport())
    assert rep[0]["state"] == "lost"
    row = spend_rows()[0]
    assert row["state"] == "unresolved" and row["reserved"] > 0
    assert ai_budget.status()["unresolved"] == row["reserved"]
    assert not [c for c in fake.calls if c[0] == "POST" and c[1].endswith("/v1/batches")]


def test_missing_usage_stays_unresolved_at_the_allowance(fake, on):
    r = batch(fake)
    fake.no_usage.add(r["items"][0])
    fake.finish(r["batch_id"])
    ai_jobs.resume(settings=db.get_settings(), transport=fake.transport())
    row = spend_rows()[0]
    assert row["state"] == "unresolved" and row["actual"] is None
    assert ai_budget.status()["committed"] == row["reserved"]
    assert len(ai_trial.results()) == 1                        # the picture is kept; the cost is reconciled by hand
    done = ai_budget.reconcile_manually(row["id"], 70_000)
    assert done["state"] == "settled" and done["actual"] == 70_000


@pytest.mark.parametrize("where", ["GET /v1/batches/", "GET /v1/files/"])
def test_retrieval_refusal_never_releases_the_reservation(fake, on, where):
    r = batch(fake)
    fake.finish(r["batch_id"])
    fake.fail(where, 429, 403)
    for _ in range(2):
        rep = ai_jobs.resume(settings=db.get_settings(), transport=fake.transport())
        assert rep[0]["state"] == "not_checked"
        assert spend_rows()[0]["state"] == "submitted"
    assert ai_budget.status()["reserved"] == spend_rows()[0]["reserved"]
    ai_jobs.resume(settings=db.get_settings(), transport=fake.transport())      # the outcome is known later
    assert spend_rows()[0]["state"] == "settled"


def test_restart_between_settlement_and_saving_batch(fake, on, monkeypatch):
    r = batch(fake)
    fake.finish(r["batch_id"])
    calls = []

    def stop(name):
        if name == "after_settle" and not calls:
            calls.append(name)
            raise KeyboardInterrupt("laptop switched off")
    monkeypatch.setattr(ai_jobs, "_checkpoint", stop)
    with pytest.raises(KeyboardInterrupt):
        ai_jobs.resume(settings=db.get_settings(), transport=fake.transport())
    assert spend_rows()[0]["state"] == "settled" and ai_trial.results() == []
    db.reset_connection()
    ai_jobs.resume(settings=db.get_settings(), transport=fake.transport())
    ai_jobs.resume(settings=db.get_settings(), transport=fake.transport())
    assert len(events("settle")) == 1 and len(ai_trial.results()) == 1
    assert len(openai_calls(fake, "/content")) == 1           # recovered from the saved output, no second download
    assert ai_jobs._job(r["job_id"])["status"] == "done"


def test_restart_between_settlement_and_saving_standard(fake, on, monkeypatch):
    def stop(name):
        if name == "after_settle":
            raise KeyboardInterrupt("laptop switched off")
    monkeypatch.setattr(ai_jobs, "_checkpoint", stop)
    with pytest.raises(KeyboardInterrupt):
        ai_jobs.submit_standard("generate", spec(), envelope="pilot", settings=db.get_settings(), transport=fake.transport())
    monkeypatch.setattr(ai_jobs, "_checkpoint", lambda name: None)
    n = len(fake.calls)
    db.reset_connection()
    ai_jobs.resume(settings=db.get_settings(), transport=fake.transport())
    ai_jobs.resume(settings=db.get_settings(), transport=fake.transport())
    assert len(fake.calls) == n                                # no second paid request
    assert len(events("settle")) == 1 and len(ai_trial.results()) == 1
    assert spend_rows()[0]["state"] == "settled"


def test_standard_timeout_is_unresolved_and_never_retried(fake, on):
    fake.lose_answer.add("POST /v1/images/generations")
    r = ai_jobs.submit_standard("generate", spec(), envelope="pilot", settings=db.get_settings(), transport=fake.transport())
    assert r["fallback"] == "local"
    assert spend_rows()[0]["state"] == "unresolved"
    assert ai_jobs.submit_standard("generate", spec(), envelope="pilot", settings=db.get_settings(),
                                   transport=fake.transport())["code"] == "duplicate"
    assert len(openai_calls(fake, "/images/")) == 1


@pytest.mark.parametrize("code", ["api_key_spend_limit_exceeded", "project_spend_limit_exceeded",
                                  "organization_spend_limit_exceeded", "insufficient_quota"])
def test_spend_limit_refusals_release_and_freeze(fake, on, code):
    fake.fail("POST /v1/batches", code)
    r = batch(fake)
    assert r["fallback"] == "local"
    assert spend_rows()[0]["state"] == "released"            # refused at creation: never ran
    assert ai_budget.status()["frozen"]
    assert batch(fake, specs=[spec("trial:z")])["code"] == "frozen"


def test_disable_switch_blocks_new_spend_but_allows_reconciliation(fake, on):
    r = batch(fake)
    db.set_settings({"openai_enabled": False})
    assert batch(fake, specs=[spec("trial:b")])["code"] == "disabled"
    fake.finish(r["batch_id"])
    ai_jobs.resume(settings=db.get_settings(), transport=fake.transport())
    assert spend_rows()[0]["state"] == "settled" and len(ai_trial.results()) == 1


# ------------------------------------------------------------------ budget

def test_worked_first_day_pacing_example(monkeypatch, on):
    """1 Jan (31 days): images may commit 11.50 x 1/31 = USD 0.370968 by the end of day 1."""
    at(monkeypatch, 2027, 1, 1, 9)
    assert ai_budget.pacing_allowance() == 370_968
    b = ai_budget.authorise_image(MODEL, "batch", ai_jobs.GEN, ai_jobs.image_body("generate", MODEL, spec()["prompt"], "medium"))
    s = ai_budget.authorise_image(MODEL, "standard", ai_jobs.GEN, ai_jobs.image_body("generate", MODEL, spec()["prompt"], "medium"))
    assert b == 180_000 + _text(spec()["prompt"], 250) and s == 360_000 + _text(spec()["prompt"], 500)
    reserve("monthly", "image", b)                            # 1st Batch picture: ~0.1807
    reserve("monthly", "image", b)                            # 2nd: ~0.3614 <= 0.370968
    with pytest.raises(BudgetRefused) as e:
        reserve("monthly", "image", b)                        # 3rd would be ~0.5421
    assert e.value.code == "pacing"
    reserve("monthly", "writing", 20_000)                     # writing is not paced
    at(monkeypatch, 2027, 1, 2, 9)                            # day 2 allows 0.741936 in total
    reserve("monthly", "image", b)
    with pytest.raises(BudgetRefused):
        reserve("monthly", "image", s)                        # a standard picture does not fit today
    reserve("pilot", "image", s)                              # the manual pilot is exempt from pacing only


def _text(prompt, cents):
    body = ai_jobs.image_body("generate", MODEL, prompt, "medium")
    return -(-ai_budget.text_bytes(body) * cents // 100)


def test_pilot_is_cumulative_and_never_uses_the_monthly_envelope(monkeypatch, on):
    at(monkeypatch, 2027, 1, 20)
    reserve("pilot", "image", 600_000)
    with pytest.raises(BudgetRefused) as e:
        reserve("pilot", "image", 400_001)
    assert e.value.code == "pilot"
    assert ai_budget.status()["available"] > 12 * USD          # the monthly envelope had room, and was not used
    at(monkeypatch, 2027, 2, 3)                                # a new month never resets the pilot
    with pytest.raises(BudgetRefused):
        reserve("pilot", "writing", 400_001)
    with ai_budget.tx() as c:
        ai_budget.freeze(c, "test")
    ai_budget.clear_freeze()                                   # nor does clearing a freeze
    with pytest.raises(BudgetRefused):
        reserve("pilot", "image", 400_001)
    reserve("pilot", "image", 400_000)                         # exactly USD 1 in total
    assert ai_budget.status()["pilot"] == PILOT_TOTAL


PILOT_TOTAL = 1_000_000


def test_pilot_total_survives_other_processes_and_restarts(monkeypatch, on, tmp_path):
    code = ("from app import ai_budget, db\n"
            "with ai_budget.tx() as c:\n"
            "    ai_budget.reserve(c, 'pilot', 'image', 450000, 'other process', 0, {'openai_enabled': True})\n")
    env = dict(os.environ, GEP_DATA_DIR=str(config.DATA_DIR))
    subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, check=True)
    db.reset_connection()
    assert ai_budget.status()["pilot"] == 450_000
    reserve("pilot", "image", 450_000)
    with pytest.raises(BudgetRefused):
        reserve("pilot", "image", 100_001)


def test_pilot_counts_once_inside_the_shared_ceiling_and_never_switches_envelope(monkeypatch, on, fake):
    """Closeout check: the pilot is exempt from pacing only. Its charges and open reservations count
    exactly once inside the shared USD 13.50 ceiling, and a refused pilot request never moves to
    the monthly envelope. Writing requests are used so image pacing plays no part."""
    at(monkeypatch, 2027, 1, 15)
    filler = reserve("monthly", "writing", 13_000_000)
    with ai_budget.tx() as c:
        ai_budget.settle(c, filler, 13_000_000)                 # settled this month
    reserve("monthly", "writing", 490_000)                      # open: 13.49 committed in total
    assert ai_budget.status()["committed"] == 13_490_000 and ai_budget.status()["pilot"] == 0
    with pytest.raises(BudgetRefused) as e:
        reserve("pilot", "writing", 20_000)                     # 13.51 > 13.50, fresh pilot or not
    assert e.value.code == "ceiling"
    rows_before = spend_rows()
    with ai_budget.tx() as c:                                   # back to 13.48 committed
        top = c.execute("SELECT id FROM ai_spend WHERE state='reserved'").fetchone()[0]
        ai_budget.release(c, top, "test: confirmed unbilled")
    reserve("monthly", "writing", 480_000)
    assert ai_budget.status()["committed"] == 13_480_000
    pid = reserve("pilot", "writing", 20_000)                   # fits exactly
    st = ai_budget.status()
    assert st["committed"] == 13_500_000 and st["available"] == 0 and st["pilot_available"] == 980_000
    with ai_budget.tx() as c:
        ai_budget.settle(c, pid, 20_000)
    st = ai_budget.status()                                     # settled replaces the reservation: no double count
    assert st["committed"] == 13_500_000 and st["settled"] == 13_020_000 and st["pilot"] == 20_000
    assert st["available"] == 0 and st["pilot_available"] == 980_000 and not st["frozen"]
    assert len(rows_before) + 2 == len(spend_rows())

    # a fresh month with ample headroom: 0.99 already on the pilot, a further 0.02 must fail
    at(monkeypatch, 2027, 2, 15)
    reserve("pilot", "writing", 970_000)                        # pilot total 0.99 (never reset)
    assert ai_budget.status()["pilot"] == 990_000 and ai_budget.status()["available"] > 12 * USD
    with pytest.raises(BudgetRefused) as e:
        reserve("pilot", "writing", 20_000)
    assert e.value.code == "pilot"
    # the pilot commands cannot switch envelope after a refusal: nothing monthly is created
    n = len(spend_rows())
    d = ai_copy.draft({"topic": "synthetic"}, target="trial:copy", target_version="v9", envelope="pilot",
                      settings=db.get_settings(), transport=fake.transport())
    b = ai_jobs.submit_batch("generate", [spec("trial:p9")], envelope="pilot", settings=db.get_settings(),
                             transport=fake.transport())
    assert d["code"] == b["code"] == "pilot" and d["fallback"] == b["fallback"] == "local"
    assert len(spend_rows()) == n and fake.calls == []
    assert not [r for r in spend_rows() if r["envelope"] == "monthly" and r["opened_month"] == "2027-02"]
    src = (ROOT / "scripts" / "openai_trial.py").read_text()
    assert "monthly" not in src.split("def main")[1]                  # the command has no monthly path or option
    assert src.count('envelope="pilot"') == 3                         # batch (generate/edit), standard, copy


def test_writing_allocation_is_protected_without_double_counting(monkeypatch, on):
    at(monkeypatch, 2027, 1, 31)                               # pacing allows the full 11.50 by the last day
    reserve("monthly", "image", 11_500_000)
    with pytest.raises(BudgetRefused) as e:
        reserve("monthly", "image", 1)
    assert e.value.code in ("writing_protected", "pacing")
    reserve("monthly", "writing", 1_500_000)                   # writing uses its own 2.00
    assert ai_budget.status()["writing_protection"] == 500_000
    reserve("monthly", "writing", 500_000)                     # the whole 13.50 is now committed, once
    assert ai_budget.status()["committed"] == ai_budget.CEILING
    with pytest.raises(BudgetRefused) as e:
        reserve("monthly", "writing", 1)
    assert e.value.code == "ceiling"


def test_open_reservations_from_earlier_months_count_once(monkeypatch, on):
    at(monkeypatch, 2027, 1, 31)
    old = reserve("pilot", "image", 300_000)                   # submitted in January, still open
    lost = reserve("pilot", "image", 100_000)                  # outcome unknown since January
    with ai_budget.tx() as c:
        ai_budget.mark_submitted(c, old)
        ai_budget.mark_unresolved(c, lost, "unknown")
    at(monkeypatch, 2027, 2, 1)
    st = ai_budget.status()
    assert st["month"] == "2027-02" and st["committed"] == 400_000 and st["reserved"] == 300_000
    assert st["unresolved"] == 100_000                         # carried into February, counted once
    with ai_budget.tx() as c:
        ai_budget.release(c, lost, "test: confirmed unbilled")
    with ai_budget.tx() as c:
        ai_budget.settle(c, old, 250_000)
    st = ai_budget.status()
    assert st["committed"] == 250_000 and st["reserved"] == 0  # replaced, not added
    c = ai_budget.read()
    assert ai_budget.totals(c, "2027-01")["settled"] == 0      # billed in the month it completed
    c.close()


def test_overage_is_recorded_in_full_and_freezes(monkeypatch, on):
    sid = reserve("pilot", "image", 200_000)
    with ai_budget.tx() as c:
        ai_budget.settle(c, sid, 260_000)
    row = spend_rows()[0]
    assert row["actual"] == 260_000                            # never clamped to the reservation
    assert ai_budget.status()["frozen"] and events("overage")
    with pytest.raises(BudgetRefused) as e:
        reserve("monthly", "writing", 1)
    assert e.value.code == "frozen"
    ai_budget.clear_freeze()
    assert spend_rows()[0]["actual"] == 260_000 and ai_budget.status()["pilot"] == 260_000
    reserve("monthly", "writing", 1)


def test_clearing_a_freeze_never_clears_unresolved_amounts(on):
    sid = reserve("pilot", "image", 300_000)
    with ai_budget.tx() as c:
        ai_budget.mark_unresolved(c, sid, "unknown")
        ai_budget.freeze(c, "test")
    ai_budget.clear_freeze()
    st = ai_budget.status()
    assert st["unresolved"] == 300_000 and st["pilot"] == 300_000 and not st["frozen"]


def test_concurrent_reservations_never_pass_a_limit(on):
    """Two threads and a separate process race for the last of the pilot: 6 x 0.30 asked, 3 fit."""
    amount, results, barrier = 300_000, [], threading.Barrier(2)
    code = ("import sys\nfrom app import ai_budget\nok=0\n"
            "for _ in range(2):\n"
            "    try:\n"
            "        with ai_budget.tx() as c:\n"
            "            ai_budget.reserve(c, 'pilot', 'image', 300000, 'proc', 0, {'openai_enabled': True})\n"
            "        ok+=1\n"
            "    except ai_budget.BudgetRefused:\n"
            "        pass\n"
            "print(ok)\n")
    proc = subprocess.Popen([sys.executable, "-c", code], cwd=ROOT, env=dict(os.environ), stdout=subprocess.PIPE, text=True)

    def worker():
        barrier.wait()
        for _ in range(2):
            try:
                reserve("pilot", "image", amount, {"openai_enabled": True})
                results.append(1)
            except BudgetRefused:
                results.append(0)
    ts = [threading.Thread(target=worker) for _ in range(2)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    other = int(proc.communicate(timeout=60)[0].strip())
    assert sum(results) + other == 3
    assert ai_budget.status()["pilot"] == 900_000 <= ai_budget.PILOT


# ------------------------------------------------------------------ isolation and fallback

def test_trial_storage_is_outside_the_data_folder():
    assert not config.ai_trial_dir().resolve().is_relative_to(config.DATA_DIR.resolve())
    assert ai_budget.db_path().parent == config.ai_trial_dir()


def test_trial_results_never_reach_posts_assets_backups_sync_today_or_downloads(client, fake, on, tmp_path, monkeypatch):
    from app import backup, sync
    today.prepare(make_ideas=six_ideas)
    r = batch(fake)
    fake.finish(r["batch_id"])
    ai_jobs.resume(settings=db.get_settings(), transport=fake.transport())
    assert len(ai_trial.results()) == 1
    assert db.query("SELECT * FROM assets") == []
    names = {t["name"] for t in db.query("SELECT name FROM sqlite_master WHERE type='table'")}
    assert not any(n.startswith("ai_spend") or n.startswith("ai_job") or n.startswith("ai_trial") for n in names)
    z = backup.make_backup(tmp_path / "bk")
    with zipfile.ZipFile(z) as zz:
        assert not any("trial" in n or "ledger" in n for n in zz.namelist())
    snap = sync.make_snapshot()
    with zipfile.ZipFile(io.BytesIO(snap)) as zz:
        assert not any("trial" in n or "ledger" in n for n in zz.namelist())
    for it in client.get("/api/today").json()["batch"]["items"]:
        assert "trial" not in json.dumps(it.get("post") or {})
    assert all("trial" not in json.dumps(p["composition"]) for p in posts.list_posts())


def test_trial_pictures_cannot_enter_a_real_post(client):
    comp = comp_for("skyline", background={"kind": "trial", "result_id": "x"})
    with pytest.raises(ValueError):
        posts.create({"composition": comp, "caption": "x"})
    p = posts.create({"composition": comp_for("skyline"), "caption": "A useful caption for buyers."})
    with pytest.raises(ValueError):
        posts.update(p["id"], {"composition": comp}, p["version"])
    # even if one slipped in another way, the renderer refuses it and the shared checks hold the post
    db.update("posts", "id", p["id"], {"composition": comp})
    res = posts.validate(p["id"])
    assert any(b["code"] == "trial_background" for b in res["blockers"])


def test_stale_results_never_replace_newer_work(fake, on):
    r = batch(fake, specs=[spec("post:42", "v1")])
    fake.finish(r["batch_id"])
    ai_jobs.resume(settings=db.get_settings(), transport=fake.transport())
    assert ai_trial.result_for("post:42", "v1")
    assert ai_trial.visual_for("post:42", "v2") is None        # the design changed: local design is used
    assert ai_trial.results("post:42")[0]["stale"] == 1
    assert ai_trial.result_for("post:42", "v1") is None        # and it stays stale


def test_delayed_or_missing_batch_falls_back_locally_without_spending(fake, on):
    r = batch(fake, specs=[spec("post:7", "v1")])
    before = (spend_rows(), len(fake.calls))
    assert ai_trial.visual_for("post:7", "v1") is None          # still running: no wait, no new request
    assert ai_trial.visual_for("post:missing", "v1") is None
    assert (spend_rows(), len(fake.calls)) == before
    fake.expire.add(r["items"][0])
    fake.finish(r["batch_id"], "expired")
    ai_jobs.resume(settings=db.get_settings(), transport=fake.transport())
    assert ai_trial.visual_for("post:7", "v1") is None and spend_rows()[0]["state"] == "released"
    assert len([c for c in fake.calls if c[0] == "POST"]) == 2  # the one upload and the one batch: no second paid request


def test_granddads_flow_is_unchanged_with_trial_work_in_progress(client, fake, on, tmp_path, monkeypatch):
    batch(fake)                                                 # an open trial job in the background
    monkeypatch.setattr(posts, "downloads_dir", lambda: tmp_path / "Downloads" / "Golden Era")
    today.prepare(make_ideas=six_ideas)
    for it in client.get("/api/today").json()["batch"]["items"]:
        assert client.post(f"/api/today/items/{it['id']}/open").status_code == 200
        client.post(f"/api/today/items/{it['id']}/decide", json={"decision": "keep", "seen_all": True})
    r = approve_shown(client)
    assert r.status_code == 200 and len(r.json()["batch"]["result"]["approved"]) == 4   # as without 1A
    ready = [p for p in posts.list_posts() if p["status"] == "ready"]
    assert len(ready) == 4
    for p in ready:
        assert client.get(f"/api/posts/{p['id']}/download").status_code == 200
        q = posts.get(p["id"])
        code = q["review"]["cta_code"]                                      # attribution kept: the reply word
        assert code and f"Message us “{code}”" in posts.final_caption(q, db.get_settings())
        assert "trial" not in json.dumps(posts.get(p["id"])["composition"])
    assert spend_rows()[0]["state"] == "submitted"              # untouched by Granddad's work


def test_synthetic_trial_render_is_branded_and_passes_the_shared_checks(fake, on):
    r = batch(fake)
    fake.finish(r["batch_id"])
    ai_jobs.resume(settings=db.get_settings(), transport=fake.transport())
    res = ai_trial.results()[0]
    comp = comp_for("skyline")
    out, images, info = ai_trial.render_trial(res["id"], comp, db.get_settings())
    assert out.is_relative_to(config.ai_trial_dir()) and out.exists()
    assert images[0].size == (1080, 1350)
    codes = {w["code"] for w in info["warnings"]}
    assert not codes & {"logo_placeholder", "footer_incomplete", "footer_too_long", "trial_background", "missing_background"}
    normal, _ = engine.render(comp, db.get_settings())
    assert band(images[0], 40).tobytes() == band(normal, 40).tobytes()   # the same 40 px contact footer
    p = {"composition": dict(comp, background={"kind": "trial"}), "caption": "Plan the costs before you buy.",
         "review": {}, "hashtags": ""}
    check = posts.validate_rendered(p, db.get_settings(), images, info)
    assert check["blockers"] == []
    assert not any(res["id"] in str(f) or res["item_id"] in str(f) for f in config.DATA_DIR.rglob("*"))


# ------------------------------------------------------------------ the command

def _cli(args, env):
    return subprocess.run([sys.executable, "scripts/openai_trial.py", *args], cwd=ROOT, env=env,
                          capture_output=True, text=True, timeout=120)


def test_command_line_mock_run_and_live_refusal():
    base = ROOT.parent / ".local" / "tmp" / f"pytest-1a-cli-{uuid.uuid4().hex[:8]}"
    env = dict(os.environ, GEP_DATA_DIR=str(base / "data"), GEP_SECRETS_DIR=str(base / "secrets"),
               GEP_AI_TRIAL_DIR=str(base / "ai"), HOME=str(base / "home"), GEP_HOST="127.0.0.1")
    env.pop("GEP_OPENAI_LIVE", None)
    env.pop("GEP_OPENAI_API_KEY", None)
    try:
        assert _cli(["enable"], env).returncode == 0
        live = _cli(["submit"], env)                              # no --mock: refused in code
        assert '"fallback": "local"' in live.stdout and "not authorised" in live.stdout
        for step in (["--mock", "standard"], ["--mock", "submit"], ["--mock", "edit"], ["--mock", "copy"],
                     ["--mock", "mock-finish"], ["--mock", "resume"], ["--mock", "render"], ["status"]):
            out = _cli(step, env)
            assert out.returncode == 0, (step, out.stdout, out.stderr)
        st = json.loads(out.stdout)
        assert st["pilot"] <= ai_budget.PILOT and st["reserved"] == 0 and st["unresolved"] == 0
        assert [r["state"] for r in st["recent"]].count("settled") == 4
        plan = json.loads(_cli(["plan"], env).stdout)
        assert plan["fits"]
        bad = dict(env, GEP_AI_TRIAL_DIR=str(ROOT.parent / ".local" / "not-tmp"))
        assert _cli(["--mock", "submit"], bad).returncode != 0
    finally:
        import shutil
        shutil.rmtree(base, ignore_errors=True)


# ================================================================== focused fixes (review pass)
import hashlib  # noqa: E402
import sqlite3  # noqa: E402


def _tree_hash(root: Path) -> dict:
    return {str(f.relative_to(root)): hashlib.sha256(f.read_bytes()).hexdigest()
            for f in sorted(root.rglob("*")) if f.is_file()}


def _sentinel_install(base: Path) -> tuple[dict, str]:
    """A synthetic installation OUTSIDE the permitted .local/tmp tree: spending off, a freeze and
    one unresolved liability in its ledger, and a key file."""
    env = dict(os.environ, GEP_DATA_DIR=str(base / "data"), GEP_SECRETS_DIR=str(base / "secrets"),
               GEP_AI_TRIAL_DIR=str(base / "ai"), HOME=str(base / "home"))
    code = ("from app import ai_budget, db\nfrom app.providers import secrets\n"
            "db.set_settings({'openai_enabled': False})\nsecrets.save_openai_key('sk-sentinel-not-real')\n"
            "with ai_budget.tx() as c:\n"
            "    sid = ai_budget.reserve(c, 'pilot', 'image', 200000, 'sentinel', 0, {'openai_enabled': True})\n"
            "    ai_budget.mark_unresolved(c, sid, 'sentinel')\n    ai_budget.freeze(c, 'sentinel')\n"
            "print(sid)\n")
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, check=True)
    for f in base.rglob("*-wal"):                                   # checkpointed, so hashes are stable
        pass
    subprocess.run([sys.executable, "-c", "import sqlite3,sys;c=sqlite3.connect(sys.argv[1]);"
                    "c.execute('PRAGMA wal_checkpoint(TRUNCATE)');c.close()", str(base / "ai" / "ledger.db")],
                   check=True)
    return env, out.stdout.strip()


def test_mock_commands_outside_the_test_tree_change_nothing():
    base = ROOT.parent / ".local" / f"sentinel-1a-{uuid.uuid4().hex[:8]}"       # inside .local, not .local/tmp
    link = ROOT.parent / ".local" / "tmp" / f"link-1a-{uuid.uuid4().hex[:8]}"
    try:
        env, sid = _sentinel_install(base)
        before = _tree_hash(base)
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(base / "ai")                                 # a symlink into the test tree is not enough
        tricky = dict(env, GEP_AI_TRIAL_DIR=str(link))
        for e in (env, tricky):
            for args in (["--mock", "enable"], ["--mock", "clear-freeze"], ["--mock", "reconcile", sid, "--unbilled"],
                         ["--mock", "set-key"], ["--mock", "remove-key"], ["--mock", "status"],
                         ["--mock", "submit"], ["--mock", "resume"]):
                r = _cli(args, e)
                assert r.returncode == 2 and "Refused" in r.stderr, (args, r.stdout, r.stderr)
        assert _cli(["reconcile", sid, "--actual-usd", "0.1", "--unbilled"], env).returncode == 2
        assert _tree_hash(base) == before                            # settings, freeze, liability and key untouched
    finally:
        import shutil
        link.unlink(missing_ok=True)
        shutil.rmtree(base, ignore_errors=True)


def test_mock_key_commands_are_refused_even_inside_the_test_tree():
    base = ROOT.parent / ".local" / "tmp" / f"pytest-1a-key-{uuid.uuid4().hex[:8]}"
    env = dict(os.environ, GEP_DATA_DIR=str(base / "data"), GEP_SECRETS_DIR=str(base / "secrets"),
               GEP_AI_TRIAL_DIR=str(base / "ai"), HOME=str(base / "home"))
    try:
        for cmd in ("set-key", "remove-key"):
            r = _cli(["--mock", cmd], env)
            assert r.returncode == 2 and "key commands" in r.stderr
        assert not (base / "secrets").exists()
    finally:
        import shutil
        shutil.rmtree(base, ignore_errors=True)


@pytest.mark.parametrize("usage", [
    {"input_tokens": -1_000_000, "output_tokens": 0},                          # the reviewer's case
    {"input_tokens": 900},                                                     # incomplete
    {"input_tokens": 900.5, "output_tokens": 700},                             # not a count
    {"input_tokens": True, "output_tokens": 700},
    {"input_tokens": 900, "output_tokens": 700, "total_tokens": 10},           # inconsistent
    {"input_tokens": 900, "output_tokens": 700, "output_tokens_details": {"reasoning_tokens": 701}},
])
def test_unreliable_text_usage_keeps_the_whole_reservation(fake, on, usage):
    fake.text_usage = usage
    fake.copy_output = {"id": "c", "audience": "a", "takeaway": "t", "headline": "h", "caption": "c",
                        "invitation": "i", "hashtags": [], "visual_brief": "v"}
    before = ai_budget.status()
    r = ai_copy.draft({"topic": "x"}, target="t", target_version="v", envelope="pilot", settings=db.get_settings(),
                      transport=fake.transport())
    row = spend_rows()[0]
    assert row["state"] == "unresolved" and row["actual"] is None
    st = ai_budget.status()
    assert st["pilot_available"] == before["pilot_available"] - row["reserved"] < ai_budget.PILOT
    assert st["available"] == ai_budget.CEILING - row["reserved"]
    assert r["job_id"]


def test_edit_with_missing_image_tokens_is_not_priced_as_zero(fake, on):
    fake.image_usage = {"input_tokens": 1560, "output_tokens": 4160, "input_tokens_details": {"text_tokens": 60}}
    r = batch(fake, "edit", [edit_spec()])
    fake.finish(r["batch_id"])
    ai_jobs.resume(settings=db.get_settings(), transport=fake.transport())
    row = spend_rows()[0]
    assert row["state"] == "unresolved" and row["actual"] is None     # was wrongly settled at 0.06255
    fake2 = openai_mock.FakeOpenAI()
    fake2.image_usage = {"input_tokens": 1560, "output_tokens": 4160,
                         "input_tokens_details": {"text_tokens": 60, "image_tokens": 1500}}
    r2 = batch(fake2, "edit", [edit_spec("trial:flyer2")])
    fake2.finish(r2["batch_id"])
    ai_jobs.resume(r2["job_id"], settings=db.get_settings(), transport=fake2.transport())
    assert spend_rows()[1]["state"] == "settled" and spend_rows()[1]["actual"] == 68_550
    usage0 = {"input_tokens": 1560, "output_tokens": 4160, "input_tokens_details": {"text_tokens": 60, "image_tokens": 0}}
    assert ai_budget.actual_image(MODEL, "batch", usage0, n_images=1) is None    # an edit with no image tokens
    assert ai_budget.actual_image(MODEL, "batch", dict(usage0, input_tokens=60), n_images=0) == 62_550 - 0


def test_ledger_itself_refuses_negative_amounts_but_keeps_zero(on):
    sid = reserve("pilot", "image", 100_000)
    with pytest.raises(BudgetRefused):
        with ai_budget.tx() as c:
            ai_budget.settle(c, sid, -1)
    c = ai_budget.connect()
    try:
        with pytest.raises(sqlite3.DatabaseError):
            c.execute("UPDATE ai_spend SET actual=-5 WHERE id=?", (sid,))
        with pytest.raises(sqlite3.DatabaseError):
            c.execute("INSERT INTO ai_spend(id, envelope, purpose, reserved, state, opened_month, created_at, updated_at) "
                      "VALUES ('x','pilot','image',-1,'reserved','2027-01','t','t')")
    finally:
        c.close()
    with ai_budget.tx() as c:
        ai_budget.settle(c, sid, 0)                                  # a legitimate zero cost
    assert spend_rows()[0]["actual"] == 0 and not ai_budget.status()["frozen"]


@pytest.mark.parametrize("status_code", [(408, "request_timeout"), (409, "conflict"), (429, "rate_limit_exceeded"),
                                         (425, "too_early")])
def test_uncertain_create_answers_stay_reserved_and_are_never_resubmitted(fake, on, status_code):
    fake.fail("POST /v1/batches", status_code)
    r = batch(fake)
    assert r["fallback"] == "local"
    assert spend_rows()[0]["state"] == "reserved"                    # was released after a 408
    assert not ai_budget.status()["frozen"]                           # a transient answer never freezes
    assert batch(fake)["code"] == "duplicate"                         # no second identical submission
    ai_jobs.resume(settings=db.get_settings(), transport=fake.transport())
    assert spend_rows()[0]["state"] == "unresolved"                   # not listed: kept in full for reconciling
    assert len([c for c in fake.calls if c[0] == "POST" and c[1].endswith("/v1/batches")]) == 1


@pytest.mark.parametrize("where", ["GET /v1/batches/", "GET /v1/files/"])
def test_spend_limit_on_retrieval_freezes_and_keeps_amounts(fake, on, where):
    r = batch(fake)
    fake.finish(r["batch_id"])
    fake.fail(where, (429, "project_spend_limit_exceeded"))
    ai_jobs.resume(settings=db.get_settings(), transport=fake.transport())
    assert spend_rows()[0]["state"] == "submitted" and ai_budget.status()["frozen"]
    assert batch(fake, specs=[spec("trial:other")])["code"] == "frozen"   # no further job
    ai_jobs.resume(settings=db.get_settings(), transport=fake.transport())   # read-only recovery still works
    assert spend_rows()[0]["state"] == "settled" and len(ai_trial.results()) == 1


def test_generic_rate_limit_on_retrieval_does_not_freeze(fake, on):
    r = batch(fake)
    fake.finish(r["batch_id"])
    fake.fail("GET /v1/batches/", (429, "rate_limit_exceeded"))
    ai_jobs.resume(settings=db.get_settings(), transport=fake.transport())
    assert not ai_budget.status()["frozen"] and spend_rows()[0]["state"] == "submitted"


def test_spend_limit_in_a_batch_error_record_freezes_without_losing_good_lines(fake, on):
    r = batch(fake, specs=[spec("trial:a"), spec("trial:b")])
    fake.line_errors[r["items"][1]] = "organization_spend_limit_exceeded"
    fake.finish(r["batch_id"])
    ai_jobs.resume(settings=db.get_settings(), transport=fake.transport())
    states = {x["id"]: x["state"] for x in spend_rows()}
    items = {i["id"]: i for i in ai_jobs._job(r["job_id"])["items"]}
    assert states[items[r["items"][0]]["spend_id"]] == "settled"       # the good line is kept and usable
    assert states[items[r["items"][1]]["spend_id"]] == "unresolved"    # amount preserved
    assert len(ai_trial.results()) == 1 and ai_budget.status()["frozen"]
    assert batch(fake, specs=[spec("trial:c")])["code"] == "frozen"


@pytest.mark.parametrize("stop_how", ["disable", "freeze"])
def test_stop_during_upload_prevents_batch_creation(fake, on, monkeypatch, stop_how):
    def at_checkpoint(name):
        if name == "before_create":
            if stop_how == "disable":
                db.set_settings({"openai_enabled": False})
            else:
                with ai_budget.tx() as c:
                    ai_budget.freeze(c, "family stop")
    monkeypatch.setattr(ai_jobs, "_checkpoint", at_checkpoint)
    r = batch(fake)
    assert r["code"] == "stopped"
    assert not [c for c in fake.calls if c[0] == "POST" and c[1].endswith("/v1/batches")]
    assert spend_rows()[0]["state"] == "released"                    # never dispatched: safely released


def test_stop_before_a_standard_request_prevents_sending(fake, on, monkeypatch):
    monkeypatch.setattr(ai_jobs, "_checkpoint",
                        lambda n: db.set_settings({"openai_enabled": False}) if n == "after_reserve" else None)
    r = ai_jobs.submit_standard("generate", spec(), envelope="pilot", settings=db.get_settings(), transport=fake.transport())
    assert r["code"] == "stopped" and openai_calls(fake, "/images/") == []
    assert spend_rows()[0]["state"] == "released"


def test_resume_during_an_active_submission_never_causes_a_send_after_lost(fake, on, monkeypatch):
    def at_checkpoint(name):
        if name == "before_create":
            ai_jobs.resume(settings=db.get_settings(), transport=fake.transport())    # another session checks now
    monkeypatch.setattr(ai_jobs, "_checkpoint", at_checkpoint)
    r = batch(fake)
    assert r["code"] == "stopped"                                     # the submitter sees "lost" and does not send
    assert not [c for c in fake.calls if c[0] == "POST" and c[1].endswith("/v1/batches")]
    assert spend_rows()[0]["state"] == "released"


@pytest.mark.parametrize("family_reconciled", [False, True])
def test_job_marked_lost_is_recovered_once_when_its_id_is_confirmed(fake, on, monkeypatch, family_reconciled):
    """The race the reviewer found: resume marks the job lost just before the submitter sends."""
    def at_checkpoint(name):
        if name == "before_create":
            ai_jobs.resume(settings=db.get_settings(), transport=fake.transport())
            if family_reconciled:
                sid = spend_rows()[0]["id"]
                ai_budget.reconcile_manually(sid, 70_000, note="from the usage page")
    monkeypatch.setattr(ai_jobs, "_checkpoint", at_checkpoint)
    monkeypatch.setattr(ai_jobs, "_dispatch_allowed", lambda job_id: None)   # the check passed a moment earlier
    r = batch(fake)
    assert r["ok"]
    fake.finish(r["batch_id"])
    ai_jobs.resume(settings=db.get_settings(), transport=fake.transport())
    ai_jobs.resume(settings=db.get_settings(), transport=fake.transport())
    assert len(ai_trial.results()) == 1                              # was "done" with zero imports
    assert ai_jobs._job(r["job_id"])["status"] == "done"
    row = spend_rows()[0]
    if family_reconciled:
        assert row["state"] == "settled" and row["actual"] == 70_000 and len(events("settle")) == 1
    else:
        assert row["state"] == "settled" and row["actual"] == 62_550 and len(events("settle")) == 1
    assert len([c for c in fake.calls if c[0] == "POST" and c[1].endswith("/v1/batches")]) == 1


def test_repeated_spec_in_one_batch_is_a_normal_duplicate_refusal(fake, on):
    r = batch(fake, specs=[spec("trial:same"), spec("trial:same")])
    assert r["fallback"] == "local" and r["code"] == "duplicate"
    assert spend_rows() == [] and ai_jobs.jobs() == [] and fake.calls == []      # rolled back atomically


@pytest.mark.parametrize("code", ["project_spend_limit_exceeded", "rate_limit_exceeded"])
def test_http_error_in_batch_error_file_preserves_good_lines_and_freezes_only_on_spend(fake, on, code):
    r = batch(fake, specs=[spec("trial:good"), spec("trial:failed")])
    good, failed = r["items"]
    fake.drop.add(failed)
    fake.finish(r["batch_id"])
    fake.batches[r["batch_id"]]["error_file_id"] = "file-http-error"
    fake.files["file-http-error"] = openai_api.jsonl([{
        "custom_id": failed, "error": None,
        "response": {"status_code": 429, "body": {"error": {"code": code}}},
    }])
    for _ in range(2):
        ai_jobs.resume(settings=on, transport=fake.transport())
    assert ai_jobs.item_cost_state(good)["state"] == "settled"
    assert ai_jobs.item_cost_state(failed)["state"] == "unresolved"
    assert len(events("settle")) == len(ai_trial.results()) == 1
    limited = code == "project_spend_limit_exceeded"
    assert bool(ai_budget.status()["frozen"]) == limited
    n = len(fake.calls)
    other = batch(fake, specs=[spec("trial:next")])
    if limited:
        assert other["code"] == "frozen" and len(fake.calls) == n
    else:
        assert other["ok"]


def test_cancel_spend_limit_freezes_and_keeps_original_reservation(fake, on):
    r = batch(fake)
    fake.fail("POST /v1/batches/", (429, "api_key_spend_limit_exceeded"))
    ai_jobs.cancel(r["job_id"], settings=on, transport=fake.transport())
    assert ai_budget.status()["frozen"]
    assert ai_jobs.item_cost_state(r["items"][0])["state"] == "submitted"
    assert batch(fake, specs=[spec("trial:next")])["code"] == "frozen"
    fake.finish(r["batch_id"])
    ai_jobs.resume(settings=on, transport=fake.transport())
    assert len(events("settle")) == len(ai_trial.results()) == 1
