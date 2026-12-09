"""News must be checked BEFORE ideas are made, failures must be reported honestly,
and the app must never invent facts or dates."""
from __future__ import annotations

import re
import threading

import httpx

from app import db, posts
from app.news import adapters as A, drafts, service
from app import suggest
from tests.conftest import rfc822, rss

ENABLED_HOSTS = {"www.thenationalnews.com", "www.khaleejtimes.com", "www.arabianbusiness.com"}


def install(monkeypatch, handler):
    calls = []
    lock = threading.Lock()

    def wrapped(request: httpx.Request):
        with lock:
            calls.append(request)
        return handler(request)

    monkeypatch.setattr(service, "TRANSPORT", httpx.MockTransport(wrapped))
    return calls


def good_feed(request: httpx.Request) -> httpx.Response:
    host = request.url.host
    items = {
        "www.thenationalnews.com": [{"title": "Dubai property transactions rise as off-plan sales grow in Dubai Marina",
                                     "link": "https://www.thenationalnews.com/business/property/2026/12/08/a/",
                                     "date": rfc822(1)}],
        "www.khaleejtimes.com": [{"title": "Dubai Metro Blue Line construction reaches new milestone near Dubai Creek Harbour homes",
                                  "link": "https://www.khaleejtimes.com/business/realty/b", "date": rfc822(0.5)},
                                 {"title": "Football team wins cup", "link": "https://www.khaleejtimes.com/sport/c",
                                  "date": rfc822(0.2)}],
        "www.arabianbusiness.com": [{"title": "Dubai villa prices climb as buyers seek more space in Dubai Hills",
                                     "link": "https://www.arabianbusiness.com/industries/real-estate/d",
                                     "date": rfc822(2)}],
    }[host]
    return httpx.Response(200, content=rss(items), headers={"content-type": "application/rss+xml"})


def test_suggest_checks_news_before_ranking(monkeypatch):
    calls = install(monkeypatch, good_feed)
    order = []
    real_rank = service.rank

    def spy_rank(*a, **k):
        order.append(("rank", len(calls)))
        return real_rank(*a, **k)

    monkeypatch.setattr(service, "rank", spy_rank)
    out = suggest.make_suggestions(db.get_settings(), seed=1)
    assert {c.url.host for c in calls} == ENABLED_HOSTS      # every enabled source was asked
    assert order and order[0][1] == len(ENABLED_HOSTS)        # ...before anything was ranked
    assert out["news"]["state"] == "ok"
    assert len(out["ideas"]) == 4
    news_ideas = [i for i in out["ideas"] if i["kind"] == "news"]
    # 3 recent stories: one news poster plus the weekly "this week in Dubai property" swipe post
    assert len(news_ideas) == 1
    roundup = [i for i in out["ideas"] if i.get("topic_id") == suggest.ROUNDUP_ID]
    assert len(roundup) == 1 and len(roundup[0]["source"]["stories"]) == 3
    for i in news_ideas:
        assert i["source"]["url"].startswith("https://")
        assert i["source"]["published"]                     # real date from the feed
        assert i["source"]["retrieved"]
        assert i["review"]["status"] == "needs_review"
    titles = " ".join(i["title"] for i in out["ideas"])
    assert "Football" not in titles                           # irrelevant story filtered


def test_all_sources_fail_gives_honest_fallback(monkeypatch):
    def failing(request):
        if request.url.host == "www.thenationalnews.com":
            return httpx.Response(404)
        if request.url.host == "www.khaleejtimes.com":
            raise httpx.ReadTimeout("slow", request=request)
        raise httpx.ConnectError("offline", request=request)

    install(monkeypatch, failing)
    out = suggest.make_suggestions(db.get_settings(), seed=2)
    assert out["news"]["state"] == "failed"
    assert out["news"]["text"] == "News unavailable; showing saved ideas."
    assert len(out["ideas"]) == 4
    assert all(i["kind"] != "news" for i in out["ideas"])    # no pretend news
    errs = {k: v.get("error") for k, v in out["news"]["sources"].items()}
    assert errs["thenational_property"] == "HTTP 404"
    assert errs["khaleejtimes"] == "timed out"
    assert "network error" in errs["arabianbusiness"]
    assert db.query("SELECT * FROM news_items") == []


def test_no_relevant_articles_is_reported(monkeypatch):
    install(monkeypatch, lambda r: httpx.Response(200, content=rss([
        {"title": "Weather: cooler weekend ahead", "link": f"https://{r.url.host}/w", "date": rfc822(0.1)}])))
    out = suggest.make_suggestions(db.get_settings(), seed=3)
    assert out["news"]["state"] == "no_articles"
    assert "no suitable recent Dubai property stories" in out["news"]["text"]
    assert all(i["kind"] != "news" for i in out["ideas"])


