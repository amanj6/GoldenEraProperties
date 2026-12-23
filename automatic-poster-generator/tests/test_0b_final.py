"""0B final usability pass: one true "needs family review" status everywhere, approval that covers
only the eligible posts (with the acknowledgement scoped to general posts), ticks that never clear a
problem the app can see, and the laptop's Save to Downloads folder holding the right files in order."""
from __future__ import annotations

import pytest

from app import config, db, posts, today
from app.content.checks import checklist_for
from tests.helpers import approve_shown, flyer, opened, six_ideas, settle_permit


def _deal(client, size=1080, seed=1):
    a = client.post("/api/developer/upload", files={"file": ("f.jpg", flyer(size, seed), "image/jpeg")}).json()["asset"]
    return client.post("/api/developer/create", json={"source_asset": a["id"], "project_name": "", "confirmations": {}}).json()


def _clear(client, pid, title="Demo Tower"):
    """What the family does: fix the caption (no placeholders), then tick every check."""
    q = posts.get(pid)
    posts.update(pid, {"title": title, "caption": f"{title} by Sample Developers – ask us for the official details, "
                                                  "current offer terms and payment plan."}, q["version"])
    settle_permit(client, pid)
    items = [i["id"] for i in checklist_for(posts.get(pid), db.get_settings())]
    r = client.post(f"/api/family/confirm/{pid}", json={"checked": items, "version": client.get(f"/api/posts/{pid}").json()["version"], "offer_end": {"choice": "none"}})
    assert r.status_code == 200, r.text


def _held_everywhere(client, pid) -> dict:
    listed = {p["id"]: p for p in client.get("/api/posts").json()["posts"]}
    return {"saved": listed[pid]["family_hold"],
            "single": client.get(f"/api/posts/{pid}").json()["family_hold"],
            "family": pid in {p["id"] for p in client.get("/api/family/held").json()["posts"]},
            "deals": pid in {d["id"] for d in client.get("/api/developer/deals").json()["held"]}}


def test_new_and_edited_deals_need_family_review_in_every_list(client):
    pid = _deal(client)["id"]
    h = _held_everywhere(client, pid)
    assert h["saved"] and h["single"] and h["family"] and h["deals"]        # the UI's words match the real list
    today.prepare(make_ideas=six_ideas)
    client.post(f"/api/today/add/{pid}")
    item = next(i for i in client.get("/api/today").json()["batch"]["items"] if i["post_id"] == pid)
    assert item["held"] and not item.get("eligible")
    info = client.post(f"/api/today/items/{item['id']}/open").json()     # it can be opened to see why
    assert info["held"]
    assert client.post(f"/api/today/items/{item['id']}/decide", json={"decision": "keep", "review_token": opened(client, item['id'])}).status_code == 400
    _clear(client, pid)
    h = _held_everywhere(client, pid)
    assert not any(h.values())
    assert not client.post(f"/api/today/add/{pid}").json()["added"]         # never added twice
    item = next(i for i in client.get("/api/today").json()["batch"]["items"] if i["post_id"] == pid)
    assert not item["held"] and item["outcome"] is None
    q = posts.get(pid)                                                        # an edit needs the family again
    posts.update(pid, {"composition": dict(q["composition"], cut_bottom=0.9)}, q["version"])
    assert all(_held_everywhere(client, pid).values())


def test_family_ticks_never_clear_a_placeholder(client):
    pid = _deal(client)["id"]
    assert "[" in posts.get(pid)["caption"]                                   # the default caption asks for details
    settle_permit(client, pid)
    items = [i["id"] for i in checklist_for(posts.get(pid), db.get_settings())]
    r = client.post(f"/api/family/confirm/{pid}", json={"checked": items, "version": client.get(f"/api/posts/{pid}").json()["version"], "offer_end": {"choice": "none"}})
    assert r.status_code == 400 and "placeholder" in r.json()["detail"]
    assert _held_everywhere(client, pid)["deals"]


