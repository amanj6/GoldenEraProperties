"""Milestone 1B, final correction: the public contact details a person looked at (phone, email, website,
confirmed WhatsApp) must still be the ones in use at Keep, at final approval and at Try again, in Today and on
the individual check screen. Another way of writing the same details, and other settings, change nothing."""
from __future__ import annotations

import json

import pytest

from app import db, posts, sync, today
from tests.helpers import approve_shown, carousel_comp, check_deal, comp_for, opened, six_ideas
from tests.test_1b_expiry import deal, ends, releases

WA_OLD, WA_NEW = "+971 500 000 000", "+971 500 000 111"


def put(client, **vals):
    assert client.put("/api/settings", json=vals).status_code == 200


def whatsapp(client, number):
    put(client, whatsapp=number)
    if number:
        put(client, whatsapp_confirm=number)


CHANGES = {
    "phone": lambda c: put(c, phone="+971 4 000 0000"),
    "email": lambda c: put(c, email="new@example.test"),
    "website": lambda c: put(c, website="https://new.example.test"),
    "whatsapp": lambda c: whatsapp(c, WA_NEW),
    "whatsapp removed": lambda c: whatsapp(c, ""),
}


def same_details_written_differently(client):
    s = db.get_settings()
    put(client, phone=s["phone"].replace(" ", "-"), email=s["email"].upper(), website=s["website"].replace("https://", "www.") + "/",
        whatsapp="00971 500-000-000")


def other_settings(client):
    put(client, orn="12345", audience_notes="Families", preferred_areas=["Dubai Marina"], news_fresh_days=9)


HARMLESS = {"format": same_details_written_differently, "other settings": other_settings}


@pytest.fixture
def wa(client):
    whatsapp(client, WA_OLD)
    return client


def make(client, comp=None, **kw):
    return client.post("/api/posts", json={"title": "Post", "category": "education", "caption": "Ask us for a clear explanation.",
                                           "composition": comp or comp_for("editorial")} | kw).json()["id"]


def ordinary(client):
    return make(client)


def swipe(client):
    return make(client, carousel_comp(3))


def developer(client):
    pid = deal(client)
    assert check_deal(client, pid, **ends()).status_code == 200
    return pid


KINDS = {"ordinary": ordinary, "swipe": swipe, "deal": developer}


def add(client, pid):
    return client.post(f"/api/today/add/{pid}").json()["item_id"]


def keep(client, item, **kw):
    return client.post(f"/api/today/items/{item}/decide",
                       json={"decision": "keep", "seen_all": True, "review_token": opened(client, item)} | kw)


def page(client):
    return client.get("/api/today").json()


def row(client, item):
    return next(i for i in page(client)["batch"]["items"] if i["id"] == item)


def status(pid):
    return posts.get(pid)["status"]


def download(client, pid):
    return client.get(f"/api/posts/{pid}/download?token={posts.release_token(posts.get(pid))}").status_code


def refused_then_looked_at_again(client, pid, item):
    """Nothing was approved; the post asks for a new look; one new look and Keep is enough."""
    assert status(pid) == "draft" and download(client, pid) == 400
    v = row(client, item)
    assert v["decision"] is None and not v.get("eligible") and "look at it again" in v["note"]
    assert not v["seen_all"]
    assert keep(client, item).status_code == 200
    approve_shown(client)
    assert status(pid) == "ready" and download(client, pid) == 200


# ------------------------------------------------------------------ Today

@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("what", CHANGES)
def test_contacts_changed_after_keep_before_the_approval_page(wa, what, kind):
    pid = KINDS[kind](wa)
    item = add(wa, pid)
    assert keep(wa, item).status_code == 200
    CHANGES[what](wa)
    assert "contact details" in row(wa, item)["note"]
    approve_shown(wa)
    refused_then_looked_at_again(wa, pid, item)


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("what", CHANGES)
def test_contacts_changed_while_the_approval_page_is_open(wa, what, kind):
    pid = KINDS[kind](wa)
    item = add(wa, pid)
    keep(wa, item)
    old_page = page(wa)
    CHANGES[what](wa)
    r = approve_shown(wa, old_page).json()["batch"]["result"]
    assert r["changed"] == [item] and r["approved"] == []
    refused_then_looked_at_again(wa, pid, item)
    caption = posts.get(pid)["caption"]
    assert "971500000000" not in caption or not what.startswith("whatsapp")


