"""Golden Era's own advert permits for developer deals, and what each deal decided about its QR code (Milestone 2B).

In plain words:

* Every developer deal needs a settled permit before it can be used, on every route. The two switches
  (GEP_DEAL_PERMITS=1 and GEP_SINGLE_FLYER_DEALS=1) only show or hide the permit screens; they never lift this rule.
* Whether the project is still being built, what the permit covers and whether something extra is offered are answered by
  a person and kept. "Not sure", or words that say something else, hold the advert.
* A saved permit is never edited. A wrong or ended one is stopped, and a new one is saved.
* A permit is offered again only for the same project and developer, inside its dates. A new flyer, price or
  offer needs a person's confirmation that the permit covers it. Nothing is ever attached by itself.
* These rules are cautious policies of this app. Which of them the law requires is still an open question to DLD.
* The permit's QR code is the only permit file a person adds (owner's decision, 25 Dec 2026). When a permit is saved, a
  person confirms its details once; the app then checks the code on every finished picture itself. A document saved with
  an older permit is kept and can still be opened, but nothing depends on it.
* The app does not verify a permit with Dubai Land Department and does not judge its terms: that confirmation does.
* Sample permits exist only in a demonstration data folder, are stamped on the picture and can never be approved.
"""
from __future__ import annotations

import hashlib
import json
import re

from . import config, creative, db, permit_qr, storage
from .content import claims, deal_facts, offers, wording

SAMPLE = "This uses a sample permit, for demonstration only. It can never be approved or posted."
NEEDED = "This advert needs our own advert permit. Add its QR code, or say why none is required."
AGAIN = "The flyer or the deal’s details changed after the permit was confirmed. Confirm the permit for this advert again."
OTHER = "The permit is for another project or developer. Choose or add the permit for this one."
GONE = "This permit is no longer used. Choose or add another one."
FILES = "The permit’s QR code is missing or was changed on this computer. Add the permit again."
LETTER = "The written confirmation is missing or was changed on this computer. Settle the permit again."
PROMOTION = "This advert shows a promotion, but its permit was saved without one. Add the permit that covers the promotion."
DESIGN = "This design cannot show our advert permit. Start again with the developer’s flyer."
STRAY = "This design has a permit strip that does not belong to a checked developer deal. Start again with the developer’s flyer."
OLD = "This permit was saved before the app asked what it covers. Add it again with its QR code."
GAPS = "This permit was saved without everything our advert must show. Add it again with every detail."
UNKNOWN = "Adverts made from a developer’s flyer need our own advert permit. Open this post, type the project and developer, then add the permit."
NOW_OFF = " The permit screens are switched off on this computer; ask the family member who looks after the app."
OFF_PLAN_EXEMPT = ("An advert for an unfinished (off-plan) project without a QR code waits for now. This is our own caution, not a confirmed rule, until we know "
                   "what such an advert must still show. The written confirmation is kept.")
_CODE = re.compile(r"(?=.*\d.*\d)[A-Za-z0-9][A-Za-z0-9 /.\-]{1,39}")


class PermitError(ValueError):
    """What is missing or wrong, in plain words."""


def on() -> bool:
    return bool(config.SINGLE_FLYER_DEALS and config.DEAL_PERMITS)


def demo() -> bool:
    """Only in a separate data folder, so a sample can never sit among real deals."""
    return bool(config.PERMIT_DEMO and config.DATA_DIR.resolve() != (config.APP_ROOT / "data").resolve())


def ruled(d: dict | None) -> bool:
    """Every recorded deal follows the permit rule, whatever the switches say."""
    return bool(d)


def get(permit_id: str | None) -> dict | None:
    return db.one("SELECT * FROM permits WHERE id=?", (permit_id or "",))


def _same(a, b) -> bool:
    return " ".join(str(a or "").split()).casefold() == " ".join(str(b or "").split()).casefold() != ""


def _today() -> str:
    return offers.now().date().isoformat()


def day(iso: str | None) -> str:
    return offers.label({"date": iso})


