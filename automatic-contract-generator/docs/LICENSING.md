# Licences and costs

Checked on 14 December 2026, from each project's own licence files and pricing pages. This is a summary
for planning, **not legal advice**. Prices and terms change: check them again before relying on them.

## What the app uses

| Component | Licence | Cost | Notes |
|---|---|---|---|
| FastAPI, SQLAlchemy, Alembic, uvicorn, Pillow, pytesseract | MIT / BSD-style | free | |
| Tesseract OCR + language data (eng, osd, ara from tessdata_fast 4.1.0) | Apache-2.0 | free | |
| OpenCV (`opencv-python-headless`, photo editor) | Apache-2.0 | free | |
| `cryptography` (encrypted backups) | Apache-2.0 or BSD | free | |
| PostgreSQL (optional) | PostgreSQL licence | free | |
| Caddy (local HTTPS) | Apache-2.0 | free | |
| **Optional:** PaddleOCR 3.8.0, PaddleX 3.8.0, ONNX Runtime 1.32.0 | Apache-2.0 (ONNX Runtime: MIT) | free | commercial use allowed |
| **Optional:** PP-OCRv6 / PP-OCRv5 model files | Apache-2.0 | free | downloaded once at setup |
| **PyMuPDF** (reading and writing PDFs) | **GNU AGPL-3.0, or a commercial licence from Artifex** | free under AGPL | see below |
| Docker Desktop (not needed on Windows) | free only for organisations with fewer than 250 staff **and** under US$10M revenue | free or paid | the Windows setup doesn't use Docker |

HEIC/HEIF photos (iPhone) are decoded locally with `pi-heif` 1.4.0: a decode-only build. The wrapper is
BSD-3-Clause; its bundled libheif and libde265 are LGPL-3.0 shared libraries, used unmodified and
dynamically loaded. It contains no encoder and no GPL code (unlike `pillow-heif`, which bundles x265,
GPL-2.0, and is not used). HEVC (the compression inside HEIC) is covered by patents; whether decoding
needs a patent licence in a given country is a legal question this summary doesn't answer. AVIF and
WebP are decoded by Pillow itself.

No outside OCR, AI or cloud service is used to read documents.

## PyMuPDF and the AGPL: facts and open questions

**Facts:**

* PyMuPDF is available under the GNU Affero General Public License v3, or a paid commercial licence from
  Artifex.
* AGPL section 13 says that if you **modify** the program, and users interact with the modified version
  **remotely through a computer network**, you must offer those users the corresponding source code of
  your version.
* Hosting the app on the Dell and using it from an iPhone is use over a network.
* The AGPL's other conditions (sections 4–6) apply when the program is **conveyed**, meaning copies are
  given to other people.

**Open questions for a licensing adviser.** This document doesn't answer them, and doesn't claim the
current setup is or isn't compliant:

1. Does this app, which imports PyMuPDF without changing PyMuPDF's own code, count as a "modified version"
   of PyMuPDF, or a work based on it, for section 13?
2. Who are the remote "users" when the only people using the app are one company's own staff?
3. If a source offer is needed, what form is enough, given that Golden Era already holds the full source
   code?
4. Does Aman handing the app to Golden Era (a different person or company) count as "conveying" it? If
   so, what has to come with it?
5. Would any future plan to offer the app to other companies change the answers?

**Options, if the answers call for it:**

* buy an Artifex commercial licence (the price comes on request);
* replace PyMuPDF with permissively licensed libraries, such as pypdf (BSD) for form filling and
  pypdfium2 (Apache-2.0/BSD) for rendering and text positions. This would be a separate, measured
  project, because PDF output and reading accuracy would have to be re-checked.

## Phone access options

The app is never published on the internet. Options for reaching it from the iPhone:

| Option | Cost | Works where | Who can see traffic | Notes |
|---|---|---|---|---|
| **A. Same Wi-Fi, local HTTPS (Caddy)** | free | only on the office Wi-Fi | nobody outside | Recommended start. One-time certificate install on the iPhone ([WINDOWS.md](WINDOWS.md)) |
| B. Tailscale Standard (paid) | about US$6–8 per user per month; Tailscale's own pages differ, so check its pricing page | anywhere | encrypted from the phone to the host | easiest remote option |
| C. Tailscale Personal (free) | free | anywhere | as B | **terms limit it to non-commercial use**, so it isn't suitable for Golden Era |
| D. NetBird cloud, free tier | free | anywhere | as B | whether commercial use is allowed on the free tier isn't clearly stated; ask NetBird first |
| E. ZeroTier free | free | anywhere | as B | free plan is **non-commercial**, so it isn't suitable |
| F. Self-hosted WireGuard | free | anywhere | as B | needs a public IP address and a router port forward; UAE lines often don't give a public IP |
| G. Cloudflare Tunnel + Access | free tier | anywhere | **Cloudflare decrypts the traffic** | not recommended: an outside company would see documents |

In every case the host laptop must be on, awake and running the app.

The README's earlier statement that Tailscale is "free on the personal plan" was wrong for business
use and has been corrected.
