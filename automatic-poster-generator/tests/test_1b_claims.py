"""Milestone 1B, change 2: absolute no-risk promises are always blocked; specific claims are compared by
a person with real supporting material, and a tick alone never replaces missing material."""
from __future__ import annotations

import pytest

from app import db, posts, suggest, today
from app.content import carousels, claims, library
from app.content.checks import checklist_for
from tests.helpers import approve_shown, carousel_comp, check_deal, comp_for, contacts_seen, flyer, opened, six_ideas

SRC = {"publisher": "Example News", "url": "https://example.test/report", "published": "2026-04-09"}


def words(caption, **extra):
    return {"caption": caption, "composition": {}} | extra


def make(client, caption="A plain guide for buyers.", comp=None, **extra):
    return client.post("/api/posts", json={"title": "Guide", "category": "education", "caption": caption,
                                           "composition": comp or comp_for("editorial")} | extra).json()


def approve(client, pid, without=()):
    p = posts.get(pid)
    ids = [i["id"] for i in checklist_for(p, db.get_settings()) if i["id"] not in without]
    return client.post(f"/api/posts/{pid}/approve", json={"contacts_token": contacts_seen(), "checked": ids, "version": p["version"]})


def deal(client, caption, seed=1):
    a = client.post("/api/developer/upload", files={"file": ("f.jpg", flyer(1080, seed), "image/jpeg")}).json()["asset"]
    p = client.post("/api/developer/create", json={"source_asset": a["id"], "project_name": "Demo Tower"}).json()
    return client.put(f"/api/posts/{p['id']}", json={"caption": caption, "version": p["version"]}).json()


# ------------------------------------------------------------------ wording

@pytest.mark.parametrize("text", [
    "Enjoy risk-free returns", "Zero risk.", "A no-risk investment", "Invest without any risk", "You cannot lose with this one",
    "Not only profitable but risk-free", "Avoid the stress: risk-free returns", "Prices are guaranteed to rise",
    "Never miss risk-free returns", "If someone wants risk-free returns, call us"])
def test_absolute_promises_are_found(text):
    assert claims.find(words(text))["promises"], text


@pytest.mark.parametrize("text", [
    "No investment is risk-free.", "There is no such thing as a risk-free investment", "Property is not without risk",
    "Beware of anyone promising risk-free income", "No risk in asking us a question", "Returns are not guaranteed",
    "Nobody can guarantee rental income", "We never guarantee returns", "Past performance does not guarantee future returns",
    "Satisfaction guaranteed", "Fixed price, no hidden fees", "Work out the net return after costs",
    "Gross yield = yearly rent ÷ price", "AED 1.95 million, 2 beds", "Ask about current offer terms and the payment plan"])
def test_careful_and_ordinary_writing_is_left_alone(text):
    assert claims.find(words(text)) == {"promises": [], "compare": []}, text


@pytest.mark.parametrize("text,kind", [
    ("Gross yields of up to 8%", "yield"), ("Rents rose 12% in Q1 2026", "figure"), ("AED 252 billion of transactions", "figure"),
    ("270,328 real estate transactions", "figure"), ("20% off until 31 December", "promotion"),
    ("Guaranteed 8% returns for 3 years", "guarantee"), ("Don’t miss guaranteed returns", "guarantee"),
    ("No fees, guaranteed rental income", "guarantee")])
def test_specific_claims_are_found(text, kind):
    assert [c["kind"] for c in claims.find(words(text))["compare"]] == [kind]


def test_built_in_ideas_never_need_missing_material():
    """The library must not produce posts that hold for ever: every dated figure in it has its source."""
    topics = library.TOPICS.values() if isinstance(library.TOPICS, dict) else library.TOPICS
    for t in topics:
        p = {"caption": t["caption"], "composition": {"layout": "insight", "text": suggest.topic_text(t)}, "source": t.get("source")}
        found = claims.find(p)
        assert not found["promises"], t["id"]
        assert not found["compare"] or posts.support(p), t["id"]
    for c in carousels.CAROUSELS.values():
        found = claims.find({"caption": c["caption"], "composition": {"slides": c["slides"]}})
        assert not found["promises"] and not found["compare"], c["id"]