def test_an_approval_page_from_before_the_change_is_refused_even_after_a_new_keep(wa):
    pid = ordinary(wa)
    item = add(wa, pid)
    keep(wa, item)
    old_page = page(wa)
    CHANGES["phone"](wa)
    keep(wa, item)                                        # kept again elsewhere, with the new number
    assert approve_shown(wa, old_page).json()["batch"]["result"]["changed"] == [item]
    assert status(pid) == "draft"


@pytest.mark.parametrize("what", CHANGES)
def test_try_again_after_a_failure_does_not_use_changed_contacts(wa, monkeypatch, what):
    pid = ordinary(wa)
    item = add(wa, pid)
    keep(wa, item)
    real = posts.render_export
    monkeypatch.setattr(posts, "render_export", lambda *a: (_ for _ in ()).throw(OSError("disk full")))
    assert approve_shown(wa).json()["batch"]["result"]["failed"] == [item]
    monkeypatch.setattr(posts, "render_export", real)
    CHANGES[what](wa)
    r = wa.post("/api/today/approve", json={"retry": [item]}).json()["batch"]["result"]
    assert r["changed"] == [item] and r["approved"] == []
    refused_then_looked_at_again(wa, pid, item)


@pytest.mark.parametrize("before,after", [(WA_OLD, WA_NEW), (WA_OLD, ""), ("", WA_NEW)])
def test_today_renewed_caption_matches_copy_after_whatsapp_change(client, before, after):
    """Show the new contact destination when reviewing an out-of-date Ready post."""
    whatsapp(client, before)
    pid = ordinary(client)
    item = add(client, pid)
    assert keep(client, item).status_code == 200
    assert approve_shown(client).json()["batch"]["result"]["approved"] == [item]
    whatsapp(client, after)
    assert download(client, pid) == 400
    info = client.post(f"/api/today/items/{item}/open").json()
    assert info["item"]["fresh"] == "stale_contacts"
    preview = info["post"]["caption_final"]
    assert "wa.me/971500000000" not in preview
    assert ("wa.me/971500000111" in preview) == bool(after)
    result = client.post(f"/api/today/items/{item}/decide",
                         json={"decision": "keep", "review_token": info["review_token"], "seen_all": True})
    assert result.status_code == 200
    assert approve_shown(client).json()["batch"]["result"]["approved"] == [item]
    token = posts.release_token(posts.get(pid))
    copied = client.get(f"/api/posts/{pid}/caption?token={token}")
    assert copied.status_code == 200 and copied.json()["text"] == preview


@pytest.mark.parametrize("what", CHANGES)
def test_a_ready_post_kept_again_is_held_when_contacts_change_once_more(wa, what):
    pid = ordinary(wa)
    item = add(wa, pid)
    keep(wa, item)
    approve_shown(wa)
    put(wa, phone="+971 4 111 1111")                      # Ready, but out of date: looked at and kept again
    assert keep(wa, item).status_code == 200
    old_page = page(wa)
    CHANGES[what](wa)
    before = posts.get(pid)
    approve_shown(wa, old_page)
    assert posts.get(pid)["version"] == before["version"] and download(wa, pid) == 400
    assert keep(wa, item).status_code == 200
    approve_shown(wa)
    assert download(wa, pid) == 200


def test_only_unapproved_posts_are_asked_about_and_one_day_is_not_lost(wa):
    today.prepare(make_ideas=six_ideas)
    ids = [i["id"] for i in page(wa)["batch"]["items"]][1:3]
    keep(wa, ids[0])
    approve_shown(wa)
    done = posts.get(row(wa, ids[0])["post_id"])
    wa.post(f"/api/posts/{done['id']}/posted", json={})
    history = posts.get(done["id"])
    file_before = wa.get(f"/api/posts/{done['id']}/download?token={posts.release_token(history)}").content
    keep(wa, ids[1])
    CHANGES["phone"](wa)
    assert row(wa, ids[0])["decision"] == "keep" and row(wa, ids[1])["decision"] is None
    approve_shown(wa)
    after = posts.get(done["id"])
    assert after == history
    assert wa.get(f"/api/posts/{done['id']}/download?token={posts.release_token(after)}").content == file_before


@pytest.mark.parametrize("how", HARMLESS)
@pytest.mark.parametrize("kind", KINDS)
def test_same_details_and_other_settings_need_no_new_look(wa, monkeypatch, how, kind):
    change = HARMLESS[how]
    pid = KINDS[kind](wa)
    item = add(wa, pid)
    token = opened(wa, item)
    if how == "format":                                   # (the ORN is drawn on the poster, so before Keep it counts)
        change(wa)
    assert keep(wa, item, review_token=token).status_code == 200
    change(wa)
    old_page = page(wa)
    put(wa, phone=db.get_settings()["phone"].replace("-", " "), customer_questions="Fees?")
    real = posts.render_export
    monkeypatch.setattr(posts, "render_export", lambda *a: (_ for _ in ()).throw(OSError("disk full")))
    assert approve_shown(wa, old_page).json()["batch"]["result"]["failed"] == [item]
    monkeypatch.setattr(posts, "render_export", real)
    change(wa)
    assert wa.post("/api/today/approve", json={"retry": [item]}).json()["batch"]["result"]["approved"] == [item]
    assert status(pid) == "ready" and download(wa, pid) == 200


