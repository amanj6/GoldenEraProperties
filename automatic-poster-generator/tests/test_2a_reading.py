"""Milestone 2A, Stage 1a (off by default): a deal's details, and the offline path a reading would take.
The reader is a stand-in returning made-up answers, so nothing here shows that a real flyer can be read."""
from __future__ import annotations

import io
import json
import socket
import threading

import httpx
import pytest
from PIL import Image

from app import ai_budget, config, db, deals, flyer_reading as fr, posts
from app.content import deal_facts
from tests.helpers import check_deal, contacts_seen, flyer, settle_permit
from tests.reading_helpers import reply
from tests.test_2a_single_flyer import NAMES, handed_over, named, old_routes_refuse, press, save, start, view

PRICED = [("price", "From AED 1.2 million"), ("plan", "60/40"), ("location", "Dubai Marina"), ("end_date", "31 January 2099")]
TINY = [{"x": 0.97, "y": 0.01, "w": 0.01, "h": 0.01, "mode": "colour", "color": "#101010"}]
SEEN = [*deals.TICKS, "findings"]
WHAT = {"cover": "6% commission", "unsuitable": "more than one offer"}
COVER = [{"x": 0, "y": 0.88, "w": 1, "h": 0.12, "mode": "colour", "color": "#101010"}]


@pytest.fixture(autouse=True)
def _on(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "SINGLE_FLYER_DEALS", True)
    monkeypatch.setattr(config, "FLYER_READING", True)
    monkeypatch.setattr(posts, "downloads_dir", lambda: tmp_path / "Downloads")


@pytest.fixture
def reader(monkeypatch):
    """Set the stand-in's answer (or a function); returns the requests it was given."""
    asked = []

    def use(answer):
        def read(req):
            asked.append(req)
            return answer(req) if callable(answer) else answer
        monkeypatch.setattr(fr, "READER", read)
        return asked
    return use


def look(client, pid):
    r = client.get(f"/api/deals/{pid}/reading-picture")
    assert r.status_code == 200, r.text
    return r.json()


def ask(client, pid, seen=None):
    seen = seen or look(client, pid)
    return client.post(f"/api/deals/{pid}/read", json={"version": seen["version"], "picture": seen["picture"]})


def deal(pid):
    return posts.get(pid)["review"]["deal"]


def cover(client, pid, patches=None):
    p = posts.get(pid)
    r = client.put(f"/api/posts/{pid}", json={"composition": dict(p["composition"], patches=COVER if patches is None else patches), "version": p["version"]})
    assert r.status_code == 200, r.text


# ------------------------------------------------------------------ the whole way

def test_a_reading_fills_in_a_draft_and_a_person_still_does_everything(client, reader):
    asked = reader(reply(*PRICED, conditions=["Selected units only"], permit="seen"))
    pid = start(client)
    assert ask(client, pid).status_code == 200 and len(asked) == 1
    settle_permit(client, pid)
    v = view(client, pid)
    assert (v["project"], v["developer"], v["title"]) == ("Demo Tower", "Sample Developers", "Demo Tower")
    assert v["facts"] == {"location": "Dubai Marina", "price": "From AED 1.2 million", "plan": "60/40", "conditions": "Selected units only"}
    assert v["words"] == deal_facts.caption(v["project"], v["developer"], v["facts"]) and not v["own_words"]
    assert set(v["reading"]["suggested"]) == {"project", "developer", "location", "price", "plan", "conditions"} and v["reading"]["label"] == "Test reading, not AI"
    assert v["offer"]["end"]["date"] == "2099-01-31" and v["reading"]["end_read"] and "offer_end" not in posts.get(pid)["review"]
    r = posts.get(pid)["review"]
    assert not {"checked", "family_checked", "family_verified"} & set(r) and posts.get(pid)["status"] == "draft"
    old_routes_refuse(client, pid)
    for kw in ({"offer_end": None}, {"permit": "yes"}, {"confirmed": []}, {"statement": False}):
        assert press(client, pid, v, **kw).status_code == 400
    p = press(client, pid, v, offer_end={"choice": "date", "date": "2099-01-31"}).json()
    assert p["status"] == "ready" and p["caption"] == v["caption"] and handed_over(client, pid) == {200}
    assert client.post(f"/api/posts/{pid}/save-to-downloads").status_code == 200
    kept = next(posts.downloads_dir().rglob("caption.txt")).read_text(encoding="utf-8").rstrip("\r\n")
    assert kept == v["caption"] + "\n\n" + v["hashtags"] and "From AED 1.2 million" in kept and "Selected units only" in kept


