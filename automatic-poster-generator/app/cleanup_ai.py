"""Asking for one marked area to be cleaned (Milestone 2C, C4). Only ``scripts/openai_trial.py`` uses this file.

NOTHING HERE CAN SEND ANYTHING in the delivered app: live work is refused in code, clean-up is not approved
(``ai_budget.CREATIVE_APPROVED``) and no provider is known to support it. Only the offline stand-in answers.
The request and the answer are private files, like a flyer reading; the ledger keeps fingerprints and numbers only."""
from __future__ import annotations

import hashlib
import json

from . import ai_budget, ai_jobs, ai_trial, cleanup, creative_ai, db, deals, flyer_openai
from .ai_budget import NoSafeBound

PROMPT = ("The flat grey rectangle covers a part of a printed background. Continue the surrounding pattern across it, plainly. "
          "Add no words, numbers, logos, codes, people, buildings or objects.")


def _request(pid: str) -> tuple[dict, dict, bytes]:
    p, d = cleanup._deal(pid)
    plan = cleanup.plan_of(d)
    return plan, d, cleanup.request_picture(p, d, plan)


def prepare(pid: str) -> dict:
    """Save exactly the picture that would be sent, for a person to look at. Sends nothing."""
    plan, _, png = _request(pid)
    path = flyer_openai.folder() / f"clean-{plan['key']}.png"
    flyer_openai.private_write(path, png)
    return {"picture": hashlib.sha256(png).hexdigest(), "look_at": str(path), "sent": False}


def ask(pid: str, picture: str, *, transport=None, settings: dict | None = None) -> dict:
    plan, d, png = _request(pid)
    if cleanup._saved(plan["key"]):
        return {"ok": True, "sent": False, "reused": True}
    no = creative_ai._refused(transport)
    if no:
        return no
    if picture != hashlib.sha256(png).hexdigest():
        return creative_ai._stop("changed", "The picture changed after you looked at it. Nothing was sent. Please look again.")
    if (plan.get("looked") or {}).get("picture") != picture or not plan.get("permission"):
        return creative_ai._stop("not_looked", "First look at this exact picture on the deal’s screen and confirm that nothing private is on it. Nothing was sent.")
    model = ai_jobs.BATCH_IMAGE_MODEL
    body = ai_jobs.image_body("edit", model, PROMPT, "medium", png)
    try:
        amount = ai_budget.authorise_image(model, "standard", ai_jobs.EDIT, body, 1)
    except NoSafeBound as e:
        return creative_ai._stop("no_bound", str(e))
    rec = {"private": "clean", "payload_sha256": ai_jobs.payload_digest(body), "original_sha256": d["sha256"], "key": plan["key"], "images": [1],
           "picture": {"sha256": picture, "bytes": len(png)}, "model": model, "prompt_version": cleanup.VERSION, "ask": ""}
    spec = {"target": f"creative-clean:{plan['key']}", "target_version": cleanup.VERSION, "record": rec}
    res, resp = ai_jobs.run_standard_request(kind="clean", endpoint=ai_jobs.EDIT, model=model, body=body, spec=spec, authorised=amount, estimate=0, purpose="image",
                                             envelope="pilot", settings=settings if settings is not None else db.get_settings(), transport=transport, label="clean-up")
    return res if resp is None else ai_jobs._complete_standard(res, resp)


def finish(job: dict, item: dict, resp) -> None:
    """The money first, then the private picture. Only fingerprints and numbers go into the ledger."""
    rec = json.loads(item["body"])
    ai_jobs._settle_line(job, item, resp if isinstance(resp, dict) else {})
    why, data = "", {}
    try:
        png = ai_trial.decode_picture(((resp.get("data") or [{}])[0]).get("b64_json"))
        data = {"sha256": hashlib.sha256(png).hexdigest()}
        note = data | {"request_ref": item["id"], "stand_in": not ai_jobs.live_origin(item["spend_id"])}
        flyer_openai.private_write(cleanup.result_file(rec["key"]), png)
        flyer_openai.private_write(cleanup.result_file(rec["key"]).with_suffix(".json"), json.dumps(note).encode())
    except ai_budget.BudgetRefused:
        return                        # paid and kept in the saved answer: recover finishes it later, nothing is asked again
    except (ValueError, AttributeError, TypeError):
        why = "not a usable answer"
    with ai_budget.tx() as c:
        ai_trial.record(c, item, "clean", job["mode"], job["model"], None, {"usable": not why} | data)
        ai_jobs._set_item(c, item["id"], "unusable" if why else "imported", why)


def tidy(pid: str) -> dict:
    """Delete the private request and answer files of this deal's marked area."""
    _, d = deals._deal(pid)
    plan = cleanup.plan_of(d)
    gone = 0
    for f in (flyer_openai.folder() / f"clean-{plan['key']}.png", cleanup.result_file(plan["key"]), cleanup.result_file(plan["key"]).with_suffix(".json")):
        gone += flyer_openai.private_delete(f)
    return {"deleted": gone}


__all__ = ["prepare", "ask", "finish", "tidy"]
