# Golden Era Properties: tenancy contract generator

A private web app that fills the standard three-page Dubai tenancy contract form and prepares an
English addendum. It works in Edge/Chrome on the Windows laptop and Safari on the iPhone, with
one private account that both devices share.

* **Two ways in:** type the details, or upload or photograph documents (Emirates ID, passport, title deed,
  Ejari certificate, earlier contract, trade licence). Text is read on this server only. Every value
  found is a *suggestion* the user must accept and confirm; nothing fills in by itself.
* **Reusable people and properties**, saved to the account. Drafts keep their own copy, so editing a
  saved profile never changes an existing draft. Nothing is pre-filled: Yash adds his own details.
* **Addendum clause library** built from the sanitized sample wording in
  `Golden_Era_Tenancy_V2/CLAUSE_REFERENCE.md`. Every amount, date, notice period and provider is a
  blank to fill in per deal; nothing is defaulted.
* **One sign-off before export.** The whole contract is reviewed on one page and confirmed once. The
  server binds that sign-off to the exact saved version; any later change is listed and needs one more
  confirmation (tracked on the server, not the browser).
* **Outputs:** a print PDF (the original form untouched, values drawn on top, addendum pages after it),
  an *editable* PDF (fillable fields for every form value and every clause and inventory cell), and an
  editable Word addendum. Also browser printing, and Share/Email through the iPhone share sheet.

> **Important.** Every output is an unsigned draft for the parties to check and sign. Generating
> it does **not** register anything with Ejari or the Dubai Land Department. The addendum wording
> comes from earlier samples and is **not** approved legal text. Check the current official template and
> have a qualified Dubai professional review the wording before real use. Only tenancy contracts are
> supported; sale contracts are not available in this version.

The everyday how-to for the person using it is in [docs/USER_GUIDE.md](docs/USER_GUIDE.md).

---

## 1. What's in the folder

| Path | What it is |
|---|---|
| `backend/` | Python FastAPI server: accounts, data API, PDF engine, OCR pipeline, tests |
| `backend/app/pdf/template/dubai_tenancy_v1.pdf` | The supplied blank form (verified by SHA-256 on every use) |
| `backend/app/pdf/template_map.py` | Versioned coordinate map, measured from the form's own vector lines |
| `backend/app/clauses.py` | Draft clause library (editable starting wording) |
| `backend/migrations/` | Database migrations (Alembic) |
| `frontend/` | React + TypeScript web interface |
| `Dockerfile`, `docker-compose.yml`, `deploy/Caddyfile` | Container stack and HTTPS proxy |
| `scripts/` | `dev.sh` (local run), `backup.sh`, `restore.sh` |
| `.env.example` | Settings template (no secrets) |
| `Golden_Era_Tenancy_V2/` | The original brief, clause notes and blank form |

## 2. Architecture

```
iPhone Safari / Windows Edge ──HTTPS──▶ Caddy or Tailscale Serve ──▶ FastAPI (uvicorn)
                                                                   ├─ PostgreSQL (accounts, profiles, drafts)
                                                                   ├─ OCR worker process ──▶ Tesseract (local)
                                                                   └─ PyMuPDF (fill, widgets, render) + python-docx
```

* **Web UI:** React 19 + TypeScript (Vite), built to static files the API server serves. Mobile-first,
  16 px inputs (no iOS zoom), 44 px touch targets, bottom navigation on phones.
* **API:** FastAPI on Python 3.12. SQLAlchemy 2 with Alembic migrations. PostgreSQL in Docker and
  production; SQLite for quick local runs and the test suite.
* **PDF:** PyMuPDF. The supplied PDF has zero form widgets, so field positions were measured from its
  dashed value lines and usage circles and stored as a versioned map tied to the file's SHA-256
  (`470d3986…`, 3 pages, 596×842 pt, rotation 0). A different file is refused until it is re-measured.
  Values are drawn as vector text in embedded Noto Sans; the original pages, including all Arabic text,
  are never rasterised or altered. ReportLab, mentioned in the brief, turned out not to be needed.
* **OCR:** Tesseract 5 (English + orientation detection) via a separate worker process with CPU/time
  limits. Digital PDFs use their embedded text; scanned pages are rendered at 300 dpi and OCR'd.
* **Draft data model:** each draft is a versioned JSON document (`schema_version`) with a
  `revision` number for safe editing from two devices, timestamps, and copies (snapshots) of any profile
  data used.

## 3. Run it on this computer (development)

