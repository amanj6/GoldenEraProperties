"""Regulatory safeguards correction (23 Dec 2026): the permit rule holds whatever the switches say, its answers are kept
and compared with the advert, its evidence is checked, and a material change asks again. Synthetic permits only.

These are cautious policies of this app, not established legal facts (docs/PROJECT_CONTEXT.md)."""
from __future__ import annotations

from pathlib import Path

import pytest

from app import backup, config, db, permit_qr, permits, posts, sync
from app.content import claims, wording
from app.content.checks import checklist_for
from app.render import developer
from tests import qr_reader
from tests.helpers import check_deal, comp_for, contacts_seen, flyer
from tests.test_2b_permits import (FACTS, NAMES, OTHER_CODE, OURS, code_file, decide, exempt, exports, hold, new_permit, nothing_gets_out, press, ready, save,
                                   saved_picture, settle, start, switches_on, upload, view)

OFF_PLAN = {"off_plan": True, "location": "Dubai Marina", "project_no": "2345", "escrow_no": "AE-70412986"}


@pytest.fixture(autouse=True)
def _on(tmp_path, monkeypatch):
    switches_on(tmp_path, monkeypatch)


def switched_off(monkeypatch, *names):
    for n in names or ("SINGLE_FLYER_DEALS", "DEAL_PERMITS"):
        monkeypatch.setattr(config, n, False)


def reason(pid):
    return (posts.clearance_hold(posts.get(pid)) or {}).get("reason") or ""


def words(client, pid):
    return view(client, pid)["words"]


# ------------------------------------------------------------------ 1. no switch lifts the rule

def test_the_deal_screen_cannot_approve_without_a_permit_when_permits_are_switched_off(client, monkeypatch):
    switched_off(monkeypatch, "DEAL_PERMITS")
    pid = client.post("/api/deals", files={"file": ("f.jpg", flyer(1080, 1), "image/jpeg")}).json()["id"]
    assert save(client, pid, **NAMES).status_code == 200                 # still prepared and saved
    v = view(client, pid)
    assert v["permit"]["hold"]["code"] == "permit" and hold(pid) == "permit"
    assert press(client, pid, v).status_code == 400
    nothing_gets_out(client, pid)


def old_editor(client, **kw):
    a = client.post("/api/developer/upload", files={"file": ("f.jpg", flyer(1080, 1), "image/jpeg")}).json()["asset"]["id"]
    return client.post("/api/developer/create", json={"source_asset": a, "project_name": "Demo Tower"} | kw).json()["id"]


def test_the_old_editor_and_the_usual_steps_cannot_approve_without_a_permit(client, monkeypatch):
    switched_off(monkeypatch)
    pid = old_editor(client)
    check_deal_only(client, pid)
    assert hold(pid) == "permit"
    nothing_gets_out(client, pid)
    copy = posts.duplicate(pid)["id"]
    check_deal_only(client, copy)
    nothing_gets_out(client, copy)


def check_deal_only(client, pid):
    """Every tick of the usual steps, and nothing about a permit."""
    from app.content.checks import checklist_for
    p = posts.get(pid)
    return client.post(f"/api/family/confirm/{pid}", json={"checked": [i["id"] for i in checklist_for(p, db.get_settings())], "version": p["version"], "offer_end": {"choice": "none"}})


@pytest.mark.parametrize("switches", [(), ("DEAL_PERMITS",), ("SINGLE_FLYER_DEALS", "DEAL_PERMITS")])
@pytest.mark.parametrize("body", [
    {"kind": "developer", "category": "developer", "title": "Demo Tower", "caption": "Demo Tower by Sample Developers."},
    {"kind": "create", "category": "education", "title": "A guide", "caption": "A guide."}])
def test_a_flyer_in_a_directly_made_post_is_held_whatever_it_calls_itself(client, monkeypatch, switches, body):
    switched_off(monkeypatch, *switches) if switches else None
    a = client.post("/api/developer/upload", files={"file": ("f.jpg", flyer(1080, 1), "image/jpeg")}).json()["asset"]["id"]
    pid = client.post("/api/posts", json=body | {"composition": developer.flyer_comp(a), "source": {"asset_id": a}}).json()["id"]
    check_deal_only(client, pid)
    assert hold(pid) == "permit"
    nothing_gets_out(client, pid)


def test_a_deal_approved_before_this_rule_waits_and_its_files_are_kept(client, monkeypatch):
    pid = ready(client)
    p = posts.get(pid)
    r = dict(p["review"], deal={k: v for k, v in p["review"]["deal"].items() if k not in ("permit", "permit_rule")})
    db.update("posts", "id", pid, {"review": r})                          # as 2A left it
    switched_off(monkeypatch)
    assert hold(pid) == "permit" and (config.DATA_DIR / p["export_file"]).is_file()
    nothing_gets_out(client, pid)
    sync._record_laptop_exports(db._connect())
    assert db.one("SELECT state FROM laptop_exports WHERE post_id=?", (pid,))["state"] == "held"
    db.update("posts", "id", pid, {"status": "posted", "posted_date": "2026-12-01"})
    assert hold(pid) is None                                               # posted history stays as it was


def test_a_teaser_of_an_older_deal_waits_as_well(client, monkeypatch):
    switched_off(monkeypatch)
    pid = old_editor(client)
    made = client.post(f"/api/posts/{pid}/derive", json={"project_name": "Demo Tower"}).json()["posts"]
    assert [p["category"] for p in made if p["category"] == "developer"] == [] and len(made) == 1       # none is made any more
    teaser = client.post("/api/posts", json={"title": "Demo Tower", "category": "developer", "caption": "Demo Tower. Ask us.", "composition": comp_for("skyline"), "source": {"from_post": pid}}).json()["id"]
    check_deal_only(client, teaser)
    assert hold(teaser) == "parent" and reason(teaser) == posts.PARENT_PERMIT
    nothing_gets_out(client, teaser)


