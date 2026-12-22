"""Milestone 1B, change 3: every developer offer has a known end, checked again on the Dubai clock at
approval and at each hand-over. Nothing runs on a timer."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app import ai_budget, config, db, posts, today
from app.content import offers
from app.content.checks import checklist_for
from tests.helpers import approve_shown, check_deal, comp_for, contacts_seen, flyer, opened, six_ideas

DAY = (offers.now() + timedelta(days=10)).date()          # a Dubai date well ahead of today


def at(day, hhmm="12:00", secs=0):
    h, m = map(int, hhmm.split(":"))
    return datetime(day.year, day.month, day.day, h, m, secs, tzinfo=offers.DUBAI)


@pytest.fixture
def clock(monkeypatch):
    def set_to(moment):
        monkeypatch.setattr(offers, "now", lambda: moment)
    return set_to


def upload(client, seed=1):
    return client.post("/api/developer/upload", files={"file": ("f.jpg", flyer(1080, seed), "image/jpeg")}).json()["asset"]["id"]


def deal(client, asset=None, seed=1):
    return client.post("/api/developer/create", json={"source_asset": asset or upload(client, seed), "project_name": "Demo Tower"}).json()["id"]


def ends(day=DAY, time=None, **kw):
    return {"offer_end": {"choice": "date", "date": str(day)} | ({"time": time} if time else {}) | kw}


def approve(client, pid):
    p = posts.get(pid)
    ids = [i["id"] for i in checklist_for(p, db.get_settings())]
    return client.post(f"/api/posts/{pid}/approve", json={"contacts_token": contacts_seen(), "checked": ids, "version": p["version"]})


def ready_deal(client, **end):
    pid = deal(client)
    r = check_deal(client, pid, **(end or ends()))
    assert r.status_code == 200, r.text
    assert approve(client, pid).status_code == 200
    return pid


def releases(client, pid, token):
    """Every way the finished post can reach a customer."""
    return {"download": client.get(f"/api/posts/{pid}/download?token={token}").status_code,
            "caption": client.get(f"/api/posts/{pid}/caption?token={token}").status_code,
            "save": client.post(f"/api/posts/{pid}/save-to-downloads", json={"token": token}).status_code}


# ------------------------------------------------------------------ the answer

def test_no_answer_is_never_taken_as_no_expiry(client):
    pid = deal(client)
    for empty in (None, {}, {"choice": ""}, {"choice": "date"}, {"choice": "date", "date": ""}, {"date": str(DAY)}, "none"):
        r = check_deal(client, pid, offer_end=empty)
        assert r.status_code == 400 and "end" in r.json()["detail"], empty
    assert posts.get(pid)["review"].get("offer_end") is None and approve(client, pid).status_code == 400


@pytest.mark.parametrize("bad", [{"date": "2026-02-30"}, {"date": "05/01/2027"}, {"date": "2020-01-01"},
                                 {"date": str(DAY), "time": "25:00"}, {"date": str(DAY), "time": "soon"}])
def test_wrong_or_past_dates_are_refused(client, bad):
    assert check_deal(client, deal(client), offer_end={"choice": "date"} | bad).status_code == 400


def test_confirmed_no_stated_end_is_accepted_and_kept(client):
    pid = ready_deal(client, offer_end={"choice": "none"})
    assert set(releases(client, pid, posts.release_token(posts.get(pid))).values()) == {200}


@pytest.mark.parametrize("words", ["Last day to book!", "Offer ends 5 January.", "Hurry, today only."])
def test_time_sensitive_words_need_a_real_deadline(client, words):
    pid = deal(client)
    p = posts.get(pid)
    client.put(f"/api/posts/{pid}", json={"caption": f"Demo Tower. {words}", "version": p["version"]})
    r = check_deal(client, pid, offer_end={"choice": "none"})
    assert r.status_code == 400 and "real end date" in r.json()["detail"]
    assert check_deal(client, pid, **ends()).status_code == 200


def test_not_sure_saves_the_draft_and_holds_only_the_deal(client):
    pid = deal(client)
    r = client.post(f"/api/family/confirm/{pid}", json={"version": posts.get(pid)["version"], "offer_end": {"choice": "unsure"}})
    assert r.status_code == 200 and r.json()["review"]["offer_end"]["choice"] == "unsure" and r.json()["hold"]
    assert approve(client, pid).status_code == 400
    assert check_deal(client, pid, **ends()).status_code == 200 and approve(client, pid).status_code == 200


def test_a_request_cannot_bring_its_own_answer(client):
    p = client.post("/api/posts", json={"kind": "developer", "title": "X", "caption": "Words.", "composition": comp_for("editorial"),
                                        "review": {"offer_end": {"choice": "none"}, "family_verified": True}}).json()
    assert "offer_end" not in p["review"] and p["hold"]
    assert client.put(f"/api/posts/{p['id']}", json={"review_patch": {"offer_end": {"choice": "none"}}, "version": p["version"]}).status_code == 400


def test_a_different_answer_needs_a_new_check(client):
    pid = ready_deal(client)
    r = dict(posts.get(pid)["review"])
    r["offer_end"] = dict(r["offer_end"], date=str(DAY + timedelta(days=30)))
    db.update("posts", "id", pid, {"review": r})
    assert client.get(f"/api/posts/{pid}").json()["hold"]["code"] == "deal"


# ------------------------------------------------------------------ the Dubai clock

def test_date_only_is_good_through_that_dubai_day():
    o = {"choice": "date", "date": str(DAY)}
    assert offers.ends_at(o) == at(DAY + timedelta(days=1), "00:00")


@pytest.mark.parametrize("end,last_ok,first_bad", [
    ({}, at(DAY, "23:59", 59), at(DAY + timedelta(days=1), "00:00")),
    ({"time": "17:00"}, at(DAY, "16:59", 59), at(DAY, "17:00")),
    ({"time": "00:00"}, at(DAY - timedelta(days=1), "23:59", 59), at(DAY, "00:00"))])
def test_boundaries_at_every_hand_over(client, clock, end, last_ok, first_bad):
    pid = ready_deal(client, **ends(**end))
    token = client.get(f"/api/posts/{pid}").json()["release_token"]         # a screen that stays open
    clock(last_ok.astimezone(timezone.utc))                                 # any clock zone, same moment
    assert set(releases(client, pid, token).values()) == {200}
    clock(first_bad)
    assert set(releases(client, pid, token).values()) == {400}
    assert client.post(f"/api/posts/{pid}/posted", json={"token": token, "date": str(DAY)}).status_code == 400
    assert client.get(f"/api/posts/{pid}").json()["hold"]["code"] == "expired"
    assert posts.get(pid)["status"] == "ready" and posts.export_state(posts.get(pid), verify=True)[0] == "current"   # files kept


def test_offer_that_ends_during_an_open_review_is_not_approved(client, clock):
    today.prepare(make_ideas=six_ideas)
    pid = deal(client)
    check_deal(client, pid, **ends())
    client.post(f"/api/today/add/{pid}")
    clock(at(DAY, "23:58"))
    items = client.get("/api/today").json()["batch"]["items"]
    mine = next(i for i in items if i["post_id"] == pid)
    for it in (items[0], mine):
        info = client.post(f"/api/today/items/{it['id']}/open").json()
        client.post(f"/api/today/items/{it['id']}/decide", json={"decision": "keep", "review_token": opened(client, it['id']), "confirmed": [c["id"] for c in info["specific"]]})
    shown = client.get("/api/today").json()
    clock(at(DAY + timedelta(days=1), "00:00"))
    done = approve_shown(client, shown).json()["batch"]
    assert mine["id"] not in done["result"]["approved"] and posts.get(pid)["status"] == "draft"
    assert next(i for i in done["items"] if i["id"] == mine["id"])["incomplete"]["code"] == "expired"


def test_zero_eligible_items_is_a_calm_empty_review(client, clock):
    today.prepare(make_ideas=lambda: {"ideas": [], "swipe": None})
    pid = deal(client)
    check_deal(client, pid, **ends())
    client.post(f"/api/today/add/{pid}")
    assert sum(not i["incomplete"] for i in client.get("/api/today").json()["batch"]["items"]) == 1
    clock(at(DAY + timedelta(days=1), "00:00"))
    st = client.get("/api/today").json()
    assert all(i["incomplete"] for i in st["batch"]["items"]) and posts.get(pid)["status"] == "draft"
    assert client.get("/api/developer/deals").json()["held"][0]["action"] == "Add current terms"


def test_ai_spending_dates_stay_on_utc(clock):
    before = ai_budget.now().tzinfo
    clock(at(DAY))
    assert before == timezone.utc and ai_budget.now().tzinfo == timezone.utc


# ------------------------------------------------------------------ Posted history

def test_posted_before_the_end_can_still_be_recorded(client, clock):
    pid = ready_deal(client)
    token = client.get(f"/api/posts/{pid}").json()["release_token"]
    clock(at(DAY + timedelta(days=3)))
    def mark(**b):
        return client.post(f"/api/posts/{pid}/posted", json={"token": token} | b)
    assert mark(before_end=True).status_code == 400                                          # no date given
    assert mark(before_end=True, date=str(DAY + timedelta(days=1))).status_code == 400       # after it ended
    assert mark(date=str(DAY)).status_code == 400                                            # not stated by a person
    assert mark(before_end=True, date=str(DAY)).status_code == 200
    assert client.get(f"/api/posts/{pid}/download").status_code == 200                       # history stays open


def test_posted_history_is_untouched_by_the_end(client, clock):
    pid = ready_deal(client)
    client.post(f"/api/posts/{pid}/posted", json={"token": posts.release_token(posts.get(pid))})
    before, files = posts.get(pid), sorted((config.DATA_DIR / "exports").glob("*"))
    clock(at(DAY + timedelta(days=3)))
    client.get("/api/posts"), client.get("/api/today")
    assert posts.get(pid) == before and sorted((config.DATA_DIR / "exports").glob("*")) == files
    assert client.get(f"/api/posts/{pid}").json()["hold"] is None


# ------------------------------------------------------------------ renewal and older deals

def test_older_ready_deal_without_an_answer_waits(client):
    pid = ready_deal(client)
    r = dict(posts.get(pid)["review"])
    r.pop("offer_end")
    db.update("posts", "id", pid, {"review": r})
    r["family_cfp"] = posts.clearance_fp(posts.get(pid))
    db.update("posts", "id", pid, {"review": r})
    p = client.get(f"/api/posts/{pid}").json()
    assert p["hold"]["action"] == "Confirm expiry" and set(releases(client, pid, p["release_token"]).values()) == {400}


def test_renewal_needs_current_terms_every_way_round(client, clock, monkeypatch):
    old = upload(client)
    pid = deal(client, old)
    assert check_deal(client, pid, **ends()).status_code == 200 and approve(client, pid).status_code == 200
    unused = upload(client, seed=5)                                          # uploaded while the offer was open
    later = DAY + timedelta(days=2)
    clock(at(later))
    new = DAY + timedelta(days=60)
    def refused(which, **kw):
        r = check_deal(client, which, **kw)
        assert r.status_code == 400 and "current terms" in r.json()["detail"], r.text
    refused(pid, **ends(new))
    refused(pid, offer_end={"choice": "none"})
    refused(pid, **ends(new, terms_asset=old))
    refused(pid, **ends(new, terms_asset=unused))
    client.post(f"/api/family/confirm/{pid}", json={"version": posts.get(pid)["version"], "offer_end": {"choice": "unsure"}})
    refused(pid, **ends(new))                                                # "not sure" first changes nothing
    refused(client.post(f"/api/posts/{pid}/duplicate").json()["id"], **ends(new))
    refused(deal(client, old), **ends(new))                                  # a new deal from the old flyer
    refused(deal(client, upload(client)), **ends(new))                       # the same file uploaded again
    monkeypatch.setattr(db, "now_iso", lambda: at(later, "12:30").astimezone(timezone.utc).isoformat())
    refused(pid, **ends(new, terms_asset=upload(client)))                    # the old flyer again is not new terms
    terms = upload(client, seed=9)
    ids = [i["id"] for i in checklist_for(posts.get(pid), db.get_settings())] + ["renewed_terms"]
    assert check_deal(client, pid, checked=ids, **ends(new, terms_asset=terms)).status_code == 200
    p = client.get(f"/api/posts/{pid}").json()
    assert p["status"] == "draft" and p["support"]["asset_id"] == terms and not p["hold"]
    assert approve(client, pid).status_code == 200


def renewal(client, clock, monkeypatch, caption=None):
    """An approved deal whose offer has ended, and the developer's newer terms."""
    pid = deal(client)
    if caption:
        client.put(f"/api/posts/{pid}", json={"caption": caption, "version": posts.get(pid)["version"]})
    assert check_deal(client, pid, **ends()).status_code == 200 and approve(client, pid).status_code == 200
    later = DAY + timedelta(days=2)
    clock(at(later))
    monkeypatch.setattr(db, "now_iso", lambda: at(later, "12:30").astimezone(timezone.utc).isoformat())
    return pid, upload(client, seed=9), DAY + timedelta(days=60)


