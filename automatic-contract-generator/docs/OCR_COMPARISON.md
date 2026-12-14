# Tesseract vs PaddleOCR: comparison on made-up documents

Measured on 14 December 2026. **Tesseract is still the default.** The choice of default engine is
the owner's, made after testing on the Dell. Every result here comes from **made-up documents** that
`backend/bench/ocr_compare.py` generates. No real IDs, passports or contracts are in this file.

## Where this was run, and what it can't tell you

* **Machine:** Apple M1 MacBook, 8 GB memory. It was **loaded** throughout: Chrome and other apps were
  open, swap use was 4.1–5.6 GB, and free memory was about 0.5–1.2 GB at the start of each run.
  PaddleOCR timings swung a lot between runs on this Mac (a 300-dpi form scan took 30 s in one run and
  19 s in the next). **Don't use these timings to predict the Dell.** The Dell benchmark
  (`scripts\ocr-benchmark.ps1`) measures that.
* **Not tested:** the real Dell, Windows (the Windows CI job hasn't run yet because nothing is
  pushed), a real iPhone, and real phone photos of real documents.
* **Synthetic documents and damage:**
  * The "scans" and "photos" are made by code: tilt, shadow, blur and JPEG damage.
  * Real photos have glare, holograms, curved cards and worse lighting.
  * The made-up cards use ordinary fonts. The machine-readable lines on the ID back and the passport
    are printed in **Courier, not OCR-B**, so those rows are only indicative.

## Pipelines

| | What happens | Engine |
|---|---|---|
| A | the file as uploaded (how photos were read before the photo editor) | Tesseract |
| B0 | photo editor: suggested edges and straightening, **enhancement off** | Tesseract |
| B | photo editor with **Gentle** enhancement | Tesseract |
| C0 | the same image as B0 | PaddleOCR (PP-OCRv6 Medium; PP-OCRv5 Arabic for "Arabic and English") |
| C | the same image as B | PaddleOCR |
| S | as C with PP-OCRv6 **Small**, English only: a lighter reference, not a candidate | PaddleOCR |

PDFs don't go through the photo editor, so for PDFs B0 = B = A and C0 = C.

## Results after the fixes (final code)

46 documents: 22 scans, 22 photos and 2 PDFs (the PDF rows count 44 fields across those two forms).
"right" means the exact value landed in the right field.

| Kind | Pipeline | right | wrong | missed | invented | s per page, median (loaded M1) |
|---|---|---|---|---|---|---|
| PDF | A / B0 / B | 44/44 | 0 | 0 | 0 | 2.3 |
| PDF | C0 / C | 44/44 | 0 | 0 | 0 | 8.5 |
| **scan** | A | 71/82 | 7 | 4 | 0 | 3.2 |
| scan | B0 (enhance off) | 71/82 | 7 | 4 | 0 | 3.3 |
| scan | B (Gentle) | 71/82 | 7 | 4 | 0 | 3.3 |
| scan | C0 (enhance off) | 76/82 | 4 | 2 | 0 | 8.5 |
| scan | C (Gentle) | 76/82 | 4 | 2 | 0 | 8.2 |
| **photo** | A | 67/82 | 6 | 9 | 0 | 2.8 |
| photo | B0 (enhance off) | 73/82 | 5 | 4 | 0 | 2.5 |
| photo | B (Gentle) | 72/82 | 5 | 5 | 0 | 2.5 |
| photo | C0 (enhance off) | 78/82 | 3 | 1 | 0 | 7.8 |
| photo | C (Gentle) | 77/82 | 4 | 1 | 0 | 7.8 |

S (Small, English only) got 38/48 on scans and 42/48 on photos. On the form scan it was worse than
Medium (15/22 against 19/22).

### What the main differences are

* **PaddleOCR's extra right answers** are mostly names on ID backs and passports, and their
  machine-readable lines (Courier, see above).
* **Tesseract does better on some form boxes,** for example area, plot and DEWA numbers on the form
  scan and photo. Each engine misses different fields.
* **The photo editor (B0/B vs A)** helped Tesseract on photos: 67 → 72–73 right, and 9 → 4–5 missed.
  On scans it changed nothing.
* **Gentle vs off:**
  * On scans it changed nothing. Evenly lit images are now left exactly as they are.
  * On photos it cost one field for each engine (73 → 72, 78 → 77, on the form photo).
  * On these made-up photos, **Gentle didn't help, and turning it off was no worse.** This doesn't
    show that enhancement is safe or useful on real photos. Test both settings on real phone photos
    (the editor has an Off / Gentle switch and an Original / Enhanced compare).
* **Wrong values:** both engines produce some wrong values, mostly a misread letter or digit, on scans
  and photos. Every suggestion read from a scan or photo carries "check it against the document",
  and nothing is put into the contract without being confirmed.

### Peak memory and disk

| | Tesseract | PaddleOCR Medium |
|---|---|---|
| Peak memory while reading | 140–330 MB | 1.3–2.3 GB (Arabic+English highest) |
| First read after start (loading models) | none | 4.0–4.9 s |
| Install | about 15 MB of language files | about 560 MB environment + about 240 MB models (a clean setup measured 611 MB + 239 MB) |

PaddleOCR frees its memory after 10 minutes idle. Before loading, it checks free memory and falls
back to Tesseract, with a one-line reason, if there isn't enough.

### Arabic text (reference only, never put into fields)

| Pipeline | Lines read exactly | Character accuracy |
|---|---|---|
| B (Tesseract) | 25/80 | 74.8% |
| C (PaddleOCR) | 14/80 | 84.7% |

PaddleOCR gets more characters right but fewer whole lines.

## Before and after the reader fixes

Two benchmark runs, on the same documents:

* **"Before":** commit 11d2e3c, the earlier watermark fix in place.
* **"After":** commit 138de07.

| Change between runs | Effect on the made-up documents |
|---|---|
| Names containing label words (e.g. "… Tenant") are no longer cut | ID front, scan and photo: 11/12 → 12/12 for every pipeline (the name with "Tenant" in it) |
| Faint text: the blanket "drop light grey" rule is replaced by a per-box ink comparison and review flags | Digital form with PaddleOCR stays 22/22 (the watermark is still left out). No other row changed because of it. |
| Benchmark split into enhancement off/on, and into scan/photo/PDF | New B0/C0 columns; totals by kind |

An even earlier run, before both the Gentle and watermark fixes, had the PaddleOCR digital form at
21/22 (watermark appended to the tenant name) and the Tesseract form scan with Gentle at 15/22.

## Faint text and watermarks: what the reader does now

* It measures how dark each word's ink is.
* **A pale word next to clearly darker words in the same box** is treated as background print, such
  as a "LEASE MANAGEMENT SOLUTIONS" watermark, and left out.
* **A value that is faint all over** is kept whole. It's shown with "Printed faintly: check every
  character" and lower confidence.
* **When the engine joins dark and pale print into one word** ("TenantsonLEASE"), the value is shown
  as read, with a note that background print may be included. It's never cut, because where the value
  ends would be a guess.
* **Limitation:** a faint value printed on a watermark of the same grey can't be separated. It's
  shown, flagged, with both texts in it.

## How to repeat this

```bash
cd backend
python bench/ocr_compare.py            # Tesseract only, unless PaddleOCR is set up
```

On the Dell: `powershell -ExecutionPolicy Bypass -File scripts\ocr-benchmark.ps1`. The report contains
made-up data only and is safe to send.
