"""Milestone 1B, change 1: one rule decides whether a post may reach a customer, clearance belongs to
the exact content that was checked, and a configured permit QR code can never silently go missing."""
from __future__ import annotations

import io
import json
import zipfile

import pytest

from app import config, db, posts, sync, today
from app.content.checks import checklist_for
from tests.helpers import approve_shown, carousel_comp, comp_for, contacts_seen, flyer, opened, six_ideas, settle_permit

WORDS = "Demo Tower by Sample Developers – ask us for the official details."


def ticks(pid):
    return [i["id"] for i in checklist_for(posts.get(pid), db.get_settings())]


def new_deal(client, seed=1, caption=WORDS):
    a = client.post("/api/developer/upload", files={"file": ("f.jpg", flyer(1080, seed), "image/jpeg")}).json()["asset"]
    p = client.post("/api/developer/create", json={"source_asset": a["id"], "project_name": "Demo Tower"}).json()
    return client.put(f"/api/posts/{p['id']}", json={"caption": caption, "version": p["version"]}).json()


def confirm(client, pid, **extra):
    settle_permit(client, pid)
    body = {"checked": ticks(pid), "version": posts.get(pid)["version"], "offer_end": {"choice": "none"}} | extra
    return client.post(f"/api/family/confirm/{pid}", json=body)


def approve(client, pid, **extra):
    return client.post(f"/api/posts/{pid}/approve", json={"contacts_token": contacts_seen(), "checked": ticks(pid), "version": posts.get(pid)["version"]} | extra)


def ready_deal(client, seed=1):
    p = new_deal(client, seed)
    assert confirm(client, p["id"]).status_code == 200
    assert approve(client, p["id"]).status_code == 200
    return posts.get(p["id"])


def ordinary(client, comp=None, caption="A plain guide for buyers.", **extra):
    return client.post("/api/posts", json={"title": "Guide", "category": "education", "caption": caption,
                                           "composition": comp or comp_for("editorial")} | extra).json()


def make_legacy(pid):
    """A deal approved by an earlier version of the app: no exact-content clearance was stored."""
    r = dict(posts.get(pid)["review"])
    r.pop("family_cfp", None)
    r["family_fp"] = "legacy"
    db.update("posts", "id", pid, {"review": r})


def outputs(client, pid):
    token = client.get(f"/api/posts/{pid}").json().get("release_token")
    return {"download": client.get(f"/api/posts/{pid}/download").status_code,
            "slide": client.get(f"/api/posts/{pid}/slides/1").status_code,
            "save": client.post(f"/api/posts/{pid}/save-to-downloads").status_code,
            "video": client.post(f"/api/posts/{pid}/video").status_code,
            "caption": client.get(f"/api/posts/{pid}/caption?token={token}").status_code,
            "posted": client.post(f"/api/posts/{pid}/posted", json={}).status_code}


@pytest.fixture(autouse=True)
def _downloads(tmp_path, monkeypatch):
    monkeypatch.setattr(posts, "downloads_dir", lambda: tmp_path / "Downloads")
    from app.render import video
    monkeypatch.setattr(video, "make_video", lambda comp, s, out, **k: out.write_bytes(b"video"))


# ------------------------------------------------------------------ approval

def test_an_unchecked_deal_cannot_be_approved_directly(client):
    pid = new_deal(client)["id"]
    r = approve(client, pid)
    assert r.status_code == 400 and posts.get(pid)["status"] == "draft"
    with pytest.raises(posts.NotReady):
        posts.approve(pid, ticks(pid))


def test_a_deal_disguised_as_an_ordinary_post_is_still_a_deal(client):
    d = new_deal(client)
    p = ordinary(client, comp=d["composition"], caption=WORDS)
    assert p["family_hold"] and approve(client, p["id"]).status_code == 400


def test_approval_and_confirmation_need_the_version_that_was_shown(client):
    p = ordinary(client)
    old = p["version"]
    client.put(f"/api/posts/{p['id']}", json={"caption": "Changed on the phone.", "version": old})
    for body in ({"version": old}, {"version": None}):
        r = approve(client, p["id"], **body)
        assert r.status_code == 409 and "again" in r.json()["detail"]
    assert posts.get(p["id"])["status"] == "draft"
    d = new_deal(client)
    client.put(f"/api/posts/{d['id']}", json={"caption": WORDS + " New.", "version": d["version"]})
    for v in (d["version"], None):
        assert confirm(client, d["id"], version=v).status_code == 409
    assert client.get(f"/api/posts/{d['id']}").json()["family_hold"]


