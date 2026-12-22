"""R1: one shared contact footer on every poster and every slide, from the company profile
in Settings, with only the verified company WhatsApp destination."""
from __future__ import annotations

import io
import zipfile

import pytest
from PIL import Image

from app import db, posts, storage
from app.render import developer, engine, palettes
from tests.helpers import (CONTACTS, EMAIL, PHONE, SINGLE_LAYOUTS, WEBSITE, band, band_differs, carousel_comp, contacts_seen,
                           comp_for, drawn_text, flyer, qr_matrix, qr_modules)

WA_COMPANY = "+971 50 111 2222"        # stands in for the verified company WhatsApp number
WA_LEGACY = "+44 7700 900123"          # an old per-post value that must never be used
WA_OK = {"whatsapp": WA_COMPANY, "whatsapp_confirmed": "971501112222"}   # number confirmed in Settings


def settings(**kw):
    s = db.get_settings()
    s.update(kw)
    return s


def all_slides(comp, s):
    images, info = engine.render_all(comp, s)
    return images, info


# ------------------------------------------------------------ footer everywhere

@pytest.mark.parametrize("layout", SINGLE_LAYOUTS)
@pytest.mark.parametrize("flags", [{"brand_level": "light"}, {"brand_level": None, "show_footer": False}])
def test_every_layout_draws_the_exact_contacts(layout, flags):
    comp = comp_for(layout, flags.get("brand_level"))
    if "show_footer" in flags:
        comp["show_footer"] = flags["show_footer"]
    with drawn_text() as seen:
        im, info = engine.render(comp, settings())
    for c in CONTACTS:
        assert c in seen, f"{layout} {flags}: {c!r} not drawn"
    assert im.size == (1080, 1350)
    assert not {"logo_placeholder", "footer_incomplete"} & {w["code"] for w in info["warnings"]}


@pytest.mark.parametrize("n", [3, 5])
def test_every_carousel_slide_has_the_footer(n):
    comp = carousel_comp(n)
    comp["slides"][1]["show_footer"] = False          # an old per-slide flag must not hide it
    for i in range(n):
        with drawn_text() as seen:
            im, _ = engine.render_slide(comp, i, settings())
        for c in CONTACTS:
            assert c in seen, f"slide {i + 1}/{n}: {c!r} not drawn"


@pytest.mark.parametrize("make", [
    lambda: comp_for("editorial"), lambda: comp_for("cover"), lambda: comp_for("bigword"),
    lambda: comp_for("listing"), lambda: ("carousel", 1), lambda: ("carousel", 2),
])
def test_changing_one_contact_changes_the_footer_pixels(make):
    spec = make()
    def render(s):
        if isinstance(spec, tuple):
            return engine.render_slide(carousel_comp(3), spec[1], s)[0]
        return engine.render(spec, s)[0]
    base = render(settings())
    for key, val in (("phone", "+971 4 000 0000"), ("email", "x@example.com"), ("website", "https://example.com")):
        assert band_differs(base, render(settings(**{key: val}))), f"{key} change not visible"


def test_stale_per_post_contacts_are_ignored_everywhere():
    comp = comp_for("editorial", contact={"phone": "", "email": "old@agent.com", "website": "http://old.example",
                                          "whatsapp": WA_LEGACY, "show_orn": False})
    with drawn_text() as seen:
        engine.render(comp, settings(orn="12345"))
    assert all(c in seen for c in CONTACTS) and "old@agent.com" not in seen
    assert any("12345" in t for t in seen)                      # the company ORN is not hidden per post
    items = {i["id"]: i["text"] for i in posts.checklist_for({"composition": comp}, settings())}
    assert PHONE in items["contacts"] and "old@agent.com" not in items["contacts"]


def test_missing_company_contact_is_reported():
    _, info = engine.render(comp_for("editorial"), settings(phone=""))
    assert "footer_incomplete" in {w["code"] for w in info["warnings"]}


def test_footer_is_legible_on_a_phone_and_contrasts():
    s = settings(orn="12345")
    lay = engine.footer_layout(s, 1080)
    assert lay["size"] == engine.FOOTER_TYPE_PX == 40          # the chosen uniform size (R1 review)
    digits = engine.font("sans", lay["size"]).getbbox("0123456789")
    # measured digit height on a 328 px wide phone view: 8.8 px at 40 px (the ~11 px target needs the
    # "phone_first" comparison design, which is not the default)
    assert (digits[3] - digits[1]) * 328 / 1080 >= 8.5
    assert len(lay["rows"]) == 2 and lay["h"] <= 170 and lay["fits"]
    for pid, pal in palettes.PALETTES.items():
        assert palettes.contrast(palettes.hex_rgb(pal["footer"]), palettes.hex_rgb(pal["footer_ink"])) >= 4.5, pid


