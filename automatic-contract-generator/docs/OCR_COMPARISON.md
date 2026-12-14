# Tesseract vs PaddleOCR: comparison on made-up documents

Measured on 14 December 2026, on commit 227866a. **Tesseract is still the default.** The owner
chooses the default engine after testing on the Dell. Every result here comes from **made-up
documents** that `backend/bench/ocr_compare.py` generates. Results on real documents are kept out of
the repository.

## Where this was run, and what it can't tell you

* **Machine:** Apple M1 MacBook with 8 GB memory. It was **loaded**:
  * Chrome and other apps were open;
  * swap use was 3.5–5.6 GB;
  * free memory was often under 100 MB during the run.
* **Timings:** PaddleOCR timings swung by up to 2× between runs. **Don't use these timings to predict
  the Dell.** The Dell benchmark measures that (see "Testing on the Dell" below).
* **Not tested:** the real Dell, Windows (the Windows CI job hasn't run, because nothing is pushed), a
  real iPhone, and real phone photos of real documents.
* **Synthetic damage:** the "scans" and "photos" are made by code (tilt, shadow, blur, JPEG). Real
  photos have glare, holograms, curved cards and worse light.
* **Machine-readable lines:** the made-up cards print them in **Courier, not OCR-B**, so the ID-back and
  passport rows are only indicative.

## Pipelines

| | What happens | Engine |
|---|---|---|
| A | the file as uploaded (no photo editor) | Tesseract |
| B0 | photo editor (suggested edges, straightening), **enhancement off** | Tesseract |
| B | photo editor with **Gentle** enhancement | Tesseract |
| C0 | the same image as B0 | PaddleOCR (PP-OCRv6 Medium; PP-OCRv5 Arabic for "Arabic and English") |
| C | the same image as B | PaddleOCR |
| S | as C with PP-OCRv6 **Small**, English only: a lighter reference, not a candidate | PaddleOCR |

PDFs don't go through the photo editor, so for PDFs B0 = B = A and C0 = C.

## Results by kind (final code)

The corpus is 46 documents: 22 scans, 22 photos and 2 PDFs (the PDF rows count 44 fields across the
two forms). "right" means the exact value landed in the right field. No pipeline invented a value for
a field the document doesn't have.

| Kind | Pipeline | right | wrong | missed | s per page, median (loaded M1) |
|---|---|---|---|---|---|
| PDF | Tesseract (A/B0/B) | 44/44 | 0 | 0 | 2.3 |
| PDF | PaddleOCR (C0/C) | 44/44 | 0 | 0 | 8–12 |
| **scan** | A | 71/82 | 7 | 4 | 3.2 |
| scan | B0 (enhance off) | 71/82 | 7 | 4 | 3.2 |
| scan | B (Gentle) | 71/82 | 7 | 4 | 3.2 |
| scan | C0 (enhance off) | 76/82 | 2 | 4 | 9.4 |
| scan | C (Gentle) | 76/82 | 2 | 4 | 9.0 |
| **photo** | A | 68/82 | 6 | 8 | 2.7 |
| photo | B0 (enhance off) | 73/82 | 5 | 4 | 2.5 |
| photo | B (Gentle) | 72/82 | 5 | 5 | 2.5 |
| photo | C0 (enhance off) | 78/82 | 1 | 3 | 9.7 |
| photo | C (Gentle) | 77/82 | 2 | 3 | 7.9 |

S (Small, English only) got 38/48 on scans and 42/48 on photos. On the form scan it was worse than
Medium.

## Results by document type and language (final code)

Each cell is right / wrong / missed, scans and photos together. The editor rows use the photo editor
with enhancement off (B0 and C0); B and C were the same or one field worse.

| Language | Document | Tesseract, no editor (A) | Tesseract + editor (B0) | PaddleOCR + editor (C0) |
|---|---|---|---|---|
| English | Emirates ID front (12) | 22/24 · 0 · 2 | 24/24 · 0 · 0 | 24/24 · 0 · 0 |
| English | Emirates ID back (6) | 6/12 · 0 · 6 | 6/12 · 0 · 6 | 11/12 · 0 · 1 |
| English | Passport (8) | 9/16 · 5 · 2 | 10/16 · 6 · 0 | 14/16 · 2 · 0 |
| English | Tenancy form, digital + mixed PDF | 44/44 | 44/44 | 44/44 |
| English | Tenancy form, page-1 scan + photo | 36/44 · 7 · 1 | 37/44 · 6 · 1 | 37/44 · 1 · 6 |
| Arabic+English | ID front (8) | 16/16 | 16/16 | 16/16 |
| Arabic+English | Title deed | 20/20 | 20/20 | 20/20 |
| Arabic+English | Ejari | 30/32 · 1 · 1 | 31/32 · 0 · 1 | 32/32 |

**Peak memory:** Tesseract 150–330 MB. PaddleOCR 1.3–1.9 GB for English and 1.4–2.0 GB for Arabic and
English.

**Arabic text** is kept for reference only and never put into fields:

| Pipeline | Lines read exactly | Character accuracy |
|---|---|---|
| B (Tesseract) | 25/80 | 74.8% |
| C (PaddleOCR) | 14/80 | 84.7% |

PaddleOCR gets more characters right but fewer whole lines.

### What the differences are

* **PaddleOCR's extra right answers** are names on ID backs and passports, and their machine-readable
  lines (in Courier, see above).
* **Wrong vs missed on the form scan and photo:** PaddleOCR gives far fewer wrong values there (1 vs
  6), but misses more (6 vs 1).
* **The photo editor** helps Tesseract on photos (68 → 73 right). It changes nothing on scans.
* **Gentle enhancement** made no difference on these made-up scans and cost a field on the photos.
  It is **not shown to be safe or useful.** On the owner's own real documents (reported separately as
  counts) it made Tesseract worse. **It is therefore off by default** in the photo editor and on the
  server; it can still be ticked for a badly lit photo.
