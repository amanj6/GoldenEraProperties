# Golden Era Posters

A small app that runs on the Windows laptop and helps make Facebook/Instagram posters for
Golden Era Properties. It works in the laptop's browser and on a phone on the same Wi‑Fi.

* **Free to run.** No subscriptions and no paid services are needed. The optional AI
  backgrounds use Cloudflare's free daily allowance and are off unless you set them up.
  Optional OpenAI support (Milestone 1A) exists for mock testing only: it is off by default,
  live use is refused in code (USD 0 authorised) and no OpenAI key is needed or used.
* **News first.** "Prepare today’s posts" (Today tab) checks Dubai property news sources first,
  shows where each story came from and when it was published, and says plainly when news
  could not be checked. It never makes up facts or figures.
* **Nothing is posted automatically.** You download the picture on the laptop and post
  it yourself in Meta Business Suite.

The everyday one-page guide for the person making posts is [USER_GUIDE.md](USER_GUIDE.md).
What the most successful real estate brands do, and how the app copies it, is in
[docs/MARKETING_PLAYBOOK.md](docs/MARKETING_PLAYBOOK.md).

---

## 1. Set up on Windows (once, about 10 minutes)

1. **Install Python** (free): go to <https://www.python.org/downloads/windows/>, download the
   latest Python 3, and in the installer **tick "Add python.exe to PATH"**, then *Install Now*.
2. **Copy this folder** (`automatic-poster-generator`) somewhere permanent, for example
   `Documents\Golden Era Posters`. Don't run it from a USB stick or the Downloads folder.
3. Double-click **`Setup (run once).bat`**. It makes a private Python folder (`.venv`),
   installs the free libraries from `requirements.txt` and puts a **Golden Era Posters**
   icon on the desktop. It needs the internet once.
4. Double-click the **Golden Era Posters** icon. A small black window opens (minimised) and
   the browser opens at `http://localhost:8765`. **Keep the black window open** while using
   the app; closing it stops the app.
5. On first start, a short welcome asks you to check the phone, email and website shown on
   the posters. Add the logo in *Settings → Logo* if it isn't already there. The bundled
   Golden Era crest is used by default. Without any logo, a clearly marked placeholder box appears.

Windows may show a firewall question the first time. Choose **Private networks** only.

### Updating
Copy the new files over the old folder, keeping the `data` folder. Then run
`Setup (run once).bat` again.

### QR reader for advert permits (off by default, family helper only)
Needed only for developer deals with our own permit QR code. The normal setup does not install it, and without it those
deals simply wait. Close the app first, then, in the app's folder:

1. Check Python: `.venv\Scripts\python.exe --version`. It must be **3.11 or newer**. The normal setup also accepts 3.10,
   but there is no ready-made reader for it: install a newer Python and make a new `.venv` first.
2. Install the exact, fingerprint-checked version:
   `.venv\Scripts\python.exe -m pip install --only-binary=:all: --no-deps --require-hashes -r requirements-qr.txt`
   (on a Mac: `.venv/bin/python` instead of `.venv\Scripts\python.exe`).
3. Check it: `.venv\Scripts\python.exe -c "import zxingcpp; print('QR reader ready')"`.

It works on 64-bit Windows (Intel/AMD) and Macs. **Not yet tried on the Dell**, whose Python version is unknown.
To remove it: `.venv\Scripts\python.exe -m pip uninstall zxing-cpp`.

## 2. Use it on the phone

The phone must be on the **same Wi‑Fi** as the laptop (not mobile data).

1. Once, double-click **`allow-phone-access.bat`** and choose *Yes* when Windows asks. This
   allows port 8765 on **private** networks only.
2. Make sure Windows calls your home Wi‑Fi *Private*: *Settings → Network & internet → Wi‑Fi →
   (your network) → Network profile type → Private*.
3. On the laptop open *Settings → Connect phone*. Point the phone camera at the QR code (or
   type the address shown, like `http://192.168.1.20:8765`) and type the 6‑digit PIN.
4. Optional: add it to the phone's home screen (*Share → Add to Home Screen* on iPhone,
   *⋮ → Add to Home screen* on Android).
