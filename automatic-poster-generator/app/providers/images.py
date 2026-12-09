"""Pluggable background-image providers.

* LocalTemplateProvider – always available, free, offline: the app's drawn backgrounds.
* CloudflareProvider    – OPTIONAL. Cloudflare Workers AI, model
  @cf/black-forest-labs/flux-1-schnell (checked in Cloudflare's docs on 9 Dec 2026:
  available on the Workers Free plan, which includes 10,000 "neurons" per day; one
  1024x1024 image at the default 4 steps is roughly 58 neurons). Free quotas and
  model availability can change; the app never upgrades a plan or adds billing.

Only a short, generic art prompt is ever sent. No names, contacts, logos, QR codes,
developer material or customer data leave the laptop.
"""
from __future__ import annotations

import base64
import hashlib
import io
import threading
from datetime import datetime, timezone

import httpx
from PIL import Image

from .. import db, storage
from . import secrets

CF_MODEL = "@cf/black-forest-labs/flux-1-schnell"
CF_URL = "https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/" + CF_MODEL

TRANSPORT: httpx.BaseTransport | None = None  # tests inject a MockTransport


class ProviderError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class LocalTemplateProvider:
    id = "local"
    name = "Built-in drawn backgrounds"

    def available(self) -> tuple[bool, str]:
        return True, "Always available"


class CloudflareProvider:
    id = "cloudflare"
    name = "Cloudflare Workers AI (optional, free plan)"

    def __init__(self, creds: dict | None = None, timeout: float = 60.0):
        self.creds = creds if creds is not None else secrets.load()
        self.timeout = timeout

    def available(self) -> tuple[bool, str]:
        if not self.creds:
            return False, "Not set up. A family member can enable it in Settings on the laptop."
        return True, "Configured"

    def generate(self, prompt: str, seed: int | None = None) -> bytes:
        if not self.creds:
            raise ProviderError("not_configured", "AI backgrounds are not set up on this laptop.")
        url = CF_URL.format(account=self.creds["account_id"])
        payload = {"prompt": prompt[:2000], "steps": 4}
        if seed is not None:
            payload["seed"] = int(seed)
        try:
            with httpx.Client(timeout=self.timeout, transport=TRANSPORT) as c:
                r = c.post(url, json=payload, headers={"Authorization": f"Bearer {self.creds['api_token']}"})
        except httpx.TimeoutException:
            raise ProviderError("timeout", "The image service took too long. Your templates are still ready to use.")
        except httpx.HTTPError:
            raise ProviderError("network", "Could not reach the image service (no internet?). Templates still work.")
        try:
            data = r.json()
        except ValueError:
            data = None
        if r.status_code == 429 or _mentions_quota(data):
            raise ProviderError("quota", "Today's free AI image allowance has been used up. Try again tomorrow; templates still work.")
        if r.status_code in (401, 403):
            raise ProviderError("auth", "The Cloudflare token was refused. Ask your family helper to check it in Settings.")
        if r.status_code >= 400 or not isinstance(data, dict) or not data.get("success", True):
            raise ProviderError("http_error", f"The image service returned an error ({r.status_code}). Templates still work.")
        result = data.get("result") if isinstance(data.get("result"), dict) else data
        b64 = (result or {}).get("image")
        if not isinstance(b64, str) or len(b64) < 100:
            raise ProviderError("bad_response", "The image service sent back something unexpected. Templates still work.")
        try:
            raw = base64.b64decode(b64, validate=True)
            im = Image.open(io.BytesIO(raw))
            im.verify()
        except Exception:
            raise ProviderError("bad_response", "The image service sent back an unreadable picture. Templates still work.")
        return raw


def _mentions_quota(data) -> bool:
    if not isinstance(data, dict):
        return False
    for e in data.get("errors") or []:
        msg = str(e.get("message", "")).lower() if isinstance(e, dict) else str(e).lower()
        code = e.get("code") if isinstance(e, dict) else None
        if code in (4006, 3036) or "allocation" in msg or "neuron" in msg or "quota" in msg or "limit" in msg:
            return True
    return False


