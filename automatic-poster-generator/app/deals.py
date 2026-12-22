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
* Its details (price, payment plan, conditions) are typed by a person, or suggested by a reading of the picture
  (app/flyer_reading.py; the web app has no reader). A suggestion never replaces what a person typed and
  never answers a check.
* A deal this screen cannot approve (ended, or changed into something else) can be moved to the usual steps
  with ``use_usual_steps``. Nothing is ticked by moving it.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import re
import uuid
from datetime import datetime, timezone

from . import config, db, flyer_reading, posts, storage, today
from .content import checks, claims, deal_facts, offers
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
    return deal_facts.caption(project, dev)


def _app_words(d: dict) -> str:
    return deal_facts.caption(d.get("project") or "", d.get("developer") or "", d.get("facts"))


# ------------------------------------------------------------------ starting a deal

def create(data: bytes, label: str) -> dict:
    """Save the flyer at once and start its deal. No names are needed yet."""
    _need_on()
    a = storage.save_flyer(data, label)
    mark = {"sha256": hashlib.sha256(data).hexdigest(), "shown_sha256": posts._hash_file(storage.asset_path(a))}
    db.update("assets", "id", a["id"], {"meta": {"single_flyer": mark}})
    seen = _noticed(mark["sha256"])
    return posts.create({"kind": "developer", "title": TITLE, "category": "developer",
                         "composition": developer.flyer_comp(a["id"]), "caption": neutral_caption("", ""),
                         "hashtags": HASHTAGS, "source": {"asset_id": a["id"]},
                         "review": {"status": "needs_review", "deal": {"asset_id": a["id"], **mark} | ({"attention": seen} if seen else {})}})


# ------------------------------------------------------------------ what this screen may approve

def _unmapped(p: dict, s: dict) -> set[str]:
    known = {i for ids in TICKS.values() for i in ids} | set(STATEMENT) | {"permit", posts.FINDINGS}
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
        why = blocked(p) or (posts.deal_attention(p, d) and {"usual": True})
        if not why:
            raise DealError("This deal can be approved on its own screen.")
        if not why["usual"]:
            raise DealError(why["reason"])
        if not (d.get("project") and d.get("developer")):
            raise DealError(posts.DEAL_NAMES)
        # the usual steps compare the caption itself with the original, so the separate details end here
        return _write(p, {k: v for k, v in d.items() if k not in ("facts", "suggested")} | {"route": "standard"})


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
        if "facts" in body:
            new["facts"] = _facts(d, body["facts"])
        new["suggested"] = [k for k in d.get("suggested") or [] if _value(new, k) == _value(d, k)]     # edited: now a person's own
        if (d.get("reading") or {}).get("state") == "asked":       # someone took over; a late answer is not used
            new["reading"] = {"state": "manual", "at": db.now_iso()}
        old_words, words = posts._own_words(p), None
        if "caption" in body:
            words = str(body["caption"] or "").strip()
            if not words:
                raise DealError("The caption cannot be empty.")
        if body.get("app_words") is True or (words in (None, old_words) and old_words == _app_words(d)):
            words = _app_words(new)                                        # still, or again, the app's own words
        if isinstance(body.get("offer_end"), dict):
            new["tentative"] = _dates(body["offer_end"]) or d.get("tentative")     # an earlier date is never lost
        unsure = _unsure(body)
        if unsure:
            new["unsure"] = dict(d.get("unsure") or {}, **unsure)      # stays until someone answers and approves
        new = {k: v for k, v in new.items() if v not in (None, "", {}, [])}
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


def _value(d: dict, k: str):
    return (d.get(k) if k in flyer_reading.NAMES else (d.get("facts") or {}).get(k)) or ""


def _facts(d: dict, raw) -> dict:
    """The details as typed. A field that is not sent stays as it was."""
    if not (flyer_reading.on() or d.get("facts")):
        raise DealError("The deal’s details are switched off at the moment.")
    if not isinstance(raw, dict):
        raise DealError("The deal’s details could not be read. Please try again.")
    try:
        return {k: v for k, v in ((d.get("facts") or {}) | {k: deal_facts.clean(k, v) for k, v in raw.items()}).items() if v}
    except deal_facts.FactError as e:
        raise DealError(str(e)) from e