5. Optional but recommended: set up **phone away mode** (section 9), so the phone keeps
   working while the laptop is off.

Security rules built into the app:

* The laptop itself is always trusted.
* Phones must be on a private home network **and** have entered the PIN once. The PIN is
  remembered with a secure cookie.
* Public internet addresses are refused.
* PIN guesses are limited to 5 every 5 minutes.
* *Make a new PIN* disconnects all phones.
* Phone connection, news sources, AI setup and backups can only be changed on the laptop.

**Phone won't connect?**
* Check the laptop app is running and the phone is on the same Wi‑Fi.
* Check that `allow-phone-access.bat` has been run and the Wi‑Fi is *Private*.
* Use the address in *Settings → Connect phone*: the laptop's address can change after a
  router restart.
* Some routers have "guest" or "AP isolation" modes that block devices from seeing each
  other. Use the main Wi‑Fi.

## 3. Where things are saved

Everything lives in the **`data`** folder next to the app (shown in *Settings → Backup*):

| What | Where |
|---|---|
| Posts, settings, news found, reply templates, calendar | `data\golden_era.db` (SQLite) |
| Uploaded pictures and developer originals (kept unchanged) | `data\originals`, `data\assets` |
| Final downloaded posters (a swipe post is a folder with `01.png`, `02.png`, …) and short videos | `data\exports` |
| "Save to my Downloads folder" (laptop only): pictures, video and `caption.txt` | `Downloads\Golden Era\<post name>` |
| Client stories, team members and deals (*Clients & team*) | `data\golden_era.db` |
| Automatic daily backups (last 14) | `data\backups` |

Downloads are named like `golden-era_2026-12-09_dubai-villa-prices_e1a32c.png`, at
**1080 × 1350** (or 1080 × 1080 square).

The optional Cloudflare token is **not** in `data`. It lives in this Windows user's
private folder `%APPDATA%\GoldenEraPoster\cloudflare.json` and is never included in backups.

## 4. Photos (real Dubai pictures)

Posters use **real photos of Dubai** as their background, picked to match the topic or
headline. A Dubai Marina story gets a Marina photo, a Metro or road story gets Sheikh Zayed
Road, and so on. Everything is in the **`photos`** folder next to the app (and in the GitHub repo):

