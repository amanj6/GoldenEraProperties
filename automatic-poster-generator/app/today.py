"""Today: the day's posts, reviewed one at a time and approved together.

In plain words:

* A *batch* is the list of posts for one day (Dubai time). It is stored in the existing
  settings table under ``today_batch`` and is reused on every visit, so nothing is drawn or
  suggested again just because the page was opened.
* Each item is an idea (not yet a post) or an existing post (for example a developer deal
  added with "Use today"). Opening an idea makes **one** draft. The draft carries the item id,
  so an interruption between making the draft and remembering it can never make a second one.
* "Keep" only selects. Nothing is approved until the final "Approve" step, which runs the
  normal approval (with all of its checks) for each eligible kept post, one at a time. Posts that
  still need something (a deal check, a source, a date) are "incomplete": they stay in Developer deals
  or Saved posts, are not counted in Today, and never hold up the others.
* A new day never deletes anything: yesterday's batch is put aside (its drafts and approved posts
  stay in Saved posts) and can be brought back.
* ``today_batch`` is not one of the settings a phone may send to the laptop, so the phone's own
  progress can never overwrite the laptop's (or the other way round through a push).
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta

from . import db, posts
from .content import checks, claims, offers

KEY = "today_batch"
PREVIOUS_KEY = "today_batch_previous"
DUBAI = offers.DUBAI

# Checks covered by the one general acknowledgement on the summary screen. Everything else on a
# post's checklist is a specific check: it must be ticked on that post's own review screen, or the
# post goes to the family.
GENERAL_CHECKS = {"contacts", "spelling", "logo", "images", "whatsapp", "permit_needed"}
# The one acknowledgement on the summary screen. It covers only the posts being approved; the
# "specific property" point is about general posts (a checked developer deal does show a project).
ACK_POINTS = ("Words, logo and pictures are right; we may use the pictures.",
              "Our phone, email, website and WhatsApp are right.",
              "The general posts (news, guides, tips) do not advertise a specific property.")
ACKNOWLEDGEMENT = "I have looked at every post and slide that will be approved. " + " ".join(ACK_POINTS)
SOURCE_PAIR = ("source", "not_current")

# What makes a post "the same post" for a decision: what the public sees.
PUBLIC_FIELDS = ("composition", "caption", "hashtags", "title")


class TodayError(ValueError):
    pass


def today_str(now: datetime | None = None) -> str:
    return (now or datetime.now(DUBAI)).astimezone(DUBAI).date().isoformat()


def _restored(p: dict) -> dict:
    """Set once a post came back from Deleted: what was seen or kept before that no longer counts."""
    n = (p.get("review") or {}).get("restored")
    return {"restored": n} if n else {}


def fingerprint(p: dict) -> str:
    blob = json.dumps({k: p.get(k) for k in PUBLIC_FIELDS} | _restored(p), sort_keys=True, default=str)
    return hashlib.sha256(blob.encode()).hexdigest()[:20]


def seen_key(p: dict) -> str:
    """What 'every slide was seen' refers to: this content, in this state (a Ready post that needs a
    fresh look must have its slides looked at again), with these contact details in the footer."""
    return ":".join((fingerprint(p), fresh_review(p) or "", posts.contacts_token()))


def _kept_same(it: dict, p: dict) -> bool:
    """Is this still the post that was kept (what the public sees, its source, and our contact details)?"""
    return it.get("kept_fp") == fingerprint(p) and it.get("kept_cfp") in (None, posts.clearance_fp(p)) and _same_contacts(it)


def _same_contacts(it: dict) -> bool:
    return it.get("kept_contacts") == posts.contacts_token()


def _changed_note(it: dict) -> str:
    return CHANGED_SINCE_KEEP if _same_contacts(it) else posts.CONTACTS_CHANGED


def review_token(p: dict) -> str:
    """What the review screen showed: the words, slides, source and offer of this post, and the company
    details drawn on it. A Keep counts only for this; planning a day, writing a note or writing the same
    contact details in another way does not change it."""
    s = db.get_settings()
    blob = json.dumps([posts.clearance_fp(p), posts.render_inputs_key(p, s | posts.contact_fingerprint(s)), fresh_review(p),
                       *_restored(p).values()], default=str)
    return hashlib.sha256(blob.encode()).hexdigest()[:20]


def _confirmed(it: dict, p: dict | None) -> list[str]:
    """The ticks given on the review screen, while they still belong to this exact material."""
    if not p or not it.get("confirmed"):
        return []
    return it["confirmed"] if it.get("confirmed_key", it.get("kept_cfp")) == posts.clearance_fp(p) else []


def ack_token(p: dict) -> str:
    """The exact version shown on the approval screen, with the contact details it will carry. Approval
    (and Try again) goes ahead only for this version."""
    blob = json.dumps([fingerprint(p), p.get("version"), p.get("status"), p.get("export_file"), fresh_review(p),
                       posts.contacts_token()], default=str)
    return hashlib.sha256(blob.encode()).hexdigest()[:20]


def _seen(it: dict, p: dict | None) -> bool:
    return bool(p and it.get("seen_all") and it.get("seen_key") == seen_key(p))


# ----------------------------------------------------------------- storage

def _load() -> dict | None:
    b = db.get_settings().get(KEY)
    return b if isinstance(b, dict) and isinstance(b.get("items"), list) else None


def _save(batch: dict) -> None:
    db.set_settings({KEY: batch})


def _new_batch(day: str) -> dict:
    return {"date": day, "created_at": db.now_iso(), "prepared": False, "news": None, "items": [],
            "cursor": 0, "result": None}


def _item_from_idea(idea: dict) -> dict:
    payload = {
        "kind": "news" if idea.get("kind") == "news" else "create", "title": idea.get("title"),
        "category": idea.get("category"), "topic_id": idea.get("topic_id"), "news_id": idea.get("news_id"),
        "composition": idea["composition"], "caption": idea.get("caption", ""), "hashtags": idea.get("hashtags"),
        "source": idea.get("source") or {},
        "review": dict({"art": idea.get("art")}, **(idea.get("review") or {})),
    }
    return {"id": db.new_id(), "kind": idea.get("kind") or "evergreen", "label": idea.get("label") or "",
            "title": idea.get("title") or "Post", "category_name": idea.get("category_name") or "",
            "why": idea.get("why") or "", "source": idea.get("source") or {}, "idea": payload,
            "slides": len((idea["composition"] or {}).get("slides") or []),
            "post_id": None, "decision": None, "kept_fp": None, "seen_all": False, "confirmed": [],
            "outcome": None, "note": None}


def _item_from_post(p: dict) -> dict:
    return {"id": db.new_id(), "kind": p.get("kind") or "create", "label": "Developer deal" if claims.is_developer(p) else "",
            "title": p.get("title") or "Post", "category_name": "", "why": "", "source": p.get("source") or {},
            "idea": None, "slides": len((p.get("composition") or {}).get("slides") or []),
            "post_id": p["id"], "decision": None, "kept_fp": None, "seen_all": False, "confirmed": [],
            "outcome": None, "note": None}


def _current(create: bool = False) -> dict | None:
    """Today's batch. A batch from an earlier day is put aside (never deleted) the first time
    today's batch is needed."""
    b = _load()
    day = today_str()
    if b and b.get("date") == day:
        return b
    if not create:
        return None
    if b and b.get("items"):
        db.set_settings({PREVIOUS_KEY: b})
    nb = _new_batch(day)
    _save(nb)
    return nb


