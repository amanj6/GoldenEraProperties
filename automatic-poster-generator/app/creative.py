"""Advert designs and reusable artwork (Milestone 2C). Off unless the app is started with GEP_CREATIVE_DESIGN=1.

In plain words:

* A design is a short recipe made of known parts (app/render/deal_design.py). It holds no wording, price, contact or
  permit, so it can never change one. The free local designs are always there and need no provider.
* Artwork from outside (app/creative_ai.py) enters the library only when a person accepts it, after the app's own checks.
  Accepted artwork is reused: which advert, caption or price it is used for is no part of what it is.
* Decorative artwork is abstract and is the only kind that a developer deal may use. An illustrative scene is only for
  a regular post that names no project or place, and always carries the words "Illustrative image".
* Stand-ins (made by the offline demonstration) are marked on the picture and can never be approved.
* The rules are asked again at every approval and hand-over (``hold``), also after the switch is turned off.
"""
from __future__ import annotations

import hashlib
import io
import json
import re

from PIL import Image, ImageStat

from . import config, db, permit_qr, storage
from .content import claims, deal_facts
from .render import deal_design, developer, engine
from .render.palettes import signature

ART, SCENE, PATCH = deal_design.ART_KIND, "scene", "clean_patch"
LIBRARY = (ART, SCENE, PATCH)
STAND_IN = "This uses stand-in artwork, for demonstration only. It can never be approved or posted."
STOPPED = "This artwork is no longer used. Choose another design."
CHANGED = "The artwork file is missing or was changed on this computer. Choose another design."
NOT_DEAL = "A developer deal may only use abstract decoration, never a made-up scene. Choose another design."
NAMED = "This post names a project or place, so a made-up scene could be taken for the real one. Use a genuine photo or a pattern."
MISUSED = "This picture cannot be used in this place. Choose another design."
ACTION = "Change the picture"


class CreativeError(ValueError):
    """What is wrong, in plain words."""


def on() -> bool:
    return bool(config.CREATIVE_DESIGN)


def for_deals() -> bool:
    return bool(on() and config.SINGLE_FLYER_DEALS and config.DEAL_PERMITS)


def demo_folder() -> bool:
    """Stand-ins may only be kept in a separate data folder, never among real posts."""
    return config.DATA_DIR.resolve() != (config.APP_ROOT / "data").resolve()


def _need_on() -> None:
    if not on():
        raise CreativeError("The new designs are switched off at the moment.")


# ------------------------------------------------------------------ the one rule about artwork

def _row(asset_id) -> dict | None:
    return db.one("SELECT * FROM assets WHERE id=?", (asset_id,)) if isinstance(asset_id, str) else None


def _used(comp: dict) -> list[tuple[str, str]]:
    """(place, asset) for every picture on a post that could come from the library."""
    out = []
    for part in [comp] + [x for x in comp.get("slides") or [] if isinstance(x, dict)]:
        bg, design, pic = part.get("background"), part.get("design"), part.get("picture")
        if isinstance(bg, dict) and bg.get("asset_id"):
            out.append(("background", bg["asset_id"]))
        if isinstance(design, dict) and isinstance(design.get("art"), dict) and design["art"].get("asset_id"):
            out.append(("art", design["art"]["asset_id"]))
        if isinstance(pic, dict) and pic.get("asset_id"):
            out.append(("picture", pic["asset_id"]))
        out += [("patch", b.get("asset_id")) for b in part.get("patches") or [] if isinstance(b, dict) and b.get("mode") == "clean"]
    return out


ALLOWED = {"background": (ART, SCENE), "art": (ART,), "picture": (), "patch": (PATCH,)}


