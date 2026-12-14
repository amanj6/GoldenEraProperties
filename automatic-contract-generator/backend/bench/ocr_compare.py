"""Compare the ways of reading documents on THIS computer, with made-up documents only.

    python bench/ocr_compare.py              # all ~46 documents (run from the backend folder)
    python bench/ocr_compare.py --quick      # one of each kind, for a fast check
    python bench/ocr_compare.py --no-paddle  # Tesseract only

Pipelines, all through the app's own reading and field-matching code:
  A   the file as uploaded, read by Tesseract (how photos were read before the photo editor)
  B0  the photo editor with enhancement OFF (suggested edges, straightening only), then Tesseract
  B   the photo editor with Gentle enhancement, then Tesseract
  C0  the same image as B0, read by PaddleOCR (PP-OCRv6 Medium for English; PP-OCRv5 Arabic for
      "Arabic and English")
  C   the same image as B, read by PaddleOCR
  S   as C with PP-OCRv6 Small, English only: a lighter reference, not a candidate default
B0/C0 and B/C get identical images, so each pair compares the engines alone; B0 vs B (and C0 vs C)
shows what the enhancement does. PDFs skip the editor: for them B0 = B = A and C0 = C.
Results are reported separately for PDFs, scans and photos.

Prints a short report with no personal data (all documents are invented) and saves the details
as JSON in data/bench/. Nothing is sent anywhere.
"""
from __future__ import annotations

import argparse
import io
import json
import os
import platform
import random
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent / "tests"))  # synthetic.py: made-up contract data

import numpy as np  # noqa: E402
import pymupdf  # noqa: E402
from PIL import Image, ImageDraw, ImageFilter, ImageFont  # noqa: E402

# --- made-up documents -------------------------------------------------------------------

PEOPLE = [  # (English name, Arabic name or None, nationality code, passport no.)
    ("Sample Q Tenantson", "سامي قاسم المستأجر", "IND", "N1234567"),
    ("Testa Ownerly", "تيستا المالك", "GBR", "123456789"),
    ("Mock Anna Renter-Smith", "منى أحمد التجريبي", "PHL", "P7654321A"),
    ("Placeholder Ray Lessorby", "فاطمة سالم الوهمي", "PAK", "AB1234561"),
    ("Dummy O'Neil Tenant", None, "IRL", "PX0000012"),
    ("Fictiva Al Testari", None, "EGY", "A00000123"),
]


def luhn_digit(digits: str) -> str:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2 == 0:
            d *= 2
            d -= 9 if d > 9 else 0
        total += d
    return str((10 - total % 10) % 10)


def eid_for(i: int) -> str:
    body = f"784{1960 + i * 7:04d}{1000001 + i * 31:07d}"
    return f"{body[:3]}-{body[3:7]}-{body[7:14]}-{luhn_digit(body)}"


def render_html(html: str, w_pt: float, h_pt: float, px_wide: int) -> Image.Image:
    """PyMuPDF's HTML layout shapes Arabic properly (joined letters, right to left)."""
    doc = pymupdf.open()
    page = doc.new_page(width=w_pt, height=h_pt)
    page.insert_htmlbox(pymupdf.Rect(14, 12, w_pt - 14, h_pt - 10), html)
    pix = page.get_pixmap(dpi=int(72 * px_wide / w_pt))
    return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)


def _ar(line: str) -> str:
    return f'<p dir="rtl" style="text-align:right;margin:2px 0">{line}</p>'


def _en(line: str, mono: bool = False) -> str:
    st = "font-family:monospace;letter-spacing:1px;" if mono else ""
    return f'<p style="margin:2px 0;{st}">{line}</p>'


def id_front(i: int, bilingual: bool) -> tuple[Image.Image, dict, list[str]]:
    name, ar, nat, _ = PEOPLE[i]
    eid = eid_for(i)
    lines = [_en("<b>SYNTHETIC TEST IDENTITY CARD</b>")]
    ar_lines = []
    if bilingual and ar:
        ar_lines = ["بطاقة هوية تجريبية", f"الاسم: {ar}"]
        lines.append(_ar(ar_lines[0]))
    lines += [_en(f"ID Number: {eid}"), _en(f"Name: {name}")]
    if bilingual and ar:
        lines.append(_ar(ar_lines[1]))
    lines.append(_en("Nationality: Testland"))
    img = render_html('<div style="font-size:11px">' + "".join(lines) + "</div>", 243, 153, 1400)
    return img, {"tenant_name": name, "tenant_eid": eid}, ar_lines


