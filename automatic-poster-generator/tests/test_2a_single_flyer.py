"""Milestone 2A, first increment (off by default): one screen checks and approves a one-picture developer
deal. Synthetic flyers only; every rule is asked of the server, never of the page."""
from __future__ import annotations

import json
import shutil
import subprocess
import threading
from datetime import datetime
from pathlib import Path

import pytest

from app import config, db, deals, posts, sync, today
from app.content import claims, offers
from app.content.checks import checklist_for
from app.render import engine
from tests.helpers import approve_shown, check_deal, comp_for, contacts_seen, flyer, opened, six_ideas

ALL = ["facts", "private", "current", "permission"]
NAMES = {"project": "Demo Tower", "developer": "Sample Developers"}


@pytest.fixture(autouse=True)
def _on(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "SINGLE_FLYER_DEALS", True)
    monkeypatch.setattr(posts, "downloads_dir", lambda: tmp_path / "Downloads")


@pytest.fixture
def off(monkeypatch):
    return lambda: monkeypatch.setattr(config, "SINGLE_FLYER_DEALS", False)


@pytest.fixture
def clock(monkeypatch):
    dubai = offers.now().tzinfo
    return lambda *a: monkeypatch.setattr(offers, "now", lambda: datetime(*a, tzinfo=dubai))


def start(client, seed=1):
    r = client.post("/api/deals", files={"file": ("f.jpg", flyer(1080, seed), "image/jpeg")})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def view(client, pid):
    r = client.get(f"/api/deals/{pid}")
    assert r.status_code == 200, r.text
    return r.json()


def save(client, pid, **kw):
    return client.post(f"/api/deals/{pid}/save", json={"version": posts.get(pid)["version"]} | kw)


def named(client, seed=1):
    pid = start(client, seed)
    assert save(client, pid, **NAMES).status_code == 200
    return pid


def body(v, **kw):
    return {"version": v["version"], "review_token": v["review_token"], "contacts_token": v["contacts_token"], "confirmed": ALL,
            "statement": True, "permit": "checked", "offer_end": {"choice": "none"}} | kw


def press(client, pid, v=None, **kw):
    return client.post(f"/api/deals/{pid}/approve", json=body(v or view(client, pid), **kw))


def ready(client, seed=1, **kw):
    pid = named(client, seed)
    r = press(client, pid, **kw)
    assert r.status_code == 200 and r.json()["status"] == "ready", r.text
    return pid


def exports():
    root = config.DATA_DIR / "exports"
    return {f.relative_to(root).as_posix(): f.read_bytes() for f in root.rglob("*") if f.is_file()}


def old_routes_refuse(client, pid):
    """Every other way to approve or hand over: none may work, and none may change the post."""
    before = posts.get(pid)
    ids = [i["id"] for i in checklist_for(before, db.get_settings())]
    assert check_deal(client, pid).status_code >= 400
    assert client.post(f"/api/posts/{pid}/approve", json={"checked": ids, "version": before["version"], "contacts_token": contacts_seen()}).status_code >= 400
    with pytest.raises((posts.NotReady, posts.Conflict)):
        posts.approve(pid, ids)
    for path in ("download", "caption?token=x"):
        assert client.get(f"/api/posts/{pid}/{path}").status_code >= 400
    assert client.post(f"/api/posts/{pid}/save-to-downloads").status_code >= 400
    after = posts.get(pid)
    assert (after["status"], after["version"], after["export_file"]) == (before["status"], before["version"], before["export_file"])


# ------------------------------------------------------------------ the simple journey

def test_a_picture_is_saved_at_once_and_waits_for_both_names(client):
    pid = start(client)
    p = posts.get(pid)
    assert p["review"]["deal"]["sha256"] and "OffPlan" not in p["hashtags"] and p["title"] == "Developer deal"
    assert [x["id"] for x in client.get("/api/developer/deals").json()["held"]] == [pid]
    for names in ({}, {"project": "Demo Tower"}, {"project": "", "developer": "Sample Developers"}):
        assert save(client, pid, **names).status_code == 200
        r = press(client, pid)
        assert r.status_code == 400 and "names" in r.json()["detail"]
    for bad in ("N/A", "unknown", "TBC", "[Project name]", "-"):
        assert save(client, pid, project=bad).status_code == 400
    old_routes_refuse(client, pid)


def test_one_approval_gives_exactly_the_caption_and_picture_shown(client):
    pid = named(client)
    v = view(client, pid)
    assert v["words"] == deals.neutral_caption("Demo Tower", "Sample Developers") and "price" not in v["caption"].lower()
    assert v["original"] and v["preview"] and not v["problems"] and v["blocked"] is None
    p = press(client, pid, v).json()
    assert p["status"] == "ready" and not p["posted_date"] and p["caption"] == v["caption"] and p["hashtags"] == v["hashtags"]
    seen = v["caption"] + "\n\n" + v["hashtags"]
    assert client.get(f"/api/posts/{pid}/caption", params={"token": p["release_token"]}).json()["text"] == seen
    assert client.get(f"/api/posts/{pid}/download", params={"token": p["release_token"]}).status_code == 200
    assert client.post(f"/api/posts/{pid}/save-to-downloads").status_code == 200
    files = list(posts.downloads_dir().rglob("caption.txt"))
    assert len(files) == 1 and files[0].read_text(encoding="utf-8").rstrip("\r\n") == seen
    d = client.get("/api/developer/deals").json()
    assert [x["id"] for x in d["verified"]] == [pid] and not d["held"]
    code = p["review"]["cta_code"]
    assert code and code in p["caption"]                              # an enquiry can still be traced to this post
    assert set(p["review"]["family_checked"]) >= {"old_contact", "project_details", "current_offer", "broker_lines", "permission", "permit"}


def test_each_answer_is_needed_and_the_server_ignores_claims_of_its_own(client):
    pid = named(client)
    v = view(client, pid)
    for kw in ({"confirmed": ALL[1:]}, {"confirmed": ALL[:3]}, {"confirmed": []}, {"confirmed": "facts"}, {"confirmed": [["facts"]]},
               {"statement": False}, {"statement": "yes"}, {"permit": None}, {"offer_end": None}, {"offer_end": {"choice": "date"}},
               {"confirmed": [], "verified": True, "checked": ["permit"]}):
        assert press(client, pid, v, **kw).status_code == 400, kw
    for kw in ({"version": None}, {"review_token": None}, {"review_token": "x"}, {"contacts_token": None}, {"contacts_token": "x"}):
        assert press(client, pid, v, **kw).status_code == 409, kw
    assert posts.get(pid)["status"] == "draft" and not exports()


def test_an_unmapped_check_is_refused_not_ticked(client, monkeypatch):
    from app.content import checks
    real = checks.checklist_for
    pid = named(client)
    monkeypatch.setattr(checks, "checklist_for", lambda p, s: real(p, s) + [{"id": "new_rule", "text": "A later rule", "required": True}])
    r = press(client, pid)
    assert r.status_code == 400 and "not on this screen" in r.json()["detail"]
    assert client.post(f"/api/deals/{pid}/usual-steps", json={"version": posts.get(pid)["version"]}).status_code == 200    # not trapped


