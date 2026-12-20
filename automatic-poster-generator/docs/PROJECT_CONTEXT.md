# Golden Era Posters: project context (handover)

Last updated: 20 December 2026. Permanent rules are in [../CLAUDE.md](../CLAUDE.md); this file is
the changing state. Update it at the end of each authorised milestone (see CLAUDE.md).

## 1. Current status and next permission required

- **Milestone 0 engineering is merged** (0A in PR #10; 0B and 0C in PR #11). The family trial on
  real devices (section 9) is still outstanding.
- **Milestone 1A is paused. Nothing is authorised.** Authorised live AI spend: **USD 0**.
- An older Milestone 1 chat drafted a 1A plan and is still waiting for plan approval. That plan
  and its earlier "mock approval" note are **historical**; they do not authorise 1A.
- **Next permission needed:** an explicit owner decision to (a) run the family trial, or (b)
  start 1A as isolated synthetic mocks only. Neither is approved.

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
- **Observed 20 Dec 2026:** branch `poster-0b-ui` at `59e7be5` (the PR #11 tip). Its code is
  identical to merge commit `619a5b3`, but the merge commits are not on this branch and local
  `main` stops at PR #9. Verify the base before any future branch.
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

## 9. Known limitations and outstanding real-world testing

Tests ran in a Mac browser simulation on synthetic data. Not yet confirmed: the physical Dell,
the phone, a real Meta draft paste and family usability. Away mode has automated coverage only.

**Pending family trial (not a milestone):**
1. On the phone, approve two posts, one a carousel.
2. On the Dell, retrieve them; check slide order and matching caption.
3. On the phone, copy the caption and paste into an **unpublished** Meta Business Suite draft.
4. Take one real developer deal through family correction and approval.

Documentation drift (fix when docs are next in scope): README says "Free to run… no OpenAI key"
and "121 tests"; [Round 3 plan](ROUND3_RESEARCH_AND_PLAN.md) assumes free-only. Sections 10–11 supersede.

## 10. Current and future AI strategy

- **Now:** no OpenAI integration. Optional Cloudflare free-plan backgrounds (README section 8)
  remain, off unless configured.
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
| 1A | Optional OpenAI integration, spending controls, Batch, recovery, local fallback. **Paused.** First authorised step would be isolated synthetic mocks; any live pilot needs separate permission. |
| 1B | Essential factual verification and source safeguards; unsupported claims stay out of production. |
| 2 | Professional AI-assisted poster design, imagery, developer artwork help, stronger calls to action. |
| 3 | Automated Dubai news and project research, six daily posts, rolling advance preparation, broader verification. Scheduling begins here. |
| 4 | Hosted access and shared family use (Lovable subject to reassessment). |
| 5 | Automated scheduling and publishing behind approval safeguards. |
| 6 | Analytics, lead attribution and conversion optimisation. |
| 7 | AI avatar reels and video generation. |

**Six posts a day** is the eventual target (up to 186 in a 31-day month), e.g. Dubai news,
investor education, project spotlight, verified developer deal, area comparison or second deal,
trust-building carousel, avoiding repetition. Not a current capability or a reason to spend now.

**1A start conditions (when authorised):** isolated synthetic mocks only; no live request,
validation, upload, payment or credential use; even dummy keys with both live switches on must
make no network traffic. Verify the intended 0B base first, then use a `poster-1a-mock` branch in
this checkout. Comparison candidates: one same-brief standard vs Batch mock, one synthetic Batch
edit, one structured copy fixture from approved facts.

## 13. Deferred features and reasons

- **R3B as its own milestone:** overlapped with AI work; essentials go to 1B and 3.
- **Hosting / Lovable (stage 4):** renderer can't run in its environment; adds cost and sign-in.
- **Scheduling and auto-publishing (3 and 5):** human approval safeguards must exist first.
- **Not planned:** new footer experiments, sync overhaul, backend rewrite, expanding generator
  features that AI may replace. Low value for the two objectives.

## 14. Latest handover and next authorised decision

20 Dec 2026: Milestone 0 merged; this documentation set created (CLAUDE.md + this file).
Nothing else is in progress. Next decision for the owner: run the family trial, or authorise a
1A mock-only start. Until then, sessions in this folder are read-only unless the owner says
otherwise.

References: [USER_GUIDE](../USER_GUIDE.md) · [README](../README.md) ·
[Workflow](../../docs/development/workflow.md) · [Playbook](MARKETING_PLAYBOOK.md) ·
[Round 3 plan (historical)](ROUND3_RESEARCH_AND_PLAN.md) · [0C note](0C-feasibility.md) ·
[R1](milestones/R1-footer.md) · [R2](milestones/R2-safety.md)
