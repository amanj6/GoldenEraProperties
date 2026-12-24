"""Milestone 1A: a small OpenAI HTTP client (Batch, Files, Images, Responses) for the laptop only.

MOCK-ONLY. Authorised live spend is USD 0, so ``LIVE_AUTHORISED`` is False and every request that
is not sent to an injected ``httpx.MockTransport`` is refused before any connection is made,
whatever the key or switches say. There is no global unlock: a later, separately authorised
pilot needs a reviewed commit that sets ``LIVE_AUTHORISED`` *and* ``PILOT_MANIFEST`` (the exact
approved requests, bound to one trusted live ledger and installation). Live work then still
needs all of:
  * the laptop setting ``openai_live`` = true (``openai_trial.py live-on`` / ``live-off``),
  * the environment variable ``GEP_OPENAI_LIVE=1`` (this shell only),
  * the project key stored with ``set-key`` (an environment key is refused for live work),
  * the trusted live ledger whose identity matches the manifest,
  * for a flyer (count or reading): approved amounts (``ai_budget.READING_APPROVED``, now False), and
  * not phone mode.
A ``recover`` client (resume, cancel, art-recover --retrieve) may only look up, retrieve or cancel existing jobs; it can
never upload, create a batch or send a request. It has a permission of its own, ``RETRIEVAL_IDENTITY``, so that finished
work can be collected after every permission to send was withdrawn. These constants are read when a window starts: to stop a
window that is already open, use the app's own switch, live-off or a freeze (asked again before every send), or close it.

Error meaning for spending (callers decide what to do with the reservation):
  * ``refused``   a definite rejection (400/401/403/404/422, or an explicit spend-limit or
                  quota signal) of a *create* request: it never ran, not billed.
  * ``ambiguous`` everything else, including 408, 409, 425, generic 429 rate limits, 5xx,
                  timeouts and dropped connections: it may have run, so it may be billed.
  * ``freeze``    an explicit key, project or organisation spend-limit (or quota) signal, at
                  submission or retrieval. A generic rate limit never freezes.
A refusal while *reading* (retrieving a batch or a file) says nothing about billing.
"""
from __future__ import annotations

import json
import os
import re

import httpx

from .. import config
from . import secrets

LIVE_AUTHORISED = False          # USD 0 authorised. Change only with the owner's written approval.
# The exact approved pilot requests (B2 only, in a reviewed commit). None or an empty "items"
# list means nothing may be sent. Shape:
#   {"id": str, "identity": <ai_budget.verify_live() digest>, "items": [
#       {"name", "envelope": "pilot", "purpose", "kind", "mode", "endpoint", "model",
#        "payload_sha256", "source_sha256" (edits), "count": 1, "max_micro": int}, ...]}
# Never put a key or a raw installation id here.
PILOT_MANIFEST: dict | None = None
# Permission to collect (never to ask for) what this one ledger already asked for: its full fingerprint (ledger-identity), in a
# reviewed commit. It allows no upload, no new request and no spending, also together with anything else on this page. (Permission
# to send, above, includes collecting what was sent, for the same ledger. It never works the other way round.)
RETRIEVAL_IDENTITY: str | None = None
BASE_URL = "https://api.openai.com"
TRANSPORT: httpx.BaseTransport | None = None     # tests inject a MockTransport
TIMEOUT = 60.0
READING_TIMEOUT = httpx.Timeout(60.0, read=600.0)      # one long wait instead of a second paid request

SPEND_LIMIT_CODES = {"api_key_spend_limit_exceeded", "project_spend_limit_exceeded",
                     "organization_spend_limit_exceeded", "insufficient_quota", "billing_hard_limit_reached",
                     "credit_balance_exhausted", "organization_usage_limit_exceeded"}


DEFINITE_REJECTIONS = {400, 401, 403, 404, 422}
OWN_CODES = {"timeout", "network", "server", "bad_response", "unexpected"}

# What may be kept about a refused flyer request: the HTTP status, one of OUR OWN field names and one of these fixed reasons.
# OpenAI's words, and anything that is not on these lists, are dropped. The reason names are unverified; an unknown one is lost.
OUR_FIELDS = {"model", "instructions", "input", "input.role", "input.content", "input.content.type", "input.content.text",
              "input.content.image_url", "input.content.detail", "reasoning", "reasoning.effort", "text", "text.format",
              "text.format.type", "text.format.name", "text.format.strict", "text.format.schema", "max_output_tokens",
              "service_tier", "prompt_cache_options", "prompt_cache_options.mode", "store"}
REASONS = {"unknown_parameter", "unsupported_parameter", "unsupported_value", "invalid_value", "invalid_type",
           "missing_required_parameter", "model_not_found", "invalid_api_key", "rate_limit_exceeded"}