def test_everything_can_be_typed_by_hand_without_any_reader(client):
    pid = named(client)
    v = view(client, pid)
    assert v["details"] and not v["reading"]["available"] and v["words"] == deals.neutral_caption(**{"project": "Demo Tower", "dev": "Sample Developers"})
    assert client.get(f"/api/deals/{pid}/reading-picture").status_code == 400
    assert client.post(f"/api/deals/{pid}/read", json={"version": v["version"], "picture": "x"}).status_code == 400
    assert save(client, pid, facts={"price": "From AED 1.2 million", "conditions": "Selected units only"}).status_code == 200
    v = view(client, pid)
    assert "Price: From AED 1.2 million\nConditions: Selected units only" in v["caption"] and v["reading"]["suggested"] == []
    assert save(client, pid, facts={"price": "1.2 million"}).status_code == 400 and save(client, pid, facts={"offer": "5% commission"}).status_code == 400
    assert save(client, pid, facts="x").status_code == 400 and save(client, pid, facts={"approved": "yes"}).status_code == 400
    assert deal(pid)["facts"]["price"] == "From AED 1.2 million"
    assert save(client, pid, facts={"price": "", "conditions": ""}).status_code == 200 and "facts" not in deal(pid)
    assert view(client, pid)["words"] == deals.neutral_caption("Demo Tower", "Sample Developers") and press(client, pid).status_code == 200


@pytest.mark.parametrize("single,reading", [(True, False), (False, True), (False, False)])
def test_both_switches_are_needed(client, reader, monkeypatch, single, reading):
    asked = reader(reply())
    pid = start(client)
    seen = look(client, pid)
    monkeypatch.setattr(config, "SINGLE_FLYER_DEALS", single)
    monkeypatch.setattr(config, "FLYER_READING", reading)
    assert ask(client, pid, seen).status_code == 400 and client.get(f"/api/deals/{pid}/reading-picture").status_code == 400 and not asked
    v = view(client, pid)
    assert not v["details"] and not v["reading"]["available"] and save(client, pid, facts={"price": "AED 1"}).status_code == 400
    monkeypatch.setattr(config, "SINGLE_FLYER_DEALS", True)
    monkeypatch.setattr(config, "FLYER_READING", True)
    monkeypatch.setattr(config, "PHONE_MODE", True)
    assert not fr.available()


def test_the_delivered_app_has_both_switches_off_and_no_reader():
    import subprocess
    import sys
    code = "from app import config, flyer_reading as f; print(config.SINGLE_FLYER_DEALS, config.FLYER_READING, f.READER, f.on())"
    env = {"PATH": "/usr/bin", "GEP_DATA_DIR": str(config.DATA_DIR)}
    assert subprocess.run([sys.executable, "-B", "-c", code], cwd=config.APP_ROOT, env=env, capture_output=True, text=True).stdout.split() == ["False", "False", "None", "False"]
    env |= {"GEP_SINGLE_FLYER_DEALS": "1", "GEP_FLYER_READING": "1", "GEP_OPENAI_LIVE": "1"}
    assert subprocess.run([sys.executable, "-B", "-c", code], cwd=config.APP_ROOT, env=env, capture_output=True, text=True).stdout.split() == ["True", "True", "None", "True"]


def test_a_reading_opens_no_connection_and_leaves_the_ledger_alone(client, reader, monkeypatch):
    reader(reply(*PRICED))
    pid = start(client)
    before = ai_budget.db_path().exists()

    def refuse(*a, **k):
        raise AssertionError("a connection was attempted")
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", refuse)
    monkeypatch.setattr(socket.socket, "connect", refuse)
    assert ask(client, pid).status_code == 200 and view(client, pid)["reading"]["state"] == "done"
    assert ai_budget.db_path().exists() is before is False
    src = (config.APP_ROOT / "app" / "flyer_reading.py").read_text(encoding="utf-8") + (config.APP_ROOT / "app" / "deals.py").read_text(encoding="utf-8")
    assert not [w for w in ("httpx", "ai_budget", "ai_jobs", "openai_api", "secrets", "api_key") if w in src]


# ------------------------------------------------------------------ the picture that would be read