def test_claims_say_where_they_are_and_keep_the_sources_limits():
    comp = carousel_comp(3)
    comp["slides"][1]["text"] = {"headline": "8% yields now"}
    src = SRC | {"figures": claims.figures("Yields of up to 8% in Q1 2026"), "period": "Q1 2026"}
    found = claims.find({"caption": "Rents rose 5%.", "composition": comp, "source": src})["compare"]
    assert [c["where"] for c in found] == ["Caption", "Slide 2"]
    assert "not in the short news summary" in found[0]["notes"][0]
    assert "up to 8%" in found[1]["notes"][0] and "Q1 2026" in found[1]["notes"][1]
    careful = claims.find({"caption": "Yields of up to 8% in Q1 2026.", "composition": {}, "source": src})["compare"]
    assert careful[0]["notes"] == []


# ------------------------------------------------------------------ approval

@pytest.mark.parametrize("place", ["caption", "poster", "slide", "hashtags", "deal"])
def test_no_risk_promise_is_blocked_on_every_kind_of_post(client, place):
    bad = "A risk-free investment"
    if place == "deal":
        p = deal(client, bad)
        assert check_deal(client, p["id"]).status_code == 400
    elif place == "slide":
        comp = carousel_comp(3)
        comp["slides"][1]["text"]["body"] = bad
        p = make(client, comp=comp, source=SRC)
    elif place == "poster":
        comp = comp_for("editorial")
        comp["text"]["body"] = bad
        p = make(client, comp=comp, source=SRC)
    else:
        p = make(client, **({"caption": bad} if place == "caption" else {"hashtags": "#RiskFree"}), source=SRC)
    r = approve(client, p["id"])
    assert r.status_code == 400 and "no-risk" in r.json()["detail"], r.text
    out = client.get(f"/api/posts/{p['id']}").json()
    assert out["hold"]["action"] == "Fix the wording" and out["status"] == "draft"


def test_a_claim_without_material_cannot_be_ticked_through(client):
    p = make(client, "Average rents rose 12% last year.")
    assert p["hold"]["action"] == "Add source"
    r = approve(client, p["id"])
    assert r.status_code == 400 and "source" in r.json()["detail"]
    assert check_deal(client, p["id"]).status_code == 400
    for bad in ({}, {"url": ""}, {"url": "a friend told me"}, {"url": "javascript:alert(1)"}, {"publisher": "Example News"}):
        q = posts.get(p["id"])
        assert client.put(f"/api/posts/{p['id']}", json={"source": bad, "version": q["version"]}).json()["hold"], bad
    q = posts.get(p["id"])
    out = client.put(f"/api/posts/{p['id']}", json={"source": SRC, "version": q["version"]}).json()
    assert not out["hold"] and out["support"]["url"] == SRC["url"]
    assert approve(client, p["id"], without={"source"}).status_code == 400          # the comparison is still a person's
    tick = next(i for i in checklist_for(posts.get(p["id"]), db.get_settings()) if i["id"] == "source")
    assert "rents rose 12%" in tick["text"]
    assert approve(client, p["id"]).status_code == 200
    assert client.get(f"/api/posts/{p['id']}/download").status_code == 200


def test_documented_developer_guarantee_is_compared_with_the_original(client):
    p = deal(client, "Demo Tower: the developer offers guaranteed 8% returns for 3 years.")
    tick = next(i for i in checklist_for(posts.get(p["id"]), db.get_settings()) if i["id"] == "project_details")
    assert "guaranteed 8% returns for 3 years" in tick["text"]
    full = client.get(f"/api/posts/{p['id']}").json()
    assert full["support"]["kind"] == "original" and full["claims"]["compare"][0]["where"] == "Caption"
    assert check_deal(client, p["id"]).status_code == 200 and approve(client, p["id"]).status_code == 200


def test_guarantee_needs_the_original_file_to_still_exist(client):
    from app import config
    p = deal(client, "Guaranteed 8% returns for 3 years.")
    a = db.one("SELECT * FROM assets WHERE id=?", (p["source"]["asset_id"],))
    for k in ("filename", "original_filename"):
        if a.get(k):
            (config.DATA_DIR / a[k]).unlink(missing_ok=True)
    assert client.get(f"/api/posts/{p['id']}").json()["support"] is None
    assert check_deal(client, p["id"], settle=False).status_code == 400
    assert client.post(f"/api/deals/{p['id']}/names", json={"version": posts.get(p["id"])["version"], "project": "Demo Tower", "developer": "X Homes"}).status_code == 400


