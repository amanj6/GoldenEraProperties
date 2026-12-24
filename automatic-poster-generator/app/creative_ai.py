"""Asking for artwork and design suggestions (Milestone 2C). Only ``scripts/openai_trial.py`` uses this file; no web
address, button or setting does.

NOTHING HERE CAN SEND ANYTHING in the delivered app: live work is refused in code (``LIVE_AUTHORISED``,
``PILOT_MANIFEST``) and again because these requests are not approved (``ai_budget.CREATIVE_APPROVED``). Only the offline
stand-in answers. The model names, amounts and request formats are those of the earlier offline work; none of them is
approved or known to be right for this purpose.

* ``approval``  works out the exact entry for the reviewed approval list; it asks nobody and opens nothing
* ``recover``   finishes what was already asked for. It never sends, and contacts OpenAI only when told and allowed to
* Every request goes through the existing ledger, reservations, job handling and recovery (ai_budget, ai_jobs).
* What a picture is (role, theme, palette, shape, wording version) is its identity. The same one is never asked for twice.
  No advert, caption, contact, price, code, layout, tick or date can lead to a new request, because none is part of it.
* A design suggestion is asked for with which details exist and roughly how long they are; never with names, prices or
  any other wording, and never with a picture.
"""
from __future__ import annotations

import json

import httpx

from . import ai_budget, ai_jobs, ai_trial, config, creative, creative_box, db, flyer_openai
from .ai_budget import BudgetRefused, NoSafeBound
from .creative import ART, SCENE
from .providers import openai_api

VERSION = "creative-1"
TEXT_MODEL = "gpt-6.1-terra"
NOT_APPROVED = ai_jobs.CREATIVE_LOCK

_LOOK = {"geometric": "thin interlocking geometric lines", "marble": "soft marble veins", "waves": "thin flowing parallel lines",
         "rays": "fine straight rays from one corner", "mosaic": "small plain mosaic tiles"}
_SCENE = {"keys": "a set of plain door keys on a wooden table, close up", "planning": "a closed notebook, a pencil and a cup of coffee on a plain desk",
          "sunrise": "a soft sunrise sky over a calm, empty horizon", "moving": "a few closed cardboard moving boxes against a plain wall"}
_COLOURS = {"navy_gold": "deep navy and muted gold", "ivory_ink": "ivory and dark ink with muted gold", "slate_cream": "slate grey, cream and muted gold",
            "sand_charcoal": "sand, charcoal and muted gold", "burgundy_cream": "burgundy, cream and muted gold", "charcoal_gold": "charcoal and muted gold"}


def prompt(role: str, theme: str, palette: str) -> str:
    """Made only from the lists above."""
    if role == ART:
        return (f"Abstract decorative background: {_LOOK[theme]}, in {_COLOURS[palette]}. Flat, quiet, low contrast, evenly spread. Pattern only: no "
                "buildings, skyline, rooms, water, plants, landscape, maps, people or objects. No words, letters, numbers, logos or codes.")
    return (f"Simple illustrative picture: {_SCENE[theme]}, in {_COLOURS[palette]}. General and unspecific: no recognisable place, building, landmark, "
            "brand or person. No words, letters, numbers, logos or codes. Calm space in the lower half.")


def _mock(transport) -> bool:
    return isinstance(transport if transport is not None else openai_api.TRANSPORT, httpx.MockTransport)


def _stop(code: str, reason: str) -> dict:
    return ai_jobs._fallback(code, reason) | {"sent": False}


def _refused(transport) -> dict | None:
    if not creative.on():
        return _stop("off", "The new designs are switched off, so nothing was asked for.")
    if not _mock(transport) and ai_budget.CREATIVE_APPROVED is not True:
        return _stop("not_approved", NOT_APPROVED)
    return None


def _spec(role: str, theme: str, palette: str, variant: int) -> dict:
    return {"target": f"creative:{role}:{theme}:{palette}:{variant}", "target_version": VERSION, "prompt": prompt(role, theme, palette)}