| Folder | What |
|---|---|
| `photos\my-photos\` | **Your own photos.** Copy pictures here, ideally in a folder named after the area, e.g. `photos\my-photos\Dubai Marina\evening.jpg`. They are picked up straight away, preferred over the bundled ones for that area, and need no credit. You can also add them from the phone or laptop in the editor: *Look → ➕ Add one of our own photos* saves them into this folder. |
| `photos\landmarks\` | 28 bundled photos: Burj Khalifa and Downtown, the Dubai Fountain, Business Bay, Dubai Marina, JBR, Palm Jumeirah, Museum of the Future, Sheikh Zayed Road, DIFC, Dubai Creek, Al Fahidi and Emirates Hills. `credits.json` lists the photographer, licence and source page of each. |

Before using a picture, check these rules:

* Bundled photos come from Wikimedia Commons, and only CC0, public-domain or CC BY
  licences were chosen (no "share-alike"), checked on 9 Dec 2026. CC BY requires crediting
  the photographer. The app prints a small credit along the right edge of the poster and
  adds a "Photo: … via Wikimedia Commons" line to the caption when the post is approved.
  Please keep both.
* Photos where Burj Al Arab or Atlantis is the main subject were left out. Their owners
  treat the building image as a trademark, which is risky in adverts.
* Only add photos you took yourself or have permission for, such as a developer's official
  project images. Don't copy pictures from Google, Instagram or property portals.
* Never use a photo of one building as if it were a specific property for sale.
* To add more landmark photos from Wikimedia Commons, put the file in `photos\landmarks\`
  and add an entry to `credits.json` with the author, licence and source URL. Avoid
  "CC BY-SA" files.

## 5. Round 3: our own properties, reply words and the weekly plan

* **🏠 A property we have** (home screen): one question per screen – photos, sale or rent,
  area, type and bedrooms, size, price (optional), and the advert permit number and QR code.
  It makes a poster ("Just listed" or "For rent") and a swipe post of the photos. Photos get a
  gentle automatic correction (levels, colour, sharpness); nothing is added or removed.
  These posts can be prepared and saved, but **wait for now**: the app does not release our own property adverts until the
  requirements are clear (our own caution, see `docs/PROJECT_CONTEXT.md`).
  When the property has sold or been rented, it offers a big "SOLD" or "RENTED" post instead.
* **Lighter look:** most posters now have a small logo badge and no contact bar, like the
  leading brokerages' posts. The phone, email and website go at the end of the caption.
  Property, last-slide and developer posts keep the contact bar.
* **Short cover lines:** news posters use the publisher's own words up to the first natural
  break ("Dubai rental market set for record-breaking year"), with the full headline in
  smaller text. The editor warns when a cover line is longer than 8 words.
* **Reply words:** every post gets a word such as `MARINA` or `GUIDE2`. The caption ends with
  "Message us “MARINA” on Instagram or WhatsApp", plus a WhatsApp link with the word already
  typed (only if a WhatsApp number is set in Settings).
* **📞 Someone got in touch:** three taps to note an enquiry (which post, how, who). After a
  few weeks, *📈 What seems to be working* shows enquiries by kind of post. It only counts
  what you note; the app cannot see Instagram's numbers.
* **Profile grid preview:** "Check before posting" shows the new post next to your last
  8 posted ones, as they will look on the profile.
* **New layouts:** *Big word* ("SOLD", "4 checks"), *Ask the expert* (a real client question
  answered by a named team member, with their photo and agreement) and *Market Notes* (one
  figure with its period and source; the poster warns if either is missing).
* **The weekly plan:** *My week* shows the 3-a-week plan (Monday explain, Wednesday a property,
  Friday market or trust) and which are done. The daily suggestions fill what is missing,
  for example one of your properties that has had no post in 14 days.

## 5b. Swipe posts, client stories and short videos

These copy what the most successful real estate brands do (see the
[marketing playbook](docs/MARKETING_PLAYBOOK.md)):

* **🖐 Swipe posts (Instagram carousels):** a cover, one idea per slide and a last slide
  with how to contact you. Every set of suggestions includes one, and *Swipe posts* on the
  home screen lists 12 ready-made ones (buying steps, off-plan checks, costs, buying from
  abroad, rental yield, service charges, area guides, handover, rent or buy, and a
  market-update template) plus 18 made automatically from the post ideas, one point per
  slide. Once a week, when the news check finds at least 3 recent stories, the suggestions
  include **"This week in Dubai property"**: one slide per real story with its publisher and
  date, and every link in the caption. *Swipe posts → Make this week's news swipe post*
  makes one on demand. The template has [placeholders] and can't be checked until you
  replace them with figures from the source. In the editor, the slide strip above the
  picture lets you choose, move, add, copy and remove slides. Colours, photo, logo and
  contact details are shared by all slides.
* **⭐ Clients & team:** type in what clients said, your team members (name, role,
  languages, BRN, headshot) and deals closed (area, type, month: never a price unless the
  client agreed). A post can only be made once you record that the person agreed. When
  there is material, the suggestions include one trust post, and the same client story is
  not suggested again for 60 days.
* **🎬 Short video (Reels):** after "Check before posting", press *Make a short video*.
  It makes a 1080 × 1920 MP4: the Dubai photo zooms and drifts behind the words, the words
  rise in on each slide, and a gold progress bar runs along the top. Posters whose photo
  sits in a box float in front of the moving photo. It takes 10–60 seconds and needs no internet. There is no
  music: add it inside Instagram, where licensed songs are free to use. The video uses
  the free `imageio-ffmpeg` package, which `Setup (run once).bat` installs. If it is
  missing, the posters still work.
* **📁 Save to my Downloads folder** (laptop only) puts the pictures, the video if made,
  and `caption.txt` in one folder, ready to choose in Meta Business Suite.
* **Brand look** (*Settings → ⭐ Brand look & trust details*):
  * Choose the signature colours that suggestions use. The default is navy, burgundy, sand,
    slate and charcoal, each with gold. Ivory is under "More colours" in the editor.
  * Add the RERA ORN, shown small in the contact bar.
  * Add the WhatsApp number for the "Scan to chat on WhatsApp" code. The code only
    appears when a WhatsApp number is set; the phone number is never assumed to be on
    WhatsApp.
  * Add the Google reviews link.

## 6. Backup and restore

* **Automatic:** once a day, when the app starts, it makes a backup in `data\backups` and keeps the last 14.
  This helps after a mistake, **not** if the laptop is lost or broken.
* **Manual (do this monthly):** *Settings → Backup → Download backup* gives one `.zip` (posts, pictures and your own photos from `photos\my-photos`).
  Copy it to a USB stick or a cloud drive.
* **Restore:** close the app window, then **drag the backup `.zip` onto
  `Restore a backup.bat`** and confirm. Your current data is not deleted. It is moved to a
  `data_before_restore_<date>` folder first.
* **New laptop:** set up the app (section 1), then restore the latest backup. Phones must
  be connected again with the new PIN. Cloudflare (if used) must be set up again.

## 7. News sources

Checked when building the app on **9 December 2026**:

| Source | Status | How |
|---|---|---|
| The National – Property | ✅ working | Public RSS feed of its property section |
| Khaleej Times – latest | ✅ working | Public RSS, filtered to Dubai property topics |
| Arabian Business – latest | ✅ working | Public RSS, filtered to Dubai property topics |
| Google News search | ⏸ off by default | Aggregator; its terms aren't clearly meant for this use. Can be turned on in *Settings → News sources* |
| WAM (Emirates News Agency) | ❌ not used | Its RSS needs a signed-in account key |
| Dubai Land Department | ❌ no feed | Use **Paste a news link**: DLD article pages are read (headline and printed date) |
| Dubai Media Office | ❌ no feed | Use **Paste a news link** |

How suggestions work:

1. Pressing *Prepare today’s posts* **always** checks the enabled sources first, with an
   8‑second limit per source and polite caching.
2. Only stories about Dubai/UAE **and** property, infrastructure or the economy are kept.
   Stories older than 14 days are not shown as current; they are listed separately as older.
3. Ranking uses relevance, recency, source trust and novelty, with a "why this" line.
4. News posters copy the publisher's headline, show the source and publication date on the
   poster, and are marked **needs your review**. Figures are only highlighted when the
   headline itself has both the number and its period (e.g. "Q3 2026"). Stories with no
   reliable date ask you to enter the date from the article before approval.
5. If every source fails, the screen says **"News unavailable; showing saved ideas."**. If no
   suitable stories are found, it says so. It never pretends.

Library ideas: 40 evergreen topics (company, buyer/investor education, locations, market
facts). The market topics with figures cite DLD sources with dates and periods, and are
worded as history, not today's market.

## 8. Optional AI backgrounds (Cloudflare Workers AI, free plan)

Without this, the app uses real Dubai photos and its own drawn backgrounds, and works fully. This section is for
the family helper.

**What it uses:** the model `@cf/black-forest-labs/flux-1-schnell` through Cloudflare's REST
API. The pictures are illustrative only: no text, no faces, no real buildings, and the app
adds an "Illustrative image" tag. Cloudflare's Workers **Free** plan includes **10,000
"neurons" per day**. One 1024×1024 picture at 4 steps costs roughly 58 neurons, so the app's
default cap of 8 pictures a day uses well under 1,000. On the Free plan, requests above the
daily allowance fail instead of being charged; the app then says "Today's free AI image
allowance has been used up". *Check Cloudflare's current pricing page yourself before
enabling: <https://developers.cloudflare.com/workers-ai/platform/pricing/>.* The image licence is
Black Forest Labs' terms for FLUX.1 [schnell], linked from the model page.

> **Not verified live.** No Cloudflare account was available while building this, so the
> real call was only tested against mocked responses that follow Cloudflare's documented
> format. Use the **Test** button after setup.

**Set up:**
1. Create a free account at <https://dash.cloudflare.com/sign-up>. **Do not add a payment card
   and do not upgrade to Workers Paid.** If there is no card on the account, it cannot be
   billed.
2. Find your **Account ID**: in the dashboard, open *Workers & Pages*; the Account ID is
   shown on the right (or in the address bar after `dash.cloudflare.com/`).
3. Create a token with the least permission: *My Profile → API Tokens → Create Token → use
   the "Workers AI" template* (permission *Account · Workers AI*), limited to your account.
   Copy the token once.
4. On the **laptop**, open *Settings → AI backgrounds*, paste the Account ID and token, then
   press **Save** and **Test (makes 1 picture)**.
   Never send the token by chat or email, and don't paste it anywhere else.
5. Adjust the limits there if you like (default: 8 a day, 4 per button press).

**Safety built in:**
* The token stays on the laptop and is never sent to phones, logs or backups.
* Only the laptop can change it.
* Every call goes through the server, one at a time.
* Double-clicks are de-duplicated.
* The daily cap is counted before each call.
* There are no automatic retries.
* Errors (timeout, quota, refused token, bad reply) show a friendly message, and the
  templates keep working.

**Remove/revoke:** *Settings → AI backgrounds → Remove token*. Then delete the token in
Cloudflare (*My Profile → API Tokens → ⋯ → Delete*). Do this if the laptop is lost or shared.
Anyone who can log in to this Windows account could read the token file, which is why it
should only have Workers AI permission.

In the editor, **"Use ChatGPT for a new image"** only copies a text prompt you can
paste into ChatGPT yourself (free account). Upload the resulting picture as a background
and confirm you are allowed to use it. The app never logs in to or automates ChatGPT.

## 9. Offline, and phone away mode (laptop off)

* **No internet:** news shows "News unavailable; showing saved ideas", AI backgrounds are
  unavailable, and everything else works: library ideas, editor, developer posters,
  downloads, saved posts, calendar and replies.
* **Laptop off or app closed:** with **phone away mode** (below) the phone keeps working on its
  own copy. Without it, the phone can't reach the app.

### Phone away mode: set up once (about 15 minutes, free)

Phones only keep an app for offline use when it comes from a secure (`https://`) address.
The free **Tailscale** app gives the laptop one, private to your own devices. No paid plan,
no router changes, nothing is put on the public internet.

