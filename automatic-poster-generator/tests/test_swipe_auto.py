"""Swipe posts made automatically: from the topic library and from the week's news."""
from __future__ import annotations

import pytest

from app import db, suggest
from app.content.carousels import TOPIC_CAROUSELS
from app.content.library import TOPICS
from app.render import engine, palettes
from tests.test_news import good_feed, install

BAD = {"truncated", "small_text", "missing_background"}


def test_topic_library_gives_more_swipe_posts():
    assert len(TOPIC_CAROUSELS) >= 15
    for c in TOPIC_CAROUSELS.values():
        t = TOPICS[c["id"].removeprefix("car-topic-")]
        heads = [s["text"].get("headline") for s in c["slides"][1:-1]]
        assert heads == [p for p in t["points"] if p][:5]          # the reviewed wording, one point per slide
        assert c["slides"][0]["layout"] == "cover" and c["slides"][-1]["layout"] == "end"


@pytest.mark.parametrize("cid", list(TOPIC_CAROUSELS)[::3])
def test_topic_swipe_posts_render_cleanly(client, cid):
    p = client.post(f"/api/carousels/{cid}/post").json()
    images, info = engine.render_all(p["composition"], db.get_settings())
    assert len(images) == len(TOPIC_CAROUSELS[cid]["slides"])
    assert not [w for w in info["warnings"] if w["code"] in BAD], info["warnings"]


def test_weekly_news_swipe_post(monkeypatch, client):
    install(monkeypatch, good_feed)
    out = suggest.make_suggestions(db.get_settings(), seed=3)
    r = [i for i in out["ideas"] if i.get("topic_id") == suggest.ROUNDUP_ID][0]
    slides = r["composition"]["slides"]
    stories = r["source"]["stories"]
    assert len(slides) == len(stories) + 2
    for s, st in zip(slides[1:-1], stories):           # every slide is a real story with its publisher
        assert st["publisher"] in s["text"]["kicker"] and st["url"].startswith("https://")
        assert s["text"]["headline"][:40] == st["title"][:40]
    for st in stories:
        assert st["url"] in r["caption"]
    assert "[" in r["caption"]                         # asks for the user's own sentence before posting
    assert r["composition"]["palette"] in palettes.SIGNATURE
    images, info = engine.render_all(r["composition"], db.get_settings())
    assert not [w for w in info["warnings"] if w["code"] in BAD], info["warnings"]
    # once made, it is not suggested again for 6 days
    client.post("/api/posts", json={"kind": "create", "title": r["title"], "category": r["category"],
                                    "topic_id": r["topic_id"], "composition": r["composition"],
                                    "caption": r["caption"], "hashtags": r["hashtags"], "source": r["source"]})
    again = suggest.make_suggestions(db.get_settings(), seed=4)
    assert not [i for i in again["ideas"] if i.get("topic_id") == suggest.ROUNDUP_ID]
    assert len([i for i in again["ideas"] if i["kind"] == "news"]) == 2


def test_weekly_news_button_needs_three_stories(client):
    r = client.post("/api/carousels/news-week/post")      # no network in tests: no stories
    assert r.status_code == 400 and "at least 3" in r.json()["detail"]


def test_dark_green_is_gone():
    assert "emerald_gold" not in palettes.PALETTES
    assert "emerald_gold" not in palettes.SIGNATURE