@pytest.mark.parametrize("shape", ["flyer", "other layout"])
def test_a_permit_doubt_needs_the_permit_tick_on_the_usual_steps_too(client, off, shape):
    pid = named(client)
    if shape != "flyer":
        p = posts.get(pid)
        client.put(f"/api/posts/{pid}", json={"composition": comp_for("deal"), "version": p["version"]})
    assert save(client, pid, permit="unsure").status_code == 200
    off()
    assert client.post(f"/api/deals/{pid}/usual-steps", json={"version": posts.get(pid)["version"]}).status_code == 200
    ids = [i["id"] for i in checklist_for(posts.get(pid), db.get_settings())]
    assert "permit" in ids
    assert check_deal(client, pid, checked=[i for i in ids if i != "permit"]).status_code == 400
    assert posts.clearance_hold(posts.get(pid))["code"] == "unsure"


def test_an_expiry_doubt_on_the_usual_steps_travels_with_a_copy(client, off):
    pid = named(client)
    off()
    client.post(f"/api/deals/{pid}/usual-steps", json={"version": posts.get(pid)["version"]})
    assert check_deal(client, pid, offer_end={"choice": "unsure"}).status_code == 200
    c = client.post(f"/api/posts/{pid}/duplicate").json()["id"]
    for x in (pid, c):
        assert posts.clearance_hold(posts.get(x))["code"] == "unsure"
    assert check_deal(client, c).status_code == 200 and not posts.clearance_hold(posts.get(c))


# ------------------------------------------------------------------ the boundary

def test_switched_off_nothing_new_starts_and_started_work_stays_held(client, off):
    pid = named(client)
    v = view(client, pid)
    off()
    assert client.post("/api/deals", files={"file": ("f.jpg", flyer(1080, 5), "image/jpeg")}).status_code == 400
    assert press(client, pid, v).status_code == 400
    old_routes_refuse(client, pid)
    held = client.get("/api/developer/deals").json()
    assert held["direct"] is False and [x["id"] for x in held["held"]] == [pid]
    assert view(client, pid)["blocked"]["code"] == "off"


def test_switched_off_a_started_deal_can_be_finished_with_every_usual_check(client, off):
    pid = named(client)
    off()
    r = client.post(f"/api/deals/{pid}/usual-steps", json={"version": posts.get(pid)["version"]})
    assert r.status_code == 200 and r.json()["hold"]                   # moving clears nothing
    assert client.post(f"/api/family/confirm/{pid}", json={"checked": [], "version": r.json()["version"], "offer_end": {"choice": "none"}}).status_code == 400
    assert check_deal(client, pid).status_code == 200
    p = posts.get(pid)
    assert p["status"] == "draft"
    ids = [i["id"] for i in checklist_for(p, db.get_settings())]
    assert client.post(f"/api/posts/{pid}/approve", json={"checked": ids, "version": p["version"], "contacts_token": contacts_seen()}).status_code == 200


def test_an_approved_deal_survives_switching_off_and_on(client, off, monkeypatch):
    pid = ready(client)
    off()
    p = client.get(f"/api/posts/{pid}").json()
    assert not p["hold"] and client.get(f"/api/posts/{pid}/download", params={"token": p["release_token"]}).status_code == 200
    monkeypatch.setattr(config, "SINGLE_FLYER_DEALS", True)
    assert not client.get(f"/api/posts/{pid}").json()["hold"]


def test_older_deals_keep_their_tags_checklist_and_route(client):
    a = client.post("/api/developer/upload", files={"file": ("f.jpg", flyer(1080, 3), "image/jpeg")}).json()["asset"]
    db.set_settings({"whatsapp": "+971501508601", "whatsapp_confirmed": "971501508601", "show_whatsapp_qr": True})
    p = client.post("/api/developer/create", json={"source_asset": a["id"], "project_name": "Demo Tower"}).json()
    assert "#OffPlanDubai" in p["hashtags"] and p["deal_route"] is None
    assert "whatsapp" in {i["id"] for i in checklist_for(p, db.get_settings())}
    assert client.get(f"/api/deals/{p['id']}").status_code == 404
    assert client.post(f"/api/deals/{p['id']}/approve", json={}).status_code == 404


def test_only_a_plain_one_picture_deal_may_use_the_shortcut(client):
    plain = client.post("/api/posts", json={"title": "Guide", "caption": "Words.", "composition": comp_for("editorial")}).json()["id"]
    assert client.post(f"/api/deals/{plain}/approve", json={}).status_code == 404
    pid = named(client)
    comp = posts.get(pid)["composition"]
    slides = comp | {"slides": [{"layout": "developer", "source_asset": comp["source_asset"]}, {"layout": "end", "text": {"headline": "Ask us"}}]}
    for change in ({"composition": slides}, {"source": {"asset_id": comp["source_asset"], "url": "https://example.test/x"}},
                   {"composition": comp | {"layout": "deal", "text": {"headline": "Hi"}}}):
        q = named(client, seed=7)
        c = {k: (dict(x, source_asset=posts.get(q)["composition"]["source_asset"]) if k == "composition" else dict(x, asset_id=posts.get(q)["source"]["asset_id"]))
             for k, x in change.items()}
        assert client.put(f"/api/posts/{q}", json=c | {"version": posts.get(q)["version"]}).status_code == 200
        r = press(client, q)
        assert r.status_code == 400 and posts.get(q)["status"] == "draft", change
        assert view(client, q)["blocked"]
        old_routes_refuse(client, q)
    client.delete(f"/api/posts/{pid}")
    assert client.get(f"/api/deals/{pid}").status_code == 404 and client.post(f"/api/deals/{pid}/approve", json={}).status_code == 404


def test_a_posted_deal_is_never_touched(client):
    pid = ready(client)
    v = view(client, pid)
    assert client.post(f"/api/posts/{pid}/posted", json={}).status_code == 200
    before = posts.get(pid)
    assert press(client, pid, v).status_code == 400 and save(client, pid, project="Other").status_code == 400
    assert client.post(f"/api/deals/{pid}/usual-steps", json={"version": before["version"]}).status_code == 400
    assert posts.get(pid) == before


# ------------------------------------------------------------------ the rule on every path

def test_clients_cannot_write_or_remove_the_mark(client):
    pid = start(client)
    forged = {"deal": {"asset_id": "x", "project": "A", "developer": "B", "route": "standard"}, "deal_request": ["x", "y"]}
    client.put(f"/api/posts/{pid}", json={"review": forged, "version": posts.get(pid)["version"]})
    client.put(f"/api/posts/{pid}", json={"review": {}, "version": posts.get(pid)["version"]})
    d = posts.get(pid)["review"]["deal"]
    assert d["asset_id"] == posts.get(pid)["source"]["asset_id"] and "project" not in d and "route" not in d
    made = client.post("/api/posts", json={"title": "x", "caption": "Words.", "composition": comp_for("editorial"), "review": forged}).json()
    assert "deal" not in posts.get(made["id"])["review"]