def said(p: dict, words: str) -> str:
    """Everything typed that belongs to this advert: the caption (without the app's own lines), hashtags and title."""
    tags = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", str(p.get("hashtags") or "")).replace("#", " ")
    return "\n".join([words, tags, re.sub(r"(?: \(copy\))+$", "", str(p.get("title") or ""))])


def cover_key(d: dict, words: str) -> str:
    """The advert a person confirmed the permit for: this flyer, these names, these details and these words. Capitals,
    spaces, decoration and the full stop at a line's end do not count; every other change is asked about again."""
    facts = {k: wording.key(v) for k, v in (d.get("facts") or {}).items() if v}
    blob = json.dumps([d.get("sha256"), wording.key(d.get("project")), wording.key(d.get("developer")), facts, wording.key(words)], sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode()).hexdigest()[:24]


# ------------------------------------------------------------------ files

def _files(asset_id: str) -> dict[str, str | None]:
    a = db.one("SELECT * FROM assets WHERE id=?", (asset_id or "",))
    paths = {"kept": config.DATA_DIR / "originals" / f"upload_{asset_id}.bin", "shown": storage.asset_path(a) if a else None}
    return {k: hashlib.sha256(f.read_bytes()).hexdigest() if f and f.is_file() else None for k, f in paths.items()}


def _files_ok(want: dict | None) -> bool:
    return bool(want) and all(v and None not in v.values() and _files(i) == v for i, v in want.items())


def _code_file(m: dict) -> dict:
    """The one file a permit needs. An older permit also has its document on record; that one is never asked for."""
    return {m["qr_asset"]: m["files"].get(m["qr_asset"])}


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
    meta = {"payload_sha256": permit_qr.digest(found["text"]), "numbers": [permit_qr.digest(n) for n in re.findall(r"\d{6,}", found["text"])], "site": site, "official": official, "side": found["side"],
            "modules": found["modules"], "sample": sample}
    a = storage.save_asset(found["code"], "permit_qr", keep_alpha=True, original_bytes=data, label="Advert permit QR code", meta=meta)
    # the whole address is shown once, to compare with what the phone opens; it is never stored
    return {"id": a["id"], "site": site, "official": official, "sample": sample, "address": found["text"][:300]}


def add_document(data: bytes) -> dict:
    im = storage.read_upload(data).convert("RGB")
    im.thumbnail((config.MAX_STORED_EDGE, config.MAX_STORED_EDGE))
    lo, hi = im.convert("L").resize((64, 64)).getextrema()
    if hi - lo < 12:
        raise PermitError("This picture is empty. Add a clear picture of the permit document.")
    return {"id": storage.save_asset(im, "permit_document", original_bytes=data, label="Permit document (private)")["id"]}


def _asset(asset_id, kind: str, ask: str) -> dict:
    a = db.one("SELECT * FROM assets WHERE id=? AND kind=?", (asset_id if isinstance(asset_id, str) else "", kind))
    if not a:
        raise PermitError(ask)
    return a


# ------------------------------------------------------------------ saving a permit

