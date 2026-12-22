"""One screen to check and approve a one-picture developer deal (Milestone 2A, first increment).

In plain words:

* Off unless the app is started with GEP_SINGLE_FLYER_DEALS=1. With it off, nothing new can be started or
  approved here; deals already started stay safely held, and can still be finished with the usual steps.
* The uploaded flyer and the post both carry a mark only the app can write (``claims.deal_of``), so the rule
  "project and developer established against the original" holds on every route (``posts.deal_hold``).
* ``view`` returns everything a person compares (both pictures, the full caption, the questions) from one
  moment, with the identity of exactly that. ``approve`` goes ahead only for the same identity, and does the
  check and the approval in one transaction: all of it, or nothing.
* The app never says it read the picture. A person compares; the app keeps the material and the answers.
* A deal this screen cannot approve (ended, or changed into something else) can be moved to the usual steps
  with ``use_usual_steps``. Nothing is ticked by moving it.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import re

from . import config, db, posts, storage, today
from .content import checks, claims, offers
from .render import developer, engine

HASHTAGS = ["#DubaiProperty", "#GoldenEraProperties"]      # nothing about the deal itself (e.g. off-plan) is assumed
TITLE = "Developer deal"
OFF = "Approving a deal on this screen is switched off at the moment. The deal is kept safely."
CHANGED = "This deal changed while the page was open. Nothing was approved. Please check the latest version."
ALREADY = "This deal was already approved. Nothing was changed by your answers. This is the approved version."
NAME_MAX = 120
_NO_NAME = re.compile(r"^(?:\W*|n\W?a|tb[acd]|unknown|not (?:sure|known|stated)|none|no name|developer|project)$", re.I)

# Each answer on the screen and the checks it covers. A check in no group stops the approval.
TICKS = {"facts": ("project_details",), "private": ("old_contact", "broker_lines"), "current": ("current_offer",),
         "permission": ("permission", "images")}
STATEMENT = ("contacts", "spelling", "logo")


class DealError(ValueError):
    pass


def on() -> bool:
    return bool(config.SINGLE_FLYER_DEALS)


def _need_on() -> None:
    if not on():
        raise DealError(OFF)


def _deal(pid: str) -> tuple[dict, dict]:
    p = posts.get(pid)
    d = claims.deal_of(p) if p else None
    if not d or p.get("deleted"):
        raise KeyError(pid)
    return p, d


def _name(v) -> str:
    v = " ".join(str(v or "").split())
    if not v:
        return ""
    if len(v) > NAME_MAX or re.search(r"[\[\]<>]", v):
        raise DealError("Please type the name as it is printed on the developer’s original.")
    if _NO_NAME.match(v):
        raise DealError("Leave the name empty until you know it. The deal waits under “To finish”.")
    return v


def neutral_caption(project: str, dev: str) -> str:
    return (f"{project or '[Project name]'} by {dev or '[developer]'} – ask us for the official details, current offer terms "
            "and payment plan.\n\nMessage us for more information.")


# ------------------------------------------------------------------ starting a deal

def create(data: bytes, label: str) -> dict:
    """Save the flyer at once and start its deal. No names are needed yet."""
    _need_on()
    a = storage.save_flyer(data, label)
    mark = {"sha256": hashlib.sha256(data).hexdigest(), "shown_sha256": posts._hash_file(storage.asset_path(a))}
    db.update("assets", "id", a["id"], {"meta": {"single_flyer": mark}})
    return posts.create({"kind": "developer", "title": TITLE, "category": "developer",
                         "composition": developer.flyer_comp(a["id"]), "caption": neutral_caption("", ""),
                         "hashtags": HASHTAGS, "source": {"asset_id": a["id"]},
                         "review": {"status": "needs_review", "deal": {"asset_id": a["id"], **mark}}})


# ------------------------------------------------------------------ what this screen may approve

def _unmapped(p: dict, s: dict) -> set[str]:
    known = {i for ids in TICKS.values() for i in ids} | set(STATEMENT) | {"permit"}
    return {i["id"] for i in checks.checklist_for(p, s)} - known


def blocked(p: dict) -> dict | None:
    """Why this screen cannot approve the deal ({code, reason, usual}), or None. usual: may it be finished
    with the usual steps instead? Every blocked deal can also be started again from a new flyer or removed."""
    d = claims.deal_of(p)
    comp, src = p.get("composition") or {}, p.get("source") or {}
    if d.get("asset_id") not in claims.flyers(p) or not posts.deal_original(d):
        return {"code": "original", "reason": posts.DEAL_ORIGINAL + " Start again with the developer’s flyer.", "usual": False}
    end = (p.get("review") or {}).get("offer_end") or {}
    if offers.ended(end):
        return {"code": "ended", "reason": posts.ENDED_REASON.format(when=offers.label(end)), "usual": True}
    if posts.offer_renewing(p):
        return {"code": "ended", "reason": posts.LAPSED_REASON, "usual": True}
    plain = (p.get("kind") == "developer" and comp.get("layout") == "developer" and not comp.get("slides")
             and comp.get("source_asset") == d["asset_id"] and claims.flyers(p) == [d["asset_id"]]
             and not (comp.get("background") or {}) and not p.get("news_id")
             and not any(src.get(k) for k in ("url", "stories", "from_post")))
    if not plain:
        return {"code": "unsupported", "reason": "This deal was changed into something other than one flyer picture, so it needs the usual steps.",
                "usual": True}
    if _unmapped(p, db.get_settings()):
        return {"code": "unsupported", "reason": "This deal needs a check that is not on this screen, so it needs the usual steps.", "usual": True}
    if not on():
        return {"code": "off", "reason": OFF, "usual": True}
    return None


def use_usual_steps(pid: str, version) -> dict:
    """Move a deal this screen cannot approve to the usual finishing screen and Today. Every check there is
    asked afresh, and the names and the original are still required."""
    with db._lock:
        p, d = _deal(pid)
        if p["status"] == "posted":
            raise DealError("This deal was already posted, so it is kept exactly as it was.")
        if not posts.same_version(p, version):
            raise posts.Conflict(CHANGED)
        if posts.deal_route(p) == "standard":
            return p
        why = blocked(p)
        if not why:
            raise DealError("This deal can be approved on its own screen.")
        if not why["usual"]:
            raise DealError(why["reason"])
        if not (d.get("project") and d.get("developer")):
            raise DealError(posts.DEAL_NAMES)
        return _write(p, dict(d, route="standard"))


def _write(p: dict, d: dict, **fields) -> dict:
    """Store the deal's record. Anything given earlier for other content no longer counts; saved pictures stay."""
    r = {k: v for k, v in (p.get("review") or {}).items() if k not in ("checked", "checked_at")}
    r["deal"] = d
    if p["status"] == "ready":
        fields["status"] = "draft"
    db.update("posts", "id", p["id"], fields | {"review": r, "version": int(p["version"]) + 1, "updated_at": db.now_iso()})
    return posts.get(p["id"])