def test_mixed_batch_approves_general_and_cleared_deal_only(client):
    today.prepare(make_ideas=six_ideas)
    cleared = _deal(client, seed=2)["id"]
    _clear(client, cleared)
    unresolved = _deal(client, seed=3)["id"]
    for pid in (cleared, unresolved):
        client.post(f"/api/today/add/{pid}")
    items = client.get("/api/today").json()["batch"]["items"]
    general = items[1]                                                        # an evergreen post, no specific checks
    by_post = {}
    for it in (general, *[i for i in items if i["post_id"] in (cleared, unresolved)]):
        client.post(f"/api/today/items/{it['id']}/open")
        r = client.post(f"/api/today/items/{it['id']}/decide", json={"decision": "keep", "review_token": opened(client, it['id']), "seen_all": True})
        by_post[it["id"]] = r.status_code
    unresolved_item = next(i for i in items if i["post_id"] == unresolved)
    assert by_post[unresolved_item["id"]] == 400
    assert sum(code == 200 for code in by_post.values()) == 2
    before = {p["id"]: p["status"] for p in posts.list_posts()}
    assert client.post("/api/today/approve", json={"acknowledged": False}).status_code == 400
    assert {p["id"]: p["status"] for p in posts.list_posts()} == before        # unticked: nothing approved
    b = client.get("/api/today").json()["batch"]
    assert sum(1 for i in b["items"] if i.get("eligible")) == 2
    assert "general posts" in b["acknowledgement"] and len(b["ack_points"]) == 3
    res = approve_shown(client).json()["batch"]["result"]
    assert len(res["approved"]) == 2 and res["family"] == [] and res["failed"] == []
    assert posts.get(cleared)["status"] == "ready"
    assert posts.get(unresolved)["status"] == "draft"
    general_post = posts.get(client.get("/api/today").json()["batch"]["items"][1]["post_id"])
    assert general_post["status"] == "ready"
    assert "general posts" in general_post["review"]["acknowledgement"]
    assert client.get(f"/api/posts/{unresolved}/download").status_code == 400
    assert client.get(f"/api/posts/{cleared}/download").status_code == 200


def test_missing_laptop_picture_is_recovered_through_today(client):
    today.prepare(make_ideas=six_ideas)
    it = client.get("/api/today").json()["batch"]["items"][1]
    client.post(f"/api/today/items/{it['id']}/open")
    client.post(f"/api/today/items/{it['id']}/decide", json={"decision": "keep", "review_token": opened(client, it['id'])})
    approve_shown(client)
    pid = client.get("/api/today").json()["batch"]["items"][1]["post_id"]
    path = config.DATA_DIR / posts.get(pid)["export_file"]
    path.unlink()                                                             # e.g. a phone check that did not arrive
    out = client.get(f"/api/posts/{pid}").json()
    assert out["export_state"] == "missing" and out["ready_note"]
    client.post(f"/api/today/add/{pid}")                                      # "Look at it again in Today"
    item = next(i for i in client.get("/api/today").json()["batch"]["items"] if i["post_id"] == pid)
    client.post(f"/api/today/items/{item['id']}/open")
    client.post(f"/api/today/items/{item['id']}/decide", json={"decision": "keep", "review_token": opened(client, item['id'])})
    approve_shown(client)
    assert client.get(f"/api/posts/{pid}").json()["export_state"] == "current"
    assert client.get(f"/api/posts/{pid}/download").status_code == 200


def test_save_to_downloads_slides_in_order_with_matching_caption(client, tmp_path, monkeypatch):
    monkeypatch.setattr(posts, "downloads_dir", lambda: tmp_path / "Downloads" / "Golden Era")
    p = client.post("/api/carousels/car-rent-vs-buy/post").json()
    q = posts.get(p["id"])
    posts.approve(q["id"], [i["id"] for i in checklist_for(q, db.get_settings())])
    r = client.post(f"/api/posts/{p['id']}/save-to-downloads").json()
    folder = tmp_path / "Downloads" / "Golden Era" / r["folder"].split("/")[-1]
    pics = sorted(f for f in folder.iterdir() if f.suffix == ".png")
    n = len(p["composition"]["slides"])
    assert len(pics) == n
    for i, f in enumerate(pics, 1):                                           # file order = slide order
        assert f.read_bytes() == client.get(f"/api/posts/{p['id']}/slides/{i}").content
    q = posts.get(p["id"])
    want = (q["caption"] or "").rstrip() + ("\n\n" + q["hashtags"].strip() if q.get("hashtags") else "") + "\n"
    assert (folder / "caption.txt").read_text() == want


