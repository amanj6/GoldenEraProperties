"""Milestone 1A: OpenAI image jobs (Batch and standard) with persistent recovery.

Lifecycle of every item (one picture or one draft):
  reserve (with every budget limit, atomically) -> submitting -> submitted (batch id recorded)
  -> settled from the billed usage -> picture saved in trial storage (imported) or unusable.
Money and pictures are handled separately: a completed line is settled from its usage *before*
the picture is decoded or saved, so a billed but corrupt picture is still counted, and a restart
between settling and saving finishes the import later without settling again.

Rules:
* One item per logical request: request_key = target + visual version + source asset id and
  sha256 + prompt + model + settings + endpoint + mode. Including the mode allows exactly one
  deliberate standard/Batch pair on the same brief. Any other repeat is refused, also after a
  successful import, until a previous attempt is released as confirmed unbilled.
* Released only when confirmed unbilled: refused at creation, Batch "failed" validation, or a
  line reported batch_expired / batch_cancelled. Everything else that could have run is settled
  or kept unresolved (counted in full, in every month) until reconciled.
* A refusal while retrieving a batch or file proves nothing about billing: nothing changes.
* A lost batch id is looked up read-only by metadata.local_job; if it cannot be found the items
  become unresolved. Nothing is ever resubmitted or retried automatically.
* Resume, cancel and reconcile need no budget, so they work while spending is disabled or frozen.
* Every failure to start paid work returns {"fallback": "local"}: the app keeps its approved photo
  or local design and Granddad never waits.
* Live (Stage B1, never enabled in delivered code): only an exact request on the reviewed pilot
  list (openai_api.PILOT_MANIFEST) may be reserved, one request per pilot batch and one open pilot
  request at a time, checked inside the ledger transaction. Every live condition is checked again
  before the upload, the batch creation and a standard request. A dispatch attempt is recorded
  before sending; an attempted request never gets another paid attempt (even after a release,
  expiry or cancellation), while a proven pre-send stop leaves it eligible.
* Artwork (2C): its window holds a mark while it can still send, so recovery cannot write it off meanwhile, and every
  condition is asked once more after the attempt was recorded (the laptop may have slept there).
"""
from __future__ import annotations

import base64
import contextvars
import hashlib
import json
import uuid
from datetime import datetime

from . import ai_budget, ai_trial, config, db
from .ai_budget import BudgetRefused, NoSafeBound
from .providers import openai_api
from .providers.openai_api import ApiError, LiveRefused

GEN = "/v1/images/generations"
EDIT = "/v1/images/edits"
BATCH_IMAGE_MODEL = "gpt-image-2.5-flare-2026-09-08"
SIZE = "1024x1280"
ALLOWED_IMAGE_FIELDS = {"model", "prompt", "size", "quality", "n", "images"}   # nothing else is ever sent
TERMINAL_BATCH = ("completed", "expired", "cancelled", "failed")
ITEM_DONE = ("imported", "unusable", "released", "unresolved", "lost")


PRIVATE = ("count", "read", "clean")      # a flyer: the ledger keeps a record of fingerprints, never the request (flyer_openai.py)
WAIT_SECONDS = 15 * 60           # longer than the longest wait for an answer


class Duplicate(Exception):
    pass


def _checkpoint(name: str) -> None:
    """Tests replace this to simulate the laptop stopping at a given point."""


def _code(e: Exception) -> str:
    return getattr(e, "code", None) or {"NoSafeBound": "no_bound", "Duplicate": "duplicate",
                                        "LiveRefused": "live_refused"}.get(type(e).__name__, "refused")


def _fallback(code: str, reason: str) -> dict:
    return {"ok": False, "fallback": "local", "code": code, "reason": reason}


def image_body(kind: str, model: str, prompt: str, quality: str, source_png: bytes | None = None) -> dict:
    """Payload per endpoint and model, with only supported fields (no complexity, input_fidelity,
    background or format options), one picture, the portrait size and an explicit quality."""
    body = {"model": model, "prompt": prompt, "size": SIZE, "quality": quality, "n": 1}
    if kind == "edit":
        if not source_png:
            raise NoSafeBound("An edit needs its synthetic source picture.")
        # Edit input as a data URL: an assumption to confirm in the official docs before any live use.
        body["images"] = [{"image_url": "data:image/png;base64," + base64.b64encode(source_png).decode()}]
    assert set(body) <= ALLOWED_IMAGE_FIELDS
    return body


def payload_digest(body: dict) -> str:
    """The exact request body, picture bytes included (an edit's data URL carries them)."""
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def attempt_key(mode: str, endpoint: str, body: dict) -> str:
    """The approved operation itself (mode, endpoint and exact payload), whatever local target,
    version or source labels it carries: one paid attempt per approved operation, ever. The
    deliberate Batch/standard pair differs by mode, so each keeps its own attempt."""
    return hashlib.sha256(f"{mode}|{endpoint}|{payload_digest(body)}".encode()).hexdigest()


def record_key(mode: str, endpoint: str, rec: dict) -> str:
    """attempt_key from the ledger's record, so it still works after the private request file is deleted."""
    return hashlib.sha256(f"{mode}|{endpoint}|{rec['payload_sha256']}".encode()).hexdigest()


def _stored_key(mode: str, endpoint: str, stored: dict) -> str:
    return record_key(mode, endpoint, stored) if stored.get("private") else attempt_key(mode, endpoint, stored)


def _outgoing(stored: dict) -> dict:
    """What would really be sent. A private request is reloaded and must match its record exactly."""
    if not stored.get("private"):
        return stored
    from . import flyer_openai
    return flyer_openai.load(stored)


def _guard(c, stored: dict, job_id: str | None = None) -> None:
    if stored.get("private"):
        from . import flyer_openai
        flyer_openai.guard(c, stored, job_id)


def attempted_key(c, key: str) -> bool:
    return bool(c.execute("SELECT 1 FROM ai_events WHERE kind='dispatch_attempt' AND detail=?", (key,)).fetchone())


def _png_of(body: dict) -> bytes | None:
    try:
        url = (body.get("images") or [{}])[0].get("image_url") or ""
        return base64.b64decode(url.split(",", 1)[1]) if url.startswith("data:image/png;base64,") else None
    except (ValueError, IndexError, AttributeError):
        return None


def _approved_item(kind: str, mode: str, endpoint: str, model: str, purpose: str, envelope: str, body: dict,
                   amount: int, target=None, version=None) -> dict:
    """The one reviewed approval that covers exactly this outgoing request, or a refusal."""
    m = openai_api.PILOT_MANIFEST
    if not openai_api.LIVE_AUTHORISED or not isinstance(m, dict) or not m.get("items"):
        raise LiveRefused("There is no approved pilot request, so nothing may be sent.")
    if envelope != "pilot":
        raise BudgetRefused("pilot_only", "Live work uses only the pilot allowance.")
    if (kind in ("recipe", "clean") or _creative(target)) and ai_budget.CREATIVE_APPROVED is not True:
        raise BudgetRefused("provisional", CREATIVE_LOCK)
    if kind in ("count", "read") and ai_budget.READING_APPROVED is not True:
        raise BudgetRefused("provisional", PROVISIONAL)
    return covering_item(m["items"], kind, mode, endpoint, model, purpose, envelope, body, amount, target, version)


