"""Footer sample sheets for choosing the contact-footer design (R1 / A2).

Usage:  python scripts/footer_samples.py <output folder> [variants, default 38,40,phone_first] [--sweep]

A variant is a uniform text size in px ("38", "40"), "phone_first" (bold 51 px phone
digits on their own row, 38 px email/website/ORN) or "phone_email_row" (bold 51 px phone and
38 px email on one row with a gold divider, 38 px website and ORN centred below). The last two
are comparison designs only. --sweep adds every single-poster layout, every palette and the
full-frame brand mode. A WhatsApp number is always saved and then confirmed once, as in Settings.

Runs entirely on a fresh temporary data folder: it never reads or writes the real data,
your own photos or secrets. Every sample goes through the real app path: create the post,
approve it with every check ticked, then download it. The downloaded files are what is
saved and measured.

Writes, per variant:
  <variant>/full/*.png         the downloaded 1080-wide files (JPEG end slide as .jpg)
  <variant>/phone/*.png        the whole poster reduced to 328 px wide (phone feed size)
  <variant>/contact_sheet.png  every sample side by side at phone size
plus compare_posters_phone.png / compare_footer_phone.png (the same posters side by side),
agreement.json (image, checklist and caption against the company settings) and
report.json / report.md with the measurements.

Made-up example values used only inside the temporary folder: ORN "12345", WhatsApp
"+971 50 000 0000", an old per-post WhatsApp "+44 7700 900123" and an old per-post email.
Developer flyers are synthetic art with a test permit QR, not real developer material.
"""
from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

PHONE_W = 328
EXAMPLE_ORN = "12345"
EXAMPLE_WHATSAPP = "+971 50 000 0000"
OLD_POST_WHATSAPP = "+44 7700 900123"
PERMIT_QR_DATA = "https://example.test/permit/TEST-0001"


def _isolate() -> Path:
    tmp = Path(tempfile.mkdtemp(prefix="gep_footer_samples_")).resolve()
    os.environ["GEP_DATA_DIR"] = str(tmp / "data")
    os.environ["GEP_SECRETS_DIR"] = str(tmp / "secrets")
    os.environ["GEP_MY_PHOTOS_DIR"] = str(tmp / "my-photos")
    os.environ.pop("GEP_CF_ACCOUNT_ID", None)
    os.environ.pop("GEP_CF_API_TOKEN", None)
    return tmp


def qr_matrix(data: str) -> list[list[bool]]:
    import qrcode
    q = qrcode.QRCode(border=0, error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=1)
    q.add_data(data)
    q.make(fit=True)
    return [list(r) for r in q.get_matrix()]


def read_modules(im, x0: float, y0: float, k: float, n: int) -> list[list[bool]]:
    g = im.convert("L")
    return [[g.getpixel((int(x0 + (c + 0.5) * k), int(y0 + (r + 0.5) * k))) < 128 for c in range(n)] for r in range(n)]


def flyer(size: int) -> tuple[bytes, dict]:
    """Synthetic square developer flyer (same design at every size) with a real test permit QR.
    Returns the JPEG bytes and where the QR modules are in the flyer."""
    from PIL import Image, ImageDraw
    from app.render import engine
    im = Image.new("RGB", (size, size), (20, 34, 58))
    d = ImageDraw.Draw(im)
    k = size / 1080
    for y in range(0, size, max(6, int(14 * k))):
        d.line([(0, y), (size, y)], fill=(26, 42, 70))
    d.rounded_rectangle([60 * k, 60 * k, 360 * k, 170 * k], radius=12 * k, fill=(245, 245, 245))
    d.text((90 * k, 92 * k), "DEVELOPER", font=engine.font("sans_k", int(40 * k)), fill=(20, 34, 58))
    d.text((90 * k, 260 * k), "UP TO", font=engine.font("sans_b", int(64 * k)), fill=(233, 205, 132))
    d.text((90 * k, 330 * k), "20% OFF", font=engine.font("serif", int(170 * k)), fill=(255, 255, 255))
    d.text((90 * k, 560 * k), "Sample project · 1 & 2 bedrooms", font=engine.font("sans", int(44 * k)), fill=(230, 230, 230))
    d.text((90 * k, 625 * k), "Synthetic test art – not a real offer", font=engine.font("sans_i", int(34 * k)),
           fill=(200, 200, 200))
    m = qr_matrix(PERMIT_QR_DATA)
    n = len(m)
    mod = int(220 * k) // n
    qx, qy = int(790 * k), int(650 * k)
    d.rectangle([qx - 14 * k, qy - 14 * k, qx + n * mod + 14 * k, qy + n * mod + 14 * k], fill=(255, 255, 255))
    for r in range(n):
        for c in range(n):
            if m[r][c]:
                d.rectangle([qx + c * mod, qy + r * mod, qx + (c + 1) * mod - 1, qy + (r + 1) * mod - 1], fill=0)
    d.text((qx - 10 * k, qy + n * mod + 20 * k), "Permit (test)", font=engine.font("sans_b", int(22 * k)), fill=(255, 255, 255))
    d.rectangle([0, 960 * k, size, size], fill=(236, 236, 236))                        # salesperson card
    d.text((60 * k, 990 * k), "Agent card area (to be removed by the family)", font=engine.font("sans_b", int(34 * k)),
           fill=(90, 90, 90))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=95)
    return buf.getvalue(), {"x": qx, "y": qy, "k": mod, "n": n, "src_w": size}


