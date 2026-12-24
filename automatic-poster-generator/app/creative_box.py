"""Artwork and design suggestions that wait for a person (Milestone 2C). The web app uses this file; it cannot send
anything. It opens the ledger for reading only, to confirm which request a waiting file belongs to and whether that was
a stand-in; a file beside a picture is never believed on its own.

They wait in the private trial folder, outside the app's data: never in posts, backups, downloads or the phone copy.
Only ``decide`` with a person's two statements moves a picture into the library (``creative.accept``)."""
from __future__ import annotations

import hashlib
import json
import os
import re

from . import config, creative, db
from .creative import CreativeError
from .render import deal_design
from .render.palettes import PALETTES

_ID = re.compile(r"[0-9a-f]{24}")
ABOUT = ("role", "theme", "palette", "shape", "version", "variant", "key", "request_ref", "requested_at", "stand_in", "sha256")


def _folder(name: str):
    return config.ai_trial_dir() / "creative" / name


def _private():
    """The app's one way to keep private files (2A). Loaded only when such a file is needed; free designs never need it."""
    from . import flyer_openai
    return flyer_openai


NOT_PRIVATE = "This artwork file is not private on this computer, or it was replaced, so it is not used."


def _safely(step: str, path, *data):
    """Read, write or delete one file. The outer folder is closed to others as well; anything uncertain is an error."""
    fo = _private()
    try:
        if step != "private_write" and not os.path.lexists(path.parent.parent):
            return None
        with fo._private_folder(path.parent.parent):
            return getattr(fo, step)(path, *data)
    except fo.BudgetRefused as e:
        raise CreativeError(NOT_PRIVATE) from e


def _write(path, data: bytes) -> None:
    _safely("private_write", path, data)


def _read(path) -> bytes | None:
    """None only when there is certainly no such file."""
    return _safely("private_read", path)


def _json(raw: bytes | None) -> dict | None:
    try:
        v = json.loads(raw or b"")
    except ValueError:
        return None
    return v if isinstance(v, dict) else None


def _path(key: str, folder: str, ext: str):
    if not isinstance(key, str) or not _ID.fullmatch(key):
        raise KeyError(key)
    return _folder(folder) / f"{key}.{ext}"


# ------------------------------------------------------------------ pictures

def about_of(item_id) -> dict | None:
    """What a finished picture is, from its own request in the ledger alone: kind, wording version, fingerprint, and whether
    it is a stand-in. None when the ledger does not say so with certainty."""
    from . import ai_trial
    o = ai_trial.origin(item_id)
    parts = o["target"].split(":") if o else []
    if len(parts) != 5 or parts[0] != "creative" or not parts[4].isdigit() or not o["data"].get("sha256"):
        return None
    role, theme, palette, variant = parts[1], parts[2], parts[3], int(parts[4])
    return {"role": role, "theme": theme, "palette": palette, "shape": "tall", "version": o["target_version"], "variant": variant,
            "key": creative.art_key(role, theme, palette, "tall", o["target_version"], variant), "request_ref": item_id,
            "requested_at": o["created_at"], "stand_in": not o["genuine"], "sha256": o["data"]["sha256"]}


def put(about: dict, png: bytes) -> None:
    """Called by the command window only: a finished picture starts waiting. A decision already made is kept."""
    if hashlib.sha256(png).hexdigest() != about["sha256"]:
        raise CreativeError(NOT_PRIVATE)
    if decision(about["key"]) or is_waiting(about["key"]):
        return
    _write(_path(about["key"], "waiting", "png"), png)
    _write(_path(about["key"], "waiting", "json"), json.dumps({k: about[k] for k in ABOUT}).encode())


def _about(key: str) -> dict:
    """The details of a waiting picture. The file must say exactly what the ledger says about that request; it is never
    believed on its own. KeyError when nothing waits (any more)."""
    raw = _read(_path(key, "waiting", "json"))
    if raw is None or decision(key):
        raise KeyError(key)
    got = _json(raw)
    if not got or got.get("key") != key or got != about_of(got.get("request_ref")):
        raise CreativeError(NOT_PRIVATE)
    return got