CREATIVE_LOCK = "Creative requests are not approved, so nothing may be sent."
PROVISIONAL = "The amounts for reading a flyer are provisional and not approved, so nothing may be sent."


def covering_item(items: list, kind: str, mode: str, endpoint: str, model: str, purpose: str, envelope: str, body: dict, amount: int,
                  target=None, version=None) -> dict:
    """The one approval on this list for exactly this request and amount, or a refusal. Grants nothing by itself. An artwork's
    approval also names the artwork, so the same words cannot go out as something else."""
    digest = payload_digest(body)
    item = next((i for i in items if isinstance(i, dict) and i.get("payload_sha256") == digest
                 and i.get("mode") == mode and i.get("endpoint") == endpoint), None)
    if item is None:
        raise BudgetRefused("not_approved", "This exact request is not on the approved pilot list.")
    expect = {"envelope": envelope, "purpose": purpose, "kind": kind, "model": model}
    if _creative(target) or item.get("target") is not None:
        expect |= {"target": target, "target_version": version}
    if any(item.get(k) != v for k, v in expect.items()) or item.get("count") != 1 \
            or int(body.get("n") or 1) != 1:
        raise BudgetRefused("not_approved", "The request does not match its approval.")
    png = _png_of(body)
    if kind == "edit" and (not png or hashlib.sha256(png).hexdigest() != item.get("source_sha256")):
        raise BudgetRefused("not_approved", "The source picture is not the approved one.")
    cap = item.get("max_micro")
    if not isinstance(cap, int) or isinstance(cap, bool) or not isinstance(amount, int) or amount > cap:
        raise BudgetRefused("above_approved", "The required reservation is above the approved maximum.")
    return item


def _attempted(c, mode: str, endpoint: str, body: dict) -> bool:
    return attempted_key(c, attempt_key(mode, endpoint, body))


def _pilot_check(c, kind: str, mode: str, endpoint: str, model: str, prepared: list[dict], envelope: str,
                 purpose: str) -> None:
    """Live only, inside the ledger transaction and before anything is reserved: the request must be
    exactly one item of the reviewed pilot list, on this trusted ledger, with nothing else open."""
    m = openai_api.PILOT_MANIFEST
    if not openai_api.LIVE_AUTHORISED or not isinstance(m, dict) or not m.get("items"):
        raise LiveRefused("There is no approved pilot request, so nothing may be sent.")
    if ai_budget.verify_live(c) != m.get("identity"):
        raise LiveRefused("The pilot approval belongs to another ledger or installation, so nothing may be sent.")
    if envelope != "pilot":
        raise BudgetRefused("pilot_only", "Live work uses only the pilot allowance.")
    if len(prepared) != 1:
        raise BudgetRefused("one_request", "A pilot batch carries exactly one approved request.")
    p = prepared[0]
    if str(p["spec"]["target"]).startswith("creative") and ai_budget.CREATIVE_APPROVED is not True:
        raise BudgetRefused("provisional", CREATIVE_LOCK)
    png = (p["spec"].get("source") or {}).get("png")
    if kind == "edit" and png and png != _png_of(p["body"]):
        raise BudgetRefused("not_approved", "The source picture is not the approved one.")
    _approved_item(kind, mode, endpoint, model, purpose, envelope, p["body"], p["authorised"], p["spec"]["target"], p["spec"]["target_version"])
    if c.execute("SELECT 1 FROM ai_spend WHERE envelope='pilot' AND state IN ('reserved','submitted','unresolved')"
                 ).fetchone():
        raise BudgetRefused("pilot_busy", "Another pilot request is still open; reconcile it first.")
    ways = ("batch", "standard") if _creative(p["spec"]["target"]) else (mode,)      # one picture, whichever way and version number
    if any(_attempted(c, m, endpoint, p["body"]) for m in ways):
        raise BudgetRefused("already_attempted", "This approved request was already sent once; it never gets "
                                                 "another paid attempt.")


def request_key(kind: str, mode: str, endpoint: str, body: dict, spec: dict) -> str:
    src = spec.get("source") or {}
    ident = {"kind": kind, "mode": mode, "endpoint": endpoint, "target": spec["target"],
             "target_version": spec["target_version"], "source_id": src.get("id"),
             "source_sha256": src.get("sha256"),
             "body": {k: v for k, v in body.items() if k not in ("images",)}}
    return hashlib.sha256(json.dumps(ident, sort_keys=True).encode()).hexdigest()


def _endpoint(kind: str) -> str:
    if kind not in ("generate", "edit"):
        raise NoSafeBound(f"Unknown image job kind {kind}.")
    return GEN if kind == "generate" else EDIT


def _prepare(kind: str, mode: str, specs: list[dict], model: str, quality: str):
    endpoint = _endpoint(kind)
    prepared = []
    for spec in specs:
        body = image_body(kind, model, spec["prompt"], quality, (spec.get("source") or {}).get("png"))
        n_img = len(body.get("images") or [])
        prepared.append({"spec": spec, "body": body, "key": request_key(kind, mode, endpoint, body, spec),
                         "authorised": ai_budget.authorise_image(model, mode, endpoint, body, n_img),
                         "estimate": ai_budget.estimate_image(model, mode, endpoint, body, n_img)})
    return endpoint, prepared


def _creative(target) -> bool:
    """Artwork, suggestions and cleaned areas (2C): their answers are private files too."""
    return str(target).startswith("creative")


def _not_ready(job_id: str, target) -> str | None:
    """Before anything of a creative request is sent: could its answer be kept private here?"""
    if not _creative(target):
        return None
    from . import flyer_openai
    try:
        flyer_openai.ready_for_answer(job_id)
    except BudgetRefused as e:
        return e.message
    except OSError:
        return "The answer could not be saved on this laptop."
    return None


def live_origin(spend_id: str) -> bool:
    """Was this creative request made as a live one, in a live ledger? (ai_trial.origin decides later, with every check.)"""
    c = ai_budget.read()
    try:
        how = [r[0] for r in c.execute("SELECT detail FROM ai_events WHERE kind='creative_origin' AND spend_id=?", (spend_id,))]
        return how == ["live"] and ai_budget._identity_of(c)["kind"] == "live"
    finally:
        c.close()