def main() -> None:
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    out = Path(sys.argv[1]).resolve()
    args = [a for a in sys.argv[2:] if not a.startswith("--")]
    sweep = "--sweep" in sys.argv
    variants = args[0].split(",") if args else ["38", "40", "phone_first"]
    tmp = _isolate()

    from fastapi.testclient import TestClient
    from PIL import Image, ImageDraw
    from app import config, db
    from app.main import app
    from app.render import engine, palettes

    assert str(config.DATA_DIR).startswith(str(tmp)), "refusing to run outside a temporary data folder"
    assert not config.DEFAULT_SETTINGS.get("whatsapp") and not config.DEFAULT_SETTINGS.get("orn"), \
        "example values must never be company defaults"
    out.mkdir(parents=True, exist_ok=True)
    report: dict = {"data_folder": str(tmp), "variants": {}, "palettes_contrast": {},
                    "qr_decoder": "none installed: QR codes are checked module by module against the expected "
                                  "payload; a manual phone scan is still required before live use"}
    for pid, pal in palettes.PALETTES.items():
        report["palettes_contrast"][pid] = round(palettes.contrast(palettes.hex_rgb(pal["footer"]),
                                                                   palettes.hex_rgb(pal["footer_ink"])), 2)

    def base(layout, text, palette="navy_gold", bg=None, **kw):
        c = {"layout": layout, "palette": palette, "format": "portrait", "brand_level": "light",
             "background": bg or {"kind": "photo", "photo_id": "dubai-marina-night"}, "text": text,
             "logo": {"x": 0.06, "y": 0.03, "w": 0.13}, "show_wordmark": True, "show_footer": True,
             "contact": {}, "qr": {}, "illustrative_tag": True}
        c.update(kw)
        return c

    news = base("insight", {"kicker": "Dubai market news", "headline": "Rents in Dubai Marina rose 6% this year",
                            "body": "What it means for tenants and landlords renewing in 2027.",
                            "source_line": "Source: Example Gulf News, 12 Dec 2026", "cta": "Message us to learn more"})
    dense = base("checklist", {"kicker": "Before you sign", "headline": "Five things to check in a tenancy contract",
                               "points": ["Ejari registration", "Rent and number of cheques", "Security deposit",
                                          "Maintenance terms", "Notice period"],
                               "cta": "Ask us for a checklist"}, palette="ivory_ink",
                 bg={"kind": "generated", "gen": "skyline_dusk", "seed": 7})
    carousel = base("cover", {}, slides=[
        {"layout": "cover", "text": {"kicker": "Swipe", "headline": "Three things to check before buying off-plan"}},
        {"layout": "step", "text": {"headline": "1. The developer's track record",
                                    "body": "Look at finished projects and how close they were to the promised date."}},
        {"layout": "step", "text": {"headline": "2. The payment plan",
                                    "body": "Check when each payment is due and what happens if the project is late."}},
        {"layout": "end", "text": {"headline": "Questions?", "accent": "Message us", "cta": "We reply the same day"}}])

    def approve_and_download(client, kind, title, comp, caption="Our words."):
        p = client.post("/api/posts", json={"kind": kind, "title": title, "composition": comp, "caption": caption}).json()
        cl = client.get(f"/api/posts/{p['id']}/checklist").json()
        r = client.post(f"/api/posts/{p['id']}/approve", json={"checked": [i["id"] for i in cl["items"]], "contacts_token": cl["contacts_token"], "version": client.get(f"/api/posts/{p['id']}").json()["version"]})
        if r.status_code != 200:
            raise SystemExit(f"approval failed for {title}: {r.text}")
        d = client.get(f"/api/posts/{p['id']}/download")
        assert d.status_code == 200, d.text
        if d.headers["content-type"] == "application/zip":
            z = zipfile.ZipFile(io.BytesIO(d.content))
            files = [(n, z.read(n)) for n in sorted(z.namelist())]
        else:
            files = [(d.headers["content-disposition"].split("filename=")[-1].strip('"'), d.content)]
        return p["id"], files, client.get(f"/api/posts/{p['id']}").json(), cl

    def phone(im):
        return im.resize((PHONE_W, round(im.height * PHONE_W / im.width)), Image.LANCZOS)

    def glyphs(info):
        """Height of the actual footer strings (ink, top to bottom) at full size and at 328 px wide."""
        res = {}
        for text, px in info["footer"]["px"].items():
            fname = "sans_b" if info["footer"]["style"] in ("phone_first", "phone_email_row") and text.startswith("+") else "sans"
            bb = engine.font(fname, px).getbbox(text)
            digits = engine.font(fname, px).getbbox("0123456789")
            res[text] = {"px": px, "font": fname, "ink_h": bb[3] - bb[1],
                         "digit_h_at_328": round((digits[3] - digits[1]) * PHONE_W / 1080, 1),
                         "ink_h_at_328": round((bb[3] - bb[1]) * PHONE_W / 1080, 1)}
        return res

    def set_variant(v):
        if v in ("phone_first", "phone_email_row"):
            engine.FOOTER_STYLE, engine.FOOTER_TYPE_PX = v, 40
        else:
            engine.FOOTER_STYLE, engine.FOOTER_TYPE_PX = "uniform", int(v)

    with TestClient(app) as client:
        _put = client.put

        def put_settings(url, json):                      # a saved WhatsApp number is confirmed once, as in Settings
            r = _put(url, json=json)
            if json.get("whatsapp"):
                r = _put(url, json={"whatsapp_confirm": json["whatsapp"]})
            return r
        client.put = put_settings
        dev = {}
        for sz in (1080, 1254):
            data, qr = flyer(sz)
            aid = client.post("/api/developer/upload", files={"file": (f"flyer_{sz}.jpg", data, "image/jpeg")}).json()["asset"]["id"]
            dev[sz] = (aid, qr)
        qbuf = io.BytesIO()
        qm = qr_matrix(PERMIT_QR_DATA)
        qim = Image.new("L", ((len(qm) + 8) * 10,) * 2, 255)
        qd = ImageDraw.Draw(qim)
        for r, row in enumerate(qm):
            for c2, on in enumerate(row):
                if on:
                    qd.rectangle([(c2 + 4) * 10, (r + 4) * 10, (c2 + 5) * 10 - 1, (r + 5) * 10 - 1], fill=0)
        qim.save(qbuf, "PNG")
        permit_asset = client.post("/api/assets", files={"file": ("permit.png", qbuf.getvalue(), "image/png")},
                                   data={"kind": "qr", "permission": "true"}).json()["id"]
        compare_footers, compare_posters = [], []
        for v in variants:
            set_variant(v)
            folder = out / v
            (folder / "full").mkdir(parents=True, exist_ok=True)
            (folder / "phone").mkdir(parents=True, exist_ok=True)
            entry: dict = {"samples": {}}
            samples = []
            jobs = [("news", "create", news, {}), ("news_with_orn", "create", news, {"orn": EXAMPLE_ORN}),
                    ("dense", "create", dense, {}), ("carousel", "create", carousel, {"whatsapp": EXAMPLE_WHATSAPP}),
                    ("carousel_with_orn", "create", carousel, {"orn": EXAMPLE_ORN, "whatsapp": EXAMPLE_WHATSAPP})]
            if sweep:
                jobs.append(("news_full_frame", "create", dict(news, brand_level=None), {}))
                for pal in palettes.PALETTES:
                    jobs.append((f"palette_{pal}", "create", dict(news, palette=pal), {"orn": EXAMPLE_ORN}))
                from tests.helpers import SINGLE_LAYOUTS, comp_for
                for lay in SINGLE_LAYOUTS:
                    extra = {"qr": {"asset_id": permit_asset, "ref": "Permit TEST-0001", "pos": "bottom-right"}} \
                        if lay.startswith("listing") else {}
                    jobs.append((f"layout_{lay}", "create", comp_for(lay, **extra), {"orn": EXAMPLE_ORN, "whatsapp": EXAMPLE_WHATSAPP}))
            for sz in (1080, 1254):
                jobs.append((f"developer_square_{sz}", "developer",
                             {"layout": "developer", "source_asset": dev[sz][0], "format": "portrait", "patches": [],
                              "palette": "navy_gold", "logo_mode": "bar", "padding_style": "blur", "contact": {},
                              "qr": {}}, {}))
            for name, kind, comp, st in jobs:
                client.put("/api/settings", json={"orn": "", "whatsapp": "", "export_format": "png", **st})
                try:
                    pid, files, post, _ = approve_and_download(client, kind, f"{v} {name}", comp)
                except SystemExit as e:
                    if not name.startswith("layout_"):
                        raise
                    entry.setdefault("not_approved", {})[name] = str(e)   # a legitimate hold, recorded
                    # the sample text fills every field; R3A holds text a layout has no room for, so
                    # try once more without exactly those fields (the footer is what is sampled here)
                    _, info = engine.render(comp, db.get_settings())
                    if not info.get("omitted"):
                        continue
                    comp = dict(comp, text={k: t for k, t in comp["text"].items() if k not in info["omitted"]})
                    name = f"{name}_without_{'_'.join(info['omitted'])}"
                    try:
                        pid, files, post, _ = approve_and_download(client, kind, f"{v} {name}", comp)
                    except SystemExit as e2:
                        entry["not_approved"][name] = str(e2)
                        continue
                s = db.get_settings()
                for i, (fname, data) in enumerate(files):
                    im = Image.open(io.BytesIO(data)).convert("RGB")
                    label = name if len(files) == 1 else f"{name}_slide{i + 1}"
                    (folder / "full" / f"{label}.png").write_bytes(data)
                    ph = phone(im)
                    ph.save(folder / "phone" / f"{label}.png")
                    if (not name.endswith("_with_orn") or i == 0) and not name.startswith(("palette_", "layout_")):
                        samples.append((label, ph))
                    info = (engine.render_slide(comp, i, s) if comp.get("slides") else engine.render(comp, s))[1]
                    top = im.height - info["footer"]["h"]
                    overlaps = [k for k, b in info.get("boxes", []) if b[3] > top]
                    qr_checks = []
                    for q in info.get("qr", []):
                        want = qr_matrix(q["data"])
                        qr_checks.append({"kind": q["kind"], "payload": q["data"],
                                          "modules_match": read_modules(im, q["x"], q["y"], q["k"], len(want)) == want})
                    if comp.get("layout") == "developer":
                        fx, fy, fw, fh = info["image_box"]
                        src = dev[int(name.rsplit("_", 1)[1])][1]
                        sc = fw / src["src_w"]
                        want = qr_matrix(PERMIT_QR_DATA)
                        got = read_modules(im, fx + src["x"] * sc, fy + src["y"] * sc, src["k"] * sc, src["n"])
                        qr_checks.append({"kind": "permit QR inside the flyer", "payload": PERMIT_QR_DATA,
                                          "modules_match": got == want, "module_px_after_fit": round(src["k"] * sc, 1)})
                    want_contacts = [s.get("phone"), s.get("email"), s.get("website")]
                    lay = engine.footer_layout(s, im.width)
                    row_w = [round(sum(engine._item_w(it, lay["icons"]) for it in r) +
                                   sum(engine._gap(it) for it in r[1:])) for r in lay["_rows"]]
                    entry["samples"][label] = {
                        "contacts_exact": all(c in info["footer"]["texts"] for c in want_contacts),
                        "row_widths": row_w, "box_kinds": sorted({k for k, _ in info.get("boxes", [])}),
                        "file": f"{v}/full/{label}.png", "size": list(im.size), "footer_h_px": info["footer"]["h"],
                        "footer_rows": info["footer"]["rows"], "footer_texts": info["footer"]["texts"],
                        "footer_fits": info["footer"]["fits"], "glyphs": glyphs(info), "overlaps_footer": overlaps,
                        "qr": qr_checks, "warnings": sorted({w["code"] for w in info["warnings"]}),
                        "caption": post["caption"] if i == 0 else None}
                    if name == "news":
                        compare_footers.append((v, ph.crop((0, ph.height - 90, PHONE_W, ph.height))))
                        compare_posters.append((v, ph))
            # JPEG option through the same path (end slide WhatsApp QR)
            client.put("/api/settings", json={"export_format": "jpg", "orn": "", "whatsapp": EXAMPLE_WHATSAPP})
            _, jfiles, _, _ = approve_and_download(client, "create", f"{v} carousel jpg", carousel)
            last = Image.open(io.BytesIO(jfiles[-1][1])).convert("RGB")
            (folder / "full" / "carousel_end_slide.jpg").write_bytes(jfiles[-1][1])
            q = engine.render_slide(carousel, len(carousel["slides"]) - 1, db.get_settings())[1]["qr"][0]
            want = qr_matrix(q["data"])
            entry["jpeg_end_slide_qr"] = {"payload": q["data"],
                                          "modules_match": read_modules(last, q["x"], q["y"], q["k"], len(want)) == want}
            client.put("/api/settings", json={"export_format": "png", "whatsapp": ""})
            _sheet(samples, f"Footer {v}" + (" px" if v.isdigit() else " (bold 51 px phone, 38 px others)") +
                   f" - shown at phone size {PHONE_W} px wide", engine).save(folder / "contact_sheet.png")
            report["variants"][v] = entry

        _strip(compare_footers, f"Footer of the same news poster at phone size ({PHONE_W} px wide)", engine
               ).save(out / "compare_footer_phone.png")
        _strip(compare_posters, f"Whole news poster at phone size ({PHONE_W} px wide)", engine
               ).save(out / "compare_posters_phone.png")

        # image, checklist and caption agree with the company settings (chosen default design)
        set_variant("40")
        agreement = {}
        old = base("end", {"headline": "Questions?", "accent": "Message us", "cta": "We reply the same day"},
                   contact={"phone": "", "email": "old.agent@example.com", "website": "http://old.example",
                            "whatsapp": OLD_POST_WHATSAPP})
        for label, wa in (("verified_whatsapp_set", EXAMPLE_WHATSAPP), ("whatsapp_saved_not_confirmed", "unconfirmed"),
                          ("whatsapp_unset", "")):
            for fmt in ("png", "jpg"):
                if wa == "unconfirmed":
                    _put("/api/settings", json={"whatsapp": EXAMPLE_WHATSAPP, "export_format": fmt, "orn": ""})
                    _put("/api/settings", json={"whatsapp_confirm": ""})
                else:
                    client.put("/api/settings", json={"whatsapp": wa, "export_format": fmt, "orn": ""})
                pid, files, post, cl = approve_and_download(client, "create", f"agreement {label} {fmt}", old,
                                                            caption="Ask us anything.\n📞 Call Sara for viewings")
                im = Image.open(io.BytesIO(files[0][1])).convert("RGB")
                info = engine.render(old, db.get_settings())[1]
                qrs = []
                for q in info["qr"]:
                    want = qr_matrix(q["data"])
                    qrs.append({"payload": q["data"], "modules_match_in_download":
                                read_modules(im, q["x"], q["y"], q["k"], len(want)) == want})
                agreement[f"{label}_{fmt}"] = {
                    "company_settings": {k: db.get_settings().get(k) for k in ("phone", "email", "website", "whatsapp",
                                                                               "whatsapp_confirmed")},
                    "old_per_post_values": old["contact"],
                    "footer_texts": info["footer"]["texts"],
                    "checklist_contacts_item": next(i["text"] for i in cl["items"] if i["id"] == "contacts"),
                    "whatsapp_qr": qrs, "final_caption": post["caption"],
                    "old_values_anywhere": any(x in json.dumps([info["footer"]["texts"], post["caption"], qrs,
                                                                [i["text"] for i in cl["items"]]])
                                               for x in ("old.agent@example.com", "old.example", "447700900123"))}
        client.put("/api/settings", json={"whatsapp": "", "export_format": "png"})
        (out / "agreement.json").write_text(json.dumps(agreement, indent=1, ensure_ascii=False))
        report["agreement"] = {k: {"old_values_anywhere": a["old_values_anywhere"],
                                   "qr_payloads": [q["payload"] for q in a["whatsapp_qr"]],
                                   "qr_match": [q["modules_match_in_download"] for q in a["whatsapp_qr"]],
                                   "caption_has_wa_link": "wa.me/" in a["final_caption"],
                                   "caption_mentions_whatsapp": "WhatsApp" in a["final_caption"]} for k, a in agreement.items()}

    (out / "report.json").write_text(json.dumps(report, indent=1, default=str, ensure_ascii=False))
    _markdown(out, report)
    client.put = _put
    print(f"Samples written to {out}")


