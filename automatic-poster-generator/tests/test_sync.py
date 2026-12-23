"""Away mode: the phone works on its own copy and later sends its changes to the laptop.
The laptop and the phone each get their own folder; the phone side runs with
config.PHONE_MODE on, exactly as it does inside the phone's browser."""
from __future__ import annotations

import asyncio
import json

import pytest
from starlette.requests import Request

from app import auth, config, db, phone, sync
from app.content import photos as photo_lib
from tests.conftest import jpeg_bytes
from tests.helpers import contacts_seen


class Devices:
    def __init__(self, tmp_path, monkeypatch):
        self.tmp, self.mp = tmp_path, monkeypatch
        self.laptop_data = config.DATA_DIR
        self.laptop_photos = tmp_path / "laptop-my-photos"
        self.as_laptop()

    def _use(self, data, photos, phone_mode, base=None):
        db.reset_connection()
        self.mp.setattr(config, "DATA_DIR", data)
        self.mp.setattr(photo_lib, "MY_DIR", photos)
        self.mp.setattr(config, "PHONE_MODE", phone_mode)
        if base:
            self.mp.setattr(phone, "BASE_DIR", base)
        config.ensure_dirs()

    def as_laptop(self):
        self._use(self.laptop_data, self.laptop_photos, False)

    def as_phone(self):
        self._use(self.tmp / "phone" / "work", self.tmp / "phone" / "work" / "my-photos", True,
                  self.tmp / "phone" / "base")


@pytest.fixture
def dev(tmp_path, monkeypatch):
    return Devices(tmp_path, monkeypatch)


def phone_call(method, url, body=None):
    hdr = [("content-type", "application/json")] if body is not None else []
    r = asyncio.run(phone.handle(method, url, hdr, json.dumps(body).encode() if body is not None else None))
    return r["status"], (json.loads(r["body"]) if r["body"][:1] in (b"{", b"[") else r["body"])


def sync_now(dev, client):
    """What the phone does when it finds the laptop: send its changes, then take a fresh copy."""
    dev.as_phone()
    body = phone.push_body()
    have = json.loads(phone.have_files())
    dev.as_laptop()
    report = None
    if body:
        r = client.post("/api/sync/push", content=body["body"], headers={"content-type": body["content_type"]})
        assert r.status_code == 200, r.text
        report = r.json()
    snap = client.post("/api/sync/snapshot", json={"have": have})
    assert snap.status_code == 200
    dev.as_phone()
    phone.take_snapshot(snap.content)
    dev.as_laptop()
    return report


def a_post(client, title="Laptop post", caption="Hello"):
    comp = client.post("/api/suggest", json={"seed": 3}).json()["ideas"][0]["composition"]
    r = client.post("/api/posts", json={"composition": comp, "title": title, "caption": caption})
    assert r.status_code == 200
    return r.json()


def test_round_trip_phone_changes_reach_laptop(dev, client):
    a = a_post(client)
    client.post("/api/pair", json={"pin": "x"})  # makes sure a PIN exists on the laptop
    sync_now(dev, client)

    dev.as_phone()
    assert phone.ready()
    st, data = phone_call("GET", "/api/status")
    assert st == 200 and data["away"] is True and data["is_laptop"] is False
    st, data = phone_call("GET", "/api/posts")
    assert [p["id"] for p in data["posts"]] == [a["id"]]
    # private things never reach the phone
    assert "pairing_pin" not in {r["key"] for r in db.query("SELECT key FROM settings")}
    assert db.query("SELECT * FROM sessions") == []
    # work on the phone: edit, new post, own photo
    st, edited = phone_call("PUT", f"/api/posts/{a['id']}", {"caption": "Edited on the phone", "version": a["version"]})
    assert st == 200, edited
    st, new = phone_call("POST", "/api/posts", {"composition": a["composition"], "title": "Made on phone"})
    assert st == 200
    (photo_lib.MY_DIR / "Dubai Marina").mkdir(parents=True)
    (photo_lib.MY_DIR / "Dubai Marina" / "view.jpg").write_bytes(jpeg_bytes((1600, 1200)))
    pend = phone.pending()
    assert pend["posts"] == 2 and pend["files"] == 1

    report = sync_now(dev, client)
    assert report["applied"] == 2 and report["files"] == 1 and report["copies"] == []
    got = {p["id"]: p for p in client.get("/api/posts").json()["posts"]}
    assert got[a["id"]]["caption"] == "Edited on the phone"
    assert got[new["id"]]["title"] == "Made on phone"
    assert (dev.laptop_photos / "Dubai Marina" / "view.jpg").exists()
    dev.as_phone()
    assert phone.pending()["rows"] == 0 and phone.pending()["files"] == 0