def _code(v, what: str) -> str:
    v = " ".join(str(v or "").split())
    if not _CODE.fullmatch(v) or wording.placeholder(v, number=True):
        raise PermitError(f"Type the {what} exactly as it is printed on the permit. If you do not have it yet, press “Not sure”.")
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
    if body.get("ours") is not True:
        raise PermitError("Confirm that this permit was issued to Golden Era Properties. A developer’s own permit is not enough.")
    meta = qr["meta"]
    if bool(meta.get("sample")) != demo():
        raise PermitError(SAMPLE)
    if body.get("compared") is not True:
        raise PermitError("Open the QR code once, then confirm that these details are the ones of this permit.")
    row = {"number": _code(body.get("number"), "permit number"), "project": d["project"], "developer": d["developer"],
           "starts": _date(body.get("starts"), "start date"), "ends": _date(body.get("ends"), "end date"),
           "promotion": _yes_no(body.get("promotion"), "Say whether the permit is for a promotion, such as a discount."),
           "off_plan": _yes_no(body.get("off_plan"), "Say whether the project is still being built (off-plan). Not sure? Finish later.")}
    if row["ends"] < row["starts"]:
        raise PermitError("The end date is before the start date. Check both on the permit.")
    if row["ends"] < _today():
        raise PermitError(f"This permit ended on {day(row['ends'])}, so it cannot be used.")
    if meta.get("numbers") and permit_qr.digest(re.sub(r"\D", "", row["number"])) not in meta["numbers"] and body.get("number_checked") is not True:
        raise PermitError("The number you typed is not in the QR code’s address. That can be normal: check the permit number once more, then confirm it.")
    answers = {"scope": body.get("scope"), "places": [], "extra": {}}
    if answers["scope"] not in ("project", "unit"):
        raise PermitError("Say whether the permit covers the whole project or one unit. Not sure? Finish later.")
    if answers["scope"] == "unit":
        unit = " ".join(str(body.get("unit") or "").split())
        if not re.fullmatch(r"(?=.*\d)[A-Za-z0-9][A-Za-z0-9 \-]{0,11}", unit):
            raise PermitError("Type the unit number exactly as it is printed on the permit.")
        answers["unit"] = unit
    try:
        row["location"] = deal_facts.clean("location", body.get("location"))
    except deal_facts.FactError as e:
        raise PermitError(str(e)) from e
    if wording.placeholder(row["location"]):
        raise PermitError("Type the project’s location as it is printed on the permit, for example the community’s name.")
    if row["off_plan"]:
        row |= {"project_no": _code(body.get("project_no"), "project number"), "escrow_no": _code(body.get("escrow_no"), "escrow account number")}
        if len({wording.unit_key(row[k]) for k in ("number", "project_no", "escrow_no")}) < 3:
            raise PermitError("The permit number, project number and escrow account number are different numbers. Check each on the permit.")
    for old in db.query("SELECT * FROM permits WHERE withdrawn_at IS NULL AND ends >= ?", (_today(),)):
        if old["answers"].get("scope") and (_same(old["number"], row["number"]) or old["payload_sha256"] == meta["payload_sha256"]):
            raise PermitError(f"This permit is already saved for {old['project']} by {old['developer']}. If that one is wrong, stop using it first.")
    row |= {"id": db.new_id(), "qr_asset": qr["id"], "doc_asset": "", "files": {qr["id"]: _files(qr["id"])},
            "payload_sha256": meta["payload_sha256"], "site": meta["site"], "side": meta["side"], "modules": meta["modules"],
            "sample": int(demo()), "covers": [], "answers": answers, "created_at": db.now_iso()}
    db.insert("permits", row)
    return get(row["id"])


def withdraw(permit_id: str) -> None:
    if not get(permit_id):
        raise KeyError(permit_id)
    db.execute("UPDATE permits SET withdrawn_at=? WHERE id=? AND withdrawn_at IS NULL", (offers.now().isoformat(), permit_id))


# ------------------------------------------------------------------ may this permit be used for this advert?

def _typed(d: dict, words: str) -> str:
    return " \n ".join([words, *(str(v) for v in (d.get("facts") or {}).values() if v)])


def promoted(d: dict, words: str = "") -> bool:
    """Does the wording offer something extra? Only typed words are read; a person compares the flyer itself."""
    return bool((d.get("facts") or {}).get("offer")) or bool(wording.extra(_typed(d, words)))


_EMIRATES = ("abu dhabi", "sharjah", "ajman", "ras al khaimah")


def _spot(text: str) -> tuple[set, set, set]:
    """(well-known areas, other emirates, the other words) of a printed place."""
    keys = [t["key"] for t in deal_facts._tokens(str(text or ""))]
    areas, used = set(), set()
    for which, a, b in deal_facts._areas(keys):
        if b - a == 1 and keys[a] in ("marina", "downtown") and a and keys[a - 1] != "dubai":
            continue                                    # "Sunset Marina" is not Dubai Marina
        areas.add(which)
        used |= set(range(a, b))
    far = {i for i in areas if deal_facts._AREAS[i][0].strip() in _EMIRATES}
    return areas, far, {k for i, k in enumerate(keys) if i not in used} - {"dubai", "uae", "united", "arab", "emirates", "the", "in"}


