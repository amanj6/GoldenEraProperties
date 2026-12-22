"""R2 evidence: backup -> restore -> reopen -> download, on a temporary data folder only.

Usage:  python scripts/r2_evidence.py <output folder>

Creates synthetic posts (a single poster, a 4-slide swipe post, a developer flyer, a posted
post, an older "Ready" post from before the footer), makes a backup, wipes the data, restores
it, reopens the app and downloads everything again with drawing switched off, so every
downloaded byte must come from the saved files. Writes evidence.json, evidence.md and the
downloaded files (before/ and after/) for comparison.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def main() -> None:
    out = Path(sys.argv[1]).resolve()
    tmp = Path(tempfile.mkdtemp(prefix="gep_r2_evidence_")).resolve()
    os.environ.update(GEP_DATA_DIR=str(tmp / "data"), GEP_SECRETS_DIR=str(tmp / "secrets"),
                      GEP_MY_PHOTOS_DIR=str(tmp / "my-photos"))
    from fastapi.testclient import TestClient
    from app import backup, config, db, posts
    from app.main import app
    from app.render import engine
    from tests.helpers import carousel_comp, comp_for, flyer
    assert str(config.DATA_DIR).startswith(str(tmp))
    shutil.rmtree(out, ignore_errors=True)
    (out / "before").mkdir(parents=True)
    (out / "after").mkdir()
    ev: dict = {"data_folder": str(tmp)}
    sha = lambda b: hashlib.sha256(b).hexdigest()[:16]

    def approve(c, pid):
        cl = c.get(f"/api/posts/{pid}/checklist").json()
        r = c.post(f"/api/posts/{pid}/approve", json={"checked": [i["id"] for i in cl["items"]], "contacts_token": cl["contacts_token"], "version": c.get(f"/api/posts/{pid}").json()["version"]})
        assert r.status_code == 200, r.text
        return r.json()

    def grab(c, pid, folder, label):
        r = c.get(f"/api/posts/{pid}/download")
        if r.status_code != 200:
            return {"status": r.status_code, "message": r.json().get("detail")}
        if r.headers["content-type"] == "application/zip":
            z = zipfile.ZipFile(io.BytesIO(r.content))
            files = [(n.rsplit("/", 1)[1], z.read(n)) for n in z.namelist()]
        else:
            files = [(label + (".png" if r.headers["content-type"] == "image/png" else ".jpg"), r.content)]
        for n, b in files:
            (folder / f"{label}__{n}" if len(files) > 1 else folder / n).write_bytes(b)
        return {"status": 200, "type": r.headers["content-type"], "files": [[n, sha(b)] for n, b in files]}

    photos_dir = tmp / "my-photos"
    photos_dir.mkdir()
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (400, 300), (30, 90, 140)).save(buf, "JPEG")
    (photos_dir / "office.jpg").write_bytes(buf.getvalue())

    with TestClient(app) as c:
        mk = lambda comp, title, caption: c.post("/api/posts", json={"kind": "create", "title": title,
                                                                    "composition": comp, "caption": caption}).json()
        single = approve(c, mk(comp_for("editorial"), "Single poster", "Our single caption.\n📞 Call Sara")["id"])
        swipe = approve(c, mk(carousel_comp(4), "Four slide swipe", "Our swipe caption.")["id"])
        aid = c.post("/api/developer/upload", files={"file": ("flyer.jpg", flyer(1254), "image/jpeg")}).json()["asset"]["id"]
        dev = c.post("/api/developer/create", json={"source_asset": aid, "project_name": "Sample Towers"}).json()
        dev = approve(c, dev["id"])
        posted = approve(c, mk(comp_for("insight"), "Posted last month", "Posted caption.")["id"])
        c.post(f"/api/posts/{posted['id']}/posted", json={"date": "2026-11-20"})
        old = approve(c, mk(comp_for("bigword"), "Older Ready post", "Old caption.")["id"])
        review = {k: v for k, v in posts.get(old["id"])["review"].items() if k not in ("render_version", "export_files")}
        db.update("posts", "id", old["id"], {"review": review})        # as approved before R2
        ids = {"single": single["id"], "swipe": swipe["id"], "developer_1254": dev["id"], "posted": posted["id"],
               "older_ready": old["id"]}
        ev["before"] = {k: grab(c, pid, out / "before", k) for k, pid in ids.items()}
        ev["before_captions"] = {k: posts.get(pid)["caption"] for k, pid in ids.items()}
        z = backup.make_backup(tmp / "backups-out")
        with zipfile.ZipFile(z) as zf:
            man = json.loads(zf.read("manifest.json"))
        ev["backup"] = {"file": z.name, "files_listed": len(man["files"]),
                        "swipe_slides_in_backup": sorted(n.rsplit("/", 1)[1] for n in man["files"]
                                                         if n.startswith(swipe["export_file"] + "/")),
                        "missing_at_backup": man["missing_at_backup"]}

    # wipe everything, then restore and reopen
    shutil.rmtree(config.DATA_DIR / "exports")
    db.execute("DELETE FROM posts")
    rep = backup.restore_with_report(z)
    ev["restore"] = {k: (str(v) if isinstance(v, Path) else v) for k, v in rep.items()}
    db.reset_connection()
    drawn = []
    for name in ("render", "render_all", "render_slide"):
        real = getattr(engine, name)
        setattr(engine, name, lambda *a, _r=real, **k: (drawn.append(1), _r(*a, **k))[1])
    with TestClient(app) as c:
        ev["after"] = {k: grab(c, pid, out / "after", k) for k, pid in ids.items()}
        ev["after_captions"] = {k: posts.get(pid)["caption"] for k, pid in ids.items()}
        ev["after_state"] = {k: {f: c.get(f"/api/posts/{pid}").json()[f] for f in
                                 ("status", "export_state", "needs_recheck", "ready_note")} for k, pid in ids.items()}
        ev["drawn_during_downloads"] = len(drawn)
        n = len(drawn)
        for pid in ids.values():
            assert c.get(f"/api/posts/{pid}/thumb").status_code == 200
        ev["drawn_for_thumbnails_of_saved_posts"] = len(drawn) - n
    ev["identical_after_restore"] = {k: ev["before"][k] == ev["after"][k] for k in ids}
    ev["captions_identical"] = ev["before_captions"] == ev["after_captions"]
    (out / "evidence.json").write_text(json.dumps(ev, indent=1, ensure_ascii=False, default=str))
    lines = ["# R2 restore and reopen evidence", "", f"Temporary data folder: `{tmp}`", "",
             f"Backup: {ev['backup']['files_listed']} files listed with SHA-256; swipe slides inside: "
             f"{', '.join(ev['backup']['swipe_slides_in_backup'])}", "",
             f"Restore: manifest checked = {rep['manifest']}, missing = {len(rep['missing'])}, "
             f"photos added = {rep['photos_added']}, photo conflicts = {len(rep['photo_conflicts'])}", "",
             f"Pictures drawn while downloading after restore: **{ev['drawn_during_downloads']}**; "
             f"for thumbnails of saved posts: **{ev['drawn_for_thumbnails_of_saved_posts']}**", "",
             f"Captions identical after restore: {ev['captions_identical']}", "",
             "| Post | Downloaded before | After restore | Identical | State after reopening |", "|---|---|---|---|---|"]
    for k in ids:
        b, a, st = ev["before"][k], ev["after"][k], ev["after_state"][k]
        fmt = lambda d: (f"{d.get('type')} · " + ", ".join(f"{n} {h}" for n, h in d["files"])) if d["status"] == 200 \
            else f"{d['status']}: {d['message'][:70]}…"
        lines.append(f"| {k} | {fmt(b)} | {fmt(a)} | {ev['identical_after_restore'][k]} | {st['export_state']}"
                     f"{' (needs a fresh check)' if st['needs_recheck'] else ''} |")
    (out / "evidence.md").write_text("\n".join(lines) + "\n")
    shutil.rmtree(tmp, ignore_errors=True)
    print(f"Evidence written to {out}")


if __name__ == "__main__":
    main()
