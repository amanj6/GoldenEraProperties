"""Milestone 1B, corrections after the independent review: a Keep belongs to what was opened, developer
material is recognised whatever the post calls itself, claims split over a poster's fields are read
together, and an old flyer cannot lose its expiry history through a copy."""
from __future__ import annotations

import copy
from datetime import timedelta, timezone

import pytest

from app import db, posts, today
from app.content import claims
from app.content.checks import checklist_for
from tests.helpers import approve_shown, carousel_comp, check_deal, comp_for, contacts_seen
from tests.test_1b_expiry import DAY, approve, at, clock, deal, ends, releases, upload   # noqa: F401  (clock is a fixture)

SOURCE = {"publisher": "Example News", "url": "https://example.test/report"}
DEV = {"old_contact", "project_details", "current_offer", "broker_lines", "permission", "permit"}


def make(client, comp, caption="Ask us for a clear explanation.", **kw):
    return client.post("/api/posts", json={"title": "Post", "category": "education", "caption": caption, "composition": comp} | kw).json()["id"]


def put(client, pid, **change):
    r = client.put(f"/api/posts/{pid}", json=change | {"version": posts.get(pid)["version"]})
    assert r.status_code == 200, r.text


# ------------------------------------------------------------------ 1. Keep belongs to what was opened

def carousel(client):
    pid = make(client, carousel_comp(3), "A 4% gross yield, says the report.", source=SOURCE)
    return pid, client.post(f"/api/today/add/{pid}").json()["item_id"]


def open_(client, item):
    return client.post(f"/api/today/items/{item}/open").json()


def keep(client, item, info, **kw):
    body = {"decision": "keep", "seen_all": True, "confirmed": [c["id"] for c in info["specific"]],
            "review_token": info.get("review_token")} | kw
    return client.post(f"/api/today/items/{item}/decide", json=body)


def row(client, item):
    return next(i for i in client.get("/api/today").json()["batch"]["items"] if i["id"] == item)


def other_slide(pid):
    comp = copy.deepcopy(posts.get(pid)["composition"])
    comp["slides"][1]["text"]["headline"] = "A different second slide"
    return comp


CHANGES = {
    "caption": lambda pid: {"caption": "A 9% gross yield, says the report."},
    "source": lambda pid: {"source": SOURCE | {"url": "https://example.test/other"}},
    "slide": lambda pid: {"composition": other_slide(pid)},
    "hashtags": lambda pid: {"hashtags": "#Different"},
    "all": lambda pid: {"caption": "A 9% gross yield, says the report.", "source": SOURCE | {"url": "https://example.test/other"},
                        "composition": other_slide(pid)},
}


@pytest.mark.parametrize("what", CHANGES)
def test_keep_from_a_screen_opened_before_a_change_is_refused(client, what):
    pid, item = carousel(client)
    old = open_(client, item)
    put(client, pid, **CHANGES[what](pid))
    r = keep(client, item, old)
    assert r.status_code == 409 and "changed" in r.json()["detail"]
    v = row(client, item)
    assert v["decision"] is None and not v["seen_all"] and v["confirmed"] == []
    approve_shown(client)
    assert posts.get(pid)["status"] == "draft"
    # looking again works, with every slide and the source checked again
    new = open_(client, item)
    assert keep(client, item, new, seen_all=False).status_code == 400
    assert keep(client, item, new).status_code == 200
    approve_shown(client)
    assert posts.get(pid)["status"] == "ready"


@pytest.mark.parametrize("token", [None, "", "made-up", 7])
def test_keep_without_the_identity_of_what_was_opened_is_refused(client, token):
    pid, item = carousel(client)
    info = open_(client, item)
    assert keep(client, item, info, review_token=token).status_code == 409
    assert row(client, item)["decision"] is None


def test_contacts_changed_after_opening_need_a_new_look(client):
    pid, item = carousel(client)
    old = open_(client, item)
    client.put("/api/settings", json={"phone": "+971 4 000 0000"})
    assert keep(client, item, old).status_code == 409
    assert keep(client, item, open_(client, item)).status_code == 200