def id_back(i: int) -> tuple[Image.Image, dict, list[str]]:
    from app.ocr.mrz import check_digit as cd

    name, _, nat, _ = PEOPLE[i]
    eid = eid_for(i)
    digits = eid.replace("-", "")
    doc = f"{100000000 + i * 1111:09d}"
    parts = name.upper().replace("-", "<").replace("'", "").split()
    l1 = (f"ILARE{doc}{cd(doc)}{digits}" + "<" * 30)[:30]
    l2 = (f"900101{cd('900101')}M300101{cd('300101')}{nat}" + "<" * 30)[:29] + "0"
    l3 = (f"{parts[-1]}<<{'<'.join(parts[:-1])}" + "<" * 30)[:30]
    html = ('<div style="font-size:12px">' + _en("<b>SYNTHETIC ID CARD BACK (TEST ONLY)</b>") + "<br/>"
            + "".join(_en(x.replace("<", "&lt;"), mono=True) for x in (l1, l2, l3)) + "</div>")
    img = render_html(html, 243, 153, 1400)
    return img, {"tenant_eid": eid, "tenant_name": " ".join(parts[:-1] + parts[-1:]).replace("<", " ")}, []


def passport(i: int) -> tuple[Image.Image, dict, list[str]]:
    from app.ocr.mrz import check_digit as cd

    name, _, nat, number = PEOPLE[i]
    parts = name.upper().replace("-", "<").replace("'", "").split()
    l1 = (f"P<{nat}{parts[-1]}<<{'<'.join(parts[:-1])}" + "<" * 44)[:44]
    num = (number + "<" * 9)[:9]
    l2 = (f"{num}{cd(num)}{nat}900101{cd('900101')}M300101{cd('300101')}" + "<" * 14 + "00")[:44]
    html = ('<div style="font-size:11px">' + _en("<b>SYNTHETIC PASSPORT (TEST ONLY)</b>")
            + _en(f"Surname: {parts[-1]}") + _en(f"Given names: {' '.join(parts[:-1])}")
            + _en("Date of birth: 01 JAN 1990") + "<br/><br/><br/>"
            + "".join(_en(x.replace("<", "&lt;"), mono=True) for x in (l1, l2)) + "</div>")
    img = render_html(html, 360, 250, 1800)
    return img, {"tenant_eid": number, "tenant_name": " ".join(parts[:-1] + parts[-1:]).replace("<", " ")}, []


DEED = [("Owners and their shares: Testa Ownerly (100%)", "المالكون وحصصهم: تيستا المالك"),
        ("Plot No: 0012-345", "رقم الأرض: 0012-345"), ("Building Name: Example Tower A", "اسم المبنى: برج المثال"),
        ("Property No: 0907", "رقم العقار: 0907"), ("Area in sq meters: 85.47", "المساحة بالمتر المربع: 85.47"),
        ("Community: Sample District", "المنطقة: الحي التجريبي")]
EJARI = [("Tenant Name: Sample Q Tenantson", "اسم المستأجر: سامي قاسم المستأجر"),
         ("Owner Name: Testa Ownerly", "اسم المالك: تيستا المالك"),
         ("Contract Start Date: 01/02/2027", "تاريخ بداية العقد: 01/02/2027"),
         ("Contract End Date: 31/01/2028", "تاريخ نهاية العقد: 31/01/2028"),
         ("Annual Rent: AED 85,000", "الإيجار السنوي: 85,000 درهم"), ("Property Usage: Residential", "نوع الاستخدام: سكني"),
         ("Building Name: Example Tower A", "اسم المبنى: برج المثال"), ("Unit No: 0907", "رقم الوحدة: 0907")]