def test_client_fields_never_grant_clearance(client):
    fake = {"family_verified": True, "family_checked": ["permission"], "family_cfp": "x", "family_fp": "x",
            "checked": ["contacts"], "export_files": [], "render_version": 99, "offer_end": {"choice": "none"}}
    p = ordinary(client, review=fake | {"needs_date": True})
    assert not set(fake) & set(posts.get(p["id"])["review"]) and posts.get(p["id"])["review"]["needs_date"]
    d = new_deal(client)
    for k, v in fake.items():
        r = client.put(f"/api/posts/{d['id']}", json={"review_patch": {k: v}, "version": posts.get(d["id"])["version"]})
        assert r.status_code == 400, k
    r = client.put(f"/api/posts/{d['id']}", json={"review_patch": {"needs_family": None}, "version": d["version"]})
    assert r.status_code == 400
    assert client.get(f"/api/posts/{d['id']}").json()["family_hold"]


def test_a_copy_of_a_cleared_deal_starts_unchecked(client):
    p = ready_deal(client)
    c = client.post(f"/api/posts/{p['id']}/duplicate").json()
    assert c["status"] == "draft" and c["family_hold"] and approve(client, c["id"]).status_code == 400


@pytest.mark.parametrize("change", ["caption", "source", "artwork", "qr", "hashtags"])
def test_a_material_change_cancels_the_clearance(client, change):
    pid = new_deal(client)["id"]
    assert confirm(client, pid).status_code == 200 and not client.get(f"/api/posts/{pid}").json()["family_hold"]
    q = posts.get(pid)
    body = {"caption": {"caption": q["caption"] + " 5% off."}, "hashtags": {"hashtags": "#Other"},
            "source": {"source": dict(q["source"], note="other terms")},
            "artwork": {"composition": dict(q["composition"], cut_bottom=0.9)},
            "qr": {"composition": dict(q["composition"], qr={"ref": "Permit 2"})}}[change]
    assert client.put(f"/api/posts/{pid}", json=body | {"version": q["version"]}).json()["family_hold"]


def test_app_formatting_and_harmless_edits_keep_the_clearance(client):
    client.put("/api/settings", json={"whatsapp": "+971 50 000 0000", "orn": "12345"})
    client.put("/api/settings", json={"whatsapp_confirm": "+971 50 000 0000"})
    p = ready_deal(client)
    assert "RERA ORN 12345" in p["caption"] and "wa.me" in p["caption"] and p["review"]["cta_code"] in p["caption"]
    before = client.get(f"/api/posts/{p['id']}").json()
    assert not before["family_hold"]
    client.put(f"/api/posts/{p['id']}", json={"planned_date": "2026-12-30", "note": "call back"})
    client.put("/api/settings", json={"orn": "99999"})
    after = client.get(f"/api/posts/{p['id']}").json()
    assert not after["family_hold"] and after["status"] == "ready"
    assert after["release_token"] == before["release_token"]
    assert client.get(f"/api/posts/{p['id']}/download").status_code == 200


def test_changing_the_source_of_a_ready_post_needs_a_new_check(client):
    src = {"publisher": "Example News", "url": "https://example.test/a"}
    p = ordinary(client, source=src)
    assert approve(client, p["id"]).status_code == 200
    q = posts.get(p["id"])
    same = client.put(f"/api/posts/{p['id']}", json={"source": src, "version": q["version"]}).json()
    assert same["status"] == "ready"
    out = client.put(f"/api/posts/{p['id']}", json={"source": dict(src, url="https://example.test/b"), "version": same["version"]}).json()
    assert out["status"] == "draft"


def test_a_source_changed_after_keep_must_be_looked_at_again(client):
    today.prepare(make_ideas=six_ideas)
    it = client.get("/api/today").json()["batch"]["items"][0]
    info = client.post(f"/api/today/items/{it['id']}/open").json()
    client.post(f"/api/today/items/{it['id']}/decide", json={"decision": "keep", "review_token": opened(client, it['id']), "confirmed": [c["id"] for c in info["specific"]]})
    p = posts.get(info["post"]["id"])
    client.put(f"/api/posts/{p['id']}", json={"source": dict(p["source"], url="https://example.test/other"), "version": p["version"]})
    assert approve_shown(client).json()["batch"]["result"]["approved"] == []
    assert posts.get(p["id"])["status"] == "draft"


# ------------------------------------------------------------------ release