def test_replacing_the_source_or_reusing_the_flyer_does_not_escape(client):
    other = client.post("/api/developer/upload", files={"file": ("g.jpg", flyer(1080, 9), "image/jpeg")}).json()["asset"]["id"]
    pid = named(client)
    p = posts.get(pid)
    client.put(f"/api/posts/{pid}", json={"source": {"asset_id": other}, "composition": p["composition"] | {"source_asset": other}, "version": p["version"]})
    assert posts.clearance_hold(posts.get(pid))["code"] == "original"
    assert press(client, pid).status_code == 400
    old_routes_refuse(client, pid)
    # the flyer in a brand-new "ordinary" post, or through the older creation route
    a = p["source"]["asset_id"]
    q = client.post("/api/posts", json={"title": "x", "caption": "Words.", "composition": p["composition"]}).json()["id"]
    r = client.post("/api/developer/create", json={"source_asset": a, "project_name": "Demo Tower"}).json()["id"]
    for x in (q, r):
        assert claims.deal_of(posts.get(x))["asset_id"] == a
        old_routes_refuse(client, x)


def test_a_missing_or_changed_original_blocks(client):
    pid = named(client)
    v = view(client, pid)
    raw = config.DATA_DIR / "originals" / f"upload_{v['asset_id']}.bin"
    keep = raw.read_bytes()
    raw.write_bytes(flyer(1080, 8))
    assert press(client, pid, v).status_code in (400, 409) and view(client, pid)["original"] is None
    raw.unlink()
    assert press(client, pid).status_code == 400 and view(client, pid)["blocked"]["code"] == "original"
    raw.write_bytes(keep)
    assert press(client, pid).status_code == 200


def test_a_copy_keeps_the_rule_and_no_approval(client):
    pid = ready(client)
    c = client.post(f"/api/posts/{pid}/duplicate").json()["id"]
    p = posts.get(c)
    assert p["status"] == "draft" and p["review"]["deal"]["project"] == "Demo Tower"
    assert not {"family_cfp", "family_checked", "deal_request", "checked"} & set(p["review"])
    old_routes_refuse(client, c)
    assert press(client, c).status_code == 200


def test_five_ordinary_posts_go_ahead_beside_an_unfinished_deal(client):
    today.prepare(make_ideas=six_ideas)
    pid = named(client)
    added = client.post(f"/api/today/add/{pid}")                       # it may wait in Today's list, never be counted or approved
    items = client.get("/api/today").json()["batch"]["items"]
    for it in items:
        if it["post_id"] == pid:
            assert it["held"]
            continue
        info = client.post(f"/api/today/items/{it['id']}/open").json()
        client.post(f"/api/today/items/{it['id']}/decide", json={"decision": "keep", "review_token": opened(client, it["id"]),
                                                                "confirmed": [c["id"] for c in info["specific"]], "seen_all": True})
    mine = next((i for i in items if i["post_id"] == pid), None)
    if mine:
        r = client.post(f"/api/today/items/{mine['id']}/decide", json={"decision": "keep", "review_token": opened(client, mine["id"])})
        assert r.status_code >= 400
    assert added.status_code >= 400 or mine
    done = approve_shown(client).json()["batch"]
    ok = [i for i in done["items"] if (i.get("post") or {}).get("status") == "ready"]
    assert len(ok) == 5 and pid not in [i["post_id"] for i in ok] and posts.get(pid)["status"] == "draft"


def test_no_teaser_is_made_from_an_unfinished_deal(client):
    pid = named(client)
    assert client.post(f"/api/posts/{pid}/derive", json={}).status_code == 400
    assert press(client, pid).status_code == 200
    assert client.post(f"/api/posts/{pid}/derive", json={}).status_code == 200


# ------------------------------------------------------------------ what was shown

def test_a_stale_screen_approves_nothing(client):
    pid = named(client)
    v = view(client, pid)
    save(client, pid, caption="Demo Tower by Sample Developers. Ask us.")
    assert press(client, pid, v).status_code == 409
    v = view(client, pid)
    db.set_settings({"orn": "99887"})                                 # on the poster and in the caption; not a contact detail
    assert press(client, pid, v).status_code == 409
    v = view(client, pid)
    db.set_settings({"phone": "+971 50 111 2222"})
    r = press(client, pid, v)
    assert r.status_code == 409 and posts.get(pid)["status"] == "draft" and not exports()


def test_the_same_number_written_another_way_is_not_a_change(client):
    db.set_settings({"phone": "+971 50 150 8601"})
    pid = named(client)
    v = view(client, pid)
    db.set_settings({"phone": "+971501508601"})
    assert posts.contacts_token() == v["contacts_token"]
    assert press(client, pid, v).status_code == 200


def test_whatsapp_words_are_bound_but_no_scan_is_invented(client):
    db.set_settings({"whatsapp": "+971501508601", "whatsapp_confirmed": "971501508601", "show_whatsapp_qr": True})
    pid = named(client)
    v = view(client, pid)
    ids = {i["id"] for i in checklist_for(posts.get(pid), db.get_settings())}
    assert "971501508601" in v["caption"] and "whatsapp" not in ids and "permit" in ids
    db.set_settings({"whatsapp": "+971502223333", "whatsapp_confirmed": "971502223333"})
    assert press(client, pid, v).status_code == 409
    r = press(client, pid)
    assert r.status_code == 200 and "971502223333" in r.json()["caption"] and "whatsapp" not in r.json()["review"]["checked"]


def test_a_configured_permit_code_that_is_missing_still_blocks(client):
    pid = named(client)
    p = posts.get(pid)
    client.put(f"/api/posts/{pid}", json={"composition": p["composition"] | {"qr": {"asset_id": "gone", "ref": "Permit 1"}}, "version": p["version"]})
    v = view(client, pid)
    assert v["problems"] and press(client, pid, v).status_code == 400 and not exports()


def test_unsupported_promises_are_still_refused(client):
    pid = named(client)
    save(client, pid, caption="Demo Tower by Sample Developers. Guaranteed 12% return, risk free!")
    assert press(client, pid).status_code == 400 and posts.get(pid)["status"] == "draft"


# ------------------------------------------------------------------ not sure, and finish later

def test_finish_later_keeps_words_and_a_date_but_never_ticks(client):
    pid = named(client)
    r = save(client, pid, caption="Demo Tower by Sample Developers. Ask us today.", offer_end={"choice": "date", "date": "2099-05-01"},
             confirmed=ALL, statement=True, permit="checked", verified=True)
    assert r.status_code == 200
    p, v = posts.get(pid), view(client, pid)
    assert v["words"].endswith("Ask us today.") and v["offer"]["end"]["date"] == "2099-05-01"
    assert not {"checked", "family_checked", "family_cfp", "offer_end"} & set(p["review"])
    other = posts.get(start(client))                                   # the same flyer again: an unconfirmed date is not history
    assert not posts.offer_known(other, None)["dated"]