def _find(batch: dict, item_id: str) -> dict:
    for it in batch["items"]:
        if it["id"] == item_id:
            return it
    raise TodayError("That post is no longer in today's list. Go back to Today.")


# ----------------------------------------------------------------- reading

def _post_view(p: dict | None) -> dict | None:
    if not p:
        return None
    state, note = posts.export_state(p, verify=claims.is_developer(p))
    return {"id": p["id"], "status": p["status"], "export_state": state, "ready_note": note,
            "thumb_v": posts.thumb_key(p), "caption": p.get("caption") or "", "hashtags": p.get("hashtags") or "",
            "title": p.get("title"), "deleted": bool(p.get("deleted")), "kind": p.get("kind"), "developer": claims.is_developer(p),
            "family": (p.get("review") or {}).get("needs_family"), "hold": family_hold(p),
            "release_token": posts.release_token(p)}


def state() -> dict:
    """Everything the Today screens need, without drawing anything."""
    b = _load()
    day = today_str()
    prev = db.get_settings().get(PREVIOUS_KEY)
    out = {"date": day, "batch": None, "earlier": None, "previous": None}
    if b and b.get("date") != day and b.get("items"):
        out["earlier"] = _summary_of(b)            # yesterday's (or older) batch, not yet put aside
    elif b and b.get("date") == day:
        out["batch"] = _view(b)
    if isinstance(prev, dict) and prev.get("items"):
        out["previous"] = _summary_of(prev)
    return out