def a4_doc(title: str, title_ar: str, rows) -> tuple[Image.Image, list[str]]:
    body = _en(f"<b>{title}</b>") + _ar(f"<b>{title_ar}</b>") + "<br/>"
    for en, ar in rows:
        body += _en(en) + _ar(ar)
    return render_html(f'<div style="font-size:12px">{body}</div>', 595, 842, 2480), [title_ar] + [a for _, a in rows]


def title_deed() -> tuple[Image.Image, dict, list[str]]:
    img, ar = a4_doc("SYNTHETIC TITLE DEED (TEST ONLY)", "سند ملكية تجريبي", DEED)
    return img, {"plot_no": "0012-345", "building_name": "Example Tower A", "property_no": "0907",
                 "area_sqm": "85.47", "location": "Sample District"}, ar


def ejari() -> tuple[Image.Image, dict, list[str]]:
    img, ar = a4_doc("SYNTHETIC EJARI CERTIFICATE (TEST ONLY)", "شهادة إيجاري تجريبية", EJARI)
    return img, {"tenant_name": "Sample Q Tenantson", "owner_name": "Testa Ownerly", "start_date": "2027-02-01",
                 "end_date": "2028-01-31", "annual_rent": 8500000, "property_usage": "residential",
                 "building_name": "Example Tower A", "property_no": "0907"}, ar


def tenancy_form() -> tuple[bytes, dict]:
    from synthetic import filled_draft

    from app.ocr.template_read import CURRENT
    from app.pdf.render import render

    data = filled_draft()
    for k in ("tenant_email", "makani_no"):
        data["fields"][k] = {"v": None, "src": None}
    doc = pymupdf.open(stream=render(data, mode="print").pdf, filetype="pdf")
    out = pymupdf.open()
    out.insert_pdf(doc, from_page=0, to_page=2)
    values = {k: v["v"] for k, v in data["fields"].items()}
    return out.tobytes(), {k: v for k, v in values.items() if k in CURRENT.fields and v not in (None, "")}


def mixed_form(pdf: bytes, keys=("tenant_name", "tenant_eid", "annual_rent", "premises_no")) -> bytes:
    from app.ocr.template_read import CURRENT

    font_buf = io.BytesIO(pymupdf.Font("notos").buffer)
    doc = pymupdf.open(stream=pdf, filetype="pdf")
    for key in keys:
        box = CURRENT.fields.get(key)
        if box is None:
            continue
        page = doc[box.page]
        area = pymupdf.Rect(box.x0, box.line_y - 13, box.x1, box.line_y + 3)
        words = [w for w in page.get_text("words") if area.contains(pymupdf.Rect(w[:4]).tl + (0.5, 0.5))]
        if not words:
            continue
        text = " ".join(w[4] for w in words)
        r = pymupdf.Rect(min(w[0] for w in words), min(w[1] for w in words), max(w[2] for w in words),
                         max(w[3] for w in words))
        page.add_redact_annot(r)
        page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE)
        k = 300 / 72
        font_buf.seek(0)
        font = ImageFont.truetype(font_buf, int(r.height * k * 0.8))
        img = Image.new("L", (int(font.getlength(text)) + 24, int(r.height * k) + 12), 255)
        ImageDraw.Draw(img).text((10, 4), text, fill=0, font=font)
        buf = io.BytesIO()
        img.save(buf, "PNG")
        page.insert_image(pymupdf.Rect(r.x0 - 2.4, r.y0 - 1.4, r.x0 - 2.4 + img.width / k, r.y0 - 1.4 + img.height / k),
                          stream=buf.getvalue())
    return doc.tobytes()


def page_image(pdf: bytes, n: int, dpi: int) -> Image.Image:
    pix = pymupdf.open(stream=pdf, filetype="pdf")[n].get_pixmap(dpi=dpi)
    return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)


def as_scan(img: Image.Image, seed: int) -> bytes:
    """A flatbed/office scan: slight skew, sensor noise, JPEG."""
    rnd = np.random.default_rng(seed)
    img = img.rotate(rnd.uniform(-0.7, 0.7), fillcolor=(250, 250, 250), resample=Image.BICUBIC)
    arr = np.asarray(img).astype(np.float32) + rnd.normal(0, 7, (img.height, img.width, 1))
    img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(0.5))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    return buf.getvalue()


