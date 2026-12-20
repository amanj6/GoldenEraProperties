"""Milestone 1A: the OpenAI spending ledger, prices and limits (mock-only until a live pilot is
separately authorised).

Everything is in one small SQLite file in config.ai_trial_dir(), outside DATA_DIR, so backups,
the phone snapshot, sync and restore never carry, roll back or lose it. Every command, browser
session and process opens its own connection and changes the ledger inside one
``BEGIN IMMEDIATE`` transaction, so two reservations can never both pass the same limit.

Money is integer micro-USD (1 USD = 1,000,000), always rounded up.

Limits (all enforced together on every new reservation):
* USD 13.50 internal ceiling for the billing month (UTC, like OpenAI's bill; separate from the
  Dubai content dates). "Committed" = settled this month + every open amount (reserved,
  submitted or unresolved) from ANY month, each counted exactly once.
* The unspent part of the USD 2.00 writing allocation is kept free from image work:
  protection = max(0, 2.00 - writing committed this month).
* Cumulative image pacing (monthly envelope only): image committed this month + new
  <= 11.50 x (UTC day of month / days in month).
* The manual pilot: USD 1.00 in total, cumulative for ever (never reset by a new month or by
  clearing a freeze), inside the monthly ceiling and writing protection, exempt from pacing only.
  A pilot request never falls back to the monthly envelope.
* A freeze (after an overage or a provider spend-limit answer) blocks all new paid work until the
  family clears it. Clearing it never changes a recorded amount.

Provider limits lag and can be exceeded; this ledger is a local safeguard, not a guarantee about
OpenAI's bill.
"""
from __future__ import annotations

import calendar
import json
import math
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from . import config

USD = 1_000_000
MONTHLY_BUDGET = 15 * USD                # OpenAI budget (for information)
CEILING = 13_500_000                     # internal authorisation ceiling per billing month
WRITING = 2 * USD                        # protected writing allocation
IMAGE_BUDGET = CEILING - WRITING         # 11.50: the pacing base for images
PILOT = 1 * USD                          # cumulative manual pilot allowance

OPEN = ("reserved", "submitted", "unresolved")
ENVELOPES = ("monthly", "pilot")
PURPOSES = ("image", "writing")

# ---------------------------------------------------------------- prices (pinned, unverified)
# US cents per 1M tokens, from OpenAI's pricing pages as read in the 20 Dec 2026 planning chat.
# NOT re-verified in this mock-only milestone: recheck the official pages before any live use.
# A model, mode, size or quality that is not listed has no safe bound and stays local.
IMAGE_MODELS = {
    "gpt-image-2.5-flare-2026-09-08": {
        "endpoints": ("/v1/images/generations", "/v1/images/edits"),
        "sizes": ("1024x1280",), "qualities": ("medium", "high"),
        "price": {"standard": {"text_in": 500, "image_in": 800, "out": 3000},
                  "batch": {"text_in": 250, "image_in": 400, "out": 1500}},
    },
}
TEXT_MODELS = {
    "gpt-6.1-terra": {"price": {"standard": {"in": 100, "out": 500}}},
}
# Risk allowances, NOT provider caps (OpenAI publishes no output cap or per-quality table).
# They change only by editing this file: never from samples, a pilot or live estimates.
IMAGE_OUTPUT_ALLOWANCE = 12_000          # output tokens per image request
IMAGE_INPUT_ALLOWANCE = 3_000            # input tokens per reference image (edits)
ESTIMATE_OUTPUT_TOKENS = 4_000           # typical scenario, for information only