def test_a_keep_without_recorded_contacts_needs_a_new_look(wa):
    """A post kept by the version before this correction: which contacts were seen is unknown."""
    pid = ordinary(wa)
    item = add(wa, pid)
    keep(wa, item)
    b = db.get_settings()[today.KEY]
    b["items"][0].pop("kept_contacts", None)
    b["items"][0]["seen_key"] = b["items"][0]["seen_key"].rsplit(":", 1)[0]
    db.set_settings({today.KEY: b})
    approve_shown(wa)
    refused_then_looked_at_again(wa, pid, item)


# ------------------------------------------------------------------ the individual check screen

def screen(client, pid):
    """What the check screen holds after it was opened."""
    cl = client.get(f"/api/posts/{pid}/checklist").json()
    return {"checked": [i["id"] for i in cl["items"]], "version": client.get(f"/api/posts/{pid}").json()["version"],
            "contacts_token": cl.get("contacts_token")}


def press(client, pid, body):
    return client.post(f"/api/posts/{pid}/approve", json=body)


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("what", CHANGES)
def test_individual_approval_from_a_screen_with_old_contacts_is_refused(wa, what, kind):
    pid = KINDS[kind](wa)
    old = screen(wa, pid)
    CHANGES[what](wa)
    r = press(wa, pid, old)
    assert r.status_code == 409 and "contact details" in r.json()["detail"]
    assert status(pid) == "draft" and download(wa, pid) == 400
    assert press(wa, pid, screen(wa, pid)).status_code == 200
    assert set(releases(wa, pid, posts.release_token(posts.get(pid))).values()) == {200}


@pytest.mark.parametrize("token", [None, "", "made-up", 7, False, {}])
def test_individual_approval_must_say_which_contacts_were_seen(wa, token):
    pid = ordinary(wa)
    assert press(wa, pid, screen(wa, pid) | {"contacts_token": token}).status_code == 409
    body = screen(wa, pid)
    body.pop("contacts_token")
    assert press(wa, pid, body).status_code == 409
    assert status(pid) == "draft"


def test_individual_approval_tried_again_after_a_failure(wa, monkeypatch):
    pid = ordinary(wa)
    old = screen(wa, pid)
    real = posts.render_export
    monkeypatch.setattr(posts, "render_export", lambda *a: (_ for _ in ()).throw(posts.NotReady("disk full")))
    assert press(wa, pid, old).status_code == 400
    monkeypatch.setattr(posts, "render_export", real)
    CHANGES["whatsapp"](wa)
    assert press(wa, pid, old).status_code == 409 and status(pid) == "draft"


@pytest.mark.parametrize("how", HARMLESS)
@pytest.mark.parametrize("kind", KINDS)
def test_individual_approval_ignores_harmless_changes(wa, how, kind):
    pid = KINDS[kind](wa)
    old = screen(wa, pid)
    HARMLESS[how](wa)
    assert press(wa, pid, old).status_code == 200 and download(wa, pid) == 200


# ------------------------------------------------------------------ a check made on the phone

@pytest.mark.parametrize("changed", [True, False])
def test_a_phone_approval_with_old_contacts_is_not_offered_on_the_laptop(wa, changed):
    pid = ordinary(wa)

    def raw():
        with db.tx() as c:
            r = c.execute("SELECT * FROM posts WHERE id=?", (pid,)).fetchone()
        return dict(r)
    draft = raw()
    assert press(wa, pid, screen(wa, pid)).status_code == 200
    review = json.loads(raw()["review"]) | {"export_files": None}
    phone = dict(raw(), export_file=None, review=json.dumps(review))
    with db.tx() as c:
        c.execute(f"UPDATE posts SET {','.join(k + '=?' for k in draft)} WHERE id=?", [*draft.values(), pid])
    if changed:
        CHANGES["phone"](wa)
    sync.apply_push("push-contacts", [{"table": "posts", "key": pid, "base": draft, "phone": phone}], {})
    assert download(wa, pid) == (400 if changed else 200)
    assert bool(posts.get(pid)["export_file"]) is not changed