def _open_job(c, kind: str, mode: str, endpoint: str, model: str, prepared: list[dict], envelope: str,
              purpose: str, settings: dict, label: str, live: bool = False) -> tuple[str, list[dict]]:
    """Inside one ledger transaction: refuse duplicates, reserve every item, record the job."""
    if live:
        _pilot_check(c, kind, mode, endpoint, model, prepared, envelope, purpose)
    if len({p["key"] for p in prepared}) != len(prepared):
        raise Duplicate("The same request appears twice in this batch; it is not paid for twice.")
    for p in prepared:
        if c.execute("SELECT 1 FROM ai_job_items WHERE request_key=? AND status != 'released'", (p["key"],)).fetchone():
            raise Duplicate("This exact request was already made (or is still open); it is not paid for twice.")
        t = p["spec"]["target"], p["spec"]["target_version"]
        if _creative(t[0]) and c.execute("SELECT 1 FROM ai_job_items WHERE target=? AND target_version=? AND status != 'released'", t).fetchone():
            raise Duplicate("This was already asked for once, in this or another way; it is not paid for twice.")
        _guard(c, p.get("record") or {})
    job_id = uuid.uuid4().hex
    ts = ai_budget._iso()
    c.execute("INSERT INTO ai_jobs(id, kind, mode, endpoint, model, status, created_at, updated_at) "
              "VALUES (?,?,?,?,?,?,?,?)", (job_id, kind, mode, endpoint, model, "submitting", ts, ts))
    items = []
    for p in prepared:
        sid = ai_budget.reserve(c, envelope, purpose, p["authorised"], f"{kind}/{mode} {label}".strip(),
                                p["estimate"], settings)
        iid = uuid.uuid4().hex
        c.execute("INSERT INTO ai_job_items(id, job_id, custom_id, request_key, spend_id, target, target_version, "
                  "status, body, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                  (iid, job_id, iid, p["key"], sid, p["spec"]["target"], p["spec"]["target_version"], "reserved",
                   json.dumps(p.get("record") or p["body"], sort_keys=True), ts, ts))
        items.append({"id": iid, "custom_id": iid, "spend_id": sid, "body": p["body"]})
        if _creative(p["spec"]["target"]):                      # genuine or stand-in: settled here, with the request itself
            ai_budget.event(c, "creative_origin", sid, "live" if live else "stand-in")
            ai_budget.event(c, "creative_folder", sid, config.data_folder_mark())           # and where it will be accepted
    return job_id, items


def _set_job(c, job_id: str, **fields) -> None:
    fields["updated_at"] = ai_budget._iso()
    c.execute(f"UPDATE ai_jobs SET {', '.join(k + '=?' for k in fields)} WHERE id=?", [*fields.values(), job_id])


def _set_item(c, item_id: str, status: str, note: str = "") -> None:
    c.execute("UPDATE ai_job_items SET status=?, note=TRIM(note || ' ' || ?), updated_at=? WHERE id=?",
              (status, note, ai_budget._iso(), item_id))


def _release_job(job_id: str, reason: str, freeze: bool = False) -> None:
    with ai_budget.tx() as c:
        for it in c.execute("SELECT i.id, i.spend_id, s.state FROM ai_job_items i JOIN ai_spend s ON s.id=i.spend_id WHERE i.job_id=?", (job_id,)).fetchall():
            if it["state"] in ("settled", "released"):               # already closed, perhaps by a person: left as it is
                continue
            ai_budget.release(c, it["spend_id"], reason)
            _set_item(c, it["id"], "released", reason)
        _set_job(c, job_id, status="refused", note=reason)
        if freeze:
            ai_budget.freeze(c, f"OpenAI refused for spending reasons: {reason}")


def _unresolve_job(job_id: str, reason: str, status: str = "unknown", item_status: str = "unresolved") -> None:
    with ai_budget.tx() as c:
        if status == "lost" and c.execute("SELECT batch_id FROM ai_jobs WHERE id=?", (job_id,)).fetchone()[0]:
            return                       # the submitter saved a confirmed batch id meanwhile: not lost
        for it in c.execute("SELECT id, spend_id, status FROM ai_job_items WHERE job_id=?", (job_id,)).fetchall():
            if it["status"] in ("reserved", "submitted"):
                ai_budget.mark_unresolved(c, it["spend_id"], reason)
                _set_item(c, it["id"], item_status, reason)
        _set_job(c, job_id, status=status, note=reason)


_TX = contextvars.ContextVar("ai_jobs_dispatch_tx", default=None)   # the attempt's own transaction


def _live_recheck(client, job_id: str | None = None, c=None, mine: bool = False) -> str | None:
    """Every live condition again (switches, key, trusted ledger) and the exact approval of each
    outgoing request (payload, endpoint, mode, kind, category, source and cap), plus any earlier
    attempt of the same operation (unless ``mine``: this window has just recorded it). Mocks skip it."""
    if client is None or client.mock:
        return None
    ok, why = openai_api.live_gate(db.get_settings(), "dispatch", c)
    if not ok:
        return f"a live condition changed before sending: {why}"
    if job_id is None:
        return None
    own = c is None
    c = c or ai_budget.read()
    try:
        job = c.execute("SELECT kind, mode, endpoint, model FROM ai_jobs WHERE id=?", (job_id,)).fetchone()
        rows = c.execute("SELECT i.body, i.target, i.target_version, s.purpose, s.envelope, s.reserved FROM ai_job_items i "
                         "JOIN ai_spend s ON s.id = i.spend_id WHERE i.job_id=?", (job_id,)).fetchall()
        if not job or len(rows) != 1:
            return "the request is not a single approved pilot request"
        for r in rows:
            try:
                body = _outgoing(json.loads(r["body"]))
                _approved_item(job["kind"], job["mode"], job["endpoint"], job["model"], r["purpose"], r["envelope"],
                               body, r["reserved"], r["target"], r["target_version"])
            except (BudgetRefused, LiveRefused) as e:
                return f"the approval no longer covers this request: {getattr(e, 'message', str(e))}"
            if not mine and _attempted(c, job["mode"], job["endpoint"], body):
                return "this approved request was already attempted"
    finally:
        if own:
            c.close()
    return None


def _dispatch_allowed(job_id: str) -> str | None:
    """Checked immediately before anything billable is sent: the current spend switch, the freeze,
    that no one has meanwhile treated this job as lost, and that every reservation is still only
    reserved. Inside the attempt's transaction it reads through that same connection."""
    settings = db.get_settings()
    if not settings.get("openai_enabled"):
        return "new OpenAI spending was switched off before sending"
    c = _TX.get()
    own = c is None
    c = c or ai_budget.read()
    try:
        f = ai_budget.frozen(c)
        st = c.execute("SELECT status FROM ai_jobs WHERE id=?", (job_id,)).fetchone()[0]
        moved = c.execute("SELECT 1 FROM ai_job_items i JOIN ai_spend s ON s.id = i.spend_id WHERE i.job_id=? "
                          "AND (i.status != 'reserved' OR s.state != 'reserved')", (job_id,)).fetchone()
    finally:
        if own:
            c.close()
    if f:
        return f"spending was frozen before sending: {f.get('reason')}"
    if st != "submitting":
        return f"the job was marked {st} before sending"
    if moved:
        return "a reservation changed before sending"
    return None


