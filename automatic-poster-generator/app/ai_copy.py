"""Milestone 1A: one structured marketing-copy draft from approved facts (a synthetic fixture in
this milestone), through the Responses API with gpt-6.1-terra. Mock-only.

The draft is a trial result only (pending the 1B factual checks): it never becomes a post caption
by itself. AI never supplies contacts, reply words, offer terms, evidence or approvals; the app
adds those. A draft that contains a phone number, email address or web address, or a price,
percentage or date that is not in the facts, is rejected (its cost is still recorded).
"""
from __future__ import annotations

import json
import re

from . import ai_budget, ai_jobs, ai_trial
from .ai_budget import NoSafeBound

MODEL = "gpt-6.1-terra"
MAX_OUTPUT_TOKENS = 4_000                # includes reasoning; the enforced output bound
FIELDS = ("id", "audience", "takeaway", "headline", "caption", "invitation", "hashtags", "visual_brief")
SCHEMA = {
    "type": "object", "additionalProperties": False, "required": list(FIELDS),
    "properties": {"id": {"type": "string"}, "audience": {"type": "string"}, "takeaway": {"type": "string"},
                   "headline": {"type": "string"}, "caption": {"type": "string"}, "invitation": {"type": "string"},
                   "hashtags": {"type": "array", "items": {"type": "string"}}, "visual_brief": {"type": "string"}},
}
INSTRUCTIONS = ("You write one short social media post for a Dubai real estate agency. Use only the facts given. "
                "Do not add phone numbers, email addresses, web addresses, prices, percentages, dates, amenities, "
                "views, returns or deadlines that are not in the facts. Do not write contact details: the app adds "
                "them. End the caption without a reply word; give one specific invitation to enquire separately.")

_PHONE = re.compile(r"(?:\+|00)?\d[\d\s\-()]{7,}\d")
_EMAIL = re.compile(r"[^\s@]+@[^\s@]+\.[A-Za-z]{2,}")
_URL = re.compile(r"(?:https?://|www\.)\S+|\b[\w-]+\.(?:com|ae|net|org|io)\b", re.I)
_MONEY = re.compile(r"(?:AED|USD|US\$|\$|Dhs?\.?)\s?\d[\d,.]*\s?(?:k|m|million|bn)?|\d[\d,.]*\s?(?:AED|USD|dirhams?)"
                    r"|\d+(?:\.\d+)?\s?%", re.I)
_DATE = re.compile(r"\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b|\b\d{4}-\d{2}-\d{2}\b|\b(?:\d{1,2}\s)?(?:Jan|Feb|Mar|Apr|May|Jun|"
                   r"Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?(?:\s\d{1,2})?,?\s\d{4}\b|\bQ[1-4]\s?\d{4}\b", re.I)


def _norm(s: str) -> str:
    return re.sub(r"[\s,]", "", s.lower())


def problems(draft, facts: dict) -> list[str]:
    if not isinstance(draft, dict) or set(draft) != set(FIELDS):
        return ["The draft does not have exactly the expected fields."]
    if not all(isinstance(draft[k], str) and draft[k].strip() for k in FIELDS if k != "hashtags") or \
            not isinstance(draft["hashtags"], list) or not all(isinstance(h, str) for h in draft["hashtags"]):
        return ["The draft has an empty or malformed field."]
    text = " ".join(str(draft[k]) for k in FIELDS if k != "id") + " " + " ".join(draft["hashtags"])
    allowed = _norm(json.dumps(facts, ensure_ascii=False))
    out = []
    if any(sum(ch.isdigit() for ch in m.group(0)) >= 9 for m in _PHONE.finditer(text)):
        out.append("The draft contains a phone number; contacts are added by the app only.")
    for name, rx in (("an email address", _EMAIL), ("a web address", _URL)):
        if rx.search(text):
            out.append(f"The draft contains {name}; contacts are added by the app only.")
    for name, rx in (("a price or percentage", _MONEY), ("a date", _DATE)):
        for m in rx.finditer(text):
            if _norm(m.group(0)) not in allowed:
                out.append(f"The draft contains {name} that is not in the facts: {m.group(0)!r}.")
    return out


def request_body(facts: dict) -> dict:
    return {"model": MODEL, "instructions": INSTRUCTIONS,
            "input": json.dumps({"facts": facts}, ensure_ascii=False, sort_keys=True),
            "text": {"format": {"type": "json_schema", "name": "post_draft", "strict": True, "schema": SCHEMA}},
            "max_output_tokens": MAX_OUTPUT_TOKENS, "store": False}


def draft(facts: dict, *, target: str, target_version: str, envelope: str, settings: dict, transport=None) -> dict:
    body = request_body(facts)
    try:
        authorised = ai_budget.authorise_text(MODEL, body)
    except NoSafeBound as e:
        return {"ok": False, "fallback": "local", "code": "no_bound", "reason": str(e)}
    spec = {"target": target, "target_version": target_version, "prompt": body["input"]}
    res, resp = ai_jobs.run_standard_request(kind="copy", endpoint="/v1/responses", model=MODEL, body=body, spec=spec,
                                             authorised=authorised, estimate=authorised // 3, purpose="writing",
                                             envelope=envelope, settings=settings, transport=transport,
                                             label="copy fixture")
    if resp is None:
        return res
    res = ai_jobs._complete_standard(res, resp)
    c = ai_budget.read()
    try:
        r = c.execute("SELECT data FROM ai_trial_results WHERE item_id=?", (res["item_id"],)).fetchone()
    finally:
        c.close()
    res["draft"] = json.loads(r["data"]) if r else None
    return res


def _facts_for(item: dict) -> dict:
    try:
        return json.loads(json.loads(item["body"])["input"]).get("facts") or {}
    except (KeyError, TypeError, ValueError):
        return {}


def import_draft(job: dict, item: dict, body: dict) -> None:
    """Stores the draft (or why it was rejected) in trial storage only. Called after settling."""
    text = ""
    for out in body.get("output") or []:
        for part in out.get("content") or []:
            if part.get("type") == "output_text":
                text += part.get("text") or ""
    try:
        d = json.loads(text)
    except ValueError:
        d = None
    bad = problems(d, _facts_for(item))
    data = {"draft": d if not bad else None, "rejected": bad, "pending": "1B factual checks"}
    with ai_budget.tx() as c:
        ai_trial.record(c, item, "copy", job["mode"], job["model"], None, data)
        st = c.execute("SELECT status FROM ai_job_items WHERE id=?", (item["id"],)).fetchone()["status"]
        ai_jobs._set_item(c, item["id"], "unusable" if bad else "imported",
                          "rejected: " + "; ".join(bad) if bad else ("" if st == "settled" else "cost still to reconcile"))