def names_place(p: dict) -> bool:
    """Do the words of this post name a known area, or a project or developer saved here?"""
    comp = p.get("composition") or {}
    parts = [comp] + [x for x in comp.get("slides") or [] if isinstance(x, dict)]
    words = [str(v) for x in parts for v in _flat(x.get("text") or {})] + [str(p.get(k) or "") for k in ("title", "caption", "hashtags")]
    text = " ".join(re.sub(r"[^\w]+", " ", " ".join(words).casefold()).split())
    known = {n for names in deal_facts._AREAS for n in names}
    for r in db.query("SELECT project, developer FROM permits"):
        known |= {r["project"], r["developer"]}
    for r in db.query("SELECT review FROM posts WHERE review LIKE '%\"deal\"%'"):
        d = (r["review"] or {}).get("deal") or {}
        known |= {d.get("project"), d.get("developer")}
    names = {" ".join(re.sub(r"[^\w]+", " ", str(n).casefold()).split()) for n in known if n}
    tags = text.replace(" ", "")
    return any(n and (f" {n} " in f" {text} " or (len(n) > 7 and n.replace(" ", "") in tags)) for n in names)


def _flat(v) -> list:
    if isinstance(v, dict):
        return [y for x in v.values() for y in _flat(x)]
    return [y for x in v for y in _flat(x)] if isinstance(v, list) else [v]


_LANDMARKS = ("burj", "atlantis", "museum of the future", "ain dubai", "dubai frame", "dubai mall", "expo", "al maktoum", "al qudra", "nad al sheba", "al quoz")
_OFFERED = re.compile(r"\b(?:aed|dhs?|dirhams?|usd)\b|[$€£%]|\b(?:studio|penthouse|townhouse|villa)s?\s+(?:for|from|in|with|available)\b|\b(?:\d+|one|two|three|four|five)[\s-]*(?:bed(?:room)?s?|br|bhk)\b|"
                      r"\b[\d,.]+\s*(?:sq\.?\s*(?:ft|m)|sqft|sqm|million|m)\b|\b(?:sea|marina|golf|city|water|skyline|park|beach)[\s-]*(?:front|view)s?\b|"
                      r"\bpayment plans?\b|\bhandover\b|\boff[\s-]?plan\b|\b(?:units?|homes?|apartments?|villas?) (?:left|available|remaining)\b|\bpermit\b|\bfor (?:sale|rent)\b", re.I)
OFFERED = "This post mentions a price, a size, a view or homes on offer, so a made-up scene could be taken for the real home. Use a genuine photo or a pattern."


def _all_words(p: dict) -> str:
    comp = p.get("composition") or {}
    parts = [comp] + [x for x in comp.get("slides") or [] if isinstance(x, dict)]
    return " ".join([str(v) for x in parts for v in _flat(x.get("text") or {})] + [str(p.get(k) or "") for k in ("title", "caption", "hashtags")])


def unlike_general(p: dict) -> str | None:
    """Why a made-up scene may not stand beside these words, or None. Narrow lists: a person still looks at every post."""
    words = _all_words(p)
    if p.get("category") in REAL_KINDS or (p.get("composition") or {}).get("layout") == "listing" or names_place(p) or any(f" {n} " in f" {_plain(words)} " for n in _LANDMARKS):
        return NAMED
    if _OFFERED.search(words) or ((p.get("composition") or {}).get("qr") or {}).get("asset_id"):
        return OFFERED
    if re.search(r"[\u0590-\u08ff\u0900-\u097f\u0400-\u04ff\u4e00-\u9fff]", words):          # names in these letters are not on the app's lists
        return "The app cannot check these letters for names of places, so a made-up scene is not used here. Use a genuine photo or a pattern."
    return None


def _plain(text: str) -> str:
    return " ".join(re.sub(r"[^\w]+", " ", text.casefold()).split())


REAL_KINDS = {"listing", "testimonial", "review", "team", "deal", "developer", "location"}


def hold(p: dict, ended_ok: bool = False) -> tuple[str, str] | None:
    """(code, reason) when a picture on this post may not be used there. ended_ok: only recording that it was posted
    while its artwork was still in use."""
    comp = p.get("composition") or {}
    developer_post = claims.is_developer(p) or bool(claims.made_from(p)) or comp.get("layout") == "developer"
    for place, asset_id in _used(comp):
        a = _row(asset_id)
        kind = a["kind"] if a else None
        if place in ("art", "patch") and not a:
            return "art", CHANGED
        if kind not in LIBRARY and place in ("background", "picture"):
            continue                                       # an ordinary photo: its own rules apply
        if kind not in ALLOWED[place]:
            return "art", MISUSED
        meta = a["meta"] or {}
        if meta.get("stand_in") is not False:                # unclear counts as a stand-in
            return "art_stand_in", STAND_IN
        if meta.get("withdrawn_at") and not ended_ok:
            return "art", STOPPED
        if kind == SCENE and developer_post:
            return "art", NOT_DEAL
        if kind == SCENE and unlike_general(p):
            return "art", unlike_general(p)
        if p.get("status") != "posted" and file_hash(a) != meta.get("sha256"):
            return "art", CHANGED
        if place == "patch" and not _patch_fits(p, a, asset_id):
            return "art", MISUSED
    return None