def test_an_older_deal_can_be_given_its_permit(client, monkeypatch):
    """Simple recovery: the names, the permit, then the same usual steps as before."""
    switched_off(monkeypatch)
    pid = old_editor(client)
    ask = lambda **kw: client.post(f"/api/deals/{pid}/names", json={"version": posts.get(pid)["version"], **NAMES} | kw)      # noqa: E731
    assert ask().status_code == 400                                       # the screens are switched off
    switched_off(monkeypatch), monkeypatch.setattr(config, "SINGLE_FLYER_DEALS", True), monkeypatch.setattr(config, "DEAL_PERMITS", True)
    assert ask(project="").status_code == 400 and ask(version=0).status_code == 409
    assert ask().status_code == 200 and hold(pid) == "permit"
    settle(client, pid)
    assert check_deal_only(client, pid).status_code == 200 and hold(pid) is None
    p = posts.get(pid)
    from app.content.checks import checklist_for
    r = client.post(f"/api/posts/{pid}/approve", json={"checked": [i["id"] for i in checklist_for(p, db.get_settings())], "version": p["version"], "contacts_token": contacts_seen()})
    assert r.status_code == 200, r.text
    assert ask().status_code == 400                                       # only once


# ------------------------------------------------------------------ 2. the three answers

@pytest.mark.parametrize("change", [{"scope": None}, {"scope": "unsure"}, {"scope": "both"}, {"scope": "unit"}, {"scope": "unit", "unit": "TBC"}, {"off_plan": None}, {"off_plan": "unsure"}])
def test_an_uncertain_answer_is_never_saved_as_a_permit(client, change):
    pid = start(client)
    assert decide(client, pid, choice="qr", covers=True, extra=False, new=new_permit(client, **change)).status_code == 400
    assert db.query("SELECT id FROM permits") == [] and hold(pid) == "permit"


@pytest.mark.parametrize("extra", [None, "unsure", "no", 0])
def test_the_extra_offer_question_must_be_answered(client, extra):
    pid = start(client)
    assert decide(client, pid, choice="qr", covers=True, extra=extra, new=new_permit(client)).status_code == 400
    assert hold(pid) == "permit"


@pytest.mark.parametrize("line", ["Off-plan. Handover Q4 2028.", "This home is under construction.", "Handover: December 2028", "The tower is still being built.", "Completion expected in 2029", "قيد الإنشاء"])
def test_not_off_plan_beside_such_words_holds(client, line):
    pid = start(client, **FACTS | {"conditions": line})
    assert decide(client, pid, choice="qr", covers=True, extra=False, new=new_permit(client)).status_code == 400
    other = start(client)
    settle(client, other)
    assert save(client, other, caption=words(client, other) + "\n\n" + line).status_code == 200
    assert hold(other) in ("permit", "differs")                             # some are already held for not matching the details
    nothing_gets_out(client, other)


def test_a_hashtag_counts_as_well(client):
    pid = start(client)
    settle(client, pid)
    p = posts.get(pid)
    assert client.put(f"/api/posts/{pid}", json={"version": p["version"], "hashtags": "#OffPlanDubai #DubaiProperty"}).status_code == 200
    assert hold(pid) == "permit"


@pytest.mark.parametrize("line", ["Not off-plan: move in today.", "Handed over in 2023.", "60/40 payment plan"])
def test_harmless_words_do_not_contradict_a_finished_building(client, line):
    pid = start(client)
    save(client, pid, caption="Demo Tower by Sample Developers, Dubai Marina\nPrice: Starting from AED 1.2 million*\n" + line)
    p = posts.get(pid)
    assert permits.conflict({"scope": "project", "off_plan": 0, "location": "Dubai Marina", "answers": {"scope": "project"}}, claims.deal_of(p), posts._own_words(p)) is None


def test_ready_to_move_in_beside_an_off_plan_permit_holds(client):
    pid = start(client, **FACTS | {"conditions": "Ready to move in."})
    assert decide(client, pid, choice="qr", covers=True, extra=False, new=new_permit(client, **OFF_PLAN)).status_code == 400


OFFERS = ["Save AED 100,000", "DLD fee paid by developer", "50% DLD fee", "0% interest for 3 years", "No service charge for 5 years", "Limited-time offer", "Special launch offer",
          "Early bird price", "Furniture package included", "Golden visa included", "Price reduced", "خصم خاص", "10% off", "Free parking"]


@pytest.mark.parametrize("line", OFFERS)
def test_no_extra_offer_beside_such_words_holds(client, line):
    pid = start(client, **FACTS | {"conditions": line})
    assert decide(client, pid, choice="qr", covers=True, extra=False, new=new_permit(client)).status_code == 400
    assert decide(client, pid, choice="qr", covers=True, extra=True, new=new_permit(client)).status_code == 400          # an ordinary permit
    assert decide(client, pid, choice="qr", covers=True, extra=True, new=new_permit(client, promotion=True)).status_code == 200
    assert hold(pid) == "deal"


def test_an_extra_offer_the_app_cannot_recognise_still_needs_the_right_permit(client):
    pid = start(client)
    assert decide(client, pid, choice="qr", covers=True, extra=True, new=new_permit(client)).status_code == 400
    assert hold(pid) == "permit"


def test_an_ordinary_payment_plan_is_no_extra_offer(client):
    pid = start(client, location="Dubai Marina", plan="1% monthly payment plan")
    settle(client, pid)
    assert hold(pid) == "deal"


@pytest.mark.parametrize("scope, unit, line, ok", [
    ("project", "", "Unit 1204 is available.", False), ("project", "", "Apartment no. 1204", False), ("project", "", "Two bedrooms.", True), ("project", "", "Villa 3 bedrooms", True),
    ("unit", "1204", "Unit 1204 is available.", True), ("unit", "1204", "Unit 1205 is available.", False), ("unit", "1204", "Units 1204 and unit 1205.", False), ("unit", "1204", "A lovely home.", False)])
def test_the_permit_covers_the_project_or_one_unit(client, scope, unit, line, ok):
    pid = start(client, **FACTS | {"conditions": line})
    r = decide(client, pid, choice="qr", covers=True, extra=False, new=new_permit(client, scope=scope, unit=unit))
    assert (r.status_code == 200) is ok, r.text
    assert (hold(pid) == "deal") is ok


def test_the_answers_are_asked_once(client):
    pid = start(client)
    m = settle(client, pid, **OFF_PLAN)
    copy = posts.duplicate(pid)["id"]
    s = view(client, copy)["permit"]["suggestions"]
    assert [x["id"] for x in s] == [m] and s[0]["known"] and s[0]["scope"] == "project" and s[0]["off_plan"] is True and s[0]["extra"] is False
    assert decide(client, copy, choice="qr", permit_id=m).status_code == 200           # nothing is asked again
    assert hold(copy) == "deal"