@pytest.mark.parametrize("answer,word", [({"offer_end": {"choice": "unsure"}}, "ends"), ({"permit": "unsure"}, "permit")])
def test_not_sure_cancels_an_earlier_approval_and_lasts(client, off, answer, word):
    pid = ready(client, offer_end={"choice": "date", "date": "2099-05-01"})
    token = client.get(f"/api/posts/{pid}").json()["release_token"]
    v = view(client, pid)
    r = press(client, pid, v, **answer)
    assert r.status_code == 200 and r.json()["status"] == "draft" and word in r.json()["hold"]["reason"]
    assert client.get(f"/api/posts/{pid}/download", params={"token": token}).status_code >= 400
    assert posts.get(pid)["review"]["offer_end"]["date"] == "2099-05-01"     # what was recorded stays recorded
    old_routes_refuse(client, pid)
    assert posts.clearance_hold(posts.get(client.post(f"/api/posts/{pid}/duplicate").json()["id"]))["code"] == "unsure"
    off()
    old_routes_refuse(client, pid)


def test_a_failed_approval_keeps_a_saved_doubt(client):
    pid = named(client)
    save(client, pid, permit="unsure")
    assert press(client, pid, confirmed=[]).status_code == 400
    assert posts.clearance_hold(posts.get(pid))["code"] == "unsure"
    assert press(client, pid).status_code == 200 and "unsure" not in posts.get(pid)["review"]["deal"]


def test_a_late_not_sure_cannot_undo_someone_elses_approval(client):
    pid = named(client)
    v = view(client, pid)
    assert press(client, pid, v).status_code == 200
    before = posts.get(pid)
    for kw in ({"permit": "unsure"}, {"offer_end": {"choice": "unsure"}}):
        assert press(client, pid, v, **kw).status_code == 409
        assert client.post(f"/api/deals/{pid}/save", json={"version": v["version"]} | kw).status_code == 409
    assert posts.get(pid) == before


# ------------------------------------------------------------------ once, all or nothing

def test_a_double_tap_gives_the_same_result_once(client):
    pid = named(client)
    v = view(client, pid)
    a, b = press(client, pid, v), press(client, pid, v)
    assert a.status_code == b.status_code == 200 and a.json()["version"] == b.json()["version"] and len(exports()) == 1
    r = press(client, pid, v, offer_end={"choice": "date", "date": "2099-05-01"})
    assert r.status_code == 409 and "already approved" in r.json()["detail"] and len(exports()) == 1


def test_two_presses_at_the_same_moment(client):
    from concurrent.futures import ThreadPoolExecutor
    pid = named(client)
    b = body(view(client, pid))
    with ThreadPoolExecutor(2) as ex:
        got = list(ex.map(lambda _: deals.approve(pid, b), range(2)))
    assert got[0]["version"] == got[1]["version"] and len(exports()) == 1


@pytest.mark.parametrize("where", ["render", "after_render", "last_write", "commit"])
def test_a_failure_anywhere_leaves_nothing_behind(client, monkeypatch, where):
    pid = ready(client)
    p = posts.get(pid)
    save(client, pid, permit="unsure")
    before, files = posts.get(pid), exports()
    b = body(view(client, pid))
    boom = RuntimeError("synthetic failure")

    def fail(*a, **k):
        raise boom
    with monkeypatch.context() as m:
        if where == "render":
            m.setattr(posts, "_save_image", fail)
        elif where == "after_render":
            m.setattr(posts, "_file_hashes", fail)
        elif where == "last_write":
            m.setattr(deals, "_usable", fail)
        else:
            real = db.tx
            from contextlib import contextmanager

            @contextmanager
            def tx():
                with real() as t:
                    yield t
                    raise boom                                        # as a refused COMMIT: everything is rolled back
            m.setattr(db, "tx", tx)
        with pytest.raises(RuntimeError):
            deals.approve(pid, b)
    assert posts.get(pid) == before and exports() == files and p["export_file"] == before["export_file"]
    assert press(client, pid).status_code == 200


# ------------------------------------------------------------------ expiry and the way on

def test_expiry_during_the_drawing_stops_it(client, clock, monkeypatch):
    clock(2026, 12, 22, 23, 59)
    pid = named(client)
    v = view(client, pid)
    real = posts.render_export

    def slow(*a, **k):
        out = real(*a, **k)
        clock(2026, 12, 23, 0, 1)
        return out
    monkeypatch.setattr(posts, "render_export", slow)
    assert press(client, pid, v, offer_end={"choice": "date", "date": "2026-12-22"}).status_code == 400
    assert posts.get(pid)["status"] == "draft" and not exports()


def test_an_ended_deal_is_refused_even_on_a_retry_and_can_be_renewed(client, clock):
    clock(2026, 12, 22, 12, 0)
    pid = named(client)
    v = view(client, pid)
    end = {"choice": "date", "date": "2026-12-22"}
    assert press(client, pid, v, offer_end=end).status_code == 200
    clock(2026, 12, 23, 9, 0)
    assert press(client, pid, v, offer_end=end).status_code == 400
    w = view(client, pid)
    assert w["blocked"] == {"code": "ended", "reason": w["blocked"]["reason"], "usual": True}
    assert press(client, pid, w).status_code == 400
    r = client.post(f"/api/deals/{pid}/usual-steps", json={"version": w["version"]})
    assert r.status_code == 200 and r.json()["deal_route"] == "standard" and r.json()["hold"]["code"] != "deal"
    assert check_deal(client, pid).status_code == 400                  # the older rule: an ended offer needs current terms
    assert client.get("/api/developer/deals").json()["held"][0]["id"] == pid


def test_a_deal_changed_into_something_else_is_not_trapped(client):
    pid = start(client)
    p = posts.get(pid)
    client.put(f"/api/posts/{pid}", json={"source": p["source"] | {"url": "https://example.test/x"}, "version": p["version"]})
    v = view(client, pid)
    assert v["blocked"]["code"] == "unsupported" and v["blocked"]["usual"]
    assert client.post(f"/api/deals/{pid}/usual-steps", json={"version": v["version"]}).status_code == 400      # names first
    assert save(client, pid, **NAMES).status_code == 200
    assert client.post(f"/api/deals/{pid}/usual-steps", json={"version": v["version"]}).status_code == 409      # an old page
    assert client.post(f"/api/deals/{pid}/usual-steps", json={"version": posts.get(pid)["version"]}).status_code == 200
    assert check_deal(client, pid).status_code == 200
    assert client.delete(f"/api/posts/{pid}").status_code == 200


def test_the_usual_steps_are_not_a_way_round_a_working_deal(client):
    pid = named(client)
    assert client.post(f"/api/deals/{pid}/usual-steps", json={"version": posts.get(pid)["version"]}).status_code == 400
    assert posts.deal_route(posts.get(pid)) == "direct"


# ------------------------------------------------------------------ the rest of the app