def decision(key: str) -> str | None:
    raw = _read(_path(key, "decided", "json"))
    return None if raw is None else str((_json(raw) or {}).get("decision") or "unclear")


def is_waiting(key: str) -> bool:
    return _read(_path(key, "waiting", "json")) is not None


def waiting() -> list[dict]:
    """Only pictures that could really be used now. Anything uncertain is left out here and counted by ``recover``."""
    if config.PHONE_MODE or not creative.on():
        return []
    out = []
    for f in sorted(_folder("waiting").glob("*.json")) if _folder("waiting").is_dir() else []:
        try:
            a = _about(f.stem)
            out.append(a | {"label": creative.THEMES[a["role"]][a["theme"]], "confirm": creative.CONFIRM[a["role"]]})
        except (KeyError, CreativeError):
            continue
    return out


def picture(key: str) -> bytes:
    """The waiting picture, only while it is still exactly the one that this request brought."""
    about, data = _about(key), _read(_path(key, "waiting", "png"))
    if data is None or hashlib.sha256(data).hexdigest() != about["sha256"]:
        raise CreativeError("This picture was changed on this computer, so it cannot be used.")
    return data


ELSEWHERE = ("This artwork was asked for from another data folder. Open the app with that folder and decide there, so that the picture is kept "
             "where your posts are. Nothing was changed.")


def _at_home(about: dict) -> bool:
    """Is this the data folder from which this picture was asked for? The decision is kept beside the ledger, the picture in the
    app's data, so a yes in a throwaway folder would lose it and a no would delete it."""
    from . import ai_trial
    return (ai_trial.origin(about["request_ref"]) or {}).get("folder") == config.data_folder_mark()


def look_again(about: dict, png: bytes) -> bool:
    """Command window only: artwork that was accepted here and is missing from this app's library (an older backup was put
    back) waits for a person once more. Not for artwork that was turned down or stopped. Asks nobody and costs nothing."""
    if decision(about["key"]) != "accepted" or creative.find(about["key"]) or not _at_home(about) or hashlib.sha256(png).hexdigest() != about["sha256"]:
        return False
    _safely("private_delete", _path(about["key"], "decided", "json"))
    put(about, png)
    return True


def decide(key: str, use: bool, confirmed=(), sha256: str | None = None) -> dict | None:
    """A person's decision about exactly the picture that was shown. Turned down: the picture is deleted."""
    creative._need_on()
    if config.PHONE_MODE:
        raise CreativeError("Artwork is accepted on the laptop.")
    with db._lock:
        about = _about(key)
        if about["stand_in"] is False and not _at_home(about):
            raise CreativeError(ELSEWHERE)
        a = None
        if use is True:
            data = picture(key)
            if sha256 != about["sha256"]:
                raise CreativeError("The picture changed after you looked at it. Please look again.")
            a = creative.accept(data, about, confirmed)
        elif use is not False:
            raise CreativeError("Choose: use this artwork, or do not use it.")
        elif (creative.find(key) or {}).get("id"):           # accepted, but the decision could not be saved then
            raise CreativeError("This artwork is already in the library. You can stop it there.")
        _write(_path(key, "decided", "json"), json.dumps({"decision": "accepted" if use else "turned_down", "at": db.now_iso()}).encode())
        for ext in ("json", "png"):
            _safely("private_delete", _path(key, "waiting", ext))
        return a


# ------------------------------------------------------------------ design suggestions: known parts only

DEAL_ART = [*deal_design.PATTERNS, "library"]
REGULAR_BACK = ["keep", *creative.PATTERN_BACK, "library", "scene"]