Needs Python 3.12, Node 20+, and Tesseract (`brew install tesseract` on macOS,
`sudo apt install tesseract-ocr` on Linux, or the UB Mannheim installer on Windows).

```bash
scripts/dev.sh
```

Then open <http://localhost:8000>. The first visit asks you to create the single account. Data is stored
in `data/app.db` (SQLite). This mode is **for this computer only**: the iPhone can't use it, because
mobile camera access and secure cookies need HTTPS (see section 5).

To work on the interface with live reload, run the API (`cd backend && ../.venv/bin/uvicorn app.main:app --port 8000`)
and, in another terminal, `cd frontend && npm run dev` (port 5173, which forwards `/api` to 8000).

### The test copy (for trying every change)

```bash
scripts/test-copy.sh
```

This starts a separate **test copy** at <http://localhost:8010> with its own data folder
(`data/test-copy`, never committed), a red "TEST COPY" banner, a test admin account and made-up sample
data: four people, two properties, and three contracts (just started, ready to review, already created).

* **Test admin:** `admin@example.test`, password `test`. Made up, and only on this computer.
* **Start fresh:** `scripts/test-copy.sh reset` wipes the test copy and reseeds it.
* **Admin tools:** in the test copy you're the owner of everything. Server-side admin jobs use the same
  commands as on the real server (section 8): `reset-password`, `new-recovery-code`, `disable-mfa`.
* **Safety:** the seed command (`python -m app.cli seed-test-copy`) only runs with `TEST_COPY=true` and
  refuses any database holding a real account. `APP_ENV=production` with `TEST_COPY` on fails the
  production checks.

The usual workflow for a change: make the change → `scripts/test-copy.sh` and try it → open a pull request
(the tests below run automatically) → merge → back up the real app → deploy.

### With Docker (PostgreSQL, like production)

```bash
cp .env.example .env
```

Then edit `.env`. For local testing set `APP_ENV=development`, `PUBLIC_URL=http://localhost:8000` and a
`POSTGRES_PASSWORD`. Then:

```bash
docker compose up -d --build
```

The app is at <http://localhost:8000> (bound to 127.0.0.1 only). The database has no published port and
is reachable only from the app container.

## 4. Tests

```bash
cd backend && ../.venv/bin/python -m pytest -q
```

```bash
cd frontend && npm test
```

To run the same suite against a throwaway PostgreSQL database (wiped before every test), set
`TEST_DATABASE_URL=postgresql+psycopg://user@host:port/dbname`. Both SQLite and PostgreSQL 16 pass.

**Automatic tests on GitHub:** `.github/workflows/contract-generator.yml` (at the repository root) runs on
every pull request and push to `main` that touches this folder. It runs the backend suite on SQLite and
on PostgreSQL 16 (with Tesseract installed, so the OCR tests run), checks the blank form template, and
runs the frontend tests, type check and build.

The backend suite (49 tests) covers the acceptance list in the brief, all with synthetic data:

| Area | Tests |
|---|---|
| Accounts and profiles | no pre-filled data; any person into owner, lessor or tenant; overwrite prompt and undo; snapshot isolation; company-only fields |
| Two devices and isolation | second session sees the same data; stale revisions rejected; anonymous → 401; other account → 404 |
| Drafts | save (confirmed by the server), reopen, renew (copy needs its own sign-off), delete, backup export and restore |
| OCR | digital PDF and rotated photo through real Tesseract; role isolation; conflicts never overwrite; low-confidence flags; unsupported, oversized, broken and over-long files rejected; temp files deleted |
| PDF | every field lands inside its measured box; all original English and Arabic text unchanged; signature areas blank; each usage option; long values give an actionable error; fonts embedded |
| Editable PDF | values in `/AcroForm/Fields`, an `/AP` appearance on every widget, `NeedAppearances` false, no duplicate names; edited with a second library (pypdf) and with PyMuPDF, saved, reopened |
| Addendum | furnished and unfurnished, inventory, no invented providers, maintenance threshold and renewal fee variables, risky sample wording absent, 34-clause pagination with signatures on every page |
| Payment and export | cheque count text; rent, value and deposit independent; no schedule or commission unless chosen; incomplete DRAFT only on request and watermarked; Word addendum is editable; filenames have no IDs |
| Security | CSRF token, cross-site and form posts refused, cookie flags, lockout, MFA, password reset, production config checks, headers |

## 5. Using it from the iPhone: HTTPS deployment

The iPhone needs an **HTTPS** address that it can reach. Pick one option.