def our_field(param) -> str | None:
    """The field of ours that OpenAI pointed at (or the nearest one around it), always in our own spelling."""
    if not isinstance(param, str) or len(param) > 200:
        return None
    parts = [x for x in re.sub(r"\[\d{1,3}\]", "", param).split(".") if not re.fullmatch(r"[0-9]{1,3}", x)]
    if parts[:1] and parts[0] not in OUR_FIELDS:
        return None
    return next((f for n in range(len(parts), 0, -1) for f in OUR_FIELDS if f == ".".join(parts[:n])), None)


def quiet(e: "ApiError") -> "ApiError":
    """The same outcome in fixed words only: OpenAI's own text could repeat what was sent."""
    code = e.code if e.code in SPEND_LIMIT_CODES | OWN_CODES else ("spend_limit" if e.freeze else f"http_{e.status}")
    return ApiError(code, "OpenAI did not give a usable answer.", e.status, refused=e.refused, ambiguous=e.ambiguous, freeze=e.freeze,
                    field=e.field, reason=e.reason)


def is_spend_limit(err) -> bool:
    """An explicit key, project or organisation spend-limit (or quota) signal. A generic rate
    limit is not one."""
    if not isinstance(err, dict):
        return False
    return str(err.get("code")) in SPEND_LIMIT_CODES or str(err.get("type")) in SPEND_LIMIT_CODES


class LiveRefused(Exception):
    """No request was made: live OpenAI work is not allowed here."""


class ApiError(Exception):
    def __init__(self, code: str, message: str, status: int | None = None, *, refused: bool = False,
                 ambiguous: bool = False, freeze: bool = False, field: str | None = None, reason: str | None = None):
        super().__init__(message)
        self.field, self.reason = field, reason              # only ever from OUR_FIELDS and REASONS
        self.code, self.message, self.status = code, message, status
        self.refused, self.ambiguous, self.freeze = refused, ambiguous, freeze


def live_blockers(settings: dict | None, purpose: str, no_key, identity):
    """Every live condition that is not met, in order. The one list for sending (which stops at the first) and for preflight
    (which names them all). ``no_key()`` says why there is no usable key, or None; ``identity()`` is the ledger's fingerprint."""
    from .. import ai_budget
    if config.PHONE_MODE:
        yield "OpenAI is never used from the phone."
    collect = purpose == "recover" and may_collect()
    if not LIVE_AUTHORISED and not collect:
        yield "Live OpenAI work is not authorised (USD 0). Nothing was sent."
    if not (settings or {}).get("openai_live"):
        yield "The laptop setting for live OpenAI work is off."
    if os.environ.get("GEP_OPENAI_LIVE") != "1":
        yield "GEP_OPENAI_LIVE=1 is not set."
    if os.environ.get("GEP_OPENAI_API_KEY"):
        yield "A key in the environment is never used for live work; store it with set-key."
    why = no_key()
    if why:
        yield why
    m = {"identity": RETRIEVAL_IDENTITY} if collect else PILOT_MANIFEST
    if not isinstance(m, dict) or not m.get("identity"):
        yield "There is no reviewed pilot approval, so nothing may be sent."
        return
    if purpose == "dispatch" and not m.get("items"):
        yield "The approved pilot list is empty, so nothing may be sent."
    try:
        digest = identity()
    except ai_budget.BudgetRefused as e:
        yield e.message
        return
    if digest != m.get("identity"):
        yield "The pilot approval belongs to another ledger or installation, so nothing may be sent."


def may_collect() -> bool:
    return isinstance(RETRIEVAL_IDENTITY, str) and bool(RETRIEVAL_IDENTITY)


NO_KEY = "No OpenAI key is set up on this laptop."


def live_gate(settings: dict | None, purpose: str = "dispatch", c=None) -> tuple[bool, str]:
    """Every live condition, checked again before each upload, batch creation or request. ``c``: the caller's transaction."""
    from .. import ai_budget
    why = next(live_blockers(settings, purpose, lambda: None if secrets.load_openai_key() else NO_KEY, lambda: ai_budget.verify_live(c)), None)
    return why is None, why or "Live"