def _patch_fits(p: dict, a: dict, asset_id: str) -> bool:
    """A cleaned area belongs to one place on one original flyer."""
    d, m = claims.deal_of(p) or {}, a["meta"] or {}
    boxes = [b for b in p["composition"].get("patches") or [] if b.get("asset_id") == asset_id]
    return bool(d) and m.get("original_sha256") == d.get("sha256") and all([round(float(b.get(k) or 0), 5) for k in "xywh"] == m.get("area") for b in boxes)


def file_hash(a: dict) -> str | None:
    f = storage.asset_path(a)
    return hashlib.sha256(f.read_bytes()).hexdigest() if f.is_file() else None


def design_ok(design) -> bool:
    """A deal's design: only known parts, and only decoration that is in the library."""
    if design is None:
        return True
    if not deal_design.known(design):
        return False
    art = design["art"].get("asset_id")
    return not art or (_row(art) or {}).get("kind") == ART


# ------------------------------------------------------------------ the library

THEMES = {ART: {"geometric": "Geometric lines", "marble": "Marble veins", "waves": "Flowing gold lines", "rays": "Fine rays", "mosaic": "Mosaic tiles"},
          SCENE: {"keys": "Keys on a table", "planning": "Notebook and coffee", "sunrise": "Sunrise over a calm horizon", "moving": "Moving boxes"}}
SHAPES = {"tall": (1024, 1280)}


def art_key(role: str, theme: str, palette: str, shape: str, version: str, variant: int = 1) -> str:
    """What the artwork is. No advert, caption, contact, price, code, layout, tick or date is part of it."""
    return hashlib.sha256(json.dumps([role, theme, palette, shape, version, variant]).encode()).hexdigest()[:24]


def find(key: str) -> dict | None:
    """The accepted artwork for exactly this, in use or stopped."""
    for a in db.query("SELECT * FROM assets WHERE kind IN (?,?) ORDER BY created_at DESC", (ART, SCENE)):
        if (a["meta"] or {}).get("key") == key:
            return a
    return None


def library(role: str | None = None, palette: str | None = None) -> list[dict]:
    """Accepted artwork that may be chosen now."""
    out = []
    for a in db.query("SELECT * FROM assets WHERE kind IN (?,?) ORDER BY created_at", (ART, SCENE)):
        m = a["meta"] or {}
        if not m.get("withdrawn_at") and role in (None, a["kind"]) and palette in (None, m.get("palette")) and (m.get("stand_in") is False or demo_folder()):
            out.append(a)
    return out


def public(a: dict) -> dict:
    m = a["meta"] or {}
    return {"id": a["id"], "role": a["kind"], "label": a["label"], "stand_in": m.get("stand_in") is not False} | {k: m.get(k) for k in ("theme", "palette", "shape", "accepted_at", "withdrawn_at", "sha256", "request_ref")}


def problems(im: Image.Image, role: str) -> list[str]:
    """What the app itself can see. It cannot see what a picture shows: a person answers for that."""
    out = []
    if role not in (ART, SCENE):
        return ["This is not a kind of artwork the app keeps."]
    if im.width < 1024 or im.height < 1280 or not 0.75 <= im.width / im.height <= 0.85:
        out.append("The picture does not have the size and shape that adverts need.")
    if max(ImageStat.Stat(im.convert("RGB").resize((64, 80))).stddev) < (1.0 if role == ART else 6.0):
        out.append("The picture is empty.")
    try:
        if permit_qr.read(im):
            out.append("There is a QR code on the picture.")
    except permit_qr.QrError as e:
        out.append(str(e))
    return out