def test_both_changed_keeps_both_and_retry_is_safe(dev, client):
    a = a_post(client)
    sync_now(dev, client)
    r = client.put(f"/api/posts/{a['id']}", json={"caption": "Laptop words", "version": a["version"]})
    assert r.status_code == 200
    dev.as_phone()
    st, _ = phone_call("PUT", f"/api/posts/{a['id']}", {"caption": "Phone words", "version": a["version"]})
    assert st == 200
    body = phone.push_body()
    dev.as_laptop()
    for attempt in range(2):  # the second send is what happens if the answer got lost
        r = client.post("/api/sync/push", content=body["body"], headers={"content-type": body["content_type"]})
        assert r.status_code == 200
        assert r.json()["copies"] == ["the post “Laptop post”"]
        assert r.json().get("repeat", False) is (attempt == 1)
    posts = client.get("/api/posts").json()["posts"]
    assert len(posts) == 2
    by_title = {p["title"]: p for p in posts}
    assert by_title["Laptop post"]["caption"] == "Laptop words"
    assert by_title["Laptop post (phone copy)"]["caption"] == "Phone words"


def test_unchanged_rows_and_laptop_edits_are_left_alone(dev, client):
    a = a_post(client)
    b = a_post(client, title="Other")
    sync_now(dev, client)
    client.put(f"/api/posts/{b['id']}", json={"caption": "Newer on laptop", "version": b["version"]})
    dev.as_phone()
    phone_call("PUT", f"/api/posts/{a['id']}", {"caption": "Phone", "version": a["version"]})
    report = sync_now(dev, client)
    assert report["applied"] == 1 and report["copies"] == [] and report["kept_laptop"] == []
    got = {p["id"]: p for p in client.get("/api/posts").json()["posts"]}
    assert got[b["id"]]["caption"] == "Newer on laptop"
    assert got[a["id"]]["caption"] == "Phone"


def test_phone_soft_delete_and_settings(dev, client):
    a = a_post(client)
    sync_now(dev, client)
    dev.as_phone()
    assert phone_call("DELETE", f"/api/posts/{a['id']}")[0] == 200
    assert phone_call("PUT", "/api/settings", {"company_name": "GE Phone Test"})[0] == 200
    # laptop-only settings stay locked on the phone
    assert phone_call("PUT", "/api/settings", {"ai_daily_cap": 40})[0] == 403
    sync_now(dev, client)
    assert client.get("/api/posts").json()["posts"] == []
    assert db.get_settings()["company_name"] == "GE Phone Test"


@pytest.mark.parametrize("then", ["deleted", "deleted and restored", "only edited"])
def test_a_phone_approval_does_not_bring_a_deleted_post_back_ready(dev, client, then):
    """Deleted on the laptop while the phone, away, approved or posted it: the words are kept as a draft, never Ready;
    something really posted stays history."""
    from app import posts
    from app.content.checks import checklist_for

    def body(pid):
        p = posts.get(pid)
        return {"checked": [i["id"] for i in checklist_for(p, db.get_settings())], "version": p["version"], "contacts_token": contacts_seen()}
    a, b = a_post(client)["id"], a_post(client)["id"]
    assert client.post(f"/api/posts/{b}/approve", json=body(b)).status_code == 200
    sync_now(dev, client)
    dev.as_phone()
    assert phone_call("POST", f"/api/posts/{a}/approve", body(a))[0] == 200
    assert phone_call("POST", f"/api/posts/{b}/posted", {})[0] == 200
    dev.as_laptop()
    for i in (a, b):
        if then == "only edited":
            client.put(f"/api/posts/{i}", json={"title": "Changed here", "version": posts.get(i)["version"]})
        else:
            client.delete(f"/api/posts/{i}")
        if then == "deleted and restored":
            client.post(f"/api/posts/{i}/restore")
    sync_now(dev, client)
    copies = {p["status"]: p for p in posts.list_posts() if p["title"].endswith("(phone copy)")}
    if then == "only edited":                # the ordinary rule for two changes is as before
        assert set(copies) == {"ready", "posted"}
        return
    assert set(copies) == {"draft", "posted"}
    draft = copies["draft"]
    assert client.get(f"/api/posts/{draft['id']}/download").status_code == 400
    assert posts.purpose_hold(draft)["code"] == "purpose"          # a new draft of typed words: a person says once what it is for
    assert client.post(f"/api/posts/{draft['id']}/purpose", json={"version": draft["version"], "kind": "general"}).status_code == 200
    assert client.post(f"/api/posts/{draft['id']}/approve", json=body(draft["id"])).status_code == 200