def test_a_permit_saved_before_these_questions_must_be_added_again(client):
    pid = start(client)
    m = settle(client, pid)
    db.execute("UPDATE permits SET answers='{}' WHERE id=?", (m,))
    assert hold(pid) == "permit" and view(client, pid)["permit"]["suggestions"] == []
    nothing_gets_out(client, pid)


def test_an_older_database_gets_the_new_column_and_keeps_its_permits(client):
    m = settle(client, start(client))
    c = db._connect()
    c.execute("ALTER TABLE permits DROP COLUMN answers")
    db.reset_connection()
    row = permits.get(m)
    assert row["number"] == "7100000001" and row["answers"] == {}


# ------------------------------------------------------------------ 4. evidence

@pytest.mark.parametrize("field, bad", [(f, v) for f in ("number", "project_no", "escrow_no") for v in ("TBC", "N/A", "00", "11", "0000000", "123456", "111-111")] +
                         [("location", v) for v in ("TBC", "N/A", "-", "to be confirmed", "Dubai", "UAE", "xx", "123")])
def test_placeholders_are_refused(client, field, bad):
    pid = start(client, **{k: v for k, v in FACTS.items() if k != "location"})
    assert decide(client, pid, choice="qr", covers=True, extra=False, new=new_permit(client, **OFF_PLAN | {field: bad})).status_code == 400
    assert db.query("SELECT id FROM permits") == []


def test_one_number_typed_everywhere_is_refused(client):
    assert decide(client, start(client), choice="qr", covers=True, extra=False, new=new_permit(client, **OFF_PLAN | {"project_no": "7100000001"})).status_code == 400


def test_the_document_must_be_a_document(client):
    """The written confirmation of an exemption; a permit with a QR code needs no document at all."""
    from PIL import Image
    pid = start(client)
    empty = upload(client, "document", qr_reader.png(Image.new("RGB", (800, 1000), (255, 255, 255))))
    code = upload(client, "code", code_file())
    assert empty.status_code == 400 and code.status_code == 200
    for asset in (None, code.json()["id"], posts.get(pid)["composition"]["source_asset"]):      # nothing, the code, the flyer
        assert decide(client, pid, **exempt(client) | {"doc_asset": asset}).status_code == 400
    assert hold(pid) == "permit"


@pytest.mark.parametrize("missing", ["compared", "ours"])
def test_a_person_must_have_compared_the_evidence(client, missing):
    assert decide(client, start(client), choice="qr", covers=True, extra=False, new=new_permit(client) | {missing: None}).status_code == 400


def test_a_number_that_is_not_the_one_in_the_code_needs_its_own_answer(client):
    pid = start(client)
    new = new_permit(client, number="7100000009")
    r = decide(client, pid, choice="qr", covers=True, extra=False, new=new)
    assert r.status_code == 400 and "number" in r.json()["detail"]
    assert decide(client, pid, choice="qr", covers=True, extra=False, new=new | {"number_checked": True}).status_code == 200


def test_the_address_in_the_code_is_shown_once_and_never_stored(client):
    r = upload(client, "code", code_file()).json()
    assert r["address"] == OURS
    assert "permit.example.test/advert" not in str(db.one("SELECT * FROM assets WHERE id=?", (r["id"],)))


@pytest.mark.parametrize("permit, advert, result", [
    ("Dubai Marina", "Dubai Marina", "same"), ("Dubai Marina, Dubai", "dubai marina", "same"), ("JVC", "Jumeirah Village Circle", "same"), ("JVC", "Dubai Marina", "differs"),
    ("Business Bay", "Business Bay, Abu Dhabi", "differs"), ("Sunset Bay Phase 2", "Sunset Bay", "ask"), ("Marina District", "Dubai Marina", "ask"), ("Al Sample District", "Sample Bay", "ask")])
def test_places_are_compared(permit, advert, result):
    assert permits.place(permit, advert) == result


def test_another_place_holds_and_two_names_of_one_place_are_asked_once(client):
    pid = start(client)
    assert decide(client, pid, choice="qr", covers=True, extra=False, same_place=True, new=new_permit(client, location="JVC")).status_code == 400       # known to be elsewhere
    other = start(client, **FACTS | {"location": "Sample Bay"})
    new = new_permit(client, location="Al Sample District")
    assert decide(client, other, choice="qr", covers=True, extra=False, new=new).status_code == 400
    assert decide(client, other, choice="qr", covers=True, extra=False, same_place=True, new=new).status_code == 200
    assert hold(other) == "deal"
    m = posts.get(other)["review"]["deal"]["permit"]["permit_id"]
    copy = posts.duplicate(other)["id"]
    assert decide(client, copy, choice="qr", permit_id=m).status_code == 200


def test_a_place_only_in_the_caption_is_compared_too(client):
    pid = start(client, price="Starting from AED 1.2 million*")
    save(client, pid, caption="Demo Tower by Sample Developers in Business Bay\nPrice: Starting from AED 1.2 million*")
    assert decide(client, pid, choice="qr", covers=True, extra=False, new=new_permit(client, location="Dubai Marina")).status_code == 400


# ------------------------------------------------------------------ 5. what asks again

CAPTION = "Demo Tower by Sample Developers, Dubai Marina.\nPrice: Starting from AED 1.2 million*\n60/40 payment plan\n*Selected units only.\n\nAsk us about it."


def with_caption(client):
    pid = start(client)
    assert save(client, pid, caption=CAPTION).status_code == 200
    settle(client, pid)
    assert hold(pid) == "deal"
    return pid


@pytest.mark.parametrize("new", [CAPTION.replace("Ask us about it.", "Ask us about it!"), CAPTION.replace("\n\n", "\n"), CAPTION.replace("Ask us", "ASK US"), CAPTION.replace("Ask us", "✨ Ask  us"),
                                 CAPTION.replace("Dubai Marina.", "Dubai Marina")])
def test_formatting_alone_does_not_ask_about_the_permit_again(client, new):
    pid = with_caption(client)
    assert save(client, pid, caption=new).status_code == 200
    assert hold(pid) == "deal"