# ------------------------------------------------------------------ finish later

def _dates(raw) -> dict | None:
    """A date typed but not confirmed. Kept apart from offer_end, so no rule and no other post ever uses it."""
    raw = raw if isinstance(raw, dict) else {}
    o = {"choice": "date", "date": raw.get("date"), "time": raw.get("time") or None}
    return {"date": o["date"], "time": o["time"]} if offers.ends_at(o) else None


def _unsure(body: dict) -> dict:
    end = body.get("offer_end")
    return {k: True for k, v in (("expiry", isinstance(end, dict) and end.get("choice") == "unsure"),
                                 ("permit", body.get("permit") == "unsure")) if v}


def save(pid: str, body: dict) -> dict:
    """Keep names, words, a typed date and any "not sure". Ticks are never kept, whatever is sent."""
    with db._lock:
        p, d = _deal(pid)
        if p["status"] == "posted":
            raise DealError("This deal was already posted, so it is kept exactly as it was.")
        if not posts.same_version(p, body.get("version")):
            raise posts.Conflict(CHANGED)
        new = dict(d)
        for k in ("project", "developer"):
            if k in body:
                new[k] = _name(body[k])
        old_words, words = posts._own_words(p), None
        if "caption" in body:
            words = str(body["caption"] or "").strip()
            if not words:
                raise DealError("The caption cannot be empty.")
        if words in (None, old_words) and old_words == neutral_caption(d.get("project") or "", d.get("developer") or ""):
            words = neutral_caption(new.get("project") or "", new.get("developer") or "")   # still the app's own words
        if isinstance(body.get("offer_end"), dict):
            new["tentative"] = _dates(body["offer_end"]) or d.get("tentative")     # an earlier date is never lost
        unsure = _unsure(body)
        if unsure:
            new["unsure"] = dict(d.get("unsure") or {}, **unsure)      # stays until someone answers and approves
        new = {k: v for k, v in new.items() if v not in (None, "", {})}
        fields = {}
        if words is not None and words != old_words:
            fields["caption"] = words
        if new.get("project") != d.get("project"):
            fields["title"] = new.get("project") or TITLE
        if new == d and not fields:
            return p
        if p["status"] == "ready" and not unsure and not today.hold(p, verify=True):
            raise posts.Conflict(ALREADY)
        return _write(p, new, **fields)