def test_formerly_ready_unverified_deal_is_held_everywhere_and_recovers(client):
    p = ready_deal(client)
    pid = p["id"]
    original = client.get(f"/api/developer/{p['composition']['source_asset']}/original").content
    picture = config.DATA_DIR / p["export_file"]
    data = picture.read_bytes()
    make_legacy(pid)
    assert set(outputs(client, pid).values()) == {400}
    out = client.get(f"/api/posts/{pid}").json()
    assert out["family_hold"] and out["hold"]["action"] and out["status"] == "ready"
    assert picture.read_bytes() == data and posts.get(pid)["version"] == p["version"]     # nothing redrawn
    assert pid in [d["id"] for d in client.get("/api/developer/deals").json()["held"]]
    today.prepare(make_ideas=six_ideas)
    client.post(f"/api/today/add/{pid}")
    assert confirm(client, pid).status_code == 200
    assert posts.get(pid)["status"] == "draft"                        # checked is not approved
    client.post(f"/api/today/add/{pid}")
    items = [i for i in client.get("/api/today").json()["batch"]["items"] if i["post_id"] == pid]
    assert len(items) == 1 and items[0]["decision"] is None and not items[0]["held"]
    client.post(f"/api/today/items/{items[0]['id']}/open")
    client.post(f"/api/today/items/{items[0]['id']}/decide", json={"decision": "keep", "review_token": opened(client, items[0]['id'])})
    assert approve_shown(client).json()["batch"]["result"]["approved"] == [items[0]["id"]]
    assert set(outputs(client, pid).values()) == {200}
    assert picture.read_bytes() == data                               # the earlier approved file is kept
    assert client.get(f"/api/developer/{p['composition']['source_asset']}/original").content == original


def test_posted_history_is_never_gated_or_rewritten(client):
    p = ready_deal(client)
    client.post(f"/api/posts/{p['id']}/posted", json={"date": "2026-12-20"})
    make_legacy(p["id"])
    before = posts.get(p["id"])
    out = client.get(f"/api/posts/{p['id']}").json()
    assert out["status"] == "posted" and not out["family_hold"]
    assert client.get(f"/api/posts/{p['id']}/download").status_code == 200
    assert client.get(f"/api/posts/{p['id']}/caption?token={out['release_token']}").json()["text"].startswith("Demo Tower")
    assert confirm(client, p["id"]).status_code == 400 and posts.get(p["id"]) == before


def test_caption_copy_checks_the_current_post_at_that_moment(client):
    p = ordinary(client)
    assert client.get(f"/api/posts/{p['id']}/caption").status_code == 409             # no page version: refused
    assert client.get(f"/api/posts/{p['id']}/caption?draft=1").json()["text"].startswith("A plain guide")
    approve(client, p["id"])
    page = client.get(f"/api/posts/{p['id']}").json()
    url = f"/api/posts/{p['id']}/caption?token={page['release_token']}"
    text = client.get(url).json()["text"]
    assert text == page["caption"] + "\n\n" + page["hashtags"] if page["hashtags"] else text == page["caption"]
    client.put(f"/api/posts/{p['id']}", json={"planned_date": "2026-12-31"})
    assert client.get(url).status_code == 200                                         # planning a day changes nothing public
    q = posts.get(p["id"])
    client.put(f"/api/posts/{p['id']}", json={"caption": "New words.", "version": q["version"]})
    r = client.get(url)
    assert r.status_code in (400, 409) and "New words" not in r.text                # the old tab gets nothing
    approve(client, p["id"])
    assert client.get(url).status_code == 409
    new = client.get(f"/api/posts/{p['id']}").json()["release_token"]
    assert "New words" in client.get(f"/api/posts/{p['id']}/caption?token={new}").json()["text"]


def test_old_tab_outputs_are_refused_for_a_newer_approval(client):
    p = ordinary(client)
    approve(client, p["id"])
    old = client.get(f"/api/posts/{p['id']}").json()["release_token"]
    q = posts.get(p["id"])
    client.put(f"/api/posts/{p['id']}", json={"caption": "New words.", "version": q["version"]})
    approve(client, p["id"])
    pid = p["id"]
    assert client.get(f"/api/posts/{pid}/download?token={old}").status_code == 409
    assert client.get(f"/api/posts/{pid}/slides/1?token={old}").status_code == 409
    for path in ("save-to-downloads", "video", "posted"):
        assert client.post(f"/api/posts/{pid}/{path}", json={"token": old}).status_code == 409, path
    assert posts.get(pid)["status"] == "ready"


def test_held_deal_caption_and_kept_draft(client):
    d = new_deal(client)
    assert client.get(f"/api/posts/{d['id']}/caption?draft=1").status_code == 400
    assert client.put(f"/api/posts/{d['id']}", json={"caption": "Fixed.", "version": d["version"]}).status_code == 200


# ------------------------------------------------------------------ permit QR

def _qr(client):
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGB", (200, 200), "black").save(b, "PNG")
    return client.post("/api/assets", files={"file": ("qr.png", b.getvalue(), "image/png")}, data={"kind": "qr"}).json()["id"]