def _begin_dispatch(job_id: str, client) -> str | None:
    """The last checks before the billable send, all inside the one BEGIN IMMEDIATE transaction that
    then records the attempt (switches read as late as possible, freeze, job and reservation state,
    trusted ledger, exact approval, earlier attempts). Network I/O happens only after it commits;
    from then on the request counts as attempted, whatever happens next."""
    with ai_budget.tx() as c:
        token = _TX.set(c)
        try:
            stop = _dispatch_allowed(job_id) or _live_recheck(client, job_id, c)
        finally:
            _TX.reset(token)
        if stop:
            return stop
        job = c.execute("SELECT mode, endpoint FROM ai_jobs WHERE id=?", (job_id,)).fetchone()
        items = [json.loads(it[0]) for it in c.execute("SELECT body FROM ai_job_items WHERE job_id=?", (job_id,)).fetchall()]
        try:
            for stored in items:
                _outgoing(stored)
                _guard(c, stored, job_id)
        except BudgetRefused as e:
            return e.message
        for stored in items:
            ai_budget.event(c, "dispatch_attempt", None, _stored_key(job["mode"], job["endpoint"], stored))
            if stored.get("private") == "read":
                ai_budget.event(c, "flyer_read_attempt", None, stored["original_sha256"])      # one reading per original, ever
        for it in c.execute("SELECT target, spend_id FROM ai_job_items WHERE job_id=?", (job_id,)).fetchall():
            if _creative(it["target"]):
                ai_budget.event(c, "creative_attempt", it["spend_id"])          # when: a batch is not closed at zero within a day
        _set_job(c, job_id)                                       # the waiting time after a crash counts from here
    return None


def _slept(job_id: str, client, target) -> str | None:
    """Artwork only: once more, directly before the send. The laptop may have slept since the attempt was recorded, and a
    permission may be gone. This window knows that it has not sent, so it can stop; the attempt stays recorded."""
    return (_dispatch_allowed(job_id) or _live_recheck(client, job_id, mine=True)) if _creative(target) else None


def _unforeseen(err: Exception) -> ApiError:
    """A fault of the connection library or a broken encoding, in fixed words. It may have come after sending."""
    return err if isinstance(err, ApiError) else ApiError("unexpected", "The connection to OpenAI failed in an unexpected way.", ambiguous=True)


def _freeze_for(e: Exception, where: str) -> None:
    if getattr(e, "freeze", False):
        with ai_budget.tx() as c:
            ai_budget.freeze(c, f"OpenAI reported a spend limit during {where} ({e.code}); amounts kept")


# ---------------------------------------------------------------- Batch

def submit_batch(kind: str, specs: list[dict], *, envelope: str, settings: dict, transport=None,
                 model: str = BATCH_IMAGE_MODEL, quality: str = "medium", label: str = "") -> dict:
    """Reserve and submit one Batch of generations or of edits (never mixed)."""
    from . import flyer_openai
    with flyer_openai.Sending() as sending:                       # held for artwork only, as long as this window can still send
        return _send_batch(sending, kind, specs, envelope, settings, transport, model, quality, label)


def _hold(sending, job_id: str, target) -> str | None:
    """Artwork: could its answer be kept private here, and from now on nobody may write this request off."""
    stop = _not_ready(job_id, target)
    if stop or not _creative(target):
        return stop
    try:
        sending.hold(job_id)
    except (BudgetRefused, OSError):
        return "The request could not be marked as running on this laptop."
    return None


def _send_batch(sending, kind: str, specs: list[dict], envelope: str, settings: dict, transport, model: str, quality: str, label: str) -> dict:
    try:
        client = openai_api.Client(settings, transport)          # refused before anything is reserved
        endpoint, prepared = _prepare(kind, "batch", specs, model, quality)
        with ai_budget.tx() as c:
            job_id, items = _open_job(c, kind, "batch", endpoint, model, prepared, envelope, "image", settings, label,
                                      live=not client.mock)
    except (LiveRefused, NoSafeBound, BudgetRefused, Duplicate) as e:
        return _fallback(_code(e), getattr(e, "message", str(e)))
    _checkpoint("after_reserve")
    target = next((s["target"] for s in specs if _creative(s["target"])), specs[0]["target"])
    stop = _hold(sending, job_id, target) or _dispatch_allowed(job_id) or _live_recheck(client, job_id)
    if stop:                                                      # before the upload: nothing was sent
        _release_job(job_id, stop + "; nothing was sent")
        return _fallback("stopped", stop) | {"job_id": job_id}
    lines = [{"custom_id": it["custom_id"], "method": "POST", "url": endpoint, "body": it["body"]} for it in items]
    try:
        f = client.upload_batch_file(openai_api.jsonl(lines))
        f["id"]
    except Exception as err:         # no batch exists, so nothing can have run
        e = _unforeseen(err)
        _release_job(job_id, f"input upload failed ({e.code}); nothing ran", freeze=e.freeze)
        return _fallback(e.code, e.message) | {"job_id": job_id}
    with ai_budget.tx() as c:
        _set_job(c, job_id, input_file_id=f["id"])
    _checkpoint("before_create")
    stop = _begin_dispatch(job_id, client)
    if not stop:
        _checkpoint("after_attempt")
        stop = _slept(job_id, client, target)
    if stop:                                                      # never dispatched: safe to release
        _release_job(job_id, stop + "; nothing was sent")
        return _fallback("stopped", stop) | {"job_id": job_id}
    try:
        b = client.create_batch(f["id"], endpoint, {"local_job": job_id})
        b["id"]
    except Exception as err:
        e = _unforeseen(err)
        if e.refused:
            _release_job(job_id, f"batch creation refused ({e.code}); nothing ran", freeze=e.freeze)
            return _fallback(e.code, e.message) | {"job_id": job_id}
        with ai_budget.tx() as c:                                 # may exist: found later by metadata
            _set_job(c, job_id, note=f"creation answer lost ({e.code}); resume will look it up")
        return _fallback(e.code, "The batch may have started; it is kept reserved and checked on resume.") | {"job_id": job_id}
    with ai_budget.tx() as c:
        _mark_submitted(c, job_id, b["id"])
    return {"ok": True, "job_id": job_id, "batch_id": b["id"], "items": [i["id"] for i in items]}