def _summary_of(b: dict) -> dict:
    items = b.get("items") or []
    unfinished = 0
    for it in items:
        p = posts.get(it["post_id"]) if it.get("post_id") else None
        if not p or p["status"] == "draft":
            unfinished += 1
    return {"date": b.get("date"), "count": len(items), "unfinished": unfinished}


def _view(b: dict) -> dict:
    items = []
    for it in b["items"]:
        p = posts.get(it["post_id"]) if it.get("post_id") else None
        v = {k: it.get(k) for k in ("id", "kind", "label", "title", "category_name", "why", "source", "slides",
                                    "post_id", "decision", "seen_all", "confirmed", "outcome", "note")}
        v["post"] = _post_view(p)
        st, note = posts.export_state(p, verify=True) if p and p["status"] == "ready" else (None, None)
        v["fresh"] = st if st and st != "current" else None      # approved before, but its files can no longer be offered
        v["fresh_note"] = note if v["fresh"] else None
        if v["fresh"] and it.get("decision") == "keep" and not it.get("kept_fresh"):
            v["decision"], v["outcome"], v["note"] = None, None, None   # kept before the files went out of date: look again
        active = p and v["decision"] == "keep" and (p["status"] == "draft" or v["fresh"])
        if active and not _kept_same(it, p):
            v["changed"] = True          # changed after Keep: shown as "look again", never sent for approval
            v["decision"], v["note"] = None, _changed_note(it)
        v["held"] = family_hold(p, verify=True) if p else None
        v["seen_all"], v["confirmed"] = _seen(it, p), _confirmed(it, p)
        if active:
            v["ack_token"] = ack_token(p)
        if active and not v.get("changed"):
            _checked, why = _eligibility(it, p)
            if why is None and v["held"] and v["held"].startswith(TICKABLE):
                v["held"] = None        # held earlier, but Granddad has now ticked the missing check himself
            v["eligible"], v["family_reason"] = why is None and not v["held"], why or v["held"]
        h = hold(p, verify=True) if p else None
        v["incomplete"] = h if h and h["code"] != "tick" else None
        items.append(v)
    return {"date": b["date"], "prepared": b.get("prepared"), "news": b.get("news"), "cursor": b.get("cursor", 0),
            "items": items, "result": b.get("result"), "carried_from": b.get("carried_from"),
            "acknowledgement": ACKNOWLEDGEMENT, "ack_points": list(ACK_POINTS)}


def idea_thumb(item_id: str) -> bytes | None:
    """A small picture of an idea that has no draft yet, drawn once and kept."""
    b = _current()
    if not b:
        return None
    it = _find(b, item_id)
    if not it.get("idea"):
        return None
    from . import config
    folder = config.DATA_DIR / "today_thumbs"
    f = folder / f"{it['id']}.jpg"
    if not f.is_file():
        folder.mkdir(parents=True, exist_ok=True)
        jpg, _info = posts.preview_jpeg(it["idea"]["composition"], 420)
        f.write_bytes(jpg)
    return f.read_bytes()


# ----------------------------------------------------------------- preparing