@pytest.mark.parametrize("what", ["caption", "source", "all"])
def test_a_change_after_keep_does_not_reuse_the_old_source_tick(client, what):
    pid, item = carousel(client)
    assert keep(client, item, open_(client, item)).status_code == 200
    page = client.get("/api/today").json()
    put(client, pid, **CHANGES[what](pid))
    approve_shown(client, page)
    assert posts.get(pid)["status"] == "draft"
    new = open_(client, item)
    assert new["item"]["confirmed"] == []                         # the box is not ticked in advance
    assert keep(client, item, new, confirmed=None).status_code == 200
    v = row(client, item)
    assert v["confirmed"] == [] and not v["eligible"]             # nor taken from last time
    approve_shown(client)
    assert posts.get(pid)["status"] == "draft"


def test_harmless_changes_undo_and_a_second_press_keep_the_same_screen_valid(client):
    pid, item = carousel(client)
    info = open_(client, item)
    put(client, pid, planned_date="2026-12-30")
    put(client, pid, source=SOURCE | {"retrieved": "2026-12-22T08:00:00+04:00"})
    assert keep(client, item, info).status_code == 200
    assert keep(client, item, info).status_code == 200
    client.post(f"/api/today/items/{item}/decide", json={"decision": None})
    back = open_(client, item)["item"]
    assert back["confirmed"] == ["source"] and back["seen_all"]   # the same post: nothing to repeat
    assert keep(client, item, info).status_code == 200
    approve_shown(client)
    assert posts.get(pid)["status"] == "ready"


# ------------------------------------------------------------------ 2. one developer classification

def flyer_part(client, asset=None):
    return {"layout": "developer", "source_asset": asset or upload(client), "format": "portrait", "patches": [], "cut_bottom": None,
            "palette": "navy_gold", "logo_mode": "bar", "padding_style": "blur", "show_footer": True, "contact": {}, "qr": {},
            "logo": {"x": 0.04, "y": 0.02, "w": 0.12}}


def in_slide(client):
    comp = carousel_comp(3)
    comp["slides"][1] = flyer_part(client)
    return comp


def in_background(client):
    return comp_for("lifestyle", background={"kind": "asset", "asset_id": upload(client)})


@pytest.mark.parametrize("comp", [flyer_part, in_slide, in_background])
def test_developer_material_saved_as_an_ordinary_post_gets_the_developer_checks(client, comp):
    pid = make(client, comp(client))
    generic = [i["id"] for i in checklist_for({"composition": comp_for("editorial")}, db.get_settings())] + ["all_slides"]
    ids = {i["id"] for i in checklist_for(posts.get(pid), db.get_settings())}
    assert DEV <= ids and "permit_needed" not in ids
    r = check_deal(client, pid, checked=generic, **ends())
    assert r.status_code == 400 and "tick every check" in r.json()["detail"]
    assert client.post(f"/api/posts/{pid}/approve", json={"contacts_token": contacts_seen(), "checked": generic, "version": posts.get(pid)["version"]}).status_code == 400
    assert pid in [d["id"] for d in client.get("/api/developer/deals").json()["held"]]
    assert client.get(f"/api/posts/{pid}").json()["support"]["kind"] == "original"
    # the real checks still finish a plain flyer; a swipe post or another layout cannot show our permit, so it stays held
    if comp is not flyer_part:
        assert check_deal(client, pid, **ends()).status_code == 400 or approve(client, pid).status_code == 400
        assert posts.get(pid)["status"] == "draft" and client.get(f"/api/posts/{pid}").json()["hold"]
        return
    assert check_deal(client, pid, **ends()).status_code == 200
    r = approve(client, pid)
    assert r.status_code == 200, r.text
    assert releases(client, pid, r.json()["release_token"]) == {"download": 200, "caption": 200, "save": 200}


def test_a_post_cleared_earlier_with_only_generic_checks_is_held_again(client):
    pid = make(client, flyer_part(client))
    assert check_deal(client, pid, **ends()).status_code == 200
    token = approve(client, pid).json()["release_token"]
    r = posts.get(pid)["review"]                                 # as the earlier version stored it
    db.update("posts", "id", pid, {"review": r | {"family_checked": ["contacts", "images", "logo", "permit_needed", "spelling"]}})
    assert set(releases(client, pid, token).values()) == {400}
    db.update("posts", "id", pid, {"status": "posted"})          # history stays as it was
    assert not client.get(f"/api/posts/{pid}").json()["hold"] and client.get(f"/api/posts/{pid}/download").status_code == 200


