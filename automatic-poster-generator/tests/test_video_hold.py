"""R1/R2 correction B2: a video belongs to one approved export. It is served only while that
export is current (or, for a posted post, while the link to the posted files can be verified),
never redrawn for history, and an old video never comes back after a new approval.
Video drawing is replaced by a tiny fake writer: these tests are about which file is served."""
from __future__ import annotations

import pytest

from app import config, db, posts
from app.render import video
from tests.helpers import carousel_comp, comp_for, contacts_seen


@pytest.fixture(autouse=True)
def fake_video(monkeypatch):
    made = []

    def fake(comp, settings, out):
        out.parent.mkdir(parents=True, exist_ok=True)
        data = f"FAKE-MP4 {len(made)} {settings.get('phone')}".encode()
        out.write_bytes(data)
        made.append(out)
        return out
    monkeypatch.setattr(video, "make_video", fake)
    return made


def make(client, comp=None) -> dict:
    r = client.post("/api/posts", json={"kind": "create", "title": "Vid", "composition": comp or carousel_comp(3),
                                        "caption": "Words."})
    assert r.status_code == 200, r.text
    return r.json()


def approve(client, pid) -> dict:
    items = [i["id"] for i in client.get(f"/api/posts/{pid}/checklist").json()["items"]]
    r = client.post(f"/api/posts/{pid}/approve", json={"contacts_token": contacts_seen(), "checked": items, "version": client.get(f"/api/posts/{pid}").json()["version"]})
    assert r.status_code == 200, r.text
    return r.json()


def get_video(client, pid):
    return client.get(f"/api/posts/{pid}/video?download=true")


def test_current_video_is_served(client):
    p = approve(client, make(client)["id"])
    assert client.post(f"/api/posts/{p['id']}/video").status_code == 200
    r = get_video(client, p["id"])
    assert r.status_code == 200 and r.content.startswith(b"FAKE-MP4")
    assert client.get(f"/api/posts/{p['id']}").json()["has_video"] is True


def test_legacy_ready_post_video_is_held_and_cannot_be_made(client):
    p = approve(client, make(client)["id"])
    client.post(f"/api/posts/{p['id']}/video")
    review = {k: v for k, v in posts.get(p["id"])["review"].items() if k not in ("render_version", "export_files")}
    db.update("posts", "id", p["id"], {"review": review})                 # approved before the footer
    assert get_video(client, p["id"]).status_code == 400
    assert client.post(f"/api/posts/{p['id']}/video").status_code == 400
    assert client.get(f"/api/posts/{p['id']}").json()["has_video"] is False


def test_an_old_video_file_without_a_record_is_never_served(client):
    p = approve(client, make(client)["id"])
    old = config.data_path("exports", f"video_{p['id']}.mp4")             # name used before this change
    old.write_bytes(b"OLD VIDEO")
    assert get_video(client, p["id"]).status_code in (400, 404)
    assert old.read_bytes() == b"OLD VIDEO"                                # kept, not deleted


def test_reapproval_does_not_expose_the_previous_video(client):
    p = approve(client, make(client)["id"])
    client.post(f"/api/posts/{p['id']}/video")
    first = get_video(client, p["id"]).content
    client.put("/api/settings", json={"phone": "+971 4 000 0000"})
    again = approve(client, p["id"])                                       # a new approval with the new footer
    assert again["export_file"] != p["export_file"]
    assert get_video(client, p["id"]).status_code in (400, 404)            # the old link gives nothing
    assert client.get(f"/api/posts/{p['id']}").json()["has_video"] is False
    client.post(f"/api/posts/{p['id']}/video")
    second = get_video(client, p["id"]).content
    assert second != first and b"+971 4 000 0000" in second


def test_video_is_not_made_when_settings_changed_after_the_check(client):
    p = approve(client, make(client)["id"])
    client.put("/api/settings", json={"phone": "+971 4 111 1111"})       # the footer would differ from the check
    r = client.post(f"/api/posts/{p['id']}/video")
    assert r.status_code == 400 and "changed" in r.json()["detail"].lower()


