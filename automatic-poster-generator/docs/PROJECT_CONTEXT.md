# Golden Era Posters: project context (handover)

Last updated: 20 December 2026. Permanent rules are in [../CLAUDE.md](../CLAUDE.md); this file is
the changing state. Update it at the end of each authorised milestone (see CLAUDE.md).

## 1. Current status and next permission required

- **Milestone 0 engineering is merged** (0A in PR #10; 0B and 0C in PR #11; this handover in
  PR #12). The family trial on real devices (section 9) is still outstanding.
- **Milestone 1A Stage A (mock-only) is approved by the owner** and committed on branch
  `poster-1a-mock` (from `origin/main` at `c193c32`; Stage A commit `8f95b46`), pushed, with
  **draft [PR #13](https://github.com/amanj6/GoldenEraProperties/pull/13) against `main`** (not merged).
- Authorised live AI spend: **USD 0**. Live OpenAI work is refused in code (`LIVE_AUTHORISED =
  False`); no key, upload, live request or pilot has happened.
- **Next permission needed:** separate decisions on (a) merging the draft PR, (b) the family
  trial, (c) the trusted-ledger prerequisite and Stage B, (d) any live USD 1 pilot (section 10).

## 2. Original product vision

A small, free-to-run app on the family's Windows laptop that prepares Facebook/Instagram posters
for Golden Era Properties: news-first ideas from Dubai property sources, branded posters, swipe
posts, short videos and developer-deal rebrands, reviewed by Granddad on phone or laptop and
posted by hand. It never invents facts and never posts automatically. See [README](../README.md)
and the [marketing playbook](MARKETING_PLAYBOOK.md). The free-only part has since evolved (section 10).

## 3. Business objectives and intended outcomes

1. Qualified Dubai real estate enquiries (buyers, investors, sellers, landlords, tenants), each
   traceable through reply words, verified contacts and post attribution.
2. Automated, consistent, professional marketing with minimal daily effort.

Supporting outcomes: Granddad can work independently; posts look professional and are factually
accurate; branding is always correct; spending stays inside fixed limits; later, analytics show
which posts produce leads.

## 4. Target users and everyday workflow

- **Granddad (daily):** Today → prepare or resume the Dubai-day list → tap a poster → review image,
  caption and every carousel slide → **Keep & next** or **Skip** (with **Back** and **Undo**) →
  one acknowledgement approves the eligible posts actually shown; held posts stay visible without
  blocking the rest. Opening a source alone is not verification. No compulsory editing.
- **Posting:** one post at a time. Laptop: Save to Downloads (ordered slides + `caption.txt`).
  Phone: download image or slides. Copy the matching caption, then post manually in Meta Business
  Suite. Mark as posted afterwards; the laptop confirms phone posting status.
- **Family (exceptions):** Help & settings → Family tools. Review held posts and new developer
  flyers: permission, dates, terms, permit details, agent contacts and QR codes, broker-only
  wording, caption. Cover or crop unsuitable content, correct the caption, keep the original.
  Edited or stale deals need fresh checks; verified current deals are reused, not duplicated.
- **Devices:** Dell Latitude 5400 and phones; laptop stays on for the first family trial. Phone
  away mode works with the laptop off.

Day-to-day detail: [USER_GUIDE.md](../USER_GUIDE.md).

## 5. Current application architecture

Python app (`app/`) with SQLite storage and a Pillow renderer (`app/render/`: layouts, palettes,
40 px footer, developer rebrand, `video.py`), news adapters (`app/news/`), the Today flow
(`app/today.py`), posts and approval (`app/posts.py`), backup/restore (`app/backup.py`), optional
Cloudflare backgrounds (`app/providers/`), a static web UI (`static/`), and phone away mode
(`app/sync.py`, `app/phone.py`, vendored Pyodide under `static/phone/`). Output is 1080 × 1350
portrait plus supported square formats. Code layout and environment variables: README section 11.

## 6. Repository structure and development environment

- One repository `amanj6/GoldenEraProperties`, one checkout `~/GoldenEraProperties`. This app is
  `automatic-poster-generator/`; the contract generator, website, logo and past posts are separate.
- Rules: [docs/development/workflow.md](../../docs/development/workflow.md). Private material
  lives in ignored `.local/`. No worktrees, sibling copies or nested repositories.
- **Observed 20 Dec 2026 (1A start):** `origin/main` at `c193c32` (PR #12 merge) contains PR #11
  merge `619a5b3`. Branch `poster-1a-mock` was created from it in this checkout; Stage A is
  committed and pushed there (draft PR). Local `main` is behind `origin/main`; verify the base before any new branch.
- Other people's uncommitted work exists in the checkout (contract generator edits, an untracked
  contract test, `Milestone0-evidence.zip`). Leave it alone.
- Claude Code sessions: start every marketing session in `automatic-poster-generator/` so
  CLAUDE.md and this file load. Older chats grouped as "gep" in the sidebar used the same folder.

## 7. Completed milestones and verification evidence

| Milestone | Outcome | Evidence |
|---|---|---|
| Consolidation | One checkout; redundant sibling folders retired; private recovery material in ignored `.local/`; contract work protected. Nothing to repeat. | Reported |
| 0A ([PR #10](https://github.com/amanj6/GoldenEraProperties/pull/10), merge `4947edf`) | R1 branding and 40 px footer ([notes](milestones/R1-footer.md)); R2 recovery, backups and history ([notes](milestones/R2-safety.md)); R3A essential output validation (`tests/test_r3a.py`). | PR reported 339 passing |
| 0B ([PR #11](https://github.com/amanj6/GoldenEraProperties/pull/11), merge `619a5b3`, tip `59e7be5`) | Three-tab flow, direct poster selection, Keep/Skip/Back/Undo, one batch approval, Saved posts statuses, Help & settings, phone and large-text layouts. Final fixes: family caption editing, approval bound to shown IDs and versions, retries of failed items only, stale exports and carousels need a fresh full review, changed deal files return to family review. The old API-only caption workaround is obsolete. | PR and the 0B chat reported 377 passed, 0 failed, 0 skipped (361 and 368 were interim) |
| 0C (same PR) | [Lovable feasibility desk note](0C-feasibility.md); no account, migration or deployment. | Desk study, prices unverified |
| 1A Stage A mocks (branch `poster-1a-mock`, draft PR against `main`, base `c193c32`) | Optional server-side OpenAI client (fail-closed), atomic ledger with USD 13.50 ceiling, protected USD 2 writing, cumulative image pacing and cumulative USD 1 pilot; Batch and standard image jobs (matched pair + one edit), structured copy fixture, persistent recovery, local fallback, isolated trial storage and renders; `scripts/openai_trial.py`. Synthetic mocks only. | Final run: full suite **449 passed, 0 failed, 0 skipped (6 min 25 s)** (377 existing + 72 in `tests/test_ai_1a.py`: 44 from the closeout, 25 review regression cases, 3 final Batch-fix cases); zero live calls |

No tests were re-run for this handover.

## 8. Important decisions (settled; don't reopen without new evidence)

- **One folder, isolated test data:** avoids lost work and keeps company data out of tests.
- **Three tabs for Granddad; advanced controls under Family tools:** daily use stays simple.
- **Approval binds to what was shown:** prevents approving content Granddad never saw.
- **Family review for developer flyers:** third-party contacts and broker-only offers must never
  reach customers, while authentic permit details stay.
- **Manual publishing via Meta Business Suite:** human control until stage 5 safeguards exist.
- **App code applies branding, contacts and footer:** never trusted to AI or uploaded artwork.
- **Local operation is always available:** the app works with no provider, account or network.
- **Lovable:** don't move the renderer; revisit only if the family trial shows a real gap.
- **R3B deferred:** its evidence work moved to 1B, research checks to 3 (section 13).
- **1A ledger and trial results live outside `data/`** (`config.ai_trial_dir()`, default
  `<secrets dir>/ai-trial`, override `GEP_AI_TRIAL_DIR`): backups and the phone snapshot copy the
  whole main database, and a restore could otherwise roll back or lose open reservations.
- **Live OpenAI is refused in code, not just by switches:** USD 0 is authorised, so even a key
  plus both switches sends nothing; a live pilot needs a reviewed code change.
- **Every 1A paid command uses the pilot envelope** and refuses when its cumulative USD 1 is used
  up; it can never switch to monthly authority to get round that limit. Every pilot charge and
  open reservation still counts exactly once inside the shared USD 13.50 monthly ceiling (and the
  writing protection); only daily image pacing is waived. Pilot image spend still counts in the
  month's pacing total for later ordinary images.
- **Open amounts count in the current month, settled amounts in the month they were settled
  (UTC):** each item is counted once across month boundaries.

## 9. Known limitations and outstanding real-world testing

Tests ran in a Mac browser simulation on synthetic data. Not yet confirmed: the physical Dell,
the phone, a real Meta draft paste and family usability. Away mode has automated coverage only.

**Pending family trial (not a milestone):**
1. On the phone, approve two posts, one a carousel.
2. On the Dell, retrieve them; check slide order and matching caption.
3. On the phone, copy the caption and paste into an **unpublished** Meta Business Suite draft.
4. Take one real developer deal through family correction and approval.

**1A limitations (mock-only):** prices, model IDs, Batch support for image edits, the edit input
format (data URL), usage fields and error codes come from the 20 Dec planning chat and are
**unverified**; the 12,000 output / 3,000 input image token figures are risk allowances, not
provider caps, and per quality are the same (high may need more). Text bounds use request byte
length (safe but generous). A Batch whose creation answer was lost and is not yet visible in the
listing becomes "lost" with its reservation unresolved; a later completion then needs manual
reconciliation (`reconcile`). Standard requests interrupted mid-call cannot be looked up and stay
unresolved. Local limits cannot guarantee OpenAI's bill (provider limits lag). No laptop UI was
added: status is via `scripts/openai_trial.py status`; `openai_enabled` is a laptop-only setting.
**Ledger sharing:** every command and browser session of one Windows user shares one ledger file
(`<secrets dir>/ai-trial/ledger.db`). A different Windows user, or a different `GEP_SECRETS_DIR` /
`GEP_AI_TRIAL_DIR`, gets a separate ledger. An unreadable ledger fails closed (an error, nothing
sent), but a missing or moved ledger is silently recreated empty by any ordinary command
(including `status`).

**Prerequisite before any live use (recorded, not built; no live enablement):** a missing or
moved ledger must never silently restore a live allowance, and checking that a file exists is not
enough because `status` can create an empty one. The future paid pilot needs a distinct,
deliberately initialised trusted ledger, isolated from mocks and bound to the chosen installation;
no ordinary command may auto-initialise a replacement, and other installations stay off. The
12,000 output / 3,000 reference image token figures are estimates of exposure, not enforceable
provider caps; where no defensible bound exists the request stays local. No relaxation and no new
paid tests.

**Review fixes (mock-only, 20 Dec 2026):** mock commands validate their resolved folders before
reading or changing anything and never run key commands; conflicting `--actual-usd`/`--unbilled`
are refused. Missing, negative, non-integer or inconsistent usage (including an edit without image
tokens) keeps the whole reservation unresolved; the ledger refuses negative amounts itself; zero
costs and overage freezes are kept. Only definite rejections (400/401/403/404/422 or an explicit
spend-limit signal) release a create; 408, 409, 425, generic 429 and 5xx stay reserved and are
recovered by metadata, never resubmitted. Explicit key/project/organisation spend-limit signals
freeze new work at submission, retrieval and in Batch error records (amounts kept, good lines
still imported); generic rate limits never freeze. The spend switch, freeze and job state are
rechecked immediately before any billable send; a job marked lost is revived once if its batch id
is confirmed (no second send or settlement; family reconciliations kept). A repeated request in
one batch is refused as a duplicate with full rollback. Final Batch fix: a spend-limit error
carried in a line's response body (including in the error file) and a spend-limit answer to a
cancellation also freeze new work; good lines are still imported once and ordinary rate limits
never freeze.

Documentation drift: the README was corrected in the 1A closeout (mock-only OpenAI, no fixed test
count); [Round 3 plan](ROUND3_RESEARCH_AND_PLAN.md) still assumes free-only. Sections 10–11 supersede.

## 10. Current and future AI strategy

- **Now:** 1A Stage A mock-only OpenAI integration is on `poster-1a-mock` (draft PR), off by
  default and refused live in code. Optional Cloudflare free-plan backgrounds (README section 8)
  remain, off unless configured.
- **Worked pilot plan (simulated authorised maxima from unverified prices):** standard generation
  USD 0.3613; Batch generation USD 0.18065; Batch edit USD 0.192465; copy fixture USD 0.021362;
  total USD 0.755777, inside the USD 1 pilot. Simulated mock actuals: USD 0.1251 / 0.06255 /
  0.06855 / 0.0044.
- **Worked pacing (simulated allowances, monthly envelope, 31-day month, test prompt):** Batch
  generation reserves USD 0.180380, standard 0.360760. Day 1 allows 11.50 × 1/31 = 0.370968:
  first Batch → 0.180380 committed; second → 0.360760 (0.010208 left); a third Batch is refused
  and **not reserved** (it would make 0.541140). Day 2 allows 0.741936: that third Batch, asked
  again, is reserved → 0.541140 (0.200796 left); a standard request is refused (would make
  0.901900). A pilot standard request is then reserved (pacing waived) → 0.901900 image
  committed, so ordinary images wait until pacing catches up (day 3 allows 1.112904).
- **Direction:** from free-only to optional, tightly budgeted AI, with local operation always
  available. AI only proposes ideas and artwork; approval, IDs, validation, reply words, contacts,
  evidence and deal terms stay in app code and human hands. Experimental output stays out of
  real posts, Today, Saved posts, downloads, photos, phone sync and backups until approved.
- **Credentials:** server-side on the laptop only, off by default, needing a laptop setting and an
  environment opt-in. No phone provider paths. Disabling spend must still allow reconciliation.
- **Batch preferred** for eligible advance image generation and non-urgent edits; standard calls
  only for deliberate comparisons or justified urgency. Later, a rolling ~48-hour image buffer
  for a 24-hour window, with facts and offers refreshed on the day of use. A late result falls
  back to an approved asset or local output without a second paid request.
- **Recovery:** stable job and item IDs, versioned de-duplication across repeat taps, concurrent
  sessions, restarts, laptop shutdown and ambiguous submissions; results matched by ID; lost job
  IDs recovered from metadata where supported; completed items counted even if unusable, expired
  or cancelled; a retrieval refusal is inconclusive. No automatic paid retries, duplicate
  settlement or regeneration for caption-only edits.
- **Model names, prices and compatibility** in earlier chats are historical and unverified.
  Recheck official documentation before any live decision; judge by verified availability, cost
  per usable result, phone legibility, factual accuracy and enquiry relevance.

## 11. Budget and expenditure safeguards (future requirements)

- USD 15 monthly OpenAI budget; USD 13.50 internal authorisation ceiling; USD 1.50 headroom.
- Protect the unspent part of USD 2 earmarked for writing, without double counting.
- A separately authorised manual pilot: USD 1 total, cumulative across commands, sessions,
  restarts and months. It is exempt from ordinary production pacing only. It remains subject to
  the USD 13.50 monthly internal ceiling, its own cumulative USD 1 limit and every other
  spending safeguard here.
- Estimates stay separate from authorisations. Reserve conservatively; count settled costs plus
  every outstanding reservation or unknown charge exactly once, including earlier months' pending
  batches. Billing month is separate from Dubai content dates. Keep cumulative image pacing and
  the first-day example requirement.
- On overage: record it in full, freeze new spend, reconcile safely. Clearing a freeze never
  erases liabilities or resets the pilot. Provider limits can lag, so a local allowance never
  guarantees the external bill.
- Cost estimates include instructions, schemas, input assets, outputs and reasoning. Earlier token
  figures were risk allowances; never lower them from a small pilot. If cost bounds can't be
  established, stay local.

## 12. Development roadmap (context only; an entry never starts work)

| Stage | Intent |
|---|---|
| 0 | Essential reliability, simplified interface, feasibility. **Merged.** |
| 1A | Optional OpenAI integration, spending controls, Batch, recovery, local fallback. **Stage A (mock-only) approved; draft PR open, not merged.** Any live pilot needs separate permission. |
| 1B | Essential factual verification and source safeguards; unsupported claims stay out of production. |
| 2 | Developer-deal intake and preparation first (proposed 2A/2B), then professional AI-assisted poster design, imagery and stronger calls to action (2C). See "Developer deals" below. |
| 3 | Automated Dubai news and project research, six daily posts, rolling advance preparation, broader verification. Scheduling begins here. |
| 4 | Hosted access and shared family use (Lovable subject to reassessment). |
| 5 | Automated scheduling and publishing behind approval safeguards. |
| 6 | Analytics, lead attribution and conversion optimisation. |
| 7 | AI avatar reels and video generation. |

**Six posts a day** is the eventual target (up to 186 in a 31-day month), e.g. Dubai news,
investor education, project spotlight, verified developer deal, area comparison or second deal,
trust-building carousel, avoiding repetition. Not a current capability or a reason to spend now.

**Developer deals (roadmap decision, 20 Dec 2026, updated the same day; documentation only, not
implemented in 1A):** genuine developer offers, from Uncle's direct developer relationships, are a
core source of qualified leads alongside regular marketing. Regular posts and Developer deals stay
in the same simple app (Today, Developer deals, Saved posts unchanged); Uncle and Granddad must each
be able to turn original material into accurate, branded posts independently.
- **Daily mix:** current, verified offers get prominent consideration in Today; news, upcoming
  projects, area comparisons, education and trust posts stay. Example only: 2–3 of up to six daily
  posts when enough distinct offers qualify. No minimum, no repeating an offer to fill space, no
  invented availability; a held deal never blocks the rest of Today.
- **Intake:** one “Add deal” action groups phone or laptop uploads for one offer (photos, flyers,
  screenshots, PDFs, optional pasted WhatsApp text), autosaved as a resumable draft. Direct upload
  first; one monitored laptop folder after a successful trial; WhatsApp intake much later; all
  reuse the same draft flow.
- **Faithful preparation:** keep the originals; AI extracts and drafts only from supplied facts;
  conflicting prices, payment terms, dates or unclear provenance go to family review. Authorised
  visuals and required disclosures kept; private broker instructions and other agents' contacts
  never reach the customer export; the app applies the genuine logo, footer and reply keyword.
- **QR per advertisement:** “Add QR code”, “QR code not required” (only by a person who has
  confirmed the exemption; never inferred from a missing code) or “Not sure – leave for family”.
  Permit/marketing codes stay distinct from referral and WhatsApp contact codes; confirm the code's
  purpose and match to the offer; place the original public code locally and check the export
  scans. A required or uncertain code blocks approval and publication; never expose a private
  access code; a valid exemption leaves no blank box and triggers no paid regeneration.
- **Human approval:** final artwork and matching caption shown together; existing family checks
  kept; material changes need fresh review; adding a QR never publishes.
- **Proposed order (recommendation within stages 1B–3 above, not a new roadmap):** 1B verify claims
  against source material and set QR rules from a real authorised example; 2A direct uploads,
  material analysis and branded drafts; 2B QR handling, family review and approval before the deal
  workflow is released; 2C regular-post design, imagery and layout; 3 onward eligible deals join
  daily selection. Existing release safeguards apply throughout: the USD 15 monthly marketing
  budget and USD 13.50 internal ceiling; the proposed USD 1 pilot needs separate approval and
  counts towards that ceiling.
- **Milestone 2 acceptance:** Uncle and Granddad can each add a deal, leave, resume, resolve the QR
  decision and find the correct approved poster and caption without technical help; separately,
  an unresolved deal stays on hold while regular posts proceed normally.

**AI keys and budgets across Golden Era apps (architecture note, 20 Dec 2026; planned only, no
1A work):** marketing's OpenAI integration stays in this app; mocks need no key, and 1A adds no
shared service, screens, migration or acceptance criteria.
- **While the apps are separate:** only once the live pilot is approved, marketing uses its own
  dedicated key in its private backend. Each other app that gains paid AI gets its own backend key
  under the same OpenAI organisation, with an explicitly agreed allowance. The marketing key is
  never copied to another app, browser, phone or repository. The owner plans to raise the total
  budget as apps are added; no new amount is approved and marketing keeps its allocation.
- **When the apps combine:** AI requests, credentials, usage reporting and spending decisions move
  to the combined backend (separate keys per module where useful), reusing the marketing client,
  Batch handling and budget logic where practical; copywriting, rendering, approvals and local
  fallback stay in marketing. Move one module at a time; one ledger checks the overall limit and
  the module allowance in the same transaction before submission; outstanding Batch jobs are
  reconciled or their IDs and reservations transferred before switching; unresolved charges stay
  reserved; each request counts once and only one system can authorise new spend per module.

## 13. Deferred features and reasons

- **R3B as its own milestone:** overlapped with AI work; essentials go to 1B and 3.
- **Hosting / Lovable (stage 4):** renderer can't run in its environment; adds cost and sign-in.
- **Scheduling and auto-publishing (3 and 5):** human approval safeguards must exist first.
- **Not planned:** new footer experiments, sync overhaul, backend rewrite, expanding generator
  features that AI may replace. Low value for the two objectives.

## 14. Latest handover and next authorised decision

20 Dec 2026: the owner authorised 1A mock-only implementation on `poster-1a-mock` (base
`origin/main` `c193c32`). After the closeout, a focused correction pass (25 regression cases) and
a final Batch fix (3 cases: spend limits in error-file response bodies and on cancellation), the
owner approved Stage A. Full suite 449 passed, 0 failed, 0 skipped (6 min 25 s); zero live calls,
no key, no spend; `LIVE_AUTHORISED = False`. The 16 reviewed files were committed on
`poster-1a-mock` (`8f95b46`), pushed, and opened as draft PR #13 against `main` (not merged); a
confirming re-run before the final handover commit again gave 449 passed, 0 failed (6 min 17 s). Models, prices,
reservations, the pilot limit, pacing, fallback and the UI are unchanged. Still pending: the
trusted live ledger (section 9), any paid authorisation, Stage B, and the family trial. Sessions in
this folder are read-only unless the owner says otherwise.

References: [USER_GUIDE](../USER_GUIDE.md) · [README](../README.md) ·
[Workflow](../../docs/development/workflow.md) · [Playbook](MARKETING_PLAYBOOK.md) ·
[Round 3 plan (historical)](ROUND3_RESEARCH_AND_PLAN.md) · [0C note](0C-feasibility.md) ·
[R1](milestones/R1-footer.md) · [R2](milestones/R2-safety.md)