def _mark_submitted(c, job_id: str, batch_id: str) -> None:
    """Records a confirmed batch id. Items of a job that was meanwhile treated as lost are revived
    (their unresolved amount becomes submitted again, counted once); an amount the family has
    already reconciled by hand is left exactly as reconciled."""
    _set_job(c, job_id, status="submitted", batch_id=batch_id)
    for it in c.execute("SELECT id, spend_id, status FROM ai_job_items WHERE job_id=? AND status IN ('reserved','lost')",
                        (job_id,)).fetchall():
        if it["status"] == "reserved":
            ai_budget.mark_submitted(c, it["spend_id"])
        else:
            ai_budget.revive(c, it["spend_id"], f"batch id {batch_id} confirmed")
        _set_item(c, it["id"], "submitted", "revived" if it["status"] == "lost" else "")


def _job(job_id: str) -> dict:
    c = ai_budget.read()
    try:
        j = c.execute("SELECT * FROM ai_jobs WHERE id=?", (job_id,)).fetchone()
        if not j:
            raise KeyError(job_id)
        out = dict(j)
        out["items"] = [dict(r) for r in c.execute("SELECT * FROM ai_job_items WHERE job_id=? ORDER BY rowid", (job_id,))]
        return out
    finally:
        c.close()


def jobs(open_only: bool = False) -> list[dict]:
    c = ai_budget.read()
    try:
        sql = "SELECT id FROM ai_jobs" + (" WHERE status NOT IN ('done','refused')" if open_only else "") + \
              " ORDER BY created_at"
        ids = [r[0] for r in c.execute(sql)]
    finally:
        c.close()
    return [_job(i) for i in ids]


def _saved_file(job_id: str, name: str, client, file_id: str | None, private: bool = False) -> bytes | None:
    """The output or error file, kept in trial storage after the first download, so an import
    after a restart reads the local copy (no second download, no second charge)."""
    if not file_id:
        return None
    p = ai_trial.jobs_dir() / job_id / name
    if private:                      # BudgetRefused when it is not certainly private; the batch then stays open
        from . import flyer_openai
        data = flyer_openai.private_read(p)
        if data is None:
            data = client.file_content(file_id)
            flyer_openai.private_write(p, data)
        return data
    if p.exists():
        return p.read_bytes()
    data = client.file_content(file_id)
    ai_trial.atomic_write(p, data)
    return data


def _lines(data: bytes | None) -> dict[str, dict]:
    out = {}
    for ln in (data or b"").decode("utf-8", "replace").splitlines():
        try:
            j = json.loads(ln)
        except ValueError:
            continue
        if isinstance(j, dict) and j.get("custom_id"):
            out[j["custom_id"]] = j
    return out


def _settle_line(job: dict, item: dict, body: dict) -> None:
    """Money first, independently of the picture."""
    if job["endpoint"] == "/v1/responses":
        cost = ai_budget.actual_text(job["model"], job["mode"], body.get("usage"))
    else:
        n_images = len(json.loads(item["body"]).get("images") or []) if item.get("body") else 0
        cost = ai_budget.actual_image(job["model"], job["mode"], body.get("usage"), n_images)
    with ai_budget.tx() as c:
        cur = c.execute("SELECT status FROM ai_job_items WHERE id=?", (item["id"],)).fetchone()["status"]
        if cur not in ("reserved", "submitted"):
            return                                                  # already settled or recorded
        spend = c.execute("SELECT state FROM ai_spend WHERE id=?", (item["spend_id"],)).fetchone()["state"]
        if spend in ("settled", "released"):                        # the family reconciled it by hand
            _set_item(c, item["id"], "settled", f"cost already reconciled by the family ({spend}); not settled again")
            return
        if cost is None:
            ai_budget.mark_unresolved(c, item["spend_id"], "usage missing, impossible or inconsistent; "
                                                           "reconcile from OpenAI usage")
            _set_item(c, item["id"], "unresolved", "unreliable usage: reconcile")
        else:
            ai_budget.settle(c, item["spend_id"], cost, body.get("usage"))
            _set_item(c, item["id"], "settled")


def _import_picture(job: dict, item: dict, body: dict) -> None:
    c = ai_budget.read()
    try:
        cur = c.execute("SELECT status FROM ai_job_items WHERE id=?", (item["id"],)).fetchone()["status"]
        has = c.execute("SELECT 1 FROM ai_trial_results WHERE item_id=?", (item["id"],)).fetchone()
    finally:
        c.close()
    if cur in ("imported", "unusable", "released") or has:
        return
    if job["kind"] == "recipe":
        from . import creative_ai
        return creative_ai.import_recipe(job, item, body)
    if job["endpoint"] == "/v1/responses":
        from . import ai_copy
        return ai_copy.import_draft(job, item, body)
    try:
        png = ai_trial.decode_picture(((body.get("data") or [{}])[0]).get("b64_json"))
    except ValueError as e:
        with ai_budget.tx() as c:
            _set_item(c, item["id"], "unusable", str(e))           # still counted: it was billed
        return
    data = None
    if _creative(item["target"]):
        from . import flyer_openai
        if item_cost_state(item["id"])["state"] == "released":            # closed as "not billed", and yet it brought a picture
            with ai_budget.tx() as c:
                ai_budget.freeze(c, "an artwork that was closed as not billed did bring a picture; check its amount on OpenAI's usage page")
        rel, data = f"results/{item['id']}.png", {"sha256": hashlib.sha256(png).hexdigest()}
        try:
            flyer_openai.private_write(config.ai_trial_dir() / rel, png)
        except BudgetRefused:
            return                   # paid and kept in the saved answer: resume finishes it later, nothing is asked again
    else:
        rel = ai_trial.save_picture(item["id"], png)
    with ai_budget.tx() as c:
        ai_trial.record(c, item, job["kind"], job["mode"], job["model"], rel, data)
        if c.execute("SELECT status FROM ai_job_items WHERE id=?", (item["id"],)).fetchone()["status"] == "settled":
            _set_item(c, item["id"], "imported")
        else:
            _set_item(c, item["id"], "imported", "picture kept; cost still to reconcile")


def _line_spend_limit(line: dict) -> bool:
    # HTTP failures carry their error in the response body, including in the error file.
    response = line.get("response")
    body = response.get("body") if isinstance(response, dict) else None
    return (openai_api.is_spend_limit(line.get("error"))
            or (isinstance(body, dict) and openai_api.is_spend_limit(body.get("error"))))