**Hosting on a Windows laptop without Docker** (the current plan): see [docs/WINDOWS.md](docs/WINDOWS.md).
It uses same-Wi-Fi HTTPS with Caddy; no outside service is involved. Costs and licence terms of every
option are in [docs/LICENSING.md](docs/LICENSING.md).

### Option A (free, private): Tailscale Serve

Good if one computer that stays on can run the app. It fits with the Tailscale setup already used for
the poster app's phone away mode.

1. Install Docker Desktop and Tailscale on the computer that will host the app. Install the Tailscale app
   on the iPhone and sign in to the same tailnet.
2. In the Tailscale admin console, enable **HTTPS certificates** (DNS → HTTPS Certificates).
3. In `.env`, set `APP_ENV=production`, `PUBLIC_URL=https://<machine-name>.<tailnet-name>.ts.net`,
   `TRUST_PROXY=true`, `ALLOW_REGISTRATION=false`, and a strong `POSTGRES_PASSWORD`. Then start the app:

   ```bash
   docker compose up -d --build
   ```

4. Publish it privately with HTTPS (Tailscale Serve: the tailnet only, not the internet):

   ```bash
   tailscale serve --bg 8000
   ```

5. Open the `https://…ts.net` address on the laptop and the iPhone (with Tailscale on).

