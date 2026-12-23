"""Golden Era's own advert permits for developer deals, and what each deal decided about its QR code (Milestone 2B).

In plain words:

* Off unless the app is started with GEP_DEAL_PERMITS=1 (and GEP_SINGLE_FLYER_DEALS=1). A deal started with it
  keeps the rule for good: switching off, copying, editing or another screen never clears it.
* A saved permit is never edited. A wrong or ended one is stopped, and a new one is saved.
* A permit is offered again only for the same project and developer, inside its dates. A new flyer, price or
  offer needs a person's confirmation that the permit covers it. Nothing is ever attached by itself.
* The app does not verify a permit with Dubai Land Department and does not judge its terms: a person compares the
  permit document and scans the code with a phone.
* Sample permits exist only in a demonstration data folder, are stamped on the picture and can never be approved.
"""
from __future__ import annotations

import hashlib
import json
import re

from . import config, creative, db, permit_qr, storage
from .content import deal_facts, offers

SAMPLE = "This uses a sample permit, for demonstration only. It can never be approved or posted."
NEEDED = "This advert needs our own advert permit. Add its QR code, or say why none is required."
AGAIN = "The flyer or the deal’s details changed after the permit was confirmed. Confirm the permit for this advert again."
OTHER = "The permit is for another project or developer. Choose or add the permit for this one."
GONE = "This permit is no longer used. Choose or add another one."
FILES = "The permit’s QR code or document is missing or was changed on this computer. Add the permit again."
PROMOTION = "This advert shows a promotion, but its permit was saved without one. Add the permit that covers the promotion."
DESIGN = "This design cannot show our advert permit. Start again with the developer’s flyer."
STRAY = "This design has a permit strip that does not belong to a checked developer deal. Start again with the developer’s flyer."
_PROMO = re.compile(r"\d\s?(?:%|per\s?cent)\s*(?:off|discount)|\b(?:discount\w*|waive\w*|cash\s?back|promotion\w*|launch price|free|gift|voucher|bonus)\b(?! to )", re.I)
_CODE = re.compile(r"(?=.*\d.*\d)[A-Za-z0-9][A-Za-z0-9 /.\-]{1,39}")


class PermitError(ValueError):
    """What is missing or wrong, in plain words."""


def on() -> bool:
    return bool(config.SINGLE_FLYER_DEALS and config.DEAL_PERMITS)


def demo() -> bool:
    """Only in a separate data folder, so a sample can never sit among real deals."""
    return bool(config.PERMIT_DEMO and config.DATA_DIR.resolve() != (config.APP_ROOT / "data").resolve())


def ruled(d: dict | None) -> bool:
    return bool(d and (d.get("permit_rule") or d.get("permit") or on()))


def get(permit_id: str | None) -> dict | None:
    return db.one("SELECT * FROM permits WHERE id=?", (permit_id or "",))


def _same(a, b) -> bool:
    return " ".join(str(a or "").split()).casefold() == " ".join(str(b or "").split()).casefold() != ""


def _today() -> str:
    return offers.now().date().isoformat()


def day(iso: str | None) -> str:
    return offers.label({"date": iso})


def cover_key(d: dict, words: str, exact: bool = False) -> str:
    """The advert a person confirmed the permit for: this flyer, these names and these details. A caption someone wrote
    counts too when there are no details that it must repeat, and always (exact) for an exemption."""
    facts = {k: v for k, v in (d.get("facts") or {}).items() if v}
    own = exact or (not facts and words != deal_facts.caption(d.get("project") or "", d.get("developer") or ""))
    blob = json.dumps([d.get("sha256"), d.get("project"), d.get("developer"), facts] + ([" ".join(words.split())] if own else []), sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode()).hexdigest()[:24]


# ------------------------------------------------------------------ files

def _files(asset_id: str) -> dict[str, str | None]:
    a = db.one("SELECT * FROM assets WHERE id=?", (asset_id or "",))
    paths = {"kept": config.DATA_DIR / "originals" / f"upload_{asset_id}.bin", "shown": storage.asset_path(a) if a else None}
    return {k: hashlib.sha256(f.read_bytes()).hexdigest() if f and f.is_file() else None for k, f in paths.items()}


def _files_ok(want: dict | None) -> bool:
    return bool(want) and all(None not in v.values() and _files(i) == v for i, v in want.items())