def prepare(make_ideas=None, seed: int | None = None) -> dict:
    """Make today's list once. Opening Today again never makes a new list."""
    with db._lock:
        b = _current(create=True)
        if b.get("prepared"):
            return state()
    if make_ideas is None:
        from . import suggest
        make_ideas = lambda: suggest.make_suggestions(db.get_settings(), seed=seed, usable=True)   # noqa: E731
    data = make_ideas()                 # may take a few seconds (the news is checked first)
    with db._lock:
        b = _current(create=True)
        if b.get("prepared"):           # another tap got there first
            return state()
        have = {it.get("title") for it in b["items"]}
        for idea in data.get("ideas") or []:
            if idea.get("title") not in have:
                b["items"].append(_item_from_idea(idea))
        n = data.get("news") or {}
        b["news"] = {"state": n.get("state"), "text": n.get("text"), "checked_at": n.get("checked_at")}
        b["prepared"] = True
        for it in b["items"]:           # an idea that is not finished waits as a draft in Saved posts
            idea = it.get("idea")
            if idea and not it.get("post_id") and posts.unfinished(dict(idea, status="draft")):
                it["post_id"] = (_draft_for(it) or _make_draft(it))["id"]
        _save(b)
    for it in b["items"]:          # draw each small picture once now, so Today opens with pictures
        try:
            if it.get("idea") and not it.get("post_id"):
                idea_thumb(it["id"])
        except Exception as e:     # a picture that cannot be drawn is shown as missing, nothing more
            print("Today: could not draw a small picture:", type(e).__name__)
    return state()


def add_post(pid: str) -> dict:
    """'Use today': add one existing post (for example a developer deal) to today's list.
    It is only added for review; nothing is approved or published."""
    p = posts.get(pid)
    if not p or p.get("deleted"):
        raise TodayError("That post could not be found.")
    if p["status"] == "posted":
        raise TodayError("That post was already posted.")
    with db._lock:
        b = _current(create=True)
        for it in b["items"]:
            if it.get("post_id") == pid:
                if it.get("outcome") == "family" and not family_hold(p):
                    it["outcome"], it["note"] = None, None      # it has been checked: back to normal
                    _save(b)
                if p["status"] == "draft" and it.get("outcome") == "ready":
                    # approved earlier and checked again since: it needs a new look, never an old Keep
                    it.update(decision=None, kept_fp=None, kept_cfp=None, kept_fresh=None, seen_all=False,
                              confirmed=[], outcome=None, note=None)
                    _save(b)
                return {"item_id": it["id"], "added": False, **state()}
        it = _item_from_post(p)
        b["items"].append(it)
        _save(b)
    return {"item_id": it["id"], "added": True, **state()}


def resume_earlier() -> dict:
    """Bring back yesterday's (or the put-aside) list as today's list. Nothing is lost: the list
    it replaces, if any, is put aside in its place."""
    with db._lock:
        b = _load()
        day = today_str()
        prev = db.get_settings().get(PREVIOUS_KEY)
        if b and b.get("date") != day and b.get("items"):
            src = b
        elif isinstance(prev, dict) and prev.get("items"):
            src = prev
            if b and b.get("items"):
                db.set_settings({PREVIOUS_KEY: b})
            else:
                db.set_settings({PREVIOUS_KEY: None})
        else:
            raise TodayError("There is no earlier list to continue.")
        src = dict(src)
        src["carried_from"] = src.get("date")
        src["date"] = day
        src["result"] = None
        _save(src)
    return state()


def start_new_day() -> dict:
    """Put an earlier list aside and start today's (empty, ready for 'Prepare')."""
    with db._lock:
        _current(create=True)
    return state()


# ----------------------------------------------------------------- one post

def _draft_for(item: dict) -> dict | None:
    """The draft this item already made, also when the app stopped before remembering it."""
    if item.get("post_id"):
        p = posts.get(item["post_id"])
        if p:
            return p
    try:
        row = db.one("SELECT id FROM posts WHERE json_extract(review, '$.today_item') = ? ORDER BY created_at LIMIT 1",
                     (item["id"],))
    except Exception:
        row = None
        for q in posts.list_posts(include_deleted=True):
            if (q.get("review") or {}).get("today_item") == item["id"]:
                row = q
                break
    return posts.get(row["id"]) if row else None


def _make_draft(it: dict) -> dict:
    payload = dict(it["idea"])
    payload["review"] = dict(payload.get("review") or {}, today_item=it["id"])
    return posts.create(payload)