def as_photo(img: Image.Image, seed: int, long_side: int = 2600) -> bytes:
    """A phone photo: at an angle on a dark desk, uneven light, slight blur, JPEG."""
    import cv2

    rnd = random.Random(seed)
    w, h = img.size
    cw, ch = (long_side, int(long_side * 0.75)) if w >= h else (int(long_side * 0.75), long_side)
    scale = min(cw / w, ch / h) * 0.82
    dw, dh = w * scale, h * scale
    x0, y0 = (cw - dw) / 2, (ch - dh) / 2
    j = lambda: rnd.uniform(-0.05, 0.05) * min(dw, dh)  # noqa: E731
    dst = np.float32([[x0 + j(), y0 + j()], [x0 + dw + j(), y0 + j()], [x0 + dw + j(), y0 + dh + j()], [x0 + j(), y0 + dh + j()]])
    src = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
    m = cv2.getPerspectiveTransform(src, dst)
    warped = cv2.warpPerspective(np.asarray(img), m, (cw, ch), borderValue=(55, 50, 45), flags=cv2.INTER_AREA)
    grad = np.linspace(1.0, rnd.uniform(0.55, 0.7), cw, dtype=np.float32)[None, :, None]
    if rnd.random() < 0.5:
        grad = grad[:, ::-1]
    out = Image.fromarray(np.clip(warped.astype(np.float32) * grad, 0, 255).astype(np.uint8))
    out = out.filter(ImageFilter.GaussianBlur(rnd.uniform(0.8, 1.3)))
    buf = io.BytesIO()
    out.save(buf, "JPEG", quality=82)
    return buf.getvalue()


def corpus(quick: bool) -> list[dict]:
    docs = []

    def add(group, name, content, doc_type, expected, lang="en", role="", arabic=(), pages=1):
        docs.append(dict(group=group, name=name, content=content, doc_type=doc_type, expected=expected,
                         lang=lang, role=role, arabic=list(arabic), pages=pages))

    n = 2 if quick else 6
    for i in range(n):
        img, exp, _ = id_front(i, bilingual=False)
        add("Emirates ID front, scan", f"idf-scan-{i}", as_scan(img, i), "emirates_id", exp, role="tenant")
        add("Emirates ID front, photo", f"idf-photo-{i}", as_photo(img, 100 + i), "emirates_id", exp, role="tenant")
    for i in range(1 if quick else 4):
        img, exp, ar = id_front(i, bilingual=True)
        add("ID front Arabic+English, scan", f"idfa-scan-{i}", as_scan(img, 10 + i), "emirates_id", exp, "ar_en", "tenant", ar)
        add("ID front Arabic+English, photo", f"idfa-photo-{i}", as_photo(img, 110 + i), "emirates_id", exp, "ar_en", "tenant", ar)
    for i in range(1 if quick else 3):
        img, exp, _ = id_back(i)
        add("Emirates ID back, scan", f"idb-scan-{i}", as_scan(img, 20 + i), "emirates_id", exp, role="tenant")
        add("Emirates ID back, photo", f"idb-photo-{i}", as_photo(img, 120 + i), "emirates_id", exp, role="tenant")
    for i in range(1 if quick else 4):
        img, exp, _ = passport(i + 2 if i else 0)
        add("Passport, scan", f"pp-scan-{i}", as_scan(img, 30 + i), "passport", exp, role="tenant")
        add("Passport, photo", f"pp-photo-{i}", as_photo(img, 130 + i), "passport", exp, role="tenant")
    for i in range(1 if quick else 2):
        img, exp, ar = title_deed()
        add("Title deed Arabic+English, scan", f"deed-scan-{i}", as_scan(img, 40 + i), "title_deed", exp, "ar_en", arabic=ar)
        add("Title deed Arabic+English, photo", f"deed-photo-{i}", as_photo(img, 140 + i), "title_deed", exp, "ar_en", arabic=ar)
        img, exp, ar = ejari()
        add("Ejari Arabic+English, scan", f"ejari-scan-{i}", as_scan(img, 50 + i), "ejari", exp, "ar_en", arabic=ar)
        add("Ejari Arabic+English, photo", f"ejari-photo-{i}", as_photo(img, 150 + i), "ejari", exp, "ar_en", arabic=ar)
    pdf, values = tenancy_form()
    from app.ocr.template_read import CURRENT

    page1 = {k: v for k, v in values.items() if CURRENT.fields[k].page == 0}
    add("Tenancy form, digital PDF", "form-digital", pdf, "tenancy_contract", values, pages=3)
    add("Tenancy form, mixed PDF", "form-mixed", mixed_form(pdf), "tenancy_contract", values, pages=3)
    add("Tenancy form p.1, 300-dpi scan", "form-scan", as_scan(page_image(pdf, 0, 300), 60), "tenancy_contract", page1)
    add("Tenancy form p.1, photo", "form-photo", as_photo(page_image(pdf, 0, 220), 160, 3200), "tenancy_contract", page1)
    return docs