def test_the_phone_keeps_the_rule_and_its_doubts_come_home(client, tmp_path, monkeypatch, off):
    """The phone never has the new screen: a deal is held there, and an approval made here is not undone by syncing."""
    from tests.test_sync import Devices, phone_call, sync_now
    pid, done = named(client), ready(client, seed=2)
    dev = Devices(tmp_path, monkeypatch)
    off()
    sync_now(dev, client)
    dev.as_phone()
    code, v = phone_call("GET", f"/api/deals/{pid}")
    assert code == 200 and v["original"] and v["blocked"]["code"] == "off"
    assert posts.clearance_hold(posts.get(pid))["code"] == "deal" and not posts.clearance_hold(posts.get(done))
    ids = [i["id"] for i in checklist_for(posts.get(pid), db.get_settings())]
    assert phone_call("POST", f"/api/family/confirm/{pid}", {"checked": ids, "version": v["version"], "offer_end": {"choice": "none"}})[0] == 400
    assert phone_call("POST", f"/api/deals/{pid}/save", {"version": v["version"], "permit": "unsure"})[0] == 200
    sync_now(dev, client)
    assert posts.clearance_hold(posts.get(pid))["code"] == "unsure"
    assert posts.get(done)["status"] == "ready" and not posts.clearance_hold(posts.get(done))


# ------------------------------------------------------------------ posts made from a deal, and a swapped original

def teaser(client, pid):
    made = client.post(f"/api/posts/{pid}/derive", json={"project_name": "Demo Tower"}).json()["posts"]
    return next(p["id"] for p in made if (p.get("source") or {}).get("from_post") == pid)


def approve_usual(client, pid):
    ids = [i["id"] for i in checklist_for(posts.get(pid), db.get_settings())]
    return client.post(f"/api/posts/{pid}/approve", json={"checked": ids, "version": posts.get(pid)["version"], "contacts_token": contacts_seen()})


def later(monkeypatch, second):
    """Checks a moment apart (the stored time has whole seconds)."""
    monkeypatch.setattr(db, "now_iso", lambda: f"2026-12-22T10:00:{second:02d}+00:00")


@pytest.mark.parametrize("made", ["teaser", "copy of a teaser", "teaser without its source"])
def test_a_post_made_from_a_deal_waits_while_the_deal_is_in_doubt(client, monkeypatch, made):
    later(monkeypatch, 1)
    pid = ready(client)
    t = teaser(client, pid)
    if made.startswith("copy"):
        t = client.post(f"/api/posts/{t}/duplicate").json()["id"]
    if made.endswith("source"):
        client.put(f"/api/posts/{t}", json={"source": {}, "version": posts.get(t)["version"]})
    assert check_deal(client, t).status_code == 200 and approve_usual(client, t).status_code == 200
    token = client.get(f"/api/posts/{t}").json()["release_token"]
    assert client.get(f"/api/posts/{t}/download", params={"token": token}).status_code == 200
    assert save(client, pid, permit="unsure").status_code == 200
    assert posts.clearance_hold(posts.get(t))["parent"]
    old_routes_refuse(client, t)
    c = client.post(f"/api/posts/{t}/duplicate").json()["id"]
    old_routes_refuse(client, c)
    later(monkeypatch, 5)
    assert press(client, pid).status_code == 200                        # the deal is checked again...
    assert posts.clearance_hold(posts.get(t))["code"] == "deal"         # ...and this post needs its own fresh look, too
    assert check_deal(client, t).status_code == 200 and approve_usual(client, t).status_code == 200


def test_today_refuses_a_teaser_whose_deal_came_into_doubt(client):
    today.prepare(make_ideas=six_ideas)
    pid = ready(client)
    t = teaser(client, pid)
    assert check_deal(client, t).status_code == 200 and client.post(f"/api/today/add/{t}").status_code == 200
    it = next(i for i in client.get("/api/today").json()["batch"]["items"] if i["post_id"] == t)
    info = client.post(f"/api/today/items/{it['id']}/open").json()
    client.post(f"/api/today/items/{it['id']}/decide", json={"decision": "keep", "review_token": opened(client, it["id"]),
                                                            "confirmed": [c["id"] for c in info["specific"]]})
    shown = client.get("/api/today").json()
    save(client, pid, permit="unsure")
    approve_shown(client, shown)
    assert posts.get(t)["status"] == "draft"


def test_a_hand_written_link_to_an_unfinished_deal_is_held(client):
    pid = start(client)
    t = client.post("/api/posts", json={"title": "Interested?", "category": "developer", "caption": "Interested? Ask us.", "composition": comp_for("skyline"),
                                        "source": {"from_post": pid}, "review": {"from_deal": "forged"}}).json()["id"]
    assert posts.get(t)["review"]["from_deal"] == pid
    old_routes_refuse(client, t)
    client.delete(f"/api/posts/{pid}")                                  # removing the unfinished deal does not free it
    old_routes_refuse(client, t)


def older_deal(client, seed=3, approved=True, **answer):
    """A deal from the existing flow (nothing of the new screen), checked and approved with the usual steps."""
    a = client.post("/api/developer/upload", files={"file": ("f.jpg", flyer(1080, seed), "image/jpeg")}).json()["asset"]["id"]
    pid = client.post("/api/developer/create", json={"source_asset": a, "project_name": "Demo Tower"}).json()["id"]
    client.put(f"/api/posts/{pid}", json={"caption": "Demo Tower by Sample Developers. Ask us.", "version": posts.get(pid)["version"]})
    if approved:
        assert check_deal(client, pid, **answer).status_code == 200 and approve_usual(client, pid).status_code == 200
    return pid


def handed_over(client, pid):
    """Which ways of giving the finished post to a customer work now?"""
    token = client.get(f"/api/posts/{pid}").json().get("release_token")
    return {client.get(f"/api/posts/{pid}/download", params={"token": token}).status_code,
            client.get(f"/api/posts/{pid}/slides/1").status_code,
            client.get(f"/api/posts/{pid}/caption", params={"token": token or "x"}).status_code,
            client.post(f"/api/posts/{pid}/save-to-downloads").status_code}


def keep_in_today(client, pid):
    assert client.post(f"/api/today/add/{pid}").status_code == 200
    it = next(i for i in client.get("/api/today").json()["batch"]["items"] if i["post_id"] == pid)
    info = client.post(f"/api/today/items/{it['id']}/open").json()
    r = client.post(f"/api/today/items/{it['id']}/decide", json={"decision": "keep", "review_token": opened(client, it["id"]),
                                                                "confirmed": [c["id"] for c in info["specific"]]})
    assert r.status_code == 200
    return client.get("/api/today").json()


def raw_file(pid):
    return config.DATA_DIR / "originals" / f"upload_{posts.get(pid)['source']['asset_id']}.bin"