def open_item(item_id: str) -> dict:
    """Open one post for review. Makes its draft the first time only."""
    with db._lock:
        b = _current()
        if not b:
            raise TodayError("Today's list is not ready yet. Go back to Today.")
        it = _find(b, item_id)
        p = _draft_for(it)
        if p is None:
            if not it.get("idea"):
                raise TodayError("That post could not be found.")
            p = _make_draft(it)
        if it.get("post_id") != p["id"]:
            it["post_id"] = p["id"]
        b["cursor"] = b["items"].index(it)
        _save(b)
    return review_info(b, it, p)


def review_info(b: dict, it: dict, p: dict) -> dict:
    s = db.get_settings()
    items = checks.checklist_for(p, s)
    specific = []
    ids = {i["id"] for i in items}
    done_by_family = set((p.get("review") or {}).get("family_checked") or []) if family_still_valid(p) else set()
    for i in items:
        if i["id"] in GENERAL_CHECKS or i["id"] == "all_slides" or i["id"] in done_by_family:
            continue                     # this check is already done (and nothing changed since)
        if i["id"] == "not_current" and "source" in ids:
            continue                     # shown together with "source" as one tick
        text = i["text"]
        if i["id"] == "source":
            text = ("I opened the source: the headline, figures and dates match it, and older figures are "
                    "described as history." + checks.to_compare(p))
        specific.append({"id": i["id"], "text": text})
    review = p.get("review") or {}
    held = family_hold(p)
    idx = b["items"].index(it)
    items = _view(b)["items"]
    shown = [v["id"] for v in items if not v["incomplete"] or v["id"] == it["id"]]
    return {"item": items[idx], "review_token": review_token(p), "position": shown.index(it["id"]) + 1, "total": len(shown),
            "post": dict(_post_view(p), source=p.get("source") or {}, category=p.get("category"),
                         caption_final=(posts.final_caption(p, s)
                                        if p["status"] == "draft" or (p["status"] == "ready" and items[idx]["fresh"])
                                        else (p.get("caption") or "")),
                         slides=len((p.get("composition") or {}).get("slides") or [])),
            "specific": specific, "claims": claims.find(p)["compare"], "family_only": bool(items[idx]["incomplete"]), "held": held,
            "needs_date": bool(review.get("needs_date") and not review.get("confirmed_date"))}


def decide(item_id: str, decision: str | None, seen_all: bool = False, confirmed: list | None = None,
           token: str | None = None) -> dict:
    """Keep, Skip or Undo (decision None). Keeping only selects; it never approves. A Keep must carry the
    review_token of the screen it was pressed on: slides seen and ticks given there count for that only."""
    if decision not in ("keep", "skip", None):
        raise TodayError("Unknown choice.")
    with db._lock:
        b = _current()
        if not b:
            raise TodayError("Today's list is not ready yet. Go back to Today.")
        it = _find(b, item_id)
        if decision == "keep":
            p = _draft_for(it)
            if not p:
                raise TodayError("Open the post first.")
            if p.get("deleted"):
                raise TodayError(posts.DELETED)
            h = hold(p)
            if h and h["code"] != "tick":
                raise TodayError(f"This post is not finished yet. {h['reason']}")
            if token != review_token(p):
                raise posts.Conflict(CHANGED_SINCE_OPEN)
            slides = len((p.get("composition") or {}).get("slides") or [])
            seen_before = _seen(it, p)
            if slides > 1 and not (seen_all or seen_before):
                raise TodayError(f"Please look at all {slides} slides first (use Next).")
            it["post_id"] = p["id"]
            it["kept_fp"], it["kept_cfp"] = fingerprint(p), posts.clearance_fp(p)
            it["kept_contacts"] = posts.contacts_token()
            it["seen_key"] = seen_key(p)
            it["kept_fresh"] = fresh_review(p)      # a Keep for an out-of-date Ready post counts only if given now
            it["seen_all"] = bool(seen_all or seen_before)
            allowed = {i["id"] for i in checks.checklist_for(p, db.get_settings())}
            it["confirmed"] = sorted({c for c in (_confirmed(it, p) if confirmed is None else confirmed) if c in allowed})
            it["confirmed_key"] = posts.clearance_fp(p)
        if decision is None:
            it["kept_fp"], it["kept_cfp"], it["kept_fresh"], it["kept_contacts"] = None, None, None, None
        it["decision"] = decision
        it["outcome"], it["note"] = None, None
        idx = b["items"].index(it)
        if decision is not None:
            nxt = next((j for j in range(idx + 1, len(b["items"])) if not b["items"][j].get("decision")), None)
            if nxt is None:
                nxt = next((j for j in range(len(b["items"])) if not b["items"][j].get("decision")), len(b["items"]))
            b["cursor"] = nxt
        else:
            b["cursor"] = idx
        b["result"] = None
        _save(b)
    return state()