def approval(role: str, theme: str, palette: str, mode: str) -> dict:
    """The entry that a reviewed approval would have to contain for exactly this artwork, and the request itself to look at.
    Pure arithmetic from the same code that sends: no ledger, settings, key, file or network. It approves nothing."""
    if role not in (ART, SCENE) or theme not in creative.THEMES[role] or palette not in _COLOURS:
        raise creative.CreativeError("This is not a kind of artwork the app keeps.")
    if mode not in ("batch", "standard"):
        raise creative.CreativeError("Say how it would be sent: --mode batch or --mode standard. Each needs an approval of its own.")
    spec = _spec(role, theme, palette, 1)
    endpoint, (p,) = ai_jobs._prepare("generate", mode, [spec], ai_jobs.BATCH_IMAGE_MODEL, "medium")
    entry = {"name": f"artwork-{theme}-{palette}-{mode}", "envelope": "pilot", "purpose": "image", "kind": "generate", "mode": mode, "endpoint": endpoint,
             "model": ai_jobs.BATCH_IMAGE_MODEL, "target": spec["target"], "target_version": VERSION, "payload_sha256": ai_jobs.payload_digest(p["body"]),
             "count": 1, "max_micro": p["authorised"]}
    return {"entry": entry, "reservation": ai_budget.usd(p["authorised"]), "typical": ai_budget.usd(p["estimate"]), "request": p["body"],
            "note": "Nothing was sent, reserved or approved. Model, prices and format are unverified, and the reservation is our own allowance, not a "
                    "maximum that OpenAI promises. An approval also needs the ledger's fingerprint (ledger-identity)."}


def ask_picture(role: str, theme: str, palette: str, *, variant: int = 1, settings: dict | None = None, transport=None, batch: bool = True) -> dict:
    """One artwork, unless it already exists, waits, was turned down or is still open."""
    if role not in (ART, SCENE) or theme not in creative.THEMES[role] or palette not in _COLOURS or not isinstance(variant, int) or not 1 <= variant <= 9:
        return _stop("unknown", "This is not a kind of artwork the app keeps.")
    key = creative.art_key(role, theme, palette, "tall", VERSION, variant)
    have = creative.find(key)
    if have and not (have["meta"] or {}).get("withdrawn_at"):
        return {"ok": True, "sent": False, "reused": have["id"], "key": key}
    try:
        decided, waits = creative_box.decision(key), creative_box.is_waiting(key)
    except creative.CreativeError as e:                    # something is there: never a reason to ask again
        return _stop("not_private", str(e)) | {"key": key}
    if waits and not decided:
        return {"ok": True, "sent": False, "waiting": key, "key": key}
    if have or decided:
        return _stop("decided", "This artwork was already made and is not used any more. It is not made again. Choose another theme or palette. "
                     "If it was accepted here and is missing after an older backup was put back: art-recover --look-again.") | {"key": key}
    if variant != 1 and not _mock(transport):
        return _stop("variant", "Another version would be the very same request, paid for a second time, so it is not made. Choose another theme or palette.") | {"key": key}
    no = _refused(transport)
    if no:
        return no
    spec = _spec(role, theme, palette, variant)
    settings = settings if settings is not None else db.get_settings()
    send = {"envelope": "pilot", "settings": settings, "transport": transport, "label": "artwork"}
    res = ai_jobs.submit_batch("generate", [spec], **send) if batch else ai_jobs.submit_standard("generate", spec, **send)
    if res.get("code") in ("duplicate", "stopped"):
        res["sent"] = False
    if res.get("ok") and not batch:
        collect()
    return res | {"key": key}


def collect(look_again: bool = False) -> dict:
    """Finished pictures start waiting for a person. Never sends, and never puts anything into the library itself. A picture
    whose file or request is not certain is held: not used, and not asked for again."""
    n = {"now_waiting": 0, "held": 0}
    for r in ai_trial.results():
        if not str(r["target"]).startswith("creative:") or not r["file"] or r["target_version"] != VERSION:
            continue
        try:
            about = creative_box.about_of(r["item_id"])
            if about and look_again and creative_box.decision(about["key"]) == "accepted":
                png = flyer_openai.private_read(config.ai_trial_dir() / r["file"])
                n["now_waiting"] += bool(png) and creative_box.look_again(about, png)
                continue
            if about and (creative_box.decision(about["key"]) or creative_box.is_waiting(about["key"])):
                continue
            png = flyer_openai.private_read(config.ai_trial_dir() / r["file"]) if about else None
            if not png:
                raise creative.CreativeError(creative_box.NOT_PRIVATE)
            creative_box.put(about, png)
            n["now_waiting"] += 1
        except (creative.CreativeError, BudgetRefused):
            n["held"] += 1
    return n