@pytest.mark.parametrize("layout", ["listing", "end", "cover", "market_notes", "ask_expert"])
def test_nothing_overlaps_the_footer(layout, client):
    qr_png = io.BytesIO()
    Image.new("RGB", (300, 300), "white").save(qr_png, "PNG")
    qr = client.post("/api/assets", files={"file": ("qr.png", qr_png.getvalue(), "image/png")},
                     data={"kind": "qr", "permission": "true"}).json()
    comp = comp_for(layout, qr={"asset_id": qr["id"], "ref": "Permit 123456", "pos": "bottom-right"},
                    _slide=[0, 3] if layout in ("cover", "end") else None)
    s = settings(**WA_OK, show_whatsapp_qr=True)
    _, info = engine.render(comp, s)
    top = 1350 - info["footer"]["h"]
    assert info["boxes"], "renderer recorded no element boxes"
    for kind, box in info["boxes"]:
        assert box[3] <= top, f"{layout}: {kind} {box} overlaps the footer starting at y={top}"


def test_developer_square_flyers_fit_without_distortion(client):
    results = {}
    for size in (1080, 1254):
        a = client.post("/api/developer/upload", files={"file": ("f.jpg", flyer(size), "image/jpeg")}).json()["asset"]
        comp = {"layout": "developer", "source_asset": a["id"], "format": "portrait", "patches": [],
                "palette": "navy_gold", "logo_mode": "bar", "padding_style": "blur", "show_footer": False,
                "contact": {"phone": ""}, "qr": {}}
        with drawn_text() as seen:
            im, info = developer.render_developer(comp, settings())
        assert im.size == (1080, 1350)
        assert all(c in seen for c in CONTACTS), size
        fx, fy, fw, fh = info["image_box"]
        assert fw == fh, "square art must stay square"
        assert fx >= 24 and fx + fw <= 1080 - 24 and fy >= 150 and fy + fh <= 1350 - info["footer"]["h"]
        results[size] = (tuple(info["image_box"]), sorted(w["code"] for w in info["warnings"]))
    assert results[1080] == results[1254], results          # the same design gets the same treatment at both sizes


def test_missing_developer_source_is_held_not_ready():
    comp = {"layout": "developer", "source_asset": "nope", "format": "portrait", "patches": [], "palette": "navy_gold"}
    with drawn_text() as seen:
        im, info = developer.render_developer(comp, settings())
    assert all(c in seen for c in CONTACTS)
    assert "missing_source" in {w["code"] for w in info["warnings"]}
    p = posts.create({"kind": "developer", "title": "D", "composition": comp, "caption": "Ask us."})
    assert any("missing" in x.lower() for x in posts.checklist(p["id"])["problems"])


def test_missing_logo_blocks_approval(monkeypatch):
    monkeypatch.setattr(storage, "get_logo", lambda: (None, False))
    p = posts.create({"kind": "create", "title": "T", "composition": comp_for("editorial"), "caption": "Hi"})
    cl = posts.checklist(p["id"])
    assert any("logo" in x.lower() for x in cl["problems"])
    with pytest.raises(posts.NotReady):
        posts.approve(p["id"], [i["id"] for i in cl["items"]])


def test_long_settings_contact_is_never_shrunk_silently():
    lay = engine.footer_layout(settings(email="a.very.long.mailbox.name.for.the.company@goldeneraproperties.com",
                                        orn="1234567"), 1080)
    assert lay["size"] == engine.FOOTER_TYPE_PX
    _, info = engine.render(comp_for("editorial"), settings(website="https://" + "x" * 90 + ".com"))
    assert "footer_too_long" in {w["code"] for w in info["warnings"]}


# ------------------------------------------------------------ WhatsApp destination

def test_whatsapp_uses_only_the_verified_company_number():
    comp = comp_for("end", contact={"whatsapp": WA_LEGACY})
    assert engine.whatsapp_url(settings(**WA_OK), comp) == "https://wa.me/971501112222"
    assert engine.whatsapp_url(settings(whatsapp=""), comp) == ""         # no verified number: no link at all
    post = {"composition": comp, "caption": "Hello", "review": {"cta_code": "MARINA"}}
    cap = posts.final_caption(post, settings(**WA_OK))
    assert "wa.me/971501112222" in cap and "447700900123" not in cap
    cap2 = posts.final_caption(post, settings(whatsapp=""))
    assert "wa.me" not in cap2 and "447700900123" not in cap2