# ------------------------------------------------------------------ the screen

def _identity(p: dict, s: dict) -> str:
    """Exactly what the screen shows: words, artwork and files, names, original, company details, the caption
    as it will be posted, and which checks it asks. Other ways of writing the same contact do not change it."""
    items = checks.checklist_for(p, s)
    blob = json.dumps([today.review_token(p), posts.final_caption(p, s), p.get("hashtags") or "", claims.deal_of(p),
                       sorted(i["id"] for i in items), checks.to_compare(p)], sort_keys=True, default=str)
    return hashlib.sha256(blob.encode()).hexdigest()[:32]


def _picture(im) -> str:
    buf = io.BytesIO()
    im.convert("RGB").save(buf, "JPEG", quality=90)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def view(pid: str) -> dict:
    """Everything on the screen, read at one moment."""
    with db._lock:
        p, d = _deal(pid)
        s = db.get_settings()
        why = blocked(p)
        out = {"id": pid, "version": p["version"], "status": p["status"], "title": p.get("title"), "on": on(), "route": posts.deal_route(p),
               "project": d.get("project") or "", "developer": d.get("developer") or "", "asset_id": d.get("asset_id"),
               "words": posts._own_words(p), "caption": posts.final_caption(p, s), "hashtags": p.get("hashtags") or "",
               "blocked": why, "hold": today.hold(p, verify=True), "unsure": d.get("unsure") or {}, "problems": [], "preview": None, "original": None}
        try:
            images, info = engine.render_all(p["composition"], s)
            out["problems"] = [b["message"] for b in posts.validate_rendered(p, s, images, info)["blockers"]]
            out["notes"] = [w["message"] for w in info["warnings"] if w["code"] in ("low_res", "dense_shrunk", "qr_small")]
            out["preview"] = _picture(images[0])
        except Exception as e:  # the screen still opens, but nothing can be approved without its picture
            out["problems"].append(f"Our advert could not be drawn ({type(e).__name__}). Please try again.")
        try:
            im = storage.load_asset_image(d.get("asset_id") or "") if posts.deal_original(d) else None
            if im is not None:
                im.thumbnail((1600, 3200))
                out["original"] = _picture(im)
        except Exception:
            pass
        typed, end = d.get("tentative") or {}, (p.get("review") or {}).get("offer_end") or {}
        known = posts.offer_known(p, None)["dated"] or {}
        earlier = typed or ({"date": end.get("date"), "time": end.get("time")} if end.get("choice") == "date" else {}) or \
            {k: known.get(k) for k in ("date", "time") if known.get(k)}
        out["offer"] = {"end": earlier, "today": today.today_str(), "renewing": False, "needs_terms": False}
        out["claims"] = claims.find(p)["compare"]
        out["contacts"] = {k: s.get(k) or "" for k in ("phone", "email", "website")} | {"whatsapp": engine.whatsapp_number(s)}
        out["permit_qr"] = bool((p["composition"].get("qr") or {}).get("asset_id"))
        out["review_token"], out["contacts_token"] = _identity(p, s), posts.contacts_token(s)
        return out


# ------------------------------------------------------------------ approving