def test_unrelated_settings_do_not_block_the_video(client):
    p = approve(client, make(client)["id"])
    client.put("/api/settings", json={"audience_notes": "families", "news_fresh_days": 9})
    db.set_settings({"_feed_cache": {"x": 1}, "last_seen": "now"})
    assert client.post(f"/api/posts/{p['id']}/video").status_code == 200


@pytest.mark.parametrize("damage", ["missing", "incomplete", "changed", "deleted_export"])
def test_damaged_export_holds_the_video(client, damage):
    p = approve(client, make(client)["id"])
    client.post(f"/api/posts/{p['id']}/video")
    folder = config.DATA_DIR / p["export_file"]
    slides = sorted(folder.iterdir())
    if damage == "missing":
        for f in slides:
            f.unlink()
        folder.rmdir()
    elif damage == "incomplete":
        slides[1].unlink()
    elif damage == "changed":
        slides[0].write_bytes(slides[0].read_bytes() + b"x")
    else:
        db.update("posts", "id", p["id"], {"export_file": None})
    assert get_video(client, p["id"]).status_code in (400, 404)
    assert client.post(f"/api/posts/{p['id']}/video").status_code == 400


def test_posted_video_is_served_when_its_link_is_verified_and_never_redrawn(client, fake_video):
    p = approve(client, make(client)["id"])
    client.post(f"/api/posts/{p['id']}/video")
    before = get_video(client, p["id"]).content
    assert client.post(f"/api/posts/{p['id']}/posted", json={"date": "2026-12-01"}).status_code == 200
    client.put("/api/settings", json={"phone": "+971 4 222 2222"})
    n = len(fake_video)
    assert get_video(client, p["id"]).content == before                    # byte for byte
    assert client.post(f"/api/posts/{p['id']}/video").status_code == 400  # history is not redrawn
    assert len(fake_video) == n


def test_posted_video_with_a_changed_file_is_held(client):
    p = approve(client, make(client)["id"])
    client.post(f"/api/posts/{p['id']}/video")
    client.post(f"/api/posts/{p['id']}/posted", json={"date": "2026-12-01"})
    path = config.DATA_DIR / "exports" / posts.get(p["id"])["review"]["video"]["name"]
    path.write_bytes(b"something else")
    assert get_video(client, p["id"]).status_code == 400


def test_save_to_downloads_copies_only_the_current_video(client, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    p = approve(client, make(client)["id"])
    config.data_path("exports", f"video_{p['id']}.mp4").write_bytes(b"OLD VIDEO")
    folder = posts.save_to_downloads(p["id"])
    assert not list(folder.glob("*.mp4"))
    client.post(f"/api/posts/{p['id']}/video")
    folder = posts.save_to_downloads(p["id"])
    mp4 = list(folder.glob("*.mp4"))
    assert len(mp4) == 1 and mp4[0].read_bytes().startswith(b"FAKE-MP4")


def test_every_route_holds_a_legacy_ready_post(client, tmp_path, monkeypatch):
    """Parity: the same hold on the poster, ZIP, slide, video, Save to Downloads and Mark as posted."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    p = approve(client, make(client)["id"])
    client.post(f"/api/posts/{p['id']}/video")
    review = {k: v for k, v in posts.get(p["id"])["review"].items() if k not in ("render_version", "export_files")}
    db.update("posts", "id", p["id"], {"review": review})
    pid = p["id"]
    assert client.get(f"/api/posts/{pid}/download").status_code == 400
    assert client.get(f"/api/posts/{pid}/slides/1").status_code == 400
    assert get_video(client, pid).status_code == 400
    assert client.post(f"/api/posts/{pid}/save-to-downloads").status_code == 400
    assert client.post(f"/api/posts/{pid}/posted", json={"date": "2026-12-01"}).status_code == 400
    assert not (tmp_path / "home" / "Downloads").exists()


def test_single_poster_video_follows_the_same_rules(client):
    p = approve(client, make(client, comp_for("editorial"))["id"])
    assert client.post(f"/api/posts/{p['id']}/video").status_code == 200
    (config.DATA_DIR / p["export_file"]).write_bytes(b"not the checked picture")
    assert get_video(client, p["id"]).status_code == 400
