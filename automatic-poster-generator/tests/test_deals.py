"""Developer deals (0B.2): upload keeps the original, every new deal waits for a family check
(the app cannot read the flyer), held deals never block other posts, the family check returns a
deal to Today, verified deals can be used again, and exact re-uploads of our own posters are refused."""
from __future__ import annotations

from app import db, posts, today
from app.content.checks import checklist_for
from tests.helpers import approve_shown, azizi_style_flyer, check_deal, flyer, opened, six_ideas, settle_permit


def _upload(client, data, name="deal.jpg"):
    return client.post("/api/developer/upload", files={"file": (name, data, "image/jpeg")})


def _deal(client, data):
    a = _upload(client, data).json()["asset"]
    return a, client.post("/api/developer/create", json={"source_asset": a["id"], "project_name": "", "confirmations": {}}).json()


def _approve_all(client):
    for it in client.get("/api/today").json()["batch"]["items"]:
        client.post(f"/api/today/items/{it['id']}/open")
        client.post(f"/api/today/items/{it['id']}/decide", json={"decision": "keep", "review_token": opened(client, it['id']), "seen_all": True})
    return approve_shown(client).json()["batch"]


def test_uncertain_flyer_waits_for_the_family_and_does_not_block_others(client):
    data = azizi_style_flyer()
    a, p = _deal(client, data)
    assert client.get(f"/api/developer/{a['id']}/original?w=1080").status_code == 200    # original kept
    deals = client.get("/api/developer/deals").json()
    assert [d["id"] for d in deals["held"]] == [p["id"]] and deals["verified"] == []
    assert "advert permit" in deals["held"][0]["reason"]          # the permit comes first; the agent and broker checks follow (below)
    today.prepare(make_ideas=six_ideas)
    assert client.post(f"/api/today/add/{p['id']}").json()["added"]
    b = _approve_all(client)
    res = b["result"]
    assert len(res["approved"]) >= 4                             # the deal waits; the others are approved
    held = next(i for i in b["items"] if i["post_id"] == p["id"])
    assert held["held"] and held["decision"] is None and not held.get("eligible")   # never kept for approval
    assert held["id"] not in res["approved"] + res["family"]
    assert posts.get(p["id"])["status"] == "draft"
    for url in (f"/api/posts/{p['id']}/download", f"/api/posts/{p['id']}/slides/1"):
        assert client.get(url).status_code == 400              # nothing customer-facing yet
    ids = {i["id"] for i in checklist_for(posts.get(p["id"]), db.get_settings())}
    assert {"broker_lines", "current_offer", "old_contact", "permission", "project_details"} <= ids


def test_family_check_returns_deal_to_today_and_it_can_be_reused(client):
    _a, p = _deal(client, flyer(1080))
    pid = p["id"]
    # the default caption has placeholders: the family must fill them in (R3A blocks them)
    q = posts.get(pid)
    posts.update(pid, {"title": "Demo Tower", "caption": "Demo Tower by Sample Developers – ask us for the official "
                                                          "details, current offer terms and payment plan."}, q["version"])
    settle_permit(client, pid)
    items = [i["id"] for i in checklist_for(posts.get(pid), db.get_settings())]
    r = client.post(f"/api/family/confirm/{pid}", json={"checked": [i for i in items if i != "broker_lines"], "version": client.get(f"/api/posts/{pid}").json()["version"], "offer_end": {"choice": "none"}})
    assert r.status_code == 400                                 # every specific check is needed
    assert client.post(f"/api/family/confirm/{pid}", json={"checked": items, "version": client.get(f"/api/posts/{pid}").json()["version"], "offer_end": {"choice": "none"}}).status_code == 200
    deals = client.get("/api/developer/deals").json()
    assert [d["id"] for d in deals["verified"]] == [pid] and deals["held"] == []
    client.post(f"/api/today/add/{pid}")
    b = _approve_all(client)
    assert posts.get(pid)["status"] == "ready", b["result"]
    assert client.get(f"/api/posts/{pid}/download").status_code == 200


def test_edit_after_family_check_needs_the_family_again(client):
    _a, p = _deal(client, flyer(1080))
    pid = p["id"]
    q = posts.get(pid)
    posts.update(pid, {"caption": "Demo Tower – ask us for details."}, q["version"])
    items = [i["id"] for i in checklist_for(posts.get(pid), db.get_settings())]
    client.post(f"/api/family/confirm/{pid}", json={"checked": items, "version": client.get(f"/api/posts/{pid}").json()["version"], "offer_end": {"choice": "none"}})
    q = posts.get(pid)
    posts.update(pid, {"composition": dict(q["composition"], cut_bottom=0.9)}, q["version"])
    deals = client.get("/api/developer/deals").json()
    assert [d["id"] for d in deals["held"]] == [pid]


def test_exact_reupload_of_our_own_finished_poster_is_refused(client):
    _a, p = _deal(client, flyer(1080))
    pid = p["id"]
    q = posts.get(pid)
    posts.update(pid, {"title": "Demo Tower", "caption": "Demo Tower – ask us for details."}, q["version"])
    assert check_deal(client, pid).status_code == 200
    items = [i["id"] for i in checklist_for(posts.get(pid), db.get_settings())]
    posts.approve(pid, items)
    data = client.get(f"/api/posts/{pid}/download").content
    r = _upload(client, data, "again.jpg")
    assert r.status_code == 400 and "our own finished posters" in r.json()["detail"]