def shape_key(kind: str, shape: dict, version: str) -> str:
    """What a suggestion depends on: which details exist and roughly how long they are. Never their wording."""
    return hashlib.sha256(json.dumps([kind, shape, version], sort_keys=True).encode()).hexdigest()[:24]


RECIPE_VERSION = "recipe-1"


def allowed(kind: str, shape: dict) -> dict[str, list[str]]:
    """The closed list for every part. Nothing outside it is ever used."""
    pals = list(PALETTES)
    if kind == "deal":
        return {"layout": list(deal_design.LAYOUTS), "frame": list(deal_design.FRAMES), "art": DEAL_ART, "palette": pals}
    back = ["keep"] if shape.get("photo") else [b for b in REGULAR_BACK if b != "scene" or shape.get("scene_ok")]
    return {"layout": list(shape.get("layouts") or []), "background": back, "palette": pals}


def parse(kind: str, shape: dict, text) -> list[dict]:
    """The suggested recipes, or an error. Every field must be there and on its list; anything extra is refused."""
    lists = allowed(kind, shape)
    try:
        got = json.loads(text)
    except (TypeError, ValueError) as e:
        raise CreativeError("The suggestion could not be read.") from e
    rows = got.get("designs") if isinstance(got, dict) and set(got) == {"designs"} else None
    if not isinstance(rows, list) or not 1 <= len(rows) <= 3:
        raise CreativeError("The suggestion could not be read.")
    for r in rows:
        if not isinstance(r, dict) or set(r) != set(lists) or any(not isinstance(r[k], str) or r[k] not in lists[k] for k in lists):
            raise CreativeError("The suggestion uses something that the app does not know, so it is not used.")
    return rows


def _recipe_file(kind: str, shape: dict):
    return _folder("recipes") / f"{shape_key(kind, shape, RECIPE_VERSION)}.json"


def put_recipe(kind: str, shape: dict, rows: list[dict], stand_in: bool, request_ref: str) -> None:
    _write(_recipe_file(kind, shape),
           json.dumps({"kind": kind, "shape": shape, "designs": rows, "stand_in": stand_in, "request_ref": request_ref}).encode())


def recipe(kind: str, shape: dict) -> dict | None:
    """The saved suggestion for this shape, checked again and compared with its own request in the ledger. A stand-in counts
    only in a demonstration folder."""
    if config.PHONE_MODE or not creative.on():
        return None
    try:
        got = _json(_read(_recipe_file(kind, shape)))
    except CreativeError:
        return None
    if not got or got.get("shape") != shape or (got.get("stand_in") is not False and not creative.demo_folder()):
        return None
    from . import ai_trial
    o = ai_trial.origin(got.get("request_ref"))
    if not o or o["target"] != f"creative-recipe:{kind}:{shape_key(kind, shape, RECIPE_VERSION)}" or o["target_version"] != RECIPE_VERSION \
            or o["data"].get("designs") != got.get("designs") or got.get("stand_in") is not (not o["genuine"]):
        return None
    try:
        return got | {"designs": parse(kind, shape, json.dumps({"designs": got.get("designs")}))}
    except CreativeError:
        return None


def _by(got: dict) -> str:
    return "stand-in suggestion, not AI" if got.get("stand_in") is not False else "Suggested by AI"


def recipes_for(shape: dict) -> list[dict]:
    """Suggested designs for a deal of this shape, in the same form as the app's own."""
    got, out = recipe("deal", shape), []
    for r in (got or {}).get("designs", []):
        art = {"pattern": r["art"]}
        if r["art"] == "library":
            own = creative.library(creative.ART, r["palette"])
            if not own:
                continue
            art = {"asset_id": own[0]["id"]}
        out.append({"palette": r["palette"], "design": {"layout": r["layout"], "frame": r["frame"], "art": art}, "by": _by(got)})
    return out


def regular_recipes(shape: dict) -> list[dict]:
    got = recipe("regular", shape)
    return [r | {"by": _by(got)} for r in (got or {}).get("designs", [])]
