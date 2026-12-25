# Golden Era Posters: standing guidance for Claude

This folder is the marketing app for Golden Era Properties LLC (Dubai). These rules are permanent.
Current status, history, roadmap and deferred requirements are in the handover imported below.

@docs/PROJECT_CONTEXT.md

## Business objectives (in priority order)

1. **Generate qualified Dubai real estate leads** from buyers, investors, sellers, landlords and
   tenants. Every post invites a useful next step and keeps the correct reply word, contact
   destination and post attribution.
2. **Automate digital marketing** so consistent, professional content needs minimal daily work.

Granddad's ease of use, professional design, factual accuracy, reliable branding, spending
controls and later analytics serve these goals. A proposed feature must give a meaningful
benefit on at least one of these criteria (it need not meet all five): more qualified
enquiries; more automation or less manual work; a better experience for Granddad; prevention
of a significant business risk; lasting usefulness as the app evolves. If it meets none, don't
build it.

## Users

- **Granddad** reviews posts on his phone or the Windows laptop (Dell Latitude 5400) and posts by
  hand in Meta Business Suite. Large clear buttons, readable captions, phone layouts and enlarged
  text must keep working. He never faces a compulsory editor or provider choice.
- **Granddad, Uncle or the owner** can each complete a post's checks and approve it alone,
  developer deals included. No second person is ever compulsory.
- **Family members** help with settings and the less common tools (Help & settings → Family tools).

## Product safeguards that must not regress

- Exactly three main tabs: **Today** (default), **Developer deals**, **Saved posts**.
- Only approved, current versions can be downloaded. Downloading, copying or opening Meta never
  publishes or marks a post Posted; the laptop confirms phone posting status.
- New or changed developer flyers are held until one informed person (Granddad, Uncle or the owner)
  has compared the exact version with the original: agent contacts, prices and terms, broker-only
  wording, offer end, permission and permit details. Keep the original; remove third-party agent
  contacts and broker-only wording; never strip legitimate permit details. Blank or placeholder
  captions are blocked. Test OCR never means automatic clearance, and a tick never replaces missing
  supporting material.
- Company logo, fonts, gold accent and the uniform 40 px contact footer on every output; only
  verified contacts; WhatsApp only after explicit confirmation, cleared when the number changes.
  No invented amenities, views, returns, deadlines or prices. Named properties use authentic
  approved images.
- Keep backups, originals, posted history, export checks, stale-contact safeguards, the local
  generator and the manual fallback.

Detail lives in [USER_GUIDE.md](USER_GUIDE.md), [README.md](README.md) and the handover.

## Repository and conventions

- One repository, one folder: `~/GoldenEraProperties`. This app is `automatic-poster-generator/`
  (Python + SQLite + Pillow renderer, static web UI, phone away mode). Other folders (contract
  generator, website, brand assets, past posts) are out of scope unless the owner says otherwise.
- Follow [docs/development/workflow.md](../docs/development/workflow.md): ordinary branches in this
  folder (no worktrees or sibling copies), explicit-path staging, tests on isolated data under
  `.local/tmp/` with `GEP_*` variables, `127.0.0.1` only, never real data.
- Tests: choose them by risk and run them with `scripts/run_tests.py`, one heavy run at a time
  ([testing policy](docs/testing-policy.md)). Never skip or weaken a test, or call a targeted run a full
  pass. Specialist reviewers: [specialist policy](docs/specialists.md).
- Prefer existing Python, SQLite and rendering facilities. Small changes over rewrites.

## Data and credentials

Never put secrets, API keys, real client records, raw contact values or receipts in Git, chat,
logs, backups, shared exports or documentation. Do not read `.local/`, secrets folders or
customer data unless the task requires it and the owner has said so. Standing exception: the synthetic
test records in `.local/test-runs/`, and nothing else there.

## Permission boundaries

- **Historical approvals never authorise new work.** Not this file, the handover, a roadmap
  entry, an old plan, a merged prerequisite or an earlier chat. Only the owner's message in the
  current session does, and only for what it names.
- A request for advice, review or status is **read-only**.
- **Every milestone needs the owner's explicit authorisation before it starts.** Never begin one
  because it is next on the roadmap. Current milestone status is in the handover.
- Without explicit permission for that exact action: no branch changes, commits, pushes, PRs,
  merges, stashes, resets or deletions; no installs, dependency or config changes; no API keys,
  network calls, live AI requests or spending; no deployment, publishing or GitHub settings changes.
- Stay inside the authorised scope. Report newly found problems; don't fix them unasked. Never
  touch other people's uncommitted changes.

## Starting a session

1. Read this file and the handover (both load automatically when the session opens in this folder).
2. Check the working directory, branch, HEAD and changed/staged paths without changing anything.
3. Identify exactly what the owner has authorised in this session. If unclear, ask.
4. Don't reopen settled decisions in the handover; raise a conflict only if it affects the task.

## Finishing an authorised milestone

1. Summarise what changed. Record checks actually run, with counts; say "reported" for anything
   you did not run yourself.
2. If documentation edits are authorised, update [docs/PROJECT_CONTEXT.md](docs/PROJECT_CONTEXT.md):
   rewrite **Current status** and **Latest handover**, add one row to **Completed milestones**,
   add decisions with a one-line reason, update limitations. Replace outdated text; don't append
   a log. Otherwise propose the exact update in chat.
3. Change this file only when an enduring rule changes.
4. Prepare a commit and PR only when separately authorised, staging explicit paths.
5. Stop. Do not start the next milestone.