def add_code(data: bytes) -> dict:
    """The issued QR code: the exact upload is kept, and only the code itself is cut out, without loss."""
    found = permit_qr.issued(storage.read_upload(data))
    sample = demo()
    if sample:
        if found["text"] != permit_qr.SAMPLE_TEXT:
            raise PermitError("This is a demonstration, so only the sample QR code can be used here.")
        site, official = "SAMPLE", False
    else:
        site, official = permit_qr.site_of(found["text"])
    meta = {"payload_sha256": permit_qr.digest(found["text"]), "site": site, "official": official, "side": found["side"],
            "modules": found["modules"], "sample": sample}
    a = storage.save_asset(found["code"], "permit_qr", keep_alpha=True, original_bytes=data, label="Advert permit QR code", meta=meta)
    return {"id": a["id"], "site": site, "official": official, "sample": sample}


def add_document(data: bytes) -> dict:
    im = storage.read_upload(data).convert("RGB")
    im.thumbnail((config.MAX_STORED_EDGE, config.MAX_STORED_EDGE))
    return {"id": storage.save_asset(im, "permit_document", original_bytes=data, label="Permit document (private)")["id"]}


def _asset(asset_id, kind: str, ask: str) -> dict:
    a = db.one("SELECT * FROM assets WHERE id=? AND kind=?", (asset_id if isinstance(asset_id, str) else "", kind))
    if not a:
        raise PermitError(ask)
    return a


# ------------------------------------------------------------------ saving a permit

def _code(v, what: str) -> str:
    v = " ".join(str(v or "").split())
    if not _CODE.fullmatch(v):
        raise PermitError(f"Type the {what} exactly as it is printed on the permit.")
    return v


def _date(v, what: str) -> str:
    if not offers._day(v):
        raise PermitError(f"Enter the {what} printed on the permit.")
    return offers._day(v).isoformat()


def _yes_no(v, ask: str) -> int:
    if not isinstance(v, bool):
        raise PermitError(ask)
    return int(v)


def add(d: dict, body: dict) -> dict:
    """Save one of our own permits, for this deal's project and developer."""
    if not (d.get("project") and d.get("developer")):
        raise PermitError("Add the project and developer names to the deal first.")
    qr = _asset(body.get("qr_asset"), "permit_qr", "Add the permit’s QR code.")
    doc = _asset(body.get("doc_asset"), "permit_document", "Add a picture of the permit document.")
    if body.get("ours") is not True:
        raise PermitError("Confirm that this permit was issued to Golden Era Properties. A developer’s own permit is not enough.")
    meta = qr["meta"]
    if bool(meta.get("sample")) != demo():
        raise PermitError(SAMPLE)
    row = {"number": _code(body.get("number"), "permit number"), "project": d["project"], "developer": d["developer"],
           "starts": _date(body.get("starts"), "start date"), "ends": _date(body.get("ends"), "end date"),
           "promotion": _yes_no(body.get("promotion"), "Say whether the permit is for a promotion, such as a discount."),
           "off_plan": _yes_no(body.get("off_plan"), "Say whether the project is still being built (off-plan).")}
    if row["ends"] < row["starts"]:
        raise PermitError("The end date is before the start date. Check both on the permit.")
    if row["ends"] < _today():
        raise PermitError(f"This permit ended on {day(row['ends'])}, so it cannot be used.")
    if row["off_plan"]:
        try:
            row["location"] = deal_facts.clean("location", body.get("location"))
        except deal_facts.FactError as e:
            raise PermitError(str(e)) from e
        if not row["location"]:
            raise PermitError("Off-plan adverts show the project’s location. Add it.")
        row |= {"project_no": _code(body.get("project_no"), "project number"), "escrow_no": _code(body.get("escrow_no"), "escrow account number")}
    for old in db.query("SELECT * FROM permits WHERE withdrawn_at IS NULL AND ends >= ?", (_today(),)):
        if _same(old["number"], row["number"]) or old["payload_sha256"] == meta["payload_sha256"]:
            raise PermitError(f"This permit is already saved for {old['project']} by {old['developer']}. If that one is wrong, stop using it first.")
    row |= {"id": db.new_id(), "qr_asset": qr["id"], "doc_asset": doc["id"], "files": {i: _files(i) for i in (qr["id"], doc["id"])},
            "payload_sha256": meta["payload_sha256"], "site": meta["site"], "side": meta["side"], "modules": meta["modules"],
            "sample": int(demo()), "covers": [], "created_at": db.now_iso()}
    db.insert("permits", row)
    return get(row["id"])


def withdraw(permit_id: str) -> None:
    if not get(permit_id):
        raise KeyError(permit_id)
    db.execute("UPDATE permits SET withdrawn_at=? WHERE id=? AND withdrawn_at IS NULL", (offers.now().isoformat(), permit_id))


