"""R1 correction B1: WhatsApp wording, links and QR codes appear only for the company number the
family has confirmed once in Settings. Without a confirmed, valid number every invitation says
"on Instagram" only. All numbers here are synthetic test values."""
from __future__ import annotations

import io
import zipfile

import pytest
from PIL import Image

from app import db, posts
from app.render import engine
from tests.helpers import carousel_comp, comp_for, contacts_seen

A = "+971 50 111 2222"          # stands in for the company WhatsApp number
A_DIGITS = "971501112222"
A_OTHER_FORMAT = "00971 (50) 111-2222"
B = "+971 55 333 4444"
PHONE = "+971 50 150 8601"      # the public phone: never used for WhatsApp
IG_ONLY = "on Instagram and we will get back to you."
IG_OR_WA = "on Instagram or WhatsApp and we will get back to you."


def put(client, **body):
    r = client.put("/api/settings", json=body)
    return r


def status(client) -> dict:
    return client.get("/api/status").json()["settings"]


def confirm(client, number=A):
    r = put(client, whatsapp_confirm=number)
    assert r.status_code == 200, r.text
    return r.json()


def make(client, comp, caption="Our words.\n#dubai") -> dict:
    r = client.post("/api/posts", json={"kind": "create", "title": "T", "composition": comp, "caption": caption})
    assert r.status_code == 200, r.text
    return r.json()


def approve(client, pid) -> dict:
    cl = client.get(f"/api/posts/{pid}/checklist").json()
    r = client.post(f"/api/posts/{pid}/approve", json={"contacts_token": contacts_seen(), "checked": [i["id"] for i in cl["items"]], "version": client.get(f"/api/posts/{pid}").json()["version"]})
    assert r.status_code == 200, r.text
    return r.json()


def wa_qrs(comp, settings) -> list:
    n = len(comp.get("slides") or [None])
    infos = [engine.render_slide(comp, i, settings)[1] for i in range(n)] if comp.get("slides") \
        else [engine.render(comp, settings)[1]]
    return [q for info in infos for q in info["qr"] if q["kind"] == "qr:whatsapp"]


# ------------------------------------------------------------------ engine rules

@pytest.mark.parametrize("raw, conf, want", [
    ("", "", "absent"),
    ("12345", "12345", "invalid"),                       # too short
    ("0501112222", "0501112222", "invalid"),             # local format: wa.me cannot open it
    ("1234567890123456", "1234567890123456", "invalid"), # 16 digits
    ("call us", "", "invalid"),
    (A, "", "unconfirmed"),
    (A, "971559999999", "unconfirmed"),                  # confirmation belongs to another number
    (A, A_DIGITS, "confirmed"),
    (A_OTHER_FORMAT, A_DIGITS, "confirmed"),             # same number, other formatting
])
def test_whatsapp_status(raw, conf, want):
    s = {"whatsapp": raw, "whatsapp_confirmed": conf, "phone": PHONE}
    assert engine.whatsapp_status(s) == want
    assert engine.whatsapp_url(s) == ("https://wa.me/" + A_DIGITS if want == "confirmed" else "")


def test_public_phone_is_never_a_whatsapp_fallback():
    assert engine.whatsapp_url({"phone": PHONE, "whatsapp": "", "whatsapp_confirmed": "971501508601"}) == ""
    assert engine.whatsapp_url({"phone": PHONE}) == ""


# ------------------------------------------------------------------ Settings confirmation

def test_existing_number_starts_unconfirmed_and_one_confirmation_enables_it(client):
    db.set_settings({"whatsapp": A})                    # a number saved before this change
    s = status(client)
    assert s["whatsapp"] == A and s["whatsapp_status"] == "unconfirmed" and s["whatsapp_confirmed"] is False
    s = confirm(client)
    assert s["whatsapp_status"] == "confirmed" and s["whatsapp_confirmed"] is True


def test_confirmation_must_match_the_saved_number(client):
    put(client, whatsapp=A)
    assert put(client, whatsapp_confirm=B).status_code == 400
    assert put(client, whatsapp_confirm="12345").status_code == 400
    assert status(client)["whatsapp_status"] == "unconfirmed"


def test_change_removal_and_reentry_never_revive_an_old_confirmation(client):
    put(client, whatsapp=A)
    confirm(client)
    assert put(client, whatsapp=A_OTHER_FORMAT).json()["whatsapp_status"] == "confirmed"   # same number
    assert put(client, whatsapp=B).json()["whatsapp_status"] == "unconfirmed"
    assert put(client, whatsapp=A).json()["whatsapp_status"] == "unconfirmed"              # no revival
    confirm(client)
    assert put(client, whatsapp="").json()["whatsapp_status"] == "absent"
    assert put(client, whatsapp=A).json()["whatsapp_status"] == "unconfirmed"              # no revival
    assert db.get_settings().get("whatsapp_confirmed") == ""


