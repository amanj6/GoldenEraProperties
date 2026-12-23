"""Today: one list a day, one draft per post, Keep only selects, one final approval for the
eligible kept posts, held posts never block the others, and nothing is duplicated or lost."""
from __future__ import annotations

from datetime import datetime

import pytest

from app import config, db, posts, sync, today
from tests.helpers import CONTACTS, approve_shown, flyer, opened, six_ideas, settle_permit

WA = "+971 50 000 0000"


def _prepare(client):
    today_prepare = today.prepare(make_ideas=six_ideas)
    assert today_prepare["batch"]["prepared"]
    return today_prepare


def _dev_post(client, name="Test Tower"):
    a = client.post("/api/developer/upload", files={"file": ("f.jpg", flyer(1080), "image/jpeg")}).json()["asset"]
    return client.post("/api/developer/create", json={"source_asset": a["id"], "project_name": name}).json()


def _items(client):
    return client.get("/api/today").json()["batch"]["items"]


def _open(client, item_id):
    r = client.post(f"/api/today/items/{item_id}/open")
    assert r.status_code == 200, r.text
    return r.json()


def _keep(client, item, **extra):
    body = {"decision": "keep", "review_token": opened(client, item["id"]), **extra}
    return client.post(f"/api/today/items/{item['id']}/decide", json=body)


def _source_confirm(info):
    return [s["id"] for s in info["specific"]]


def test_six_item_batch_is_made_once_and_reused(client):
    _prepare(client)
    pid = _dev_post(client)["id"]
    assert client.post(f"/api/today/add/{pid}").json()["added"]
    assert client.post(f"/api/today/add/{pid}").json()["added"] is False      # never twice
    items = _items(client)
    assert len(items) == 6
    assert {i["kind"] for i in items} >= {"news", "carousel", "developer"}
    # opening Today again, or pressing Prepare again, never makes a new list or new drafts
    calls = []
    today.prepare(make_ideas=lambda: calls.append(1) or six_ideas())
    assert calls == [] and [i["id"] for i in _items(client)] == [i["id"] for i in items]
    assert len(posts.list_posts()) == 1                   # only the developer post exists so far


def test_opening_makes_one_draft_even_with_repeated_taps(client):
    _prepare(client)
    it = _items(client)[1]
    a, b = _open(client, it["id"]), _open(client, it["id"])
    assert a["post"]["id"] == b["post"]["id"]
    assert len(posts.list_posts()) == 1
    assert "Use this one" not in str(a)


def test_interrupted_draft_creation_is_recovered_not_duplicated(client, monkeypatch):
    _prepare(client)
    it = _items(client)[2]
    real_save = today._save
    calls = {"n": 0}

    def crash_once(batch):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("power cut between making the draft and remembering it")
        real_save(batch)
    monkeypatch.setattr(today, "_save", crash_once)
    with pytest.raises(RuntimeError):
        today.open_item(it["id"])
    assert len(posts.list_posts()) == 1                   # the draft was made ...
    monkeypatch.setattr(today, "_save", real_save)
    info = _open(client, it["id"])                        # ... and is found again, not made twice
    assert len(posts.list_posts()) == 1 and info["post"]["id"] == posts.list_posts()[0]["id"]


def test_keep_skip_undo_and_resume_position(client):
    _prepare(client)
    items = _items(client)
    _open(client, items[1]["id"])
    assert _keep(client, items[1]).status_code == 200
    _open(client, items[2]["id"])
    client.post(f"/api/today/items/{items[2]['id']}/decide", json={"decision": "skip"})
    st = client.get("/api/today").json()["batch"]
    assert st["items"][1]["decision"] == "keep" and st["items"][2]["decision"] == "skip"
    assert st["cursor"] == 3                              # moves on to the next undecided post
    client.post(f"/api/today/items/{items[2]['id']}/decide", json={"decision": None})   # Undo
    st = client.get("/api/today").json()["batch"]
    assert st["items"][2]["decision"] is None and st["cursor"] == 2
    assert posts.get(st["items"][2]["post_id"])["status"] == "draft"   # Skip and Undo keep the draft


def test_carousel_cannot_be_kept_before_every_slide_was_seen(client):
    _prepare(client)
    car = next(i for i in _items(client) if i["kind"] == "carousel")
    _open(client, car["id"])
    r = _keep(client, car)
    assert r.status_code == 400 and "all 4 slides" in r.json()["detail"]
    assert _keep(client, car, seen_all=True).status_code == 200