def _apply_files(job: dict, out: dict[str, dict], err: dict[str, dict]) -> None:
    if any(_line_spend_limit(line) for records in (out, err) for line in records.values()):
        with ai_budget.tx() as c:
            ai_budget.freeze(c, "a batch record reported a spend limit; amounts kept")
    for item in job["items"]:
        if item["status"] in ITEM_DONE:
            continue
        cid = item["custom_id"]
        if cid in out:
            resp = out[cid].get("response") or {}
            body = resp.get("body") or {}
            if job["kind"] in PRIVATE:
                _finish_private(job, item, resp.get("body"))
            elif resp.get("status_code") == 200:
                _settle_line(job, item, body)
                _checkpoint("after_settle")
                _import_picture(job, item, body)
            else:
                with ai_budget.tx() as c:
                    ai_budget.mark_unresolved(c, item["spend_id"], f"line ended with {resp.get('status_code')}; may be billed")
                    _set_item(c, item["id"], "unresolved", "line error after running")
        elif cid in err and ((err[cid].get("error") or {}).get("code") in ("batch_expired", "batch_cancelled")):
            with ai_budget.tx() as c:
                ai_budget.release(c, item["spend_id"], f"{err[cid]['error']['code']}: never run")
                _set_item(c, item["id"], "released", err[cid]["error"]["code"])
        else:
            e = (err.get(cid) or {}).get("error")
            with ai_budget.tx() as c:
                ai_budget.mark_unresolved(c, item["spend_id"], "outcome not confirmed; reconcile")
                _set_item(c, item["id"], "unresolved", "error line" if e else "missing from output and error files")


def _finish_private(job: dict, item: dict, body) -> None:
    if job["kind"] == "clean":
        from . import cleanup_ai
        return cleanup_ai.finish(job, item, body)
    from . import flyer_openai
    flyer_openai.finish(job, item, body)


def saved_answer(job_id: str, custom_id: str):
    """A flyer's saved answer, or None. BudgetRefused if there is one that is not certainly private."""
    from . import flyer_openai
    line = _lines(flyer_openai.private_read(flyer_openai.answer_file(job_id))).get(custom_id)
    return (line.get("response") or {}).get("body") if line else None


def _hold_unsafe(jid: str, e: BudgetRefused) -> str:
    """An answer that is not certainly private is never used: its whole amount stays open for a person."""
    _unresolve_job(jid, f"{e.message} The saved answer was not used; it may be billed; reconcile")
    return _job(jid)["status"]


def _young(job: dict) -> bool:
    """So recent that an answer (or OpenAI's list of batches) may still be on its way."""
    return (ai_budget.now() - datetime.fromisoformat(job["updated_at"])).total_seconds() < WAIT_SECONDS


def _resume_private(job: dict) -> dict | None:
    """A flyer or artwork request whose sending did not finish here. Provably never sent: released. Answer saved: carried on.
    Perhaps still waiting in another window: left alone. None: carry on with the ordinary steps."""
    from . import flyer_openai
    jid = job["id"]
    if flyer_openai.is_sending(jid):          # however old: that window is alive (the laptop may have slept) and could still send
        return {"state": "waiting"}
    try:
        saved = saved_answer(jid, job["items"][0]["custom_id"]) if job["mode"] == "standard" else None
    except BudgetRefused as e:
        return {"state": _hold_unsafe(jid, e)} if job["kind"] in PRIVATE else _keep_open(jid, e)
    if saved is not None:
        with ai_budget.tx() as c:
            _mark_submitted(c, jid, "standard")
        return None
    with ai_budget.tx() as c:                 # sending checks these same rows in its own transaction, so it cannot slip in between
        it = c.execute("SELECT id, spend_id, status, body FROM ai_job_items WHERE job_id=?", (jid,)).fetchone()
        if it["status"] != "reserved":
            return None
        if not attempted_key(c, _stored_key(job["mode"], job["endpoint"], json.loads(it["body"]))):
            ai_budget.release(c, it["spend_id"], "stopped before sending; nothing was sent")
            _set_item(c, it["id"], "released", "nothing was sent")
            _set_job(c, jid, status="refused", note="nothing was sent")
            return {"state": "refused"}
    return {"state": "waiting"} if job["mode"] == "standard" and _young(job) else None       # a batch can be looked up


def _keep_open(jid: str, e: BudgetRefused) -> dict:
    """A creative answer that is not certainly private is not used. Its amount stays reserved, and nothing is asked again."""
    return {"job_id": jid, "state": "not_checked", "reason": f"{e.message} The answer was not used; its amount stays held."}


AT_OPENAI = "at OpenAI"


def recover_creative(client, by_hand: bool = False) -> list[dict]:
    """Every open artwork, suggestion or clean-up request. Without a client it works from the ledger and the saved answers alone
    and contacts nobody. Never sends. Only a request that provably never left, or one that OpenAI says did not run, is given
    back; every other amount stays held. ``by_hand``: a batch that must have ended is handed to a person to settle."""
    out = []
    for job in jobs(open_only=True):
        item = job["items"][0]
        if not _creative(item["target"]):
            continue
        cost = item_cost_state(item["id"])
        if job["mode"] == "standard" and job["status"] == "unknown" and cost["state"] in ("settled", "released"):
            continue                                              # a person has closed it; nothing can be looked up
        got = _resume_one(job, client)
        ended = (ai_budget.now() - datetime.fromisoformat(job["updated_at"])).total_seconds() > ai_budget.BATCH_HOURS * 3600
        if by_hand and got["state"] == AT_OPENAI and ended and cost["state"] not in ("settled", "released"):
            _unresolve_job(job["id"], "handed to a person; may be billed; reconcile")
            got["state"] = "unknown"
        cost = item_cost_state(item["id"])
        got |= {"spend_id": cost["id"], "held": ai_budget.usd(cost["reserved"] if cost["state"] not in ("settled", "released") else 0)}
        if cost["state"] == "unresolved":
            got["next"] = (f"Its amount stays held until a person has looked on OpenAI's usage page: then reconcile {cost['id']} with --actual-usd AMOUNT or "
                           "--unbilled, and --note \"what you checked, and when\". It is never sent again.")
        elif got["state"] == AT_OPENAI:
            got["next"] = ("Nobody was asked. art-recover --retrieve collects it (that needs a permission in the app's code and never sends). To settle the cost by hand "
                           "instead, art-recover --by-hand, a day after it was sent.")
        elif got["state"] == "waiting":
            got["next"] = "It may still be running in another window. Ask again after 15 minutes."
        out.append(got)
    return out


def _saved_batch(job: dict) -> dict:
    """A batch without contact: what was already collected is finished, everything else stays as it is."""
    from . import flyer_openai
    jid, cid, found = job["id"], job["items"][0]["custom_id"], []
    try:
        for name in ("output.jsonl", "errors.jsonl"):
            found.append(_lines(flyer_openai.private_read(ai_trial.jobs_dir() / jid / name)))
    except BudgetRefused as e:
        return _keep_open(jid, e)
    if not any(cid in lines for lines in found):
        return {"job_id": jid, "state": AT_OPENAI}
    _apply_files(job, *found)
    _finish_job(jid, "finished from the saved answer")
    return {"job_id": jid, "state": _job(jid)["status"], "items": {i["id"]: i["status"] for i in _job(jid)["items"]}}