# ------------------------------------------------------------------ design suggestions

INSTRUCTIONS = ("Choose up to three clearly different, calm and readable poster designs. Use only the listed values. You are told which details "
                "the advert has and roughly how many words; you are not told what they say. Return nothing but the designs.")


def recipe_body(kind: str, shape: dict) -> dict:
    lists = creative_box.allowed(kind, shape)
    item = {"type": "object", "additionalProperties": False, "required": list(lists), "properties": {k: {"type": "string", "enum": v} for k, v in lists.items()}}
    schema = {"type": "object", "additionalProperties": False, "required": ["designs"], "properties": {"designs": {"type": "array", "items": item}}}
    return {"model": TEXT_MODEL, "instructions": INSTRUCTIONS, "input": json.dumps({"kind": kind, "shape": shape}, sort_keys=True),
            "text": {"format": {"type": "json_schema", "name": "designs", "strict": True, "schema": schema}}, "max_output_tokens": 2_000, "store": False}


def ask_recipe(kind: str, shape: dict, *, settings: dict | None = None, transport=None) -> dict:
    """One suggestion for this shape. Every post of the same shape uses it; a changed word or price asks for nothing."""
    if creative_box.recipe(kind, shape):
        return {"ok": True, "sent": False, "reused": True}
    no = _refused(transport)
    if no:
        return no
    body = recipe_body(kind, shape)
    try:
        amount = ai_budget.authorise_text(TEXT_MODEL, body)
    except NoSafeBound as e:
        return _stop("no_bound", str(e))
    key = creative_box.shape_key(kind, shape, creative_box.RECIPE_VERSION)
    spec = {"target": f"creative-recipe:{kind}:{key}", "target_version": creative_box.RECIPE_VERSION, "prompt": body["input"]}
    res, resp = ai_jobs.run_standard_request(kind="recipe", endpoint="/v1/responses", model=TEXT_MODEL, body=body, spec=spec, authorised=amount,
                                             estimate=amount // 3, purpose="writing", envelope="pilot",
                                             settings=settings if settings is not None else db.get_settings(), transport=transport, label="design suggestion")
    return res if resp is None else ai_jobs._complete_standard(res, resp)


def import_recipe(job: dict, item: dict, body: dict) -> None:
    """Called after the cost was recorded, also after a restart. An unusable answer is only noted; the free designs remain."""
    asked = json.loads(json.loads(item["body"])["input"])
    texts = [part.get("text") for out in body.get("output") or [] if isinstance(out, dict) for part in out.get("content") or []
             if isinstance(part, dict) and part.get("type") == "output_text"]
    try:
        rows, why = creative_box.parse(asked["kind"], asked["shape"], texts[0] if len(texts) == 1 and body.get("status") == "completed" else None), ""
    except creative.CreativeError as e:
        rows, why = None, str(e)
    if rows:
        try:
            creative_box.put_recipe(asked["kind"], asked["shape"], rows, not ai_jobs.live_origin(item["spend_id"]), item["id"])
        except creative.CreativeError:
            return                    # paid and kept in the saved answer: recover finishes it later, nothing is asked again
    with ai_budget.tx() as c:
        ai_trial.record(c, item, "recipe", job["mode"], job["model"], None, {"designs": rows, "rejected": why})
        ai_jobs._set_item(c, item["id"], "imported" if rows else "unusable", why)


def recover(transport=None, settings: dict | None = None, *, retrieve: bool = True, by_hand: bool = False, look_again: bool = False) -> dict:
    """After a stop: finish what was already asked for. Never sends. The ledger and the saved answers need no permission at
    all; OpenAI is only asked for finished work with ``retrieve`` and the separate permission for that (openai_api)."""
    client, provider = None, "Not asked."
    if retrieve:
        try:
            client, provider = openai_api.Client(settings if settings is not None else db.get_settings(), transport, purpose="recover"), "Asked for finished work only."
        except openai_api.LiveRefused as e:
            provider = f"Not asked: {e}"
    jobs = ai_jobs.recover_creative(client, by_hand)
    ai_jobs.finish_creative()
    return {"sent": False, "provider": provider, "jobs": jobs} | collect(look_again)


__all__ = ["approval", "ask_picture", "ask_recipe", "collect", "recover", "BudgetRefused"]