def test_checks_the_family_did_are_not_asked_again(client):
    today.prepare(make_ideas=six_ideas)
    pid = _deal(client, seed=4)["id"]
    _clear(client, pid)
    client.post(f"/api/today/add/{pid}")
    item = next(i for i in client.get("/api/today").json()["batch"]["items"] if i["post_id"] == pid)
    info = client.post(f"/api/today/items/{item['id']}/open").json()
    assert info["specific"] == [] and not info["held"]
    assert client.post(f"/api/today/items/{item['id']}/decide", json={"decision": "keep", "review_token": opened(client, item['id'])}).status_code == 200
    b = client.get("/api/today").json()["batch"]
    assert next(i for i in b["items"] if i["post_id"] == pid)["eligible"]


def test_family_caption_edit_through_the_save_path_clears_only_after_ticks(client):
    """The Family check caption box: blank and placeholder captions stay blocked, a saved caption
    keeps the artwork and original, an edit after checking needs the ticks again, and the reply
    word is added at approval (never typed by the family)."""
    pid = _deal(client, seed=5)["id"]
    items = [i["id"] for i in checklist_for(posts.get(pid), db.get_settings())]
    q = client.get(f"/api/posts/{pid}").json()
    comp, asset = q["composition"], q["composition"]["source_asset"]
    original = client.get(f"/api/developer/{asset}/original").content
    # blank caption: saved by the API but the family check refuses it
    q = client.put(f"/api/posts/{pid}", json={"caption": "  ", "version": q["version"]}).json()
    r = client.post(f"/api/family/confirm/{pid}", json={"checked": items, "version": client.get(f"/api/posts/{pid}").json()["version"], "offer_end": {"choice": "none"}})
    assert r.status_code == 400 and "empty" in r.json()["detail"]
    # a real caption, via the same PUT the screen uses
    words = "Demo Bay Residences by Sample Developers: 10% down payment, 60/40 plan."
    q = client.put(f"/api/posts/{pid}", json={"caption": words, "version": q["version"]}).json()
    assert q["composition"] == comp and q["family_hold"]                     # artwork kept, still held
    assert client.get(f"/api/developer/{asset}/original").content == original
    settle_permit(client, pid)
    items = [i["id"] for i in checklist_for(posts.get(pid), db.get_settings())]
    assert client.post(f"/api/family/confirm/{pid}", json={"checked": items, "version": client.get(f"/api/posts/{pid}").json()["version"], "offer_end": {"choice": "none"}}).status_code == 200
    assert not client.get(f"/api/posts/{pid}").json()["family_hold"]
    # editing again after the check puts it back on hold
    q = client.get(f"/api/posts/{pid}").json()
    q = client.put(f"/api/posts/{pid}", json={"caption": words + " Ask us.", "version": q["version"]}).json()
    assert q["family_hold"] and q["status"] == "draft"
    settle_permit(client, pid)
    assert client.post(f"/api/family/confirm/{pid}", json={"checked": items, "version": client.get(f"/api/posts/{pid}").json()["version"], "offer_end": {"choice": "none"}}).status_code == 200
    # the reply word is added by the app and survives
    p = posts.get(pid)
    final = posts.final_caption(p)
    assert final.startswith(words + " Ask us.")
    code = (p.get("review") or {}).get("cta_code")
    if code:
        assert code in final


def _approve_second_idea(client):
    today.prepare(make_ideas=six_ideas)
    it = client.get("/api/today").json()["batch"]["items"][1]
    client.post(f"/api/today/items/{it['id']}/open")
    client.post(f"/api/today/items/{it['id']}/decide", json={"decision": "keep", "review_token": opened(client, it['id'])})
    approve_shown(client)
    return it["id"], client.get("/api/today").json()["batch"]["items"][1]["post_id"]


def _item(client, item_id):
    return next(i for i in client.get("/api/today").json()["batch"]["items"] if i["id"] == item_id)


