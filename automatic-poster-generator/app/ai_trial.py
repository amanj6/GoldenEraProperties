"""Milestone 1A: isolated storage for trial (synthetic, unverified) OpenAI results.

Pictures go to config.ai_trial_dir()/results and trial renders to .../renders; their records live
in the ledger database next to them. None of this is in DATA_DIR, so it never reaches posts, the
assets table, Today, Saved posts, the photo library, approval, downloads, backups or phone sync.
A result is tied to the target and visual version it was made for; once that changes, the result
is stale and is never used.
"""
from __future__ import annotations

import base64
import binascii
import io
import json
import os
import sqlite3
import uuid
from pathlib import Path

from PIL import Image

from . import ai_budget, config


def results_dir() -> Path:
    return config.ai_trial_dir() / "results"


def renders_dir() -> Path:
    return config.ai_trial_dir() / "renders"


def jobs_dir() -> Path:
    return config.ai_trial_dir() / "jobs"


def atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name("." + path.name + "." + uuid.uuid4().hex[:6] + ".part")
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def decode_picture(b64: str | None) -> bytes:
    """PNG bytes of a returned picture, or ValueError if it is not a usable picture."""
    try:
        raw = base64.b64decode(b64 or "", validate=True)
        with Image.open(io.BytesIO(raw)) as im:
            im.load()
            if im.width < 256 or im.height < 256:
                raise ValueError("too small")
            out = io.BytesIO()
            im.convert("RGB").save(out, "PNG")
            return out.getvalue()
    except (binascii.Error, OSError, ValueError, Image.DecompressionBombError) as e:
        raise ValueError(f"The returned picture could not be used ({e}).")


def save_picture(item_id: str, png: bytes) -> str:
    """Writes the picture (idempotent for one item) and returns its path relative to the trial dir."""
    rel = f"results/{item_id}.png"
    atomic_write(config.ai_trial_dir() / rel, png)
    return rel


def record(c, item: dict, kind: str, mode: str, model: str, file: str | None, data: dict | None = None) -> bool:
    """Adds the result once per item (inside the caller's ledger transaction)."""
    cur = c.execute("INSERT OR IGNORE INTO ai_trial_results(id, item_id, kind, target, target_version, mode, model, "
                    "file, data, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (uuid.uuid4().hex, item["id"], kind, item["target"], item["target_version"], mode, model, file,
                     json.dumps(data or {}, ensure_ascii=False), ai_budget._iso()))
    return cur.rowcount == 1


def results(target: str | None = None) -> list[dict]:
    c = ai_budget.read()
    try:
        sql = "SELECT * FROM ai_trial_results" + (" WHERE target=?" if target else "") + " ORDER BY created_at"
        return [dict(r) for r in c.execute(sql, (target,) if target else ())]
    finally:
        c.close()


def origin(item_id) -> dict | None:
    """What the ledger itself recorded about one creative request (2C) and its result, or None when that is not certain.
    ``genuine`` only for a request that was recorded as live when it was made, in this installation's trusted live ledger.
    Everything else is a stand-in. The files beside a result are never asked. The ledger is looked at exactly as it lies there
    (ai_budget.inspect): no file is made or changed, and while another window has it open the answer is None for that moment."""
    def look(c):
        if ai_budget.describe(c)["state"] == "ok":
            r = c.execute("SELECT i.target, i.target_version, i.spend_id, i.created_at, r.kind, r.file, r.data FROM ai_job_items i "
                          "JOIN ai_trial_results r ON r.item_id = i.id WHERE i.id=?", (item_id,)).fetchone()
            if not r:
                return None
            how, where = ([e["detail"] for e in c.execute("SELECT detail FROM ai_events WHERE kind=? AND spend_id=?", (k, r["spend_id"]))] for k in ("creative_origin", "creative_folder"))
            live = ai_budget._identity_of(c)["kind"] == "live"
            return dict(r) | {"item_id": item_id, "data": json.loads(r["data"] or "{}"), "genuine": live and how == ["live"], "folder": where[0] if len(where) == 1 else None}
        return None
    try:
        return ai_budget.inspect(look) if isinstance(item_id, str) else None
    except (sqlite3.Error, ValueError, TypeError, ai_budget.BudgetRefused):
        return None


def result_for(target: str, target_version: str) -> dict | None:
    """The newest fresh result for exactly this target version. Results for any other version are
    marked stale and never returned, so a late or old result never replaces newer reviewed work."""
    with ai_budget.tx() as c:
        c.execute("UPDATE ai_trial_results SET stale=1 WHERE target=? AND target_version != ? AND stale=0",
                  (target, target_version))
        r = c.execute("SELECT * FROM ai_trial_results WHERE target=? AND target_version=? AND kind != 'copy' AND stale=0 "
                      "AND file IS NOT NULL ORDER BY created_at DESC LIMIT 1", (target, target_version)).fetchone()
        return dict(r) if r else None


def visual_for(target: str, target_version: str):
    """A finished trial picture if one is ready for this version; otherwise None, and the caller
    uses its approved photo or the local design. Never waits and never requests anything."""
    r = result_for(target, target_version)
    if not r:
        return None
    p = config.ai_trial_dir() / r["file"]
    try:
        with Image.open(p) as im:
            return im.convert("RGB")
    except OSError:
        return None


def render_trial(result_id: str, comp: dict, settings: dict) -> tuple[Path, list, dict]:
    """Draws a composition over a trial picture with the normal renderer (logo, fonts, gold accent,
    40 px contact footer, 1080 x 1350) into the trial renders folder only."""
    from .render import engine
    c = ai_budget.read()
    try:
        r = c.execute("SELECT * FROM ai_trial_results WHERE id=?", (result_id,)).fetchone()
    finally:
        c.close()
    if not r or not r["file"]:
        raise KeyError(result_id)
    with Image.open(config.ai_trial_dir() / r["file"]) as im:
        pic = im.convert("RGB")
    comp = dict(comp, background={"kind": "trial", "result_id": result_id})
    token = engine.TRIAL_IMAGE.set(pic)
    try:
        images, info = engine.render_all(comp, settings)
    finally:
        engine.TRIAL_IMAGE.reset(token)
    out = renders_dir() / f"{result_id}.png"
    buf = io.BytesIO()
    images[0].save(buf, "PNG")
    atomic_write(out, buf.getvalue())
    return out, images, info
