# Golden Era Posters

A small app that runs on the Windows laptop and helps make Facebook/Instagram posters for
Golden Era Properties. It works in the laptop's browser and on a phone on the same Wi‑Fi.

* **Free to run.** No subscriptions, no OpenAI key, no paid services. The optional AI
  backgrounds use Cloudflare's free daily allowance and are off unless you set them up.
* **News first.** "What should I post today?" checks Dubai property news sources first,
  shows where each story came from and when it was published, and says plainly when news
  could not be checked. It never makes up facts or figures.
* **Nothing is posted automatically.** You download the picture on the laptop and post
  it yourself in Meta Business Suite.

The everyday one-page guide for the person making posts is [USER_GUIDE.md](USER_GUIDE.md).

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
| Final downloaded posters | `data\exports` |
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

## 5. Backup and restore

* **Automatic:** once a day, when the app starts, it makes a backup in `data\backups` and keeps the last 14.
  This helps after a mistake, **not** if the laptop is lost or broken.
* **Manual (do this monthly):** *Settings → Backup → Download backup* gives one `.zip` (posts, pictures and your own photos from `photos\my-photos`).
  Copy it to a USB stick or a cloud drive.
* **Restore:** close the app window, then **drag the backup `.zip` onto
  `Restore a backup.bat`** and confirm. Your current data is not deleted. It is moved to a
  `data_before_restore_<date>` folder first.
* **New laptop:** set up the app (section 1), then restore the latest backup. Phones must
  be connected again with the new PIN. Cloudflare (if used) must be set up again.

## 6. News sources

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

1. Pressing *What should I post today?* **always** checks the enabled sources first, with an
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

## 7. Optional AI backgrounds (Cloudflare Workers AI, free plan)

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

## 8. Offline behaviour

* **No internet:** news shows "News unavailable; showing saved ideas", AI backgrounds are
  unavailable, and everything else works: library ideas, editor, developer posters,
  downloads, saved posts, calendar and replies.
* **Laptop off or app closed:** the phone can't reach the app. The data is on the laptop.

## 9. Troubleshooting

| Problem | Fix |
|---|---|
| Desktop icon does nothing | Run `Setup (run once).bat` again; check Python is installed with "Add to PATH" |
| "Port already in use" in the black window | The app is already running: look for its window or restart the laptop |
| Browser shows "can't reach this page" | The black window was closed: double-click the icon again |
| Posters look wrong after an update | Press Ctrl+F5 in the browser |
| Lost the PIN | It is always shown on the laptop in *Settings → Connect phone* |
| News always "unavailable" | Check the internet; open *Settings → News sources* to see each source's last result |
| A source stops working | Turn it off in *Settings → News sources*; the others keep working |

## 10. For developers

```bash
python -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q          # 65 tests, no network needed (feeds and Cloudflare are mocked)
GEP_NO_BROWSER=1 .venv/bin/python -m app.run
```

* **Code layout:**
  * `app/main.py`: API.
  * `app/render/`: Pillow poster engine, with 8 layouts, 7 palettes, drawn backgrounds and the developer rebrand.
  * `app/news/`: source adapters, ranking and drafts.
  * `app/providers/`: Cloudflare.
  * `app/content/`: the 40 topics, reply templates and checklists.
  * `static/`: the web UI (no build step).
* **Environment variables:**
  * `GEP_DATA_DIR`
  * `GEP_PORT`
  * `GEP_SECRETS_DIR`
  * `GEP_NO_BROWSER=1`
  * `GEP_CF_ACCOUNT_ID` / `GEP_CF_API_TOKEN` (override the saved token)
* **Fonts:** DM Serif Display and Lato, under the SIL Open Font License.
