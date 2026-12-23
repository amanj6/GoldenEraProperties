"""Cleaning one marked, decorative area of a flyer (Milestone 2C, C4). The web app uses this file; it sends nothing.

1. The free cover is always tried first, and where it looks good nothing else is offered.
2. A person marks the area, and marks the property picture, the commercial details and the permit or its code (or says
   the flyer has none). An area that touches any of them, a code or something that looks like a photo is refused.
3. The request picture holds only a small part around the area. The marked area itself, everything already covered and
   every protected part in it are painted over first, so an agent's name or number cannot be in it.
4. Of what comes back, only pixels inside the marked area are used. Everything else stays exactly as it was.
5. A person compares it with the original before it is used, and the whole advert is still checked and approved afterwards.

The app cannot read the flyer or know what a mark leaves out: a person answers for the marks. Where private storage is
not certain (always on Windows) nothing is prepared."""
from __future__ import annotations

import base64
import hashlib
import io
import json
import re

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps, ImageStat

from . import config, creative, db, deals, permit_qr, posts, storage
from .content import offers
from .creative import CreativeError
from .render import developer

VERSION = "clean-1"
SIZE = (1024, 1280)
PROTECTED = {"picture": "the property picture", "terms": "prices, details or small print", "permit": "a permit number or code"}
CONFIRM = {"decorative": "The marked area is only decoration with an agent’s details on it. I can read every line in it.",
           "marked": "I marked every part of the flyer that must not be touched.",
           "edit": "The developer allows us to edit this flyer.",
           "ai": "The developer also allows us to send a part of it to an AI service."}
LOOKED = {"private": "No name, phone number, email, licence number, face, logo or code can be seen on this picture."}
COMPARED = {"same": "I compared it with the original: nothing about the property or the offer changed.",
            "clean": "The agent’s details are gone from this area, and nothing was added."}
# words that must stay on an advert, or that belong to someone's licence: such an area is never cleaned
_KEEP = re.compile(r"permit|trakheesi|\bdld\b|\brera\b|\baed\b|\bdhs?\b|price|%|payment|plan\b|\bterms?\b|t\s*&\s*c|condition|appl(?:y|ies)|offer|discount|subject to|handover|completion|"
                   r"available|starting|from\s+[\d$]|\bbed|sq\.?\s*ft|sqft|limited|valid|until|expires?|[*†‡]", re.I)
MAX_AREA, MARGIN = 0.10, 0.01
HIDDEN = (127, 127, 127)


def for_deals() -> bool:
    return creative.for_deals()


def _box(b, what: str = "area") -> list[float]:
    try:
        x, y, w, h = (round(float(b[k]), 5) for k in "xywh")
    except (KeyError, TypeError, ValueError) as e:
        raise CreativeError(f"Mark the {what} on the flyer first.") from e
    if not (0 <= x and 0 <= y and w >= 0.01 and h >= 0.006 and x + w <= 1.00001 and y + h <= 1.00001):       # also refuses "not a number"
        raise CreativeError(f"Mark the {what} on the flyer first.")
    return [x, y, w, h]


def _px(area, size) -> tuple[int, int, int, int]:
    return developer._rect_px(dict(zip("xywh", area)), size)


def _touch(a, b, margin: float = MARGIN) -> bool:
    return a[0] - margin < b[0] + b[2] and b[0] - margin < a[0] + a[2] and a[1] - margin < b[1] + b[3] and b[1] - margin < a[1] + a[3]


def key(original_sha256: str, area: list[float]) -> str:
    """The clean-up itself: this original file, this area, this wording version. Nothing else can lead to another request."""
    return hashlib.sha256(json.dumps([original_sha256, area, VERSION]).encode()).hexdigest()[:24]


# ------------------------------------------------------------------ what the area looks like

def _around(box, size, part: float = 0.6, least: int = 48) -> tuple[int, int, int, int]:
    x0, y0, x1, y1 = box
    mx, my = max(least, int((x1 - x0) * part)), max(least, int((y1 - y0) * part))
    return max(0, x0 - mx), max(0, y0 - my), min(size[0], x1 + mx), min(size[1], y1 + my)


def _ring(im: Image.Image, box) -> list[tuple]:
    """The pixels just around the area, never those inside it."""
    outer = _around(box, im.size, 0.0, 28)
    crop = im.convert("RGB").crop(outer)
    keep = Image.new("L", crop.size, 255)
    ImageDraw.Draw(keep).rectangle([box[0] - outer[0], box[1] - outer[1], box[2] - outer[0] - 1, box[3] - outer[1] - 1], fill=0)
    return [p for p, k in zip(crop.getdata(), keep.getdata()) if k]