def test_old_stories_are_not_presented_as_current(monkeypatch):
    install(monkeypatch, lambda r: httpx.Response(200, content=rss([
        {"title": f"Dubai apartment rents rise across Dubai Marina ({r.url.host})", "link": f"https://{r.url.host}/old",
         "date": rfc822(60)}])))
    out = suggest.make_suggestions(db.get_settings(), seed=4)
    assert all(i["kind"] != "news" for i in out["ideas"])
    assert out["older_stories"]                                # shown separately, clearly older


def test_undated_story_needs_a_date_before_approval(monkeypatch):
    def feed(r):
        items = []
        if r.url.host == "www.thenationalnews.com":
            items = [{"title": "Dubai Land Department announces new property registration service for Dubai owners",
                      "link": "https://www.thenationalnews.com/business/property/undated/"}]
        return httpx.Response(200, content=rss(items))

    install(monkeypatch, feed)
    out = suggest.make_suggestions(db.get_settings(), seed=5)
    idea = next(i for i in out["ideas"] if i["kind"] == "news")
    assert idea["source"]["date_known"] is False
    assert idea["review"]["needs_date"] is True
    assert "publication date unknown" in idea["composition"]["text"]["source_line"]

    p = posts.create({"kind": "news", "title": idea["title"], "category": "news", "composition": idea["composition"],
                      "caption": "Our own words about this.", "hashtags": idea["hashtags"],
                      "source": idea["source"], "review": idea["review"]})
    cl = posts.checklist(p["id"])
    assert cl["needs_date"]
    ids = [i["id"] for i in cl["items"]]
    try:
        posts.approve(p["id"], ids)
        raise AssertionError("approved without a date")
    except posts.NotReady as e:
        assert "date" in str(e).lower()
    done = posts.approve(p["id"], ids, confirmed_date="2026-12-01")
    assert done["status"] == "ready"


def test_drafts_do_not_invent_figures():
    item = {"title": "Dubai property market stays busy as buyers return", "publisher": "Test Paper",
            "published_at": "2026-12-08T10:00:00+00:00", "url": "https://example.com/a"}
    d = drafts.news_text(item)
    assert d["figure"] is None
    assert "figure" not in d["text"]
    all_text = " ".join(str(v) for v in d["text"].values())
    title_digits = set(re.findall(r"\d+", item["title"]))
    date_digits = {"8", "2026", "08", "10"}
    assert set(re.findall(r"\d+", all_text)) <= title_digits | date_digits
    cap, _ = drafts.news_caption(item)
    assert "[" in cap                                           # user must add their own sentence


def test_figure_only_with_value_and_period():
    assert drafts.extract_figure("Dubai prices rise 6% this year") is None   # no explicit year/period
    f = drafts.extract_figure("Dubai property sales hit AED 50 billion in Q3 2026")
    assert f and "Q3 2026" in f["period"]


def test_future_dates_are_rejected():
    assert A.parse_date("Mon, 01 Jan 2035 10:00:00 GMT") is None


def test_relevance_filter():
    assert A.relevance("Dubai off-plan property sales jump", "")[0] >= service.RELEVANCE_MIN
    assert A.relevance("Gold price in Dubai today", "")[0] < service.RELEVANCE_MIN
    assert A.relevance("London house prices fall", "")[0] < service.RELEVANCE_MIN


def test_derived_posts_keep_the_source(client, monkeypatch):
    install(monkeypatch, good_feed)
    service.refresh(db.get_settings(), force=True)
    item = service.rank(db.get_settings())[0]
    r = client.post(f"/api/news/{item['id']}/derive")
    assert r.status_code == 200
    made = r.json()["posts"]
    assert len(made) == 4                                    # news post, questions, services, swipe post
    assert any(m["composition"].get("slides") for m in made)
    for p in made:
        full = client.get(f"/api/posts/{p['id']}").json()
        assert full["source"]["url"] == item["url"]


def test_paste_link_blocks_private_addresses(client):
    r = client.post("/api/news/link", json={"url": "http://192.168.1.1/admin"})
    assert r.status_code == 400


def test_paste_link_redirect_to_private_is_blocked(client, monkeypatch):
    monkeypatch.setattr(service, "_is_public_host", lambda h: h == "news.example.com")
    install(monkeypatch, lambda r: httpx.Response(302, headers={"location": "http://192.168.1.1/admin"}))
    r = client.post("/api/news/link", json={"url": "https://news.example.com/story"})
    assert r.status_code == 400


def test_paste_link_reads_headline_and_date(client, monkeypatch):
    monkeypatch.setattr(service, "_is_public_host", lambda h: True)
    html = ('<html><head><meta property="og:title" content="Dubai Land Department launches new Dubai property service">'
            '<meta property="article:published_time" content="2026-12-01T09:00:00+04:00"></head><body></body></html>')
    install(monkeypatch, lambda r: httpx.Response(200, content=html.encode(), headers={"content-type": "text/html"}))
    r = client.post("/api/news/link", json={"url": "https://news.example.com/story"}).json()
    assert r["ok"] and r["item"]["published_at"].startswith("2026-12-01")
    assert r["idea"]["source"]["url"] == "https://news.example.com/story"
