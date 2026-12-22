"""Keeping the phone's own copy in step with the laptop ("away mode").

How it works, in plain words:

* **Laptop -> phone (snapshot).** When the phone can reach the laptop it asks for a
  snapshot: a copy of the database (without PIN, phone sessions or other private
  bits) plus the pictures the phone does not have yet. The phone keeps two copies:
  the one it works on, and an untouched "base" copy to compare against later.
* **Phone -> laptop (push).** Before taking a new snapshot, the phone compares its
  working copy with the base copy and sends only what *it* changed, each row with
  the base version next to it. The laptop then decides row by row:

  - the laptop's row is the same as the base -> only the phone changed it: use the phone's;
  - the laptop's row already equals the phone's -> nothing to do;
  - both changed it differently -> nothing is overwritten: for posts and the
    client/team/deal library the phone's version is added as a separate copy
    ("(phone copy)"); for settings and reply templates the laptop's is kept and the
    report says so; for news and topic counters the two are combined.

* Each push has an id. Sending the same push twice (for example if the phone lost
  the connection before it heard the answer) applies it only once.
* Pictures are only ever added on the laptop, never overwritten or deleted.
  Finished poster files are not sent: the laptop redraws them itself.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import sqlite3
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

from . import config, db
from .content import photos as photo_lib

# table -> primary key
SYNC_TABLES = {"settings": "key", "assets": "id", "posts": "id", "news_items": "id", "topic_usage": "topic_id",
               "replies": "id", "testimonials": "id", "team": "id", "deals": "id", "enquiries": "id",
               "listings": "id"}
COPY_ON_CONFLICT = {"posts", "testimonials", "team", "deals", "listings"}
# Counters the app updates by itself (e.g. when showing ideas): synced, but not "your changes".
BOOKKEEPING = {"news_items", "topic_usage"}
# Settings a phone may change (the same ones it may change through the normal screens).
PHONE_SETTING_KEYS = {"company_name", "phone", "email", "website", "wordmark_1", "wordmark_2", "wordmark_3",
                      "onboarding_done", "audience_notes", "customer_questions", "preferred_areas", "export_format",
                      "signature_palettes", "orn", "whatsapp", "whatsapp_confirmed", "google_review_url",
                      "show_whatsapp_qr", "logo_asset_id", "use_bundled_logo"}
# Never leave the laptop.
PRIVATE_SETTING_KEYS = {"pairing_pin", "_feed_cache"}
# Picture folders that travel (relative names look like "assets/abc.jpg" or "my-photos/Team/x.jpg").
DATA_FILE_ROOTS = ("assets", "originals")
MY_PHOTOS = "my-photos"
FILE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".bin"}
MAX_FILE_BYTES = 40 * 1024 * 1024
MAX_PUSH_BYTES = 400 * 1024 * 1024
SNAPSHOT_FILE_BUDGET = 40 * 1024 * 1024  # pictures per snapshot; the phone asks again for the rest

SYNC_LOG_SQL = "CREATE TABLE IF NOT EXISTS sync_log (push_id TEXT PRIMARY KEY, at TEXT, report TEXT)"


class SyncError(ValueError):
    pass


# --------------------------------------------------------------- files

def file_root(rel: str) -> Path | None:
    """Where a travelling file lives on this device, or None if the name is not allowed."""
    p = PurePosixPath(rel)
    if (not rel or rel.startswith("/") or "\\" in rel or ".." in p.parts or len(p.parts) < 2
            or p.suffix.lower() not in FILE_EXT or any(part.startswith(".") for part in p.parts)):
        return None
    if p.parts[0] in DATA_FILE_ROOTS:
        base, inner = config.DATA_DIR / p.parts[0], p.parts[1:]
    elif p.parts[0] == MY_PHOTOS:
        base, inner = photo_lib.MY_DIR, p.parts[1:]
    else:
        return None
    target = base.joinpath(*inner)
    try:
        target.resolve().relative_to(base.resolve())
    except ValueError:
        return None
    return target


def list_files() -> dict[str, int]:
    """Every travelling file on this device -> its size in bytes."""
    out: dict[str, int] = {}
    roots = [(r, config.DATA_DIR / r) for r in DATA_FILE_ROOTS] + [(MY_PHOTOS, photo_lib.MY_DIR)]
    for name, base in roots:
        if not base.exists():
            continue
        for f in sorted(base.rglob("*")):
            if f.is_file():
                rel = name + "/" + f.relative_to(base).as_posix()
                if file_root(rel) is not None:
                    out[rel] = f.stat().st_size
    return out


# ---------------------------------------------------------------- rows

def _raw_rows(conn: sqlite3.Connection, table: str) -> dict:
    key = SYNC_TABLES[table]
    cur = conn.execute(f"SELECT * FROM {table}")
    cols = [d[0] for d in cur.description]
    return {r[cols.index(key)]: dict(zip(cols, r)) for r in cur.fetchall()}


def _setting_travels(key: str) -> bool:
    return key in PHONE_SETTING_KEYS


def diff(base_db: Path, work_db: Path) -> list[dict]:
    """What the phone changed since its last snapshot: [{table, key, base, phone}]."""
    out = []
    b = sqlite3.connect(f"file:{base_db}?mode=ro", uri=True)
    w = sqlite3.connect(f"file:{work_db}?mode=ro", uri=True)
    try:
        for table in SYNC_TABLES:
            br, wr = _raw_rows(b, table), _raw_rows(w, table)
            for key in sorted(set(br) | set(wr), key=str):
                if table == "settings" and not _setting_travels(key):
                    continue
                if br.get(key) != wr.get(key):
                    out.append({"table": table, "key": key, "base": br.get(key), "phone": wr.get(key)})
    finally:
        b.close()
        w.close()
    return out


def _norm(row: dict | None, cols: list[str]) -> dict | None:
    return None if row is None else {c: row.get(c) for c in cols}


def _upsert(c: sqlite3.Connection, table: str, row: dict, cols: list[str]) -> None:
    key = SYNC_TABLES[table]
    use = [k for k in row if k in cols]
    sets = ",".join(f"{k}=excluded.{k}" for k in use if k != key) or f"{key}=excluded.{key}"
    c.execute(f"INSERT INTO {table} ({','.join(use)}) VALUES ({','.join('?' * len(use))}) "
              f"ON CONFLICT({key}) DO UPDATE SET {sets}", [row[k] for k in use])


def _describe(table: str, row: dict | None) -> str:
    if not row:
        return table
    if table == "posts":
        return f"the post “{row.get('title') or 'Untitled'}”"
    if table == "settings":
        return f"the setting “{row.get('key')}”"
    if table == "replies":
        return "a reply template"
    return {"testimonials": "a client quote", "team": "a team member", "deals": "a deal",
            "enquiries": "an enquiry note", "listings": "a property"}.get(table, table)


def _merge_counter(table: str, current: dict, phone: dict) -> dict:
    """News items and topic counters: combine instead of choosing."""
    m = dict(current)
    if table == "news_items":
        for k in ("dismissed", "used_count"):
            m[k] = max(current.get(k) or 0, phone.get(k) or 0)
        m["last_suggested"] = max(filter(None, [current.get("last_suggested"), phone.get("last_suggested")]), default=None)
    else:  # topic_usage
        for k in ("suggested_count", "saved_count"):
            m[k] = max(current.get(k) or 0, phone.get(k) or 0)
        for k in ("last_suggested", "last_saved"):
            m[k] = max(filter(None, [current.get(k), phone.get(k)]), default=None)
    return m


# ---------------------------------------------------------------- push

def _guard_whatsapp_confirmation(c: sqlite3.Connection, before: dict) -> None:
    """If a phone's changes moved the WhatsApp number to a different number, a confirmation
    stays only if the same push confirmed exactly that new number (as Settings on the phone
    does). An old confirmation can never come back with a re-entered number."""
    from .render import engine
    def val(key):
        row = c.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        try:
            return json.loads(row[0]) if row else None
        except (TypeError, ValueError):
            return None
    new_digits = engine.whatsapp_digits(val("whatsapp"))
    if new_digits == engine.whatsapp_digits(before.get("whatsapp")):
        return
    conf = str(val("whatsapp_confirmed") or "")
    if conf != new_digits or conf == str(before.get("whatsapp_confirmed") or ""):
        c.execute("INSERT INTO settings(key,value) VALUES('whatsapp_confirmed', ?) "
                  "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (json.dumps(""),))


def apply_push(push_id: str, items: list[dict], files: dict[str, bytes]) -> dict:
    """Laptop side: take in what the phone changed. Never overwrites a laptop change."""
    if config.PHONE_MODE:
        raise SyncError("Only the laptop can receive changes.")
    if not push_id or not isinstance(push_id, str) or len(push_id) > 64:
        raise SyncError("Missing push id.")
    if not isinstance(items, list):
        raise SyncError("Bad change list.")
    with db._lock:
        wa_before = db.get_settings()
        c = db._connect()
        c.execute(SYNC_LOG_SQL)
        prev = c.execute("SELECT report FROM sync_log WHERE push_id=?", (push_id,)).fetchone()
        if prev:
            return json.loads(prev[0]) | {"repeat": True}

        report = {"applied": 0, "things": 0, "copies": [], "kept_laptop": [], "files": 0, "files_kept": 0}
        # 1) pictures first, so every row that mentions one finds it
        for rel, data in files.items():
            target = file_root(rel)
            if target is None:
                raise SyncError(f"A file name was not accepted: {rel[:80]}")
            if len(data) > MAX_FILE_BYTES:
                raise SyncError("A picture is too big.")
            if target.exists():
                if target.stat().st_size != len(data):
                    report["files_kept"] += 1  # never overwrite: the laptop's file stays
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_name(target.name + ".part")
            tmp.write_bytes(data)
            os.replace(tmp, target)
            report["files"] += 1

        # 2) rows, all or nothing
        touched_posts: set[str] = set()
        c.execute("BEGIN IMMEDIATE")
        try:
            colmap = {t: [r[1] for r in c.execute(f"PRAGMA table_info({t})")] for t in SYNC_TABLES}
            for it in items:
                table, key = it.get("table"), it.get("key")
                if table not in SYNC_TABLES or key is None:
                    raise SyncError("Unknown kind of change.")
                cols, kname = colmap[table], SYNC_TABLES[table]
                base, phone = it.get("base"), it.get("phone")
                for r in (base, phone):
                    if r is not None and (not isinstance(r, dict) or r.get(kname) != key):
                        raise SyncError("A change did not match its own name.")
                if table == "settings" and (not _setting_travels(str(key))):
                    report["kept_laptop"].append(_describe(table, phone or base))
                    continue
                cur_row = c.execute(f"SELECT * FROM {table} WHERE {kname}=?", (key,)).fetchone()
                current = dict(zip(cols, cur_row)) if cur_row else None
                base_n, phone_n, cur_n = _norm(base, cols), _norm(phone, cols), _norm(current, cols)

                if cur_n == phone_n:
                    continue
                if cur_n == base_n:  # only the phone changed it
                    if phone is None:
                        c.execute(f"DELETE FROM {table} WHERE {kname}=?", (key,))
                    else:
                        _upsert(c, table, phone_n, cols)
                        if table == "posts":
                            touched_posts.add(key)
                    report["applied"] += 1
                    report["things"] += table not in BOOKKEEPING
                    continue
                # both sides changed it
                if phone is None:  # phone removed it, laptop changed it: keep the laptop's
                    report["kept_laptop"].append(_describe(table, current))
                elif current is None:  # laptop removed it, phone changed it
                    if table in COPY_ON_CONFLICT:
                        _upsert(c, table, phone_n, cols)
                        report["applied"] += 1
                        if table == "posts":
                            touched_posts.add(key)
                elif table in COPY_ON_CONFLICT:
                    copy = dict(phone_n)
                    # the same phone version always gets the same copy id: sending it twice adds one copy
                    copy[kname] = "pc" + hashlib.sha256(json.dumps([table, key, phone_n], sort_keys=True,
                                                                   default=str).encode()).hexdigest()[:10]
                    if c.execute(f"SELECT 1 FROM {table} WHERE {kname}=?", (copy[kname],)).fetchone():
                        continue
                    if table == "posts":
                        copy["title"] = ((copy.get("title") or "Untitled") + " (phone copy)")[:200]
                        copy["thumb_file"] = None
                        copy["version"] = 1
                        if copy["status"] == "ready" and (current["deleted"] or _restored(current) != _restored(phone_n)):
                            copy["status"] = "draft"     # deleted here meanwhile (even if restored): the words are kept, the approval is not
                        touched_posts.add(copy[kname])
                    _upsert(c, table, copy, cols)
                    report["copies"].append(_describe(table, current))
                elif table in ("news_items", "topic_usage"):
                    _upsert(c, table, _merge_counter(table, cur_n, phone_n), cols)
                    report["applied"] += 1
                else:
                    report["kept_laptop"].append(_describe(table, current))
            _guard_whatsapp_confirmation(c, wa_before)
            c.execute("INSERT INTO sync_log(push_id, at, report) VALUES(?,?,?)",
                      (push_id, db.now_iso(), json.dumps(report)))
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK")
            raise

    # 3) a post checked on the phone arrives without its picture (pictures do not travel yet):
    # draw it once here, into a new file. Saved files are never redrawn or overwritten, and
    # posted pictures are never redrawn (they stay exactly as posted, or show as missing).
    from . import posts
    for pid in touched_posts:
        try:
            p = posts.get(pid)
            if not p or p["status"] != "ready" or posts.needs_recheck(p):
                continue
            if posts.clearance_hold(p):
                continue                 # nothing customer-ready is made for a post whose checks are missing
            if posts.export_state(p)[0] == "missing":
                export_file = posts.render_export(pid)
                review = dict(p.get("review") or {})
                review["export_files"] = posts._file_hashes(export_file)
                review["export_origin"] = "drawn on the laptop after a phone check"
                db.update("posts", "id", pid, {"export_file": export_file, "review": review})
        except Exception as e:  # the row is safe; the post shows "the saved picture is missing"
            print("Could not draw a post after sync:", type(e).__name__)
    return report


def _restored(row: dict) -> int:
    """How many times this post has come back from Deleted (see posts.soft_delete)."""
    review = row.get("review")
    review = json.loads(review or "{}") if isinstance(review, (str, type(None))) else review
    return int(review.get("restored") or 0)


# ------------------------------------------------------------ snapshot

def _record_laptop_exports(dst: sqlite3.Connection) -> None:
    """In the copy only: which Ready posts have complete, checked files on the laptop right now.
    The phone allows "Mark as posted" only for those (same version), since it holds no pictures."""
    from . import posts
    dst.execute("DROP TABLE IF EXISTS laptop_exports")
    dst.execute("CREATE TABLE laptop_exports (post_id TEXT PRIMARY KEY, version INTEGER, state TEXT)")
    for p in posts.list_posts():
        if p["status"] != "ready":
            continue
        try:
            state = "held" if posts.clearance_hold(p) else posts.export_state(p, verify=True)[0]
        except Exception:
            state = "missing"
        dst.execute("INSERT INTO laptop_exports VALUES(?,?,?)", (p["id"], int(p["version"]), state or "missing"))


def make_snapshot(have: dict[str, int] | None = None, budget: int | None = None) -> bytes:
    """Laptop side: database copy (without private parts) + pictures the phone lacks."""
    have = have or {}
    budget = budget or SNAPSHOT_FILE_BUDGET
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "golden_era.db"
        dst = sqlite3.connect(copy)
        try:
            with db._lock:
                db._connect().backup(dst)
            dst.execute("PRAGMA journal_mode=DELETE")
            dst.execute("DELETE FROM sessions")
            dst.execute(f"DELETE FROM settings WHERE key IN ({','.join('?' * len(PRIVATE_SETTING_KEYS))})",
                        sorted(PRIVATE_SETTING_KEYS))
            dst.execute("DROP TABLE IF EXISTS sync_log")
            _record_laptop_exports(dst)
            dst.commit()
            dst.execute("VACUUM")
        finally:
            dst.close()
        files = list_files()
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(copy, "golden_era.db")
            z.writestr("files.json", json.dumps(files))
            sent, partial = 0, False
            for rel, size in files.items():
                if have.get(rel) == size:
                    continue
                if sent and sent + size > budget:
                    partial = True  # the rest comes with the next request
                    continue
                target = file_root(rel)
                if target is not None:
                    z.write(target, "files/" + rel, compress_type=zipfile.ZIP_STORED)
                    sent += size
            z.writestr("info.json", json.dumps({"partial": partial}))
        return buf.getvalue()


def read_snapshot(data: bytes, data_dir: Path, base_dir: Path) -> dict:
    """Phone side: put a snapshot in place as both the working copy and the base copy."""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = z.namelist()
        if "golden_era.db" not in names or "files.json" not in names:
            raise SyncError("The laptop sent an incomplete copy.")
        files = json.loads(z.read("files.json"))
        partial = bool(json.loads(z.read("info.json")).get("partial")) if "info.json" in names else False
        added = 0
        for n in names:
            if not n.startswith("files/") or n.endswith("/"):
                continue
            rel = n[len("files/"):]
            target = file_root(rel)
            if target is None:
                raise SyncError(f"Unexpected file in the copy: {rel[:80]}")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(z.read(n))
            added += 1
        db_bytes = z.read("golden_era.db")
    base_dir.mkdir(parents=True, exist_ok=True)
    db.reset_connection()
    for d in (data_dir, base_dir):
        for extra in ("-journal", "-wal", "-shm"):
            Path(str(d / "golden_era.db") + extra).unlink(missing_ok=True)
        tmp = d / "golden_era.db.part"
        tmp.write_bytes(db_bytes)
        os.replace(tmp, d / "golden_era.db")
    (base_dir / "files.json").write_text(json.dumps(files))
    return {"files_added": added, "files_total": len(files), "partial": partial}


def remove_tree(path: Path) -> None:
    shutil.rmtree(path, ignore_errors=True)