def test_push_refuses_private_settings_and_bad_file_names(dev, client):
    pin = client.get("/api/admin/network").json()["pin"]

    def push(items, files=()):
        payload = json.dumps({"push_id": db.new_id(), "items": items}).encode()
        parts = [("changes", ("changes.json", payload, "application/json"))]
        parts += [("file", (name, b"\xff\xd8\xff" + b"0" * 10, "application/octet-stream")) for name in files]
        return client.post("/api/sync/push", files=parts)

    old = db.one("SELECT * FROM settings WHERE key='pairing_pin'")
    r = push([{"table": "settings", "key": "pairing_pin", "base": {"key": "pairing_pin", "value": old["value"]},
               "phone": {"key": "pairing_pin", "value": '"000000"'}}])
    assert r.status_code == 200 and r.json()["applied"] == 0
    assert client.get("/api/admin/network").json()["pin"] == pin
    for bad in ["../evil.jpg", "assets/../../evil.jpg", "exports/x.png", "/abs/x.jpg", "assets/x.exe",
                "my-photos/../../x.jpg", "assets\\x.jpg"]:
        assert push([], [bad]).status_code == 400, bad
    assert push([{"table": "sessions", "key": "t", "base": None, "phone": {"token": "t"}}]).status_code == 400
    assert not list(config.DATA_DIR.parent.glob("evil.jpg"))


def test_big_photo_folders_come_in_batches(dev, client, monkeypatch):
    a_post(client)
    for i in range(5):
        (dev.laptop_photos / "Team").mkdir(parents=True, exist_ok=True)
        (dev.laptop_photos / "Team" / f"p{i}.jpg").write_bytes(jpeg_bytes((400, 400)))
    size = (dev.laptop_photos / "Team" / "p0.jpg").stat().st_size
    monkeypatch.setattr(sync, "SNAPSHOT_FILE_BUDGET", size * 2)
    rounds = 0
    while True:
        dev.as_phone()
        have = json.loads(phone.have_files())
        dev.as_laptop()
        snap = client.post("/api/sync/snapshot", json={"have": have}).content
        dev.as_phone()
        got = phone.take_snapshot(snap)
        rounds += 1
        if not got["partial"]:
            break
    assert rounds == 3 and len(list(photo_lib.MY_DIR.rglob("*.jpg"))) == 5
    assert phone.pending()["files"] == 0


def test_snapshot_has_no_private_parts(dev, client):
    client.post("/api/pair", json={"pin": "x"})
    db.insert("sessions", {"token": "secret-token", "created_at": db.now_iso(), "label": "phone"})
    db.set_settings({"_feed_cache": {"x": 1}})
    import io
    import sqlite3
    import zipfile
    data = client.post("/api/sync/snapshot", json={}).content
    z = zipfile.ZipFile(io.BytesIO(data))
    p = dev.tmp / "snap.db"
    p.write_bytes(z.read("golden_era.db"))
    c = sqlite3.connect(p)
    assert c.execute("SELECT count(*) FROM sessions").fetchone()[0] == 0
    keys = {r[0] for r in c.execute("SELECT key FROM settings")}
    assert not keys & {"pairing_pin", "_feed_cache"}
    assert all(n in ("golden_era.db", "files.json", "info.json") or n.startswith("files/") for n in z.namelist())