# ------------------------------------------------------------------ may this permit be used for this advert?

def promoted(d: dict, words: str = "") -> bool:
    """Does the wording offer something extra? Only typed words are read; a person compares the flyer itself."""
    f = d.get("facts") or {}
    return bool(f.get("offer")) or bool(_PROMO.search(" \n ".join([words, *f.values()])))


def refusal(m: dict | None, d: dict, words: str = "") -> tuple[str, str] | None:
    """(code, reason) when this saved permit cannot be used for this deal now."""
    if not m:
        return "permit", GONE
    if not (_same(m["project"], d.get("project")) and _same(m["developer"], d.get("developer"))):
        return "permit", OTHER
    if promoted(d, words) and not m["promotion"]:            # before the dates: an ended permit never hides it
        return "permit", PROMOTION
    if m["withdrawn_at"]:
        return "permit_ended", GONE
    if m["ends"] < _today():
        return "permit_ended", f"The advert permit ended on {day(m['ends'])}. Add the new permit before using this advert."
    if m["starts"] > _today():
        return "permit", f"The advert permit starts on {day(m['starts'])}. This advert cannot be used before that day."
    return None


def suggestions(d: dict, words: str) -> list[dict]:
    """Saved permits for the same project and developer that can be used today. The person chooses."""
    key = cover_key(d, words)
    return [public(m) | {"known": key in m["covers"]} for m in db.query("SELECT * FROM permits ORDER BY ends DESC")
            if not refusal(m, d, words) and bool(m["sample"]) == demo() and _files_ok(m["files"])]


def public(m: dict) -> dict:
    return {k: m[k] for k in ("id", "number", "project", "developer", "starts", "ends", "location", "project_no", "escrow_no", "site", "qr_asset", "doc_asset")} \
        | {"promotion": bool(m["promotion"]), "off_plan": bool(m["off_plan"]), "sample": bool(m["sample"]), "ends_label": day(m["ends"])}


def decide_qr(d: dict, body: dict, words: str) -> dict:
    m = get(body.get("permit_id"))
    why = refusal(m, d, words)
    if why:
        raise PermitError(why[1])
    if bool(m["sample"]) != demo():
        raise PermitError(SAMPLE)
    if not _files_ok(m["files"]):
        raise PermitError(FILES)
    key = cover_key(d, words)
    if key not in m["covers"]:
        if body.get("covers") is not True:
            raise PermitError("Compare the permit document with this advert, then confirm that it covers it.")
        db.update("permits", "id", m["id"], {"covers": m["covers"] + [key]})
    return {"choice": "qr", "permit_id": m["id"], "for": key, "at": db.now_iso()}


def decide_exempt(d: dict, body: dict, words: str) -> dict:
    """No QR code, only with a written confirmation from DLD/RERA for this very advert."""
    doc = _asset(body.get("doc_asset"), "permit_document", "Add the written confirmation from DLD or RERA. Without it, add the QR code or finish later.")
    who, ref = (" ".join(str(body.get(k) or "").split())[:120] for k in ("confirmed_by", "reference"))
    if len(ref) < 3 or not re.search(r"\d", ref):
        raise PermitError("Add the reference of the written confirmation.")
    if len(who) < 3:
        raise PermitError("Add who at DLD or RERA confirmed it.")
    if body.get("covers") is not True:
        raise PermitError("Read the written confirmation, then confirm that it covers this advert.")
    ends = _date(body.get("ends"), "last day of the confirmation") if body.get("ends") else None
    if ends and ends < _today():
        raise PermitError(f"This confirmation ended on {day(ends)}, so it cannot be used.")
    number = "" if body.get("no_number") is True else _code(body.get("number"), "permit number (or confirm that none is required)")
    return {"choice": "exempt", "doc_asset": doc["id"], "files": {doc["id"]: _files(doc["id"])}, "reference": ref, "confirmed_by": who, "number": number,
            "ends": ends, "for": cover_key(d, words, exact=True), "at": db.now_iso()} | ({"sample": True} if demo() else {})


# ------------------------------------------------------------------ the design

def strip(d: dict) -> dict | None:
    """What the picture shows about the permit. Always made from the saved record, never typed into a design."""
    rec = d.get("permit") or {}
    m = get(rec.get("permit_id")) if rec.get("choice") == "qr" else None
    out: dict = {}
    if m:
        out = {"asset_id": m["qr_asset"], "side": m["side"], "modules": m["modules"], "number": m["number"], "lines": []}
        if m["off_plan"]:
            out["lines"] = [f"{m['project']} by {m['developer']}, {m['location']}", f"Project no. {m['project_no']}", f"Escrow account {m['escrow_no']}"]
    elif rec.get("choice") == "exempt" and rec.get("number"):
        out = {"number": rec["number"], "lines": []}
    if demo() or rec.get("sample") or (m or {}).get("sample"):
        out["sample"] = True
    return out or None