1. **Laptop:** install Tailscale from <https://tailscale.com/download/windows> and sign in
   (a free personal account, e.g. with a Google account).
2. **Phone:** install Tailscale from the App Store / Play Store and sign in with the **same**
   account. Leave it switched on.
3. **Laptop:** with the poster app running, double-click **`Turn on phone away mode.bat`**.
   The first time, Tailscale may show a link asking to turn on *HTTPS certificates*: open it,
   turn it on, and run the file again. This is remembered, also after a restart.
4. **Laptop:** open *Settings → Use the phone when the laptop is off*. Scan the QR code with
   the phone (the address looks like `https://laptop-name.tail1234.ts.net`) and enter the PIN.
5. **Phone:** add that page to the home screen (*Share → Add to Home Screen* on iPhone,
   *⋮ → Add to Home screen* on Android) and **always open the app from that icon**.
6. On the phone open *Settings → Use the phone when the laptop is off* and press
   **Get this phone ready now** (the first time takes a minute: it stores about 40 MB).

### How it works day to day

* **Laptop on:** everything works as before. Each time the app is opened, the phone quietly
  takes a fresh copy of the posts, settings and pictures.
* **Laptop off:** the app opens anyway and shows a yellow bar *"Laptop off – working on this
  phone"*. You can make, change, check and download posters, using exactly the same poster
  drawing code as the laptop.