Cost: Tailscale's free Personal plan is for **non-commercial use only**, so for Golden Era use a paid
plan (about US$6–8 per user a month; check Tailscale's pricing page) or another option in
[docs/LICENSING.md](docs/LICENSING.md#phone-access-options). Limitation: if the host computer is off or asleep, the app is
unavailable from both devices.

### Option B (always on): a small cloud server and a domain

1. Rent a small Linux server (1–2 GB RAM is enough; typically about US$5–7 a month at providers like
   Hetzner, DigitalOcean or Linode; check current prices) and a domain or subdomain (about US$10–15 a year).
   Choose a provider and region you're comfortable holding tenant data in, and turn on the provider's
   disk encryption and snapshot backups if offered.
2. Point a DNS `A` record (e.g. `contracts.yourdomain.com`) at the server's IP address.
3. On the server: install Docker, copy this folder, `cp .env.example .env`, and set `APP_ENV=production`,
   `PUBLIC_URL=https://contracts.yourdomain.com`, `DOMAIN=contracts.yourdomain.com`, `TRUST_PROXY=true`
   and a strong `POSTGRES_PASSWORD`.
4. Start it with automatic HTTPS:

   ```bash
   docker compose --profile https up -d --build
   ```

   Caddy gets and renews Let's Encrypt certificates by itself. Allow only ports 22, 80 and 443 in the
   server's firewall.
5. Open the address, create the account, then turn on two-step sign-in in Settings.

### Production safety checks

With `APP_ENV=production`, the app **refuses to start** unless `PUBLIC_URL` is `https://…` and not
localhost, open registration is off, and the database is PostgreSQL. The one exception is the secured
one-computer setup (`DEPLOYMENT=single-computer`, [docs/WINDOWS.md](docs/WINDOWS.md)). It allows SQLite,
with its own extra checks:
* an explicit full path;
* the database folder private to the account and on the computer's own disk;
* the app listening on 127.0.0.1 behind the local HTTPS proxy;
* safe writes (WAL, `synchronous=FULL`);
* an integrity check at every start. Check the configuration without
starting the app:

```bash
docker compose run --rm app python -m app.cli check-config
```

```bash
docker compose run --rm app python -m app.cli verify-template
```

## 6. Security and privacy

* **Accounts:** single private account. The first visit creates it, then sign-up closes
  (`ALLOW_REGISTRATION=false`). Any non-empty password is accepted, by the owner's choice; guessing is
  slowed by the lockout and rate limits below. Passwords are hashed with Argon2id. Optional TOTP two-step
  sign-in. Accounts lock for 15 minutes after 8 failed sign-ins, with rate limits on sign-in, reset and
  uploads. Sessions last 180 days (`SESSION_DAYS`).
* **Sessions:** a random token in an `HttpOnly`, `SameSite=Lax` cookie (`Secure` on HTTPS); the database
  stores only its SHA-256. Changing the password signs out other devices; Settings lists signed-in devices.
* **CSRF:** every change needs the session's CSRF token in a header. Form-encoded posts and requests from
  other origins are refused. Security headers include a strict CSP, `frame-ancestors 'none'`, `nosniff`
  and HSTS on HTTPS.
* **Ownership:** every read and write filters by the signed-in account; another account's IDs return 404.
* **Where OCR happens:** on this server, in a separate process. **No document is sent to any outside
  OCR or AI service.** Uploads are checked by file signature (PDF, JPEG, PNG only), size (15 MB),
  page count (8) and pixel count. Encrypted PDFs and PDFs with auto-run JavaScript are refused. Files are
  written under random names in a private (0700) temp folder and **deleted as soon as reading finishes**;
  leftovers are cleared at start-up. Only the values the user accepts are saved. Long-term attachment
  storage is not offered.
* **Logs:** the app logs no document text, ID numbers or form values. Uvicorn's access log records
  request paths only, and paths contain random IDs, not personal data.
* **Generated files** are built on request and streamed back with `Cache-Control: no-store`; they are not
  stored on the server. File names contain only building, unit and start date.
* **Encryption at rest is not configured by this app.** PostgreSQL data sits in a Docker volume on the
  host disk. Use full-disk encryption on the host (BitLocker or FileVault, or the cloud provider's
  encrypted volumes) if you need it.

## 7. Backups, restore and deletion

* **Encrypted backup of the whole app (Windows, Mac, Linux):** `python -m app.cli backup`, then
  `verify-backup`, and `restore FILE --into NEW_FOLDER` to restore into a separate copy without touching the
  original. Also `copy-to-postgres` to move from SQLite to PostgreSQL. What's inside, what's left out, and
  how to move to another host: [docs/MOVING_HOSTS.md](docs/MOVING_HOSTS.md).
* **From the app:** Settings → *Download backup* saves one **unencrypted** JSON file with all people, properties, drafts,
  saved clauses and settings. *Restore from backup* adds them back; restored drafts need a new sign-off.
  Settings → *Delete all saved data* or *Delete account* (password required) removes everything permanently.
* **Whole server (Docker):**

  ```bash
  scripts/backup.sh
  ```

  This writes a compressed PostgreSQL dump to `backups/` (private permissions, keeps the newest 30).
  Schedule it daily with cron or Task Scheduler and copy the files somewhere safe and private.

  ```bash
  scripts/restore.sh backups/contracts-db-YYYYMMDD-HHMMSS.sql.gz
  ```

  This replaces the database with that backup and asks for confirmation first.
* Backup files contain personal data and ID numbers. Store them like the documents themselves.

## 8. Password reset

* **Recovery code (works without email):** creating the account shows a one-time recovery code
  (16 characters, about 80 bits, stored only as an Argon2id hash). "Forgot password?" asks for the email,
  the code and a new password. The code is used up and a new one is shown; all other devices are signed
  out; if two-step sign-in is on, the authenticator code is still asked for. Settings → *Make a new
  recovery code* (needs the password) replaces a lost one. Accounts made before this change have no code
  until one is made in Settings or with:

  ```bash
  docker compose run --rm app python -m app.cli new-recovery-code you@example.com
  ```

* **With email:** set `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD` and `SMTP_FROM` in `.env`. Then
  "Forgot password?" on the sign-in page emails a 30-minute link.
* **Without email (production):** on the server, run:

  ```bash
  docker compose run --rm app python -m app.cli reset-password you@example.com
  ```

  If the authenticator phone is lost:

  ```bash
  docker compose run --rm app python -m app.cli disable-mfa you@example.com
  ```

* In development without SMTP, the reset link is written to `data/dev-mail/` (never to the log).

## 9. How the rules from the brief are enforced

* **Saving:** "Saved" is shown only after the server accepts a change. A failed save keeps the edits and
  offers Retry; server actions never run over unsaved edits. Edits from another device are merged per
  field, and a clash on the same field is shown to the user to choose.
* **Sign-off:** `GET /api/drafts/{id}/review` returns everything that will be printed plus a hash.
  `POST /signoff` accepts it only for the current revision and the same hash, and stores a hash per
  item, so later changes are listed precisely. `signoff` can't be written by the browser. Pending
  document conflicts block it.
* **Final vs DRAFT export:** a final export needs nothing missing or too long, no open conflicts, a
  sign-off of the current content, and the current revision (otherwise 409). All outputs carry the same
  version stamp and a "changes in this file are not copied back" note. Otherwise the user can
  explicitly ask for an incomplete draft. Every page is then watermarked "INCOMPLETE DRAFT – NOT FOR
  SIGNING" and missing values stay blank.
* **Fit:** each value must fit its line at 9 pt, shrinking to a minimum of 6.5 pt. Otherwise the user
  gets a "shorten it" message naming the field and roughly how many characters fit. Nothing is clipped.
* **Arabic input:** original Arabic on the form is untouched. Arabic typed or extracted *into a field*
  is kept as read in the suggestion but can't be printed: the app asks for the English version as shown
  on the document. It never translates.
* **Money** is stored as whole fils, dates as ISO and shown as DD/MM/YYYY, and IDs, phones, plot, Makani and
  DEWA numbers as text, keeping leading zeros. Rent and contract value are independent; "use the annual
  rent" is only a suggestion button.
* **Additional terms:** furnished, unfurnished, empty and "my standard" starting sets. Library clauses
  use a plain-English rewrite with the sample wording kept as `original_text` for comparison; the
  rewrite is **not** legally reviewed and may not have identical legal effect. The sale/eviction
  sentences and the Ejari cancellation receipt are not in the library or any set (paste-reviewed-wording
  placeholders only). Clause text is limited to 20,000 characters with a clear error, never cut.
* **Reading the tenancy form:** the worker returns word positions; `ocr/template_read.py` fits the
  blank template's printed English labels to the upload (affine, so scans and slightly tilted photos
  work), reads only the words on each value line and drops printed text. Pages that don't line up fall
  back to the label parser. Suggestions say where a value was found and how it was read instead of a
  percentage.
* **Future sale module:** drafts carry a `doc_type`. Only `tenancy` exists, and the API refuses anything
  else.

## 10. Limitations and what's still needed

**Verified here:** the backend test suite on SQLite and on PostgreSQL 16 (migrations included), the
frontend unit tests (see section 4), and a browser walkthrough
of the full flow on localhost at 1280 px and 375 px: sign-up, people, a change made from "another
device" merging in, a same-field clash and its resolution, a save failure with Retry, end-date and
cheque-split suggestions, a furnished starting set, deal questions, clause removal with Undo, saving
"my standard", one sign-off, all three downloads for that version, an edit after sign-off listing just
that change, and a second sign-off.

**Extraction on real documents (measured locally, nothing kept):** on one real digitally-filled copy of
the current form, 24 of 24 boxes were read with the right format and no label text; the same page
rendered as a tilted, noisy photo gave 22–23 of 24 exact. An older scanned layout was correctly not
treated as the current form. Two documents are indicative, not proof across typing centres.

**Not verified here:**

* **iPhone camera and Safari over HTTPS**, and real cross-device use. These need a deployment from section 5;
  they can't be tested on localhost. The camera button uses the standard `capture="environment"` file input.
* **Docker build and Compose stack.** Docker isn't installed on the development machine, so the
  `Dockerfile` and `docker-compose.yml` haven't been run. They follow standard images. Build once and run
  the checks above before relying on them.
* **Editing the editable PDF in Adobe Acrobat, Apple Preview or Edge's PDF viewer.** Round-trips were
  tested with two independent PDF libraries (pypdf and PyMuPDF), not with those desktop apps. Do one
  manual edit-save-reopen in the reader you'll actually use. Multi-line clause fields scroll rather than
  re-paginate if a lot of text is added; for real changes use *Edit in app* and download again.
* **OCR quality on real documents other than the tenancy form.** Real ID cards, title deeds and Ejari
  certificates have varied layouts and were tested only with synthetic versions, so expect some values
  to come back unreadable or marked "check carefully"; real phone photos of the form were simulated,
  not taken;
  manual entry always works. "Arabic and English" reading is optional (Tesseract's Arabic pack or
  PaddleOCR); Arabic text is shown for reference only and never put into fields. Measured results:
  [docs/OCR_COMPARISON.md](docs/OCR_COMPARISON.md).
* **Arabic printing in fields** isn't supported (see section 9). HEIC photos aren't accepted by the server:
  the browser converts them to JPEG when it can (Safari can), otherwise a message explains how to save
  as JPEG. Not tested on a real iPhone.
* **The form itself:** the bundled blank form is the one supplied. Check it's the current DLD version before
  use (<https://dubailand.gov.ae/en/eservices/ejari-templates/>).

**Outstanding before remote access works:** a host for Option A or B, the `.env` values
(`PUBLIC_URL`, `POSTGRES_PASSWORD`, and `DOMAIN` for Option B), and optionally SMTP details for reset
emails. No credentials are stored in this repository.

## 11. Data in this repository

No real personal data, signatures, ID numbers or property details are included. Tests and screenshots
use synthetic values such as "Testa Ownerly", "Example Tower A" and `784-1990-0000002-2`. The completed
sample contracts were not used or bundled.