def finish_creative() -> None:
    """Paid creative answers that were kept but whose result never got its place (a full disk, a file that was not private,
    a stop, an unclear cost): finished from the saved answer, once it is private. Sends nothing and changes no amount."""
    from . import flyer_openai
    c = ai_budget.read()
    try:
        rows = c.execute("SELECT i.job_id, i.id FROM ai_job_items i LEFT JOIN ai_trial_results r ON r.item_id = i.id WHERE r.id IS NULL "
                         "AND i.target LIKE 'creative%' AND i.status IN ('settled','unresolved')").fetchall()
    finally:
        c.close()
    for r in rows:
        job = _job(r["job_id"])
        item = next(i for i in job["items"] if i["id"] == r["id"])
        try:
            line = _lines(flyer_openai.private_read(flyer_openai.answer_file(job["id"]))).get(item["custom_id"]) or {}
        except BudgetRefused:
            continue
        resp = line.get("response") or {}
        if resp.get("status_code") != 200 or not isinstance(resp.get("body"), dict):
            continue
        _finish_private(job, item, resp["body"]) if job["kind"] in PRIVATE else _import_picture(job, item, resp["body"])
        if job["status"] == "submitted":
            _finish_job(job["id"], "finished from the saved answer")


def _finish_job(jid: str, note: str) -> None:
    if all(i["status"] in ITEM_DONE for i in _job(jid)["items"]):
        with ai_budget.tx() as c:
            _set_job(c, jid, status="done", note=note)


def resume(job_id: str | None = None, *, settings: dict | None = None, transport=None) -> list[dict]:
    """Check open jobs and import finished work. Needs no budget, so it also runs while new spending
    is disabled or frozen. Never submits or retries anything."""
    report = []
    try:
        client = openai_api.Client(settings, transport, purpose="recover")
    except LiveRefused as e:
        return [{"job_id": job_id, "state": "not_checked", "reason": str(e)}]
    for job in ([_job(job_id)] if job_id else jobs(open_only=True)):
        report.append(_resume_one(job, client))
    return report


def _resume_one(job: dict, client) -> dict:
    jid = job["id"]
    if job["status"] in ("done", "refused"):
        return {"job_id": jid, "state": job["status"]}
    if job["status"] == "submitting" and (job["kind"] in PRIVATE or _creative(job["items"][0]["target"])):
        early = _resume_private(job)
        if early:
            return {"job_id": jid} | early
        job = _job(jid)
    if job["mode"] == "standard":
        if job["status"] == "submitting":     # the laptop stopped while waiting: no way to look it up
            _unresolve_job(jid, "standard request interrupted; reconcile from OpenAI usage", "unknown")
        elif job["status"] == "submitted":    # answered and kept, but not finished before a restart
            if job["kind"] in PRIVATE:
                from . import flyer_openai
                try:
                    data = flyer_openai.private_read(flyer_openai.answer_file(jid))
                except BudgetRefused as e:
                    return {"job_id": jid, "state": _hold_unsafe(jid, e)}
            elif _creative(job["items"][0]["target"]):
                from . import flyer_openai
                try:
                    data = flyer_openai.private_read(flyer_openai.answer_file(jid))
                except BudgetRefused as e:
                    return _keep_open(jid, e)
            else:
                p = ai_trial.jobs_dir() / jid / "output.jsonl"
                data = p.read_bytes() if p.exists() else None
            _apply_files(job, _lines(data), {})
            _finish_job(jid, "standard")
        return {"job_id": jid, "state": _job(jid)["status"],
                "items": {i["id"]: i["status"] for i in _job(jid)["items"]}}
    if client is None:
        return _saved_batch(job)
    if not job["batch_id"]:
        try:
            found = [b for b in client.list_batches() if (b.get("metadata") or {}).get("local_job") == jid]
        except ApiError as e:
            _freeze_for(e, "listing")
            return {"job_id": jid, "state": "not_checked", "reason": f"listing refused ({e.code}); reservations kept"}
        if not found and _creative(job["items"][0]["target"]) and _young(job):
            return {"job_id": jid, "state": "waiting"}            # just asked for: the list may not show it yet
        if not found:
            _unresolve_job(jid, "batch id lost and not found by metadata; reconcile", "lost", "lost")
            return {"job_id": jid, "state": _job(jid)["status"]}
        with ai_budget.tx() as c:
            _mark_submitted(c, jid, found[0]["id"])
        job = _job(jid)
    try:
        b = client.get_batch(job["batch_id"])
    except ApiError as e:
        _freeze_for(e, "retrieval")
        return {"job_id": jid, "state": "not_checked", "reason": f"retrieval refused ({e.code}); reservations kept"}
    if b.get("status") not in TERMINAL_BATCH:
        return {"job_id": jid, "state": b.get("status"), "reason": "still running; the app uses local designs meanwhile"}
    if b["status"] == "failed":
        _release_job(jid, "batch failed validation; nothing ran")
        return {"job_id": jid, "state": "refused"}
    try:
        private = any(_creative(i["target"]) for i in job["items"])
        out = _lines(_saved_file(jid, "output.jsonl", client, b.get("output_file_id"), private))
        err = _lines(_saved_file(jid, "errors.jsonl", client, b.get("error_file_id"), private))
    except BudgetRefused as e:
        return _keep_open(jid, e)
    except ApiError as e:
        _freeze_for(e, "file retrieval")
        return {"job_id": jid, "state": "not_checked", "reason": f"file retrieval refused ({e.code}); reservations kept"}
    with ai_budget.tx() as c:
        _set_job(c, jid, output_file_id=b.get("output_file_id"), error_file_id=b.get("error_file_id"))
    _apply_files(_job(jid), out, err)
    _finish_job(jid, f"batch {b['status']}")
    return {"job_id": jid, "state": _job(jid)["status"], "batch": b["status"],
            "items": {i["id"]: i["status"] for i in _job(jid)["items"]}}


def cancel(job_id: str, *, settings: dict | None = None, transport=None) -> dict:
    """Asks OpenAI to stop a batch. Completed lines are still billed and imported on resume."""
    job = _job(job_id)
    if not job.get("batch_id"):
        return {"job_id": job_id, "state": job["status"], "reason": "no batch id yet; resume looks it up first"}
    try:
        b = openai_api.Client(settings, transport, purpose="recover").cancel_batch(job["batch_id"])
    except (LiveRefused, ApiError) as e:
        _freeze_for(e, "cancellation")
        return {"job_id": job_id, "state": job["status"], "reason": str(e)}
    return {"job_id": job_id, "state": b.get("status")}


# ---------------------------------------------------------------- standard (synchronous)