def test_whatsapp_qr_encodes_the_company_number_and_never_the_legacy_one():
    comp = comp_for("end", contact={"whatsapp": WA_LEGACY})
    s = settings(**WA_OK)
    im, info = engine.render(comp, s)
    qrs = [b for k, b in info["boxes"] if k == "qr:whatsapp"]
    assert len(qrs) == 1
    want = qr_matrix("https://wa.me/971501112222")
    meta = info["qr"][0]
    got = qr_modules(im, meta["x"], meta["y"], meta["k"], len(want))
    assert got == want
    assert got != qr_matrix("https://wa.me/447700900123")
    _, info2 = engine.render(comp, settings(whatsapp=""))                 # no verified number: no QR
    assert not [b for k, b in info2["boxes"] if k == "qr:whatsapp"]


# ------------------------------------------------------------ captions

def test_user_caption_lines_are_kept_and_generated_lines_not_duplicated():
    s = settings(orn="12345", **WA_OK)
    user = ("Great views from every room.\n📞 Call Sara on 050 123 4567 for viewings\n"
            "RERA ORN is shown on our licence page")
    old_generated = f"📞 {PHONE} · {EMAIL} · {WEBSITE}"
    post = {"composition": comp_for("editorial"), "review": {"cta_code": "VIEWS"},
            "caption": user + "\n\n" + old_generated + "\nRERA ORN 12345"}
    once = posts.final_caption(post, s)
    twice = posts.final_caption({**post, "caption": once}, s)
    assert once == twice
    assert "📞 Call Sara on 050 123 4567 for viewings" in once
    assert "RERA ORN is shown on our licence page" in once
    assert old_generated not in once                 # the image carries the contacts now
    assert once.count("RERA ORN 12345") == 1 and once.count("💬 Message us") == 1


# ------------------------------------------------------------ approval and download

def _approve(client, comp, caption="Our words."):
    p = client.post("/api/posts", json={"kind": "create", "title": "Footer check", "composition": comp,
                                        "caption": caption}).json()
    items = client.get(f"/api/posts/{p['id']}/checklist").json()["items"]
    r = client.post(f"/api/posts/{p['id']}/approve", json={"contacts_token": contacts_seen(), "checked": [i["id"] for i in items], "version": client.get(f"/api/posts/{p['id']}").json()["version"]})
    assert r.status_code == 200, r.text
    return p["id"]


@pytest.mark.parametrize("fmt", ["png", "jpg"])
def test_downloaded_poster_carries_the_footer(client, fmt):
    client.put("/api/settings", json={"export_format": fmt, "whatsapp": WA_COMPANY})
    client.put("/api/settings", json={"whatsapp_confirm": WA_COMPANY})
    comp = comp_for("editorial", show_footer=False)
    pid = _approve(client, comp)
    d = client.get(f"/api/posts/{pid}/download")
    assert d.status_code == 200
    assert d.headers["content-type"] == ("image/png" if fmt == "png" else "image/jpeg")
    got = Image.open(io.BytesIO(d.content)).convert("RGB")
    assert got.size == (1080, 1350)
    ref, info = engine.render(comp, db.get_settings())
    h = info["footer"]["h"]
    if fmt == "png":
        assert not band_differs(got, ref, h)
    else:
        from PIL import ImageStat, ImageChops
        diff = ImageStat.Stat(ImageChops.difference(band(got, h), band(ref, h))).mean
        assert max(diff) < 4, diff
    # changing a contact changes the downloaded footer of a fresh approval
    client.put("/api/settings", json={"phone": "+971 4 000 0000"})
    pid2 = _approve(client, comp)
    got2 = Image.open(io.BytesIO(client.get(f"/api/posts/{pid2}/download").content))
    assert band_differs(got, got2, h)


def test_downloaded_carousel_has_the_footer_on_every_slide(client):
    comp = carousel_comp(3)
    pid = _approve(client, comp)
    d = client.get(f"/api/posts/{pid}/download")
    z = zipfile.ZipFile(io.BytesIO(d.content))
    names = sorted(z.namelist())
    assert len(names) == 3
    s = db.get_settings()
    for i, n in enumerate(names):
        got = Image.open(io.BytesIO(z.read(n))).convert("RGB")
        ref, info = engine.render_slide(comp, i, s)
        assert not band_differs(got, ref, info["footer"]["h"]), n


def test_end_slide_qr_in_download_is_the_company_number(client):
    client.put("/api/settings", json={"whatsapp": WA_COMPANY})
    client.put("/api/settings", json={"whatsapp_confirm": WA_COMPANY})
    comp = carousel_comp(3, contact={"whatsapp": WA_LEGACY})
    pid = _approve(client, comp)
    z = zipfile.ZipFile(io.BytesIO(client.get(f"/api/posts/{pid}/download").content))
    last = Image.open(io.BytesIO(z.read(sorted(z.namelist())[-1]))).convert("RGB")
    _, info = engine.render_slide(comp, 2, db.get_settings())
    meta = [q for q in info["qr"] if q["kind"] == "qr:whatsapp"][0]
    want = qr_matrix("https://wa.me/971501112222")
    assert qr_modules(last, meta["x"], meta["y"], meta["k"], len(want)) == want
    cap = client.get(f"/api/posts/{pid}").json()["caption"]
    assert "wa.me/971501112222" in cap and "447700900123" not in cap