@pytest.mark.parametrize("what", ["unresolved", "changed", "withdrawn", "missing", "expired"])
@pytest.mark.parametrize("kind", ["new", "older"])
def test_an_approved_teaser_stops_with_its_deal(client, clock, off, kind, what):
    clock(2026, 12, 22, 12, 0)
    end = {"offer_end": {"choice": "date", "date": "2026-12-24"}}
    pid = ready(client, **end) if kind == "new" else older_deal(client, **end)
    off()
    t = teaser(client, pid)
    assert check_deal(client, t).status_code == 400                      # the deal ends on a date, so "none stated" is refused
    assert check_deal(client, t, offer_end={"choice": "date", "date": "2026-12-31"}).status_code == 200
    assert approve_usual(client, t).status_code == 200 and handed_over(client, t) == {200}
    copy = client.post(f"/api/posts/{t}/duplicate").json()["id"]
    p = posts.get(pid)
    if what == "unresolved":
        client.post(f"/api/deals/{pid}/save", json={"version": p["version"], "permit": "unsure"}) if kind == "new" else \
            db.update("posts", "id", pid, {"review": {k: v for k, v in p["review"].items() if not k.startswith("family_")}})
    elif what == "changed":
        client.put(f"/api/posts/{pid}", json={"title": "Demo Tower, new price", "version": p["version"]})
    elif what == "withdrawn":
        assert client.delete(f"/api/posts/{pid}").status_code == 200
    elif what == "missing":
        db.execute("DELETE FROM posts WHERE id=?", (pid,))
    else:
        clock(2026, 12, 25, 9, 0)                                        # the teaser's own date has not passed
    assert not {200} & handed_over(client, t)
    for x in (t, copy):
        old_routes_refuse(client, x)
        client.put(f"/api/posts/{x}", json={"source": {}, "category": "education", "version": posts.get(x)["version"]})
        old_routes_refuse(client, x)                                     # an ordinary edit does not cut the link
        assert posts.clearance_hold(posts.get(x))["parent"]


@pytest.mark.parametrize("kind", ["new", "older"])
def test_today_refuses_a_kept_teaser_when_its_deal_is_edited(client, kind):
    today.prepare(make_ideas=six_ideas)
    pid = ready(client) if kind == "new" else older_deal(client)
    good, bad = teaser(client, older_deal(client, seed=4)), teaser(client, pid)
    for t in (good, bad):
        assert check_deal(client, t).status_code == 200
        shown = keep_in_today(client, t)
    client.put(f"/api/posts/{pid}", json={"title": "Changed", "version": posts.get(pid)["version"]})
    approve_shown(client, shown)
    assert posts.get(bad)["status"] == "draft" and posts.get(good)["status"] == "ready"


def test_a_teaser_of_a_changed_older_deal_can_be_approved_after_real_checks(client, monkeypatch):
    later(monkeypatch, 1)
    pid = older_deal(client)
    t = teaser(client, pid)
    assert check_deal(client, t).status_code == 200 and approve_usual(client, t).status_code == 200
    client.put(f"/api/posts/{pid}", json={"title": "Changed", "version": posts.get(pid)["version"]})
    later(monkeypatch, 5)
    assert check_deal(client, pid).status_code == 200
    assert posts.clearance_hold(posts.get(t))["code"] == "deal" and approve_usual(client, t).status_code == 400
    assert check_deal(client, t).status_code == 200 and approve_usual(client, t).status_code == 200
    assert handed_over(client, t) == {200}


def test_a_teaser_waits_for_an_older_unfinished_deal_and_the_guide_does_not(client):
    pid = older_deal(client, approved=False)
    made = client.post(f"/api/posts/{pid}/derive", json={"project_name": "Demo Tower"}).json()["posts"]
    t = next(p["id"] for p in made if (p.get("source") or {}).get("from_post") == pid)
    guide = next(p["id"] for p in made if p["id"] != t)
    old_routes_refuse(client, t)
    assert "from_deal" not in posts.get(guide)["review"] and not posts.clearance_hold(posts.get(guide))
    assert approve_usual(client, guide).status_code == 200
    client.delete(f"/api/posts/{pid}")
    assert handed_over(client, guide) == {200}                           # an independent post is not affected
    old_routes_refuse(client, t)


def test_posted_history_of_a_teaser_is_kept(client):
    pid = older_deal(client)
    t = teaser(client, pid)
    assert check_deal(client, t).status_code == 200 and approve_usual(client, t).status_code == 200
    assert client.post(f"/api/posts/{t}/posted", json={}).status_code == 200
    before = posts.get(t)
    client.delete(f"/api/posts/{pid}")
    assert posts.get(t) == before and posts.clearance_hold(before) is None
    assert client.get(f"/api/posts/{t}/thumb").status_code == 200


def test_a_teaser_of_a_posted_deal_still_works_until_the_offer_ends(client, clock):
    clock(2026, 12, 22, 12, 0)
    end = {"offer_end": {"choice": "date", "date": "2026-12-24"}}
    pid = older_deal(client, **end)
    assert client.post(f"/api/posts/{pid}/posted", json={}).status_code == 200
    t = teaser(client, pid)
    assert check_deal(client, t, **end).status_code == 200 and approve_usual(client, t).status_code == 200
    assert handed_over(client, t) == {200}
    clock(2026, 12, 25, 9, 0)
    assert not {200} & handed_over(client, t)


@pytest.mark.parametrize("route", ["individual", "Today"])
@pytest.mark.parametrize("how", ["replaced", "gone", "same"])
def test_an_older_deals_original_is_compared_again_at_approval(client, route, how):
    today.prepare(make_ideas=six_ideas)
    pid = older_deal(client, approved=False)
    assert check_deal(client, pid).status_code == 200
    shown = keep_in_today(client, pid) if route == "Today" else None
    raw = raw_file(pid)
    keep = raw.read_bytes()
    if how == "replaced":
        raw.write_bytes(flyer(1080, 5))
        assert raw.read_bytes() != keep
    elif how == "gone":
        raw.unlink()
    else:
        raw.write_bytes(keep)                                            # written again, the same picture
    approve_shown(client, shown) if shown else approve_usual(client, pid)
    assert posts.get(pid)["status"] == ("ready" if how == "same" else "draft")
    if how != "same":
        assert posts.clearance_hold(posts.get(pid))["code"] == "original" and not exports()
        if how == "gone":
            assert check_deal(client, pid).status_code == 400            # nothing to compare with
            raw.write_bytes(keep)
        assert check_deal(client, pid).status_code == 200 and approve_usual(client, pid).status_code == 200    # a fresh review


def test_an_original_swapped_after_the_usual_check_is_noticed(client, off):
    pid = named(client)
    off()
    client.post(f"/api/deals/{pid}/usual-steps", json={"version": posts.get(pid)["version"]})
    assert check_deal(client, pid).status_code == 200
    raw = config.DATA_DIR / "originals" / f"upload_{posts.get(pid)['source']['asset_id']}.bin"
    keep = raw.read_bytes()
    raw.write_bytes(flyer(1080, 8))
    assert approve_usual(client, pid).status_code == 400 and posts.get(pid)["status"] == "draft" and not exports()
    raw.write_bytes(keep)
    assert approve_usual(client, pid).status_code == 200