def set_cursor(pos: int) -> dict:
    with db._lock:
        b = _current()
        if b:
            b["cursor"] = max(0, min(int(pos), len(b["items"])))
            _save(b)
    return state()


# ----------------------------------------------------------------- approving

def _eligibility(it: dict, p: dict) -> tuple[list[str] | None, str | None]:
    """(checked ids, None) when the app may approve this post now, else (None, what is still needed)."""
    s = db.get_settings()
    review = p.get("review") or {}
    h = posts.unfinished(p)
    if h:
        return None, h["reason"]
    items = checks.checklist_for(p, s)
    confirmed = set(_confirmed(it, p))
    if "source" in confirmed:
        confirmed.add("not_current")
    family_ok = set(review.get("family_checked") or []) if family_still_valid(p) else set()
    missing = []
    for i in items:
        if i["id"] in GENERAL_CHECKS or i["id"] in confirmed or i["id"] in family_ok:
            continue
        if i["id"] == "all_slides" and _seen(it, p):
            continue
        missing.append(i["text"])
    if missing:
        return None, TICKABLE + missing[0]
    return [i["id"] for i in items], None


CHANGED_SINCE_OPEN = "This post was changed after you opened it. Please look at it again."
CHANGED_SINCE_KEEP = "This post was changed after you kept it. Please look at it again."
LOOK_AGAIN = "This post changed after you looked at the approval page. Please look at it again."


def approve(acknowledged: bool, items: list | None = None, retry: list | None = None) -> dict:
    """Approve exactly the kept posts the approval page showed, in the versions it showed
    (items: [{"id", "token", "eligible"}]) once the box is ticked; or, with retry, only items that
    failed before, in the version acknowledged then. Anything else is left as it is. Safe to press
    twice: a post already approved for the same content is not approved again."""
    if retry is None:
        if not acknowledged:
            raise TodayError("Please tick the box to confirm you have looked at the posts.")
        if not isinstance(items, list):
            raise TodayError("Please open the approval page again and tick the box.")
        want = {str(x.get("id")): x for x in items if isinstance(x, dict)}
    else:
        retry = {str(x) for x in retry}
    with db._lock:
        b = _current()
        if not b:
            raise TodayError("Today's list is not ready yet.")
        shown = {v["id"]: v for v in _view(b)["items"]}
        res = {"approved": [], "already": [], "family": [], "changed": [], "failed": [], "at": db.now_iso()}
        for it in b["items"]:
            if it.get("decision") != "keep":
                continue
            if retry is not None:
                if it["id"] not in retry or it.get("outcome") != "failed":
                    continue
                expect = {"token": it.get("acked_token"), "eligible": True}
            else:
                if it["id"] not in want:
                    continue             # not on the page that was acknowledged: left for next time
                expect = want[it["id"]]
            p = _draft_for(it)
            if not p or p.get("deleted"):
                it["outcome"], it["note"] = "failed", "The draft could not be found."
                res["failed"].append(it["id"])
                continue
            if p["status"] == "posted":
                it["outcome"], it["note"] = "ready", None
                res["already"].append(it["id"])
                continue
            fresh = fresh_review(p)
            if p["status"] == "ready" and not fresh:
                it["outcome"], it["note"] = "ready", None
                res["already"].append(it["id"])
                continue
            if fresh and not it.get("kept_fresh"):
                continue                 # approved earlier; its files went out of date since: it needs a fresh look and Keep
            if not _kept_same(it, p):
                it["decision"], it["kept_fp"], it["outcome"] = None, None, "changed"
                it["note"] = _changed_note(it)
                res["changed"].append(it["id"])
                continue
            v = shown.get(it["id"]) or {}
            if v.get("ack_token") != expect.get("token") or bool(v.get("eligible")) != bool(expect.get("eligible")):
                it["decision"], it["kept_fp"], it["outcome"], it["note"] = None, None, "changed", LOOK_AGAIN
                res["changed"].append(it["id"])
                continue
            checked, why = _eligibility(it, p)
            if why or v.get("held"):
                why = why or v["held"]
                it["outcome"], it["note"] = "family", why
                _flag_family(p, why)
                res["family"].append(it["id"])
                continue
            it["acked_token"] = expect.get("token")      # what "Try again" may finish without a new tick
            try:
                done = posts.approve(p["id"], checked)
                r = dict(done.get("review") or {})
                r.update({"approved_via": "today", "acknowledgement": ACKNOWLEDGEMENT,
                          "confirmed_on_review": sorted(set(_confirmed(it, p)))})
                r.pop("needs_family", None)
                db.update("posts", "id", p["id"], {"review": r})
                it["outcome"], it["note"], it["kept_fresh"] = "ready", None, None
                res["approved"].append(it["id"])
            except posts.NotReady as e:
                it["outcome"], it["note"] = "family", str(e)
                _flag_family(posts.get(p["id"]), str(e))
                res["family"].append(it["id"])
            except Exception as e:   # one post failing never stops the others; it can be tried again
                it["outcome"], it["note"] = "failed", f"Could not finish this post ({type(e).__name__}). Try again."
                res["failed"].append(it["id"])
        b["result"] = res
        _save(b)
    return state()