def _request_id(pid: str, body: dict) -> str:
    keep = {k: body.get(k) for k in ("version", "review_token", "contacts_token", "confirmed", "statement", "permit", "offer_end")}
    if isinstance(keep["confirmed"], list):
        keep["confirmed"] = sorted(str(x) for x in keep["confirmed"])
    return hashlib.sha256(json.dumps([pid, keep], sort_keys=True, default=str).encode()).hexdigest()[:32]


def _request(asked: str, p: dict) -> list:
    """What makes a second press the same press: the answers, the approved result, and no deletion in between."""
    return [asked, posts.release_token(p), *today._restored(p).values()]


def _covered(p: dict, s: dict, body: dict) -> list[str]:
    """The checks this person's answers cover. Everything the post needs must be among them."""
    given = body.get("confirmed") if isinstance(body.get("confirmed"), list) else []
    if set(TICKS) - {x for x in given if isinstance(x, str)}:
        raise DealError("Please tick each check once you have done it. Not sure? Press “Finish later”.")
    if body.get("permit") != "checked":
        raise DealError("Please answer the advert permit question. Not sure? Press “Finish later”.")
    if body.get("statement") is not True:
        raise DealError("Please read the caption, the advert and our contact details before approving.")
    if _unmapped(p, s):
        raise DealError("This deal needs a check that is not on this screen, so it cannot be approved here.")
    return [i["id"] for i in checks.checklist_for(p, s)]


def approve(pid: str, body: dict) -> dict:
    """Check and approve in one step, for exactly what was on the screen. Returns the approved post; or, when
    an answer was "not sure", the held one. Never marks anything Posted."""
    _need_on()
    asked = _request_id(pid, body)
    with db._lock:
        p, d = _deal(pid)
        if p["status"] == "posted":
            raise DealError("This deal was already posted, so it is kept exactly as it was.")
        if p["status"] == "ready" and (p.get("review") or {}).get("deal_request") == _request(asked, p):
            _usable(p)                       # the same press again: the same result, while it may still be used
            return p
        if posts.same_version(p, body.get("version")) and _unsure(body):
            return save(pid, {"version": body["version"], "offer_end": body.get("offer_end"), "permit": body.get("permit")})
        if p["status"] == "ready" and not today.hold(p, verify=True):
            raise posts.Conflict(ALREADY)
        if posts.deal_route(p) != "direct":
            raise DealError("This deal is being finished with the usual steps.")
        s = db.get_settings()
        if not body.get("contacts_token") or body["contacts_token"] != posts.contacts_token(s):
            raise posts.Conflict(posts.CONTACTS_CHANGED)
        if not posts.same_version(p, body.get("version")) or not body.get("review_token") or body["review_token"] != _identity(p, s):
            raise posts.Conflict(CHANGED)
        why = blocked(p)
        if why:
            raise DealError(why["reason"])
        if not (d.get("project") and d.get("developer")):
            raise DealError(posts.DEAL_NAMES)
        ids = _covered(p, s, body)
        if not isinstance(body.get("offer_end"), dict):
            raise DealError(f"Please answer: {offers.QUESTION}")
        answer = {k: body["offer_end"].get(k) for k in ("choice", "date", "time")}
        shown, tags, inputs = posts.final_caption(p, s), p.get("hashtags") or "", posts.render_inputs_key(p, s)
        made = None
        try:
            with db.tx():
                q = today.family_confirm(pid, ids, p["version"], offer_end=answer, deal=True)
                q = posts.approve(pid, ids, version=q["version"], contacts=body["contacts_token"], deal=True)
                made = q["export_file"]
                if (q.get("caption"), q.get("hashtags") or "") != (shown, tags) or q["review"].get("render_inputs") != inputs \
                        or not posts.deal_original(d):
                    raise posts.Conflict(CHANGED)
                _usable(q)                   # also when the offer ended while the picture was being made
                db.update("posts", "id", pid, {"review": dict(q["review"], approved_via="deal", deal_request=_request(asked, q))})
        except BaseException:
            posts.drop_export(made)
            raise
        return posts.get(pid)


def _usable(p: dict) -> None:
    posts.check_release(p)
    state, note = posts.export_state(p, verify=True)
    if state != "current":
        raise posts.NotReady(note)
