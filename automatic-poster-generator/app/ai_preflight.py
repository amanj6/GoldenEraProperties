"""Preflight: could this request go, and may it? Looks only. It opens the ledger and the app's data for reading, never opens
the key file, creates nothing and sends nothing (tests compare every byte).

Two separate answers:
* ``offline_ready``           the request itself, the ledger, the money and the private folder are in order
* ``permission_to_dispatch``  every live lock is open and a reviewed approval names exactly this request
A yes to the first is never a yes to the second, and neither replaces the checks made again at the moment of sending."""
from __future__ import annotations

import os
import sqlite3

from . import ai_budget, ai_jobs, config, db, deals, flyer_openai, flyer_reading, posts, readonly
from .ai_budget import BudgetRefused, NoSafeBound
from .providers import openai_api, secrets

NO_DATA = "There is no app data in this folder, so the deal cannot be found."
DATA_BUSY = ("The app's own data could not be read without changing it: it is in use or was not closed properly. Close the app and other command "
             "windows and try again. If it stays like this, start the app once and stop it with Ctrl-C.")
NAME_IT = "A flyer request is only checked by name: preflight {kind} DEAL --picture FINGERPRINT."


def settings() -> dict:
    """The laptop's settings, read only. The defaults (all off) when there is no app data yet; empty when they are unknown."""
    try:
        with db.looking():
            return db.get_settings()
    except FileNotFoundError:
        return dict(config.DEFAULT_SETTINGS)
    except (readonly.Busy, sqlite3.Error):
        return {}


def switch(s: dict, name: str):
    return bool(s[name]) if name in s else "unknown"


def _request(kind: str, pid: str, picture: str) -> tuple[dict | None, list[str]]:
    """The exact request that would be sent, or why there is none. KeyError: no such deal."""
    if not flyer_reading.on():
        return None, ["Flyer reading is off in this window (GEP_SINGLE_FLYER_DEALS=1 and GEP_FLYER_READING=1)."]
    if not picture:
        return None, ["Look at the picture from read-prepare first, then give its fingerprint with --picture."]
    try:
        with db.looking():
            req, original = deals.reading_request(pid, picture)
    except (deals.DealError, posts.Conflict) as e:
        return None, [str(e)]
    except FileNotFoundError:
        return None, [NO_DATA]
    except (readonly.Busy, sqlite3.Error):
        return None, [DATA_BUSY]
    body = flyer_openai.read_body(req) if kind == "read" else flyer_openai.count_body(req)
    try:
        amount = ai_budget.authorise_reading(kind, flyer_openai.MODEL, body)
    except NoSafeBound as e:
        return None, [str(e)]
    why = flyer_openai.not_private_yet(picture)
    return {"kind": kind, "body": body, "amount": amount, "record": flyer_openai._record(kind, body, req, original)}, [why] if why else []


def _refusal(fn, *a) -> list[str]:
    try:
        fn(*a)
    except BudgetRefused as e:
        return [e.message]
    return []


def _money(c, purpose, amount) -> list[str]:
    return _refusal(ai_budget.check, c, "pilot", purpose, amount)


def _item(c, i) -> tuple[list[str], list[str]]:
    """(to prepare, not permitted) for one entry of the approved list, when no request was named."""
    if not isinstance(i, dict):
        return [], ["An entry of the approved list cannot be read."]
    kind = i.get("kind")
    if kind in ("count", "read"):
        return [NAME_IT.format(kind=kind)], [] if ai_budget.READING_APPROVED is True else [ai_jobs.PROVISIONAL]
    forbidden = [ai_jobs.CREATIVE_LOCK] if (kind in ("recipe", "clean") or ai_jobs._creative(i.get("target"))) and ai_budget.CREATIVE_APPROVED is not True else []
    todo = _money(c, i.get("purpose"), i.get("max_micro"))
    if ai_jobs.attempted_key(c, ai_jobs.record_key(str(i.get("mode")), str(i.get("endpoint")), {"payload_sha256": i.get("payload_sha256")})):
        todo.append("This approved request was already sent once.")
    return todo, forbidden