# ------------------------------------------------------------------- guard rails

_inflight: set[str] = set()
_inflight_lock = threading.Lock()
_one_at_a_time = threading.Semaphore(1)

STYLE = ("illustrative digital painting, soft natural light, elegant, calm, uncluttered upper third for a headline, "
         "no text, no letters, no numbers, no logos, no watermark, no recognisable faces, not a real specific building")

CATEGORY_ART = {
    "company": "a modern Gulf city skyline at golden hour seen across calm water",
    "education": "a calm architectural interior with arches and soft daylight, minimal",
    "location": "a palm-lined waterfront promenade in a modern Gulf city at sunset",
    "market": "an abstract view of modern towers at dusk with soft bokeh lights",
    "news": "a wide modern Gulf city skyline at dusk with soft lights",
    "developer": "a calm modern residential waterfront at sunset",
}


def build_prompt(category: str | None, art: str | None = None) -> str:
    subject = (art or CATEGORY_ART.get(category or "", CATEGORY_ART["company"])).strip()
    return f"{subject}, {STYLE}"


def today_count() -> int:
    day = datetime.now(timezone.utc).date().isoformat()
    r = db.one("SELECT COUNT(*) AS n FROM ai_usage WHERE day=?", (day,))
    return int(r["n"]) if r else 0


def status(settings: dict) -> dict:
    ok, why = CloudflareProvider().available()
    cap = int(settings.get("ai_daily_cap", 8))
    used = today_count()
    return {"enabled": ok, "reason": why, "daily_cap": cap, "used_today": used,
            "remaining_today": max(0, cap - used), "max_per_action": int(settings.get("ai_max_per_action", 4)),
            "auto": bool(settings.get("ai_auto_generate")), "model": CF_MODEL,
            "secret": secrets.public_status()}


def generate_backgrounds(settings: dict, *, key: str, category: str | None, art: str | None, count: int = 1,
                         provider: CloudflareProvider | None = None) -> dict:
    """Server-side guarded generation. Returns {"assets": [...], "error": {...}|None}."""
    provider = provider or CloudflareProvider()
    ok, why = provider.available()
    if not ok:
        return {"assets": [], "error": {"code": "not_configured", "message": why}}
    cap = int(settings.get("ai_daily_cap", 8))
    count = max(1, min(int(count), int(settings.get("ai_max_per_action", 4))))
    with _inflight_lock:
        if key in _inflight:
            return {"assets": [], "error": {"code": "busy", "message": "Already making a picture for this idea. Please wait."}}
        _inflight.add(key)
    try:
        if not _one_at_a_time.acquire(timeout=1):
            return {"assets": [], "error": {"code": "busy", "message": "Another picture is being made. Please wait a moment."}}
        try:
            prompt = build_prompt(category, art)
            made = []
            for i in range(count):
                if today_count() >= cap:
                    err = {"code": "cap_reached", "message": f"Daily limit reached ({cap} AI pictures). "
                                                             "Templates still work; try again tomorrow."}
                    return {"assets": made, "error": err}
                seed = int(hashlib.sha1(f"{key}-{datetime.now().isoformat()}-{i}".encode()).hexdigest()[:7], 16)
                phash = hashlib.sha1(prompt.encode()).hexdigest()[:12]
                db.insert("ai_usage", {"day": datetime.now(timezone.utc).date().isoformat(),
                                       "created_at": db.now_iso(), "status": "attempt", "prompt_hash": phash})
                try:
                    raw = provider.generate(prompt, seed)
                except ProviderError as e:
                    # no automatic retry: report and stop
                    return {"assets": made, "error": {"code": e.code, "message": e.message}}
                im = storage.read_upload(raw)
                a = storage.save_asset(im, "ai", source="Cloudflare Workers AI – " + CF_MODEL,
                                       license="Generated image; check Cloudflare and Black Forest Labs terms",
                                       permission=True, prompt=prompt, label="AI background (illustrative)")
                made.append(a)
            return {"assets": made, "error": None}
        finally:
            _one_at_a_time.release()
    finally:
        with _inflight_lock:
            _inflight.discard(key)