# ------------------------------------------------------------------ suggestions from the picture (the web app has no reader)

NO_READER = "Reading a flyer is not available. Fill in the details yourself."
READ_ONCE = "This flyer was already read once, so it is not read again. Fill in the details yourself."
READ_FAILED = "The flyer could not be read. Nothing was changed. Fill in the details yourself."
WAIT_SECONDS = 15 * 60
_running: set[str] = set()           # readings this copy of the app is waiting for; empty again after a restart


def _tried(d: dict) -> bool:
    """Was this exact upload read before, on any deal, deleted ones and copies included?"""
    rows = db.query("SELECT meta FROM assets WHERE kind='developer_original' AND meta LIKE '%flyer_read%'")
    return any((r["meta"].get("single_flyer") or {}).get("sha256") == d.get("sha256") for r in rows if isinstance(r["meta"], dict))


def _noticed(sha: str) -> dict | None:
    """What an earlier reading of this very file noticed: uploading it again must not lose the warning."""
    for r in db.query("SELECT meta FROM assets WHERE kind='developer_original' AND meta LIKE '%flyer_read%'"):
        m = r["meta"] if isinstance(r["meta"], dict) else {}
        if (m.get("single_flyer") or {}).get("sha256") == sha and (m.get("flyer_read") or {}).get("noticed"):
            return m["flyer_read"]["noticed"] | {"artwork": posts.artwork({})}
    return None


def _may_read(p: dict, d: dict, outside: bool = False) -> str | None:
    """Why this deal's picture may not be read now, or None. ``outside``: asked by a caller that brings its own
    reader (never the web app). The switches and every other rule still hold."""
    if not (flyer_reading.on() if outside else flyer_reading.available()):
        return NO_READER
    if p["status"] != "draft" or posts.deal_route(p) != "direct" or (blocked(p) or {}):
        return "This deal cannot be read now. Fill in the details yourself."
    return READ_ONCE if (d.get("reading") or {}).get("state") in ("asked", "done", "failed") or _tried(d) else None


def _is_running(r: dict) -> bool:
    """Being read by this copy of the app, or started so recently by the command window that it may still be."""
    if r.get("state") != "asked":
        return False
    recent = r.get("outside") and (datetime.now(timezone.utc) - datetime.fromisoformat(r["at"])).total_seconds() < WAIT_SECONDS
    return bool(r.get("ask") in _running or recent)


def _reading_view(p: dict, d: dict) -> dict:
    r = d.get("reading") or {}
    return {"available": _may_read(p, d) is None, "state": r.get("state"), "running": _is_running(r), "label": r.get("label") or flyer_reading.TEST_LABEL,
            "notes": r.get("notes") or [], "permit": r.get("permit"), "suggested": d.get("suggested") or [],
            "attention": posts.deal_attention(p, d), "end_read": bool((d.get("tentative") or {}).get("read"))}


def reading_picture(pid: str, outside: bool = False) -> dict:
    """Exactly the picture a reading would use, for a person to look at first. Looking sends nothing."""
    with db._lock:
        p, d = _deal(pid)
        why = _may_read(p, d, outside)
        if why:
            raise DealError(why)
        pic = flyer_reading.picture(p["composition"])
        if not pic:
            raise DealError(posts.DEAL_ORIGINAL)
        return {"version": p["version"], "picture": pic["sha256"], "width": pic["width"], "height": pic["height"], "shrunk": pic["shrunk"],
                "label": flyer_reading.TEST_LABEL, "image": f"data:{pic['media_type']};base64," + base64.b64encode(pic["data"]).decode()}


def _seen(p: dict, d: dict, picture, outside: bool) -> dict:
    """The request for exactly the picture that a person looked at, or a refusal."""
    why = _may_read(p, d, outside)
    if why:
        raise DealError(why)
    pic = flyer_reading.picture(p["composition"])
    if not pic or picture != pic["sha256"]:
        raise posts.Conflict("The picture changed after you looked at it. Nothing was read. Please look again.")
    return flyer_reading.request(pic)