def test_ordinary_ready_claim_from_an_earlier_version_needs_a_check(client):
    plain = make(client)
    claim = make(client, "Average rents rose 12% last year.", source=SRC)
    for p in (plain, claim):
        assert approve(client, p["id"]).status_code == 200
    for p in (plain, claim):                                # approved before this rule existed
        r = dict(posts.get(p["id"])["review"])
        r.pop("claims_cfp", None)
        db.update("posts", "id", p["id"], {"review": r})
    before = posts.get(claim["id"])
    assert client.get(f"/api/posts/{plain['id']}/download").status_code == 200          # unaffected posts stay available
    page = client.get(f"/api/posts/{claim['id']}").json()
    assert page["hold"]["action"] == "Check the figures" and page["status"] == "ready"
    assert client.get(f"/api/posts/{claim['id']}/download").status_code == 400
    assert client.get(f"/api/posts/{claim['id']}/caption?token={page['release_token']}").status_code == 400
    assert client.post(f"/api/posts/{claim['id']}/posted", json={}).status_code == 400
    assert posts.get(claim["id"]) == before                                             # nothing rewritten or redrawn
    today.prepare(make_ideas=six_ideas)
    assert check_deal(client, claim["id"]).status_code == 200
    client.post(f"/api/today/add/{claim['id']}")
    it = next(i for i in client.get("/api/today").json()["batch"]["items"] if i["post_id"] == claim["id"])
    info = client.post(f"/api/today/items/{it['id']}/open").json()
    assert info["specific"] == []                                                       # not asked twice
    client.post(f"/api/today/items/{it['id']}/decide", json={"decision": "keep", "review_token": opened(client, it['id'])})
    assert approve_shown(client).json()["batch"]["result"]["approved"] == [it["id"]]
    assert client.get(f"/api/posts/{claim['id']}/download").status_code == 200


def test_posted_claims_stay_as_history(client):
    p = make(client, "Average rents rose 12% last year.", source=SRC)
    approve(client, p["id"])
    client.post(f"/api/posts/{p['id']}/posted", json={})
    r = dict(posts.get(p["id"])["review"])
    r.pop("claims_cfp", None)
    db.update("posts", "id", p["id"], {"review": r})
    assert client.get(f"/api/posts/{p['id']}/download").status_code == 200


def test_today_shows_the_claim_beside_its_source(client):
    ideas = six_ideas()
    ideas["ideas"][0]["caption"] = "Rents rose 12% in Q1 2026."
    ideas["ideas"][1]["caption"] = "Average yields are 9%."                 # nothing to compare it with
    today.prepare(make_ideas=lambda: ideas)
    items = client.get("/api/today").json()["batch"]["items"]
    assert [bool(i["incomplete"]) for i in items] == [False, True, False, False, False]
    assert items[1]["incomplete"]["action"] == "Add source"
    info = client.post(f"/api/today/items/{items[0]['id']}/open").json()
    assert info["claims"][0]["text"] == "Rents rose 12% in Q1 2026" and info["post"]["source"]["url"]
    assert [c["id"] for c in info["specific"]] == ["source"]
    client.post(f"/api/today/items/{items[0]['id']}/decide", json={"decision": "keep", "review_token": opened(client, items[0]['id'])})
    assert not client.get("/api/today").json()["batch"]["items"][0]["eligible"]          # no tick, no approval


def test_news_ideas_remember_the_figures_of_their_source():
    import random
    item = {"id": "n", "title": "Dubai rents up to 12% higher in Q1 2026", "summary": "Yields average gross 7%.", "url": SRC["url"],
            "publisher": "Example News", "published_at": "2026-04-09", "retrieved_at": "2026-04-10"}
    idea = suggest.news_idea(item, suggest._Picker(random.Random(1)), random.Random(1))
    assert idea["source"]["figures"] == ["up to 12%", "gross 7%"]