@pytest.mark.parametrize("where", ["poster", "first slide", "last slide"])
@pytest.mark.parametrize("fault", ["missing", "damaged"])
def test_missing_permit_qr_blocks_approval(client, where, fault):
    aid = _qr(client)
    comp = comp_for("editorial") if where == "poster" else carousel_comp(3)
    target = comp if where == "poster" else comp["slides"][0 if where == "first slide" else -1]
    target["qr"] = {"asset_id": aid, "ref": "Permit 1"}
    p = ordinary(client, comp=comp)
    path = config.DATA_DIR / db.one("SELECT filename FROM assets WHERE id=?", (aid,))["filename"]
    good = path.read_bytes()
    path.unlink() if fault == "missing" else path.write_bytes(b"not a picture")
    r = approve(client, p["id"])
    assert r.status_code == 400 and "permit QR" in r.json()["detail"], r.text
    assert posts.get(p["id"])["status"] == "draft" and not posts.get(p["id"]).get("export_file")
    path.write_bytes(good)
    assert approve(client, p["id"]).status_code == 200


def test_stored_approved_picture_survives_a_missing_qr_file(client):
    aid = _qr(client)
    p = ordinary(client, comp=comp_for("editorial", qr={"asset_id": aid, "ref": "Permit 1"}))
    approve(client, p["id"])
    data = client.get(f"/api/posts/{p['id']}/download").content
    (config.DATA_DIR / db.one("SELECT filename FROM assets WHERE id=?", (aid,))["filename"]).unlink()
    assert client.get(f"/api/posts/{p['id']}/download").content == data


# ------------------------------------------------------------------ Today and the phone

def test_five_eligible_and_one_incomplete_deal(client):
    today.prepare(make_ideas=six_ideas)
    pid = new_deal(client)["id"]
    client.post(f"/api/today/add/{pid}")
    b = client.get("/api/today").json()["batch"]
    assert [i["post_id"] for i in b["items"] if i["incomplete"]] == [pid]
    for n, it in enumerate([i for i in b["items"] if not i["incomplete"]], 1):
        info = client.post(f"/api/today/items/{it['id']}/open").json()
        assert (info["position"], info["total"]) == (n, 5)
        assert client.post(f"/api/today/items/{it['id']}/decide", json={
            "decision": "keep", "review_token": opened(client, it['id']), "seen_all": True, "confirmed": [c["id"] for c in info["specific"]]}).status_code == 200
    res = approve_shown(client).json()["batch"]["result"]
    assert len(res["approved"]) == 5 and not res["family"] and not res["failed"]
    assert posts.get(pid)["status"] == "draft"
    # one person finishes the deal alone: back in Today once, not approved
    assert confirm(client, pid).status_code == 200
    assert not client.post(f"/api/today/add/{pid}").json()["added"]
    mine = [i for i in client.get("/api/today").json()["batch"]["items"] if i["post_id"] == pid]
    assert len(mine) == 1 and not mine[0]["incomplete"] and mine[0]["decision"] is None
    assert posts.get(pid)["status"] == "draft"


def test_an_idea_with_unfinished_words_becomes_a_saved_draft_not_a_today_item(client):
    ideas = six_ideas()
    ideas["ideas"][1]["caption"] = "[Add one sentence in your own words]"
    today.prepare(make_ideas=lambda: ideas)
    items = client.get("/api/today").json()["batch"]["items"]
    assert items[1]["incomplete"]["action"] and [bool(i["incomplete"]) for i in items].count(True) == 1
    p = client.get(f"/api/posts/{items[1]['post_id']}").json()
    assert p["status"] == "draft" and p["family_hold"]


def test_sync_never_draws_or_releases_a_held_deal(client):
    p = ready_deal(client)
    cur = db._connect().execute("SELECT * FROM posts WHERE id=?", (p["id"],))
    base = dict(zip([d[0] for d in cur.description], cur.fetchone()))
    review = {k: v for k, v in p["review"].items() if k not in ("family_cfp", "export_files")}
    phone = dict(base, review=json.dumps(review), export_file=None, version=p["version"] + 1)
    report = sync.apply_push("push-1", [{"table": "posts", "key": p["id"], "base": base, "phone": phone}], {})
    assert report["applied"] == 1
    assert not posts.get(p["id"]).get("export_file")
    data = client.post("/api/sync/snapshot", json={}).content
    import sqlite3
    f = config.DATA_DIR / "snap-test.db"
    f.write_bytes(zipfile.ZipFile(io.BytesIO(data)).read("golden_era.db"))
    row = sqlite3.connect(f).execute("SELECT state FROM laptop_exports WHERE post_id=?", (p["id"],)).fetchone()
    assert row[0] != "current"