def texture(im: Image.Image, box) -> float:
    """How patterned the surroundings are: 0 is plain or gently graded, which the free cover handles well."""
    outer = _around(box, im.size, 0.0, 28)
    grey = im.convert("L").crop(outer)
    diff = ImageChops.difference(grey, grey.filter(ImageFilter.GaussianBlur(8)))
    ImageDraw.Draw(diff).rectangle([box[0] - outer[0], box[1] - outer[1], box[2] - outer[0] - 1, box[3] - outer[1] - 1], fill=0)
    return ImageStat.Stat(diff).mean[0]


def _rough(im: Image.Image) -> float:
    grey = im.convert("L")
    return ImageStat.Stat(ImageChops.difference(grey, grey.filter(ImageFilter.GaussianBlur(8)))).mean[0]


def photo_like(im: Image.Image, box) -> bool:
    """Many different colours around the area, as in a photograph. A sign, not proof: the marks and the person come first."""
    px = _ring(im, box)
    if not px:
        return True
    seen: dict = {}
    for r, g, b in px:
        k = (r >> 4, g >> 4, b >> 4)
        seen[k] = seen.get(k, 0) + 1
    return sum(sorted(seen.values(), reverse=True)[:24]) / len(px) < 0.6


FREE_GOOD = 3.0


def _original(d: dict) -> Image.Image:
    im = storage.load_asset_image(d["asset_id"]) if posts.deal_original(d) else None
    if im is None:
        raise CreativeError(posts.DEAL_ORIGINAL)
    return im.convert("RGB")


def check(p: dict, d: dict, body: dict) -> dict:
    """The plan for one area, or an error saying why AI clean-up is refused there."""
    area, im = _box(body.get("area")), _original(d)
    if area[2] * area[3] > MAX_AREA:
        raise CreativeError("This area is too large to clean. Mark only the agent’s details, or use our own advert.")
    marks, none = body.get("protected"), body.get("none")
    if not isinstance(marks, list) or not isinstance(none, list):
        raise CreativeError("Mark the property picture, the details and the permit on the flyer first.")
    found = []
    for m in marks:
        kind = m.get("kind") if isinstance(m, dict) else None
        if kind not in PROTECTED:
            raise CreativeError("Mark the property picture, the details and the permit on the flyer first.")
        found.append({"kind": kind, "box": _box(m, "protected part")})
    for kind, name in PROTECTED.items():
        if (kind in none) == any(m["kind"] == kind for m in found):          # exactly one answer for each
            raise CreativeError(f"Mark {name} on the flyer, or say that it has none.")
    pic = p["composition"].get("picture")
    if isinstance(pic, dict) and set(pic) == set("xywh"):
        found.append({"kind": "picture", "box": _box(pic)})
    for m in found:
        if _touch(area, m["box"]):
            raise CreativeError(f"This area touches {PROTECTED[m['kind']]}, so it is never changed. Mark a smaller area, or use our own advert.")
    given = body.get("confirmed")
    if set(CONFIRM) - {x for x in given or [] if isinstance(x, str)}:
        raise CreativeError("Please tick each statement first. Not sure? Use the plain cover or our own advert.")
    lines = [x.strip() for x in str(body.get("lines") or "").splitlines() if x.strip()]
    if not lines:
        raise CreativeError("Type every line that is written in the marked area.")
    if any(_KEEP.search(x) for x in lines):
        raise CreativeError("The marked area seems to hold more than the agent’s details. Prices, conditions and permits are never removed. Mark a smaller area.")
    if any(ord(ch) > 0x24f and ch.isalpha() for x in lines for ch in x):
        raise CreativeError("The app cannot check these letters, so this area is never changed. Use the plain cover or our own advert.")
    by = {k: " ".join(str((body.get("permission") or {}).get(k) or "").split())[:160] for k in ("by", "date", "reference")}
    if not all(by.values()) or not re.fullmatch(r"\d{4}-\d\d-\d\d", by["date"]) or by["date"] > offers.now().date().isoformat():
        raise CreativeError("Write who at the developer gave permission, on which day, and where it is written (for example the email).")
    box = _px(area, im.size)
    try:
        for c in permit_qr.read(im):
            w, h = (c.box[2] - c.box[0]) / im.width, (c.box[3] - c.box[1]) / im.height
            if _touch(area, [c.box[0] / im.width, c.box[1] / im.height, w, h], max(0.03, 0.2 * w)):        # with the empty edge a code needs
                raise CreativeError("There is a QR code in or beside this area, and it may be a permit. It is never changed by AI.")
    except permit_qr.QrError as e:
        raise CreativeError(str(e)) from e
    if photo_like(im, box):
        raise CreativeError("This area looks like part of a photograph, so it is never changed. Use our own advert instead.")
    if texture(im, box) < FREE_GOOD:
        raise CreativeError("The free plain cover looks good here, so nothing else is needed.")
    return {"area": area, "protected": found, "original_sha256": d["sha256"], "key": key(d["sha256"], area), "permission": by}      # the typed lines are not kept