# ------------------------------------------------------------ no new clipped words

def test_footer_does_not_clip_any_library_text():
    """Every library topic in each of its layouts, and every swipe post, still fits without
    "…" now that the contact footer takes its room (0 before the change, 0 after)."""
    from app import suggest
    from app.content import carousels, library
    s = settings()
    bad = []
    for t in library.TOPICS.values():
        for lay in (t["layouts"] or ["editorial"]):
            _, info = engine.render(suggest.base_comp(lay, "ivory_ink", "skyline_dusk", 7, suggest.topic_text(t)), s)
            if any(w["code"] == "truncated" for w in info["warnings"]):
                bad.append(f"{t['id']}:{lay}")
    for c in carousels.CAROUSELS.values():
        comp = suggest.base_comp("cover", "navy_gold", "skyline_dusk", 7, {})
        comp["slides"] = c["slides"]
        _, info = engine.render_all(comp, s)
        bad += [f"{c['id']}:{w['slide']}" for w in info["warnings"] if w["code"] == "truncated"]
    assert not bad, bad


@pytest.mark.parametrize("fmt", ["portrait", "square"])
def test_lifestyle_renders_in_both_formats(fmt):
    im, info = engine.render(comp_for("lifestyle", format=fmt), settings())     # square used to crash
    assert im.size == ((1080, 1350) if fmt == "portrait" else (1080, 1080))
    assert not [w for w in info["warnings"] if w["code"] == "truncated"]


def test_phone_first_comparison_design_fits_with_orn(monkeypatch):
    monkeypatch.setattr(engine, "FOOTER_STYLE", "phone_first")
    lay = engine.footer_layout(settings(orn="12345"), 1080)
    assert lay["rows"][0] == [PHONE] and lay["fits"]
    assert lay["px"][PHONE] == 51 and lay["px"][EMAIL] == 38
    with drawn_text() as seen:
        _, info = engine.render(comp_for("editorial"), settings(orn="12345"))
    assert all(c in seen for c in CONTACTS) and "RERA ORN 12345" in seen
    assert not [k for k, b in info["boxes"] if b[3] > 1350 - info["footer"]["h"]]


# ------------------------------------------------------------ B3: fourth design, comparison only

@pytest.mark.parametrize("orn", ["", "12345", "1234567"])
def test_phone_email_row_design_fits_without_shrinking(orn):
    s = settings(phone=PHONE, email=EMAIL, website=WEBSITE, orn=orn)
    lay = engine.footer_layout(s, 1080, style="phone_email_row")
    assert lay["fits"] and lay["rows"][0] == [PHONE, EMAIL]
    assert lay["rows"][1] == [WEBSITE] + ([f"RERA ORN {orn}"] if orn else [])
    assert lay["px"][PHONE] == 51 and lay["px"][EMAIL] == 38 and lay["px"][WEBSITE] == 38
    assert 159 <= lay["h"] <= 170, lay["h"]
    row1 = lay["_rows"][0]
    assert not any(it["icon"] for it in row1)                          # no icons on the first row
    w1 = sum(engine._item_w(it, lay["icons"]) for it in row1) + sum(engine._gap(it) for it in row1[1:])
    assert w1 <= engine.FOOTER_SAFE_W


def test_phone_email_row_is_never_the_default_and_reports_when_it_cannot_fit():
    assert engine.FOOTER_STYLE == "uniform" and engine.FOOTER_TYPE_PX == 40
    lay = engine.footer_layout(settings(phone=PHONE, email="someone.with.a.very.long.name@goldeneraproperties.com",
                                        website=WEBSITE), 1080, style="phone_email_row")
    assert not lay["fits"] and lay["px"][PHONE] == 51                 # reported, never silently shrunk


def test_phone_email_row_draws_all_three_contacts_and_no_overlap():
    comp = comp_for("editorial")
    s = settings(phone=PHONE, email=EMAIL, website=WEBSITE, orn="12345")
    import app.render.engine as eng
    old = eng.FOOTER_STYLE
    eng.FOOTER_STYLE = "phone_email_row"
    try:
        with drawn_text() as seen:
            _, info = engine.render(comp, s)
    finally:
        eng.FOOTER_STYLE = old
    for t in (PHONE, EMAIL, WEBSITE, "RERA ORN 12345"):
        assert t in seen
    top = 1350 - info["footer"]["h"]
    assert all(box[3] <= top for _, box in info["boxes"])
