"""Small shared helpers for poster tests: capture the text the renderer draws, compare the
footer band of two images, build compositions for every layout, and make synthetic
developer flyers. No real data and no network."""
from __future__ import annotations

import contextlib
import io

from PIL import Image, ImageChops, ImageDraw

PHONE = "+971 50 150 8601"
EMAIL = "info@goldeneraproperties.com"
WEBSITE = "https://goldeneraproperties.com"
CONTACTS = (PHONE, EMAIL, WEBSITE)

# Plenty of text for every layout, so no layout is drawn empty.
TEXT = {
    "kicker": "Dubai market", "headline": "What buyers should check", "accent": "before they sign",
    "body": "A short explanation that fits on two lines of the poster.",
    "points": ["Check the title deed", "Ask for the service charges", "Visit at different times"],
    "cta": "Message us to learn more", "figure": "5%", "label": "Average yield", "period": "Nov 2026",
    "source_line": "Source: Dubai Land Department, Nov 2026", "quote": "They made it easy from start to finish.",
    "name": "Sara K.", "role": "Property consultant", "languages": "English, Arabic", "brn": "12345",
    "rating": 5, "area": "Dubai Marina", "price": "AED 1,950,000", "beds": "2", "size": "1,250 sq ft",
}

SINGLE_LAYOUTS = ("skyline", "editorial", "insight", "neighbourhood", "lifestyle", "checklist", "services", "question",
                  "testimonial", "review", "team", "deal", "listing", "listing_photo", "bigword", "ask_expert",
                  "market_notes", "cover", "step", "stat", "end")


def comp_for(layout: str, brand_level: str | None = "light", **extra) -> dict:
    c = {"layout": layout, "palette": "navy_gold", "format": "portrait",
         "background": {"kind": "generated", "gen": "skyline_dusk", "seed": 7}, "text": dict(TEXT),
         "logo": {"x": 0.06, "y": 0.03, "w": 0.13}, "show_wordmark": True, "show_footer": True,
         "contact": {}, "qr": {}, "illustrative_tag": True}
    if not layout.startswith("listing"):
        del c["text"]["price"]                 # only our own listings show one; anywhere else it makes the post an advert
    if brand_level:
        c["brand_level"] = brand_level
    c.update(extra)
    return c


def carousel_comp(n: int = 3, brand_level: str | None = "light", **extra) -> dict:
    c = comp_for("cover", brand_level, **extra)
    c["slides"] = ([{"layout": "cover", "text": {"headline": "Three things to check", "kicker": "Swipe"}}] +
                   [{"layout": "step", "text": {"headline": f"Step {k}", "body": "Short and clear."}}
                    for k in range(1, n - 1)] +
                   [{"layout": "end", "text": {"headline": "Questions?", "cta": "Message us"}}])
    return c


@contextlib.contextmanager
def drawn_text():
    """Every string passed to ImageDraw.text while the block runs."""
    seen: list[str] = []
    orig = ImageDraw.ImageDraw.text

    def spy(self, xy, text, *a, **k):
        seen.append(str(text))
        return orig(self, xy, text, *a, **k)

    ImageDraw.ImageDraw.text = spy
    try:
        yield seen
    finally:
        ImageDraw.ImageDraw.text = orig


def band(im: Image.Image, h: int = 230) -> Image.Image:
    return im.convert("RGB").crop((0, im.height - h, im.width, im.height))


def band_differs(a: Image.Image, b: Image.Image, h: int = 230) -> bool:
    return ImageChops.difference(band(a, h), band(b, h)).getbbox() is not None


