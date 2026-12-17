"""Uploaded old contracts and their renewals (a renewal changes values on a copy of the original).

Files of a record live in contract_files (DATA_DIR/contract-files/<id>/):
  uploaded: original-<n>.<ext> (the files exactly as uploaded), source.pdf (the PDF used; the
            same bytes as the upload when one PDF was uploaded), source-<n>.png (page pictures)
  renewal:  preview.pdf + preview-<n>.png (the current result), contract.pdf once confirmed
All PDF work runs in app.pdf.amend_worker, in its own process.
"""
from __future__ import annotations

import json
import os
import secrets
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

from . import config, contract_files
from . import renewal as rn

KEYS = [r[0] for r in rn.ROWS] + [rn.ADMIN[0]]
LABEL = {k: lbl for k, lbl, _ in rn.ROWS + [rn.ADMIN]}
KIND = {k: kind for k, _l, kind in rn.ROWS + [rn.ADMIN]}


class WorkerError(Exception):
    pass


def run(op: str, *, inp: bytes | None = None, images: list[bytes] | None = None, **args) -> tuple[dict, Path]:
    """Run one job in the worker. Returns (result, the job's private temp folder); the caller
    reads what it needs from the folder and must call cleanup(folder)."""
    s = config.settings
    work = s.tmp_dir / f"amend-{secrets.token_hex(10)}"
    work.mkdir(mode=0o700)
    job = {"op": op, **args}
    if inp is not None:
        (work / "in.pdf").write_bytes(inp)
        job["in"] = str(work / "in.pdf")
    if images:
        job["images"] = []
        for i, b in enumerate(images):
            p = work / f"img-{i}"
            p.write_bytes(b)
            job["images"].append(str(p))
    job["out"] = str(work / "out.pdf")
    job["out_dir"] = str(work)
    (work / "job.json").write_text(json.dumps(job), encoding="utf-8")
    env = {"PATH": os.environ.get("PATH", ""), "PYTHONPATH": str(Path(config.BASE_DIR).parent),
           "MAX_CONTRACT_PAGES": str(s.max_contract_pages), "TMPDIR": str(s.tmp_dir), "TEMP": str(s.tmp_dir),
           "TMP": str(s.tmp_dir), "PYTHONUTF8": "1", "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8"}
    for k in ("SYSTEMROOT", "SystemRoot", "WINDIR", "TESSDATA_PREFIX"):
        if k in os.environ:
            env[k] = os.environ[k]
    env["TESSERACT_CMD"] = s.tesseract_cmd  # scanned pages are read with Tesseract
    env["OCR_TIMEOUT_S"] = str(s.ocr_timeout_s)
    if (s.ocr_models_dir / "tessdata" / "eng.traineddata").exists():
        env["TESSDATA_PREFIX"] = str(s.ocr_models_dir / "tessdata")
    try:
        proc = subprocess.run([sys.executable, "-m", "app.pdf.amend_worker", str(work / "job.json")],
                              capture_output=True, timeout=300, env=env, cwd=str(Path(config.BASE_DIR).parent))
    except subprocess.TimeoutExpired:
        cleanup(work)
        raise WorkerError("This took too long. Try a smaller file or fewer pages.")
    try:
        res = json.loads(proc.stdout.decode("utf-8") or "{}")
    except ValueError:
        res = {}
    if proc.returncode != 0 or not res or "error" in res:
        cleanup(work)
        raise WorkerError(res.get("error") or "This file couldn't be processed.")
    return res, work


def cleanup(work: Path) -> None:
    shutil.rmtree(work, ignore_errors=True)


def store_pages(record_id: str, pdf: bytes, prefix: str) -> list[dict]:
    """Draw every page of a PDF and keep the pictures with the record."""
    for p in contract_files.folder(record_id).glob(f"{prefix}-*.png") if contract_files.folder(record_id).exists() else []:
        p.unlink(missing_ok=True)
    res, work = run("render", inp=pdf, prefix=prefix, dpi=110)
    try:
        pages = []
        for pg in res["pages"]:
            contract_files.save(record_id, pg["name"], (work / pg["name"]).read_bytes())
            pages.append(pg)
        return pages
    finally:
        cleanup(work)