def test_a_teaser_made_from_a_deal_stays_an_offer_when_its_category_changes(client):
    parent = deal(client)
    kids = client.post(f"/api/posts/{parent}/derive", json={"project_name": "Demo Tower"}).json()["posts"]
    assert len(kids) == 1                                       # a teaser is no longer made; this is one from before
    teaser = make(client, comp_for("skyline"), "Demo Tower. Ask us.", category="developer", source={"from_post": parent})
    teaser, lesson = {"id": teaser}, kids[0]
    db.update("posts", "id", teaser["id"], {"category": "education"})
    assert DEV <= {i["id"] for i in checklist_for(posts.get(teaser["id"]), db.get_settings())}
    assert client.get(f"/api/posts/{teaser['id']}").json()["hold"]["parent"] == posts.PARENT_PERMIT
    # the general lesson, and any ordinary post, are left alone
    assert not DEV & {i["id"] for i in checklist_for(posts.get(lesson["id"]), db.get_settings())}
    plain = make(client, comp_for("editorial", text={"headline": "How developers price a launch"}))
    assert not DEV & {i["id"] for i in checklist_for(posts.get(plain), db.get_settings())}
    assert approve(client, plain).status_code == 200


# ------------------------------------------------------------------ 3. visible financial claims

def part(layout, **text):
    return {"composition": comp_for(layout, text=text)}


def slide(layout, **text):
    comp = carousel_comp(3)
    comp["slides"][1] = {"layout": layout, "text": text}
    return {"composition": comp}


CLAIMS = [
    part("bigword", figure="9%", headline="Net rental yield"),
    part("bigword", figure="Up to 9%", headline="Dubai Marina", body="Net rental yield on one-bed homes."),
    part("bigword", figure="9%", kicker="Net rental yield", headline="Dubai Marina"),
    part("bigword", figure="12%", headline="Dubai rents rose"),
    part("bigword", figure="70%", headline="of buyers chose off-plan"),
    part("bigword", figure="9%", headline="Dubai Marina", source_line="Net rental yield, Example News"),
    part("insight", figure="9%", figure_label="Dubai Marina", headline="Net rental yield"),
    part("market_notes", figure="9%", period="Nov 2026", headline="Net rental yield", source_line="Source: Example News"),
    part("editorial", kicker="Net rental yield", headline="9%"),
    part("editorial", headline="9% in Dubai Marina", body="Net rental yield for one-bed homes."),
    part("checklist", headline="Dubai Marina", points=["Net rental yield", "9%"]),
    slide("stat", figure="9%", headline="Net rental yield"),
    slide("step", headline="9%", body="Net rental yield"),
]
PROMISES = [
    part("editorial", headline="Property investment", source_line="Risk-free returns"),
    part("skyline", headline="Property investment", source_line="Source: Example News. Zero risk."),
    part("bigword", figure="100%", headline="Safe investment"),
    part("bigword", figure="Zero", headline="Risk"),
    part("bigword", figure="0%", headline="Risk"),
    slide("stat", figure="5", headline="Questions", source_line="Guaranteed to rise"),
]
FINE = [
    part("bigword", figure="4%", headline="Transfer fee", body="It is added to the purchase price, so budget for it."),
    part("bigword", figure="20%", headline="Down payment", body="What buyers with a mortgage usually need."),
    part("bigword", figure="100%", headline="Foreign ownership", body="In freehold areas. What it means for rental income."),
    part("bigword", figure="5", headline="Costs that reduce your rental income"),
    part("bigword", figure="ROI", headline="What it really means"),
    part("insight", figure="5%", figure_label="VAT on agency fees", headline="Ask before you sign", body="Prices are shown without it."),
    part("editorial", headline="Property investment", body="No investment is risk-free.", source_line="Source: Dubai Land Department, Nov 2026"),
    part("editorial", headline="How to read a yield", body="Net yield takes costs into account.", source_line="Source: Example News, Rental Index, Q3 2026"),
    part("editorial", headline="Beware of guarantees", body="Avoid anyone who promises risk-free returns."),
    part("editorial", headline="Property investment", source_line="No investment is risk-free"),
    slide("stat", figure="2%", figure_label="Agency fee", headline="Budget for it before you buy at any price"),
]


