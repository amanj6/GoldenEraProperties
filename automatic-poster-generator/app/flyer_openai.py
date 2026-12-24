"""Reading a flyer through OpenAI (Milestone 2A): the offline-built half that a separately approved pilot would use.

NOTHING HERE CAN SEND ANYTHING in the delivered app. Live work is refused in code (``openai_api.LIVE_AUTHORISED``,
``PILOT_MANIFEST``) and, for flyers, a second time because their amounts are provisional
(``ai_budget.READING_APPROVED``). Only ``scripts/openai_trial.py`` calls this file; no web address, button or setting
does. Model name, request fields, prices and the counting address come from the reviewed plan of 22 Dec 2026 and are
unverified until a real, separately approved request.

In plain words:
* ``prepare``  shows the exact picture (covered, cropped, no hidden data) and gives its fingerprint
* ``count``    asks how many input tokens that exact picture, wording and answer format would use
* ``read_deal`` asks once for the details; the answer goes through flyer_reading's own checks and appears on the deal's
  normal screen as suggestions. A person still does every check.
* ``recover`` and ``recover_count`` finish from what was saved, after a stop. They never send and need no live switch.
* ``tidy``     deletes the private files once everything is settled

The ledger keeps fingerprints, sizes, amounts and fixed codes. The request and the answer stay in the private trial
folder (outside backups, sync and downloads). One reading per original flyer, whatever crop, wording or model.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import stat
import uuid
from contextlib import contextmanager

import httpx

from . import ai_budget, ai_jobs, ai_trial, db, deals, flyer_reading
from .ai_budget import BudgetRefused, NoSafeBound
from .providers import openai_api

MODEL = "gpt-6.1-terra"
READ, COUNT = "/v1/responses", "/v1/responses/input_tokens"
ENDPOINT = {"read": READ, "count": COUNT, "clean": ai_jobs.EDIT}
SHARED = ("model", "instructions", "input", "reasoning", "text")       # what counting accepts, so what must be identical
LABEL = "Suggested by AI"
PRIVATE_STORAGE = os.name == "posix"      # the first pilot is for the Mac only; Windows has no such permissions


# ------------------------------------------------------------------ the request

def count_body(req: dict) -> dict:
    url = f"data:{req['image']['media_type']};base64," + base64.b64encode(req["image"]["data"]).decode()
    return {"model": MODEL, "instructions": req["instructions"],
            "input": [{"role": "user", "content": [{"type": "input_text", "text": "Read this flyer."},
                                                   {"type": "input_image", "image_url": url, "detail": "original"}]}],
            "reasoning": {"effort": "low"},
            "text": {"format": {"type": "json_schema", "name": "flyer_reading", "strict": True, "schema": req["schema"]}}}


def read_body(req: dict) -> dict:
    """The counted content plus settings that change nothing about the input: standard tier (never the project's own),
    no cache writes, nothing stored as a response. No label or metadata: a new label must not look like a new request."""
    return count_body(req) | {"max_output_tokens": ai_budget.READING_OUTPUT, "service_tier": "default",
                              "prompt_cache_options": {"mode": "explicit"}, "store": False}


def shared_digest(body: dict) -> str:
    return ai_jobs.payload_digest({k: body[k] for k in SHARED})


def _record(kind: str, body: dict, req: dict, original: str, ask: str = "") -> dict:
    """All that the ledger keeps about the request: no wording, no picture, no names."""
    pic = req["image"]
    return {"private": kind, "payload_sha256": ai_jobs.payload_digest(body), "shared_sha256": shared_digest(body), "original_sha256": original,
            "picture": {"sha256": pic["sha256"], "width": pic["width"], "height": pic["height"], "bytes": len(pic["data"])},
            "model": MODEL, "prompt_version": req["version"], "max_output_tokens": body.get("max_output_tokens"), "ask": ask}


# ------------------------------------------------------------------ private files

def folder():
    return ai_trial.config.ai_trial_dir() / "readings"


def _refuse(what: str) -> BudgetRefused:
    return BudgetRefused("not_private", f"The {what} for private files could not be kept private on this computer.")


def _own(fd: int, kind, mode: int) -> bool:
    s = os.fstat(fd)
    return kind(s.st_mode) and s.st_uid == os.getuid() and stat.S_IMODE(s.st_mode) == mode


@contextmanager
def _private_folder(path):
    """The folder, opened, once it is certain that only this user can look into it. Everything inside is then reached
    through the opened folder, so nobody can swap it for another one meanwhile."""
    if not PRIVATE_STORAGE:
        raise _refuse("storage")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.mkdir(path, 0o700)
        except FileExistsError:
            pass
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError as e:
        raise _refuse("folder") from e
    try:
        try:
            if not _own(fd, stat.S_ISDIR, 0o700):
                os.fchmod(fd, 0o700)
            good = _own(fd, stat.S_ISDIR, 0o700)              # looked at again: a computer may accept a change and ignore it
        except OSError as e:
            raise _refuse("folder") from e
        if not good:
            raise _refuse("folder")
        yield fd
    finally:
        os.close(fd)


def not_private_yet(picture: str) -> str | None:
    """Preflight's look at the private folder, from its name and rights only: nothing is made, opened or put right. Sending
    still tries the whole way first (ready_for_answer)."""
    if not PRIVATE_STORAGE:
        return "Private files cannot be kept on this computer, so nothing may be sent from it."
    try:
        d, f = os.lstat(folder()), os.lstat(folder() / f"look-{picture[:16]}.png")
    except OSError:
        return "The picture that a person has to look at was not saved here. Run read-prepare."
    if not stat.S_ISDIR(d.st_mode) or not stat.S_ISREG(f.st_mode) or {d.st_uid, f.st_uid} != {os.getuid()} or \
            stat.S_IMODE(d.st_mode) != 0o700 or stat.S_IMODE(f.st_mode) != 0o600:
        return "The folder for private files, or the saved picture, is not private. Run read-prepare again."
    return None


def private_write(path, data: bytes) -> None:
    """All or nothing. The temporary file is new, empty and already private before the first byte is written into it,
    and it becomes the final file. If any of that is not certain, nothing is left behind and the caller is told."""
    with _private_folder(path.parent) as folder_fd:
        tmp = f".{path.name}.{uuid.uuid4().hex[:6]}.part"
        try:
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=folder_fd)
            try:
                with os.fdopen(fd, "wb") as f:
                    if not _own(fd, stat.S_ISREG, 0o600):
                        raise _refuse("file")
                    f.write(data)
                    f.flush()
                    os.fsync(fd)
                os.replace(tmp, path.name, src_dir_fd=folder_fd, dst_dir_fd=folder_fd)
            except Exception:
                os.unlink(tmp, dir_fd=folder_fd)
                raise
        except OSError as e:
            raise _refuse("file") from e


def private_read(path) -> bytes | None:
    """The file's bytes, or None when there is none. Refused unless it is this user's own private, ordinary file in a
    private folder: never through a link, and never waiting on something that is not a file."""
    if PRIVATE_STORAGE and not os.path.lexists(path.parent):
        return None
    with _private_folder(path.parent) as folder_fd:
        try:
            fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder_fd)
        except FileNotFoundError:
            return None
        except OSError as e:
            raise _refuse("file") from e
        try:
            with os.fdopen(fd, "rb") as f:
                if not _own(fd, stat.S_ISREG, 0o600):
                    raise _refuse("file")
                return f.read()
        except OSError as e:
            raise _refuse("file") from e


def private_delete(path) -> bool:
    """Remove this file, or the link in its place, from its own private folder. True when something was there."""
    if PRIVATE_STORAGE and not os.path.lexists(path.parent):
        return False
    with _private_folder(path.parent) as folder_fd:
        try:
            os.unlink(path.name, dir_fd=folder_fd)
        except FileNotFoundError:
            return False
        except OSError as e:
            raise _refuse("file") from e
    return True


def answer_file(job_id: str):
    return ai_trial.jobs_dir() / job_id / "output.jsonl"


def ready_for_answer(job_id: str) -> None:
    """Before anything is sent: a harmless file goes the same way as the answer will."""
    probe = answer_file(job_id).with_name("probe")
    private_write(probe, b"")
    probe.unlink()


class Sending:
    """"This window may still send." Held from before the attempt is recorded until the outcome is, and given up by the
    computer itself when the process ends. While it is held, recovery calls nothing lost, so no one can close the amount."""
    _fd = None

    def __enter__(self):
        return self

    def hold(self, job_id: str) -> None:
        import fcntl
        self._path = answer_file(job_id).with_name("sending")
        with _private_folder(self._path.parent) as folder_fd:
            self._fd = os.open("sending", os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=folder_fd)
        fcntl.flock(self._fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def __exit__(self, *a) -> None:
        if self._fd is not None:
            self._path.unlink(missing_ok=True)
            os.close(self._fd)


def is_sending(job_id: str) -> bool:
    """Does a living window still hold the mark? When that cannot be told, yes."""
    try:
        fd = os.open(answer_file(job_id).with_name("sending"), os.O_RDONLY)
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError:
        return True
    try:
        import fcntl
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        return False
    except (OSError, ImportError):
        return True
    finally:
        os.close(fd)


def _with_leftovers(path) -> set:
    """The file and what an interrupted write of it may have left."""
    return {path, *path.parent.glob(f".{path.name}.*.part")}


def _file(rec: dict):
    return folder() / f"{rec['payload_sha256']}.json"


def keep(rec: dict, body: dict) -> None:
    private_write(_file(rec), json.dumps(body, sort_keys=True, separators=(",", ":")).encode())


def forget(rec: dict) -> None:
    for f in _with_leftovers(_file(rec)):
        f.unlink(missing_ok=True)


def load(rec: dict) -> dict:
    """The exact request, only if it is still private and byte for byte what the ledger recorded."""
    raw = private_read(_file(rec))
    if raw is None:
        raise BudgetRefused("request_missing", "The prepared request is missing, so nothing was sent.")
    if hashlib.sha256(raw).hexdigest() != rec["payload_sha256"]:
        raise BudgetRefused("request_changed", "The prepared request was changed, so nothing was sent.")
    return json.loads(raw)


# ------------------------------------------------------------------ rules inside the ledger's own transaction

def _items(c, kind: str) -> list[dict]:
    rows = c.execute("SELECT i.id, i.job_id, i.status, i.body, i.target, i.target_version, s.state AS spend FROM ai_job_items i "
                     "JOIN ai_jobs j ON j.id = i.job_id JOIN ai_spend s ON s.id = i.spend_id WHERE j.kind=?", (kind,)).fetchall()
    return [dict(r) | {"record": json.loads(r["body"])} for r in rows]


def guard(c, rec: dict, job_id: str | None = None) -> None:
    """Asked when the money is reserved and again in the transaction that records the attempt, for mocks too."""
    kind = rec["private"]
    if ai_jobs.attempted_key(c, ai_jobs.record_key("standard", ENDPOINT[kind], rec)):
        raise BudgetRefused("already_attempted", "This exact request was already sent once. It is never sent again.")
    if kind != "read":
        return
    if c.execute("SELECT 1 FROM ai_events WHERE kind='flyer_read_closed' AND detail=?", (rec["ask"],)).fetchone():
        raise BudgetRefused("closed", "This reading was given up before it was sent.")
    if c.execute("SELECT 1 FROM ai_events WHERE kind='flyer_read_attempt' AND detail=?", (rec["original_sha256"],)).fetchone() or \
            any(i["record"]["original_sha256"] == rec["original_sha256"] and i["status"] != "released" and i["job_id"] != job_id for i in _items(c, "read")):
        raise BudgetRefused("already_read", "This original flyer was already sent for reading once. It is never sent again.")
    counted = [i for i in _items(c, "count") if i["record"]["shared_sha256"] == rec["shared_sha256"]]
    tokens = None
    for i in counted:
        r = c.execute("SELECT data FROM ai_trial_results WHERE item_id=? AND kind='count'", (i["id"],)).fetchone()
        n = json.loads(r["data"]).get("input_tokens") if r else None
        if ai_budget._count(n):
            if i["spend"] not in ("settled", "released"):
                raise BudgetRefused("count_open", "The cost of the count is not reconciled yet, so the flyer cannot be read.")
            tokens = max(tokens or 0, n)
    if tokens is None:
        raise BudgetRefused("count_missing", "This exact picture and wording were not counted, so the flyer cannot be read.")
    if tokens > ai_budget.READING_COUNT_PASS:
        raise BudgetRefused("count_high", f"The count was {tokens} tokens, above the {ai_budget.READING_COUNT_PASS} allowed. The flyer cannot be read.")


# ------------------------------------------------------------------ what came back

def answer(resp) -> dict:
    """OpenAI's answer in the plain shape flyer_reading understands. Anything unexpected is not a complete answer."""
    no = {"status": "incomplete", "text": ""}
    if not isinstance(resp, dict) or resp.get("status") != "completed" or resp.get("error") or resp.get("model") != MODEL:
        return no
    texts = []
    for out in resp.get("output") if isinstance(resp.get("output"), list) else []:
        if not isinstance(out, dict) or out.get("type") == "reasoning":
            continue
        if out.get("type") != "message" or not isinstance(out.get("content"), list):
            return no
        for part in out["content"]:
            if not isinstance(part, dict) or part.get("type") != "output_text" or not isinstance(part.get("text"), str):
                return {"status": "refused", "text": ""} if isinstance(part, dict) and part.get("type") == "refusal" else no
            texts.append(part["text"])
    return {"status": "complete", "text": texts[0]} if len(texts) == 1 else no


def cost(resp) -> int | None:
    """The billed amount, or None when it is not certain that the pinned prices apply."""
    if not isinstance(resp, dict) or resp.get("model") != MODEL or resp.get("service_tier") != "default":
        return None
    try:
        return ai_budget.actual_text(MODEL, "standard", resp.get("usage"))
    except (TypeError, AttributeError):
        return None


def finish(job: dict, item: dict, resp) -> None:
    """Record money and outcome together, once. Only numbers and fixed words go into the ledger."""
    kind = job["kind"]
    if kind == "count":
        n = ai_budget._count(resp.get("input_tokens")) if isinstance(resp, dict) and resp.get("object") == "response.input_tokens" else None
        good, data, amount, why = bool(n), {"input_tokens": n}, None, "a count reports no cost; a person settles it" if n else "unclear count; reconcile from OpenAI usage"
    else:
        try:
            flyer_reading.parse(answer(resp))
            good = True
        except flyer_reading.Unreadable:
            good = False
        data, amount, why = {"usable": good}, cost(resp), "usage, model or tier not certain; reconcile from OpenAI usage"
    with ai_budget.tx() as c:
        if c.execute("SELECT status FROM ai_job_items WHERE id=?", (item["id"],)).fetchone()["status"] not in ("reserved", "submitted"):
            return
        if c.execute("SELECT state FROM ai_spend WHERE id=?", (item["spend_id"],)).fetchone()["state"] not in ("settled", "released"):
            if amount is None:
                ai_budget.mark_unresolved(c, item["spend_id"], why)
            else:
                ai_budget.settle(c, item["spend_id"], amount, {k: resp["usage"][k] for k in ("input_tokens", "output_tokens")})
        ai_trial.record(c, item, kind, job["mode"], job["model"], None, data)
        ai_jobs._set_item(c, item["id"], "imported" if good else "unusable", "" if good else "not a usable answer")


# ------------------------------------------------------------------ the steps

def _mock(transport) -> bool:
    return isinstance(transport if transport is not None else openai_api.TRANSPORT, httpx.MockTransport)


def _run(kind: str, req: dict, original: str, target: str, version: str, transport) -> tuple[dict, object]:
    body = read_body(req) if kind == "read" else count_body(req)
    try:
        amount = ai_budget.authorise_reading(kind, MODEL, body)
    except NoSafeBound as e:
        return ai_jobs._fallback("no_bound", str(e)) | {"sent": False}, None
    spec = {"target": target, "target_version": version, "record": _record(kind, body, req, original, version if kind == "read" else "")}
    res, resp = ai_jobs.run_standard_request(kind=kind, endpoint=ENDPOINT[kind], model=MODEL, body=body, spec=spec, authorised=amount, estimate=0,
                                             purpose="writing", envelope="pilot", settings=db.get_settings(), transport=transport, label="flyer")
    if not res["ok"]:
        return res, None
    try:
        res = ai_jobs._complete_standard(res, resp)
    except Exception:              # the answer is saved; recover() records its cost later, and nothing is asked again
        res["status"] = "cost still to record"
    return res, resp


def prepare(pid: str) -> dict:
    """Save the exact picture for a person to look at. Sends nothing and changes nothing on the deal."""
    seen = deals.reading_picture(pid, outside=True)
    data = base64.b64decode(seen["image"].split(",", 1)[1])
    path = folder() / f"look-{seen['picture'][:16]}.png"
    private_write(path, data)
    req, _ = deals.reading_request(pid, seen["picture"])
    out = {"picture": seen["picture"], "look_at": str(path), "size": [seen["width"], seen["height"]], "made_smaller": seen["shrunk"], "sent": False}
    for kind, body in (("count", count_body(req)), ("read", read_body(req))):
        try:
            amount = ai_budget.usd(ai_budget.authorise_reading(kind, MODEL, body))
        except NoSafeBound as e:
            amount = f"no amount: {e}"
        out[kind] = {"payload_sha256": ai_jobs.payload_digest(body), "provisional_hold": amount}
    return out | {"note": "Look at the picture first: the app cannot see a name, number or face that was missed. Counting and reading each send "
                          "it once, so it leaves the laptop twice. The holds are provisional and not approved; the real cost may be higher."}


COUNT_FREE = ("OpenAI's Help Centre says that counting input tokens is free. Read that statement again today and look into any billing "
              "that says otherwise. If it still holds, settle this count: reconcile {id} --actual-usd 0 --note \"what you checked, and "
              "when\". Only then can the flyer be read.")
COUNT_UNCLEAR = ("This is not a clear count, so it is not settled as free. Its amount stays held until a person has looked into it on "
                 "OpenAI's usage page (a charge can appear there later, so not the same hour): then reconcile {id} with --actual-usd AMOUNT or --unbilled, and --note \"what you checked, and "
                 "when\". The flyer cannot be read from it, and this exact request is never sent again.")


def _spend_id(item_id: str) -> str:
    return ai_jobs.item_cost_state(item_id)["id"]


def count(pid: str, picture: str, transport=None) -> dict:
    req, original = deals.reading_request(pid, picture)
    res, resp = _run("count", req, original, pid, shared_digest(count_body(req))[:32], transport)
    if resp is not None:
        n = resp.get("input_tokens") if isinstance(resp, dict) else None
        res["input_tokens"] = ai_budget._count(n)
        res["next"] = (f"The answer is saved, but not recorded yet: count-recover {pid}." if res.get("status") == "cost still to record" else
                       _count_next(_spend_id(res["item_id"]), res["input_tokens"]))
    elif res.get("item_id") and res.get("sent") is not False:
        res["next"] = _count_next(_spend_id(res["item_id"]), None)
    return res


def _count_next(spend_id: str, tokens: int | None) -> str:
    return (COUNT_FREE if tokens else COUNT_UNCLEAR).format(id=spend_id)


def recover_count(pid: str) -> dict:
    """After a stop, for the counts of this deal. Works from the ledger and the saved answer alone, so also with every live lock
    closed. Never sends. A count is released only when the ledger proves that it was never sent. In every other case its whole
    amount stays held until a person decides."""
    c = ai_budget.read()
    try:
        mine = [i for i in _items(c, "count") if i["target"] == pid and i["spend"] not in ("settled", "released")]
    finally:
        c.close()
    out = []
    for i in mine:
        state = ai_jobs._resume_one(ai_jobs._job(i["job_id"]), None)["state"]
        spend = ai_jobs.item_cost_state(i["id"])
        one = {"spend_id": spend["id"], "held": ai_budget.usd(spend["reserved"]), "input_tokens": None}
        if state == "waiting":
            one |= {"state": "waiting", "next": "It may still be running in another window. Ask again after 15 minutes."}
        elif spend["state"] == "released":
            one |= {"state": "not sent", "held": "USD 0", "next": "Nothing was sent, so this count can still be asked for once."}
        else:
            c = ai_budget.read()
            try:
                r = c.execute("SELECT data FROM ai_trial_results WHERE item_id=? AND kind='count'", (i["id"],)).fetchone()
            finally:
                c.close()
            one["input_tokens"] = ai_budget._count(json.loads(r["data"]).get("input_tokens")) if r else None
            one |= {"state": "cost open", "next": _count_next(spend["id"], one["input_tokens"])}
        out.append(one)
    return {"deal": pid, "sent": False, "counts": out} if out else {"deal": pid, "state": "nothing to recover"}


def read_deal(pid: str, picture: str, transport=None) -> dict:
    """Read once and put the suggestions on the deal's own screen."""
    result = {}

    def send(req, ask, original):
        try:
            res, resp = _run("read", req, original, pid, ask, transport)
        except Exception:
            if _settle(pid, ask, close=True)[0] == "not sent":
                raise flyer_reading.NotSent("Something went wrong on this laptop.")
            raise
        result.update(res)
        if resp is None:
            if res.get("sent") is False:
                raise flyer_reading.NotSent(res["reason"])
            raise RuntimeError("no answer")
        return answer(resp)
    version = deals.posts.get(pid)
    if not version:
        raise KeyError(pid)
    p = deals.read(pid, {"version": version["version"], "picture": picture}, send=send, ledger=ledger_mark(), label=flyer_reading.TEST_LABEL if _mock(transport) else LABEL)
    r = p["review"]["deal"]["reading"]
    return {"ok": r["state"] == "done", "deal": pid, "reading": r["state"], "job_id": result.get("job_id"), "cost": result.get("status") or result.get("code")} | \
        ({"rejected": result["rejected"]} if "rejected" in result else {})


def ledger_mark() -> str:
    """Which ledger this is. Another one, or none, can prove nothing about a reading."""
    c = ai_budget.read()
    try:
        return hashlib.sha256(ai_budget._identity_of(c)["ledger_id"].encode()).hexdigest()[:16]
    finally:
        c.close()


def _settle(pid: str, ask: str, close: bool) -> tuple[str, dict | None]:
    """("not sent" | "waiting" | "over" | "unknown", its ledger item). ``close``: the reading began with this ledger, so
    if the ledger has no trace of it, nothing was sent; it is closed first, so a slow window cannot send it later."""
    with ai_budget.tx() as c:
        job_id = next((i["job_id"] for i in _items(c, "read") if i["target"] == pid and i["target_version"] == ask), None)
        if not job_id:
            if close:
                ai_budget.event(c, "flyer_read_closed", None, ask)
            return ("not sent" if close else "unknown"), None
    state = ai_jobs._resume_one(ai_jobs._job(job_id), None)["state"]
    item = ai_jobs._job(job_id)["items"][0]
    return ("waiting" if state == "waiting" else "not sent" if item["status"] == "released" else "over"), item


def recover(pid: str) -> dict:
    """After a stop: use the saved answer, give the reading back if it was provably never sent, or say that it is
    unknown. Never sends, so it also works while everything live is refused."""
    open_ = deals.reading_ask(pid)
    if not open_:
        return {"deal": pid, "state": "nothing to recover"}
    ask, ledger = open_
    state, item = _settle(pid, ask, close=ledger == ledger_mark())
    if state == "unknown":
        return {"deal": pid, "state": state, "reason": "This ledger has no record of this reading, so it is not read again."}
    if state == "waiting":
        return {"deal": pid, "state": state}
    if state == "not sent":
        deals.give_back(pid, ask)
        return {"deal": pid, "state": state, "reason": "Nothing was sent, so the flyer can still be read."}
    unsafe = None
    try:
        saved = ai_jobs.saved_answer(item["job_id"], item["custom_id"])
    except BudgetRefused as e:                     # used up all the same: something was sent, or may have been
        saved, unsafe = None, f"{e.message} The saved answer was not used, its cost stays open, and nothing is asked again."
    try:
        p = deals.finish_reading(pid, ask, None if saved is None else answer(saved))
    except (deals.DealError, deals.posts.Conflict, KeyError):
        return {"deal": pid, "state": "not used", "reason": "The deal was changed, finished or deleted meanwhile."}
    return {"deal": pid, "state": p["review"]["deal"]["reading"]["state"]} | ({"reason": unsafe} if unsafe else {})


def tidy(pid: str) -> dict:
    """Delete this flyer's private files (pictures, requests, answers) once every amount is settled and nothing waits
    for them. The ledger's record stays, so the flyer still can never be read twice."""
    d = deals._deal(pid)[1]
    c = ai_budget.read()
    try:
        mine = [i for k in ai_jobs.PRIVATE for i in _items(c, k) if i["record"]["original_sha256"] == d["sha256"]]
    finally:
        c.close()
    if any(i["spend"] not in ("settled", "released") or i["status"] in ("reserved", "submitted") for i in mine) or (d.get("reading") or {}).get("state") == "asked":
        raise BudgetRefused("not_finished", "Something is still open for this flyer (its answer or its cost), so nothing was deleted.")
    files = {_file(i["record"]) for i in mine} | {folder() / f"look-{i['record']['picture']['sha256'][:16]}.png" for i in mine} | \
        {answer_file(i["job_id"]) for i in mine}
    gone = [f for f in set().union(*map(_with_leftovers, files)) if f.exists()]
    for f in gone:
        f.unlink()
    return {"deal": pid, "deleted_files": len(gone)}