def _others(comp: dict, area: list[float]) -> list[dict]:
    """The covers already on the flyer, apart from this very area."""
    return [b for b in comp.get("patches") or [] if isinstance(b, dict) and [round(float(b.get(k) or 0), 5) for k in "xywh"] != area]


def frame(size, area) -> tuple[tuple[int, int, int, int], tuple[int, int], float]:
    """(part of the flyer that is sent, its place on the request picture, scale)."""
    box = _px(area, size)
    part = _around(box, size)
    w, h = part[2] - part[0], part[3] - part[1]
    scale = min(SIZE[0] / w, SIZE[1] / h)
    return part, ((SIZE[0] - int(w * scale)) // 2, (SIZE[1] - int(h * scale)) // 2), scale


def request_picture(p: dict, d: dict, plan: dict) -> bytes:
    """Exactly what would leave the laptop: no hidden data, and nothing of the marked area, other covers or protected parts."""
    im = _original(d)
    part, at, scale = frame(im.size, plan["area"])
    draw = ImageDraw.Draw(im)
    for b in [plan["area"]] + [m["box"] for m in plan["protected"]] + [_loose(b) for b in _others(p["composition"], plan["area"])]:
        x0, y0, x1, y1 = _px(b, im.size)
        draw.rectangle([x0 - 2, y0 - 2, x1 + 1, y1 + 1], fill=HIDDEN)            # a hair more, so soft edges cannot show through
    cut = im.crop(part)
    out = Image.new("RGB", SIZE, HIDDEN)
    out.paste(cut.resize((max(1, int(cut.width * scale)), max(1, int(cut.height * scale))), Image.LANCZOS), at)
    x0, y0, x1, y1 = _on_request(im.size, plan["area"])
    ImageDraw.Draw(out).rectangle([x0, y0, x1 - 1, y1 - 1], fill=HIDDEN)
    if any(lo != 127 or hi != 127 for lo, hi in out.crop((x0, y0, x1, y1)).getextrema()):
        raise CreativeError("The agent’s details could not be hidden, so nothing was prepared.")
    buf = io.BytesIO()
    out.save(buf, "PNG")
    return buf.getvalue()


def _loose(b: dict) -> list[float]:
    return [max(0.0, min(1.0, float(b.get(k) or 0))) for k in "xywh"]


def _on_request(size, area) -> tuple[int, int, int, int]:
    part, at, scale = frame(size, area)
    x0, y0, x1, y1 = _px(area, size)
    return (at[0] + int((x0 - part[0]) * scale), at[1] + int((y0 - part[1]) * scale), at[0] + int((x1 - part[0]) * scale), at[1] + int((y1 - part[1]) * scale))


# ------------------------------------------------------------------ what came back

def area_pixels(d: dict, plan: dict, png: bytes) -> Image.Image:
    """Only the marked area of the answer, at the flyer's own size. Everything else in it is thrown away here."""
    try:
        got = storage.read_upload(png).convert("RGB")
    except storage.UploadError as e:
        raise CreativeError("The cleaned picture could not be used.") from e
    if got.size != SIZE:
        raise CreativeError("The cleaned picture has another size than was asked for, so it is not used.")
    im = _original(d)
    x0, y0, x1, y1 = _px(plan["area"], im.size)
    new = got.crop(_on_request(im.size, plan["area"])).resize((x1 - x0, y1 - y0), Image.LANCZOS)
    ring = _ring(im, (x0, y0, x1, y1))
    if _unfilled(list(new.getdata())) > _unfilled(ring) + 0.02:
        raise CreativeError("A part of the marked area came back empty, so it is not used.")
    if max(abs(ImageStat.Stat(new).mean[i] - sum(p[i] for p in ring) / len(ring)) for i in range(3)) > 60:
        raise CreativeError("The cleaned area does not match its surroundings, so it is not used.")
    limit = max(FREE_GOOD, texture(im, (x0, y0, x1, y1)))
    if _rough(new) > 2.5 * limit or _odd_spot(new, ring):
        raise CreativeError("Something seems to have been added in the cleaned area, so it is not used.")
    try:
        codes = permit_qr.read(_in_place(im, plan["area"], new).crop(_around((x0, y0, x1, y1), im.size)))
    except permit_qr.QrError as e:
        raise CreativeError(str(e)) from e
    if codes:
        raise CreativeError("There is a QR code in the cleaned area, so it is not used.")
    return new


def _odd_spot(new: Image.Image, ring: list) -> bool:
    """A small bright, dark or coloured mark that the surroundings do not have (a figure or logo, for example)."""
    lo, hi = [min(p[i] for p in ring) - 45 for i in range(3)], [max(p[i] for p in ring) + 45 for i in range(3)]
    px = list(new.getdata())
    return sum(any(not lo[i] <= p[i] <= hi[i] for i in range(3)) for p in px) > max(12, len(px) * 0.002)


def _unfilled(px) -> float:
    """The part that still has the flat colour the area was hidden with."""
    return sum(all(abs(v - h) <= 4 for v, h in zip(p, HIDDEN)) for p in px) / max(1, len(px))


def _in_place(im: Image.Image, area, new: Image.Image) -> Image.Image:
    x0, y0, _, _ = _px(area, im.size)
    out = im.copy()
    out.paste(new, (x0, y0))
    return out


def result_file(k: str):
    return config.ai_trial_dir() / "cleanups" / f"{k}.png"


def _saved(k: str) -> tuple[bytes, dict] | None:
    """The private answer, read through the same checks as every private flyer file. Loaded only when it is needed;
    nothing in the web app calls the part that sends."""
    if config.PHONE_MODE or not result_file(k).parent.is_dir():
        return None
    from . import flyer_openai
    from .ai_budget import BudgetRefused
    try:
        png, note = flyer_openai.private_read(result_file(k)), flyer_openai.private_read(result_file(k).with_suffix(".json"))
        about = json.loads(note) if note else None
    except (BudgetRefused, ValueError):
        return None
    if not png or not isinstance(about, dict):
        return None
    from . import ai_trial                     # the request itself says whose result this is and whether it is a stand-in
    o = ai_trial.origin(about.get("request_ref"))
    ok = o and o["target"] == f"creative-clean:{k}" and o["target_version"] == VERSION and o["data"].get("usable") is True \
        and about == {"sha256": hashlib.sha256(png).hexdigest(), "request_ref": o["item_id"], "stand_in": not o["genuine"]} and o["data"].get("sha256") == about["sha256"]
    return (png, about) if ok else None


# ------------------------------------------------------------------ the screen

def _deal(pid: str) -> tuple[dict, dict]:
    if not for_deals():
        raise CreativeError("Cleaning an area is switched off at the moment. The deal is kept safely.")
    p, d = deals._deal(pid)
    if p["status"] == "posted" or posts.deal_route(p) != "direct":
        raise CreativeError("This deal cannot be changed here.")
    return p, d


def _show(im: Image.Image, part, strong: bool = False) -> str:
    out = im.crop(part)
    if strong:                                   # faint additions become visible
        out = ImageOps.autocontrast(out, cutoff=1)
    out.thumbnail((900, 900))
    return deals._picture(out)


def try_free(pid: str, body: dict) -> dict:
    """The free cover on one area, beside the original, and what the app thinks of it. Changes nothing."""
    p, d = _deal(pid)
    area, im = _box(body.get("area")), _original(d)
    box = _px(area, im.size)
    part = _around(box, im.size)
    good = texture(im, box) < FREE_GOOD
    return {"good": good, "before": _show(im, part), "after": _show(developer.apply_patches(im, [dict(zip("xywh", area), mode="smooth")]), part),
            "note": "The plain cover looks good here." if good else "The plain cover may look patchy here, because the background has a pattern."}


def save_plan(pid: str, body: dict) -> dict:
    """Keep the marks, so that the area can be cleaned from the command window. Sends nothing."""
    with db._lock:
        p, d = _deal(pid)
        if not posts.same_version(p, body.get("version")):
            raise posts.Conflict(deals.CHANGED)
        plan = check(p, d, body)
        return deals._write(p, dict(d, cleanup=plan | {"at": db.now_iso()}))


def looked(pid: str, body: dict) -> dict:
    """A person looked at exactly the picture that would leave the laptop, and saw nothing private on it."""
    with db._lock:
        p, d = _deal(pid)
        if not posts.same_version(p, body.get("version")):
            raise posts.Conflict(deals.CHANGED)
        plan = plan_of(d)
        sha = hashlib.sha256(request_picture(p, d, plan)).hexdigest()
        if body.get("picture") != sha:
            raise posts.Conflict("The picture changed after you looked at it. Please look again.")
        if set(LOOKED) - {x for x in body.get("confirmed") or [] if isinstance(x, str)}:
            raise CreativeError("Look at the picture and tick the statement. Something private on it? Cover it on the flyer first.")
        return deals._write(p, dict(d, cleanup=plan | {"looked": {"picture": sha, "at": db.now_iso()}}))


def plan_of(d: dict) -> dict:
    plan = d.get("cleanup")
    if not isinstance(plan, dict) or plan.get("original_sha256") != d.get("sha256") or plan.get("key") != key(d.get("sha256"), plan.get("area")):
        raise CreativeError("Mark the area on the deal’s screen first.")
    return plan


def view(pid: str) -> dict:
    p, d = _deal(pid)
    out = {"version": p["version"], "patches": p["composition"].get("patches") or [], "asset_id": d["asset_id"], "protected": PROTECTED, "confirm": CONFIRM,
           "compared": COMPARED, "plan": d.get("cleanup"), "result": None, "note": None, "request": None, "look": LOOKED}
    if not d.get("cleanup"):
        return out
    plan = plan_of(d)
    saved = _saved(plan["key"])
    if not saved:
        png = request_picture(p, d, plan)
        sha = hashlib.sha256(png).hexdigest()
        out["request"] = {"picture": sha, "image": "data:image/png;base64," + base64.b64encode(png).decode(), "looked": (plan.get("looked") or {}).get("picture") == sha}
    if saved:
        im = _original(d)
        part = _around(_px(plan["area"], im.size), im.size)
        try:
            new = area_pixels(d, plan, saved[0])
            out["result"] = {"sha256": saved[1]["sha256"], "stand_in": saved[1].get("stand_in") is not False, "before": _show(im, part), "after": _show(_in_place(im, plan["area"], new), part),
                             "strong": _show(_in_place(im, plan["area"], new), part, True)}
        except CreativeError as e:
            out["note"] = str(e)
    return out


def accept(pid: str, body: dict) -> dict:
    """Use the cleaned area on this one flyer, after a person compared it. The advert still needs every check and approval."""
    with db._lock, db.tx():
        p, d = _deal(pid)
        if not posts.same_version(p, body.get("version")):
            raise posts.Conflict(deals.CHANGED)
        plan = plan_of(d)
        saved = _saved(plan["key"])
        if not saved or body.get("sha256") != saved[1]["sha256"]:
            raise posts.Conflict("The cleaned picture is not the one you looked at. Please look again.")
        if set(COMPARED) - {x for x in body.get("confirmed") or [] if isinstance(x, str)}:
            raise CreativeError("Compare it with the original and tick both statements first.")
        if saved[1].get("stand_in") is not False and not creative.demo_folder():
            raise CreativeError("Stand-in artwork can only be kept in a separate demonstration folder.")
        # the deal may have changed since the marks were made (for example another property picture was chosen)
        pic = p["composition"].get("picture")
        if isinstance(pic, dict) and set(pic) == set("xywh") and _touch(plan["area"], _box(pic)):
            raise CreativeError(f"This area touches {PROTECTED['picture']}, so it is never changed. Mark a smaller area, or use our own advert.")
        new = area_pixels(d, plan, saved[0])
        a = storage.save_asset(new, creative.PATCH, keep_alpha=True, label="Cleaned area", source="Stand-in, not AI" if saved[1].get("stand_in") is not False else "AI clean-up, compared by a person")
        db.update("assets", "id", a["id"], {"meta": {"role": "clean", "key": plan["key"], "area": plan["area"], "original_sha256": d["sha256"], "version": VERSION,
                                                     "request_ref": saved[1].get("request_ref"), "stand_in": saved[1].get("stand_in") is not False,
                                                     "sha256": creative.file_hash(a), "accepted_at": db.now_iso()}})
        comp = dict(p["composition"], patches=_others(p["composition"], plan["area"]) + [dict(zip("xywh", plan["area"]), mode="clean", asset_id=a["id"])])
        return deals._write(p, {k: v for k, v in d.items() if k != "cleanup"}, composition=comp)


__all__ = ["check", "request_picture", "area_pixels", "view", "accept"]