CONFIRM = {ART: {"abstract": "It is only decoration: no building, room, view, water, garden or map.", "clear": "There are no words, numbers, logos, codes or people on it."},
           SCENE: {"general": "It does not look like a real project, building or place in Dubai.", "clear": "There are no words, numbers, logos, codes or recognisable people on it."}}


def accept(png: bytes, about: dict, confirmed) -> dict:
    """Put one checked picture into the library. ``about``: role, theme, palette, shape, version, key, request_ref and stand_in."""
    _need_on()
    if config.PHONE_MODE:
        raise CreativeError("Artwork is accepted on the laptop.")
    role = about.get("role")
    if role not in (ART, SCENE) or about.get("theme") not in THEMES[role]:
        raise CreativeError("This is not a kind of artwork the app keeps.")
    if about.get("stand_in") is not False and not demo_folder():
        raise CreativeError("Stand-in artwork can only be kept in a separate demonstration folder.")
    if set(CONFIRM[role]) - {x for x in confirmed or [] if isinstance(x, str)}:
        raise CreativeError("Look at the picture and tick both statements first. Not sure? Do not use it.")
    im = storage.read_upload(png).convert("RGB")
    bad = problems(im, role)
    if bad:
        raise CreativeError(bad[0])
    with db._lock:
        old = find(about["key"])
        if old and not (old["meta"] or {}).get("withdrawn_at"):
            return old
        clean = Image.new("RGB", im.size)
        clean.paste(im)                                     # pixels only, nothing hidden in the file
        a = storage.save_asset(clean, role, keep_alpha=True, source="Stand-in, not AI" if about.get("stand_in") is not False else "AI artwork, accepted by a person",
                               label=THEMES[role][about["theme"]])
        meta = {k: about.get(k) for k in ("role", "theme", "palette", "shape", "version", "key", "request_ref", "requested_at")}
        db.update("assets", "id", a["id"], {"meta": meta | {"stand_in": about.get("stand_in") is not False, "sha256": file_hash(a), "accepted_at": db.now_iso(),
                                                            "confirmed": sorted(CONFIRM[role])}})
        return _row(a["id"])


def withdraw(asset_id: str) -> None:
    """Stop using artwork. Unposted posts with it wait; posted ones stay as they were."""
    a = _row(asset_id)
    if not a or a["kind"] not in (ART, SCENE):
        raise KeyError(asset_id)
    if not (a["meta"] or {}).get("withdrawn_at"):
        db.update("assets", "id", asset_id, {"meta": dict(a["meta"] or {}, withdrawn_at=db.now_iso())})


def _look(im: Image.Image) -> list[int]:
    return list(im.convert("L").resize((24, 30), Image.BOX).tobytes())


def is_library_file(data: bytes) -> bool:
    """Is this upload one of the app's own artworks coming back as if it were a genuine photo? The same file, or the same
    picture saved again or resized. Made-up pictures from elsewhere, and cut-outs, cannot be recognised."""
    sha = hashlib.sha256(data).hexdigest()
    rows = db.query("SELECT * FROM assets WHERE kind IN (?,?,?)", LIBRARY)
    if any((a["meta"] or {}).get("sha256") == sha for a in rows):
        return True
    try:
        im = storage.read_upload(data).convert("RGB")
    except storage.UploadError:
        return False
    mine, colour = _look(im), ImageStat.Stat(im).mean
    for a in rows:
        old = storage.load_asset_image(a["id"]) if a["kind"] != PATCH else None
        if old is not None and abs(im.width / im.height - old.width / old.height) < 0.03 and max(abs(x - y) for x, y in zip(colour, ImageStat.Stat(old.convert("RGB")).mean)) < 6 \
                and sum(abs(x - y) for x, y in zip(mine, _look(old))) / len(mine) < 4:
            return True
    return False


# ------------------------------------------------------------------ what suits this deal (free, on this computer)

METHODS = {"adapt": "Keep the developer’s flyer in our frame", "rebuild": "Make our own advert from the checked details", "hold": "Finish the details first"}