def place(permit: str, advert: str) -> str:
    """"same", "differs" (two places we know) or "ask" (a person must say whether both names mean one place)."""
    if _same(permit, advert):
        return "same"
    (a, far_a, rest_a), (b, far_b, rest_b) = _spot(permit), _spot(advert)
    if a and b and (far_a != far_b or not a & b):
        return "differs"
    return "same" if a == b and rest_a == rest_b else "ask"           # any other word may matter: a person says it once


_NEARBY = re.compile(r"\b(?:(?:near|nearby|close to|next to|opposite|towards?|views? (?:of|over|to)|overlooking|beside)|(?:minutes?|mins?|km|drive|walk)\b[^.!?\n]{0,16}?\b(?:to|from))\b[^.!?\n]{0,24}$", re.I)


def _elsewhere(m: dict, d: dict, words: str) -> tuple[str, str] | None:
    """("differs" | "ask", place) for the first place in the details or the words that is not the permit's."""
    named = [str((d.get("facts") or {}).get("location") or "")]
    text = _typed(d | {"facts": {k: v for k, v in (d.get("facts") or {}).items() if k != "location"}}, words)
    toks = deal_facts._tokens(text)
    names = {t["key"] for n in (d.get("project"), d.get("developer")) for t in deal_facts._tokens(str(n or ""))}
    for _which, a, b in deal_facts._areas([t["key"] for t in toks]):
        if not all(t["key"] in names for t in toks[a:b]) and not _NEARBY.search(text[max(0, toks[a]["at"] - 40):toks[a]["at"]]):
            named.append(text[toks[a]["at"]:toks[b - 1]["to"]])
    for n in filter(None, named):
        how = place(m["location"], n)
        if how != "same" and not (how == "ask" and wording.key(n) in m["answers"].get("places", [])):
            return how, n
    return None


def conflict(m: dict, d: dict, words: str = "", same_place: bool = False) -> tuple[str, str] | None:
    """Do the advert's own words say something else than what was answered for this permit? Only contradictions are
    noticed: the person's comparison stays the real check."""
    text = _typed(d, words)
    building = wording.off_plan(text, offers.now().year)
    if building and not m["off_plan"]:
        return "permit", f"The advert says “{building}”, but the permit was saved for a finished building. Check which is right."
    done = m["off_plan"] and wording.finished(text)
    if done:
        return "permit", f"The advert says “{done}”, but the permit was saved for a project that is still being built. Check which is right."
    named, unit = wording.units(text), m["answers"].get("unit")
    if m["answers"].get("scope") == "unit" and named != [wording.unit_key(unit)]:
        return "permit", f"This permit covers only unit {unit}" + (f", but the advert names {', '.join(named)}." if named else ", so the advert must say so.")
    if m["answers"].get("scope") != "unit" and named:
        return "permit", f"The advert is for one unit ({', '.join(named)}), but the permit was saved for the whole project. Add the permit for that unit."
    other = _elsewhere(m, d, words)
    if other and not (same_place and other[0] == "ask"):
        return "permit", f"The advert says “{other[1]}”, but the permit’s location is “{m['location']}”. " + (
            "If both names mean the same place, confirm it." if other[0] == "ask" else "Check which is right.")
    return None


def _complete(m: dict) -> bool:
    need = ("number", "project", "developer", "location") + (("project_no", "escrow_no") if m["off_plan"] else ())
    return all(str(m[k] or "").strip() for k in need)


def refusal(m: dict | None, d: dict, words: str = "") -> tuple[str, str] | None:
    """(code, reason) when this saved permit cannot be used for this deal now."""
    if not m:
        return "permit", GONE
    if not (_same(m["project"], d.get("project")) and _same(m["developer"], d.get("developer"))):
        return "permit", OTHER
    if m["answers"].get("scope") not in ("project", "unit"):
        return "permit", OLD
    if not _complete(m):
        return "permit", GAPS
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
    key, out = cover_key(d, words), []
    for m in db.query("SELECT * FROM permits ORDER BY ends DESC"):
        if not refusal(m, d, words) and not conflict(m, d, words, same_place=True) and bool(m["sample"]) == demo() and _files_ok(_code_file(m)):
            where = _elsewhere(m, d, words)
            out.append(public(m) | {"known": key in m["covers"] and not where, "extra": (m["answers"].get("extra") or {}).get(key), "ask_place": where[1] if where else None})
    return out