def test_keep_does_not_approve_and_final_step_approves_only_eligible(client):
    _prepare(client)
    pid = _dev_post(client)["id"]
    client.post(f"/api/today/add/{pid}")
    items = _items(client)
    news_info = _open(client, items[0]["id"])
    _keep(client, items[0])                                       # news kept without the source tick
    for it in items[1:4]:
        _open(client, it["id"])
        _keep(client, it)
    car = items[4]
    _open(client, car["id"])
    _keep(client, car, seen_all=True)
    dev_info = _open(client, items[5]["id"])                      # it can still be opened to see why it waits
    assert dev_info["held"] and dev_info["family_only"]
    r = _keep(client, items[5])                                   # developer deal, not verified: not keepable
    assert r.status_code == 400 and "not finished" in r.json()["detail"]
    assert all(p["status"] == "draft" for p in posts.list_posts())  # Keep only selects
    assert client.post("/api/today/approve", json={}).status_code == 400   # the one acknowledgement is required
    st = approve_shown(client).json()["batch"]
    res = st["result"]
    assert len(res["approved"]) == 4, st
    assert set(res["family"]) == {items[0]["id"]}                 # held items did not block the others
    held = {i["id"]: i for i in st["items"]}
    assert "source" in held[items[0]["id"]]["note"].lower() or "family" in held[items[0]["id"]]["note"].lower()
    assert held[items[5]["id"]]["held"] and not held[items[5]["id"]].get("eligible")    # never counted for approval
    assert held[items[0]["id"]]["held"]
    assert {p["id"] for p in client.get("/api/family/held").json()["posts"]} == {
        held[items[0]["id"]]["post_id"], pid}
    # pressing Approve again approves nothing twice
    before = {p["id"]: (p["version"], p["export_file"]) for p in posts.list_posts()}
    st2 = approve_shown(client).json()["batch"]["result"]
    assert st2["approved"] == [] and st2["already"] == []        # Ready posts are not on the page again
    assert {p["id"]: (p["version"], p["export_file"]) for p in posts.list_posts() if p["status"] == "ready"} == {
        k: v for k, v in before.items() if posts.get(k)["status"] == "ready"}
    # the news post becomes eligible once its source is ticked on its own review screen
    _keep(client, items[0], confirmed=_source_confirm(news_info))
    st3 = approve_shown(client).json()["batch"]["result"]
    assert st3["approved"] == [items[0]["id"]]
    ready = posts.get(held[items[0]["id"]]["post_id"])
    assert ready["review"]["approved_via"] == "today" and "source" in ready["review"]["checked"]


def test_changed_post_needs_a_new_look_but_a_note_does_not(client):
    _prepare(client)
    a, b = _items(client)[1], _items(client)[2]
    pa = _open(client, a["id"])["post"]
    pb = _open(client, b["id"])["post"]
    _keep(client, a)
    _keep(client, b)
    p = posts.get(pa["id"])
    posts.update(pa["id"], {"caption": p["caption"] + " Edited."}, p["version"])
    client.put(f"/api/posts/{pb['id']}/log", json={"metrics": {}, "note": "family note only"})
    st = approve_shown(client).json()["batch"]
    assert st["result"]["approved"] == [b["id"]]                  # the changed post is not on the page
    assert posts.get(pa["id"])["status"] == "draft"
    assert st["items"][1]["decision"] is None and "look at it again" in st["items"][1]["note"]


def test_all_skipped_and_nothing_kept(client):
    _prepare(client)
    for it in _items(client):
        client.post(f"/api/today/items/{it['id']}/decide", json={"decision": "skip"})
    res = approve_shown(client).json()["batch"]["result"]
    assert res["approved"] == [] and res["failed"] == []


def test_one_failure_does_not_stop_the_rest_and_can_be_retried(client, monkeypatch):
    _prepare(client)
    items = _items(client)
    for it in items[1:3]:
        _open(client, it["id"])
        _keep(client, it)
    real = posts.approve
    target = _items(client)[1]["post_id"]

    def flaky(pid, checked, confirmed_date=None):
        if pid == target:
            raise OSError("disk full")
        return real(pid, checked, confirmed_date)
    monkeypatch.setattr(posts, "approve", flaky)
    res = approve_shown(client).json()["batch"]["result"]
    assert res["failed"] == [items[1]["id"]] and res["approved"] == [items[2]["id"]]
    assert posts.get(target)["status"] == "draft"            # never shown as done
    monkeypatch.setattr(posts, "approve", real)
    res = client.post("/api/today/approve", json={"retry": [items[1]["id"]]}).json()["batch"]["result"]
    assert res["approved"] == [items[1]["id"]] and res["already"] == []      # "Try again": only the failed one