def composed(comp: dict, d: dict | None) -> dict:
    """The design with its permit strip and, for the clean advert, exactly the deal's own names and details."""
    if not ruled(d) or comp.get("layout") != "developer" or comp.get("slides"):
        return comp
    out = {k: v for k, v in comp.items() if k not in ("permit", "style", "picture", "text", "design")}
    if comp.get("style") == "clean" and (d.get("route") or "direct") == "direct":
        facts = d.get("facts") or {}
        out |= {"style": "clean", "format": "portrait", "picture": comp.get("picture") or None,
                "text": {"project": d.get("project") or "", "developer": d.get("developer") or ""} | {k: facts[k] for k in deal_facts.FIELDS if facts.get(k)}}
        out |= {"design": comp["design"]} if comp.get("design") else {}
    s = strip(d)
    return out | ({"permit": s} if s else {})


def picture_ok(pic) -> bool:
    """A clean advert's picture: a part of the flyer, or a picture someone added. Never another developer's flyer."""
    if not pic:
        return True
    if not isinstance(pic, dict):
        return False
    if set(pic) == {"asset_id"}:
        return bool(db.one("SELECT id FROM assets WHERE id=? AND kind='background'", (pic["asset_id"],)))
    try:
        x, y, w, h = (float(pic[k]) for k in "xywh")
    except (KeyError, TypeError, ValueError):
        return False
    return set(pic) == set("xywh") and 0 <= x and 0 <= y and 0.05 <= w <= 1.0001 - x and 0.05 <= h <= 1.0001 - y


# ------------------------------------------------------------------ the one rule

def hold(p: dict, d: dict | None, words: str, ended_ok: bool = False) -> tuple[str, str] | None:
    """(code, reason) when the permit side of an unposted post is not settled. Asked again at every approval and hand-over."""
    comp = p.get("composition") or {}
    if not ruled(d):
        parts = [comp] + [x for x in comp.get("slides") or [] if isinstance(x, dict)]
        return ("permit", STRAY) if any(x.get("permit") or x.get("style") == "clean" for x in parts) else None
    rec = d.get("permit") or {}
    if comp.get("layout") != "developer" or comp.get("slides"):
        return "permit", DESIGN
    if rec.get("choice") == "qr":
        m = get(rec["permit_id"])
        why = refusal(m, d, words)
        if why and not (ended_ok and why[0] == "permit_ended"):
            return why
        files, sample = m["files"], m["sample"]
    elif rec.get("choice") == "exempt":
        files, sample = rec["files"], rec.get("sample")
        if rec.get("ends") and rec["ends"] < _today() and not ended_ok:
            return "permit_ended", f"The written confirmation ended on {day(rec['ends'])}. Settle the permit again before using this advert."
    else:
        return "permit", NEEDED
    if sample or demo():
        return "permit_sample", SAMPLE
    if rec.get("for") != cover_key(d, words, exact=rec["choice"] == "exempt"):
        return "permit", AGAIN
    if p.get("status") == "draft" and not _files_ok(files):
        return "permit", FILES
    if comp != composed(comp, d) or not picture_ok(comp.get("picture")) or not creative.design_ok(comp.get("design")):
        return "permit", "The design does not match the deal’s details. Open the deal and save it again."
    return None


def last_day(d: dict | None) -> str | None:
    """The last day this advert may be used, as far as its permit goes: its end, or the day someone stopped it."""
    rec = (d or {}).get("permit") or {}
    m = get(rec.get("permit_id")) if rec.get("choice") == "qr" else None
    return min(m["ends"], (m["withdrawn_at"] or "9999")[:10]) if m else rec.get("ends") or None


def first_day(d: dict | None) -> str | None:
    rec = (d or {}).get("permit") or {}
    return (get(rec.get("permit_id")) or {}).get("starts") if rec.get("choice") == "qr" else None


def check_picture(im, d: dict | None) -> None:
    """Read the codes on a finished picture back. Raises permit_qr.QrError; nothing is guessed without a reader."""
    if not ruled(d):
        return
    rec = d.get("permit") or {}
    m = get(rec.get("permit_id")) if rec.get("choice") == "qr" else None
    permit_qr.check(im, m["payload_sha256"] if m else None)