def known(d: dict) -> dict:
    """What the app already knows for a new permit of this project, to look over and correct: the place, and the project's
    own numbers from an earlier permit. Never a permit number or a date: those belong to one permit only."""
    out = {"location": (d.get("facts") or {}).get("location")}
    for m in db.query("SELECT * FROM permits WHERE withdrawn_at IS NULL AND sample=? ORDER BY created_at, rowid", (int(demo()),)):
        if _same(m["project"], d.get("project")) and _same(m["developer"], d.get("developer")):
            out |= {k: m[k] for k in ("location", "project_no", "escrow_no") if m[k]}
    return {k: v for k, v in out.items() if v}


def public(m: dict) -> dict:
    return {k: m[k] for k in ("id", "number", "project", "developer", "starts", "ends", "location", "project_no", "escrow_no", "site", "qr_asset", "doc_asset")} \
        | {"promotion": bool(m["promotion"]), "off_plan": bool(m["off_plan"]), "sample": bool(m["sample"]), "ends_label": day(m["ends"]),
           "scope": m["answers"].get("scope"), "unit": m["answers"].get("unit")}


def _extra(answer, d: dict, words: str) -> bool:
    """Is something extra offered? A person's answer, compared with the words."""
    if not isinstance(answer, bool):
        raise PermitError("Say whether the advert offers something extra, such as a discount, a paid fee or a gift. An ordinary payment plan is not extra. Not sure? Finish later.")
    what = wording.extra(_typed(d, words)) or (d.get("facts") or {}).get("offer")
    if what and not answer:
        raise PermitError(f"The advert says “{what}”, which is an extra offer. Change the answer or the words.")
    return answer


def decide_qr(d: dict, body: dict, words: str) -> dict:
    m = get(body.get("permit_id"))
    why = refusal(m, d, words) or conflict(m, d, words, same_place=body.get("same_place") is True)
    if why:
        raise PermitError(why[1])
    if bool(m["sample"]) != demo():
        raise PermitError(SAMPLE)
    if not _files_ok(_code_file(m)):
        raise PermitError(FILES)
    key, kept = cover_key(d, words), dict(m["answers"])
    known = key in m["covers"]
    extra = _extra(body["extra"] if "extra" in body else (kept.get("extra") or {}).get(key) if known else None, d, words)
    if extra and not m["promotion"]:
        raise PermitError(PROMOTION)
    where = _elsewhere(m, d, words)
    if where:
        kept["places"] = list(dict.fromkeys([*kept.get("places", []), wording.key(where[1])]))
        if _elsewhere(m | {"answers": kept}, d, words):
            raise PermitError("The advert names more than one place. Use only the project’s location.")
    if not known and body.get("covers") is not True:
        raise PermitError("Check this permit against this advert, then confirm that it covers it.")
    for other in db.query("SELECT id, answers FROM permits WHERE id<>?", (m["id"],)):          # the latest answer about these words counts
        if key in (other["answers"].get("extra") or {}):
            db.update("permits", "id", other["id"], {"answers": other["answers"] | {"extra": {k: v for k, v in other["answers"]["extra"].items() if k != key}}})
    kept["extra"] = dict(kept.get("extra") or {}, **{key: extra})
    db.update("permits", "id", m["id"], {"covers": m["covers"] if known else m["covers"] + [key], "answers": kept})
    return {"choice": "qr", "permit_id": m["id"], "for": key, "extra": extra, "at": db.now_iso()}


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
    if not isinstance(body.get("off_plan"), bool):
        raise PermitError("Say whether the project is still being built (off-plan). Not sure? Finish later.")
    building = wording.off_plan(_typed(d, words), offers.now().year)
    if building and not body["off_plan"]:
        raise PermitError(f"The advert says “{building}”, so the project is still being built. Change the answer or the words.")
    extra = _extra(body.get("extra"), d, words)
    ends = _date(body.get("ends"), "last day of the confirmation") if body.get("ends") else None
    if ends and ends < _today():
        raise PermitError(f"This confirmation ended on {day(ends)}, so it cannot be used.")
    number = "" if body.get("no_number") is True else _code(body.get("number"), "permit number (or confirm that none is required)")
    return {"choice": "exempt", "doc_asset": doc["id"], "files": {doc["id"]: _files(doc["id"])}, "reference": ref, "confirmed_by": who, "number": number,
            "ends": ends, "off_plan": body["off_plan"], "extra": extra, "for": cover_key(d, words), "at": db.now_iso()} | ({"sample": True} if demo() else {})