class BudgetRefused(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class NoSafeBound(Exception):
    """No defensible maximum cost exists for this request, so it must stay local."""


def now() -> datetime:                    # tests replace this
    return datetime.now(timezone.utc)


def month_of(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m")


def usd(micro: int | None) -> str:
    return "USD " + f"{(micro or 0) / USD:.6f}".rstrip("0").rstrip(".") if micro else "USD 0"


def _cost(tokens: int, cents_per_m: int) -> int:
    """micro-USD, rounded up: cents per 1M tokens x tokens / 100."""
    return -(-int(tokens) * int(cents_per_m) // 100)


# ---------------------------------------------------------------- authorised maximum vs estimate

def _image_price(model: str, mode: str, endpoint: str, size: str, quality: str) -> dict:
    m = IMAGE_MODELS.get(model)
    if not m or mode not in m["price"] or endpoint not in m["endpoints"]:
        raise NoSafeBound(f"{model} ({mode}, {endpoint}) has no pinned price.")
    if size not in m["sizes"] or quality not in m["qualities"]:
        raise NoSafeBound(f"Size {size} / quality {quality} has no safe bound (auto, xhigh and max are never used).")
    return m["price"][mode]


def text_bytes(body: dict, drop: tuple[str, ...] = ()) -> int:
    """UTF-8 length of the whole serialised request (instructions, input, schema and settings).
    No token is shorter than one byte, so this is an upper bound on text tokens."""
    return len(json.dumps({k: v for k, v in body.items() if k not in drop},
                          ensure_ascii=False, sort_keys=True).encode("utf-8"))


def authorise_image(model: str, mode: str, endpoint: str, body: dict, n_images: int = 0) -> int:
    p = _image_price(model, mode, endpoint, str(body.get("size")), str(body.get("quality")))
    if int(body.get("n") or 1) != 1:
        raise NoSafeBound("Only one picture per request is allowed.")
    text = text_bytes(body, drop=("image", "images", "mask"))
    return (_cost(text, p["text_in"]) + _cost(IMAGE_INPUT_ALLOWANCE * n_images, p["image_in"])
            + _cost(IMAGE_OUTPUT_ALLOWANCE, p["out"]))


def estimate_image(model: str, mode: str, endpoint: str, body: dict, n_images: int = 0) -> int:
    """Information only: never enforced, never used to lower an authorisation."""
    p = _image_price(model, mode, endpoint, str(body.get("size")), str(body.get("quality")))
    words = len(str(body.get("prompt") or "").split())
    return (_cost(int(words * 1.4) + 20, p["text_in"]) + _cost(1_500 * n_images, p["image_in"])
            + _cost(ESTIMATE_OUTPUT_TOKENS, p["out"]))


def authorise_text(model: str, body: dict, mode: str = "standard") -> int:
    m = TEXT_MODELS.get(model)
    if not m or mode not in m["price"]:
        raise NoSafeBound(f"{model} ({mode}) has no pinned price.")
    max_out = body.get("max_output_tokens")
    if not isinstance(max_out, int) or max_out <= 0:
        raise NoSafeBound("A writing request needs max_output_tokens (it includes reasoning).")
    p = m["price"][mode]
    return _cost(text_bytes(body), p["in"]) + _cost(max_out, p["out"])


def _count(v) -> int | None:
    """A token count: a non-negative whole number (bools, floats, text and negatives are refused)."""
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None


def actual_image(model: str, mode: str, usage, n_images: int = 0) -> int | None:
    """Billed cost from a response's usage, or None when the accounting is missing, impossible or
    inconsistent; the caller then keeps the whole reservation unresolved. A missing image-token
    count is never priced as zero."""
    try:
        p = IMAGE_MODELS[model]["price"][mode]
    except KeyError:
        return None
    if not isinstance(usage, dict) or not isinstance(usage.get("input_tokens_details"), dict):
        return None
    det = usage["input_tokens_details"]
    total_in, out = _count(usage.get("input_tokens")), _count(usage.get("output_tokens"))
    text_in, image_in = _count(det.get("text_tokens")), _count(det.get("image_tokens"))
    if None in (total_in, out, text_in, image_in) or text_in + image_in != total_in:
        return None
    if n_images and image_in == 0:
        return None                      # an edit always sends a picture: zero image tokens is impossible
    if "total_tokens" in usage and _count(usage["total_tokens"]) != total_in + out:
        return None
    return _cost(text_in, p["text_in"]) + _cost(image_in, p["image_in"]) + _cost(out, p["out"])


def actual_text(model: str, mode: str, usage) -> int | None:
    try:
        p = TEXT_MODELS[model]["price"][mode]
    except KeyError:
        return None
    if not isinstance(usage, dict):
        return None
    total_in, out = _count(usage.get("input_tokens")), _count(usage.get("output_tokens"))
    if None in (total_in, out):
        return None
    reasoning = (usage.get("output_tokens_details") or {}).get("reasoning_tokens", 0)
    if _count(reasoning) is None or reasoning > out:
        return None
    if "total_tokens" in usage and _count(usage["total_tokens"]) != total_in + out:
        return None
    return _cost(total_in, p["in"]) + _cost(out, p["out"])


# ---------------------------------------------------------------- storage

SCHEMA = """
CREATE TABLE IF NOT EXISTS ai_spend (
    id TEXT PRIMARY KEY, envelope TEXT NOT NULL, purpose TEXT NOT NULL, label TEXT,
    estimate INTEGER DEFAULT 0, reserved INTEGER NOT NULL, actual INTEGER,
    state TEXT NOT NULL, opened_month TEXT NOT NULL, bill_month TEXT,
    usage TEXT, note TEXT DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS ai_spend_no_negative_insert BEFORE INSERT ON ai_spend
    WHEN NEW.reserved < 0 OR NEW.actual < 0 OR typeof(NEW.reserved) != 'integer'
    BEGIN SELECT RAISE(ABORT, 'negative or non-integer amount refused'); END;
CREATE TRIGGER IF NOT EXISTS ai_spend_no_negative_update BEFORE UPDATE ON ai_spend
    WHEN NEW.reserved < 0 OR NEW.actual < 0 OR typeof(NEW.reserved) != 'integer'
         OR (NEW.actual IS NOT NULL AND typeof(NEW.actual) != 'integer')
    BEGIN SELECT RAISE(ABORT, 'negative or non-integer amount refused'); END;
CREATE TABLE IF NOT EXISTS ai_state (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ai_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, kind TEXT NOT NULL,
    spend_id TEXT, detail TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS ai_jobs (
    id TEXT PRIMARY KEY, kind TEXT NOT NULL, mode TEXT NOT NULL, endpoint TEXT NOT NULL,
    model TEXT NOT NULL, status TEXT NOT NULL, batch_id TEXT, input_file_id TEXT,
    output_file_id TEXT, error_file_id TEXT, note TEXT DEFAULT '',
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ai_job_items (
    id TEXT PRIMARY KEY, job_id TEXT NOT NULL, custom_id TEXT NOT NULL UNIQUE,
    request_key TEXT NOT NULL, spend_id TEXT NOT NULL, target TEXT NOT NULL,
    target_version TEXT NOT NULL, status TEXT NOT NULL, body TEXT NOT NULL,
    note TEXT DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS ai_one_live_request ON ai_job_items(request_key)
    WHERE status != 'released';
CREATE TABLE IF NOT EXISTS ai_trial_results (
    id TEXT PRIMARY KEY, item_id TEXT UNIQUE, kind TEXT NOT NULL, target TEXT NOT NULL,
    target_version TEXT NOT NULL, mode TEXT, model TEXT, file TEXT, data TEXT DEFAULT '{}',
    stale INTEGER DEFAULT 0, created_at TEXT NOT NULL
);
"""


def db_path() -> Path:
    return config.ai_trial_dir() / "ledger.db"


def connect() -> sqlite3.Connection:
    p = db_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(str(p), timeout=30, isolation_level=None, check_same_thread=False)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA busy_timeout=30000")
    try:
        if c.execute("PRAGMA journal_mode").fetchone()[0].lower() != "wal":
            c.execute("PRAGMA journal_mode=WAL")
    except sqlite3.OperationalError:
        pass                       # another process is switching it at this moment; it persists
    c.executescript(SCHEMA)
    return c


@contextmanager
def tx() -> Iterator[sqlite3.Connection]:
    """One exclusive-for-writing transaction, shared by threads, sessions and processes."""
    c = connect()
    try:
        c.execute("BEGIN IMMEDIATE")
        try:
            yield c
            c.execute("COMMIT")
        except BaseException:
            c.execute("ROLLBACK")
            raise
    finally:
        c.close()


def read() -> sqlite3.Connection:
    return connect()


def _iso() -> str:
    return now().astimezone(timezone.utc).replace(microsecond=0).isoformat()


def event(c: sqlite3.Connection, kind: str, spend_id: str | None = None, detail: str = "") -> None:
    c.execute("INSERT INTO ai_events(at, kind, spend_id, detail) VALUES (?,?,?,?)", (_iso(), kind, spend_id, detail))


# ---------------------------------------------------------------- totals

def _sum(c, sql: str, params=()) -> int:
    return int(c.execute(sql, params).fetchone()[0] or 0)


def totals(c: sqlite3.Connection, month: str | None = None) -> dict:
    month = month or month_of(now())
    q_open = "SELECT SUM(reserved) FROM ai_spend WHERE state IN ('reserved','submitted','unresolved')"
    q_set = "SELECT SUM(actual) FROM ai_spend WHERE state='settled' AND bill_month=?"
    out = {"month": month,
           "settled": _sum(c, q_set, (month,)),
           "reserved": _sum(c, q_open.replace("IN ('reserved','submitted','unresolved')", "IN ('reserved','submitted')")),
           "unresolved": _sum(c, q_open.replace("IN ('reserved','submitted','unresolved')", "= 'unresolved'")),
           "image": _sum(c, q_set + " AND purpose='image'", (month,)) + _sum(c, q_open + " AND purpose='image'"),
           "writing": _sum(c, q_set + " AND purpose='writing'", (month,)) + _sum(c, q_open + " AND purpose='writing'"),
           "pilot": _sum(c, "SELECT SUM(actual) FROM ai_spend WHERE state='settled' AND envelope='pilot'")
                    + _sum(c, q_open + " AND envelope='pilot'")}
    out["committed"] = out["settled"] + out["reserved"] + out["unresolved"]
    out["writing_protection"] = max(0, WRITING - out["writing"])
    return out


def pacing_allowance(at: datetime | None = None) -> int:
    at = (at or now()).astimezone(timezone.utc)
    days = calendar.monthrange(at.year, at.month)[1]
    return -(-IMAGE_BUDGET * at.day // days)


def frozen(c: sqlite3.Connection) -> dict | None:
    r = c.execute("SELECT value FROM ai_state WHERE key='spend_frozen'").fetchone()
    v = json.loads(r[0]) if r else None
    return v if v and v.get("frozen") else None


def freeze(c: sqlite3.Connection, reason: str) -> None:
    if not frozen(c):
        c.execute("INSERT INTO ai_state(key, value) VALUES('spend_frozen', ?) ON CONFLICT(key) DO UPDATE "
                  "SET value=excluded.value", (json.dumps({"frozen": True, "reason": reason, "at": _iso()}),))
    event(c, "freeze", None, reason)


def clear_freeze(by: str = "family") -> dict:
    """Allows new paid work again. Never changes settled, reserved or unresolved amounts and never
    resets the pilot."""
    with tx() as c:
        was = frozen(c)
        c.execute("DELETE FROM ai_state WHERE key='spend_frozen'")
        event(c, "clear_freeze", None, f"{by}: {(was or {}).get('reason', 'not frozen')}")
        return totals(c)


# ---------------------------------------------------------------- lifecycle

def check(c: sqlite3.Connection, envelope: str, purpose: str, amount: int, settings: dict | None = None) -> None:
    """Raises BudgetRefused if this new amount would breach any limit. Run inside tx()."""
    if envelope not in ENVELOPES or purpose not in PURPOSES:
        raise BudgetRefused("bad_request", "Unknown budget envelope or purpose.")
    if not isinstance(amount, int) or amount <= 0:
        raise BudgetRefused("no_bound", "No safe maximum cost, so nothing paid is allowed.")
    if settings is not None and not settings.get("openai_enabled"):
        raise BudgetRefused("disabled", "New OpenAI spending is switched off. Reconciling still works.")
    f = frozen(c)
    if f:
        raise BudgetRefused("frozen", f"New OpenAI spending is frozen: {f.get('reason')}. "
                            "Reconcile first; clearing the freeze never erases what is owed.")
    t = totals(c)
    if t["committed"] + amount > CEILING:
        raise BudgetRefused("ceiling", f"This would pass the {usd(CEILING)} monthly ceiling "
                            f"({usd(t['committed'])} already committed).")
    if purpose == "image" and t["committed"] + amount + t["writing_protection"] > CEILING:
        raise BudgetRefused("writing_protected", f"The unspent writing allocation "
                            f"({usd(t['writing_protection'])}) is protected from image work.")
    if envelope == "pilot":
        if t["pilot"] + amount > PILOT:
            raise BudgetRefused("pilot", f"This would pass the {usd(PILOT)} pilot allowance "
                                f"({usd(t['pilot'])} already used or reserved). It never uses the monthly envelope.")
    elif purpose == "image":
        allow = pacing_allowance()
        if t["image"] + amount > allow:
            raise BudgetRefused("pacing", f"Image pacing allows {usd(allow)} by today "
                                f"({usd(t['image'])} already committed). Use the local design instead.")


def reserve(c: sqlite3.Connection, envelope: str, purpose: str, amount: int, label: str = "",
            estimate: int = 0, settings: dict | None = None) -> str:
    """Check every limit and record the reservation in the caller's tx(). Returns the spend id."""
    check(c, envelope, purpose, amount, settings)
    sid = uuid.uuid4().hex
    ts = _iso()
    c.execute("INSERT INTO ai_spend(id, envelope, purpose, label, estimate, reserved, state, opened_month, "
              "created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
              (sid, envelope, purpose, label, int(estimate), int(amount), "reserved", month_of(now()), ts, ts))
    event(c, "reserve", sid, f"{envelope}/{purpose} {usd(amount)} {label}")
    return sid


def _row(c, sid: str) -> sqlite3.Row:
    r = c.execute("SELECT * FROM ai_spend WHERE id=?", (sid,)).fetchone()
    if r is None:
        raise KeyError(sid)
    return r


def mark_submitted(c, sid: str) -> None:
    c.execute("UPDATE ai_spend SET state='submitted', updated_at=? WHERE id=? AND state='reserved'", (_iso(), sid))


def revive(c, sid: str, reason: str) -> bool:
    """A job thought lost has a confirmed batch id after all: its still-unresolved amount becomes
    submitted again (same amount, counted once). A family reconciliation is never undone."""
    cur = c.execute("UPDATE ai_spend SET state='submitted', updated_at=? WHERE id=? AND state='unresolved' "
                    "AND note NOT LIKE '%family%'", (_iso(), sid))
    if cur.rowcount:
        event(c, "revive", sid, reason)
    return bool(cur.rowcount)


def settle(c, sid: str, actual: int, usage=None, note: str = "") -> bool:
    """Record the billed amount exactly (never clamped). Returns False if it was already settled.
    An overage is kept in full and freezes new paid work."""
    r = _row(c, sid)
    if r["state"] == "settled":
        return False
    if r["state"] == "released":
        raise BudgetRefused("released", "This reservation was released as unbilled; it cannot be settled now.")
    if _count(actual) is None:
        raise BudgetRefused("bad_amount", "A settled amount must be a whole, non-negative number of micro-USD.")
    c.execute("UPDATE ai_spend SET state='settled', actual=?, bill_month=?, usage=?, note=?, updated_at=? WHERE id=?",
              (actual, month_of(now()), json.dumps(usage) if usage is not None else None,
               (r["note"] + " " + note).strip(), _iso(), sid))
    event(c, "settle", sid, usd(actual))
    if actual > r["reserved"]:
        event(c, "overage", sid, f"actual {usd(actual)} > reserved {usd(r['reserved'])}")
        freeze(c, f"actual cost {usd(actual)} was above its {usd(r['reserved'])} reservation; please reconcile")
    t = totals(c)
    if t["committed"] > CEILING or t["pilot"] > PILOT:
        freeze(c, "spending passed an internal limit; please reconcile")
    return True


def release(c, sid: str, reason: str) -> None:
    """Only for work confirmed unbilled (refused before it could run, or reported expired or
    cancelled without output)."""
    r = _row(c, sid)
    if r["state"] == "settled":
        raise BudgetRefused("settled", "Settled spending is never released.")
    c.execute("UPDATE ai_spend SET state='released', actual=0, note=?, updated_at=? WHERE id=?",
              ((r["note"] + " " + reason).strip(), _iso(), sid))
    event(c, "release", sid, reason)


def mark_unresolved(c, sid: str, reason: str) -> None:
    """Outcome unknown: the whole reservation stays counted, in every month, until reconciled."""
    r = _row(c, sid)
    if r["state"] in ("settled", "released"):
        return
    c.execute("UPDATE ai_spend SET state='unresolved', note=?, updated_at=? WHERE id=?",
              ((r["note"] + " " + reason).strip(), _iso(), sid))
    event(c, "unresolved", sid, reason)


def reconcile_manually(sid: str, actual: int | None, confirmed_unbilled: bool = False, note: str = "") -> dict:
    """The family's reconciliation of an unresolved amount from the OpenAI usage page: either the
    billed amount, or a confirmation that nothing was billed. Allowed while spending is disabled
    or frozen."""
    with tx() as c:
        r = _row(c, sid)
        if r["state"] != "unresolved":
            raise BudgetRefused("not_unresolved", "Only an unresolved amount can be reconciled by hand.")
        if confirmed_unbilled and actual is not None:
            raise BudgetRefused("bad_request", "Give either the billed amount or 'not billed', not both.")
        if confirmed_unbilled:
            release(c, sid, "family confirmed unbilled. " + note)
        elif _count(actual) is None:
            raise BudgetRefused("bad_request", "Enter the billed amount (zero or more), or confirm it was not billed.")
        else:
            settle(c, sid, actual, None, "family reconciled. " + note)
        return dict(_row(c, sid))


def status() -> dict:
    c = read()
    try:
        t = totals(c)
        t.update({"ceiling": CEILING, "pilot_limit": PILOT, "writing_allocation": WRITING,
                  "pacing_allowance": pacing_allowance(), "frozen": frozen(c),
                  "available": max(0, CEILING - t["committed"]),
                  "pilot_available": max(0, PILOT - t["pilot"]),
                  "recent": [dict(r) for r in c.execute(
                      "SELECT id, envelope, purpose, label, reserved, actual, state, bill_month, updated_at "
                      "FROM ai_spend ORDER BY updated_at DESC, rowid DESC LIMIT 10")]})
        return t
    finally:
        c.close()