@pytest.mark.parametrize("new", [CAPTION + " Unit 1204.", CAPTION.replace("Ask us about it.", "Ask us about them."), CAPTION + "\n🚫 fees", CAPTION.replace("Ask us about it.", "Ask us about a home by the water."),
                                 CAPTION + "\nNo, fees apply."])
def test_any_other_change_of_words_asks_again(client, new):
    pid = with_caption(client)
    assert save(client, pid, caption=new).status_code == 200
    p = posts.get(pid)
    assert hold(pid) in ("permit", "differs") and permits.hold(p, claims.deal_of(p), posts._own_words(p))[0] == "permit"
    nothing_gets_out(client, pid)


@pytest.mark.parametrize("a, b, same", [
    ("No fees apply.", "No, fees apply.", False), ("Ready now", "ready  NOW!", True), ("AED 1.2 million", "AED 12 million", False), ("AED 1,200", "AED 1.200", False), ("from 8%", "from 8", False),
    ("🏡 Homes", "Homes", True), ("❌ Homes", "Homes", False), ("Not included", "Now included", False), ("Emaar", "Emar", False), ("two homes", "two home", False), ("A - B", "A – B", True), ("Free?", "Free", False)])
def test_what_counts_as_the_same_wording(a, b, same):
    assert (wording.key(a) == wording.key(b)) is same


def test_a_changed_title_or_hashtag_asks_again(client):
    pid = with_caption(client)
    client.put(f"/api/posts/{pid}", json={"version": posts.get(pid)["version"], "hashtags": "#DubaiProperty #GoldenEraProperties #SeaView"})
    assert hold(pid) == "permit"


# ------------------------------------------------------------------ 7. exemptions

@pytest.mark.parametrize("off_plan", [True, None, "unsure"])
def test_an_exemption_for_an_off_plan_or_unclear_advert_waits(client, off_plan):
    pid = start(client)
    r = decide(client, pid, **exempt(client, off_plan=off_plan))
    if off_plan is True:                    # kept, so nothing has to be typed again later
        assert r.status_code == 200 and hold(pid) == "permit_policy" and permits.OFF_PLAN_EXEMPT == reason(pid)
        assert view(client, pid)["permit"]["exempt"]["reference"] == "DLD case 12345"
    else:
        assert r.status_code == 400 and hold(pid) == "permit"
    nothing_gets_out(client, pid)


def test_an_exemption_beside_off_plan_words_waits(client):
    pid = start(client, **FACTS | {"conditions": "Off-plan. Handover Q4 2028."})
    assert decide(client, pid, **exempt(client)).status_code == 400
    nothing_gets_out(client, pid)


def test_an_older_exemption_without_that_answer_waits(client):
    pid = start(client)
    assert decide(client, pid, **exempt(client)).status_code == 200 and hold(pid) == "deal"
    p = posts.get(pid)
    r = p["review"]
    r["deal"]["permit"].pop("off_plan")
    db.update("posts", "id", pid, {"review": r})
    assert hold(pid) == "permit"


def test_an_exempt_advert_still_shows_who_and_where(client):
    pid = start(client)
    assert decide(client, pid, **exempt(client, number="", no_number=True)).status_code == 200
    assert posts.get(pid)["composition"]["permit"]["lines"] == ["Demo Tower by Sample Developers, Dubai Marina"]
    assert press(client, pid).status_code == 200


# ------------------------------------------------------------------ private demonstrations stay possible

def test_a_demonstration_with_every_answer_is_stamped_and_never_approved(client, monkeypatch):
    monkeypatch.setattr(config, "PERMIT_DEMO", True)
    pid = start(client)
    settle(client, pid, text=permit_qr.SAMPLE_TEXT, **OFF_PLAN)
    assert view(client, pid)["problems"] == [] and hold(pid) == "permit_sample"
    nothing_gets_out(client, pid)


def test_no_request_or_setting_can_lift_the_rule(client, monkeypatch):
    pid = start(client)
    p = posts.get(pid)
    for extra in ({"review": {"deal": None}}, {"review_patch": {"purpose": {"kind": "general"}}}, {"kind": "create"}, {"category": "education"}, {"source": {}}):
        client.put(f"/api/posts/{pid}", json={"version": posts.get(pid)["version"]} | extra)
        assert hold(pid) in ("permit", "original")
    client.put("/api/settings", json={"permits": False, "deal_permits": False, "single_flyer_deals": False, "require_permits": False})
    assert hold(pid) in ("permit", "original") and p
    r = client.post("/api/posts", json={"title": "x", "caption": "x", "composition": comp_for("skyline"), "review": {"purpose": {"kind": "general"}}}).json()
    assert "purpose" not in posts.get(r["id"])["review"]


# ------------------------------------------------------------------ found by the independent check (23 Dec 2026)

def test_a_later_yes_to_an_extra_offer_ends_the_earlier_no(client):
    pid = ready(client)
    m = posts.get(pid)["review"]["deal"]["permit"]["permit_id"]
    r = decide(client, pid, choice="qr", permit_id=m, covers=True, extra=True)
    assert r.status_code == 400 and "promotion" in r.json()["detail"]      # this permit cannot be used for an extra offer...
    assert hold(pid)                                                       # ...and the earlier approval no longer stands
    nothing_gets_out(client, pid)
    assert decide(client, pid, choice="qr", permit_id=m, extra=False, covers=True).status_code == 200 and press(client, pid).status_code == 200


def test_a_yes_on_the_same_words_elsewhere_counts_for_every_copy(client):
    first = start(client)
    m = settle(client, first, promotion=True)                              # a permit for a promotion, extra answered yes
    assert decide(client, first, choice="qr", permit_id=m, covers=True, extra=False).status_code == 200
    copy = posts.duplicate(first)["id"]
    assert hold(first) == "deal" and hold(copy) == "permit"               # a copy confirms its permit itself
    assert decide(client, copy, choice="qr", permit_id=m, covers=True, extra=True).status_code == 200
    assert hold(first) == "permit"
    nothing_gets_out(client, first)