* **Laptop back on:** open the app (or tap *Try the laptop again*). The phone first sends what
  it made, then takes the fresh copy. Nothing is overwritten:
  * If a post was changed on the phone **and** on the laptop, both versions are kept. The
    phone's is called "… (phone copy)".
  * For company settings and reply templates changed in both places, the laptop's version
    is kept, and the app says so.
  * Pictures are only ever added, never replaced or deleted.
* **What needs the laptop:** checking the news (news websites don't allow phones to read them
  directly; while away, ideas use the news saved last time and say so), AI pictures, short
  videos, *Save to my Downloads folder*, backups and the laptop-only settings.
* **Keep the copy safe:** use the home-screen icon, and let the phone sync with the laptop
  regularly. Phone changes only become permanent once they reach the laptop (and its daily
  backup). Clearing the browser's data before that would lose them.
* The old home‑Wi‑Fi address (`http://192.168…`) still works as before, but only while the
  laptop is on.

**Security:** the secure address only works for devices signed in to your Tailscale account,
and they still need the PIN. Requests that come through Tailscale are never treated as "the
laptop itself", so laptop-only settings stay on the laptop. The phone's copy never contains
the PIN, connected-phone keys or the Cloudflare token.

## 10. Troubleshooting

| Problem | Fix |
|---|---|
| Desktop icon does nothing | Run `Setup (run once).bat` again; check Python is installed with "Add to PATH" |
| "Port already in use" in the black window | The app is already running: look for its window or restart the laptop |
| Browser shows "can't reach this page" | The black window was closed: double-click the icon again |
| Posters look wrong after an update | Press Ctrl+F5 in the browser |
| Lost the PIN | It is always shown on the laptop in *Settings → Connect phone* |
| News always "unavailable" | Check the internet; open *Settings → News sources* to see each source's last result |
| A source stops working | Turn it off in *Settings → News sources*; the others keep working |