def _sheet(samples, title, engine):
    from PIL import Image, ImageDraw
    cols = 5
    rows = (len(samples) + cols - 1) // cols
    cell_h = max(p.height for _, p in samples) + 34
    sheet = Image.new("RGB", (cols * (PHONE_W + 16) + 16, rows * cell_h + 60), (238, 238, 238))
    dd = ImageDraw.Draw(sheet)
    dd.text((16, 16), title, font=engine.font("sans_b", 22), fill=(30, 30, 30))
    for k, (label, p) in enumerate(samples):
        x, y = 16 + (k % cols) * (PHONE_W + 16), 60 + (k // cols) * cell_h
        sheet.paste(p, (x, y))
        dd.text((x, y + p.height + 6), label, font=engine.font("sans", 18), fill=(30, 30, 30))
    return sheet


def _strip(items, title, engine, gap=16):
    from PIL import Image, ImageDraw
    w = sum(i.width for _, i in items) + gap * (len(items) + 1)
    h = max(i.height for _, i in items) + 80
    sheet = Image.new("RGB", (w, h), (238, 238, 238))
    dd = ImageDraw.Draw(sheet)
    dd.text((gap, 12), title, font=engine.font("sans_b", 20), fill=(30, 30, 30))
    x = gap
    for v, im in items:
        sheet.paste(im, (x, 44))
        dd.text((x, 50 + im.height), v + (" px" if v.isdigit() else ""), font=engine.font("sans_b", 18), fill=(30, 30, 30))
        x += im.width + gap
    return sheet


def _markdown(out: Path, report: dict) -> None:
    lines = ["# Footer samples", "", f"Temporary data folder: `{report['data_folder']}`", "",
             f"QR check: {report['qr_decoder']}.", "",
             "| Variant | Sample | Footer h | Rows | Phone digits at 328 px | Email ink at 328 px | Fits | Contacts exact | Overlaps | QR | Warnings |",
             "|---|---|---|---|---|---|---|---|---|---|---|"]
    for v, e in report["variants"].items():
        for label, sm in e["samples"].items():
            g = sm["glyphs"]
            ph = next((x for t, x in g.items() if t.startswith("+")), {})
            em = next((x for t, x in g.items() if "@" in t), {})
            qr = ", ".join(f"{q['kind']}: {'match' if q['modules_match'] else 'MISMATCH'}" for q in sm["qr"]) or "–"
            lines.append(f"| {v} | {label} | {sm['footer_h_px']} | {len(sm['footer_rows'])} | "
                         f"{ph.get('digit_h_at_328')} px ({ph.get('px')} px {ph.get('font')}) | {em.get('ink_h_at_328')} px | "
                         f"{'yes' if sm['footer_fits'] else 'NO'} | {'yes' if sm.get('contacts_exact', True) else 'NO'} | "
                         f"{', '.join(sm['overlaps_footer']) or 'none'} | {qr} | "
                         f"{', '.join(sm['warnings']) or 'none'} |")
        j = e["jpeg_end_slide_qr"]
        lines.append(f"| {v} | JPEG end slide | | | | | | | | {j['payload']}: {'match' if j['modules_match'] else 'MISMATCH'} | |")
    lines += ["", "## Image, checklist and caption against company settings", "",
              "| Case | Old per-post values anywhere | WhatsApp QR payloads | QR matches download | Caption has wa.me link | Caption says WhatsApp |",
              "|---|---|---|---|---|---|"]
    for k, a in report["agreement"].items():
        lines.append(f"| {k} | {a['old_values_anywhere']} | {', '.join(a['qr_payloads']) or 'none'} | "
                     f"{a['qr_match'] or '–'} | {a['caption_has_wa_link']} | {a.get('caption_mentions_whatsapp')} |")
    lines += ["", "Footer/text contrast per palette: " +
              ", ".join(f"{k} {v}:1" for k, v in report["palettes_contrast"].items())]
    (out / "report.md").write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
