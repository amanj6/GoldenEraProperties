# Future Golden Era apps: how this one could fit in

This is **notes only**. Nothing here is built. There's no shared platform, no merged database and no
rewrite.

## What this app already offers another tool

* **One start command:** `python -m app.cli serve`, the same on Windows, Mac and Linux. `HOST` and
  `PORT` choose where it listens (default `127.0.0.1:8000`).
* **Its own data:** everything under `DATA_DIR`, plus its own database (SQLite file or PostgreSQL).
  Nothing is shared with other apps.
* **Settings** only from `.env` and environment variables (`.env.example` lists them).
* **Health check:** `GET /api/health` returns `{"ok": true}`.
* **Backups and moving:** `backup`, `restore` and `copy-to-postgres` ([MOVING_HOSTS.md](MOVING_HOSTS.md)).

## What a shared home screen or Windows app would need later

* A **launcher** that starts each app on its own port and opens a home page with links. Each app keeps
  its own sign-in at first. A shared sign-in would be a separate project.
* Serving this app under a path such as `/contracts`, which the screens would need to support. Today
  they expect to sit at the root of their address.
* One **installer** that bundles Python, Tesseract and, optionally, the OCR models, instead of the setup
  script.
* The **PyMuPDF licensing questions** in [LICENSING.md](LICENSING.md), before giving a bundled app to
  anyone else.

## What not to do

* Merge databases, or rewrite the apps into one.
* Let one app read another app's data folder directly. Use exports or a small, documented API instead.