def test_news_dismissed_on_phone_is_kept_when_laptop_also_changed_it(dev, client):
    db.insert("news_items", {"id": "n1", "url": "https://x.example/a", "title": "Dubai Marina news",
                             "retrieved_at": db.now_iso(), "used_count": 0})
    sync_now(dev, client)
    db.update("news_items", "id", "n1", {"used_count": 2, "last_suggested": "2026-12-01T00:00:00+00:00"})
    dev.as_phone()
    assert phone_call("POST", "/api/news/n1/dismiss")[0] == 200
    sync_now(dev, client)
    row = db.one("SELECT * FROM news_items WHERE id='n1'")
    assert row["dismissed"] == 1 and row["used_count"] == 2


def test_phone_mode_is_honest_about_what_needs_the_laptop(dev, client):
    a_post(client)
    sync_now(dev, client)
    dev.as_phone()
    st, s = phone_call("POST", "/api/suggest", {})
    assert st == 200 and s["news"]["state"] == "away" and "laptop is off" in s["news"]["text"]
    assert len(s["ideas"]) == 4
    st, r = phone_call("POST", "/api/ai/background", {"key": "k"})
    assert r["error"]["code"] == "away"
    st, r = phone_call("POST", "/api/news/link", {"url": "https://example.com/x"})
    assert r["needs_manual"] and "laptop is off" in r["message"]
    assert phone_call("GET", "/api/admin/network")[0] == 403
    assert phone_call("POST", "/api/sync/snapshot", {})[0] == 400


# ------------------------------------------------------------------ who is "the laptop"

def _req(ip, host, extra=()):
    headers = [(b"host", host.encode())] + [(k.encode(), v.encode()) for k, v in extra]
    return Request({"type": "http", "client": (ip, 5000), "headers": headers, "method": "GET", "path": "/"})


def test_tailscale_proxy_is_not_the_laptop():
    assert auth.is_local(_req("127.0.0.1", "localhost:8765"))
    assert auth.is_local(_req("127.0.0.1", "127.0.0.1:8765"))
    assert auth.is_local(_req("::1", "[::1]:8765"))
    # through `tailscale serve`: loopback address, but a ts.net host and forwarding headers
    assert not auth.is_local(_req("127.0.0.1", "laptop.tail1234.ts.net"))
    assert not auth.is_local(_req("127.0.0.1", "localhost:8765", [("x-forwarded-for", "100.101.1.2")]))
    assert not auth.is_local(_req("127.0.0.1", "localhost:8765", [("tailscale-user-login", "me@example.com")]))
    # those still count as the private network (PIN needed), as do Tailscale's own addresses
    assert auth.is_private_lan(_req("127.0.0.1", "laptop.tail1234.ts.net"))
    assert auth.is_private_lan(_req("100.101.1.2", "100.64.0.1:8765"))
    assert not auth.is_private_lan(_req("8.8.8.8", "x"))
    assert not auth.allowed(_req("127.0.0.1", "laptop.tail1234.ts.net"))


def test_post_approved_on_phone_gets_its_own_laptop_picture_after_sync(dev, client):
    """What Posts ready tells the phone in away mode: the picture stays on the phone; the laptop
    makes its own copy when the phone connects again, so the post is Ready there too."""
    from app import posts
    from app.content.checks import checklist_for
    a = a_post(client, title="Approved on the phone")
    client.post("/api/pair", json={"pin": "x"})
    sync_now(dev, client)
    dev.as_phone()
    p = posts.get(a["id"])
    st, out = phone_call("POST", f"/api/posts/{a['id']}/approve",
                         {"contacts_token": contacts_seen(), "checked": [i["id"] for i in checklist_for(p, db.get_settings())], "version": p["version"]})
    assert st == 200 and out["status"] == "ready", out
    dev.as_laptop()
    assert client.get(f"/api/posts/{a['id']}").json()["status"] == "draft"     # not on the laptop yet
    sync_now(dev, client)
    got = client.get(f"/api/posts/{a['id']}").json()
    assert got["status"] == "ready" and got["export_state"] == "current", got
    assert got["review"]["export_origin"] == "drawn on the laptop after a phone check"
    assert client.get(f"/api/posts/{a['id']}/download").status_code == 200