def test_a_teaser_needs_the_deals_original_too(client):
    pid = ready(client)
    t = teaser(client, pid)
    (config.DATA_DIR / "originals" / f"upload_{posts.get(pid)['source']['asset_id']}.bin").write_bytes(flyer(1080, 8))
    assert check_deal(client, t).status_code == 400 and approve_usual(client, t).status_code == 400


# ------------------------------------------------------------------ deleted posts, and coming back

def ordinary(client):
    return client.post("/api/posts", json={"title": "Plain", "category": "education", "composition": comp_for("editorial"),
                                           "caption": "Plain words. Ask us."}).json()["id"]


def on_usual_steps(client):
    """A deal begun on the new screen and finished with the usual checks while the switch is off."""
    config.SINGLE_FLYER_DEALS = True
    pid = named(client)
    config.SINGLE_FLYER_DEALS = False
    assert client.post(f"/api/deals/{pid}/usual-steps", json={"version": posts.get(pid)["version"]}).status_code == 200
    assert check_deal(client, pid).status_code == 200
    return pid


def older_checked(client):
    pid = older_deal(client, approved=False)
    assert check_deal(client, pid).status_code == 200
    return pid


KINDS = pytest.mark.parametrize("make", [ordinary, older_checked, on_usual_steps])


def usual_body(pid):
    """What an individual approval page opened now would send."""
    p = posts.get(pid)
    return {"checked": [i["id"] for i in checklist_for(p, db.get_settings())], "version": p["version"], "contacts_token": contacts_seen()}


def delete(client, pid):
    assert client.delete(f"/api/posts/{pid}").status_code == 200


def restore(client, pid):
    assert client.post(f"/api/posts/{pid}/restore").status_code == 200


@KINDS
def test_a_deleted_post_cannot_be_approved_from_an_open_page(client, make):
    pid = make(client)
    page = usual_body(pid)
    delete(client, pid)
    before = posts.get(pid)
    for sent in (page, usual_body(pid)):
        r = client.post(f"/api/posts/{pid}/approve", json=sent)
        assert r.status_code == 400 and "Deleted" in r.json()["detail"]
    assert posts.get(pid) == before and before["deleted"] == 1 and before["status"] == "draft" and not exports()


@KINDS
def test_restoring_needs_a_new_look_and_then_works_normally(client, make):
    pid = make(client)
    page = usual_body(pid)
    delete(client, pid)
    restore(client, pid)
    assert client.post(f"/api/posts/{pid}/approve", json=page).status_code == 409 and not exports()
    assert client.post(f"/api/posts/{pid}/approve", json=usual_body(pid)).status_code == 200
    assert handed_over(client, pid) == {200}


@KINDS
def test_a_deleted_ready_post_is_not_handed_over_or_marked_posted(client, make, tmp_path):
    pid = make(client)
    assert client.post(f"/api/posts/{pid}/approve", json=usual_body(pid)).status_code == 200
    token, files = client.get(f"/api/posts/{pid}").json()["release_token"], exports()
    delete(client, pid)
    before = posts.get(pid)
    answers = [client.get(f"/api/posts/{pid}/download", params={"token": token}), client.get(f"/api/posts/{pid}/slides/1", params={"token": token}),
               client.get(f"/api/posts/{pid}/caption", params={"token": token}), client.get(f"/api/posts/{pid}/video", params={"token": token}),
               client.post(f"/api/posts/{pid}/video", json={"token": token}), client.post(f"/api/posts/{pid}/save-to-downloads", json={"token": token}),
               client.post(f"/api/posts/{pid}/posted", json={"token": token})]
    assert [r.status_code for r in answers] == [400] * 7 and all("Deleted" in r.json()["detail"] for r in answers)
    assert posts.get(pid) == before and exports() == files and not (tmp_path / "Downloads").exists()
    restore(client, pid)                                          # a rightful return: the same approved files, no new approval
    assert handed_over(client, pid) == {200} and exports() == files
    assert client.post(f"/api/posts/{pid}/posted", json={}).status_code == 200


def test_a_deleted_drafts_caption_is_not_copied(client):
    pid = ordinary(client)
    ask = lambda: client.get(f"/api/posts/{pid}/caption", params={"draft": True}).status_code
    assert ask() == 200
    delete(client, pid)
    assert ask() == 400
    restore(client, pid)
    assert ask() == 200


def test_deleting_and_restoring_leaves_posted_history_as_it_was(client):
    pid = ready(client)
    assert client.post(f"/api/posts/{pid}/posted", json={"date": "2026-12-20"}).status_code == 200
    was = posts.get(pid)
    same = lambda: {k: v for k, v in posts.get(pid).items() if k not in ("deleted", "updated_at")} == \
        {k: v for k, v in was.items() if k not in ("deleted", "updated_at")}
    delete(client, pid)
    assert same() and handed_over(client, pid) == {200}
    restore(client, pid)
    assert same() and handed_over(client, pid) == {200}


def test_the_deal_and_check_screens_opened_before_a_deletion_are_stale(client):
    pid = named(client)
    v = view(client, pid)
    delete(client, pid)
    assert press(client, pid, v).status_code == 404
    restore(client, pid)
    assert press(client, pid, v).status_code == 409 and not exports()
    assert press(client, pid).status_code == 200
    old = older_deal(client, approved=False)
    p = posts.get(old)
    page = {"checked": [i["id"] for i in checklist_for(p, db.get_settings())], "version": p["version"], "offer_end": {"choice": "none"}}
    delete(client, old)
    restore(client, old)
    assert client.post(f"/api/family/confirm/{old}", json=page).status_code == 409
    assert check_deal(client, old).status_code == 200


@pytest.mark.parametrize("make", [ordinary, older_checked])
def test_today_asks_for_a_new_look_after_a_restore(client, make):
    pid = make(client)
    assert client.post(f"/api/today/add/{pid}").status_code == 200
    item = lambda: next(i for i in client.get("/api/today").json()["batch"]["items"] if i["post_id"] == pid)
    seen = opened(client, item()["id"])                           # a review screen left open
    keep = lambda token: client.post(f"/api/today/items/{item()['id']}/decide", json={"decision": "keep", "review_token": token})
    delete(client, pid)
    assert keep(seen).status_code == 400
    restore(client, pid)
    assert keep(seen).status_code == 409
    page = keep_in_today(client, pid)                             # an approval page left open
    delete(client, pid)
    approve_shown(client, page)
    assert posts.get(pid)["status"] == "draft" and not exports()
    restore(client, pid)
    approve_shown(client, page)
    assert posts.get(pid)["status"] == "draft" and not exports()
    approve_shown(client, keep_in_today(client, pid))
    assert posts.get(pid)["status"] == "ready"