def test_renewal_needs_a_person_to_match_poster_and_caption_with_the_new_terms(client, clock, monkeypatch):
    old_words = f"Demo Tower. Offer ends {DAY.day} {DAY:%B %Y}."
    pid, terms, new = renewal(client, clock, monkeypatch, old_words)
    before = posts.get(pid)
    r = check_deal(client, pid, **ends(new, terms_asset=terms))              # every ordinary tick, old words and flyer
    assert r.status_code == 400 and "poster and caption" in r.json()["detail"]
    assert posts.get(pid) == before and client.get(f"/api/posts/{pid}/download").status_code == 400
    p = client.put(f"/api/posts/{pid}", json={"caption": "Demo Tower. Ask for the current offer.", "version": before["version"]}).json()
    assert client.get(f"/api/posts/{pid}/checklist").json()["offer"]["renewing"]
    ids = [i["id"] for i in checklist_for(posts.get(pid), db.get_settings())] + ["renewed_terms"]
    assert check_deal(client, pid, checked=ids, **ends(new, terms_asset=terms)).status_code == 200
    assert "renewed_terms" in posts.get(pid)["review"]["family_checked"] and approve(client, pid).status_code == 200
    # a later change to a renewed deal is matched with the new terms again
    client.put(f"/api/posts/{pid}", json={"caption": "Demo Tower. New words.", "version": posts.get(pid)["version"]})
    assert check_deal(client, pid, **ends(new)).status_code == 400
    assert check_deal(client, pid, checked=ids, **ends(new)).status_code == 200


