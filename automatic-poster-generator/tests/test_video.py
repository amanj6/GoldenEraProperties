"""Short vertical video for Reels."""
from __future__ import annotations

import pytest

from app import posts
from tests.helpers import contacts_seen

imageio_ffmpeg = pytest.importorskip("imageio_ffmpeg")


def _approve(client, pid):
    items = [i["id"] for i in client.get(f"/api/posts/{pid}/checklist").json()["items"]]
    assert client.post(f"/api/posts/{pid}/approve", json={"contacts_token": contacts_seen(), "checked": items, "version": client.get(f"/api/posts/{pid}").json()["version"]}).status_code == 200


def test_video_needs_check_then_is_1080x1920(client):
    p = client.post("/api/carousels/car-area-marina/post").json()
    assert client.post(f"/api/posts/{p['id']}/video").status_code == 400          # check first
    _approve(client, p["id"])
    r = client.post(f"/api/posts/{p['id']}/video")
    assert r.status_code == 200, r.text
    path = posts.video_path(p["id"])
    frames = imageio_ffmpeg.read_frames(str(path))
    meta = next(frames)
    n = sum(1 for _ in frames)
    slides = len(p["composition"]["slides"])
    assert tuple(meta["size"]) == (1080, 1920) and meta["fps"] == 24
    assert abs(n / 24 - slides * 3.6) < 0.5
    assert client.get(f"/api/posts/{p['id']}").json()["has_video"] is True
    v = client.get(f"/api/posts/{p['id']}/video?download=true")
    assert v.status_code == 200 and v.headers["content-type"] == "video/mp4" and "attachment" in v.headers["content-disposition"]
    # changing the design removes the old video
    full = client.get(f"/api/posts/{p['id']}").json()
    comp = full["composition"]
    comp["palette"] = "charcoal_gold"
    client.put(f"/api/posts/{p['id']}", json={"composition": comp, "version": full["version"]})
    assert not path.exists()
