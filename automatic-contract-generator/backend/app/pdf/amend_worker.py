"""Isolated worker for uploaded contract PDFs: `python -m app.pdf.amend_worker <job.json>`.

Uploaded files are untrusted, so opening, reading, changing and drawing them happens in this
separate process (CPU limited), never in the web server. The job file names the input and output
paths (inside the app's private temp folder) and the operation. Prints one JSON object on stdout;
never prints document text anywhere else.
"""
from __future__ import annotations

import json
import os
import sys

MAX_PAGES = int(os.environ.get("MAX_CONTRACT_PAGES", "12"))


def _open(path: str):
    import pymupdf

    doc = pymupdf.open(path, filetype="pdf")
    if doc.needs_pass:
        raise ValueError("This PDF is protected with a password. Save an unprotected copy and upload that.")
    if doc.page_count > MAX_PAGES:
        raise ValueError(f"This PDF has {doc.page_count} pages; at most {MAX_PAGES} can be used.")
    if doc.page_count == 0:
        raise ValueError("This PDF has no pages.")
    return doc


def compose(job: dict) -> dict:
    """Photos (already turned upright, JPEG/PNG) as pages of one PDF, at A4 width."""
    import pymupdf

    out = pymupdf.open()
    for p in job["images"]:
        with open(p, "rb") as fh:
            data = fh.read()
        img = pymupdf.open(stream=data)
        w, h = img[0].rect.width, img[0].rect.height
        page = out.new_page(width=595.0, height=595.0 * h / w)
        page.insert_image(page.rect, stream=data)
    if out.page_count > MAX_PAGES:
        raise ValueError(f"These photos make {out.page_count} pages; at most {MAX_PAGES} can be used.")
    out.save(job["out"], garbage=4, deflate=True)
    return {"pages": out.page_count}


def inspect(job: dict) -> dict:
    from . import amend

    doc = _open(job["in"])
    with open(job["in"], "rb") as fh:
        pdf = fh.read()
    v = amend.read_values(pdf)
    about = {}
    for i, r in amend.form_pages(doc).items():
        for k in ("tenant_name", "property_no", "building_name"):
            if k in r["fields"] and k not in about:
                about[k] = r["fields"][k]["text"][:80]
    scans = [i + 1 for i, p in enumerate(doc) if not p.get_text("text").strip()]
    return {**v, "scan_pages": scans, "about": about}


def renew(job: dict) -> dict:
    from . import amend

    _open(job["in"])
    with open(job["in"], "rb") as fh:
        pdf = fh.read()
    areas = {int(k): v for k, v in (job.get("areas") or {}).items()}
    out, rep = amend.renew(pdf, job["changes"], job.get("decisions") or {}, areas)
    with open(job["out"], "wb") as fh:
        fh.write(out)
    return rep


def render(job: dict) -> dict:
    doc = _open(job["in"])
    names = []
    for i, page in enumerate(doc):
        pix = page.get_pixmap(dpi=job.get("dpi", 110), alpha=False, annots=True)
        name = f"{job['prefix']}-{i + 1}.png"
        pix.save(os.path.join(job["out_dir"], name))
        names.append({"name": name, "width": pix.width, "height": pix.height})
    return {"pages": names}


OPS = {"compose": compose, "inspect": inspect, "renew": renew, "render": render}


def _limit_resources() -> None:
    try:
        import resource

        resource.setrlimit(resource.RLIMIT_CPU, (240, 240))
        if sys.platform.startswith("linux"):
            resource.setrlimit(resource.RLIMIT_AS, (2_500_000_000, 2_500_000_000))
    except Exception:
        pass


if __name__ == "__main__":
    _limit_resources()
    try:
        with open(sys.argv[1], encoding="utf-8") as fh:
            job = json.load(fh)
        result = OPS[job["op"]](job)
    except ValueError as exc:
        result = {"error": str(exc)}
    except Exception:  # never echo document content
        result = {"error": "This file couldn't be processed."}
    sys.stdout.write(json.dumps(result))
