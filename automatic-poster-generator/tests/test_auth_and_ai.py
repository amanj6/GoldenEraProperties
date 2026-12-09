"""Phone access rules and the optional Cloudflare image service (all mocked)."""
from __future__ import annotations

import base64
import io
import threading
import time
import zipfile

import httpx
import pytest
from PIL import Image

from app import db
from app.providers import images, secrets

TOKEN = "test-token-abc123-SHOULD-NEVER-LEAK"


# ------------------------------------------------------------------ access

def test_public_ip_refused(client):
    r = client.get("/api/status", headers={"x-test-remote": "8.8.8.8"})
    assert r.status_code == 403


def test_lan_needs_pin_then_works(client):
    lan = {"x-test-remote": "192.168.1.50"}
    assert client.get("/api/posts", headers=lan).status_code == 401
    assert client.post("/api/pair", json={"pin": "000000"}, headers=lan).status_code in (400, 429)
    pin = client.get("/api/admin/network").json()["pin"]      # laptop can read it
    r = client.post("/api/pair", json={"pin": pin}, headers=lan)
    assert r.status_code == 200
    assert "httponly" in r.headers["set-cookie"].lower()
    assert client.get("/api/posts", headers=lan).status_code == 200
    assert client.get("/api/admin/network", headers=lan).status_code == 403     # admin is laptop-only
    assert client.post("/api/admin/cloudflare", json={}, headers=lan).status_code == 403


def test_pin_guessing_is_limited(client):
    lan = {"x-test-remote": "192.168.1.77"}
    codes = [client.post("/api/pair", json={"pin": f"{i:06d}"}, headers=lan).status_code for i in range(7)]
    assert codes[-1] == 429


def test_new_pin_disconnects_phones(client):
    lan = {"x-test-remote": "192.168.1.51"}
    pin = client.get("/api/admin/network").json()["pin"]
    client.post("/api/pair", json={"pin": pin}, headers=lan)
    client.post("/api/admin/pin/reset")
    assert client.get("/api/posts", headers=lan).status_code == 401


# ------------------------------------------------------------- cloudflare

def png_b64(size=(1024, 1024)) -> str:
    b = io.BytesIO()
    Image.new("RGB", size, (200, 150, 80)).save(b, "JPEG")
    return base64.b64encode(b.getvalue()).decode()


@pytest.fixture
def cf(monkeypatch):
    secrets.save("acct123", TOKEN)
    state = {"calls": [], "handler": lambda r: httpx.Response(200, json={"success": True, "result": {"image": png_b64()}})}

    def h(request):
        state["calls"].append(request)
        return state["handler"](request)

    monkeypatch.setattr(images, "TRANSPORT", httpx.MockTransport(h))
    return state


def gen(count=1, key="k1", cap=None):
    s = db.get_settings()
    if cap is not None:
        s = {**s, "ai_daily_cap": cap}
    return images.generate_backgrounds(s, key=key, category="company", art=None, count=count)


def test_cf_success_and_usable_in_poster(cf):
    res = gen()
    assert res["error"] is None and len(res["assets"]) == 1
    req = cf["calls"][0]
    assert req.url.path.endswith("/accounts/acct123/ai/run/@cf/black-forest-labs/flux-1-schnell")
    assert req.headers["authorization"] == f"Bearer {TOKEN}"
    import json
    body = json.loads(req.content)
    assert body["steps"] <= 8 and "no text" in body["prompt"]
    from app.render import engine
    from app import suggest
    from app.content import library
    comp = suggest.base_comp("skyline", "navy_gold", "skyline_dusk", 1, suggest.topic_text(next(iter(library.TOPICS.values()))))
    comp["background"] = {"kind": "asset", "asset_id": res["assets"][0]["id"]}
    comp["illustrative_tag"] = True
    im, _ = engine.render(comp, db.get_settings())
    assert im.size == (1080, 1350)                                   # square AI image fills 4:5


def test_cf_missing_config_makes_no_call(monkeypatch):
    calls = []
    monkeypatch.setattr(images, "TRANSPORT", httpx.MockTransport(lambda r: calls.append(r) or httpx.Response(200)))
    res = gen()
    assert res["error"]["code"] == "not_configured" and calls == []


@pytest.mark.parametrize("handler,code", [
    (lambda r: httpx.Response(200, json={"success": True, "result": {"image": "not-base64!!" * 20}}), "bad_response"),
    (lambda r: httpx.Response(200, content=b"<html>oops</html>"), "http_error"),
    (lambda r: httpx.Response(200, json={"success": True, "result": {}}), "bad_response"),
    (lambda r: httpx.Response(429, json={"success": False, "errors": [{"code": 3036, "message": "limit"}]}), "quota"),
    (lambda r: httpx.Response(400, json={"success": False, "errors": [{"code": 4006, "message": "daily free allocation of 10,000 neurons used"}]}), "quota"),
    (lambda r: httpx.Response(401, json={"success": False, "errors": [{"code": 10000, "message": "Authentication error"}]}), "auth"),
    (lambda r: (_ for _ in ()).throw(httpx.ReadTimeout("slow", request=r)), "timeout"),
    (lambda r: (_ for _ in ()).throw(httpx.ConnectError("offline", request=r)), "network"),
])
def test_cf_errors_are_reported_without_retry(cf, handler, code):
    cf["handler"] = handler
    res = gen(count=3)
    assert res["error"]["code"] == code
    assert res["assets"] == []
    assert len(cf["calls"]) == 1                                      # no automatic retry
    assert TOKEN not in res["error"]["message"]


def test_cf_daily_cap(cf):
    res = gen(count=4, cap=2)
    assert len(res["assets"]) == 2 and res["error"]["code"] == "cap_reached"
    assert len(cf["calls"]) == 2
    res = gen(count=1, cap=2, key="k2")
    assert res["error"]["code"] == "cap_reached" and len(cf["calls"]) == 2


def test_cf_max_per_action(cf):
    res = gen(count=50)
    assert len(res["assets"]) == db.get_settings()["ai_max_per_action"]


def test_cf_double_click_is_deduplicated(cf):
    started, release = threading.Event(), threading.Event()

    def slow(r):
        started.set()
        release.wait(5)
        return httpx.Response(200, json={"success": True, "result": {"image": png_b64()}})

    cf["handler"] = slow
    results = []
    t = threading.Thread(target=lambda: results.append(gen(key="same")))
    t.start()
    assert started.wait(5)
    second = gen(key="same")
    release.set()
    t.join(5)
    assert second["error"]["code"] == "busy"
    assert len(cf["calls"]) == 1
    assert results[0]["error"] is None


def test_token_never_returned_or_backed_up(client, cf):
    r = client.post("/api/admin/cloudflare", json={"account_id": "acct123", "api_token": TOKEN})
    assert r.status_code == 200 and TOKEN not in r.text
    for url in ("/api/ai/status", "/api/status", "/api/meta", "/api/admin/network"):
        assert TOKEN not in client.get(url).text
    z = zipfile.ZipFile(io.BytesIO(client.get("/api/admin/backup").content))
    for name in z.namelist():
        assert TOKEN.encode() not in z.read(name)
    client.delete("/api/admin/cloudflare")
    assert secrets.load() is None