def flyer(size: int, seed: int = 1) -> bytes:
    """A synthetic square developer flyer: dark art, a big offer line, a QR-like block
    and a 'salesperson card' strip at the bottom. Not real artwork."""
    im = Image.new("RGB", (size, size), (24, 38, 64))
    d = ImageDraw.Draw(im)
    for k in range(0, size, max(8, size // 60)):
        d.line([(0, k), (size, k)], fill=(28 + (k * seed) % 30, 44, 72))
    d.rectangle([size * 0.06, size * 0.06, size * 0.3, size * 0.16], fill=(240, 240, 240))       # developer logo block
    d.rectangle([size * 0.1, size * 0.35, size * 0.9, size * 0.5], fill=(200, 160, 70))         # "UP TO 20%" band
    d.rectangle([size * 0.78, size * 0.62, size * 0.94, size * 0.78], fill=(255, 255, 255))     # permit QR area
    d.rectangle([0, size * 0.88, size, size], fill=(230, 230, 230))                             # salesperson card
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=92)
    return buf.getvalue()


def qr_modules(im: Image.Image, x: int, y: int, k: int, n: int) -> list[list[bool]]:
    """Read an n x n QR module grid from the picture (module size k px, top-left x, y),
    sampling the centre of every module: True = dark."""
    g = im.convert("L")
    return [[g.getpixel((x + c * k + k // 2, y + r * k + k // 2)) < 128 for c in range(n)] for r in range(n)]


def qr_matrix(data: str) -> list[list[bool]]:
    import qrcode
    q = qrcode.QRCode(border=0, error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=1)
    q.add_data(data)
    q.make(fit=True)
    return [list(row) for row in q.get_matrix()]


def check_deal(client, pid, settle=True, **extra):
    """What one person does on the finish screen: the permit, every tick, for the version shown, and when the offer ends."""
    from app import db, posts
    from app.content.checks import checklist_for
    p = settle_permit(client, pid) if settle else posts.get(pid)
    body = {"checked": [i["id"] for i in checklist_for(p, db.get_settings())], "version": p["version"],
            "offer_end": {"choice": "none"}} | extra
    return client.post(f"/api/family/confirm/{pid}", json=body)


def give_permit(client, pid, project="Demo Tower", developer="Sample Developers", **new):
    """A realistic synthetic permit of our own for this deal, through the app's normal screens' requests. Older flyers get
    their project and developer first. The permit screens are switched on only while the requests run: with them off, the
    rule itself still applies. Returns the post."""
    import hashlib
    from unittest import mock
    from app import config, permit_qr, permits, posts
    from app.content import claims
    from tests import qr_reader
    permit_qr.READER = qr_reader.reader                       # put back after each test (conftest)

    def ok(r):
        assert r.status_code == 200, r.text
        return r.json()
    with mock.patch.object(config, "SINGLE_FLYER_DEALS", True), mock.patch.object(config, "DEAL_PERMITS", True):
        d = claims.deal_of(posts.get(pid))
        if not d:
            ok(client.post(f"/api/deals/{pid}/names", json={"version": posts.get(pid)["version"], "project": project, "developer": developer}))
            d = claims.deal_of(posts.get(pid))
        v = ok(client.get(f"/api/deals/{pid}"))
        if permits.promoted(d, permits.said(posts.get(pid), posts._own_words(posts.get(pid)))):
            new = {"promotion": True} | new
        body = {"version": posts.get(pid)["version"], "choice": "qr", "covers": True, "extra": bool(new.get("promotion"))}
        saved = v["permit"]["suggestions"]
        if saved and not set(new) - {"promotion"}:
            body |= {"permit_id": saved[0]["id"], "extra": saved[0]["promotion"]}
        else:
            number = "71" + str(int(hashlib.sha256(f"{d['project']}|{d['developer']}|{new}".encode()).hexdigest(), 16))[:8]
            address = f"https://permit.example.test/advert?id={number}"
            code = ok(client.post("/api/permits/files/code", files={"file": ("c.png", qr_reader.png(qr_reader.code(address)), "image/png")}))
            doc = ok(client.post("/api/permits/files/document", files={"file": ("d.jpg", flyer(900, 5), "image/jpeg")}))
            body["new"] = {"qr_asset": code["id"], "doc_asset": doc["id"], "number": number, "starts": "2020-01-01", "ends": "2031-12-31", "promotion": False, "off_plan": False,
                           "ours": True, "compared": True, "location": (d.get("facts") or {}).get("location") or "Dubai Marina", "scope": "project"} | new
        ok(client.post(f"/api/deals/{pid}/permit", json=body))
    return posts.get(pid)


def settle_permit(client, pid):
    """The permit step a person does before the other checks: only for a deal whose permit is still open."""
    from app import permits, posts
    from app.content import claims
    p = posts.get(pid)
    d = claims.deal_of(p)
    comp = p["composition"] or {}
    if p["status"] in ("draft", "ready") and comp.get("layout") == "developer" and not comp.get("slides") and claims.is_developer(p) and (d is None or (d.get("project") and d.get("developer"))) and permits.hold(p, d, posts._own_words(p)):
        give_permit(client, pid, project=p["title"] if p["title"] != "Developer poster" else "Demo Tower")
    return posts.get(pid)


def opened(client, item_id):
    """The identity of what the review screen shows when this post is opened now; a Keep must carry it."""
    return client.post(f"/api/today/items/{item_id}/open").json()["review_token"]


def contacts_seen():
    """The contact details a check screen opened now shows; an individual approval must carry them."""
    from app import posts
    return posts.contacts_token()


# ------------------------------------------------------------- Today demo batch (synthetic)
HASHTAGS = ["#DubaiRealEstate", "#GoldenEraProperties"]


def _idea(kind, title, category, layout, text, caption, label, **extra):
    comp = comp_for(layout, text=dict(text), palette=extra.pop("palette", "navy_gold"))
    comp.pop("slides", None)
    return {"kind": kind, "title": title, "category": category, "category_name": category.title(),
            "label": label, "why": "Synthetic demo idea", "composition": comp, "caption": caption,
            "hashtags": HASHTAGS, "source": extra.pop("source", {}), "review": extra.pop("review", {}),
            "topic_id": None, "news_id": None, **extra}


def six_ideas() -> dict:
    """Five synthetic ideas (news, education, project spotlight, area comparison, swipe guide);
    the sixth item of the demo is a developer deal added with 'Use today'. No real data."""
    swipe = carousel_comp(4)
    swipe["slides"][0]["text"] = {"headline": "Three things to check", "kicker": "Swipe"}
    swipe["slides"][1]["text"] = {"headline": "Read the contract slowly", "body": "Ask about every line you do not know."}
    swipe["slides"][2]["text"] = {"headline": "Ask for every fee in writing", "body": "Then there are no surprises at transfer."}
    ideas = [
        _idea("news", "Dubai rents: what the new index means", "news", "editorial",
              {"headline": "New rental index explained", "kicker": "Dubai news",
               "body": "What the change means for renewals.", "source_line": "Source: Example News, 19 Dec 2026"},
              "The new rental index changes how renewals are calculated. Here is what it means for tenants and owners.",
              "News", source={"publisher": "Example News", "url": "https://example.test/news/rent-index",
                              "published": "2026-12-19", "retrieved": "2026-12-20T06:00:00+04:00"}),
        _idea("evergreen", "Five costs to budget when you buy", "education", "checklist",
              {"headline": "Five costs to budget", "kicker": "Buyer guide",
               "points": ["Transfer fee", "Agency fee", "Mortgage fees", "Service charges", "Moving costs"]},
              "Buying in Dubai? Budget for these five costs before you sign.", "Investment basics"),
        _idea("evergreen", "Project spotlight: waterfront living", "location", "lifestyle",
              {"headline": "Waterfront living", "accent": "close to the city",
               "body": "Walks by the water, minutes from work."},
              "A closer look at life by the water, minutes from the centre.", "Project spotlight"),
        _idea("evergreen", "Marina or Downtown? A quick comparison", "location", "neighbourhood",
              {"headline": "Marina or Downtown?", "area": "Dubai Marina", "kicker": "Area comparison",
               "points": ["Marina: beach and boats", "Downtown: shops and city views"]},
              "Two popular areas, two different lifestyles. Which suits you?", "Area comparison"),
        {"kind": "carousel", "title": "Three things to check", "category": "education", "category_name": "Education",
         "label": "Swipe post", "why": "Synthetic demo idea", "composition": swipe,
         "caption": "Three things worth checking before you sign. Swipe to see them.", "hashtags": HASHTAGS,
         "source": {}, "review": {}, "topic_id": None, "news_id": None, "slides": 4},
    ]
    for i in ideas:                              # typed for the tests: somebody has said what they are for
        i["review"] = dict(i.get("review") or {}, purpose=general(i, i["caption"]))
    return {"ideas": ideas, "news": {"state": "ok", "text": "Checked the news (synthetic demo).",
                                     "checked_at": "2026-12-20T06:00:00+04:00"}}


def azizi_style_flyer(size: int = 1080) -> bytes:
    """A synthetic flyer in the style of a developer promotion (made up, not real artwork): a
    developer mark, "UP TO 20% DISCOUNT", an undated "LAST DAY", a broker-only line, an agent
    card and a permit-QR-like block."""
    from pathlib import Path
    from PIL import ImageFont
    fonts = Path(__file__).resolve().parents[1] / "static" / "fonts"
    big = ImageFont.truetype(str(fonts / "Lato-Black.ttf"), size // 12)
    mid = ImageFont.truetype(str(fonts / "Lato-Bold.ttf"), size // 22)
    small = ImageFont.truetype(str(fonts / "Lato-Regular.ttf"), size // 36)
    im = Image.new("RGB", (size, size), (18, 30, 56))
    d = ImageDraw.Draw(im)
    d.text((size * 0.06, size * 0.06), "SAMPLE DEVELOPERS", font=mid, fill=(235, 235, 235))
    d.text((size * 0.06, size * 0.30), "UP TO 20% DISCOUNT", font=big, fill=(232, 196, 104))
    d.text((size * 0.06, size * 0.45), "LAST DAY", font=big, fill=(255, 255, 255))
    d.text((size * 0.06, size * 0.58), "PUSH YOUR CLIENTS NOW", font=mid, fill=(255, 120, 120))
    d.rectangle([size * 0.78, size * 0.62, size * 0.94, size * 0.78], fill=(255, 255, 255))
    d.text((size * 0.78, size * 0.79), "Permit 0000", font=small, fill=(220, 220, 220))
    d.rectangle([0, size * 0.88, size, size], fill=(230, 230, 230))
    d.text((size * 0.04, size * 0.91), "Agent: Sample Name  +971 50 999 0000", font=mid, fill=(30, 30, 30))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=92)
    return buf.getvalue()


def approve_shown(client, state=None):
    """Press Approve the way the approval page does: tick the box and send exactly the kept posts
    it shows, with the version tokens it shows. Give state for a page that was opened earlier."""
    b = (state or client.get("/api/today").json())["batch"]
    shown = []
    for it in b["items"]:
        p = it.get("post") or {}
        done = p.get("status") == "posted" or (p.get("status") == "ready" and not it.get("fresh"))
        if it.get("decision") == "keep" and p and not done and not it.get("changed") and not it.get("held"):
            shown.append({"id": it["id"], "token": it.get("ack_token"), "eligible": bool(it.get("eligible"))})
    return client.post("/api/today/approve", json={"acknowledged": True, "items": shown})


# ------------------------------------------------------------- the answer about typed words

def general(p: dict, caption: str) -> dict:
    """The stored answer "General information" for exactly these words."""
    from app.content import purpose
    return {"kind": "general", "key": purpose.key(p, caption), "at": "2026-12-24T00:00:00+00:00"}


def say_general(p: dict) -> dict:
    """What posts.set_purpose stores, without a new version: only while the app is asking, never for an advert."""
    from app import db, posts
    from app.content import purpose
    h = posts.purpose_hold(p) if p and p["status"] in ("draft", "ready") else None
    if h and h["action"] == purpose.ASK_ACTION and h["reason"] != purpose.PROPERTY:
        db.update("posts", "id", p["id"], {"review": dict(p["review"] or {}, purpose=general(p, posts._own_words(p)))})
        return posts.get(p["id"])
    return p