@pytest.mark.parametrize("line", ["Move to Business Bay.", "Welcome to Downtown Dubai.", "From Business Bay with love."])
def test_an_area_after_to_or_from_is_still_another_place(client, line):
    pid = start(client)
    settle(client, pid)
    assert save(client, pid, caption=words(client, pid) + "\n" + line).status_code == 200
    d = claims.deal_of(posts.get(pid))
    assert permits.conflict(permits.get(d["permit"]["permit_id"]), d, line)
    assert hold(pid) in ("permit", "differs")
    nothing_gets_out(client, pid)


@pytest.mark.parametrize("line", ["10 minutes to Downtown Dubai.", "Close to Business Bay.", "Views of Palm Jumeirah.", "A short drive from Business Bay."])
def test_what_is_nearby_is_not_the_location(client, line):
    pid = start(client)
    settle(client, pid)
    d = claims.deal_of(posts.get(pid))
    assert permits.conflict(permits.get(d["permit"]["permit_id"]), d, line) is None


def test_stars_say_something():
    from app.content import wording
    assert wording.key("5⭐ hotel living") != wording.key("5 hotel living") and wording.key("Demo Tower ⭐⭐⭐⭐⭐") != wording.key("Demo Tower")


@pytest.mark.parametrize("offer", ["10% discount.", "4% DLD fee waived.", "Free furniture package."])
def test_no_extra_is_refused_at_once_when_the_words_offer_one(client, offer):
    pid = start(client)
    assert save(client, pid, caption=words(client, pid) + "\n" + offer).status_code == 200
    r = decide(client, pid, choice="qr", covers=True, extra=False, new=new_permit(client, promotion=True))
    assert r.status_code == 400 and "extra offer" in r.json()["detail"]


@pytest.mark.parametrize("ch", [*"abcdefghijklmnopqrstuvwxyz0123456789,?%+-*/&:;()"])
def test_no_single_character_is_ever_ignored(ch):
    assert wording.key(f"Demo pq{ch}rs Tower") != wording.key("Demo pqrs Tower")


# ================================================================== 9. the QR code is the only permit file (25 Dec 2026)
# Owner's decision: no permit document, one confirmation when a permit is saved, no scan before every approval. The details an
# advert must show, the dates, coverage and promotion rules, the check of the finished picture and a person's approval all stay.

def qr_only(client, text=OURS, **kw):
    """What the screen sends: the QR code, the typed details and one confirmation."""
    a = upload(client, "code", code_file(text))
    assert a.status_code == 200, a.text
    return {"qr_asset": a.json()["id"], "number": "7100000001", "starts": "2026-12-01", "ends": "2027-03-31", "promotion": False, "off_plan": False,
            "ours": True, "compared": True, "location": "Dubai Marina", "scope": "project"} | kw


def settle_qr(client, pid, **kw):
    r = decide(client, pid, choice="qr", covers=True, extra=kw.get("promotion", False), new=qr_only(client, **kw))
    assert r.status_code == 200, r.text
    return posts.get(pid)["review"]["deal"]["permit"]["permit_id"]


def approve_plain(client, pid, **kw):
    """The deal screen's request: the four checks, the expiry and the statement; nothing about scanning."""
    return press(client, pid, permit=None, **kw)


def released(client, pid, token):
    return {k: client.get(f"/api/posts/{pid}/{k}", params={"token": token}).status_code for k in ("download", "caption")}


def as_before(client, m, pid=None):
    """Turn a saved permit into one from before this change: with its document, and both files recorded."""
    doc = upload(client, "document", flyer(900, 5)).json()["id"]
    row = permits.get(m)
    db.update("permits", "id", m, {"doc_asset": doc, "files": row["files"] | {doc: permits._files(doc)}})
    return doc


def paths(asset_id):
    return [config.DATA_DIR / "originals" / f"upload_{asset_id}.bin", config.DATA_DIR / db.one("SELECT filename FROM assets WHERE id=?", (asset_id,))["filename"]]


# ------------------------------------------------------------------ the whole way with only a QR code

def test_a_permit_needs_only_its_qr_code_from_saving_to_hand_over(client):
    pid = start(client)
    m = permits.get(settle_qr(client, pid))
    assert m["doc_asset"] == "" and list(m["files"]) == [m["qr_asset"]]
    assert not db.query("SELECT id FROM assets WHERE kind='permit_document'")
    v = view(client, pid)
    assert v["permit"]["hold"] is None and not v["problems"]
    r = approve_plain(client, pid)
    assert r.status_code == 200 and r.json()["status"] == "ready", r.text
    assert [c.text for c in qr_reader.reader(saved_picture(pid))] == [OURS]
    assert released(client, pid, r.json()["release_token"]) == {"download": 200, "caption": 200}
    assert client.post(f"/api/posts/{pid}/save-to-downloads").status_code == 200
    assert client.post(f"/api/posts/{pid}/posted", json={"date": "2026-12-23"}).status_code == 200


def test_a_document_sent_by_an_old_page_is_not_taken_over(client):
    pid = start(client)
    doc = upload(client, "document", flyer(900, 5)).json()["id"]
    m = permits.get(settle_qr(client, pid, doc_asset=doc))
    assert m["doc_asset"] == "" and doc not in m["files"]


def test_the_one_confirmation_is_still_needed(client):
    pid = start(client)
    for missing in ("ours", "compared"):
        r = decide(client, pid, choice="qr", covers=True, extra=False, new=qr_only(client) | {missing: None})
        assert r.status_code == 400 and "document" not in r.json()["detail"]
    assert decide(client, pid, choice="qr", extra=False, new=qr_only(client)).status_code == 400          # and that it covers this advert
    assert not db.query("SELECT id FROM permits") and hold(pid) == "permit"


@pytest.mark.parametrize("change", [{"qr_asset": None}, {"number": ""}, {"starts": ""}, {"starts": None}, {"ends": ""}, {"ends": "2026-12-22"}, {"location": ""}, {"location": "Dubai"},
                                    {"off_plan": None}, {"promotion": None}, {"scope": None}, {"scope": "unit"}, {"off_plan": True}, OFF_PLAN | {"escrow_no": ""}, OFF_PLAN | {"project_no": "TBC"}])
def test_every_mandatory_detail_is_still_asked_for(client, change):
    pid = start(client)
    assert decide(client, pid, choice="qr", covers=True, extra=False, new=qr_only(client) | change).status_code == 400
    assert not db.query("SELECT id FROM permits")
    nothing_gets_out(client, pid)