# ------------------------------------------------------------------ the design

def shown(d: dict) -> list[tuple[str, str]]:
    """Every line the finished advert must show, from the saved permit and this deal: [(what, the words)]."""
    from .render import proof
    rec = d.get("permit") or {}
    return proof.expected(d, get(rec.get("permit_id")) if rec.get("choice") == "qr" else None, rec)


def strip(d: dict) -> dict | None:
    """What the picture shows about the permit. Always made from the saved record, never typed into a design."""
    rec = d.get("permit") or {}
    m = get(rec.get("permit_id")) if rec.get("choice") == "qr" else None
    out: dict = {}
    if m:
        out = {"asset_id": m["qr_asset"], "side": m["side"], "modules": m["modules"], "number": m["number"]}
    elif rec.get("choice") == "exempt":
        out = {"number": rec["number"]} if rec.get("number") else {}
    if out or rec.get("choice") == "exempt":
        out["lines"] = [text for what, text in shown(d) if what not in ("company", "number")]
    if demo() or rec.get("sample") or (m or {}).get("sample"):
        out["sample"] = True
    return out or None


def composed(comp: dict, d: dict | None) -> dict:
    """The design with its permit strip and, for the clean advert, exactly the deal's own names and details."""
    if not ruled(d) or comp.get("layout") != "developer" or comp.get("slides"):
        return comp
    out = {k: v for k, v in comp.items() if k not in ("permit", "style", "picture", "text", "design", "show_wordmark")} | {"logo_mode": "bar"}     # the company header is never optional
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
    if not d and claims.is_developer(p):
        return "permit", UNKNOWN + ("" if on() else NOW_OFF)
    if not ruled(d):
        parts = [comp] + [x for x in comp.get("slides") or [] if isinstance(x, dict)]
        return ("permit", STRAY) if any(x.get("permit") or x.get("style") == "clean" for x in parts) else None
    rec, words = d.get("permit") or {}, said(p, words)
    if comp.get("layout") != "developer" or comp.get("slides"):
        return "permit", DESIGN
    if rec.get("choice") == "qr":
        m = get(rec["permit_id"])
        why = refusal(m, d, words)
        if why and not (ended_ok and why[0] == "permit_ended"):
            return why
        why = conflict(m, d, words)
        if why:
            return why
        files, sample, gone = _code_file(m), m["sample"], FILES
    elif rec.get("choice") == "exempt":
        files, sample, gone = rec["files"], rec.get("sample"), LETTER
        if rec.get("ends") and rec["ends"] < _today() and not ended_ok:
            return "permit_ended", f"The written confirmation ended on {day(rec['ends'])}. Settle the permit again before using this advert."
        if rec.get("off_plan"):
            return "permit_policy", OFF_PLAN_EXEMPT
        if not isinstance(rec.get("off_plan"), bool) or wording.off_plan(_typed(d, words), offers.now().year):
            return "permit", "Say whether this project is still being built (off-plan). Settle the permit again."
    else:
        return "permit", NEEDED + ("" if on() else NOW_OFF)
    if sample or demo():
        return "permit_sample", SAMPLE
    if any((m["answers"].get("extra") or {}).get(rec.get("for")) and not rec.get("extra") for m in db.query("SELECT answers FROM permits")):
        return "permit", AGAIN                          # the same words were later said to offer something extra
    if rec.get("for") != cover_key(d, words) or not isinstance(rec.get("extra"), bool) or (promoted(d, words) and not rec["extra"]):
        return "permit", AGAIN
    if p.get("status") == "draft" and not _files_ok(files):
        return "permit", gone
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


