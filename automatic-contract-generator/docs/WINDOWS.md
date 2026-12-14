# Hosting the app on a Windows laptop

The app runs on one Windows computer (the "host"). That laptop and, on the same Wi-Fi, the iPhone open
it in a browser. Nothing is installed on the phone, and documents are read only on the host.

**Not yet tested on a real Windows laptop or iPhone.** The scripts below are checked on GitHub's
Windows test machines (they parse, the app's tests pass, and the app starts and answers), but not on
the Dell itself, its network or its settings. Run the steps once and report anything that doesn't
match.

## 1. Install the free prerequisites

| What | Where | Notes |
|---|---|---|
| Python 3.12 | python.org → Downloads → Windows | Tick **Add python.exe to PATH** |
| Tesseract OCR | UB Mannheim installer (github.com/UB-Mannheim/tesseract/wiki) | Default folder `C:\Program Files\Tesseract-OCR` |
| Node.js LTS | nodejs.org | Only needed once, to build the screens |
| Caddy | caddyserver.com/download (Windows amd64) | One file, `caddy.exe`; gives HTTPS on the Wi-Fi |

## 2. Run the setup

Open PowerShell in the app folder:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup-windows.ps1
```

It checks the computer (Python, Tesseract, memory and disk), installs the app's packages, builds the
screens and creates:

* a `data` folder that only this Windows account (and Windows itself) can open;
* a `.env` settings file, also readable only by this account.

It prints the processor, memory and free disk. Please send those lines.

Options:
* `-WithPaddle` also installs the optional PaddleOCR engine: about 610 MB of packages and 240 MB of
  models, downloaded once and verified by checksum.
* `-StartWithWindows` starts the app when this Windows account signs in.

## 3. Settings in `.env`

The setup writes a `.env` for the **one-computer setup**: SQLite in the private `data` folder, reached
only through Caddy on the same laptop. Open it in Notepad and set:

* `APP_ENV=production`, already there.
* `PUBLIC_URL=https://192.168.1.50`: the laptop's **fixed** Wi-Fi address (see step 4).

The other lines are already set: `DEPLOYMENT=single-computer`, `HOST=127.0.0.1`, `TRUST_PROXY=true`,
and `DATABASE_URL=sqlite:///…/data/app.db`.

**What still protects the app.** Production mode still refuses to start unless all of these hold:

* the address is HTTPS and not localhost;
* registration is off and the test copy is off;
* SQLite is chosen explicitly: `DEPLOYMENT=single-computer` plus a full `sqlite:///` path. An empty or
  relative setting is refused;
* the app listens on this computer only (`HOST=127.0.0.1`), so phones reach it only through Caddy's
  HTTPS;
* the database folder is on this computer's own disk, not a network share, and **only this Windows
  account** can open it. Anyone else who can open it, such as "Users" or "Everyone", stops the start;
* the database file passes SQLite's integrity check at every start. A damaged file stops the app, with
  instructions to restore.

Every save waits until it's on the disk: the database uses a write-ahead log (WAL) and
`synchronous=FULL`. Sign-in, two-step sign-in, lockouts, sessions and the CSRF protection are the same as
in the standard setup.

**Alternative: PostgreSQL on Windows.**
1. Install PostgreSQL 16 (the free EDB installer, PostgreSQL licence).
2. Create a `contracts` database and a user with a long random password.
3. Set `DATABASE_URL=postgresql+psycopg://contracts:PASSWORD@127.0.0.1:5432/contracts`.
4. Remove `DEPLOYMENT`.
5. To move existing data, use `copy-to-postgres` ([MOVING_HOSTS.md](MOVING_HOSTS.md)).

Check the settings:

```powershell
cd backend; ..\.venv\Scripts\python.exe -m app.cli check-config
```

It also says when the latest encrypted backup was made.

## 4. HTTPS on the Wi-Fi (for the iPhone)

The iPhone camera and secure sign-in need HTTPS. Caddy provides it on the local network without any
outside service: it creates its own small certificate authority on the laptop.

1. **Give the laptop a fixed address.** In the router's settings, use "DHCP reservation" for the
   laptop, or note its address from `ipconfig` and keep it. Set Windows' network type to **Private**.
2. Edit `deploy\Caddyfile.local`: replace `192.168.1.50` with that address (the same as `PUBLIC_URL`).
3. Start Caddy in a second window:

   ```powershell
   caddy run --config deploy\Caddyfile.local
   ```

   * When Windows Firewall asks, allow **Private networks only**.
   * Once, as administrator, run `caddy trust`, so the laptop's own browser trusts the address.
4. **Trust it on the iPhone (once):**
   1. Copy Caddy's root certificate to the phone, by email to yourself or AirDrop from a Mac. It's in
      `%AppData%\Caddy\pki\authorities\local\root.crt`. It's a public certificate, not a secret; never
      send the `root.key` file next to it.
   2. Open it and install the profile (Settings → General → VPN & Device Management).
   3. Turn it on under Settings → General → About → Certificate Trust Settings.

Outside the office Wi-Fi, the phone can't reach the app. For remote access, see
[LICENSING.md](LICENSING.md#phone-access-options): free options exist, but the free plans of
Tailscale and ZeroTier are for non-commercial use.

## 5. Start the app

Double-click `scripts\start-contracts.bat` (keep its window open), with Caddy running. Then open
`https://<the address>` on the laptop and the iPhone. The first visit creates the account. Then turn
on two-step sign-in in Settings.

The laptop must be on and awake, so set Windows' sleep to "never" while plugged in. Both windows can
be set to start with Windows (setup's `-StartWithWindows`, plus a Caddy shortcut in the Startup folder).

## 6. Backups

From the `backend` folder:

```powershell
..\.venv\Scripts\python.exe -m app.cli backup
```

This writes an **encrypted** backup to `backups\`. You choose the passphrase: keep it in a password
manager, separately from the file. **If the passphrase is lost, that backup can't be opened by anyone,
including us.** There is no recovery. Make a new backup with a new passphrase straight away, while the
app still has the data. Copy the backup files to a USB drive or another private place. Use
Windows Task Scheduler to run it daily: set the `BACKUP_PASSPHRASE` environment variable for the task
only.

Restoring, checking a backup and moving to another computer: [MOVING_HOSTS.md](MOVING_HOSTS.md).

## 7. Reading engines

* **Tesseract** is installed by the setup and is the default.
* **PaddleOCR** is optional (`-WithPaddle`, or later `scripts\setup-ocr.ps1`). It's used only when
  `OCR_PADDLE_ENABLED=true` and it's chosen under Settings → Advanced, or made the default.
* **Arabic and English** reading uses Tesseract's Arabic pack, installed by the setup, or PaddleOCR's
  Arabic model. Arabic text is shown for reference only. The contract PDF still prints English.

Check what's installed:

```powershell
..\.venv\Scripts\python.exe -m app.cli check-ocr --test
```

Measure this laptop (made-up documents only, safe to send back):

```powershell
powershell -ExecutionPolicy Bypass -File scripts\ocr-benchmark.ps1
```

To switch PaddleOCR off: set `OCR_PADDLE_ENABLED=false` and restart. To remove it completely, delete
the `.ocr-venv` folder and `data\ocr-models\official_models`.