@pytest.mark.parametrize("p", CLAIMS)
def test_a_claim_split_over_visible_fields_needs_its_source(client, p):
    assert claims.find(p)["compare"], p["composition"]
    pid = make(client, p["composition"])
    assert client.get(f"/api/posts/{pid}").json()["hold"]["code"] == "source"
    assert approve(client, pid).status_code == 400
    put(client, pid, source=SOURCE)                              # with a source, one person compares it and it goes ahead
    assert "source" in [i["id"] for i in checklist_for(posts.get(pid), db.get_settings())]
    assert not claims.find(p)["promises"]


@pytest.mark.parametrize("p", PROMISES)
def test_a_no_risk_promise_is_blocked_wherever_it_shows(client, p):
    assert claims.find(p)["promises"], p["composition"]
    pid = make(client, p["composition"], source=SOURCE)
    assert client.get(f"/api/posts/{pid}").json()["hold"]["code"] == "promise"
    assert approve(client, pid).status_code == 400


@pytest.mark.parametrize("p", FINE)
def test_teaching_warnings_costs_and_ordinary_attribution_stay_free(p):
    assert claims.find(p) == {"promises": [], "compare": []}


def test_the_reviewed_examples_go_out_only_after_the_source_check(client):
    pid = make(client, comp_for("bigword", text={"figure": "9%", "headline": "Net rental yield"}), source=SOURCE)
    r = client.post(f"/api/posts/{pid}/approve", json={"contacts_token": contacts_seen(), "checked": ["contacts", "spelling", "logo", "images", "permit_needed"], "version": 1})
    assert r.status_code == 400
    r = approve(client, pid)
    assert r.status_code == 200 and client.get(f"/api/posts/{pid}/download?token={r.json()['release_token']}").status_code == 200


# ------------------------------------------------------------------ 4. an old flyer keeps its history

def ids(pid, *more):
    return [i["id"] for i in checklist_for(posts.get(pid), db.get_settings())] + list(more)


@pytest.fixture
def renewed(client, clock, monkeypatch):                          # noqa: F811
    """A deal that ended, was given the developer's newer terms, checked and approved again."""
    pid = deal(client)
    assert check_deal(client, pid, **ends()).status_code == 200 and approve(client, pid).status_code == 200
    later, new = DAY + timedelta(days=2), DAY + timedelta(days=60)
    clock(at(later))
    monkeypatch.setattr(db, "now_iso", lambda: at(later, "12:30").astimezone(timezone.utc).isoformat())
    terms = upload(client, seed=9)
    assert check_deal(client, pid, checked=ids(pid, "renewed_terms"), **ends(new, terms_asset=terms)).status_code == 200
    token = approve(client, pid).json()["release_token"]
    return {"id": pid, "terms": terms, "new": new, "token": token, "flyer": posts.get(pid)["source"]["asset_id"]}


def copies(client, renewed):
    first = client.post(f"/api/posts/{renewed['id']}/duplicate").json()["id"]
    return {"duplicate": first, "copy of the copy": client.post(f"/api/posts/{first}/duplicate").json()["id"],
            "same flyer again": deal(client, renewed["flyer"]), "same file uploaded again": deal(client, upload(client)),
            "ordinary post": make(client, flyer_part(client, renewed["flyer"]))}


def test_copies_of_a_renewed_offer_must_match_the_current_terms(client, renewed):
    for how, pid in copies(client, renewed).items():
        for end in ({"choice": "none"}, ends(renewed["new"])["offer_end"]):
            assert check_deal(client, pid, offer_end=end).status_code == 400, how
        # the current terms are already here: nothing to upload, but they have to be matched and dated
        offer = client.get(f"/api/posts/{pid}/checklist").json()["offer"]
        assert offer["renewing"] and not offer["needs_terms"], how
        assert offer["end"]["terms_asset"] == renewed["terms"] and offer["end"]["date"] == str(renewed["new"]), how
        r = check_deal(client, pid, checked=ids(pid, "renewed_terms"), offer_end={"choice": "none"})
        assert r.status_code == 400 and "ending on" in r.json()["detail"], how
        assert approve(client, pid).status_code == 400, how
        assert check_deal(client, pid, checked=ids(pid, "renewed_terms"), **ends(renewed["new"])).status_code == 200, how
        assert posts.support(posts.get(pid))["asset_id"] == renewed["terms"]
        assert approve(client, pid).status_code == 200, how