def test_confirmation_can_be_withdrawn(client):
    put(client, whatsapp=A)
    confirm(client)
    assert put(client, whatsapp_confirm="").json()["whatsapp_status"] == "unconfirmed"


def test_saving_other_settings_keeps_the_confirmation(client):
    put(client, whatsapp=A)
    confirm(client)
    assert put(client, whatsapp=A, orn="12345", show_whatsapp_qr=True).json()["whatsapp_status"] == "confirmed"


def test_a_client_cannot_write_the_stored_confirmation_directly(client):
    put(client, whatsapp=A)
    put(client, whatsapp_confirmed=A_DIGITS)
    assert status(client)["whatsapp_status"] == "unconfirmed"


# ------------------------------------------------------------------ captions

def test_caption_wording_follows_confirmation(client):
    put(client, whatsapp=A, phone=PHONE)
    p = make(client, comp_for("editorial"))
    code = p["review"]["cta_code"]
    s = db.get_settings()
    cap = posts.final_caption(p, s)
    assert f"“{code}” {IG_ONLY}" in cap and "WhatsApp" not in cap and "wa.me" not in cap
    s["whatsapp_confirmed"] = A_DIGITS
    cap2 = posts.final_caption(p, s)
    assert f"“{code}” {IG_OR_WA}" in cap2 and f"WhatsApp: https://wa.me/{A_DIGITS}?text=" in cap2


def test_regenerating_switches_wording_without_leaving_old_lines(client):
    put(client, whatsapp=A)
    confirm(client)
    p = make(client, comp_for("editorial"), caption="Our words.\n💬 Message us on WhatsApp any time!\n#dubai")
    on = posts.final_caption(p, db.get_settings())
    assert IG_OR_WA in on and "wa.me" in on
    put(client, whatsapp_confirm="")
    p2 = dict(p, caption=on)
    off = posts.final_caption(p2, db.get_settings())
    off2 = posts.final_caption(dict(p, caption=off), db.get_settings())
    assert off == off2                                                   # running it twice changes nothing
    assert IG_OR_WA not in off and "wa.me" not in off and off.count("💬 Message us “") == 1
    assert "💬 Message us on WhatsApp any time!" in off and "#dubai" in off  # the user's own lines stay
    confirm(client)
    back = posts.final_caption(dict(p, caption=off), db.get_settings())
    assert back.count("💬 Message us “") == 1 and IG_ONLY not in back and back.count("wa.me") == 1


def test_number_unconfirmed_between_draft_and_approval(client):
    put(client, whatsapp=A)
    confirm(client)
    p = make(client, carousel_comp(3))
    put(client, whatsapp=B)                                              # changed before approval
    done = approve(client, p["id"])
    assert IG_ONLY in done["caption"] and "wa.me" not in done["caption"]
    _, info = engine.render_slide(done["composition"], 2, db.get_settings())
    assert not [q for q in info["qr"] if q["kind"] == "qr:whatsapp"]


@pytest.mark.parametrize("fmt", ["png", "jpg"])
def test_confirmed_number_reaches_caption_link_and_qr_together(client, fmt):
    put(client, whatsapp=A, export_format=fmt)
    confirm(client)
    done = approve(client, make(client, carousel_comp(3))["id"])
    assert IG_OR_WA in done["caption"] and f"wa.me/{A_DIGITS}" in done["caption"]
    _, info = engine.render_slide(done["composition"], 2, db.get_settings())
    assert [q for q in info["qr"] if q["kind"] == "qr:whatsapp"]
    z = zipfile.ZipFile(io.BytesIO(client.get(f"/api/posts/{done['id']}/download").content))
    assert len(z.namelist()) == 3
    Image.open(io.BytesIO(z.read(sorted(z.namelist())[-1]))).verify()


def test_unconfirmed_number_gives_no_qr_anywhere(client):
    put(client, whatsapp=A, show_whatsapp_qr=True)
    s = db.get_settings()
    for comp in (carousel_comp(3), comp_for("editorial", whatsapp_qr=True)):
        assert not wa_qrs(comp, s)
    confirm(client)
    assert wa_qrs(carousel_comp(3), db.get_settings()) and wa_qrs(comp_for("editorial", whatsapp_qr=True), db.get_settings())
    put(client, whatsapp_confirm="")
    cl = client.get(f"/api/posts/{make(client, carousel_comp(3))['id']}/checklist").json()
    assert not any(i["id"] == "whatsapp" for i in cl["items"])