def run_standard_request(**request) -> tuple[dict, dict | None]:
    """_send_standard, with a mark that lasts exactly as long as this window can still send (flyers and artwork)."""
    from . import flyer_openai
    with flyer_openai.Sending() as sending:
        return _send_standard(sending, **request)


def _send_standard(sending, *, kind: str, endpoint: str, model: str, body: dict, spec: dict, authorised: int,
                         estimate: int, purpose: str, envelope: str, settings: dict, transport=None,
                         label: str = "") -> tuple[dict, dict | None]:
    """Reserve, send once, then settle from usage. Returns (result, response body or None).
    A result with ``"sent": False`` was proven to stop before anything left the laptop."""
    record = spec.get("record")
    try:
        if (kind in PRIVATE) != bool(record):
            raise BudgetRefused("bad_request", "A flyer request needs its private record.")
        if record and (record["private"] != kind or record["payload_sha256"] != payload_digest(body)):
            raise BudgetRefused("bad_request", "The flyer request does not match its record.")
        client = openai_api.Client(settings, transport)
        # The reservation is recomputed from the exact payload: a lower amount is never accepted.
        if record and kind != "clean":
            needed = ai_budget.authorise_reading(kind, model, body)
        elif endpoint == "/v1/responses":
            needed = ai_budget.authorise_text(model, body)
        else:
            needed = ai_budget.authorise_image(model, "standard", endpoint, body, len(body.get("images") or []))
        if not isinstance(authorised, int) or isinstance(authorised, bool) or authorised < needed:
            raise BudgetRefused("understated", "The reservation offered is below what this exact request needs.")
        key = request_key(kind, "standard", endpoint, body, spec)
        prepared = [{"spec": spec, "body": body, "key": key, "authorised": authorised, "estimate": estimate, "record": record}]
        with ai_budget.tx() as c:
            job_id, items = _open_job(c, kind, "standard", endpoint, model, prepared, envelope, purpose, settings, label,
                                      live=not client.mock)
    except (LiveRefused, NoSafeBound, BudgetRefused, Duplicate) as e:
        return _fallback(_code(e), getattr(e, "message", str(e))) | {"sent": False}, None
    item = items[0]
    _checkpoint("after_reserve")
    stop = None
    if record:
        from . import flyer_openai
        try:
            flyer_openai.keep(record, body)
            flyer_openai.ready_for_answer(job_id)
            sending.hold(job_id)
        except BudgetRefused as e:
            stop = e.message
        except OSError:
            stop = "The request could not be saved on this laptop."
    stop = stop or (_not_ready if record else lambda j, t: _hold(sending, j, t))(job_id, spec["target"]) or _begin_dispatch(job_id, client)
    if not stop:
        _checkpoint("after_attempt")
        stop = _slept(job_id, client, spec["target"])
    if stop:                                                      # never dispatched: safe to release
        _release_job(job_id, stop + "; nothing was sent")
        if record:
            flyer_openai.forget(record)
        return _fallback("stopped", stop) | {"job_id": job_id, "item_id": item["id"], "sent": False}, None
    try:
        if kind == "clean":
            resp = client.image(endpoint, body)
        elif record:
            resp = client.flyer(endpoint, body, item["id"])
        elif endpoint == "/v1/responses":
            resp = client.response(body)
        else:
            resp = client.image(endpoint, body)
    except Exception as err:
        # Anything unforeseen (a broken encoding, a fault in the connection library) also came after sending: held, never repeated.
        e = _unforeseen(err)
        if record:                                                # even a refusal is held until OpenAI's usage page is checked
            e = openai_api.quiet(e)
            _freeze_for(e, "a flyer request")
            said = ", ".join(filter(None, (e.code, e.reason, e.field and f"field {e.field}")))
            _unresolve_job(job_id, f"no usable answer ({said}); may be billed; reconcile")
        elif e.refused:
            _release_job(job_id, f"refused ({e.code}); nothing ran", freeze=e.freeze)
        else:
            _unresolve_job(job_id, f"no answer ({e.code}); may be billed; reconcile")
        out = _fallback(e.code, e.message) | {"job_id": job_id, "item_id": item["id"]}
        if record and e.status and 400 <= e.status < 500:
            out["rejected"] = {"http_status": e.status, "field": e.field, "reason": e.reason}
        return out, None
    # keep the answer before anything else, so a restart can finish without asking again
    line = openai_api.jsonl([{"custom_id": item["custom_id"], "response": {"status_code": 200, "body": resp}}])
    if record or _creative(spec["target"]):
        from . import flyer_openai
        try:
            flyer_openai.private_write(flyer_openai.answer_file(job_id), line)
        except Exception:                                         # sent and perhaps billed: held in full, never asked again
            why = "The answer could not be stored privately, so it was not used."
            _unresolve_job(job_id, f"{why} It may be billed; reconcile")
            return _fallback("not_stored", why) | {"job_id": job_id, "item_id": item["id"]}, None
    else:
        ai_trial.atomic_write(ai_trial.jobs_dir() / job_id / "output.jsonl", line)
    _checkpoint("after_answer")
    with ai_budget.tx() as c:
        _mark_submitted(c, job_id, "standard")
    return {"ok": True, "job_id": job_id, "item_id": item["id"]}, resp


def submit_standard(kind: str, spec: dict, *, envelope: str, settings: dict, transport=None,
                    model: str = BATCH_IMAGE_MODEL, quality: str = "medium", label: str = "") -> dict:
    """One standard image request: for a deliberate comparison or justified urgency only."""
    try:
        endpoint, prepared = _prepare(kind, "standard", [spec], model, quality)
    except NoSafeBound as e:
        return _fallback("no_bound", str(e))
    p = prepared[0]
    res, body = run_standard_request(kind=kind, endpoint=endpoint, model=model, body=p["body"], spec=spec,
                                     authorised=p["authorised"], estimate=p["estimate"], purpose="image",
                                     envelope=envelope, settings=settings, transport=transport, label=label)
    if body is None:
        return res
    return _complete_standard(res, body)


def _complete_standard(res: dict, body: dict) -> dict:
    job = _job(res["job_id"])
    item = job["items"][0]
    if job["kind"] in PRIVATE:
        _finish_private(job, item, body)
    else:
        _settle_line(job, item, body)
        _checkpoint("after_settle")
        _import_picture(job, item, body)
    _finish_job(job["id"], "standard")
    res["status"] = _job(job["id"])["items"][0]["status"]
    return res


def item_cost_state(item_id: str) -> dict:
    c = ai_budget.read()
    try:
        r = c.execute("SELECT s.* FROM ai_spend s JOIN ai_job_items i ON i.spend_id=s.id WHERE i.id=?", (item_id,)).fetchone()
        return dict(r) if r else {}
    finally:
        c.close()


__all__ = ["submit_batch", "submit_standard", "resume", "cancel", "jobs", "image_body", "request_key",
           "Duplicate", "config"]