* **Speed:** first use loads the models in about 4–5.5 s. After that, PaddleOCR took roughly 3× as long
  per page as Tesseract on this Mac.
* **Disk:** about 560 MB for the PaddleOCR environment plus about 240 MB of models (a clean setup
  measured 611 MB + 239 MB). Tesseract's language files are about 15 MB.

## History of the runs (same 46 documents)

| Run (commit) | What changed before it | Effect |
|---|---|---|
| 1 (d428ac5) | — | baseline. PaddleOCR appended the watermark to a name on the digital form (21/22); Tesseract with Gentle on the form scan got 15/22 |
| 2 (11d2e3c) | Gentle leaves evenly lit images alone; watermark handling | digital form 22/22 with both engines; form scan with Gentle back to 18/22 |
| 3 (138de07) | names containing label words no longer cut; per-box ink check instead of "drop light grey"; enhancement on/off and scan/photo split | ID front 11/12 → 12/12 (a name ending in "Tenant") |
| 4 (8e5dbf8) | labels paired with values by position on certificates and deeds | same right counts; fewer wrong numbers (a number field needs a digit) |
| 5 (81cfd8a) | tilted lines followed word by word | Ejari photo without the editor: 13 → 14/16 |
| 6 (227866a, final) | Arabic-script OCR junk kept out of values, possibly incomplete values flagged | no change on the made-up documents (the change was for a real deed scan) |

## How the reader handles uncertain values

* **Faint values:** a value that is faint all over is kept whole and flagged "printed faintly".
* **Watermarks:** a pale word next to clearly darker words in the same box is treated as background
  print and left out.
* **Joined words:** when the engine joins dark and pale print into one word, the value is shown as
  read and flagged, never cut.
* **Long names:** a name written over two lines is taken whole and flagged "written over 2 lines".
* **Left-out marks:** unclear marks left out next to a value flag it "check it's complete".
* **Scans and photos:** every value read from a scan or photo is shown as needing a check. Nothing goes
  into the contract until it's confirmed.

## Testing on the Dell

Everything below uses made-up documents only.

1. **Set up.** Follow [WINDOWS.md](WINDOWS.md) (setup with `-WithPaddle`), then run
   `python -m app.cli check-ocr --test` in `backend`. It should say both engines are ready.
2. **Close other programs,** plug in the charger, and run in PowerShell, in the app folder:

   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\ocr-benchmark.ps1
   ```

   It takes roughly 15–60 minutes. The `-Quick` switch runs one document of each kind instead.
3. **Note** the Dell's processor, memory (RAM) and Windows version, from Settings → System → About.
4. **Send back** two files from `data\bench\`: `report-….txt` and the `ocr-compare-….json` next to it.
   They contain only the made-up documents' results and the computer's specs, with no file paths, user
   names or document text.
5. **Optional, by hand, in the app:** test with your own documents but **send only counts**:
   * the document type;
   * whether it was a scan or a photo;
   * the engine (Settings → Advanced);
   * Enhance Off or Gentle;
   * how many fields were right, wrong or empty;
   * seconds per page.

   **Never send the documents, screenshots or values.**
