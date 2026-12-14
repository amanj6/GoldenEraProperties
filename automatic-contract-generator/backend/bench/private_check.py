"""Measure reading accuracy on your OWN documents without anyone looking at them. Prints counts only.

    python bench/private_check.py "C:\\path\\file.pdf" 1-2=title_deed 3=ejari 4-6=tenancy_contract

For each listed page that has digital text, the app's digital reading of that page is the
reference. The same page is turned into a 300-dpi scan and a phone-style photo, read by each
pipeline (A, B, C as in ocr_compare.py), and compared with the reference. Only numbers are
printed: no values, field names, text or images, and nothing is saved. The document is not copied
or sent anywhere; temporary images are deleted when it finishes.
"""
from __future__ import annotations

import os
import statistics
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ocr_compare as oc  # noqa: E402


def page_list(spec: str) -> list[int]:
    a, _, b = spec.partition("-")
    return list(range(int(a), int(b or a) + 1))


def main() -> int:
    if len(sys.argv) < 3:
        print(__doc__)
        return 2
    from app import envfile

    envfile.load()
    work = tempfile.mkdtemp(prefix="ocr-private-")
    os.environ["DATA_DIR"] = work
    if os.environ.get("OCR_PADDLE_PYTHON"):
        os.environ["OCR_PADDLE_ENABLED"] = "true"
    from app import config

    config.reload_settings()
    import pymupdf

    from app.ocr import engines, paddle_client

    pipes = ["A", "B"] + (["C"] if engines.paddle_status()[0] else [])
    src = pymupdf.open(sys.argv[1])
    jobs = []
    for arg in sys.argv[2:]:
        pages, _, doc_type = arg.partition("=")
        for n in page_list(pages):
            jobs.append((n, doc_type))
    totals: dict = {}
    print(f"{len(jobs)} pages; pipelines {', '.join(pipes)}; counts only\n")
    for n, doc_type in jobs:
        one = pymupdf.open()
        one.insert_pdf(src, from_page=n - 1, to_page=n - 1)
        pdf = one.tobytes()
        if len(src[n - 1].get_text().strip()) < 50:
            print(f"page {n}: no digital text, so no reference; skipped")
            continue
        base = dict(name=f"p{n}", doc_type=doc_type, role="tenant" if doc_type in ("emirates_id", "passport") else "",
                    lang="en", arabic=[], pages=1)
        from app.ocr.extract import run_extraction
        from app.ocr import parsers

        ref = parsers.suggestions_for(doc_type, base["role"] or None, run_extraction(pdf, "pdf"), "ref")
        expected = {}
        for s in ref:
            if s.get("value") not in (None, "") and s["field"] not in expected:
                expected[s["field"]] = " ".join(str(s["value"]).split())
        if not expected:
            print(f"page {n}: the digital reading found no fields, so no reference; skipped")
            continue
        doc = dict(base, expected=expected)
        img = oc.page_image(pdf, 0, 300)
        variants = {"scan": oc.as_scan(img, n), "photo": oc.as_photo(oc.page_image(pdf, 0, 220), 500 + n, 3200)}
        for vname, content in variants.items():
            prepared = oc.prepare(content)[0]
            for p in pipes:
                r = oc.read(doc, content if p == "A" else prepared, "tesseract" if p in ("A", "B") else "paddle")
                if "failed" in r:
                    line = "failed"
                else:
                    line = (f"{r['right']}/{r['expected']} right, {len(r['wrong'])} wrong, {len(r['missed'])} missed, "
                            f"{len(r['extra'])} extra")
                    t = totals.setdefault((vname, p), dict(right=0, expected=0, wrong=0, missed=0, extra=0, s=[], mb=[]))
                    for k in ("right", "expected"):
                        t[k] += r[k]
                    for k in ("wrong", "missed", "extra"):
                        t[k] += len(r[k])
                    t["s"].append(r["seconds"])
                    t["mb"].append(r["peak_mb"])
                print(f"page {n} ({doc_type}) {vname:<5} {p}: {line}; {r['seconds']:.1f} s, {r['peak_mb']:.0f} MB", flush=True)
    paddle_client.stop()
    print("\n| Variant | Pipeline | right | wrong | missed | extra | s per page (median, max) | peak MB |")
    print("|---|---|---|---|---|---|---|---|")
    for (v, p), t in totals.items():
        print(f"| {v} | {p} | {t['right']}/{t['expected']} | {t['wrong']} | {t['missed']} | {t['extra']} | "
              f"{statistics.median(t['s']):.1f}, {max(t['s']):.1f} | {max(t['mb']):.0f} |")
    import shutil

    shutil.rmtree(work, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