def reading_request(pid: str, picture: str) -> tuple[dict, str]:
    """(request, fingerprint of the original flyer) for the command window. Changes nothing."""
    with db._lock:
        p, d = _deal(pid)
        return _seen(p, d, picture, True), d["sha256"]


def _alone() -> None:
    """Take the database's write lock before reading, so that the app and the command window never mix their changes."""
    db.execute("UPDATE assets SET id=id WHERE id=''")


def read(pid: str, body: dict, send=None, label: str = flyer_reading.TEST_LABEL, ledger: str = "") -> dict:
    """One reading of one picture: recorded before it starts, never repeated, and used only if nothing about the
    deal changed meanwhile. Whatever goes wrong, the deal stays a draft that a person can fill in.

    ``send(request, ask, original)`` comes only from the command window, never from a web request. If it proves that
    nothing was sent (flyer_reading.NotSent), the flyer may still be read later. ``ledger`` names the one record that
    could prove it after a stop."""
    with db._lock, db.tx():
        _alone()
        p, d = _deal(pid)
        if not posts.same_version(p, body.get("version")):
            raise posts.Conflict(CHANGED)
        req, ask, reader = _seen(p, d, body.get("picture"), bool(send)), uuid.uuid4().hex, flyer_reading.READER
        a = db.one("SELECT meta FROM assets WHERE id=?", (d["asset_id"],))
        db.update("assets", "id", d["asset_id"], {"meta": dict(a["meta"], flyer_read={"digest": req["digest"], "at": db.now_iso(), "ask": ask} | ({"deal": pid, "outside": ledger} if send else {}))})
        p = _write(p, dict(d, reading={"state": "asked", "ask": ask, "digest": req["digest"], "at": db.now_iso(), "label": label,
                                       "version": int(p["version"]) + 1} | ({"outside": ledger} if send else {})))
        _running.add(ask)
    try:
        try:
            found = flyer_reading.understand(send(req, ask, d["sha256"]) if send else reader(req), _name)      # nothing is locked while waiting
        except flyer_reading.NotSent as e:
            give_back(pid, ask)
            raise DealError(f"{e} Nothing was sent, so this flyer can still be read later.") from e
        except Exception:                                  # its text may hold anything, so it is neither shown nor kept
            found = None
        return _apply(pid, ask, found)
    finally:
        _running.discard(ask)


def give_back(pid: str, ask: str) -> None:
    """Undo the record of a reading that was proven never to have been sent. Words typed meanwhile are untouched."""
    with db._lock, db.tx():
        _alone()
        p = posts.get(pid)
        d = claims.deal_of(p) if p else None
        if not d:
            return
        a = db.one("SELECT meta FROM assets WHERE id=?", (d["asset_id"],))
        if a and (a["meta"].get("flyer_read") or {}).get("ask") == ask:
            db.update("assets", "id", d["asset_id"], {"meta": {k: v for k, v in a["meta"].items() if k != "flyer_read"}})
        if p["status"] == "draft" and (d.get("reading") or {}).get("ask") == ask:
            _write(p, {k: v for k, v in d.items() if k != "reading"})


def reading_ask(pid: str) -> tuple[str, str] | None:
    """(id, ledger) of a reading by the command window that brought this deal no answer yet, also when a person went on
    by hand meanwhile."""
    d = _deal(pid)[1]
    a = db.one("SELECT meta FROM assets WHERE id=?", (d["asset_id"],))
    r = ((a or {}).get("meta") or {}).get("flyer_read") or {}
    return (r["ask"], r["outside"]) if r.get("outside") and r.get("deal") == pid and (d.get("reading") or {}).get("state") != "done" else None


def finish_reading(pid: str, ask: str, answer: dict | None) -> dict:
    """After a stop: the same rules as for an answer that came at once."""
    try:
        found = flyer_reading.understand(answer, _name)
    except Exception:
        found = None
    return _apply(pid, ask, found)