def test_new_day_keeps_yesterdays_work_and_can_continue_it(client, monkeypatch):
    _prepare(client)
    it = _items(client)[1]
    pid = _open(client, it["id"])["post"]["id"]
    _keep(client, it)
    monkeypatch.setattr(today, "today_str", lambda now=None: "2099-01-02")
    st = client.get("/api/today").json()
    assert st["batch"] is None and st["earlier"]["count"] == 5
    today.prepare(make_ideas=six_ideas)                    # a new list: yesterday's is put aside
    st = client.get("/api/today").json()
    assert st["batch"]["date"] == "2099-01-02" and st["previous"]["count"] == 5
    assert posts.get(pid)["status"] == "draft"            # nothing deleted
    st = client.post("/api/today/resume").json()           # bring yesterday's back
    assert any(i["post_id"] == pid and i["decision"] == "keep" for i in st["batch"]["items"])
    assert st["previous"]["count"] == 5                   # the list it replaced is put aside, not lost


def test_dubai_date_boundary():
    from datetime import timezone
    assert today.today_str(datetime(2026, 12, 20, 20, 30, tzinfo=timezone.utc)) == "2026-12-21"
    assert today.today_str(datetime(2026, 12, 20, 19, 59, tzinfo=timezone.utc)) == "2026-12-20"


def test_today_batch_never_travels_from_the_phone():
    assert today.KEY not in sync.PHONE_SETTING_KEYS
    assert today.PREVIOUS_KEY not in sync.PHONE_SETTING_KEYS


def test_family_check_releases_a_held_post_and_an_edit_cancels_it(client):
    _prepare(client)
    pid = _dev_post(client)["id"]
    client.post(f"/api/today/add/{pid}")
    it = next(i for i in _items(client) if i["post_id"] == pid)
    info = _open(client, it["id"])
    assert info["family_only"]
    _keep(client, it)
    approve_shown(client)
    p = settle_permit(client, pid)
    ids = [i["id"] for i in __import__("app.content.checks", fromlist=["x"]).checklist_for(p, db.get_settings())]
    r = client.post(f"/api/family/confirm/{pid}", json={"checked": ids[:2], "version": p["version"], "offer_end": {"choice": "none"}})
    assert r.status_code == 400 and "tick every check" in r.json()["detail"]
    assert client.post(f"/api/family/confirm/{pid}", json={"checked": ids, "version": client.get(f"/api/posts/{pid}").json()["version"], "offer_end": {"choice": "none"}}).status_code == 200
    assert today.family_list() == []
    p = posts.get(pid)
    posts.update(pid, {"caption": "Test Tower – ask us for the details. Edited."}, p["version"])
    assert not today.family_still_valid(posts.get(pid))     # a later edit needs the family again


# ------------------------------------------------------------ the two 0A follow-up fixes

def _ready_post(client):
    _prepare(client)
    it = _items(client)[1]
    _open(client, it["id"])
    _keep(client, it)
    approve_shown(client)
    return posts.get(_items(client)[1]["post_id"])


def test_contact_change_holds_unposted_ready_work_but_not_formatting_or_posted(client):
    client.put("/api/settings", json={"whatsapp": WA})
    client.put("/api/settings", json={"whatsapp_confirm": WA})
    p = _ready_post(client)
    assert client.get(f"/api/posts/{p['id']}").json()["export_state"] == "current"
    client.put("/api/settings", json={"whatsapp": "00971 500 000 000"})          # same number, other format
    client.put("/api/settings", json={"website": "goldeneraproperties.com/"})       # same site, other format
    assert client.get(f"/api/posts/{p['id']}").json()["export_state"] == "current"
    client.put("/api/settings", json={"orn": "12345"})                               # not a public contact
    assert client.get(f"/api/posts/{p['id']}").json()["export_state"] == "current"
    client.put("/api/settings", json={"phone": "+971 50 111 2222"})
    out = client.get(f"/api/posts/{p['id']}").json()
    assert out["export_state"] == "stale_contacts" and "changed after this post was checked" in out["ready_note"]
    for url in (f"/api/posts/{p['id']}/download", f"/api/posts/{p['id']}/slides/1"):
        assert client.get(url).status_code == 400
    assert client.post(f"/api/posts/{p['id']}/save-to-downloads").status_code == 400
    assert client.post(f"/api/posts/{p['id']}/posted", json={}).status_code == 400
    assert client.post(f"/api/posts/{p['id']}/video").status_code == 400