def _summary_set(client):
    """What the summary screen lists as 'Will be approved' (same filter as viewTodaySummary)."""
    out = set()
    for it in client.get("/api/today").json()["batch"]["items"]:
        p = it["post"] or {}
        done = p.get("status") == "posted" or (p.get("status") == "ready" and not it.get("fresh"))
        if it.get("decision") == "keep" and p and not done and not it.get("changed") and not it.get("held") and it.get("eligible"):
            out.add(it["id"])
    return out


def _out_of_date(how, client, pid):
    if how == "missing":
        (config.DATA_DIR / posts.get(pid)["export_file"]).unlink()
    elif how == "changed":
        f = config.DATA_DIR / posts.get(pid)["export_file"]
        f.write_bytes(f.read_bytes() + b"x")
    else:
        client.put("/api/settings", json={"phone": "+971 50 111 2222"})



@pytest.mark.parametrize("how,state", [("missing", "missing"), ("changed", "changed"), ("contacts", "stale_contacts")])
def test_out_of_date_ready_post_is_never_reapproved_on_an_old_keep(client, how, state):
    item_id, pid = _approve_second_idea(client)
    _out_of_date(how, client, pid)
    it = _item(client, item_id)
    assert it["fresh"] == state and it["fresh_note"] and it["decision"] is None     # shown as "needs a fresh look"
    assert _summary_set(client) == set()
    res = approve_shown(client).json()["batch"]["result"]
    assert res["approved"] == [] and res["already"] == []                           # the old Keep does not count
    assert today.fresh_review(posts.get(pid)) == state
    # a fresh look and Keep: the summary and the server agree on exactly this post
    client.post(f"/api/today/items/{item_id}/open")
    assert client.post(f"/api/today/items/{item_id}/decide", json={"decision": "keep", "review_token": opened(client, item_id)}).status_code == 200
    assert _summary_set(client) == {item_id}
    assert client.post("/api/today/approve", json={"acknowledged": False}).status_code == 400
    assert today.fresh_review(posts.get(pid)) == state                              # unticked: nothing redone
    res = approve_shown(client).json()["batch"]["result"]
    assert res["approved"] == [item_id]
    p = posts.get(pid)
    assert today.fresh_review(p) is None and p["review"]["acknowledgement"] == today.ACKNOWLEDGEMENT
    assert _summary_set(client) == set() and not _item(client, item_id).get("fresh")
    # and it is not reapproved again by another press
    res = approve_shown(client).json()["batch"]["result"]
    assert res["approved"] == [] and res["already"] == []


def test_out_of_date_ready_developer_deal_goes_back_to_the_family(client):
    today.prepare(make_ideas=six_ideas)
    pid = _deal(client, seed=6)["id"]
    _clear(client, pid)
    client.post(f"/api/today/add/{pid}")
    item = next(i for i in client.get("/api/today").json()["batch"]["items"] if i["post_id"] == pid)
    client.post(f"/api/today/items/{item['id']}/open")
    client.post(f"/api/today/items/{item['id']}/decide", json={"decision": "keep", "review_token": opened(client, item['id'])})
    assert approve_shown(client).json()["batch"]["result"]["approved"] == [item["id"]]
    assert not client.get(f"/api/posts/{pid}").json()["family_hold"]               # Ready and current: not held
    client.put("/api/settings", json={"phone": "+971 50 111 2222"})
    assert client.get(f"/api/posts/{pid}").json()["family_hold"]                   # needs the family again
    assert pid in {p["id"] for p in client.get("/api/family/held").json()["posts"]}
    assert _item(client, item["id"])["held"] and _summary_set(client) == set()
    assert client.post(f"/api/today/items/{item['id']}/decide", json={"decision": "keep", "review_token": opened(client, item['id'])}).status_code == 400
    items = [i["id"] for i in checklist_for(posts.get(pid), db.get_settings())]
    assert client.post(f"/api/family/confirm/{pid}", json={"checked": items, "version": client.get(f"/api/posts/{pid}").json()["version"], "offer_end": {"choice": "none"}}).status_code == 200
    client.post(f"/api/today/add/{pid}")
    client.post(f"/api/today/items/{item['id']}/open")
    assert client.post(f"/api/today/items/{item['id']}/decide", json={"decision": "keep", "review_token": opened(client, item['id'])}).status_code == 200
    assert _summary_set(client) == {item["id"]}
    assert approve_shown(client).json()["batch"]["result"]["approved"] == [item["id"]]
    assert client.get(f"/api/posts/{pid}").json()["export_state"] == "current"