def test_copies_of_copies_keep_user_lines_and_get_current_wording(client):
    put(client, whatsapp=A, orn="12345")
    confirm(client)
    a = approve(client, make(client, comp_for("editorial"), caption="Our words.\n📞 Call Sara\n#dubai")["id"])
    assert IG_OR_WA in a["caption"]
    put(client, whatsapp_confirm="")
    c = client.post(f"/api/posts/{a['id']}/duplicate").json()
    c2 = client.post(f"/api/posts/{c['id']}/duplicate").json()
    assert "wa.me" not in c2["caption"] and "💬 Message us" not in c2["caption"] and "RERA ORN 12345" not in c2["caption"]
    assert "📞 Call Sara" in c2["caption"] and "#dubai" in c2["caption"]
    done = approve(client, c2["id"])
    assert done["caption"].count("💬 Message us “") == 1 and IG_ONLY in done["caption"] and "wa.me" not in done["caption"]
    # the original was approved with the WhatsApp wording, and stays exactly as approved
    assert posts.get(a["id"])["caption"] == a["caption"]


def test_copied_caption_matches_saved_and_exported_caption(client, tmp_path, monkeypatch):
    put(client, whatsapp=A)
    done = approve(client, make(client, comp_for("editorial"))["id"])
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    r = client.post(f"/api/posts/{done['id']}/save-to-downloads")
    assert r.status_code == 200, r.text
    folder = posts.downloads_dir()
    txt = next(folder.rglob("caption.txt")).read_text(encoding="utf-8")
    stored = client.get(f"/api/posts/{done['id']}").json()
    assert txt.startswith(stored["caption"]) and IG_ONLY in txt and "wa.me" not in txt


def test_posted_caption_is_not_rewritten_when_settings_change(client):
    put(client, whatsapp=A)
    confirm(client)
    done = approve(client, make(client, comp_for("editorial"))["id"])
    client.post(f"/api/posts/{done['id']}/posted", json={"date": "2026-12-01"})
    put(client, whatsapp=B)
    assert client.get(f"/api/posts/{done['id']}").json()["caption"] == done["caption"]


# ------------------------------------------------------------------ phone sync (away mode)

@pytest.fixture
def dev(tmp_path, monkeypatch):
    from tests.test_sync import Devices
    return Devices(tmp_path, monkeypatch)


def test_old_confirmed_phone_cannot_restore_a_confirmation(dev, client):
    from tests.test_sync import phone_call, sync_now
    client.post("/api/pair", json={"pin": "x"})
    put(client, whatsapp=A)
    confirm(client)
    sync_now(dev, client)                                   # the phone now holds the confirmed number
    dev.as_phone()
    st, s = phone_call("GET", "/api/status")
    assert s["settings"]["whatsapp_status"] == "confirmed"
    dev.as_laptop()
    put(client, whatsapp=B)                                 # changed, removed and entered again on the laptop
    put(client, whatsapp="")
    put(client, whatsapp=A)
    assert status(client)["whatsapp_status"] == "unconfirmed"
    dev.as_phone()                                          # the old phone works offline, then syncs
    st, _ = phone_call("POST", "/api/posts", {"composition": comp_for("editorial"), "title": "Made on phone"})
    assert st == 200
    st, _ = phone_call("PUT", "/api/settings", {"whatsapp": A_OTHER_FORMAT, "orn": "777"})
    assert st == 200
    dev.as_laptop()
    sync_now(dev, client)
    s = status(client)
    assert s["orn"] == "777" and s["whatsapp_status"] == "unconfirmed"
    assert "wa.me" not in posts.final_caption(make(client, comp_for("editorial")), db.get_settings())
    dev.as_phone()                                          # after the sync the phone shows the laptop's state too
    st, s = phone_call("GET", "/api/status")
    assert s["settings"]["whatsapp_status"] == "unconfirmed"
    dev.as_laptop()


def test_a_pushed_number_change_never_keeps_an_old_confirmation(client):
    import json
    from app import sync
    db.set_settings({"whatsapp": B, "whatsapp_confirmed": A_DIGITS})      # an old, unused confirmation
    row = lambda v: {"key": "whatsapp", "value": json.dumps(v)}
    sync.apply_push("p1", [{"table": "settings", "key": "whatsapp", "base": row(B), "phone": row(A)}], {})
    assert engine.whatsapp_status(db.get_settings()) == "unconfirmed"


def test_confirming_on_the_phone_travels_to_the_laptop(dev, client):
    from tests.test_sync import phone_call, sync_now
    client.post("/api/pair", json={"pin": "x"})
    put(client, whatsapp=A)
    sync_now(dev, client)
    dev.as_phone()
    st, s = phone_call("PUT", "/api/settings", {"whatsapp_confirm": A})
    assert st == 200 and s["whatsapp_status"] == "confirmed"
    dev.as_laptop()
    sync_now(dev, client)
    assert status(client)["whatsapp_status"] == "confirmed"