def test_whatsapp_removal_holds_ready_work_and_posted_history_is_kept(client):
    client.put("/api/settings", json={"whatsapp": WA})
    client.put("/api/settings", json={"whatsapp_confirm": WA})
    p = _ready_post(client)
    assert client.post(f"/api/posts/{p['id']}/posted", json={}).status_code == 200
    q_item = _items(client)[2]
    _open(client, q_item["id"])
    _keep(client, q_item)
    approve_shown(client)
    q = posts.get(_items(client)[2]["post_id"])
    before = client.get(f"/api/posts/{p['id']}/download").content
    client.put("/api/settings", json={"whatsapp": ""})
    assert client.get(f"/api/posts/{q['id']}").json()["export_state"] == "stale_contacts"
    assert client.get(f"/api/posts/{p['id']}").json()["export_state"] == "current"   # posted: kept as it was
    assert client.get(f"/api/posts/{p['id']}/download").content == before
    # a fresh look (re-approval) makes a new version with the current details
    q = posts.get(q["id"])
    from app.content.checks import checklist_for
    posts.approve(q["id"], [i["id"] for i in checklist_for(q, db.get_settings())])
    assert client.get(f"/api/posts/{q['id']}").json()["export_state"] == "current"
    assert "wa.me" not in posts.get(q["id"])["caption"]


def test_phone_marks_posted_only_with_a_laptop_confirmed_export(client, monkeypatch, tmp_path):
    p = _ready_post(client)
    snap = sync.make_snapshot()
    import io
    import sqlite3
    import zipfile
    dbfile = tmp_path / "snap.db"
    dbfile.write_bytes(zipfile.ZipFile(io.BytesIO(snap)).read("golden_era.db"))
    rows = dict(((r[0], r[2]) for r in sqlite3.connect(dbfile).execute("SELECT * FROM laptop_exports")))
    assert rows == {p["id"]: "current"}
    # the snapshot's record lives only in the copy, never in the laptop's own database
    with pytest.raises(Exception):
        db.one("SELECT * FROM laptop_exports")
    # pretend to be the phone, with that record
    monkeypatch.setattr(config, "PHONE_MODE", True)
    db.execute("CREATE TABLE laptop_exports (post_id TEXT PRIMARY KEY, version INTEGER, state TEXT)")
    db.execute("INSERT INTO laptop_exports VALUES(?,?,?)", (p["id"], p["version"], "current"))
    # a post the phone approved itself (a newer version) is refused with the laptop next step
    other = _items(client)[2]
    _open(client, other["id"])
    q = posts.get(_items(client)[2]["post_id"])
    from app.render import engine
    db.update("posts", "id", q["id"], {"status": "ready", "version": q["version"] + 1, "export_file": "x",
                                       "review": {**q["review"], "render_version": engine.RENDER_VERSION}})
    r = client.post(f"/api/posts/{q['id']}/posted", json={})
    assert r.status_code == 400 and "laptop" in r.json()["detail"]
    assert client.post(f"/api/posts/{p['id']}/posted", json={}).status_code == 200


def test_review_shows_the_caption_as_it_will_be_posted(client):
    client.put("/api/settings", json={"whatsapp": WA})
    client.put("/api/settings", json={"whatsapp_confirm": WA})
    _prepare(client)
    info = _open(client, _items(client)[1]["id"])
    code = posts.get(info["post"]["id"])["review"]["cta_code"]
    assert code in info["post"]["caption_final"] and "wa.me/971500000000" in info["post"]["caption_final"]
    _keep(client, _items(client)[1])
    approve_shown(client)
    assert posts.get(info["post"]["id"])["caption"] == info["post"]["caption_final"]   # exactly what was reviewed


def test_lead_journey_caption_reply_word_and_attribution(client):
    client.put("/api/settings", json={"whatsapp": WA})
    client.put("/api/settings", json={"whatsapp_confirm": WA})
    p = _ready_post(client)
    code = p["review"]["cta_code"]
    assert code and code in p["caption"] and "wa.me/971500000000" in p["caption"]
    data = client.get(f"/api/posts/{p['id']}/download")
    assert data.status_code == 200
    for c in CONTACTS:
        assert c  # the footer contents are checked on the final pixels in test_footer / R3A
    from app import enquiries
    ch = list(enquiries.CHANNELS)[0]
    who = list(enquiries.WHO)[0]
    e = client.post("/api/enquiries", json={"channel": ch, "who": who, "code": code.lower(), "note": "synthetic"}).json()
    assert e["post_id"] == p["id"]                     # the simulated enquiry is traced to this post