def test_the_eight_items_are_still_checked_on_the_saved_picture(client):
    pid = start(client)
    settle_qr(client, pid, **OFF_PLAN)
    said = " ".join(t for _, t in permits.shown(claims.deal_of(posts.get(pid))))
    for item in ("GOLDEN ERA PROPERTIES LLC", "7100000001", "Demo Tower", "Sample Developers", "Dubai Marina", "2345", "AE-70412986"):
        assert item in said, item
    assert approve_plain(client, pid).status_code == 200


# ------------------------------------------------------------------ no scan before every approval

def test_the_app_never_records_a_scan_nobody_did(client):
    pid = start(client)
    settle_qr(client, pid)
    assert "permit" not in [i["id"] for i in checklist_for(posts.get(pid), db.get_settings())]
    assert approve_plain(client, pid).status_code == 200
    r = posts.get(pid)["review"]
    assert "permit" not in r["family_checked"] and "permit" not in r["checked"]
    assert {"old_contact", "project_details", "current_offer", "broker_lines", "permission"} <= set(r["family_checked"])


def test_a_page_opened_before_the_change_can_still_approve(client):
    pid = start(client)
    settle_qr(client, pid)
    assert press(client, pid, permit="checked").status_code == 200


@pytest.mark.parametrize("answer", ["yes", True, "", 1])
def test_an_unknown_permit_answer_is_never_taken_as_a_yes(client, answer):
    pid = start(client)
    settle_qr(client, pid)
    assert press(client, pid, permit=answer).status_code == 400 and posts.get(pid)["status"] == "draft"


def test_a_recorded_doubt_still_needs_its_own_answer(client):
    pid = start(client)
    settle_qr(client, pid)
    assert press(client, pid, permit="unsure").status_code == 200 and hold(pid) == "unsure"
    assert "permit" in [i["id"] for i in checklist_for(posts.get(pid), db.get_settings())]
    assert approve_plain(client, pid).status_code == 400
    assert press(client, pid, permit="checked").status_code == 200


def test_the_usual_steps_do_not_ask_for_a_scan_either(client):
    pid = start(client)
    settle_qr(client, pid)
    p = posts.get(pid)
    db.update("posts", "id", pid, {"review": dict(p["review"], deal=dict(p["review"]["deal"], route="standard"))})
    ids = [i["id"] for i in checklist_for(posts.get(pid), db.get_settings())]
    assert "permit" not in ids
    full = {"checked": ids, "version": posts.get(pid)["version"], "offer_end": {"choice": "none"}}
    for left_out in ("old_contact", "project_details", "current_offer", "broker_lines", "permission"):
        assert client.post(f"/api/family/confirm/{pid}", json=full | {"checked": [i for i in ids if i != left_out]}).status_code == 400
    assert client.post(f"/api/family/confirm/{pid}", json=full).status_code == 200
    assert hold(pid) is None and posts.cleared(posts.get(pid))
    assert posts.approve(pid, ids)["status"] == "ready"


def test_every_other_check_of_a_deal_still_counts(client):
    pid = start(client)
    settle_qr(client, pid)
    token = approve_plain(client, pid).json()["release_token"]
    r = posts.get(pid)["review"]
    for left_out in ("old_contact", "project_details", "current_offer", "broker_lines", "permission"):
        db.update("posts", "id", pid, {"review": r | {"family_checked": [i for i in r["family_checked"] if i != left_out]}})
        assert not posts.cleared(posts.get(pid)) and set(released(client, pid, token).values()) == {400}, left_out
    db.update("posts", "id", pid, {"review": r})
    assert set(released(client, pid, token).values()) == {200}


@pytest.mark.parametrize("found", ["nothing", "another", "twice", "no reader"])
def test_the_finished_picture_is_still_read_back(client, monkeypatch, found):
    pid = start(client)
    settle_qr(client, pid)
    real = qr_reader.reader

    def reader(im):
        codes = real(im)
        if found == "no reader":
            raise permit_qr.ReaderMissing(permit_qr.MISSING)
        return [] if found == "nothing" else [c._replace(text=OTHER_CODE) for c in codes] if found == "another" else codes * 2
    v = view(client, pid)
    monkeypatch.setattr(permit_qr, "READER", reader)
    assert press(client, pid, v, permit=None).status_code == 400
    assert posts.get(pid)["status"] == "draft" and not exports() and view(client, pid)["problems"]


# ------------------------------------------------------------------ using it again: only a relevant change asks

def test_a_saved_permit_is_used_again_without_any_document(client):
    first = start(client)
    m = settle_qr(client, first)
    known = view(client, first)["permit"]["suggestions"]
    assert [s["id"] for s in known] == [m] and known[0]["known"] and known[0]["doc_asset"] == ""
    assert decide(client, first, choice="qr", permit_id=m).status_code == 200                       # nothing changed, nothing asked
    other = start(client, flyer(1080, 7), **FACTS | {"price": "From AED 2.4 million"})
    assert not view(client, other)["permit"]["suggestions"][0]["known"]                            # another advert: does it cover this one?
    r = decide(client, other, choice="qr", permit_id=m, extra=False)
    assert r.status_code == 400 and "covers" in r.json()["detail"] and "document" not in r.json()["detail"]
    assert decide(client, other, choice="qr", permit_id=m, extra=False, covers=True).status_code == 200
    assert approve_plain(client, other).status_code == 200


@pytest.mark.parametrize("change", [{"facts": {"price": "From AED 3 million"}}, {"facts": {"plan": "50/50"}}, {"project": "Other Tower"}])
def test_a_relevant_change_asks_again(client, change):
    pid = start(client)
    settle_qr(client, pid)
    assert save(client, pid, **change).status_code == 200
    assert hold(pid) == "permit"
    nothing_gets_out(client, pid)


@pytest.mark.parametrize("new, facts, words", [
    ({"starts": "2026-12-24"}, {}, "starts on"), ({"location": "JVC"}, {}, "location"), ({"scope": "unit", "unit": "1204"}, {}, "unit 1204"),
    ({"promotion": True}, {"offer": "5% discount"}, "extra"), ({}, {"offer": "5% discount", "_extra": True}, "promotion")])