def measure(p: dict, d: dict, info: dict | None = None) -> dict:
    """Plain measurements of this flyer and what is hidden on it. Nothing here reads or judges its words."""
    comp = p["composition"]
    a = _row(d.get("asset_id")) or {}
    hidden = [b for b in comp.get("patches") or [] if isinstance(b, dict)]
    covered = min(1.0, sum(max(0.0, float(b.get("w") or 0)) * max(0.0, float(b.get("h") or 0)) for b in hidden))
    cut = comp.get("cut_bottom")
    if cut:
        covered = min(1.0, covered + 1 - max(0.5, min(1.0, float(cut))))
    w, h = a.get("width") or 1, a.get("height") or 1
    strip = 330 if (d.get("permit") or {}).get("choice") == "qr" else 0
    scale = min(1032 / w, max(1, 1350 - 150 - 120 - strip - 48) / h)
    facts = d.get("facts") or {}
    return {"width": w, "height": h, "covered": round(covered, 3), "shown": round(min(1.0, scale * w / min(w, 1032)), 2),
            "facts": sorted(k for k in deal_facts.FIELDS if facts.get(k)), "agent_wording": bool(d.get("attention"))}


def recommend(p: dict, d: dict, info: dict | None = None) -> dict:
    """Adapt, rebuild or hold, with the reason in plain words. The app chooses; a person only looks at the result."""
    m = measure(p, d, info)
    why = None
    if m["agent_wording"]:
        why = "The flyer seems to show details that customers must not see."
    elif m["covered"] > 0.18:
        why = "A large part of the flyer is covered, which would look patchy."
    elif m["width"] < 800:
        why = "The flyer picture is small, so it would look soft."
    elif m["shown"] < 0.6:               # a square flyer above a permit strip is still fine; a tall one is not
        why = "The flyer’s small print would be hard to read on a phone."
    commercial = [k for k in m["facts"] if k != "conditions"]
    if not why:
        return {"method": "adapt", "why": "The flyer is clear enough to keep as it is.", "measures": m}
    if not commercial or not (d.get("project") and d.get("developer")):
        return {"method": "hold", "why": why + " Add the names and the details, and the app can make its own advert.", "measures": m}
    return {"method": "rebuild", "why": why, "measures": m}


def shape_of(d: dict, pic) -> dict:
    """Everything a design may depend on: which details exist and roughly how long they are. No wording at all."""
    facts = d.get("facts") or {}
    long = sum(len(str(v)) for v in facts.values()) + len(d.get("project") or "")
    return {"details": sorted(k for k in deal_facts.FIELDS if facts.get(k)), "words": "many" if long > 220 else "some" if long > 90 else "few",
            "picture": bool(pic)}


def local_designs(d: dict, pic, settings: dict, count: int = 4) -> list[dict]:
    """Free designs for this deal: always the same ones for the same flyer, each clearly different."""
    seed, shape = str(d.get("sha256") or d.get("asset_id") or ""), shape_of(d, pic)
    layouts = (["framed", "story", "side", "panel", "top"] if shape["words"] != "many" else ["story", "panel", "top"]) if pic else ["panel", "framed", "top"]
    frames = [f for f in deal_design.shuffled(["line", "corners", "double", "rounded"], seed)]
    pals = deal_design.shuffled(signature(settings), seed + "p")
    pats = deal_design.shuffled(["lines", "geometric", "rays", "marble"], seed + "a")
    out = []
    for i in range(min(count, len(layouts))):
        palette = pals[i % len(pals)]
        own = library(ART, palette)
        art = {"asset_id": own[i % len(own)]["id"]} if own and i % 2 == 0 else {"pattern": pats[i % len(pats)]}
        out.append({"palette": palette, "design": {"layout": layouts[i], "frame": frames[i % len(frames)] if pic else "plain", "art": art}, "by": "app"})
    return out