# ---- approval binds to what the approval page showed; Try again retries only failed items

def _page(client):
    """The approval page's payload at this moment (what the user is looking at)."""
    b = client.get("/api/today").json()["batch"]
    out = []
    for it in b["items"]:
        p = it.get("post") or {}
        done = p.get("status") == "posted" or (p.get("status") == "ready" and not it.get("fresh"))
        if it.get("decision") == "keep" and p and not done and not it.get("changed") and not it.get("held"):
            out.append({"id": it["id"], "token": it.get("ack_token"), "eligible": bool(it.get("eligible"))})
    return out


def _keep_items(client, idx, **kw):
    items = client.get("/api/today").json()["batch"]["items"]
    for k in idx:
        client.post(f"/api/today/items/{items[k]['id']}/open")
        client.post(f"/api/today/items/{items[k]['id']}/decide", json={"decision": "keep", "review_token": opened(client, items[k]['id']), **kw})
    return client.get("/api/today").json()["batch"]["items"]


def test_approval_covers_only_the_posts_and_versions_on_the_page(client):
    today.prepare(make_ideas=six_ideas)
    items = _keep_items(client, [0, 1, 2])            # 0 is news: kept without its source tick (not eligible)
    assert client.post("/api/today/approve", json={"acknowledged": True}).status_code == 400   # no page: nothing
    page = _page(client)
    assert {x["id"]: x["eligible"] for x in page} == {items[0]["id"]: False, items[1]["id"]: True, items[2]["id"]: True}
    # after the page was shown: post 2 is edited, the news post becomes eligible, post 3 is kept
    p2 = posts.get(items[2]["post_id"])
    posts.update(p2["id"], {"caption": p2["caption"] + " Edited."}, p2["version"])
    info = client.post(f"/api/today/items/{items[0]['id']}/open").json()
    src = [c["id"] for c in info["specific"] if c["id"] == "source"]
    client.post(f"/api/today/items/{items[0]['id']}/decide", json={"decision": "keep", "review_token": opened(client, items[0]['id']), "confirmed": src})
    assert next(i for i in client.get("/api/today").json()["batch"]["items"] if i["id"] == items[0]["id"])["eligible"]
    items = _keep_items(client, [3])
    res = client.post("/api/today/approve", json={"acknowledged": True, "items": page}).json()["batch"]["result"]
    assert res["approved"] == [items[1]["id"]]                                 # only the unchanged, shown, eligible one
    assert set(res["changed"]) == {items[0]["id"], items[2]["id"]} and res["family"] == []
    for k in (0, 2, 3):
        assert posts.get(items[k]["post_id"])["status"] == "draft"
    assert next(i for i in client.get("/api/today").json()["batch"]["items"] if i["id"] == items[3]["id"])["decision"] == "keep"


def test_try_again_retries_only_failed_items_in_the_acknowledged_version(client, monkeypatch):
    today.prepare(make_ideas=six_ideas)
    items = _keep_items(client, [1, 2])
    real = posts.approve
    failing = {items[1]["post_id"], items[2]["post_id"]}

    def flaky(pid, checked, confirmed_date=None):
        if pid in failing:
            raise OSError("disk full")
        return real(pid, checked, confirmed_date)
    monkeypatch.setattr(posts, "approve", flaky)
    res = approve_shown(client).json()["batch"]["result"]
    assert set(res["failed"]) == {items[1]["id"], items[2]["id"]}
    monkeypatch.setattr(posts, "approve", real)
    items = _keep_items(client, [3])                                           # newly kept after the tick
    p2 = posts.get(items[2]["post_id"])                                        # a failed post edited since
    posts.update(p2["id"], {"caption": p2["caption"] + " Edited."}, p2["version"])
    res = client.post("/api/today/approve", json={"retry": [i["id"] for i in items]}).json()["batch"]["result"]
    assert res["approved"] == [items[1]["id"]] and res["changed"] == [items[2]["id"]]
    assert posts.get(items[2]["post_id"])["status"] == "draft"
    assert posts.get(items[3]["post_id"])["status"] == "draft"                 # never acknowledged: not approved