def test_the_renewed_original_and_a_new_flyer_stay_usable(client, renewed):
    copies(client, renewed)
    assert releases(client, renewed["id"], renewed["token"]) == {"download": 200, "caption": 200, "save": 200}
    put(client, renewed["id"], caption="Demo Tower. New words.")
    assert not client.get(f"/api/posts/{renewed['id']}/checklist").json()["offer"]["needs_terms"]
    assert check_deal(client, renewed["id"], checked=ids(renewed["id"], "renewed_terms"), **ends(renewed["new"])).status_code == 200
    for asset in (renewed["terms"], upload(client, seed=12)):     # the new flyer itself, and an unrelated one
        fresh = deal(client, asset)
        assert not client.get(f"/api/posts/{fresh}/checklist").json()["offer"]["renewing"]
        assert check_deal(client, fresh, **ends(renewed["new"])).status_code == 200
        assert approve(client, fresh).status_code == 200


def test_when_the_renewed_terms_end_every_copy_needs_newer_ones(client, renewed, clock, monkeypatch):   # noqa: F811
    copy_, late = copies(client, renewed)["duplicate"], renewed["new"] + timedelta(days=2)
    clock(at(late))
    monkeypatch.setattr(db, "now_iso", lambda: at(late, "12:30").astimezone(timezone.utc).isoformat())
    again = deal(client, renewed["terms"])                         # the second flyer is now an old one too
    for pid in (renewed["id"], copy_, again):
        assert client.get(f"/api/posts/{pid}/checklist").json()["offer"]["needs_terms"]
        r = check_deal(client, pid, checked=ids(pid, "renewed_terms"), offer_end={"choice": "none"})
        assert r.status_code == 400 and "current terms" in r.json()["detail"]
    newest = upload(client, seed=15)
    end = ends(late + timedelta(days=30), terms_asset=newest)
    assert check_deal(client, copy_, checked=ids(copy_, "renewed_terms"), **end).status_code == 200


def test_a_copy_already_approved_without_the_current_terms_is_held(client, renewed):
    pid = copies(client, renewed)["duplicate"]
    assert check_deal(client, pid, checked=ids(pid, "renewed_terms"), **ends(renewed["new"])).status_code == 200
    token = approve(client, pid).json()["release_token"]
    r = posts.get(pid)["review"]                                  # as the earlier version stored it
    r["offer_end"] = {"choice": "none", "at": db.now_iso()}
    r["family_cfp"] = posts.clearance_fp(posts.get(pid) | {"review": r})
    db.update("posts", "id", pid, {"review": r})
    o = posts.get(renewed["id"])["review"]
    o["offer_end"].pop("lapsed", None)                            # renewed before the history was written down
    db.update("posts", "id", renewed["id"], {"review": o})
    token = posts.release_token(posts.get(pid))
    assert set(releases(client, pid, token).values()) == {400}
    db.update("posts", "id", pid, {"status": "posted"})           # Posted history is never held
    assert not client.get(f"/api/posts/{pid}").json()["hold"]


def test_a_copy_said_to_have_no_end_stops_when_the_original_ends(client, clock):   # noqa: F811
    pid = deal(client)
    flyer_ = posts.get(pid)["source"]["asset_id"]
    twin = deal(client, flyer_)
    assert check_deal(client, twin, offer_end={"choice": "none"}).status_code == 200
    token = approve(client, twin).json()["release_token"]
    assert check_deal(client, pid, **ends()).status_code == 200    # the date was found later, on the other post
    assert releases(client, twin, token)["download"] == 200
    clock(at(DAY + timedelta(days=1)))
    assert set(releases(client, twin, token).values()) == {400}
