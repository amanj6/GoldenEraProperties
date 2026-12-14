"""Measure reading on your OWN documents without anyone else seeing them. Prints counts only.

    python bench/private_check.py FILE.pdf PAGES [--reference REF.json --key NAME]

PAGES is like  1-2=title_deed 3=ejari 4-6=tenancy_contract

* Pages with **no digital text** (scans) are read as they are ("supplied"), and again as a simulated
  phone photo of the same page.
* Pages **with digital text** are read three ways: the app's digital reading ("supplied"), and a
  simulated 300-dpi scan and phone photo of the page.
* **Accuracy** is counted only against a reference you checked by hand (optional JSON, kept private):
  {"<key>": {"<page>": {"doc_type": "...", "fields": {"tenant_name": "...", "annual_rent": "66000", ...}}}}
  Money in AED, dates YYYY-MM-DD. Matching ignores only case and spaces (and, for phone numbers,
  everything but digits and +).
* **Consistency** (digital pages only): how often a photo/scan reading agrees with the app's own digital
  reading of that page. That shows agreement, not accuracy: the digital reading can be wrong too.

Only numbers are printed: no values, field names, text or images. Nothing is saved, and temporary
images are deleted at the end.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ocr_compare as oc  # noqa: E402

MONEY = {"annual_rent", "contract_value", "security_deposit"}
AREA = {"area_sqm"}
PHONE = {"tenant_phone", "lessor_phone"}


def page_list(spec: str) -> list[int]:
    a, _, b = spec.partition("-")
    return list(range(int(a), int(b or a) + 1))


def same(field: str, ref: str, got) -> bool:
    if got in (None, ""):
        return False
    try:
        if field in MONEY:
            return abs(float(got) / 100 - float(ref)) < 0.005
        if field in AREA:
            return abs(float(str(got)) - float(ref)) < 0.005
    except ValueError:
        return False
    if field in PHONE:
        return re.sub(r"[^0-9+]", "", str(got)) == re.sub(r"[^0-9+]", "", ref)
    return re.sub(r"\s+", "", str(got)).upper() == re.sub(r"\s+", "", ref).upper()


def values(sugg: list[dict]) -> dict[str, list]:
    out: dict[str, list] = {}
    for s in sugg:
        if s.get("value") not in (None, ""):
            out.setdefault(s["field"], []).append(s["value"])
    return out


def against(ref: dict, got: dict) -> dict:
    """right: the reference value was suggested (and nothing else for that field); conflict: it was
    suggested next to a different value (the app shows both); wrong: only other values; missed: none."""
    c = dict(right=0, conflict=0, wrong=0, missed=0, n=len(ref))
    for f, r in ref.items():
        vs = got.get(f, [])
        ok = [v for v in vs if same(f, r, v)]
        if not vs:
            c["missed"] += 1
        elif ok and len(ok) == len(vs):
            c["right"] += 1
        elif ok:
            c["conflict"] += 1
        else:
            c["wrong"] += 1
    return c


def consistency(base: dict, got: dict) -> dict:
    c = dict(agree=0, differ=0, only_digital=0, only_ocr=0)
    for f in set(base) | set(got):
        a, b = base.get(f), got.get(f)
        if a and b:
            c["agree" if any(same(f, str(x) if f not in MONEY else str(float(x) / 100), y) for x in a for y in b)
              else "differ"] += 1
        elif a:
            c["only_digital"] += 1
        else:
            c["only_ocr"] += 1
    return c


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pdf")
    ap.add_argument("pages", nargs="+")
    ap.add_argument("--reference")
    ap.add_argument("--key", default="")
    ap.add_argument("--no-paddle", action="store_true")
    args = ap.parse_args()

    from app import envfile

    envfile.load()
    work = tempfile.mkdtemp(prefix="ocr-private-")
    os.environ["DATA_DIR"] = work
    if os.environ.get("OCR_PADDLE_PYTHON") and not args.no_paddle:
        os.environ["OCR_PADDLE_ENABLED"] = "true"
    from app import config

    config.reload_settings()
    import pymupdf

    from app.ocr import engines, paddle_client, parsers
    from app.ocr.extract import run_extraction

    pipes = ["A", "B0", "B"] + (["C0", "C"] if not args.no_paddle and engines.paddle_status()[0] else [])
    ref_all = json.loads(Path(args.reference).read_text()).get(args.key, {}) if args.reference else {}
    src = pymupdf.open(args.pdf)
    acc: dict = {}
    con: dict = {}
    times: dict = {}
    print(f"pipelines {', '.join(pipes)}; counts only")
    for spec in args.pages:
        pages, _, doc_type = spec.partition("=")
        for n in page_list(pages):
            one = pymupdf.open()
            one.insert_pdf(src, from_page=n - 1, to_page=n - 1)
            pdf = one.tobytes()
            digital = len(src[n - 1].get_text().split()) >= 20
            ref = ref_all.get(str(n), {}).get("fields", {})
            role = "tenant" if doc_type in ("emirates_id", "passport") else ""
            doc = dict(name=f"p{n}", doc_type=doc_type, role=role, lang="en", arabic=[], pages=1, expected={})
            base = None
            runs = []  # (variant, pipeline, content, engine)
            if digital:
                base = values(parsers.suggestions_for(doc_type, role or None, run_extraction(pdf, "pdf"), "p"))
                runs.append(("supplied", "digital", pdf, "tesseract"))
                variants = {"scan": oc.as_scan(oc.page_image(pdf, 0, 300), n),
                            "photo": oc.as_photo(oc.page_image(pdf, 0, 220), 500 + n, 3200)}
            else:
                import io

                buf = io.BytesIO()
                oc.page_image(pdf, 0, 300).save(buf, "JPEG", quality=90)
                variants = {"supplied": buf.getvalue(), "photo": oc.as_photo(oc.page_image(pdf, 0, 220), 500 + n, 3200)}
            for v, content in variants.items():
                prep = {"gentle": oc.prepare(content)[0], "off": oc.prepare(content, "off")[0]}
                for p in pipes:
                    img = content if p == "A" else prep["off" if p in ("B0", "C0") else "gentle"]
                    runs.append((v, p, img, "paddle" if p.startswith("C") else "tesseract"))
            print(f"page {n}: {'digital text' if digital else 'scan (no digital text)'}; "
                  f"{'hand-checked reference: ' + str(len(ref)) + ' fields' if ref else 'no reference'}", flush=True)
            for v, p, content, engine in runs:
                from app.routers.drafts import read_document

                kind = "pdf" if content[:4] == b"%PDF" else "image"
                import time

                t = time.perf_counter()
                res, _, sugg = read_document(content, kind, doc["name"], doc_type, role, "x", engine=engine)
                dt = time.perf_counter() - t
                if res.get("status") == "failed" or (engine == "paddle" and res.get("engine") != "paddle"):
                    print(f"  {v:<8} {p:<7} not read")
                    continue
                got = values(sugg)
                line = f"  {v:<8} {p:<7} {dt:5.1f} s"
                times.setdefault(p, []).append(dt)
                if ref:
                    c = against(ref, got)
                    k = (doc_type, "scan page" if not digital else "digital page", v, p)
                    a = acc.setdefault(k, dict(right=0, conflict=0, wrong=0, missed=0, n=0))
                    for x in a:
                        a[x] += c[x]
                    line += f" | reference: {c['right']}/{c['n']} right, {c['conflict']} conflict, {c['wrong']} wrong, {c['missed']} missed"
                if base is not None and p != "digital":
                    c = consistency(base, got)
                    k = (v, p)
                    a = con.setdefault(k, dict(agree=0, differ=0, only_digital=0, only_ocr=0))
                    for x in a:
                        a[x] += c[x]
                    line += f" | vs digital reading: {c['agree']} agree, {c['differ']} differ"
                print(line, flush=True)
    paddle_client.stop()
    print("\n### Against the hand-checked reference (accuracy)\n")
    print("| Document | Page kind | Variant | Pipeline | right | conflict shown | wrong | missed |\n|---|---|---|---|---|---|---|---|")
    for (dt_, kind, v, p), a in acc.items():
        print(f"| {dt_} | {kind} | {v} | {p} | {a['right']}/{a['n']} | {a['conflict']} | {a['wrong']} | {a['missed']} |")
    if con:
        print("\n### Against the app's own digital reading (consistency only, not accuracy)\n")
        print("| Variant | Pipeline | agree | differ | only digital | only OCR |\n|---|---|---|---|---|---|")
        for (v, p), a in con.items():
            print(f"| {v} | {p} | {a['agree']} | {a['differ']} | {a['only_digital']} | {a['only_ocr']} |")
    print("\nSeconds per page (median, max): " + ", ".join(
        f"{p} {statistics.median(t):.1f}, {max(t):.1f}" for p, t in times.items()))
    import shutil

    shutil.rmtree(work, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