def test_new_terms_survive_a_visit_to_the_editor_and_can_become_the_new_poster(client, clock, monkeypatch):
    pid, terms, new = renewal(client, clock, monkeypatch)
    client.post(f"/api/family/confirm/{pid}", json={"version": posts.get(pid)["version"], "offer_end": {"choice": "unsure", "terms_asset": terms}})
    offer = client.get(f"/api/posts/{pid}/checklist").json()["offer"]
    assert offer["renewing"] and not offer["needs_terms"] and offer["end"]["terms_asset"] == terms
    fresh = deal(client, terms)                                              # the newer flyer replaces the old artwork
    assert not client.get(f"/api/posts/{fresh}/checklist").json()["offer"]["renewing"]
    assert check_deal(client, fresh, **ends(new)).status_code == 200
    assert client.get(f"/api/posts/{pid}").json()["hold"]                     # the old artwork stays held


def test_ordinary_deals_get_no_extra_renewal_step(client):
    pid = deal(client)
    assert client.get(f"/api/posts/{pid}/checklist").json()["offer"]["renewing"] is False
    assert check_deal(client, pid, **ends()).status_code == 200


def test_other_posts_are_not_asked_about_offers(client):
    p = client.post("/api/posts", json={"title": "Guide", "category": "education", "caption": "Words.", "composition": comp_for("editorial")}).json()
    assert not p["hold"] and "offer" not in client.get(f"/api/posts/{p['id']}/checklist").json()
    assert approve(client, p["id"]).status_code == 200