## 11. For developers

```bash
python -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python scripts/run_tests.py full     # on the Mac; see docs/testing-policy.md
python -m pytest -q                            # on Windows; no network needed (feeds, Cloudflare and OpenAI are mocked)
GEP_NO_BROWSER=1 .venv/bin/python -m app.run
```

* **Code layout:**
  * `app/main.py`: API.
  * `app/render/`: Pillow poster engine, with 16 layouts (including swipe-post slides and trust posts), 7 palettes, drawn backgrounds and the developer rebrand. `video.py` makes the short videos.
  * `app/news/`: source adapters, ranking and drafts.
  * `app/providers/`: Cloudflare; `openai_api.py` (OpenAI client, live use refused in code) and
    `openai_mock.py` (synthetic stand-in for tests).
  * `app/ai_budget.py`, `app/ai_jobs.py`, `app/ai_copy.py`, `app/ai_trial.py`: Milestone 1A
    spending ledger, Batch/standard jobs and recovery, copy fixture and isolated trial storage.
    `python scripts/openai_trial.py status`, `preflight` and `ledger-identity` only look
    (`app/ai_preflight.py`, `app/readonly.py`): offline, no file is created, repaired or changed,
    and the key file is never opened. `count-recover` finishes an interrupted token count without
    sending anything. `art-approval` prints the exact approval entry for one artwork and opens
    nothing; `art-recover` finishes artwork from what is saved here and contacts OpenAI only with
    `--retrieve` (never to send; steps in `docs/PROJECT_CONTEXT.md`, section 14). `--mock` commands run only
    with `GEP_DATA_DIR`, `GEP_SECRETS_DIR` and `GEP_AI_TRIAL_DIR` inside `.local/tmp`.
  * `app/content/`: the 40 topics, 12 swipe posts (`carousels.py`), reply templates and checklists.
  * `app/trust.py`: client stories, team and deals.
  * `static/`: the web UI (no build step).
  * Away mode: `app/sync.py` (snapshot and 3-way push), `app/phone.py` (the app inside the
    phone's browser), `app/phone_assets.py` (offline bundle), `static/phone/` (service worker,
    engine worker, `away.js`, and the vendored Pyodide 314.0.3 runtime; see its NOTICE.txt).
    `node tests/phone/engine_in_pyodide.mjs <bundle.zip>` runs the engine in real Pyodide;
    `tests/test_phone_node.py` does this automatically when Node.js is installed.
    To try away mode on `http://localhost`, run `localStorage.setItem('gep_phone_test','1')`
    in the browser console.
* **Environment variables:**
  * `GEP_DATA_DIR`
  * `GEP_PORT`
  * `GEP_SECRETS_DIR`
  * `GEP_AI_TRIAL_DIR` (1A ledger and trial results; default `<secrets dir>/ai-trial`)
  * `GEP_NO_BROWSER=1`
  * `GEP_CF_ACCOUNT_ID` / `GEP_CF_API_TOKEN` (override the saved token)
* **Fonts:** DM Serif Display and Lato, under the SIL Open Font License.
