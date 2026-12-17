# Backups, restore, and moving to another computer or server

## Where everything lives

| What | Where | In a backup? |
|---|---|---|
| Database: account, people, properties, drafts, contracts' data, saved clauses, settings | `data/app.db` (SQLite) or the PostgreSQL in `DATABASE_URL` | yes |
| Settings and secrets | `.env` | **non-secret settings only**; secret values are left out and listed by name |
| Reading engine models | `data/ocr-models/` | no: reinstall with `setup-ocr` |
| Temporary uploads and photos | `data/tmp/` | no: deleted after reading, after 30 minutes, and at every start |
| Blank form template | inside the app (`backend/app/pdf/`) | no: part of the app's code |

## Two kinds of backup: don't mix them up

| | **Encrypted backup** (command line) | **Settings → Download backup** (in the app) |
|---|---|---|
| Made with | `python -m app.cli backup`, on the host | a button in Settings, on any device |
| Protection | **encrypted** with your passphrase; file and folder private | **not encrypted**: plain JSON, readable by anyone who has the file |
| Contains | the whole app: the account (so sign-in works), people, properties, drafts, contracts' data, saved clauses, settings | your people, properties, drafts, saved clauses and settings; no account, and no sign-offs |
| Restored with | `restore` (below): an exact copy, the same IDs, sign-in works | Settings → *Restore from backup*: items are **added** as new, and restored drafts need reviewing and signing off again |
| Use it for | moving hosts, disaster recovery, daily backups | taking a copy of your own data |

## Encrypted backups

Run these from the `backend` folder. On Windows, use `..\.venv\Scripts\python.exe` in place of
`python`.

```bash
python -m app.cli backup
```

* **Encryption:** AES-256-GCM, with a key made from your passphrase by scrypt. The command asks for the
  passphrase twice; it isn't shown on screen. A scheduled task can set `BACKUP_PASSPHRASE` for that task
  only. A changed or damaged file is detected and refused.
* **Private:** the file and the `backups` folder can be opened only by the account that made them.
* **What's inside:**
  * the account: email, password hash, recovery-code hash and two-step secret;
  * people, properties, drafts (with contracts' data and sign-offs), saved clauses, and the settings,
    including the saved standard additional terms;
  * the schema and template versions;
  * counts and a checksum.
* **Left out on purpose:**
  * sign-in sessions (sign in again after a restore) and password-reset links;
  * temporary uploads;
  * secret values from `.env`: database, email and backup passwords. They're listed by name so you know
    what to set again.
* **If the passphrase is lost,** the backup can't be opened by anyone, and there's no recovery or back
  door. Make a new backup with a new passphrase straight away, while the live data is still there, and
  delete the old files. Keep the passphrase in a password manager, separately from the files.
* Copy backups to a second private place, such as a USB drive kept safe. A backup that exists only on
  the same laptop is lost with it.

Check a backup without restoring it (asks for the passphrase):

```bash
python -m app.cli verify-backup backups/contracts-backup-YYYYMMDD-HHMMSS.gepbak
```

## Restoring safely

**Restore into a separate copy first.** The original is never touched:

```bash
python -m app.cli restore FILE --into ../restore-test
```

To try the copy, start a second instance with `DATA_DIR=../restore-test`, no `DATABASE_URL`, and another
`PORT`. Sign in and check it. The live data stays as it was.

When you're sure, choose one:

* `restore FILE --database-url postgresql+psycopg://…` restores into an **empty** PostgreSQL database.
  The command refuses a database that already has data.
* `restore FILE --replace` replaces the live data. **Stop the app first.** The command asks you to type
  REPLACE, and **backs up the current data first**.

## Moving to a new computer or server

1. **Old host:** `python -m app.cli backup`. Copy the file to the new host privately (USB drive, or an
   encrypted transfer).
2. **New host:**
   * install the app ([WINDOWS.md](WINDOWS.md) for Windows; the README's Docker route for a Linux
     server);
   * create `.env`, setting the secrets again (the backup lists which ones);
   * install the reading engines with `scripts/setup-ocr` (`.ps1` or `.sh`). Models download once and are
     checked against `backend/app/ocr/paddle_models.lock.json`. Then run
     `python -m app.cli check-ocr --test`.
3. **Restore:** use `restore FILE --into …` to check, then `--database-url` for an empty PostgreSQL, or
   `--replace`.
4. Sign in and check a few drafts. Then retire the old host. Keep its last backup for a while.

## From SQLite to PostgreSQL

```bash
python -m app.cli copy-to-postgres --target postgresql+psycopg://user:password@host:5432/contracts
```

* The target must be an **empty** database: the command refuses one that has data. The app creates the
  tables itself.
* The SQLite file is opened **read-only**, so it can't change.
* After copying, the command reads everything back and compares it with the original. It stops with a
  message if anything differs.
* Then set `DATABASE_URL` to the new database and restart.

**Tested:** on synthetic data, copying to a throwaway PostgreSQL 16, then running the app on the copy.
Sign-in works and the contents match. The SQLite file's SHA-256 checksum is unchanged. The same test runs
in GitHub's checks.

**Not tested:** a real copy of the live data. Run `backup` first anyway.