# --- measuring ---------------------------------------------------------------------------

class PeakMemory:
    """Peak memory (resident) of the reading processes: everything this script started."""

    def __init__(self):
        import psutil

        self.me = psutil.Process()
        self.peak = 0
        self._stop = threading.Event()
        self._t = threading.Thread(target=self._run, daemon=True)

    def _run(self):
        while not self._stop.is_set():
            total = 0
            try:
                for c in self.me.children(recursive=True):
                    try:
                        total += c.memory_info().rss
                    except Exception:
                        pass
            except Exception:
                pass
            self.peak = max(self.peak, total)
            time.sleep(0.05)

    def __enter__(self):
        self._t.start()
        return self

    def __exit__(self, *a):
        self._stop.set()
        self._t.join()


def lev(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def _clean_ar(s: str) -> str:
    return " ".join(s.replace("‎", "").replace("‏", "").replace("؜", "").split())


def score(doc: dict, sugg: list[dict], arabic: list[str]) -> dict:
    exp = {k: str(v) for k, v in doc["expected"].items()}
    got: dict[str, list[str]] = {}
    for s in sugg:
        if s.get("value") not in (None, ""):
            got.setdefault(s["field"], []).append(" ".join(str(s["value"]).split()))
    right = [k for k, v in exp.items() if v in got.get(k, [])]
    wrong = [k for k, v in exp.items() if k in got and v not in got[k]]
    missed = [k for k in exp if k not in got]
    extra = sorted(k for k in got if k not in exp)
    all_vals = {(k, v) for k, vs in got.items() for v in vs}
    misplaced = [k for k, v in exp.items() if k not in right and any(val == v and f != k for f, val in all_vals)]
    out = dict(expected=len(exp), right=len(right), wrong=wrong, missed=missed, extra=extra, misplaced=misplaced)
    if doc["arabic"]:
        found = [_clean_ar(x) for x in arabic]
        sims, exact = [], 0
        for want in (_clean_ar(x) for x in doc["arabic"]):
            best = max((1 - lev(want, f) / max(len(want), len(f), 1) for f in found), default=0.0)
            sims.append(max(best, 0.0))
            exact += want in found
        out["arabic_lines"] = len(doc["arabic"])
        out["arabic_exact"] = exact
        out["arabic_char_acc"] = round(statistics.mean(sims), 3)
    return out


def prepare(content: bytes, enhance: str = "gentle") -> tuple[bytes, bool, float]:
    """What the photo editor does when the person presses "Use this" with the suggested edges."""
    from app import config
    from app.ocr import scan

    t = time.perf_counter()
    img = scan.load(content, config.settings.max_image_pixels)
    corners, found = scan.suggest_corners(img)
    out = scan.process(img, corners if found else scan.FULL, 0, 0.0, enhance)
    return scan.png(out), found, time.perf_counter() - t


def read(doc: dict, content: bytes, engine: str) -> dict:
    from app.ocr.extract import check_upload
    from app.routers.drafts import read_document

    kind = check_upload(content, doc["name"] + (".pdf" if content[:4] == b"%PDF" else ".jpg"))
    with PeakMemory() as mem:
        t = time.perf_counter()
        res, _, sugg = read_document(content, kind, doc["name"], doc["doc_type"], doc["role"], "bench",
                                     lang=doc["lang"], engine=engine)
        dt = time.perf_counter() - t
    if res.get("status") == "failed":
        return dict(failed=res.get("message", "failed"), seconds=dt, peak_mb=mem.peak / 2**20)
    return dict(engine=res.get("engine"), note=res.get("engine_note", ""), seconds=dt, peak_mb=mem.peak / 2**20,
                **score(doc, sugg, res.get("arabic", [])))


def machine() -> dict:
    import psutil

    from app import config

    info = dict(system=f"{platform.system()} {platform.release()}", machine=platform.machine(),
                processor=platform.processor() or "", cpus=os.cpu_count(),
                memory_gb=round(psutil.virtual_memory().total / 2**30, 1), python=platform.python_version())
    try:
        info["tesseract"] = subprocess.run([config.settings.tesseract_cmd, "--version"], capture_output=True,
                                           text=True, timeout=20).stdout.splitlines()[0]
    except Exception:
        info["tesseract"] = "not found"
    if sys.platform == "win32":
        try:
            info["processor"] = subprocess.run(["powershell", "-NoProfile", "-Command",
                                                "(Get-CimInstance Win32_Processor).Name"],
                                               capture_output=True, text=True, timeout=30).stdout.strip()
        except Exception:
            pass
    elif sys.platform == "darwin":
        info["processor"] = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True,
                                           text=True).stdout.strip()
    return info