def options(p: dict, d: dict, settings: dict, extra: list[dict] = (), width: int = 420) -> list[dict]:
    """The designs that really work for this deal, drawn. One that has no room for every detail is not offered."""
    from . import permits
    comp = p["composition"]
    pic = comp.get("picture") if comp.get("style") == "clean" else None
    if pic and not permits.picture_ok(pic):
        pic = None
    out = []
    for o in [*extra, *local_designs(d, pic, settings)]:
        if not design_ok(o["design"]) or any(o["design"] == x["design"] and o["palette"] == x["palette"] for x in out):
            continue
        c = permits.composed({**comp, "style": "clean", "picture": pic, "palette": o["palette"], "design": o["design"]}, d)
        im, info = developer.render_developer(c, settings)
        if any(w["code"] in ("truncated", "content_omitted", "missing_background", "missing_source", "design_unknown") for w in info["warnings"]):
            continue
        im.thumbnail((width, width * 2))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=86)
        out.append(o | {"name": f"{deal_design.LAYOUTS[o['design']['layout']]}, {engine.get_palette(o['palette'])['name']}", "picture": pic, "image": buf.getvalue(),
                        "stand_in": deal_design.stand_in(o["design"]["art"].get("asset_id")), "shown": info["picture_shown"]})
    # suggestions first, then the free designs that show most of the property picture; badly cropped ones only if nothing else fits
    ranked = [o for o in out if o["by"] != "app"] + sorted((o for o in out if o["by"] == "app"), key=lambda o: -o["shown"])
    return [o for o in ranked if o["shown"] >= 0.35] or ranked[:2]


# ------------------------------------------------------------------ regular posts

PLAIN_LAYOUTS = ("skyline", "editorial", "insight", "neighbourhood", "lifestyle", "checklist", "services", "question", "bigword", "market_notes")
PATTERN_BACK = ("geometric", "gold_waves")
WINDOW = {"editorial", "lifestyle"}                 # a small picture window: a pattern in it looks empty
NO_PICTURE = {"bigword", "market_notes"}            # show no picture, so a genuine photo or a scene would silently vanish


def suits(layout: str, back: str, photo: bool) -> bool:
    if photo or back in ("scene", "library"):
        return layout not in NO_PICTURE and (photo or back == "scene" or layout not in WINDOW)
    return back == "keep" or layout not in WINDOW


def regular_ok(p: dict) -> str | None:
    """Why this post gets no new design here, or None."""
    comp = p.get("composition") or {}
    if p.get("status") == "posted" or p.get("deleted"):
        return "This post was already posted, so it is kept exactly as it was." if p.get("status") == "posted" else "This post is in Deleted posts."
    if claims.is_developer(p) or claims.made_from(p):
        return "Developer deals have their own designs."
    if comp.get("slides") or comp.get("layout") not in PLAIN_LAYOUTS or p.get("category") in ("listing", "testimonial", "review", "team", "deal"):
        return "New designs are for single pictures without a property, client or team member."
    return None


def is_scene(bg) -> bool:
    return isinstance(bg, dict) and bg.get("kind") == "asset" and (_row(bg.get("asset_id")) or {}).get("kind") == SCENE


def _own_photo(comp: dict) -> bool:
    """A photo someone chose is genuine material: a new design keeps it."""
    bg = comp.get("background") or {}
    if bg.get("kind") == "asset":
        return (_row(bg.get("asset_id")) or {}).get("kind") not in (ART, SCENE)
    return bg.get("kind") == "photo"


def regular_shape(p: dict) -> dict:
    comp = p["composition"]
    text = {k: v for k, v in (comp.get("text") or {}).items() if v not in (None, "", [])}
    used = {k for k in text if k not in engine._NOT_WORDS and k in engine.layout_fields(comp["layout"])}        # what is on the poster now
    layouts = [n for n in PLAIN_LAYOUTS if used <= engine.layout_fields(n) and engine.fits_points(n, text) and (not text.get("points") or n in engine.LIST_LIMITS)]
    photo = _own_photo(comp)
    layouts = [n for n in layouts if not photo or n not in NO_PICTURE]
    long = sum(len(str(v)) for v in _flat(text))
    return {"layouts": layouts, "photo": photo, "scene_ok": not unlike_general(p),
            "words": "many" if long > 260 else "some" if long > 110 else "few"}