def test_dates_coverage_and_promotions_still_stop_an_advert(client, new, facts, words):
    extra = facts.pop("_extra", False) if facts else False
    pid = start(client, **FACTS | facts)
    r = decide(client, pid, choice="qr", covers=True, extra=extra, new=qr_only(client, **new))
    assert r.status_code == 400 and words in r.json()["detail"], r.text
    assert hold(pid) == "permit"
    nothing_gets_out(client, pid)


def test_an_ended_or_stopped_permit_still_stops_an_approved_advert(client, monkeypatch):
    pid = start(client)
    m = settle_qr(client, pid)
    token = approve_plain(client, pid).json()["release_token"]
    row = permits.get(m)
    db.update("permits", "id", m, {"ends": "2026-12-22"})
    assert hold(pid) == "permit_ended" and set(released(client, pid, token).values()) == {400}
    db.update("permits", "id", m, {"ends": row["ends"]})
    assert client.post(f"/api/permits/{m}/stop").status_code == 200
    assert hold(pid) == "permit_ended" and set(released(client, pid, token).values()) == {400}


# ------------------------------------------------------------------ what the app already knows, and what it never guesses

def test_known_details_are_offered_and_dates_and_numbers_never_are(client):
    pid = start(client)
    assert view(client, pid)["permit"]["known"] == {"location": "Dubai Marina"}                    # from the deal
    settle_qr(client, pid, **OFF_PLAN | {"location": "Dubai Marina, Dubai"})
    again = start(client, flyer(1080, 7), location="")
    assert view(client, again)["permit"]["known"] == {"location": "Dubai Marina, Dubai", "project_no": "2345", "escrow_no": "AE-70412986"}
    other = start(client, flyer(1080, 8))
    assert save(client, other, project="Another Tower").status_code == 200
    assert view(client, other)["permit"]["known"] == {"location": "Dubai Marina"}                  # nothing from another project


def test_nothing_is_offered_from_a_stopped_or_a_sample_permit(client):
    pid = start(client, location="")
    m = settle_qr(client, pid, **OFF_PLAN)
    db.update("permits", "id", m, {"sample": 1})
    assert view(client, pid)["permit"]["known"] == {}
    db.update("permits", "id", m, {"sample": 0, "ends": "2026-12-22"})                              # ended: the project's own numbers stay the same
    assert view(client, pid)["permit"]["known"]["project_no"] == "2345"
    client.post(f"/api/permits/{m}/stop")
    assert view(client, pid)["permit"]["known"] == {}


@pytest.mark.parametrize("text", [OURS, "https://dubailand.gov.ae/x?id=7100000001", "https://dubailand.gov.ae/7100000001/123456789"])
def test_a_number_in_the_address_is_never_called_the_permit_number(client, text):
    r = upload(client, "code", code_file(text)).json()
    assert set(r) == {"id", "site", "official", "sample", "address"}
    pid = start(client)
    r = decide(client, pid, choice="qr", covers=True, extra=False, new=qr_only(client, text, number="7100000009"))
    assert r.status_code == 400 and "is not the number in" not in r.json()["detail"] and "can be normal" in r.json()["detail"]
    assert decide(client, pid, choice="qr", covers=True, extra=False, new=qr_only(client, text, number="7100000009", number_checked=True)).status_code == 200


# ------------------------------------------------------------------ permits from before: kept, readable, not required

@pytest.mark.parametrize("gone", ["kept", "missing", "changed"])
def test_an_older_permit_works_whatever_happened_to_its_document(client, gone):
    pid = start(client)
    m = settle_qr(client, pid)
    doc = as_before(client, m)
    for f in paths(doc) if gone != "kept" else []:
        f.unlink() if gone == "missing" else f.write_bytes(b"other")
    assert hold(pid) != "permit" and view(client, pid)["permit"]["hold"] is None
    assert view(client, pid)["permit"]["suggestions"][0]["doc_asset"] == doc
    assert approve_plain(client, pid).status_code == 200
    other = start(client, flyer(1080, 7))
    assert decide(client, other, choice="qr", permit_id=m, extra=False, covers=True).status_code == 200
    row = permits.get(m)
    assert row["doc_asset"] == doc and doc in row["files"] and db.one("SELECT id FROM assets WHERE id=?", (doc,))
    if gone == "kept":
        assert all(f.is_file() for f in paths(doc)) and client.get(f"/api/assets/{doc}/image?w=900").status_code == 200


def test_an_advert_approved_before_the_change_stays_usable(client):
    pid = start(client)
    m = settle_qr(client, pid)
    as_before(client, m)
    token = approve_plain(client, pid).json()["release_token"]
    r = posts.get(pid)["review"]
    for k in ("checked", "family_checked"):
        r[k] = sorted({*r[k], "permit"})                                                           # as it was recorded then
    db.update("posts", "id", pid, {"review": r})
    assert hold(pid) is None and set(released(client, pid, token).values()) == {200}


@pytest.mark.parametrize("old", [False, True])
@pytest.mark.parametrize("which, how", [(0, "missing"), (1, "missing"), (0, "changed"), (1, "changed"), (None, "unrecorded")])
def test_a_missing_or_changed_qr_code_still_stops_a_permit(client, old, which, how):
    pid = start(client)
    m = settle_qr(client, pid)
    if old:
        as_before(client, m)
    row = permits.get(m)
    if how == "unrecorded":
        db.update("permits", "id", m, {"files": {k: v for k, v in row["files"].items() if k != row["qr_asset"]}})
    else:
        f = paths(row["qr_asset"])[which]
        f.unlink() if how == "missing" else f.write_bytes(f.read_bytes() + b"x")
    assert permits.suggestions(claims.deal_of(posts.get(pid)), "") == [] and hold(pid) == "permit"
    assert "document" not in posts.clearance_hold(posts.get(pid))["reason"]
    assert decide(client, pid, choice="qr", permit_id=m).status_code == 400
    nothing_gets_out(client, pid)


# ------------------------------------------------------------------ the written confirmation without a QR code: as before