def folder_mb(p) -> float | None:
    p = Path(p)
    if not p.exists():
        return None
    return round(sum(f.stat().st_size for f in p.rglob("*") if f.is_file()) / 2**20, 1)


def warm(lang: str) -> float | None:
    """Start PaddleOCR and load one language's models: the 'first read' cost, measured on its own."""
    from app.ocr import paddle_client

    img = Image.new("RGB", (600, 120), "white")
    ImageDraw.Draw(img).text((10, 40), "WARM UP 123", fill="black")
    buf = io.BytesIO()
    img.save(buf, "PNG")
    t = time.perf_counter()
    r = read(dict(name="warm", doc_type="other", role="", lang=lang, expected={}, arabic=[]), buf.getvalue(), "paddle")
    return time.perf_counter() - t if r.get("engine") == "paddle" else None


# --- report --------------------------------------------------------------------------------

def fmt_table(rows: list[dict], pipes: list[str]) -> str:
    head = "| Documents | n | " + " | ".join(f"{p}: right / wrong / missed / extra | {p}: s per page (median, max) | {p}: peak MB"
                                              for p in pipes) + " |"
    sep = "|" + "---|" * (2 + 3 * len(pipes))
    out = [head, sep]
    groups = sorted({r["group"] for r in rows}, key=lambda g: [r["group"] for r in rows].index(g))
    for g in groups:
        rs = [r for r in rows if r["group"] == g]
        cells = [g, str(len(rs))]
        for p in pipes:
            res = [r["results"].get(p) for r in rs if r["results"].get(p) and "failed" not in r["results"][p]]
            if not res:
                cells += ["-", "-", "-"]
                continue
            exp = sum(x["expected"] for x in res)
            cells.append(f"{sum(x['right'] for x in res)}/{exp} · {sum(len(x['wrong']) for x in res)} · "
                         f"{sum(len(x['missed']) for x in res)} · {sum(len(x['extra']) for x in res)}")
            per = [x["seconds"] / r["pages"] for x, r in zip(res, rs)]
            cells.append(f"{statistics.median(per):.1f}, {max(per):.1f}")
            cells.append(f"{max(x['peak_mb'] for x in res):.0f}")
        out.append("| " + " | ".join(cells) + " |")
    return "\n".join(out)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--no-paddle", action="store_true")
    ap.add_argument("--no-small", action="store_true", help="skip the PP-OCRv6 Small reference")
    ap.add_argument("--only", default="", help="comma-separated pipelines, e.g. B,C")
    args = ap.parse_args()

    from app import envfile

    envfile.load()
    work = Path(tempfile.mkdtemp(prefix="ocr-bench-"))
    os.environ["DATA_DIR"] = str(work)  # temp files of this run only; the app's data isn't touched
    if os.environ.get("OCR_PADDLE_PYTHON") and not args.no_paddle:
        os.environ["OCR_PADDLE_ENABLED"] = "true"
    from app import config

    config.reload_settings()
    models_dir = config.settings.ocr_models_dir
    from app.ocr import engines, paddle_client

    paddle_ok = not args.no_paddle and engines.paddle_status()[0]
    pipes = ["A", "B0", "B"] + (["C0", "C"] if paddle_ok else [])
    small_ok = paddle_ok and not args.no_small and (models_dir / "official_models" / "PP-OCRv6_small_rec_onnx").exists()
    if small_ok:
        pipes.append("S")
    if args.only:
        pipes = [p for p in pipes if p in args.only.split(",")]
    info = machine()
    print(f"Computer: {info['processor'] or info['machine']}, {info['cpus']} cores, {info['memory_gb']} GB, {info['system']}")
    print(f"Tesseract: {info['tesseract']}; PaddleOCR: {'yes' if paddle_ok else 'no (' + engines.paddle_status()[1] + ')'}")
    docs = corpus(args.quick)
    print(f"{len(docs)} made-up documents; pipelines {', '.join(pipes)}\n", flush=True)

    rows = []
    prepared = {}
    for d in docs:
        is_pdf = d["content"][:4] == b"%PDF"
        if is_pdf:
            prepared[d["name"]] = {"gentle": (d["content"], None, 0.0), "off": (d["content"], None, 0.0)}
        else:
            prepared[d["name"]] = {"gentle": prepare(d["content"]), "off": prepare(d["content"], "off")}
        g = prepared[d["name"]]["gentle"]
        kind = "PDF" if is_pdf else ("photo" if "photo" in d["name"] else "scan")
        rows.append(dict(group=d["group"], name=d["name"], lang=d["lang"], pages=d["pages"], pdf=is_pdf, kind=kind,
                         edges_found=g[1], editor_s=round(g[2], 2), results={}))

    warmups = {}
    for p in pipes:
        if p in ("C0", "C", "S"):
            paddle_client.stop()
            if p == "S":
                os.environ["OCR_PADDLE_EN_MODELS"] = "PP-OCRv6_small_det,PP-OCRv6_small_rec"
            else:
                os.environ.pop("OCR_PADDLE_EN_MODELS", None)
        for lang in ("en", "ar_en"):
            if p == "S" and lang != "en":
                continue
            if p in ("C0", "C", "S"):
                paddle_client.stop()  # one language loaded at a time, as in the app
                warmups[f"{p} {lang}"] = warm(lang)
            for d, row in zip(docs, rows):
                if d["lang"] != lang:
                    continue
                if row["pdf"] and p in ("B0", "B"):
                    row["results"][p] = row["results"].get("A")
                    continue
                if row["pdf"] and p == "C" and "C0" in row["results"]:
                    row["results"]["C"] = row["results"]["C0"]
                    continue
                enh = "off" if p in ("B0", "C0") else "gentle"
                if p == "A":
                    content, engine = d["content"], "tesseract"
                else:
                    content = prepared[d["name"]][enh][0]
                    engine = "tesseract" if p.startswith("B") else "paddle"
                r = read(d, content, engine)
                if engine == "paddle" and r.get("engine") != "paddle" and "failed" not in r:
                    r = dict(failed="PaddleOCR wasn't used: " + r.get("note", ""), seconds=r["seconds"], peak_mb=r["peak_mb"])
                row["results"][p] = r
                status = r.get("failed") or f"{r['right']}/{r['expected']}"
                print(f"  {p} {d['name']:<16} {status:<10} {r['seconds']:6.1f} s {r['peak_mb']:6.0f} MB", flush=True)
    paddle_client.stop()

    disk = {"paddle_models_mb": folder_mb(models_dir / "official_models"),
            "tesseract_app_tessdata_mb": folder_mb(models_dir / "tessdata")}
    if os.environ.get("OCR_PADDLE_PYTHON"):
        disk["paddle_environment_mb"] = folder_mb(Path(os.environ["OCR_PADDLE_PYTHON"]).parents[1])

    print("\n## Results (made-up documents)\n")
    print(fmt_table(rows, pipes))
    print("\n## Totals by kind of document\n")
    print("| Kind | Pipeline | right | wrong | missed | extra | s per page (median) |\n|---|---|---|---|---|---|---|")
    for kind in ("PDF", "scan", "photo"):
        for p in pipes:
            res = [(r, r["results"][p]) for r in rows if r["kind"] == kind and r["results"].get(p)
                   and "failed" not in r["results"][p]]
            if not res:
                continue
            print(f"| {kind} | {p} | {sum(x['right'] for _, x in res)}/{sum(x['expected'] for _, x in res)} | "
                  f"{sum(len(x['wrong']) for _, x in res)} | {sum(len(x['missed']) for _, x in res)} | "
                  f"{sum(len(x['extra']) for _, x in res)} | "
                  f"{statistics.median(x['seconds'] / r['pages'] for r, x in res):.1f} |")
    print("\nright = exact value in the right field; wrong = a different value in that field; missed = no value;"
          " extra = a value for a field the document doesn't have.")
    ar_rows = [r for r in rows if any("arabic_lines" in (x or {}) for x in r["results"].values())]
    if ar_rows:
        print("\n## Arabic text (kept for reference only, never put into fields)\n")
        print("| Pipeline | lines read exactly | character accuracy (mean) |\n|---|---|---|")
        for p in pipes:
            res = [r["results"][p] for r in ar_rows if r["results"].get(p) and "arabic_lines" in r["results"][p]]
            if res:
                print(f"| {p} | {sum(x['arabic_exact'] for x in res)}/{sum(x['arabic_lines'] for x in res)} | "
                      f"{statistics.mean(x['arabic_char_acc'] for x in res):.1%} |")
    for tb, tc in (("B0", "C0"), ("B", "C")):
        if tc not in pipes:
            continue
        print(f"\n## Where one engine did worse ({tb} Tesseract vs {tc} PaddleOCR, same processed image)\n")
        for r in rows:
            b, c = r["results"].get(tb), r["results"].get(tc)
            if not b or not c or "failed" in b or "failed" in c:
                continue
            bw = set(b["wrong"] + b["missed"])
            cw = set(c["wrong"] + c["missed"])
            if bw - cw or cw - bw or set(b["extra"]) != set(c["extra"]):
                print(f"- {r['name']}: Tesseract missed/wrong {sorted(bw - cw) or '-'}; PaddleOCR missed/wrong "
                      f"{sorted(cw - bw) or '-'}; extra B {b['extra'] or '-'} C {c['extra'] or '-'}")
    print(f"\nFirst read after start (loading the models), seconds: "
          + ", ".join(f"{k} {v:.1f}" if v else f"{k} n/a" for k, v in warmups.items()))
    print("Disk: " + ", ".join(f"{k} {v} MB" for k, v in disk.items() if v is not None))
    edges = [r["edges_found"] for r in rows if not r["pdf"]]
    print(f"Photo editor: edges suggested on {sum(edges)}/{len(edges)} images; "
          f"median processing {statistics.median([r['editor_s'] for r in rows if not r['pdf']]):.2f} s")

    out_dir = Path(config.BASE_DIR).parent.parent / "data" / "bench"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"ocr-compare-{datetime.now():%Y%m%d-%H%M%S}.json"
    out.write_text(json.dumps(dict(machine=info, pipelines=pipes, warmups=warmups, disk=disk,
                                   rows=[{k: v for k, v in r.items()} for r in rows]), indent=1, default=str))
    print(f"\nDetails saved to {out.relative_to(out_dir.parent.parent)} (made-up documents only; safe to send).")
    import shutil

    shutil.rmtree(work, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