def report(s: dict, kind: str | None = None, pid: str = "", picture: str = "") -> dict:
    m = openai_api.PILOT_MANIFEST
    items = m.get("items") if isinstance(m, dict) and isinstance(m.get("items"), list) else []
    key = "environment key (refused)" if os.environ.get("GEP_OPENAI_API_KEY") else secrets.openai_key_state()
    req, prepare = _request(kind, pid, picture) if kind else (None, [])
    if not s:
        prepare = [DATA_BUSY] + prepare
    out = {"asked_about": f"{kind} {pid}" if kind else "the approved list in general", "phone_mode": config.PHONE_MODE,
           "live_authorised_in_code": openai_api.LIVE_AUTHORISED,
           "pilot_manifest": {"id": m.get("id"), "items": [i.get("name") if isinstance(i, dict) else None for i in items]} if isinstance(m, dict) else None,
           "live_setting": switch(s, "openai_live"), "live_env": os.environ.get("GEP_OPENAI_LIVE") == "1", "key": key,
           "spending_enabled": switch(s, "openai_enabled"), "flyer_reading_amounts_approved": ai_budget.READING_APPROVED,
           "creative_amounts_approved": ai_budget.CREATIVE_APPROVED, "collecting_permitted_in_code": openai_api.may_collect(),
           "flyer_reading_switches": flyer_reading.on()}
    if req:
        out["request"] = {k: req["record"][k] for k in ("payload_sha256", "picture", "model", "prompt_version")} | \
            {"endpoint": flyer_openai.ENDPOINT[kind], "hold": ai_budget.usd(req["amount"])}

    def look(c):
        led, todo, forbidden, digest = ai_budget.describe(c), [], [], None
        if led["state"] != "ok":
            return led, [led["detail"]], [], None, {}
        t, froze = ai_budget.totals(c), ai_budget.frozen(c)
        n = ai_budget._sum(c, "SELECT COUNT(*) FROM ai_spend WHERE envelope='pilot' AND state IN ('reserved','submitted','unresolved')")
        left = max(0, ai_budget.PILOT - t["pilot"])
        money = {"frozen": froze, "pilot_used": ai_budget.usd(t["pilot"]), "pilot_left": ai_budget.usd(left),
                 "month_committed": ai_budget.usd(t["committed"]), "open_pilot_items": n}
        if led["kind"] == "live":
            digest = ai_budget.verify_live(c)
        else:
            todo.append(led["detail"])
        if froze:
            todo.append(f"Spending is frozen: {froze.get('reason')}.")
        if n:
            todo.append("A pilot request is still open; it must be reconciled first.")
        if not left:
            todo.append("The pilot allowance is used up.")
        if req:
            if not froze:
                todo += _money(c, "writing", req["amount"])
            todo += _refusal(flyer_openai.guard, c, req["record"])
        elif not kind and items:
            each = [_item(c, i) for i in items]
            if not any(a == b == [] for a, b in each):                   # nothing on the list could go: say why
                todo += [x for a, _ in each for x in a]
                forbidden += [x for _, b in each for x in b]
        return led, todo, forbidden, digest, money
    try:
        led, todo, forbidden, digest, money = ai_budget.inspect(look)
    except ai_budget.LedgerMissing:
        led, todo, forbidden, digest, money = dict(ai_budget.NO_LEDGER), [ai_budget.NO_LEDGER["detail"]], [], None, {}
    except BudgetRefused as e:
        led, todo, forbidden, digest, money = {"state": "untrusted", "kind": None, "detail": e.message}, [e.message], [], None, {}
    prepare += todo
    no_key = None if key.startswith("stored, not") else openai_api.NO_KEY if key == "missing" else f"The OpenAI key: {key}."
    # Without a trusted ledger its fingerprint is unknown; that is already said above, so it is not said twice.
    locks = list(openai_api.live_blockers(s, "dispatch", lambda: no_key, lambda: digest or (m or {}).get("identity")))
    if not s.get("openai_enabled"):
        locks.append("New OpenAI spending is switched off (enable).")
    if kind and ai_budget.READING_APPROVED is not True:
        locks.append(ai_jobs.PROVISIONAL)
    if req and items:
        locks += _refusal(ai_jobs.covering_item, items, kind, "standard", flyer_openai.ENDPOINT[kind], flyer_openai.MODEL, "writing", "pilot",
                          req["body"], req["amount"])
    prepare, locks = list(dict.fromkeys(prepare)), list(dict.fromkeys(locks + forbidden))
    return out | {"ledger": led} | money | {
        "offline_ready": not prepare, "to_prepare": prepare, "permission_to_dispatch": not locks, "not_permitted": locks,
        "dispatch_possible": not prepare and not locks, "blocking": prepare + locks,
        "note": "Nothing was sent or changed. The app cannot know whether a person really looked at the picture, whether the key works or what "
                "OpenAI will bill. Every condition is checked again at the moment of sending."}