def test_the_picture_is_exactly_what_was_shown_covered_and_without_hidden_data(client, reader):
    asked = reader(reply())
    im = Image.open(io.BytesIO(flyer(1080, 4)))
    exif = Image.Exif()
    exif[0x010E], exif[0x9286] = "PRIVATE-NOTE", "PRIVATE-NOTE"
    buf = io.BytesIO()
    im.save(buf, "JPEG", exif=exif, comment=b"PRIVATE-NOTE", quality=95)
    assert b"PRIVATE-NOTE" in buf.getvalue()
    pid = client.post("/api/deals", files={"file": ("PRIVATE-NAME.jpg", buf.getvalue(), "image/jpeg")}).json()["id"]
    cover(client, pid)
    seen = look(client, pid)
    assert ask(client, pid, seen).status_code == 200
    pic = asked[0]["image"]
    import base64
    assert base64.b64decode(seen["image"].split(",")[1]) == pic["data"] and pic["sha256"] == seen["picture"]
    sent = Image.open(io.BytesIO(pic["data"]))
    assert not sent.getexif() and not {"comment", "icc_profile", "exif"} & set(sent.info) and b"PRIVATE" not in pic["data"]
    bar = sent.crop((0, int(sent.height * 0.9), sent.width, sent.height)).convert("L")
    assert bar.getextrema()[1] < 40                                          # the covered strip is gone, not hidden
    words = json.dumps({k: v for k, v in asked[0].items() if k != "image"})
    assert set(asked[0]) == {"version", "instructions", "schema", "image", "digest"} and pid not in words and "PRIVATE" not in words
    big = fr.picture({"source_asset": posts.get(client.post("/api/deals", files={"file": ("b.jpg", flyer(3000, 6), "image/jpeg")}).json()["id"])["source"]["asset_id"]})
    assert big["shrunk"] and 3_600 < -(-big["width"] // 32) * -(-big["height"] // 32) <= fr.MAX_PATCHES
    assert sent.format == "PNG" and not seen["shrunk"] and sent.size == (seen["width"], seen["height"]) == im.size          # small print loses nothing


def test_only_the_picture_that_was_looked_at_is_read(client, reader):
    asked = reader(reply())
    pid = start(client)
    seen = look(client, pid)
    assert client.post(f"/api/deals/{pid}/read", json={"version": seen["version"]}).status_code == 409
    assert client.post(f"/api/deals/{pid}/read", json={"version": seen["version"], "picture": "0" * 64}).status_code == 409
    cover(client, pid)
    assert ask(client, pid, seen).status_code == 409
    assert client.post(f"/api/deals/{pid}/read", json={"version": posts.get(pid)["version"], "picture": seen["picture"]}).status_code == 409
    assert not asked and "reading" not in deal(pid) and ask(client, pid).status_code == 200


# ------------------------------------------------------------------ things that happen meanwhile

@pytest.mark.parametrize("what", ["words", "takeover", "cover", "deleted", "restored", "other_editor"])
def test_a_late_answer_never_overwrites_anything(client, reader, what):
    pid, after = start(client), []

    def meanwhile(req):
        if what == "words":
            assert save(client, pid, project="Typed Tower", facts={"price": "AED 9 million"}).status_code == 200
        elif what == "takeover":
            assert save(client, pid).status_code == 200                     # "Fill it in myself"
        elif what == "cover":
            cover(client, pid)
        elif what == "other_editor":
            client.put(f"/api/posts/{pid}", json={"caption": "Mine.", "version": posts.get(pid)["version"]})
        else:
            client.delete(f"/api/posts/{pid}")
            if what == "restored":
                client.post(f"/api/posts/{pid}/restore")
        after.append(posts.get(pid))
        return reply(*PRICED)
    asked = reader(meanwhile)
    r = ask(client, pid)
    assert r.status_code == (404 if what == "deleted" else 409)
    assert posts.get(pid) == after[0]
    if what == "deleted":
        client.post(f"/api/posts/{pid}/restore")
    v = view(client, pid)
    assert not v["reading"]["available"] and not v["reading"]["running"] and len(asked) == 1
    assert save(client, pid, **NAMES).status_code == 200 and (deal(pid).get("reading") or {}).get("state") == "manual"


@pytest.mark.parametrize("answer", [{"status": "incomplete", "text": ""}, {"status": "complete", "text": "SECRET-TEXT"}, None, "raise"])
def test_a_failed_reading_leaves_a_draft_to_fill_in(client, reader, answer):
    def boom(req):
        raise TimeoutError("SECRET-TEXT")
    asked = reader(boom if answer == "raise" else answer)
    pid = start(client)
    r = ask(client, pid)
    assert r.status_code == 200 and "SECRET-TEXT" not in r.text
    v = view(client, pid)
    assert v["reading"]["state"] == "failed" and v["facts"] == {} and v["project"] == "" and "yourself" in v["reading"]["notes"][0]
    assert "SECRET-TEXT" not in json.dumps(posts.get(pid)) and client.get(f"/api/deals/{pid}/reading-picture").status_code == 400
    assert client.post(f"/api/deals/{pid}/read", json={"version": v["version"], "picture": "x"}).status_code == 400 and len(asked) == 1
    assert save(client, pid, **NAMES).status_code == 200 and press(client, pid).status_code == 200


def test_a_stopped_app_never_reads_again_and_leaves_no_dead_end(client, reader):
    class Stopped(BaseException):
        pass

    def stop(req):
        raise Stopped
    asked = reader(stop)
    pid = start(client)
    seen = look(client, pid)
    with pytest.raises(Stopped):
        deals.read(pid, {"version": seen["version"], "picture": seen["picture"]})
    db.reset_connection()
    v = view(client, pid)
    assert v["reading"]["state"] == "asked" and not v["reading"]["running"] and not v["reading"]["available"] and len(asked) == 1
    assert save(client, pid, **NAMES).status_code == 200 and deal(pid)["reading"]["state"] == "manual" and press(client, pid).status_code == 200


def test_two_presses_at_the_same_moment_read_once(client, reader):
    gate = threading.Event()

    def slow(req):
        gate.wait(10)
        return reply(*PRICED)
    asked = reader(slow)
    pid = start(client)
    seen = look(client, pid)
    codes = []
    ts = [threading.Thread(target=lambda: codes.append(ask(client, pid, seen).status_code)) for _ in range(3)]
    [t.start() for t in ts]
    [t.join(1) for t in ts]
    assert view(client, pid)["reading"]["running"]                           # nothing else waits for the reading
    gate.set()
    [t.join(20) for t in ts]
    assert sorted(codes) == [200, 409, 409] and len(asked) == 1 and deal(pid)["facts"]["plan"] == "60/40"


def test_the_same_flyer_is_never_read_twice(client, reader):
    asked = reader(reply(*PRICED))
    pid = start(client)
    assert ask(client, pid).status_code == 200
    again, copy = start(client), client.post(f"/api/posts/{pid}/duplicate").json()["id"]
    client.delete(f"/api/posts/{pid}")
    for x in (again, copy, start(client)):
        assert not view(client, x)["reading"]["available"] and client.get(f"/api/deals/{x}/reading-picture").status_code == 400
        assert client.post(f"/api/deals/{x}/read", json={"version": posts.get(x)["version"], "picture": "x"}).status_code == 400
    assert len(asked) == 1 and ask(client, start(client, seed=2)).status_code == 200


def test_an_original_replaced_during_the_reading_is_noticed(client, reader):
    pid = start(client)
    raw = config.DATA_DIR / "originals" / f"upload_{deal(pid)['asset_id']}.bin"

    def swap(req):
        raw.write_bytes(flyer(1080, 8))
        return reply(*PRICED)
    reader(swap)
    ask(client, pid)
    assert deal(pid)["reading"]["state"] == "failed" and "facts" not in deal(pid) and press(client, pid).status_code == 400


# ------------------------------------------------------------------ a person's words come first

def test_typed_words_are_kept_and_the_difference_is_shown(client, reader):
    reader(reply(*PRICED))
    pid = start(client)
    save(client, pid, project="Typed Tower", facts={"price": "AED 2 million"}, offer_end={"choice": "date", "date": "2099-06-01"})
    assert ask(client, pid).status_code == 200
    v = view(client, pid)
    notes = " ".join(v["reading"]["notes"])
    assert v["project"] == "Typed Tower" and v["facts"]["price"] == "AED 2 million" and v["offer"]["end"]["date"] == "2099-06-01" and not v["reading"]["end_read"]
    assert "Demo Tower" in notes and "From AED 1.2 million" in notes and "31 January 2099" in notes and set(v["reading"]["suggested"]) == {"developer", "plan", "location"}
    save(client, pid, facts={"plan": "50/50"})
    assert "plan" not in deal(pid)["suggested"] and "location" in deal(pid)["suggested"]


def test_a_caption_that_disagrees_with_the_details_is_held_everywhere(client):
    pid = named(client)
    save(client, pid, facts={"price": "From AED 1.2 million", "conditions": "Selected units only"}, caption="Demo Tower, now from AED 1.1 million. Selected units only.")
    v = view(client, pid)
    assert v["hold"]["code"] == "differs" and "AED 1.1 million" in v["hold"]["reason"] and v["own_words"]
    assert press(client, pid, v).status_code == 400
    old_routes_refuse(client, pid)
    copy = client.post(f"/api/posts/{pid}/duplicate").json()["id"]
    assert posts.clearance_hold(posts.get(copy))["code"] == "differs"
    assert save(client, pid, app_words=True, caption=v["words"]).status_code == 200
    settle_permit(client, pid)
    v = view(client, pid)
    assert "From AED 1.2 million" in v["caption"] and "1.1" not in v["caption"] and press(client, pid, v).status_code == 200
    p = posts.get(pid)
    client.put(f"/api/posts/{pid}", json={"caption": "Demo Tower for AED 900,000", "version": p["version"]})       # the older editor
    assert posts.get(pid)["status"] == "draft" and posts.clearance_hold(posts.get(pid))["code"] == "differs" and 200 not in handed_over(client, pid)


# ------------------------------------------------------------------ flyers for agents, or not one offer

@pytest.mark.parametrize("answer,code", [(reply(*PRICED, agent_wording=["6% commission"], contacts=["phone"]), "cover"), (reply(kind="several_offers"), "unsuitable")])
def test_an_unsuitable_flyer_stays_unfinished_until_it_is_corrected(client, reader, answer, code):
    reader(answer)
    pid = start(client)
    ask(client, pid)
    save(client, pid, **NAMES)
    settle_permit(client, pid)
    v = view(client, pid)
    assert v["reading"]["attention"] == v["hold"]["code"] == code and v["attention_reason"] and "commission" not in v["caption"]
    assert press(client, pid, v).status_code == 400 and posts.get(pid)["status"] == "draft"
    old_routes_refuse(client, pid)
    copy = client.post(f"/api/posts/{pid}/duplicate").json()["id"]
    assert posts.clearance_hold(posts.get(copy))["code"] == code
    assert not v["attention_open"] and press(client, pid, v, confirmed=SEEN).status_code == 400     # nothing was corrected yet
    cover(client, pid, TINY)                                                 # a cover is no proof that the finding is gone
    v = view(client, pid)
    assert v["reading"]["attention"] == v["hold"]["code"] == code and v["attention_open"] and WHAT[code] in v["findings"]
    r = press(client, pid, v)                                                # the general ticks do not answer it either
    assert r.status_code == 400 and "noticed" in r.json()["detail"] and posts.get(pid)["status"] == "draft"
    old_routes_refuse(client, pid)
    copy = client.post(f"/api/posts/{pid}/duplicate").json()["id"]
    assert posts.clearance_hold(posts.get(copy))["code"] == code and 200 not in handed_over(client, copy)
    assert press(client, pid, v, confirmed=SEEN).status_code == 200          # a person looked at this very advert
    assert not posts.clearance_hold(posts.get(pid)) and handed_over(client, pid) == {200} and view(client, pid)["reading"]["attention"] is None
    assert WHAT[code] in view(client, pid)["findings"]                       # what was noticed stays on record
    copy = client.post(f"/api/posts/{pid}/duplicate").json()["id"]           # an answer never travels with a copy
    assert posts.clearance_hold(posts.get(copy))["code"] == code
    cover(client, pid, COVER)                                                # other artwork: asked again
    assert posts.clearance_hold(posts.get(pid))["code"] == code and press(client, pid).status_code == 400 and 200 not in handed_over(client, pid)
    assert press(client, pid, v, confirmed=SEEN).status_code == 409          # nor does an answer from the earlier page count
    cover(client, pid, [])                                                   # taking the cover off again
    assert press(client, pid, confirmed=SEEN).status_code == 400 and posts.clearance_hold(posts.get(pid))["code"] == code


def test_covers_from_before_the_reading_do_not_answer_what_it_found(client, reader):
    reader(reply(agent_wording=["6% commission"]))
    pid = start(client)
    cover(client, pid)
    ask(client, pid)
    assert posts.clearance_hold(posts.get(pid))["code"] == "cover"
    extra = {"x": 0.1, "y": 0.3, "w": 0.2, "h": 0.1}
    moved, inside = dict(COVER[0], y=0.8, h=0.1), {"x": 0.2, "y": 0.9, "w": 0.1, "h": 0.05}
    for still in ([moved], [extra], COVER + [inside], [dict(COVER[0], color="#222222")], [dict(COVER[0], x=0.0, w=1.0)], COVER + [dict(extra, w=0)]):
        cover(client, pid, still)
        assert posts.clearance_hold(posts.get(pid))["code"] == "cover" and not view(client, pid)["attention_open"], still
        assert press(client, pid, confirmed=SEEN).status_code == 400, still
    for enough in (COVER + [extra], [dict(COVER[0], y=0.7, h=0.3)]):
        cover(client, pid, enough)
        v = view(client, pid)                                                # it may be answered now, but it is not answered
        assert v["reading"]["attention"] == "cover" and v["attention_open"] and posts.clearance_hold(posts.get(pid))["code"] == "cover"
    p = posts.get(pid)
    for cut, gone in ((0.95, False), (0.85, True)):                         # cutting deeper than the old cover hides it too
        a = posts.artwork(dict(p["composition"], patches=[], cut_bottom=cut))
        assert posts._hides_more(posts.artwork({"patches": COVER}), a) is gone


def test_a_wrong_warning_can_be_answered_with_every_usual_check(client, reader):
    reader(reply(*PRICED, agent_wording=["6% commission"]))
    pid = start(client)
    ask(client, pid)
    assert client.post(f"/api/deals/{pid}/usual-steps", json={"version": posts.get(pid)["version"]}).status_code == 200
    assert posts.clearance_hold(posts.get(pid))["code"] == "cover" and "facts" not in deal(pid)
    p = posts.get(pid)
    from app.content.checks import checklist_for
    ids = [i["id"] for i in checklist_for(p, db.get_settings())]
    assert client.post(f"/api/posts/{pid}/approve", json={"checked": ids, "version": p["version"], "contacts_token": contacts_seen()}).status_code >= 400
    assert "findings" in ids and check_deal(client, pid, checked=[i for i in ids if i != "findings"]).status_code == 400
    assert check_deal(client, pid, checked=[i for i in ids if i != "broker_lines"]).status_code == 400 and posts.clearance_hold(posts.get(pid))["code"] == "cover"
    assert check_deal(client, pid, offer_end={"choice": "unsure"}).status_code == 200 and "attention" in deal(pid)
    assert check_deal(client, pid).status_code == 200 and not posts.clearance_hold(posts.get(pid))
    q = posts.get(pid)
    client.put(f"/api/posts/{pid}", json={"caption": "Demo Tower by Sample Developers. Ask us.", "version": q["version"]})
    assert posts.clearance_hold(posts.get(pid))["code"] == "cover"           # the answer was for the earlier content only
    assert check_deal(client, pid).status_code == 200 and not posts.clearance_hold(posts.get(pid))
    p = posts.get(pid)
    r = client.post(f"/api/posts/{pid}/approve", json={"checked": ids, "version": p["version"], "contacts_token": contacts_seen()})
    assert r.status_code == 200 and handed_over(client, pid) == {200}


@pytest.mark.parametrize("answer,code", [(reply(agent_wording=["6% commission"]), "cover"), (reply(kind="several_offers"), "unsuitable"), (reply(kind="not_an_offer", contacts=["phone"]), "unsuitable")])
def test_the_usual_steps_ask_for_the_finding_by_name(client, reader, answer, code):
    reader(answer)
    pid = start(client)
    ask(client, pid)
    save(client, pid, **NAMES)
    cover(client, pid, TINY)
    assert client.post(f"/api/deals/{pid}/usual-steps", json={"version": posts.get(pid)["version"]}).status_code == 200
    from app.content.checks import checklist_for
    items = {i["id"]: i["text"] for i in checklist_for(posts.get(pid), db.get_settings())}
    kind = "one clear property offer" if code == "unsuitable" else "6% commission"
    assert kind in items["findings"] and ("a phone number" in items["findings"]) is ("phone" in answer["text"])
    r = check_deal(client, pid, checked=[i for i in items if i != "findings"])
    assert r.status_code == 400 and posts.clearance_hold(posts.get(pid))["code"] == code and 200 not in handed_over(client, pid)
    assert check_deal(client, pid).status_code == 200 and not posts.clearance_hold(posts.get(pid))
    cover(client, pid, COVER)
    assert posts.clearance_hold(posts.get(pid))["code"] == code


def test_deleting_and_restoring_answers_nothing(client, reader):
    reader(reply(*PRICED, agent_wording=["6% commission"]))
    pid = start(client)
    ask(client, pid)
    cover(client, pid)
    v = view(client, pid)
    client.delete(f"/api/posts/{pid}")
    assert press(client, pid, v, confirmed=SEEN).status_code == 404
    client.post(f"/api/posts/{pid}/restore")
    assert press(client, pid, v, confirmed=SEEN).status_code == 409 and posts.clearance_hold(posts.get(pid))["code"] == "cover"
    assert press(client, pid, confirmed=SEEN).status_code == 200


def test_uploading_the_same_flyer_again_keeps_the_warning(client, reader):
    reader(reply(*PRICED, agent_wording=["6% commission"]))
    pid = start(client)
    ask(client, pid)
    client.delete(f"/api/posts/{pid}")
    again, other = named(client), named(client, seed=2)
    assert posts.clearance_hold(posts.get(again))["code"] == "cover" and "6% commission" in view(client, again)["findings"] and press(client, again).status_code == 400
    assert "attention" not in deal(other) and press(client, other).status_code == 200


def test_other_deals_of_the_same_flyer_get_the_warning_too(client, reader):
    reader(reply(*PRICED, agent_wording=["6% commission"]))
    pid, waiting, approved, posted, other = start(client), named(client), named(client), named(client), named(client, seed=2)
    for x in (approved, posted, other):
        assert press(client, x).status_code == 200
    assert client.post(f"/api/posts/{posted}/posted", json={}).status_code == 200
    copy = client.post(f"/api/posts/{waiting}/duplicate").json()["id"]
    gone = named(client)
    client.delete(f"/api/posts/{gone}")
    before = posts.get(posted)
    page = view(client, waiting)
    assert ask(client, pid).status_code == 200
    client.post(f"/api/posts/{gone}/restore")
    for x in (pid, waiting, approved, copy, gone):
        assert posts.clearance_hold(posts.get(x))["code"] == "cover" and 200 not in handed_over(client, x), x
    assert press(client, waiting, page).status_code == 409
    assert posts.get(posted) == before and not posts.clearance_hold(posts.get(other)) and posts.get(other)["status"] == "ready"


def test_posts_without_a_finding_are_asked_nothing_new(client):
    from app.content.checks import checklist_for
    pid = named(client)
    v = view(client, pid)
    assert v["findings"] is None and "findings" not in [i["id"] for i in checklist_for(posts.get(pid), db.get_settings())]
    plain = client.post("/api/posts", json={"kind": "custom", "title": "Plain", "composition": {"layout": "headline", "headline": "Hello"}, "caption": "Up to AED 1.2 million"}).json()
    assert "findings" not in [i["id"] for i in checklist_for(posts.get(plain["id"]), db.get_settings())]
    assert (posts.clearance_hold(posts.get(plain["id"])) or {}).get("code") not in ("differs", "cover", "unsuitable")


def test_changed_meaning_is_held_on_every_route_and_the_button_mends_it(client):
    pid = named(client)
    save(client, pid, facts={"location": "Dubai Marina", "price": "From AED 1.2 million", "offer": "4% DLD fee waiver"})
    for words in ("Up to AED 1.2 million", "Demo Tower. 4% rental yield", "Demo Tower, Downtown Dubai"):
        assert save(client, pid, caption=words).status_code == 200
        v = view(client, pid)
        assert v["hold"]["code"] == "differs" and press(client, pid, v).status_code == 400
        old_routes_refuse(client, pid)
        copy = client.post(f"/api/posts/{pid}/duplicate").json()["id"]
        assert posts.clearance_hold(posts.get(copy))["code"] == "differs"
    save(client, pid, caption="Demo Tower, last day today")                  # the 1B deadline rule still applies beside this one
    assert view(client, pid)["hold"] and press(client, pid).status_code == 400
    assert save(client, pid, app_words=True).status_code == 200 and not view(client, pid)["own_words"] and press(client, pid).status_code == 200


def test_the_answered_end_date_must_match_the_printed_one(client):
    pid = named(client)
    save(client, pid, facts={"price": "From AED 1.2 million", "conditions": "Offer ends 31 January 2099"})
    for end in ({"choice": "date", "date": "2099-06-01"}, {"choice": "none"}):
        r = press(client, pid, offer_end=end)
        assert r.status_code == 400 and posts.get(pid)["status"] == "draft", end
    assert press(client, pid, offer_end={"choice": "date", "date": "2099-01-31"}).status_code == 200


# ------------------------------------------------------------------ 1B and PR #16 rules around it

def test_a_reading_never_answers_a_permit_or_expiry_doubt(client, reader):
    reader(reply(*PRICED, permit="none_seen"))
    pid = start(client)
    save(client, pid, permit="unsure", offer_end={"choice": "unsure"})
    assert ask(client, pid).status_code == 200
    assert deal(pid)["unsure"] == {"permit": True, "expiry": True} and posts.clearance_hold(posts.get(pid))["code"] == "unsure"


def test_a_screen_from_before_the_reading_approves_nothing(client, reader):
    reader(reply(*PRICED))
    pid = named(client)
    v = view(client, pid)
    ask(client, pid)
    assert press(client, pid, v).status_code == 409 and save(client, pid).status_code == 200
    assert client.post(f"/api/deals/{pid}/save", json={"version": v["version"], "facts": {"price": "AED 5"}}).status_code == 409


def test_only_an_unapproved_deal_can_be_read(client, reader):
    asked = reader(reply(*PRICED))
    pid = named(client)
    assert press(client, pid).status_code == 200
    before = posts.get(pid)
    assert ask(client, pid, {"version": before["version"], "picture": "x"}).status_code == 400 and posts.get(pid) == before and not asked


def test_a_copy_keeps_the_details_and_the_notes_but_no_approval(client, reader):
    reader(reply(("price", "AED 1 million"), ("price", "AED 2 million"), ("plan", "60/40")))
    pid = start(client)
    ask(client, pid)
    assert press(client, pid).status_code == 200
    copy = client.post(f"/api/posts/{pid}/duplicate").json()["id"]
    v = view(client, copy)
    assert v["facts"] == {"plan": "60/40"} and "AED 2 million" in v["reading"]["notes"][0] and v["status"] == "draft" and not v["own_words"]
    old_routes_refuse(client, copy)


def test_requests_cannot_write_details_or_a_reading(client):
    pid = named(client)
    forged = {"deal": dict(deal(pid), facts={"price": "AED 1"}, reading={"state": "done"}, attention={}, suggested=["price"])}
    client.put(f"/api/posts/{pid}", json={"review": forged, "version": posts.get(pid)["version"]})
    save(client, pid, reading={"state": "done"}, attention=None, suggested=["project"], project="Demo Tower 2")
    assert not {"facts", "reading", "attention", "suggested"} & set(deal(pid))


def test_deals_approved_before_the_permit_rule_wait_for_a_permit(client, monkeypatch):
    """Changed on 23 Dec 2026: a deal approved without our own permit is kept, but not handed over until it has one."""
    monkeypatch.setattr(config, "FLYER_READING", False)
    pid = named(client)
    assert press(client, pid).status_code == 200
    p = posts.get(pid)
    r = dict(p["review"], deal={k: v for k, v in p["review"]["deal"].items() if k not in ("permit", "permit_rule")})
    db.update("posts", "id", pid, {"review": r, "composition": {k: v for k, v in p["composition"].items() if k != "permit"}})
    assert posts.clearance_hold(posts.get(pid))["code"] == "permit" and 200 not in handed_over(client, pid)
    assert posts.get(pid)["status"] == "ready" and posts.get(pid)["export_file"]      # nothing was thrown away


def test_details_survive_switching_off_and_are_part_of_what_was_checked(client, monkeypatch):
    pid = named(client)
    save(client, pid, facts={"price": "AED 1.2 million"})
    assert press(client, pid).status_code == 200
    monkeypatch.setattr(config, "FLYER_READING", False)
    v = view(client, pid)
    assert v["details"] and v["facts"] == {"price": "AED 1.2 million"} and not posts.clearance_hold(posts.get(pid))
    p = posts.get(pid)
    p["review"]["deal"]["facts"]["price"] = "AED 1.3 million"
    assert posts.clearance_fp(p) != posts.get(pid)["review"]["family_cfp"]


def test_the_phone_and_syncing_keep_the_details_and_what_was_noticed(client, reader, tmp_path, monkeypatch):
    from tests.test_sync import Devices, phone_call, sync_now
    reader(reply(*PRICED, agent_wording=["6% commission"]))
    pid = start(client)
    ask(client, pid)
    fine = named(client, seed=2)
    save(client, fine, facts={"price": "From AED 1 million"})
    assert press(client, fine).status_code == 200
    dev = Devices(tmp_path, monkeypatch)
    monkeypatch.setattr(config, "SINGLE_FLYER_DEALS", False)
    monkeypatch.setattr(config, "FLYER_READING", False)
    sync_now(dev, client)
    dev.as_phone()
    code, v = phone_call("GET", f"/api/deals/{pid}")
    assert code == 200 and v["facts"]["price"] == "From AED 1.2 million" and not v["reading"]["available"]
    assert posts.clearance_hold(posts.get(pid))["code"] == "cover" and not posts.clearance_hold(posts.get(fine))
    assert phone_call("GET", f"/api/deals/{pid}/reading-picture")[0] == 400
    assert phone_call("POST", f"/api/deals/{pid}/save", {"version": v["version"], "facts": {"price": "From AED 1.4 million"}})[0] == 200
    sync_now(dev, client)
    assert deal(pid)["facts"]["price"] == "From AED 1.4 million" and posts.clearance_hold(posts.get(pid))["code"] == "cover"
    assert posts.get(fine)["status"] == "ready" and not posts.clearance_hold(posts.get(fine))