def _apply(pid: str, ask: str, found: dict | None) -> dict:
    with db._lock, db.tx():
        _alone()
        p, d = _deal(pid)                                  # deleted meanwhile: not found, and nothing is written
        r = d.get("reading") or {}
        if r.get("state") not in ("asked", "failed") or r.get("ask") != ask or int(p["version"]) != r.get("version") or p["status"] != "draft":
            raise posts.Conflict("The deal was changed while the picture was being read, so the reading was not used.")
        done = {k: r[k] for k in ("digest", "at", "label", "ask", "outside") if k in r}
        if not found or not posts.deal_original(d):
            return p if r["state"] == "failed" else _write(p, dict(d, reading=done | {"state": "failed", "notes": [READ_FAILED], "version": int(p["version"]) + 1}))
        new, notes, suggested, facts = dict(d), list(found["notes"]), [], dict(d.get("facts") or {})
        for k, v in found["facts"].items():
            mine = _value(d, k)
            if not mine:
                suggested.append(k)
                if k in flyer_reading.NAMES:
                    new[k] = v
                else:
                    facts[k] = v
            elif mine.lower() != v.lower():
                notes.append(f"You typed the {flyer_reading._names(k)} “{mine[:80]}”. The flyer seems to say “{v[:80]}”. Yours was kept.")
        if found["end_date"]:
            typed = (d.get("tentative") or {}).get("date")
            if not typed:
                new["tentative"] = {"date": found["end_date"], "time": None, "read": True}
            elif typed != found["end_date"]:
                notes.append(f"You entered another end date. The flyer seems to say {offers.label({'date': found['end_date']})}. Yours was kept.")
        if found["attention"]:
            noticed = {"kind": found["attention"], "look_for": found["look_for"]} | ({"why": found["why"]} if found.get("why") else {})
            new["attention"] = noticed | {"artwork": posts.artwork(p["composition"])}
        new |= {"facts": facts, "suggested": suggested, "reading": done | {"state": "done", "notes": notes, "permit": found["permit"]}}
        new = {k: v for k, v in new.items() if v not in (None, "", {}, [])}
        fields = {"title": new["project"]} if new.get("project") and new["project"] != d.get("project") else {}
        if posts._own_words(p) == _app_words(d):
            fields["caption"] = _app_words(new)
        if found["attention"]:
            _remember(d, noticed)
        return _write(p, new, **fields)


def _remember(d: dict, noticed: dict) -> None:
    """The finding belongs to the file: later uploads of it start with it, and its other unposted deals (copies and
    deleted ones too) get it now, so none of them can be used while this one is held."""
    meta = db.one("SELECT meta FROM assets WHERE id=?", (d["asset_id"],))["meta"]
    db.update("assets", "id", d["asset_id"], {"meta": dict(meta, flyer_read=dict(meta.get("flyer_read") or {}, noticed=noticed))})
    for row in db.query("SELECT id FROM posts WHERE status IN ('draft','ready') AND review LIKE ?", (f'%{d["sha256"]}%',)):
        q = posts.get(row["id"])
        other = claims.deal_of(q) or {}
        if other.get("sha256") == d["sha256"] and not other.get("attention"):
            _write(q, dict(other, attention=noticed | {"artwork": posts.artwork({})}))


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
        out["facts"], out["details"] = d.get("facts") or {}, flyer_reading.on() or bool(d.get("facts"))
        out["own_words"], out["reading"] = out["words"] != _app_words(d), _reading_view(p, d)
        out["attention_reason"], out["attention_open"] = posts.attention_reason(p, d), posts.attention_open(p, d)
        a = d.get("attention") or {}
        out["findings"], out["noticed"] = (checks.findings(d) if a else None), [t for t in (a.get("why"), *(a.get("look_for") or [])) if t]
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
    if (claims.deal_of(p) or {}).get("attention") and posts.FINDINGS not in given:
        raise DealError("Please look for what was noticed on the picture, and tick that it is not on our advert. Not sure? Press “Finish later”.")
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
        h = posts.deal_hold(p, deal=True)
        if h and (h["code"] == "differs" or (h["code"] in posts.ATTENTION and not posts.attention_open(p, d))):
            raise DealError(h["reason"])         # an open finding is answered by its own tick below, or refused there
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