def test_a_failed_today_approval_is_not_retried_after_a_restore(client, monkeypatch):
    pid = ordinary(client)
    page = keep_in_today(client, pid)
    with monkeypatch.context() as m:
        m.setattr(posts, "render_export", lambda *a, **k: (_ for _ in ()).throw(OSError("disk")))
        approve_shown(client, page)
    it = next(i for i in client.get("/api/today").json()["batch"]["items"] if i["post_id"] == pid)
    assert it["outcome"] == "failed"
    delete(client, pid)
    restore(client, pid)
    client.post("/api/today/approve", json={"retry": [it["id"]]})
    assert posts.get(pid)["status"] == "draft" and not exports()


@pytest.mark.parametrize("then", ["deleted", "deleted and restored"])
def test_a_deletion_while_a_video_is_made_is_not_undone(client, monkeypatch, then):
    from app.render import video
    pid = ordinary(client)
    assert client.post(f"/api/posts/{pid}/approve", json=usual_body(pid)).status_code == 200
    if then == "deleted and restored":
        delete(client, pid)
        restore(client, pid)
    n = posts.get(pid)["review"].get("restored")

    def slow(comp, settings, out):
        posts.soft_delete(pid)
        if then != "deleted":
            posts.soft_delete(pid, False)
        Path(out).write_bytes(b"VIDEO")
    monkeypatch.setattr(video, "make_video", slow)
    r = client.post(f"/api/posts/{pid}/video", json={"token": client.get(f"/api/posts/{pid}").json()["release_token"]})
    if then == "deleted":
        assert r.status_code == 400 and "video" not in posts.get(pid)["review"] and not list((config.DATA_DIR / "exports").glob("*.mp4"))
    else:
        assert r.status_code == 200 and posts.get(pid)["review"]["restored"] == n + 1      # the rightful files, but old pages stay old


def test_the_same_press_from_before_a_deletion_is_not_accepted_again(client):
    pid = named(client)
    v = view(client, pid)
    assert press(client, pid, v).status_code == 200 and press(client, pid, v).status_code == 200
    files = exports()
    delete(client, pid)
    restore(client, pid)
    assert press(client, pid, v).status_code == 409 and exports() == files and handed_over(client, pid) == {200}


def test_restoring_something_that_was_not_deleted_changes_nothing(client):
    pid = ordinary(client)
    before = posts.get(pid)
    restore(client, pid)
    assert posts.get(pid) == before
    assert client.post("/api/posts", json={"title": "x", "category": "education", "composition": comp_for("editorial"), "caption": "x",
                                           "review": {"restored": 5}}).json()["review"].get("restored") is None


def test_a_deletion_waits_for_an_approval_in_progress(client, monkeypatch):
    """Whichever comes first, a deleted post never ends up usable."""
    pid, real, t = ordinary(client), posts.render_export, []

    def draw(*a, **k):
        t.append(threading.Thread(target=posts.soft_delete, args=(pid,)))
        t[0].start()
        t[0].join(0.3)
        return real(*a, **k)
    monkeypatch.setattr(posts, "render_export", draw)
    client.post(f"/api/posts/{pid}/approve", json=usual_body(pid))
    t[0].join(10)
    assert posts.get(pid)["deleted"] == 1 and 200 not in handed_over(client, pid)


# ------------------------------------------------------------------ a doubt goes with every save

def deal_screen_requests(steps):
    """Run the deal screen's own save code (static/app.js) and return what it would send."""
    if not shutil.which("node"):
        pytest.skip("needs node")
    src = (Path(__file__).parents[1] / "static" / "app.js").read_text(encoding="utf-8")
    src = src[src.index("async function viewDealCheck"):src.index("async function viewWeek")]
    lines, parts = src.split("\n"), []
    for name in ("save", "permitValue", "saveWords", "later", "approve"):
        i = next(k for k, ln in enumerate(lines) if ln.startswith(f"  const {name} = "))
        j = i if lines[i].endswith(";") else next(k for k in range(i + 1, len(lines)) if lines[k].startswith("  }") and lines[k].endswith(";"))
        parts += lines[i:j + 1]
    code = "\n".join(parts)
    stub = """
    let dirty = true, choice = null, end = null; const sent = [], pid = 'P', v = { version: 3, problems: [], project: 'A', developer: 'B' };
    const project = { value: 'A2' }, dev = { value: 'B' }, words = { value: 'W' }, ours = {}, theirs = {}, ticks = [], out = {};
    const permit = { querySelector: () => (choice ? { value: choice } : null) }, offer = { value: () => end };
    const POST = async (u, b) => { sent.push([u, b]); return {}; }, reload = async () => {}, failed = (e) => { throw e; }, toast = () => {}, say = () => {};
    const location = {}, changed = () => dirty, seen = () => true;
    const h = (t, a) => ({ disabled: false, click: a.onclick });
    """
    run = f"(async () => {{ {stub}\n{code}\n{steps}\nconsole.log(JSON.stringify(sent)); }})();"
    r = subprocess.run(["node", "-e", run], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


@pytest.mark.parametrize("button,choice", [(b, c) for b in ("saveWords()", "approve.click()", "later.click()") for c in ("unsure", "checked", None)]
                         + [("(dirty = false, approve.click())", "unsure")])
def test_every_save_on_the_deal_screen_carries_a_permit_doubt_and_never_a_yes(button, choice):
    sent = deal_screen_requests(f"choice = {json.dumps(choice)}; await {button};")
    assert len(sent) == 1 and sent[0][0] == "/api/deals/P/save"
    assert sent[0][1].get("permit") == ("unsure" if choice == "unsure" else None)
    assert sent[0][1]["project"] == "A2" and "confirmed" not in sent[0][1] and "statement" not in sent[0][1]


def test_approve_keeps_a_doubt_even_when_a_name_is_missing():
    sent = deal_screen_requests("choice = 'unsure'; project.value = ''; await approve.click();")
    assert len(sent) == 1 and sent[0][1]["permit"] == "unsure"
    assert deal_screen_requests("choice = 'checked'; project.value = ''; await approve.click();") == []


def test_a_doubt_saved_with_new_words_lasts_until_a_person_answers(client):
    pid = named(client)
    save(client, pid, offer_end={"choice": "date", "date": "2099-05-01"})
    stale = posts.get(pid)["version"]
    r = save(client, pid, developer="Sample Two", caption="Demo Tower by Sample Two. Ask us.", offer_end={"choice": "unsure"}, permit="unsure")
    assert r.status_code == 200 and posts.clearance_hold(posts.get(pid))["code"] == "unsure"
    assert view(client, pid)["offer"]["end"]["date"] == "2099-05-01"            # the date typed earlier is still offered
    copy = client.post(f"/api/posts/{pid}/duplicate").json()["id"]
    assert posts.clearance_hold(posts.get(copy))["code"] == "unsure"
    assert client.post(f"/api/deals/{pid}/save", json={"version": stale, "project": "Old page"}).status_code == 409
    assert save(client, pid, project="Demo Tower 2", permit="checked").status_code == 200      # a yes is never saved
    assert posts.get(pid)["review"]["deal"]["unsure"] == {"expiry": True, "permit": True}
    assert press(client, pid).status_code == 200 and "unsure" not in posts.get(pid)["review"]["deal"]