def test_an_exemption_still_needs_its_written_confirmation_and_its_own_tick(client):
    pid = start(client)
    good = exempt(client)
    r = decide(client, pid, **good | {"doc_asset": None})
    assert r.status_code == 400 and "written confirmation" in r.json()["detail"]
    assert decide(client, pid, **good).status_code == 200
    assert "permit" in [i["id"] for i in checklist_for(posts.get(pid), db.get_settings())]
    assert approve_plain(client, pid).status_code == 400
    f = paths(good["doc_asset"])[0]
    kept = f.read_bytes()
    f.unlink()
    assert hold(pid) == "permit" and press(client, pid, permit="checked").status_code == 400
    f.write_bytes(kept)
    assert press(client, pid, permit="checked").status_code == 200


def test_changing_from_a_qr_code_to_an_exemption_asks_for_the_tick(client):
    pid = start(client)
    settle_qr(client, pid)
    assert approve_plain(client, pid).status_code == 200
    assert decide(client, pid, **exempt(client)).status_code == 200
    assert not posts.cleared(posts.get(pid)) and approve_plain(client, pid).status_code == 400
    old = posts.get(pid)["review"]                                                                 # even with the earlier checks written back
    db.update("posts", "id", pid, {"review": old | {"family_checked": ["old_contact", "project_details", "current_offer", "broker_lines", "permission"], "family_cfp": posts.clearance_fp(posts.get(pid))}})
    assert not posts.cleared(posts.get(pid))


def test_other_developer_posts_still_ask_about_the_permit(client):
    a = client.post("/api/developer/upload", files={"file": ("f.jpg", flyer(1080, 1), "image/jpeg")}).json()["asset"]["id"]
    plain = client.post("/api/posts", json={"kind": "developer", "category": "developer", "title": "Demo Tower", "caption": "Demo Tower.", "composition": developer.flyer_comp(a), "source": {"asset_id": a}}).json()
    assert "permit" in [i["id"] for i in checklist_for(posts.get(plain["id"]), db.get_settings())]
    pid = start(client)
    assert "permit" in [i["id"] for i in checklist_for(posts.get(pid), db.get_settings())]          # nothing settled yet


# ------------------------------------------------------------------ the database, backups and the release restrictions

OLD_TABLE = """CREATE TABLE permits (
    id TEXT PRIMARY KEY, number TEXT NOT NULL, project TEXT NOT NULL, developer TEXT NOT NULL,
    starts TEXT NOT NULL, ends TEXT NOT NULL, promotion INTEGER DEFAULT 0, off_plan INTEGER DEFAULT 0,
    location TEXT DEFAULT '', project_no TEXT DEFAULT '', escrow_no TEXT DEFAULT '',
    qr_asset TEXT NOT NULL, doc_asset TEXT NOT NULL, files TEXT NOT NULL, payload_sha256 TEXT NOT NULL, site TEXT DEFAULT '',
    side INTEGER NOT NULL, modules INTEGER, sample INTEGER DEFAULT 0, covers TEXT DEFAULT '[]',
    created_at TEXT NOT NULL, withdrawn_at TEXT)"""


def test_a_database_from_before_takes_the_new_permits_beside_the_old(client):
    pid = start(client)
    m = settle_qr(client, pid)
    doc = as_before(client, m)
    c = db._connect()
    c.execute("ALTER TABLE permits RENAME TO newer")
    c.execute(OLD_TABLE)                                                                            # the first version, without the answers
    cols = ", ".join(r[1] for r in c.execute("PRAGMA table_info(permits)"))
    c.execute(f"INSERT INTO permits ({cols}) SELECT {cols} FROM newer")
    c.execute("DROP TABLE newer")
    db.reset_connection()
    assert permits.get(m)["doc_asset"] == doc and permits.get(m)["answers"] == {}
    other = start(client, flyer(1080, 7))
    new = settle_qr(client, other, text=OTHER_CODE, number="7100000002")
    assert permits.get(new)["doc_asset"] == "" and approve_plain(client, other).status_code == 200
    info = {r[1]: r[3] for r in db._connect().execute("PRAGMA table_info(permits)")}
    assert info["doc_asset"] == 1                                                                   # the column keeps its rule, so an older app can still open it


def test_backup_and_restore_keep_both_kinds(client, tmp_path):
    old, new = start(client), start(client, flyer(1080, 7))
    doc = as_before(client, settle_qr(client, old))
    settle_qr(client, new, text=OTHER_CODE, number="7100000002")
    tokens = {p: approve_plain(client, p).json()["release_token"] for p in (old, new)}
    before = db.query("SELECT * FROM permits ORDER BY id")
    files = {f: f.read_bytes() for f in paths(doc)}
    z = backup.make_backup(tmp_path / "out")
    db.execute("DELETE FROM permits")
    for f in files:
        f.unlink()
    report = backup.restore_with_report(z)
    assert not report["missing"] and db.query("SELECT * FROM permits ORDER BY id") == before
    assert all(f.read_bytes() == b for f, b in files.items())
    for p in (old, new):
        assert hold(p) is None and set(released(client, p, tokens[p]).values()) == {200}


def test_a_backup_says_so_when_an_older_document_is_gone(client):
    doc = as_before(client, settle_qr(client, start(client)))
    paths(doc)[1].unlink()
    assert doc in [x.get("asset_id") for x in backup.missing_references(config.DATA_DIR)]


def test_a_sample_with_only_a_qr_code_can_never_be_approved(client, monkeypatch):
    monkeypatch.setattr(config, "PERMIT_DEMO", True)
    pid = start(client)
    settle_qr(client, pid, text=permit_qr.SAMPLE_TEXT)
    assert hold(pid) == "permit_sample" and approve_plain(client, pid).status_code == 400
    monkeypatch.setattr(config, "PERMIT_DEMO", False)
    assert hold(pid) == "permit_sample"
    nothing_gets_out(client, pid)


def test_switching_off_lifts_nothing(client, monkeypatch):
    pid = start(client)
    for name in ("SINGLE_FLYER_DEALS", "DEAL_PERMITS"):
        monkeypatch.setattr(config, name, False)
    assert upload(client, "code", code_file()).status_code == 400
    nothing_gets_out(client, pid)


def test_the_screen_asks_for_no_permit_document_and_no_scan_before_approval():
    src = (Path(__file__).parents[1] / "static" / "app.js").read_text(encoding="utf-8")
    assert "'permit-doc'" not in src and "Add a picture of the permit document" not in src and "I scanned our QR code" not in src
    assert "'exempt-doc'" in src and "I read the written confirmation. It covers this advert." in src