def title_from(about: dict, fallback: str) -> str:
    parts = [x for x in [about.get("property_no") and f"Unit {about['property_no']}", about.get("building_name"),
                         about.get("tenant_name")] if x]
    return (" · ".join(parts) or fallback)[:200]


# --- renewal rows ---------------------------------------------------------------------------

def start_rows(values: dict, today: date | None = None) -> dict:
    """Rows for step 2: what the original says and a starting new value (never invented: dates
    are suggested from the old end date, amounts start as last year's and are labelled so)."""
    sug = rn.suggested_dates((values.get("end_date") or {}).get("value"), today)
    rows = {}
    for k in KEYS:
        v = values.get(k) or {}
        old = v.get("value")
        row = {"label": LABEL[k], "kind": KIND[k], "old": old, "old_text": v.get("text"), "page": v.get("page"),
               "new": None, "src": None, **({"old_ocr": True} if v.get("ocr") else {})}
        if KIND[k] == "date" and sug.get(k):
            row["new"], row["src"] = sug[k], "suggested"
        elif KIND[k] == "money" and old is not None:
            row["new"], row["src"] = old, "same as last year"
        rows[k] = row
    return rows


def parse_row_value(kind: str, v):
    """A value typed in step 2: ISO date, or an amount (int = fils; text = AED)."""
    if v in (None, ""):
        return None
    if kind == "date":
        try:
            return date.fromisoformat(str(v)).isoformat()
        except ValueError as exc:
            raise ValueError("Enter dates as a full date.") from exc
    if isinstance(v, bool):
        raise ValueError("Enter an amount.")
    if isinstance(v, int):
        if v < 0:
            raise ValueError("Amounts can't be negative.")
        return v
    from .ocr.parsers import parse_money

    fils = parse_money(str(v))
    if fils is None:
        raise ValueError("Enter an amount such as 85,000.")
    return fils


def changes(rows: dict) -> list[dict]:
    return [{"key": k, "kind": r["kind"], "old": r["old"], "new": r["new"]} for k, r in rows.items()
            if r.get("old") is not None and r.get("new") is not None and r["old"] != r["new"]]


def summary(rows: dict, report: dict) -> dict:
    """Group the worker's report for step 3: changed (by value), needs a decision, couldn't change."""
    occ = {o["id"]: o for o in report.get("occurrences", [])}
    changed: dict[str, list] = {}
    decide, failed, check = [], [], []
    for r in report.get("results", []):
        o = occ.get(r["id"], {})
        item = {"id": r["id"], "key": r["key"], "label": LABEL.get(r["key"], r["key"]), "page": r["page"],
                "found": o.get("found"), "context": o.get("context"), "where": o.get("where"),
                "rect": o.get("rect"), "new_text": r.get("new_text"), "reason": r.get("reason")}
        if r["status"] == "changed":
            changed.setdefault(r["key"], []).append(item)
        elif r["status"] == "check":
            changed.setdefault(r["key"], []).append(item)
            check.append(item)
        elif r["status"] == "skipped":
            decide.append(item)
        else:
            failed.append(item)
    not_found = [{"key": c["key"], "label": LABEL[c["key"]]} for c in changes(rows)
                 if not any(r["key"] == c["key"] for r in report.get("results", []))]
    return {
        "changed": [{"key": k, "label": LABEL.get(k, k), "old": rows[k]["old"], "new": rows[k]["new"],
                     "kind": rows[k]["kind"], "places": v} for k, v in changed.items()],
        "decide": decide, "failed": failed, "not_found": not_found, "check": check,
        "signatures": report.get("signatures", []), "kept": report.get("kept", []),
        "scan_pages": report.get("scan_pages", []),
    }