def test_carousel_needing_a_fresh_look_must_have_every_slide_seen_again(client):
    today.prepare(make_ideas=six_ideas)
    items = client.get("/api/today").json()["batch"]["items"]
    car = next(i for i in items if (i.get("slides") or 0) > 1)
    client.post(f"/api/today/items/{car['id']}/open")
    assert client.post(f"/api/today/items/{car['id']}/decide", json={"decision": "keep", "review_token": opened(client, car['id'])}).status_code == 400
    assert client.post(f"/api/today/items/{car['id']}/decide", json={"decision": "keep", "review_token": opened(client, car['id']), "seen_all": True}).status_code == 200
    assert approve_shown(client).json()["batch"]["result"]["approved"] == [car["id"]]
    pid = next(i for i in client.get("/api/today").json()["batch"]["items"] if i["id"] == car["id"])["post_id"]
    export = config.DATA_DIR / posts.get(pid)["export_file"]
    for f in (export.iterdir() if export.is_dir() else [export]):
        f.unlink()
    it = next(i for i in client.get("/api/today").json()["batch"]["items"] if i["id"] == car["id"])
    assert it["fresh"] == "missing" and not it["seen_all"]                    # the earlier "seen all" no longer counts
    client.post(f"/api/today/items/{car['id']}/open")
    r = client.post(f"/api/today/items/{car['id']}/decide", json={"decision": "keep", "review_token": opened(client, car['id'])})
    assert r.status_code == 400 and "slides" in r.json()["detail"]
    assert client.post(f"/api/today/items/{car['id']}/decide", json={"decision": "keep", "review_token": opened(client, car['id']), "seen_all": True}).status_code == 200
    assert approve_shown(client).json()["batch"]["result"]["approved"] == [car["id"]]
    assert today.fresh_review(posts.get(pid)) is None


def test_changed_developer_export_is_held_on_every_screen_and_recovered_by_the_family(client):
    today.prepare(make_ideas=six_ideas)
    pid = _deal(client, seed=7)["id"]
    _clear(client, pid)
    client.post(f"/api/today/add/{pid}")
    item = next(i for i in client.get("/api/today").json()["batch"]["items"] if i["post_id"] == pid)
    client.post(f"/api/today/items/{item['id']}/open")
    client.post(f"/api/today/items/{item['id']}/decide", json={"decision": "keep", "review_token": opened(client, item['id'])})
    assert approve_shown(client).json()["batch"]["result"]["approved"] == [item["id"]]
    assert not _held_everywhere(client, pid)["single"]
    f = config.DATA_DIR / posts.get(pid)["export_file"]
    f.write_bytes(f.read_bytes() + b"x")                                       # the saved deal file was altered
    h = _held_everywhere(client, pid)
    assert h["saved"] and h["single"] and h["family"] and h["deals"]           # Saved posts, post, Family tools, Deals
    assert client.get(f"/api/posts/{pid}").json()["export_state"] == "changed"
    listed = {p["id"]: p for p in client.get("/api/posts").json()["posts"]}
    assert listed[pid]["export_state"] == "changed"
    assert next(i for i in client.get("/api/today").json()["batch"]["items"] if i["id"] == item["id"])["held"]
    assert client.get(f"/api/posts/{pid}/download").status_code == 400
    items = [i["id"] for i in checklist_for(posts.get(pid), db.get_settings())]  # recovery through Family tools
    assert client.post(f"/api/family/confirm/{pid}", json={"checked": items, "version": client.get(f"/api/posts/{pid}").json()["version"], "offer_end": {"choice": "none"}}).status_code == 200
    client.post(f"/api/today/add/{pid}")
    client.post(f"/api/today/items/{item['id']}/open")
    assert client.post(f"/api/today/items/{item['id']}/decide", json={"decision": "keep", "review_token": opened(client, item['id'])}).status_code == 200
    assert approve_shown(client).json()["batch"]["result"]["approved"] == [item["id"]]
    assert client.get(f"/api/posts/{pid}").json()["export_state"] == "current"
    assert not any(_held_everywhere(client, pid).values())