def _regular_local(p: dict, shape: dict, settings: dict) -> list[dict]:
    seed = str(p["id"])
    layouts = deal_design.shuffled(shape["layouts"], seed) or []
    pals = deal_design.shuffled(signature(settings), seed + "p")
    backs = ["keep"] if shape["photo"] else deal_design.shuffled(list(PATTERN_BACK), seed + "b") + ["library"] + (["scene"] if shape["scene_ok"] else [])
    out = []
    for i in range(max(4, len(backs)) if layouts else 0):
        back = backs[i % len(backs)]
        turn = [n for n in layouts[i % len(layouts):] + layouts[:i % len(layouts)] if suits(n, back, shape["photo"])]
        if turn:
            fresh = [n for n in turn if n not in {o["layout"] for o in out}] or turn
            out.append({"layout": fresh[0], "palette": pals[i % len(pals)], "background": back, "by": "app"})
    return out


def regular_comp(p: dict, recipe: dict) -> dict | None:
    """The same post in another design: its words, contacts, reply word and any genuine photo stay as they are.
    None when the recipe asks for library artwork that is not there."""
    comp = {k: v for k, v in p["composition"].items() if k != "illustrative_tag"} | {"layout": recipe["layout"], "palette": recipe["palette"], "illustrative_tag": True}
    back = recipe["background"]
    if _own_photo(p["composition"]) or back == "keep":
        return comp
    if back in PATTERN_BACK:
        return comp | {"background": {"kind": "generated", "gen": back, "seed": 7}}
    own = library(ART, recipe["palette"]) if back == "library" else library(SCENE, recipe["palette"]) or library(SCENE)
    return comp | {"background": {"kind": "asset", "asset_id": own[0]["id"]}} if own else None


def regular_options(p: dict, settings: dict, extra: list[dict] = (), width: int = 420) -> list[dict]:
    """Designs that really work for this post, drawn on this computer."""
    from . import posts
    why = regular_ok(p)
    if why:
        raise CreativeError(why)
    shape, out, seen = regular_shape(p), [], [p["composition"]]
    for r in [*extra, *_regular_local(p, shape, settings)]:
        comp = regular_comp(p, r)
        if comp is None or r["layout"] not in shape["layouts"] or not suits(r["layout"], r["background"], shape["photo"]) or comp in seen:
            continue
        q = {**p, "composition": comp}
        images, info = engine.render_all(comp, settings)
        stand = stand_in_used(comp)
        why = hold(q)
        if posts.validate_rendered(q, settings, images, info)["blockers"] or (why and why[0] != "art_stand_in"):
            continue
        seen.append(comp)
        im = images[0].convert("RGB")
        im.thumbnail((width, width * 2))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=86)
        bg = _row((comp.get("background") or {}).get("asset_id"))
        out.append({k: r[k] for k in ("layout", "palette", "background", "by")} | {"name": f"{engine.LAYOUTS[r['layout']]}, {engine.get_palette(r['palette'])['name']}",
                   "image": buf.getvalue(), "stand_in": stand, "scene": bool(bg and bg["kind"] == SCENE)})
        if len(out) == 5:
            break
    return out


def stand_in_used(comp: dict) -> bool:
    rows = [_row(i) for _, i in _used(comp)]
    return any(a and a["kind"] in LIBRARY and (a["meta"] or {}).get("stand_in") is not False for a in rows)


def use_regular(pid: str, body: dict) -> dict:
    """Give a regular post one of these designs. It becomes a draft that needs a fresh look, like any other edit."""
    from . import creative_box, posts
    _need_on()
    with db._lock:
        p = posts.get(pid)
        if not p or p.get("deleted"):
            raise KeyError(pid)
        why = regular_ok(p)
        if why:
            raise CreativeError(why)
        r = {k: body.get(k) for k in ("layout", "palette", "background")}
        shape = regular_shape(p)
        creative_box.parse("regular", shape, json.dumps({"designs": [r]}))
        if not suits(r["layout"], r["background"], shape["photo"]):
            raise CreativeError("That picture does not work in this design. Choose one of the designs shown.")
        comp = regular_comp(p, r)
        if comp is None:
            raise CreativeError("That artwork is no longer in the library. Choose another design.")
        return posts.update(pid, {"composition": comp}, int(body.get("version") or 0))