class Client:
    def __init__(self, settings: dict | None = None, transport: httpx.BaseTransport | None = None,
                 purpose: str = "dispatch"):
        t = transport if transport is not None else TRANSPORT
        if config.PHONE_MODE:
            raise LiveRefused("OpenAI is never used from the phone.")
        if purpose not in ("dispatch", "recover"):
            raise LiveRefused("Unknown client purpose.")
        self.purpose = purpose
        self.mock = isinstance(t, httpx.MockTransport)
        if not self.mock:
            ok, why = live_gate(settings, purpose)
            if not ok or not (LIVE_AUTHORISED or (purpose == "recover" and may_collect())):       # belt and braces: fail closed
                raise LiveRefused(why)
        self.transport = t
        self.key = "mock-key-not-a-secret" if self.mock else secrets.load_openai_key()

    def _call(self, method: str, path: str, *, json_body=None, files=None, data=None, read: bool = False,
              timeout=TIMEOUT, request_id: str | None = None):
        if method != "GET" and not (method == "POST" and re.fullmatch(r"/v1/batches/[A-Za-z0-9_-]+/cancel", path)):
            self._sends()                              # whatever way it is called: collecting never sends
        try:
            with httpx.Client(base_url=BASE_URL, timeout=timeout, transport=self.transport) as c:
                r = c.request(method, path, json=json_body, files=files, data=data,
                              headers={"Authorization": f"Bearer {self.key}"} | ({"X-Client-Request-Id": request_id} if request_id else {}))
        except httpx.TimeoutException:
            raise ApiError("timeout", "OpenAI did not answer in time.", ambiguous=True)
        except httpx.TransportError:
            raise ApiError("network", "The connection to OpenAI failed.", ambiguous=True)
        if r.status_code >= 500:
            raise ApiError("server", f"OpenAI server error {r.status_code}.", r.status_code, ambiguous=True)
        if r.status_code >= 400:
            try:
                err = r.json()
            except ValueError:
                err = {}
            err = err.get("error") if isinstance(err, dict) else {}
            err = err if isinstance(err, dict) else {}
            code = str(err.get("code") or err.get("type") or f"http_{r.status_code}")
            spend = is_spend_limit(err)
            # Only a definite rejection proves the request never ran. Timeouts (408), conflicts,
            # "too early", generic rate limits and anything else stay uncertain.
            definite = spend or r.status_code in DEFINITE_REJECTIONS
            raise ApiError(code, str(err.get("message") or f"OpenAI answered {r.status_code}."), r.status_code,
                           refused=definite, ambiguous=not definite, freeze=spend, field=our_field(err.get("param")),
                           reason=next((x for x in REASONS if x == err.get("code")), None))
        if read:
            return r.content
        try:
            return r.json()
        except ValueError:
            raise ApiError("bad_response", "OpenAI's answer could not be read.", r.status_code, ambiguous=True)

    def _sends(self) -> None:
        if self.purpose != "dispatch":
            raise LiveRefused("A recovery-only client never uploads, creates or sends anything.")

    # ---- Batch and Files
    def upload_batch_file(self, jsonl: bytes) -> dict:
        self._sends()
        return self._call("POST", "/v1/files", files={"file": ("batch.jsonl", jsonl, "application/jsonl")},
                          data={"purpose": "batch"})

    def create_batch(self, input_file_id: str, endpoint: str, metadata: dict) -> dict:
        self._sends()
        return self._call("POST", "/v1/batches", json_body={"input_file_id": input_file_id, "endpoint": endpoint,
                                                            "completion_window": "24h", "metadata": metadata})

    def get_batch(self, batch_id: str) -> dict:
        return self._call("GET", f"/v1/batches/{batch_id}")

    def cancel_batch(self, batch_id: str) -> dict:
        return self._call("POST", f"/v1/batches/{batch_id}/cancel")

    def list_batches(self, max_pages: int = 10) -> list[dict]:
        """Read-only listing, used to find a batch whose id was lost (matched by metadata)."""
        out, after = [], None
        for _ in range(max_pages):
            q = "/v1/batches?limit=100" + (f"&after={after}" if after else "")
            page = self._call("GET", q)
            out += page.get("data") or []
            if not page.get("has_more") or not out:
                break
            after = out[-1].get("id")
        return out

    def file_content(self, file_id: str) -> bytes:
        return self._call("GET", f"/v1/files/{file_id}/content", read=True)

    # ---- standard (synchronous) requests
    def image(self, endpoint: str, body: dict) -> dict:
        self._sends()
        return self._call("POST", endpoint, json_body=body)

    def response(self, body: dict) -> dict:
        self._sends()
        return self._call("POST", "/v1/responses", json_body=body)

    def flyer(self, endpoint: str, body: dict, request_id: str) -> dict:
        """One count or one reading of a flyer. The id is the ledger's own random item id, to find it on OpenAI's side."""
        self._sends()
        if endpoint not in ("/v1/responses", "/v1/responses/input_tokens"):
            raise LiveRefused("Not a flyer request.")
        return self._call("POST", endpoint, json_body=body, timeout=READING_TIMEOUT, request_id=request_id)


def jsonl(lines: list[dict]) -> bytes:
    return ("\n".join(json.dumps(x, ensure_ascii=False, sort_keys=True) for x in lines) + "\n").encode("utf-8")