def _flag_family(p: dict | None, why: str) -> None:
    if not p:
        return
    r = dict(p.get("review") or {})
    r["needs_family"] = {"reason": why, "at": db.now_iso()}
    db.update("posts", "id", p["id"], {"review": r})


def family_list() -> list[dict]:
    """Posts that still need something before they can be reviewed or used."""
    out = []
    for p in posts.list_posts():
        h = hold(p)
        if h:
            nf = (p.get("review") or {}).get("needs_family") or {}
            out.append({"id": p["id"], "title": p.get("title"), "kind": p.get("kind"),
                        "reason": h["reason"], "action": h["action"],
                        "at": nf.get("at") or p.get("updated_at"), "thumb_v": posts.thumb_key(p)})
    return out


RENEWED = "renewed_terms"      # asked only when an ended offer is used again


def _offer_answer(p: dict, offer_end) -> dict:
    try:
        return posts.offer_answer(p, offer_end)
    except ValueError as e:
        raise TodayError(str(e)) from e


def family_confirm(pid: str, checked: list[str], version: int | None, confirmed_date: str | None = None,
                   offer_end: dict | None = None, deal: bool = False) -> dict:
    """One person records the specific checks they have done, for exactly the version on their screen.
    The post can then be reviewed in Today. Checking never approves anything. deal is set only by a
    one-picture deal's own screen, which approves in the same step (app/deals.py)."""
    with db._lock:
        p = posts.get(pid)
        if not p or p.get("deleted"):
            raise TodayError("That post could not be found.")
        if p["status"] == "posted":
            raise TodayError("That post was already posted, so it is kept exactly as it was.")
        if not posts.same_version(p, version):
            raise posts.Conflict(posts.STALE_PAGE)
        route = posts.deal_route(p)
        if route == "direct" and not deal:
            raise TodayError(posts.DEAL_ROUTE)
        parent = posts.parent_hold(p)
        if parent:
            raise TodayError(parent["reason"])
        if p["status"] == "ready" and not hold(p, verify=True):
            raise TodayError("This post is already approved. There is nothing to check.")
        r = dict(p.get("review") or {})
        if claims.is_offer(p) and isinstance(offer_end, dict) and offer_end.get("choice") == "unsure":
            r["offer_end"] = _offer_answer(p, offer_end)        # kept for later; nothing is cleared
            if route:                                           # a one-picture deal's doubt also travels with its copies
                d = claims.deal_of(p)
                r["deal"] = dict(d, unsure=dict(d.get("unsure") or {}, expiry=True))
            db.update("posts", "id", pid, {"review": r, "version": int(p["version"]) + 1, "updated_at": db.now_iso()})
            return posts.get(pid)
        if route:
            d = dict(claims.deal_of(p))
            if d.get("asset_id") not in claims.flyers(p) or not posts.deal_original(d):
                raise TodayError(posts.DEAL_ORIGINAL)
            if not (d.get("project") and d.get("developer")):
                raise TodayError(posts.DEAL_NAMES)
            if (d.get("unsure") or {}).get("expiry") and not isinstance(offer_end, dict):
                raise TodayError(f"Please answer: {offers.QUESTION}")
            r["deal"] = {k: v for k, v in d.items() if k not in ("unsure", "tentative")}      # both are answered now
        items = {i["id"] for i in checks.checklist_for(p, db.get_settings())}
        chosen = sorted({c for c in checked or [] if c in items})
        needed = items - GENERAL_CHECKS - {"all_slides"}
        if not needed <= set(chosen):
            raise TodayError("Please tick every check that applies to this post.")
        if not (p.get("caption") or "").strip():
            raise TodayError("Fix this first, then tick again: the caption is empty. Write the words for this post.")
        if claims.is_offer(p):
            r["offer_end"] = _offer_answer(p, offer_end)
            if posts.offer_renewing(p):
                if RENEWED not in (checked or []):
                    raise TodayError("Please confirm that our poster and caption match the developer’s current terms.")
                chosen = sorted({*chosen, RENEWED})
        if confirmed_date:
            r["confirmed_date"] = confirmed_date
        if r.get("needs_date") and not r.get("confirmed_date"):
            raise TodayError("Please enter the article’s date from the source.")
        blockers = posts.validate(pid)["blockers"]
        if blockers:             # ticks never clear a problem the app can see (e.g. a [placeholder])
            raise TodayError("Fix this first, then tick again: " + blockers[0]["message"])
        if claims.is_developer(p) or claims.made_from(p):       # exactly which files were compared
            if not posts.material_ok(p):
                raise TodayError("The developer’s original is missing or was replaced, so there is nothing to compare with. "
                                 "Start again with the developer’s flyer.")
            r["family_files"] = posts.material(dict(p, review=r), fresh=True)
        r["family_checked"] = chosen
        r["family_checked_at"] = db.now_iso()
        r["family_cfp"] = posts.clearance_fp(dict(p, review=r))
        r.pop("family_fp", None)
        if claims.is_developer(p):
            r["family_verified"] = True
        r.pop("needs_family", None)
        fields = {"review": r, "version": int(p["version"]) + 1, "updated_at": db.now_iso()}
        if p["status"] == "ready":
            fields["status"] = "draft"        # its saved files are kept; it is approved again in Today
        db.update("posts", "id", pid, fields)
        return posts.get(pid)


def family_still_valid(p: dict) -> bool:
    return posts.cleared(p)


TICKABLE = "Please tick this check: "     # held only for a tick that can be given on the review screen


def fresh_review(p: dict | None, verify: bool = True) -> str | None:
    """For a Ready post whose saved files can no longer be offered (missing, changed, old company
    contacts or an older footer): that state. It must be looked at, kept and approved again."""
    if not p or p.get("status") != "ready":
        return None
    st = posts.export_state(p, verify=verify)[0]
    return None if st in (None, "current") else st


def hold(p: dict | None, verify: bool = False) -> dict | None:
    """What an unposted post still needs ({code, reason, action}), or None. One rule for Today, Saved
    posts, Developer deals and Family tools. Code "tick" can be finished on the review screen."""
    if not p or p.get("deleted") or p.get("status") not in ("draft", "ready"):
        return None
    h = posts.unfinished(p)
    if h:
        return h
    developer = claims.is_developer(p)
    if p["status"] == "ready":
        if not fresh_review(p, verify or developer):
            return None
        if developer:
            return posts._hold("again", posts.DEV_AGAIN, "Check the deal again")
    nf = (p.get("review") or {}).get("needs_family") or {}
    if nf and not posts.cleared(p):
        reason = (nf.get("reason") or "A check is still needed.").replace("Needs a family check: ", TICKABLE)   # older wording
        return posts._hold("tick" if TICKABLE in reason else "check", reason, "Finish the check")
    return None


def family_hold(p: dict | None, verify: bool = False) -> str | None:
    """The reason from hold(), or None."""
    return (hold(p, verify) or {}).get("reason")
