# Golden Era Posters: project context (handover)

Last updated: 25 December 2026. Permanent rules are in [../CLAUDE.md](../CLAUDE.md); this file is
the changing state. Update it at the end of each authorised milestone (see CLAUDE.md).

## 1. Current status and next permission required

- **Milestone 0 engineering is merged** (0A in PR #10; 0B and 0C in PR #11; this handover in
  PR #12). The family trial on real devices (section 9) is still outstanding.
- **Milestone 1A Stage A (mock-only) is merged:** [PR #13](https://github.com/amanj6/GoldenEraProperties/pull/13)
  was squash-merged into `main` at `7345401` (20 Dec 2026).
- **1A Stage B1 (offline live readiness, mock-only) is merged:** [PR #14](https://github.com/amanj6/GoldenEraProperties/pull/14)
  was squash-merged into `main` at `fea9480`.
- **Milestone 1B (marketing safeguards) is complete on `poster-1b-safeguards`** (from
  `fea9480`): exact-content approval, claims and sources, offer expiry, a simpler Today, and a
  focused closeout, in [PR #15](https://github.com/amanj6/GoldenEraProperties/pull/15).
  `1a8fec0` corrects four defects found by the independent review; the final correction after it binds
  approval to the contact details that were seen (section 14). Independent review passed; on 22 Dec 2026 the
  owner authorised its squash merge into `main`; it is merged at `abd5b3a`.
- **Milestone 2A, first increment (single-flyer approval, off by default) is merged:**
  [PR #16](https://github.com/amanj6/GoldenEraProperties/pull/16), merged into `main` at `ab7b4ce` on 22 Dec 2026.
- **Milestone 2A, Stage 1a (offline foundation for reading a flyer, off by default) is merged:**
  [PR #17](https://github.com/amanj6/GoldenEraProperties/pull/17), squash-merged into `main` at `df8d144` on 22 Dec 2026.
- **Milestone 2A, OpenAI flyer reading, offline half (off by default, live refused) is merged:**
  [PR #18](https://github.com/amanj6/GoldenEraProperties/pull/18), squash-merged into `main` at `447f446` on 23 Dec 2026.
  **The delivered app still cannot read a flyer:** live work is refused in code, and the amounts for flyers are separately
  marked unapproved (`READING_APPROVED = False`). A live reading is not authorised.
- **Milestone 2B (our own advert permits, their QR code and the clean advert; off by default) is merged:**
  [PR #19](https://github.com/amanj6/GoldenEraProperties/pull/19), squash-merged into `main` at `82589c6` on 23 Dec 2026. It cannot be used
  for public adverts yet: see the release gates in section 9.
- **Milestone 2C (hybrid creative design), steps C0 to C4 (off by default) is merged:**
  [PR #20](https://github.com/amanj6/GoldenEraProperties/pull/20), squash-merged into `main` at `97a980b` on 23 Dec 2026. Finished: the free local
  designs, the deal and regular-post choices, and every safeguard. Only shown with stand-ins: AI artwork, AI design suggestions and contact clean-up. No AI
  picture has ever been made, so nothing is known about its quality. **C5, the paid pilot, is not authorised.** All 2A, 2B and 2C switches stay off.
- **Regulatory safeguards correction (classification correction included) is merged:** [PR #21](https://github.com/amanj6/GoldenEraProperties/pull/21), squash-merged into `main` at `eba694c` on 24 Dec 2026. Property adverts can
  no longer get round the permit rule through a switch, an older route, a copy or an ordinary post. **Consequence: with the switches off, no developer deal,
  post about a deal's project, services advert or listing of ours can be approved, copied, saved or newly posted.** Unchanged guides and fetched news go on as before;
  anything a person types or changes needs one answer first: what is this post for?
- **Readiness for the first token count, Change A (offline corrections) is merged:** [PR #22](https://github.com/amanj6/GoldenEraProperties/pull/22), squash-merged into `main` at `b4cd21a` on 24 Dec 2026.
  **Not ready to send:** still needed are the check of OpenAI's official pages, the owner's decisions and Change B (section 14). Every lock and switch stays off.
- **Creative artwork readiness (offline corrections, ledger privacy correction included) is merged:** [PR #23](https://github.com/amanj6/GoldenEraProperties/pull/23), squash-merged into `main` at `fc5f50b` on 24 Dec 2026. One artwork can now be approved exactly, sent once, recovered,
  settled, accepted by a person, used in a guide and reused, all shown with synthetic data only. **Not ready to send:** see *Before C5* in section 14. No AI picture has ever been made.
- **Development efficiency, stages 1 and 2, is merged:** [PR #24](https://github.com/amanj6/GoldenEraProperties/pull/24), squash-merged into `main` at `d67d1d7` on 25 Dec 2026, independently verified. Testing policy,
  specialist policy, the six versioned specialist definitions and a shared test runner. No app file changed. **The runner's complete acceptance run is done (25 Dec 2026):** the full suite of the QR-only correction below agreed with the reviewed list, so later full runs are compared with that run.
- **QR-only permit correction (25 Dec 2026): built on `d67d1d7` on the branch `poster-2b-qr-only`, independently accepted for commit and a draft PR; merging is a separate decision.** The permit's QR code is the only
  permit file a person adds (sections 7, 8 and 14). Every switch stays off and the release gates in section 9 are unchanged.
- **Still outstanding from 2A: one genuine flyer reading** (conditions in section 14). No model has read a real flyer.
- Authorised live AI spend: **USD 0**. Live OpenAI work is refused in code (`LIVE_AUTHORISED =
  False`); no key, upload, live request or pilot has happened.
- **Next permission needed:** separate decisions on (a) the merge of the QR-only permit correction after independent PR review, then the private demonstration and, after it, Milestone 2D,
  (b) installing the tested QR reader package on the Dell, (c) the family trial, (d) the genuine 2A reading, (e) C5, (f) resuming the private
  1A B2 experiment (paused), (g) any live spend.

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

- **Daily review:** Today shows only posts that are ready to look at → tap a poster → review image,
  caption and every carousel slide → **Keep & next** or **Skip** (with **Back** and **Undo**) →
  one acknowledgement approves the eligible posts actually shown. Unfinished drafts wait in
  Developer deals or Saved posts, outside Today's count. No compulsory editing.
- **Posting:** one post at a time. Laptop: Save to Downloads (ordered slides + `caption.txt`).
  Phone: download image or slides. Copy the matching caption, then post manually in Meta Business
  Suite. Mark as posted afterwards; the laptop confirms phone posting status.
- **Finishing a held post:** Granddad or Uncle can do every check and approve personally; no
  separate relative is needed. One screen names what is missing (**Check price and contacts**,
  **Confirm expiry**, **Add source**, **Fix the wording**…), shows the original or source, the
  caption and the ticks, then returns the post to Today once, unapproved. Edited or stale deals need
  fresh checks; current checked deals are reused, not duplicated.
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
  merge `619a5b3`. Stage A was merged as `7345401` (PR #13) and B1 as `fea9480` (PR #14).
  1B was built on `poster-1b-safeguards`, created from `fea9480` (PR #15). Verify the base before any new branch.
- Other people's uncommitted work exists in the checkout (contract generator edits, an untracked
  contract test, `Milestone0-evidence.zip`). Leave it alone.
- **Outstanding: `Milestone0-evidence.zip` could not be found on 24 Dec 2026** (checkout, `.local/`, Downloads and Trash searched by name). Its location is unknown; do not delete, recreate or replace it. The owner is to say where it is.
- Claude Code sessions: start every marketing session in `automatic-poster-generator/` so
  CLAUDE.md and this file load. Older chats grouped as "gep" in the sidebar used the same folder.

## 7. Completed milestones and verification evidence

| Milestone | Outcome | Evidence |
|---|---|---|
| Consolidation | One checkout; redundant sibling folders retired; private recovery material in ignored `.local/`; contract work protected. Nothing to repeat. | Reported |
| 0A ([PR #10](https://github.com/amanj6/GoldenEraProperties/pull/10), merge `4947edf`) | R1 branding and 40 px footer ([notes](milestones/R1-footer.md)); R2 recovery, backups and history ([notes](milestones/R2-safety.md)); R3A essential output validation (`tests/test_r3a.py`). | PR reported 339 passing |
| 0B ([PR #11](https://github.com/amanj6/GoldenEraProperties/pull/11), merge `619a5b3`, tip `59e7be5`) | Three-tab flow, direct poster selection, Keep/Skip/Back/Undo, one batch approval, Saved posts statuses, Help & settings, phone and large-text layouts. Final fixes: family caption editing, approval bound to shown IDs and versions, retries of failed items only, stale exports and carousels need a fresh full review, changed deal files return to family review. The old API-only caption workaround is obsolete. | PR and the 0B chat reported 377 passed, 0 failed, 0 skipped (361 and 368 were interim) |
| 0C (same PR) | [Lovable feasibility desk note](0C-feasibility.md); no account, migration or deployment. | Desk study, prices unverified |
| 1A Stage A mocks ([PR #13](https://github.com/amanj6/GoldenEraProperties/pull/13), squash `7345401`) | Optional server-side OpenAI client (fail-closed), atomic ledger with USD 13.50 ceiling, protected USD 2 writing, cumulative image pacing and cumulative USD 1 pilot; Batch and standard image jobs (matched pair + one edit), structured copy fixture, persistent recovery, local fallback, isolated trial storage and renders; `scripts/openai_trial.py`. Synthetic mocks only. | Final run: full suite **449 passed, 0 failed, 0 skipped (6 min 25 s)** (377 existing + 72 in `tests/test_ai_1a.py`: 44 from the closeout, 25 review regression cases, 3 final Batch-fix cases); zero live calls |
| 1A Stage B1 readiness ([PR #14](https://github.com/amanj6/GoldenEraProperties/pull/14), squash `fea9480`) | Trusted live ledger and installation identity (no silent creation), approval-list gate bound to that identity, exact-subset checks, one open pilot request, dispatch-attempt record, recovery-only clients, `live-on`/`live-off`, offline `preflight`, two billing codes that freeze. Review corrections: ledger structure check (no repair), checks and attempt record in one transaction, exact approval rechecked before upload and dispatch, one attempt per approved operation, unpriced cache writes stay unresolved, truthful preflight. Mock-only; B2 blocked. | B1 commit: full suite 489 passed. Corrections: **511 passed, 0 failed, 0 skipped** (489 + 22 new cases; 21 of the 22 fail on `16b59fd`); zero live calls |
| 1B marketing safeguards ([PR #15](https://github.com/amanj6/GoldenEraProperties/pull/15), from `fea9480`) | One server rule for approval, Today, retries, reuse and every hand-over, bound to the exact content; missing permit QR picture blocks approval; caption copy rechecked when pressed; no-risk promises blocked; specific claims compared with real material; offer expiry on the Dubai clock with renewal from current terms; Today counts only reviewable posts. | Run 22 Dec 2026: unmodified base 511 passed; with 1B 614 passed; after the review corrections 669 passed; with the final contact corrections **751 tests, 0 failed** (240 new in `tests/test_1b_*.py`; 41 of 55 correction cases fail on `974b59d` and 68 of 79 contact cases on `1a8fec0`, all 3 caption preview cases on `e343c53`, the rest are controls; run as six parallel isolated processes). Browser checks at laptop and emulated phone width on synthetic data. Taps for five ordinary posts 12 → 12; for finishing and approving a held deal 15 → 14, including the new expiry question |
| 2A first increment: single-flyer approval ([PR #16](https://github.com/amanj6/GoldenEraProperties/pull/16), merge `ab7b4ce`; off by default, `GEP_SINGLE_FLYER_DEALS=1`) | One screen compares, checks and approves a one-picture deal; four ticks, expiry, permit and a visible statement; app-only mark on post and flyer; doubts saved apart from approval; usual steps kept for older, ended, changed or switched-off deals. | Run 22 Dec 2026, switch off: full suite **820 passed, 0 failed, 0 skipped** (751 existing, unchanged, + 69 in `tests/test_2a_single_flyer.py`, which turn the switch on themselves). Browser checks at laptop and emulated phone width with the largest text, synthetic flyers: 9 presses for a clean deal, not counting two taps into the name fields, typing and choosing the file; downloaded picture, copied caption and `caption.txt` match (line ending aside). One independent correctness check of pasted code: one defect fixed, one possible dead end closed. Closeout probes then found two defects already in 1B, both fixed for older deals too: posts made from an unresolved deal, and an original swapped after its check. Zero provider traffic. External-review corrections (22 Dec): deleted posts and lost permit doubts; **855 tests** with 35 new, run offline on the final commit as parallel isolated parts (result in PR #16); both rechecked through the real screens |
| 2A Stage 1a: offline flyer-reading foundation ([PR #17](https://github.com/amanj6/GoldenEraProperties/pull/17), squash `df8d144`; off by default, needs `GEP_FLYER_READING=1` as well) | Optional details (location, price, payment plan, offer, conditions) kept as printed; caption made from them; caption and details must agree. Provider-neutral request, strict answer check and covered, metadata-free picture (`app/flyer_reading.py`, `app/content/deal_facts.py`). One reading per upload, late answers discarded, what was noticed holds the deal until a person answers it. `READER` is None. | Run 22 Dec 2026: full suite after the review corrections, switches off, isolated parallel parts: **1,165 passed, 0 failed, 0 skipped** (the 855 existing, unchanged, + 310 in `tests/test_2a_facts.py` and `tests/test_2a_reading.py`; before the corrections 1,048); twelve corrected rules removed one at a time in throwaway copies were each noticed. Browser journeys on synthetic flyers at laptop width and emulated phone width with the largest text (26 px). Correctness and safety reviewers saw sanitised excerpts only; their confirmed findings were fixed with tests. Zero provider traffic, ledger untouched |
| 2A OpenAI flyer reading, offline half ([PR #18](https://github.com/amanj6/GoldenEraProperties/pull/18), squash `447f446`; off by default, live refused) | `app/flyer_openai.py`: count, then one reading, from the command window only; same picture file shown, counted and read; hash-only ledger record, private request and answer files, recovery that never sends, private-file deletion. Suggestions arrive on the normal deal screen. | Run 23 Dec 2026, switches off, isolated parallel parts: after the corrections **1,312 passed, 0 failed, 0 skipped** (1,165 existing, one expectation changed with the picture format, + 80 in `tests/test_2a_openai.py`, 29 in `tests/test_2a_private_files.py` and 38 in `tests/test_2a_recovery.py`); 30 rules broken one at a time in throwaway copies were each noticed. Command window and app run together on synthetic flyers, checked at laptop and emulated phone width with the largest text. Correctness and safety reviewers saw sanitised descriptions; confirmed findings fixed with tests. Zero provider traffic; private ledger not opened |
| 2B own permits, QR code, clean advert ([PR #19](https://github.com/amanj6/GoldenEraProperties/pull/19), squash `82589c6`; off by default, needs `GEP_SINGLE_FLYER_DEALS=1` and `GEP_DEAL_PERMITS=1`) | `app/permits.py` (saved permits, the three choices, the one rule), `app/permit_qr.py` (reading and drawing the code), a strip above the footer and one fixed clean design in `app/render/developer.py`, a permit page. The saved picture is read back before it counts as approved. | Run 23 Dec 2026, switches off, isolated parallel parts: **1,507 passed, 0 failed, 0 skipped** (the 1,312 existing, unchanged, + 118 in `tests/test_2b_permits.py` with a stand-in QR reader and 77 in `tests/test_2b_real_reader.py` with the real one); 42 + 24 safeguards broken one at a time in throwaway copies were each noticed. Browser journeys with a sample permit at laptop and emulated phone width with the largest text. macOS's own detectors read the drawn codes. One specialist saw sanitised pseudocode; its findings were fixed with tests. Zero provider traffic |
| 2C hybrid creative design, C0 to C4 ([PR #20](https://github.com/amanj6/GoldenEraProperties/pull/20), squash `97a980b`; off by default, needs `GEP_CREATIVE_DESIGN=1`; the deal designs need both 2B switches too) | `app/render/deal_design.py` (layouts, palettes, patterns, frames and the check of the finished advert), `app/creative.py` (suggestion, choices, artwork library, the one artwork rule), `app/creative_ai.py` and `app/creative_box.py` (offline requests, private answers), `app/cleanup.py` and `app/cleanup_ai.py` (one marked area). | Run 23 Dec 2026, switches off, 57 isolated parallel parts: 1,681 tests (the 1,507 existing, unchanged, + 174 in `tests/test_2c_*.py`). 1,680 passed and 1 failed (a new test's own picture was wrong; corrected). After the privacy correction: **1,803 passed, 0 failed, 0 skipped** (1,681 + 122 in `tests/test_2c_private.py`, 95 isolated parts). 51 + 27 rules broken one at a time in throwaway copies were each noticed. Browser journeys on synthetic data at laptop and emulated phone width: both deal routes, a regular post, the artwork page and clean-up. Two specialists (gep-safety; gep-correctness for the correction) saw sanitised descriptions; confirmed findings fixed with tests. Zero provider traffic; private ledger not opened |
| Regulatory safeguards correction ([PR #21](https://github.com/amanj6/GoldenEraProperties/pull/21), squash `eba694c`) | One permit rule for every property advert; three saved answers; eight items checked on the saved picture (`app/render/proof.py`); what each post is for (`app/content/purpose.py`); fixed company name (`app/company.py`). | Run 23 Dec 2026, switches off, 96 isolated parallel parts: 2,255 tests, 455 of them new in `tests/test_reg_*.py`. 2,252 passed and 3 failed on outdated expectations; those were corrected and their three files rerun (140 passed), with no app change after the full run. 18 ways round the rule reproduced first; 40 rules broken one at a time in throwaway copies were each noticed. Browser checks on synthetic data at laptop and emulated phone width, partly with the largest text. Classification correction, 24 Dec 2026: 2,386 tests in 128 parts, 586 of them in `tests/test_reg_*.py`; 2,385 passed and 1 failed on an outdated phone test script, corrected and its file rerun (passed), no app change after the full run; 13 further rules broken one at a time (12 noticed at once, the last after one added example). Zero provider traffic; private ledger not opened |
| 2A readiness, Change A ([PR #22](https://github.com/amanj6/GoldenEraProperties/pull/22), squash `b4cd21a`) | `ledger-identity`; `count-recover`; preflight for one named request, with readiness and permission apart (`app/ai_preflight.py`); looking that changes no byte (`app/readonly.py`); which of our own fields was refused; a mark while a window can still send. | Run 24 Dec 2026, switches off, 56 isolated parallel parts: **2,496 passed, 0 failed, 0 skipped** (the 2,386 existing + the new ones; one shared test helper and one existing test changed for the new note rule); 110 new in `tests/test_2a_readiness.py`; first run on the unmodified app, where 96 of the first 100 failed. 33 rules broken one at a time in throwaway copies were each noticed. One specialist (gep-safety) saw sanitised descriptions; its confirmed findings were fixed with tests. Zero provider traffic; private ledger, key and B2 not opened |
| 2C creative artwork readiness ([PR #23](https://github.com/amanj6/GoldenEraProperties/pull/23), squash `fc5f50b`) | `art-approval` (exact entry, opens nothing); every condition and `CREATIVE_APPROVED` asked again directly before sending; the sending mark also for artwork; recovery apart from spending (`art-recover`, `--retrieve`, `--by-hand`, `--look-again`; `RETRIEVAL_IDENTITY`); one artwork, one request; looking at the ledger changes nothing; decisions only in the right data folder. | **Full regression, before the ledger privacy correction:** run 24 Dec 2026, switches off, 84 isolated parts, seven at once: **2,635 passed, 0 failed, 11 skipped** (2,646 tests: the 2,496 existing, unchanged, + 150 new in `tests/test_2c_readiness.py`; the skips are standard requests, which have no upload step). Two more tests were added afterwards and only that file rerun (141 passed, 11 skipped); no app change after the full run. On the unmodified app 87 of the 139 applicable new tests fail. 46 rules broken one at a time in complete throwaway copies were noticed: 42 in the main run, the other four after direct tests for them were added. One specialist (gep-safety) saw sanitised excerpts; its one confirmed gap was fixed with tests first. **Afterwards, targeted tests only:** the external review found that an unsafe ledger file could be opened; corrected in `app/ai_budget.py`, the only app file changed after the full run. The 11 test files that use the ledger: 873 passed, 9 failed, 11 skipped, because two older test files imitated another user for the whole process; that imitation was corrected and the four affected files rerun: 370 passed, 0 failed, 11 skipped. 14 further rules broken and noticed. Zero provider traffic; private ledger, key and B2 not opened |
| Development efficiency, stages 1 and 2 ([PR #24](https://github.com/amanj6/GoldenEraProperties/pull/24), squash `d67d1d7`) | `docs/testing-policy.md`, `docs/specialists.md`, `.claude/agents/` (unchanged files), `scripts/run_tests.py`. | Targeted runs only, with the runner itself, 25 Dec 2026: runner tests, whole Data group and `test_ai_1a.py`: **341 passed, 0 failed, 0 skipped** (39 new in `tests/test_runner.py`). 29 of its counting, lock, disk and deletion rules broken one at a time in throwaway copies: 26 noticed at once, the other three after their tests were completed. Two specialists (gep-architecture, gep-testing) saw descriptions; seven confirmed gaps fixed with tests. **No full suite was run.** Safety correction of stage 2, same day: runner tests **141 passed, 0 failed, 0 skipped** on the final files (81 of the first 133 cases failed on the reviewed runner); `test_2c_readiness.py` with the same runner: 181 passed, 11 recognised skips. 50 corrected rules broken one at a time: 48 noticed at once, the other two after their tests were strengthened. gep-architecture saw a description; three findings confirmed and one partly, fixed with tests. Completion correction, same day: intact records of a crashed or stopped part no longer allow its data to be deleted; 33 of 37 new cases failed before it; runner tests **178 passed, 0 failed, 0 skipped**; 21 mutations of this rule, 20 noticed, the other is covered by a second check. The first full suite through the runner is the one in the next row. |
| QR-only permit correction (built 25 Dec 2026, independently accepted for commit and draft PR; not merged) | `app/permits.py`, `app/content/checks.py`, `app/deals.py`, `app/posts.py`, the permit and deal screens. No table, package or switch changed. | Run 25 Dec 2026 with the shared runner, switches off, 30 isolated parts: **2,925 passed, 0 failed, 11 recognised skips** (2,936 tests: the accepted 2,866, none lost, + 70 new in `tests/test_reg_permits.py`). 51 of the first 69 new tests failed on the unmodified app, the rest are controls. An earlier full run the same day passed 2,924 and failed one inventory test, because the new tests were then in a file of their own; they were moved, no app file changed. Expectations about the document and the scan were changed in five older tests and two shared helpers. 31 rules broken one at a time in throwaway copies: 30 noticed at once, the last after one more test. Browser checks on synthetic data at laptop and emulated phone width with the largest text. One specialist (gep-correctness) saw sanitised excerpts: no way round the rule found; two wording points corrected. Zero provider traffic; private ledger, key and B2 not opened. **After that full run** only the accepted test list, the number one runner test expects and documents changed: checked with a fresh collection and the runner's own tests (178 passed), not with another full run. So the full pass belongs to source fingerprint `49161b29a5e72d9d`, and the committed version, `c55b657964ec9eda`, has that pass plus these focused checks |

## 8. Important decisions (settled; don't reopen without new evidence)

- **One folder, isolated test data:** avoids lost work and keeps company data out of tests.
- **Three tabs for Granddad; advanced controls under Family tools:** daily use stays simple.
- **Approval binds to what was shown:** prevents approving content Granddad never saw.
- **A person checks every developer flyer against its original:** third-party contacts and
  broker-only offers must never reach customers, while authentic permit details stay. Since 1B that
  person may be Granddad or Uncle; a separate relative is never required (owner's decision, 22 Dec).
- **Clearance belongs to exact content (1B):** `posts.clearance_hold` is the only rule and is asked
  again at each approval and hand-over; app-made caption lines do not undo it; Posted is never gated.
- **Missing material cannot be ticked away (1B):** a claim needs a source link or developer original.
- **Offer end is an answer, never an assumption (1B):** no scheduler; the Dubai clock is read when it
  matters. AI spending dates stay on UTC.
- **A deal needs its project and developer established against the original (2A, owner's decision):** a
  typed name alone is not enough and the app never claims to have read the picture; without them it stays in
  To finish. A missing price is fine.
- **Four separate confirmations on the deal screen (2A, owner's decision):** facts match, nothing private
  left, offer current, permission; expiry and permit stay separate questions. No second review in Today.
- **The deal rule travels with the post and its flyer, not the switch (2A):** so an edit, a copy, an old
  screen or switching off cannot clear a deal; the switch is an environment flag, never a setting.
- **A post made from a deal follows that deal (22 Dec 2026, every developer deal, switch on or off):** a teaser or
  its copy cannot be approved or handed over while the deal is unfinished, changed, removed, missing or ended,
  and needs its own new check afterwards. Educational companions and Posted history are unaffected.
- **Approval compares the original again (22 Dec 2026, every developer deal):** the check records exactly which files
  were compared; a missing or replaced one needs a new check, in Today and individually.
- **Nothing in Deleted can be approved, copied, saved, made into a video or newly marked as posted (22 Dec 2026, every
  post, switch on or off):** the two shared gates refuse it. Restoring changes the item for every check or approval page
  opened before (`review.restored` and the version), while approved files stay usable. Posted history is unaffected. If the
  phone approved something deleted (or deleted and restored) meanwhile on the laptop, its words come back as a draft copy, not Ready.
- **Every save on the deal screen carries a permit “Not sure”, never a yes (22 Dec 2026).**
- **A deal's details are printed wording, never numbers the app worked out (Stage 1a):** a currency, “from” or footnote
  cannot get lost. Doubt, two different values or unread small print means leaving the detail out and saying so.
- **A reading only suggests (Stage 1a):** it fills empty boxes, never replaces typed words, and never answers a tick, the
  expiry or the permit question. Another change to the deal meanwhile discards it.
- **One reading per uploaded file, recorded before it starts (Stage 1a):** a failure or restart never repeats it; typing by
  hand always works. The spending ledger stays the real guard for any paid request.
- **What a reading noticed holds the deal on every route until a person answers it by name (Stage 1a, corrected):** with every
  other check, for exactly that content. A cover or crop never ends it; on the deal's own screen it only opens the question. Any
  change asks again, copies never inherit the answer, and every unposted deal of the same file gets the finding.
- **A caption someone wrote repeats the details as printed, or waits (Stage 1a, corrected):** other spellings of an amount and
  leaving details out are fine; in one clause with a price, plan or offer only neutral words may stand. No language engine: the
  app's own caption is one press away.
- **Golden Era obtains its own Trakheesi permits for developer deals (owner's decision, 23 Dec 2026).**
- **A deal needs our own permit or a written exemption (2B):** asked again at approval and every hand-over, also after
  switching off. A saved permit is only offered for the same project and developer, and a person confirms that it covers changed
  names, flyer or details. Nothing is attached silently, and a missing code never means that none is needed.
- **The permit strip and the clean advert's words are always made from the permit and the deal's details (2B):** a design that
  says anything else is held. Too much text or letters the fonts lack are held, never shortened.
- **The finished file is read back (2B, corrected):** in full size and in a smaller compressed copy alike, exactly one code, the issued one,
  must be found; an exempt advert must show none in either. The issued code twice is refused too. Without a reader, nothing with this rule can be approved. Codes are never opened by the app.
- **Samples can never be approved (2B):** demonstration mode takes only one fixed sample text, marks the picture SAMPLE — NOT FOR
  POSTING, refuses the app's normal data folder, and stays unapprovable if opened normally later.
- **Exemptions belong to one advert and its exact words (2B);** a copy needs its own.
- **An extra post promoting a ruled deal's project is not made (2B):** it needs a permit of its own, which cannot be added there yet.
- **AI never makes the advert (2C, owner's decision):** it may only suggest from closed lists, make abstract decoration, make a labelled scene for
  a general regular post, or fill one marked area. The app draws all words, prices, contacts, permit and code, and checks them on the finished file.
- **The app suggests keeping or rebuilding a flyer; the free designs are always there (2C).** Text that does not fit is never shortened: that design is not offered.
- **A genuine property picture is only cropped and resized (2C),** and compared with the original on the finished advert.
- **Artwork is made once and reused (2C):** a changed price, caption, contact, permit or layout never asks for it again. Nor does a refusal.
- **Stand-ins can never be approved, and are not taken in the app's normal data folder (2C).** Artwork enters the library only after a person's two statements about that exact file.
- **Artwork files are private like flyer files (2C, corrected 23 Dec 2026):** waiting pictures, decisions, suggestions, saved answers and collected
  pictures use 2A's one private-file code. Anything uncertain is held, never used and never asked for again. Mac only; the free designs work everywhere.
- **What a picture is comes from its own request in the ledger (2C):** live or stand-in is recorded when the request is made, with the picture's fingerprint.
  A file beside a picture must match that exactly. The web app opens the ledger for reading only, and only when such a file exists. Unclear means stand-in.
- **One paid request per artwork, suggestion or area, in any sending mode (2C):** the ledger checks this when the money is reserved.
- **A made-up scene is never used on a deal, near a named place or landmark, or beside a price, size, view, availability or permit (2C).** Its label cannot be switched off.
- **Clean-up is the last resort (2C):** plain cover first. It needs marked protected parts, every line typed, a named and dated permission from the
  developer (editing and AI separately), and a look at the exact picture that would leave. Only the pixels inside the area are ever taken back.
- **The registered company name is GOLDEN ERA PROPERTIES LLC (owner's confirmation, 23 Dec 2026):** the exact name on the Dubai trade licence, fixed in code.
  The brand settings cannot change it on property adverts. The app has not checked the licence itself.
- **A switch only hides unfinished screens, never the permit rule (regulatory correction).** Deals can always be added and saved; they wait in To finish.
- **Property adverts show eight items on the picture itself (our cautious policy):** company name, permit number, QR code, developer, project, project
  registration number, location and escrow number (the last two numbers for off-plan). Each line is drawn again and compared with the saved file, in full size and in a smaller copy.
- **Three answers are saved, not repeated:** still being built and whole project or one unit (once per permit), something extra offered (once per advert). “Not
  sure” and contradictions wait. An ordinary payment plan is not extra. Word lists only notice contradictions.
- **A permit is confirmed again for every change except capitals, spaces, end punctuation and decoration.** There is no one-letter exemption; stars count.
  The latest answer about the same words is the one that counts, in every copy.
- **The permit's QR code is the only permit file a person adds (owner, 25 Dec 2026; replaces the comparison with a permit document):** the family receives developer material through paid partnerships, so no permission
  letter, permit document or proof of validity is asked for. The ordinary “We have permission” tick stays. This is a workflow decision, **not an exemption** from any advertising rule, and a developer's own permit is still not ours.
- **One confirmation when a permit is saved (25 Dec 2026):** a person opens the code once and confirms number, dates, place, coverage and that the permit is ours. It is asked again when the flyer, names, details or words change. Different place
  names need one confirmation. The app never says that it checked a permit with DLD.
- **Nobody scans the code before each approval (25 Dec 2026):** the app reads it back on the saved file, and records no scan that nobody did. A written confirmation without a QR code, and any recorded “Not sure”, still need their own tick.
- **Known details are offered, never dates or numbers of a permit (25 Dec 2026):** the place, and the project's registration and escrow numbers from an earlier permit of the same project. A start date is never assumed, and a number in the
  QR address is never called the permit number; if the typed number is not in the address, the app says that this can be normal and asks for a second look within the same confirmation.
- **Documents of older permits are kept and can be opened, but nothing depends on them (25 Dec 2026).** The database column stays as it is, so an older version of the app and older backups still work.
- **Temporary policies of this app, not established law (owner, 23 Dec 2026):** adverts for our own services, our own sale and rental listings, and every
  off-plan “no QR code” exemption are kept and editable but wait until DLD's requirements are clear.
- **Only the app's own words are trusted (24 Dec 2026):** an unchanged built-in guide, or a news post made from a story the app fetched itself, needs no question.
  Every typed, added or changed word, small print, hashtag, slide, title or picture needs one answer, bound to exactly that content. Pasted links count as typed.
- **A price is a property price unless its own sentence explains it (24 Dec 2026):** fee, average, example, count, rule. Order, currency and an unknown name do not matter.
  Prices, adverts and special offers can never be called general information.
- **The private 1A B2 experiment stays paused (23 Dec 2026)** and need not be finished first: only an actual unresolved pilot
  charge, an incompatible ledger or a spending freeze stops the new flyer pilot.
- **A successful count is settled at zero by a person (23 Dec 2026):** OpenAI's Help Centre states that counting input tokens is
  free (research accepted by the owner). On the day, read that statement again, look into any billing that says otherwise, then
  `reconcile SPEND_ID --actual-usd 0 --note "what was checked, and when"`. The USD 0.0275 hold stays until then. A failed or
  unclear count is never treated as free and nothing settles itself.
- **An interrupted count is finished with every live lock closed (24 Dec 2026):** `count-recover DEAL` never sends. Only a count that the ledger proves was never sent is given back;
  in every other case the amount stays held until a person decides. While a window can still send, even after the laptop slept, nothing can be called lost.
- **Closing a flyer request at zero, or one without a usable answer, needs a note (24 Dec 2026):** the ledger itself refuses otherwise. A note shows what somebody says they checked, not that they did.
- **Ready is not permitted (24 Dec 2026):** `preflight count|read DEAL --picture FINGERPRINT` answers the two separately. Sending checks everything again.
- **An artwork's approval names the artwork (24 Dec 2026):** exact request, sending mode, amount, target and version. The same words cannot go out under another name, in the other mode or as another version, so nothing is paid twice.
- **Collecting is not sending (24 Dec 2026):** saved artwork answers and the ledger are finished and settled with every lock closed. OpenAI is contacted only with `--retrieve` and a permission in code:
  `RETRIEVAL_IDENTITY` (collecting only, for one ledger) or a still valid permission to send. Collecting can never upload, create or send.
- **An uncertain artwork amount stays held (24 Dec 2026):** only OpenAI's own word that it never ran, or the ledger's proof that it never left, gives it back. A batch cannot be closed at zero within 25 hours of sending, and closing at zero
  needs a note. If a picture still arrives after somebody said "not billed", spending freezes.
- **A ledger that is not certainly this user's own and private is not opened (24 Dec 2026):** its folder, the file and SQLite's helper files may not be links or belong to someone else. Too open rights are corrected and looked at again; if that
  fails, spending is blocked. Looking refuses the same links and owners but corrects nothing. Checked by name only, because opening and closing a database file would drop SQLite's own locks. Mac only; special access lists (ACLs) are not seen.
- **Artwork is accepted only in the data folder it was asked for from (24 Dec 2026):** a yes elsewhere would lose the picture, a no would delete it.
- **Looking changes nothing (24 Dec 2026):** `status`, `preflight` and `ledger-identity` make, repair and change no file and never open the key file.
  Where that cannot be certain (the app or another window has the database open, or it was not closed properly) they refuse and say so; waiting changes are never left out.
- **A flyer is counted, reconciled, then read once (22 Dec 2026):** the count must cover exactly the same model, wording, picture and
  answer format, be at most 20,000 tokens and have its cost settled by a person. Each step sends the picture once.
- **Only a proven stop before sending gives the reading back:** the ledger's own record is the proof. Anything sent, refused by
  OpenAI or uncertain is held in full and never repeated, for any crop, wording or copy of the same original.
- **One picture file for looking, counting and reading:** a lossless PNG of at most 4,000 squares of 32 px.
- **Flyer requests leave only fingerprints and numbers in the ledger;** the request and answer are private files outside backups.
- **Private or not at all (23 Dec 2026):** pictures, requests, answers and their temporary files are created readable by this user only, in
  folders checked first. If that is not certain, nothing is prepared or sent; after sending, the amount is held and nothing is repeated. Mac only.
- **Tests are chosen by risk (owner, 24 Dec 2026):** full suites only on the triggers in [testing-policy.md](testing-policy.md), and always for production on the exact version.
- **One shared runner, one heavy run at a time (25 Dec 2026):** throwaway test data is deleted as soon as its records are checked; records are never deleted automatically. Old scripts had left 22.4 GB behind.
- **Test data goes only when its records are proven (owner, 25 Dec 2026):** a plan alone proves nothing, nor do intact records of a part that did not run to its end; whatever is uncertain stays until a person decides, also after a killed runner.
- **The first full run must agree with a reviewed list (owner, 25 Dec 2026):** `scripts/accepted_tests.json`; a reason on the command line cannot replace it. Start needs 15 GB (full) or 5 GB (other runs), provisional.
- **The reviewed list now has 2,936 tests (owner, 25 Dec 2026):** the 2,866 accepted before, unchanged, and the 70 of the QR-only correction, taken from its complete full run; the same 11 skips.
- **A new test file needs a reviewed change of `scripts/accepted_tests.json` (found 25 Dec 2026):** one of the runner's own tests fails otherwise, although the runner itself allows new tests. New tests in existing files need nothing. Whether to loosen that test is a separate decision.
- **No earlier pass is reused (25 Dec 2026):** stages 3 (reuse, resuming) and 4 (worker benchmark) are not authorised, also after the acceptance of stage 2, and each needs the owner's separate decision; shorter project context and the contract generator's use of the lock are separate assignments.
- **The six specialists stay as they are (24 Dec 2026):** same models, no tools; see [specialists.md](specialists.md).
- **Manual publishing via Meta Business Suite:** human control until stage 5 safeguards exist.
- **App code applies branding, contacts and footer:** never trusted to AI or uploaded artwork.
- **Local operation is always available:** the app works with no provider, account or network.
- **Hosting direction (owner, 25 Dec 2026; replaces the Lovable idea):** Render, with this app as its own separate service, after the contract generator. Lovable is dropped; the [0C note](0C-feasibility.md) stays as historical research.
  A direction only: **no hosting work, account, spending or deployment is authorised**.
- **All developers are equally important (owner, 25 Dec 2026):** Chavelle and Azizi are samples, not priorities.
- **Developer partners and artwork (owner's report, 25 Dec 2026):** the owner reports that all current developer partners permit their artwork to be modified. The app has not seen proof. The permission tick on each deal, and the
  recorded permission for AI clean-up, stay as they are.
- **How marketing material arrives (owner, 25 Dec 2026):** by WhatsApp, developer portals and email, mostly the first two.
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

**1B limitations:** a claim split over the fields of one picture is read together, but not one split
over two slides or between caption and picture. Phone, email, website and confirmed WhatsApp are bound to
what was seen through Keep, approval and Try again; the ORN, company name or logo changed after Keep are not
(a change before Keep asks for a new look). The same flyer is recognised only as the
identical file, so a re-saved or cropped copy counts as new. Wording checks read typed text only (caption, hashtags, poster, slides), not
words inside a picture, and use narrow English patterns, so an unusual phrasing can be missed or
an innocent one asked about. The app cannot open a source or judge a claim: a person compares, and a
wrong tick still passes. An expiry date is as good as the answer given; the caption's own date is
not compared with it. Renewal keeps the old artwork and caption until someone changes them: a
person must confirm that both match the current terms, and can cover old wording or start from the
new flyer there. The app cannot see an old date printed on a flyer, so a wrong confirmation passes. Terms can be added as a picture, not a PDF. Whether a deal needs a
permit QR, and whether a QR is the right one, is still a human tick (planned 2B). Unposted deals from
before 1B need one check and an expiry answer; older Ready posts with specific claims need one
comparison. Approval calls without the shown version are refused. Not tested: the Dell, real phones,
Safari's clipboard and a real Meta draft.

**2A first increment limitations:** one picture per deal; no PDFs, several files, pasted messages, reading of
the flyer or new QR choices. The app cannot tell whether a typed name is really on the flyer: a person
compares, and a wrong tick still passes. The flyer’s own wording (for example “push your clients now”) is not
detected; it must be covered in the existing editor. The phone away mode never has this screen: a deal waits
there or is finished with the usual steps. Developer drafts and
teasers checked before this version need one new check, because no file record exists for them. Moving a deal to the usual steps is one-way. The flag is set before the app starts
and there is no button for it. Not tested on the Dell or a real phone.

**2A Stage 1a limitations:** no evidence exists that any model reads a real flyer correctly. The app cannot check an answer
against the picture: a “from” printed on another line and missed by the reader, or an invented quote, looks right and only the
person's comparison can catch it. Agent wording is recognised by narrow English and a few Arabic patterns. After covering, the
app cannot tell that the right thing is hidden: a person answers for that, and a wrong tick still passes. A caption someone wrote
is compared by short word lists (English, a few Arabic words) and about 45 well-known areas: an unusual paraphrase, an unlisted
place, scarcity (“3 homes left”) or walking distances can pass, and harmless wording beside a price (“stunning homes from…”) is
held until reworded. Places and dates are compared only when the details or the answered end give one. Hashtags are not compared.
A caption someone wrote stays theirs when a detail changes; a button makes it again from the details. Moving a deal to the usual
steps ends its separate details. The one-reading record is in the main database, so restoring an old backup can forget it.
Broker-heavy flyers are only held and corrected by hand (no clean advert). Not tested on the Dell or a real phone.

**2B: conditions before any public advert.** (1) DLD's written answers: may Golden Era advertise under its own permit for each
developer project; what one permit covers (channels, number of adverts, changed price or terms); is a payment plan a promotion or
“facility”; the required size and place of the code; whether, when and how exemptions exist; whether posts must come down when a
permit ends; and what to do with the developer's own permit code. (2) One genuine permit checked: its code, what it opens and its
fields. (3) The QR reader package on the Dell: **`zxing-cpp` 3.2.2 was approved, installed and tested on the Mac
only (23 Dec 2026).** The Dell's Python version is unknown and must be 3.11 or newer; the setup file still accepts 3.10, for which no ready-made
reader exists. Pinned procedure: README section 1 and `requirements-qr.txt`, kept apart from `requirements.txt`. (4) A trial on the Dell and a real phone, with the owner's acceptance.

**2B limitations:** only codes that the reader can decode are noticed (a very faint, damaged or patterned one can be missed in one or both sizes), and PDF417 and MaxiCode are not counted. the app cannot check a permit with DLD: numbers, dates and coverage are what a person typed and ticked, and a wrong
tick passes. Code size (180–300 px), placement and strip wording are our own starting points, not a DLD rule. A site is only
named; an address outside dubailand.gov.ae is allowed with a warning, because what genuine codes open is unconfirmed. Promotions are
recognised by the offer field and short English word lists. Permit files are pictures, not PDFs. Deals finish on the laptop: the
phone away mode cannot read codes. Classic developer posts made before the switch keep their old permit tick. An advert already
posted is not taken down at the end date. The clean design is English only and has one layout. A demonstration cannot show the approved
screen; tests cover it. Not tested on the Dell or a real phone.

**Regulatory correction: open questions for DLD, besides those for 2B above.** Which of the eight items are compulsory on the picture itself, and in what size and
language; whether adverts for our own services need a permit; what our own sale and rental listings must show; what an off-plan exemption from the
QR code leaves compulsory; whether educational or news posts with our contact details count as adverts. Until answered, the app's rules are caution, not legal advice.

**Regulatory correction limitations.** The app compares typed answers and cannot check a permit, a number or a place with DLD; a wrong tick passes. Extra
offers, off-plan and unit wording use short English lists: an unusual phrase or another language can pass, and a harmless one can be asked about. *What a post is for:* a wrong “General
information” answer still passes when the advert shows no price, special offer or recognised advert phrase. A harmless price the app cannot explain, also one in a news headline from a pasted link, is refused
until its sentence says what it is. One added sentence in a news post needs one answer. A draft that comes back from the phone as a copy is asked about again.
A large number without a currency that is followed by a counting word (“1,200,000 for two homes”) is asked about, not refused. Words inside an
uploaded picture are not read; a post with an uploaded photo is asked about once. The picture check proves our own lines on the saved file, not what Meta does to
it later, nor other wording printed on a flyer. Older deals and their extra posts that were really posted but never recorded as posted are now held. Older deals need their names, a
permit and the usual checks again; if the original file is missing or was replaced, start the deal again. Extra posts promoting a deal's project cannot carry a permit yet, so they always wait.
Not tested on the Dell or a real phone.

**QR-only correction, limitations.** With no document kept, a wrongly typed number or date cannot be compared with anything in the app later: the one confirmation is the only check. A place that was filled in from the deal always agrees with that first advert, so
only the person notices when the permit names another one. No genuine permit code has been seen, so nothing is taken from its address. A deal with a small wording change still asks whether the permit covers it. Not tested on the Dell or a real phone.

**2C limitations.** *Unknown until C5:* whether any model makes usable artwork, follows the lists or fills an area cleanly; every model name, price and
request format is unverified. *Artwork:* scene words, places and landmarks are short English lists, so an unusual phrase can pass and a harmless one be
refused; other scripts are refused outright. An app artwork uploaded as a photo is recognised when saved again or resized, not when cropped, and AI pictures
made elsewhere cannot be recognised at all. *Clean-up:* the app cannot read the flyer, so typed lines, marks and permission are only as good as the person; it
records who gave permission, it does not prove it. What counts as sufficient written permission is still the owner's decision. Some harmless answers are refused
(for example on plain mid-grey). Marks are drawn by dragging, tried with a mouse only, not a finger. *Free cover* also edits a flyer and relies on the
existing permission tick. *Designs:* English only; the suggestion to keep or rebuild is a simple rule, not a judgement of taste. Artwork and clean-up requests
run from the command window. *Files:* someone who can change the app's own database or the ledger itself is not kept out. A waiting picture that is not
certain is not shown; `art-recover` reports how many are held. If a collected picture was deleted, it is not rebuilt from the saved answer, and nothing is
paid again. A clean-up answer that was not private when recovered keeps its cost open for a person, as in 2A. Without its ledger, waiting artwork cannot be used. Not tested on the Dell or a real phone.

**2C artwork readiness (24 Dec 2026).** The three points kept open on 23 Dec are settled: the provenance look uses `app/readonly.py` and makes no helper file; permanent tests cover that look and ordinary web use without, beside a live,
stand-in or blank ledger; sending modules may still be loaded by a design page, and the tests show that no sending path runs. What remains:
- *Every built-in guide comes with a photo, and a photo is never replaced.* To use artwork, a person first chooses a plain pattern in the editor, then the design with artwork.
- *While a command window has the ledger open, or after one was killed,* waiting artwork is not shown. Running `art-recover` closes the ledger properly.
- *The locks in code are read when a window starts.* To stop a window that is already open: the app's spending switch, `live-off`, a freeze, or close it. A tiny gap between the last check and the send cannot be removed.
- *A request stopped by the very last check* has used up its approved attempt although nothing was sent or paid.
- *Moving or renaming the data folder* makes waiting artwork undecidable until the folder is back at its old place. `--look-again` needs the picture that was kept beside the ledger.
- *Model, prices, request format, the 24-hour batch limit and OpenAI's list of batches are unverified.* A picture found after somebody closed its amount keeps the person's amount.
- *The ledger check sees owner, kind and rights,* not special Mac access lists (ACLs) or an administrator, and does not run on Windows, where these requests are refused. A look still reads a ledger whose rights are too open.
- Design suggestions (text) got the same sending mark and recovery, but no journey of their own. Tested on the Mac only.

**2A OpenAI flyer reading limitations (offline only):** model name, prices, request fields, the counting address, `original` detail,
picture size limits and cache settings come from public pages read for the plan and are **unverified by any request**. USD 0.0275 (count)
and USD 0.1525 (reading) are provisional holds, not approved and not guaranteed maximums: 22,000 input tokens is an assumption. That counting is
free rests on OpenAI's published statement, not on a bill of ours. `store: false` does not prove that OpenAI keeps nothing. The app records that a fingerprint was typed,
not that someone really looked. Flyer reading is refused on Windows, whose file protection was not built. The check covers owner and
permission bits, not special Mac access lists (ACLs) or an administrator. If an answer cannot be stored privately it is not used, although it may
be billed; for a count this blocks reading that exact picture. A saved answer that is no longer this user's
own private file (changed permissions, a link) is not used and its cost stays open; the reading can be recovered once the file is private again. `read-tidy` deletes the files only when asked. A refusal after sending, even a failed connection, uses up the flyer's one reading. An edit during the reading means the paid
answer is not used. A re-saved copy of a flyer counts as another flyer.
*After Change A:* putting back an older copy of the ledger by hand (for example from a computer backup) makes it forget attempts, and its fingerprint stays the same: never do that; if it
happened, treat every approval as void. Preflight cannot know whether the key works, what OpenAI bills or whether anybody looked. **Close the app before
preflight:** while it is open, or after it stopped badly, looking says "in use" on purpose. `count-recover DEAL` closes the ledger properly, and starting the app once and stopping it with Ctrl-C does the same for
the app's data. The look relies on SQLite's documented `immutable` setting and compares size, time and identity of the files before and after; a
change that alters none of these would be missed. OpenAI's reason names for a refusal are unverified, so an unknown one is dropped. Artwork,
copy and Batch requests still keep OpenAI's short error code in the ledger. The read-only looking was tested on the Mac only.

**To fix in Milestone 3 (found 24 Dec 2026, already in `97a980b`):** the check for unfinished [placeholder] words stops at 60 characters, so the longer one in a news draft,
“[Add one sentence in your own words: …]”, does not hold the post. Until then a person must notice it before approving.

**Known smaller defects, deferred by the owner (22 Dec 2026):** (1) after the update, a checked but unapproved older deal says its
original “is missing or has changed” when it only needs a new check; (2) an extra post whose posted deal was deleted says “Remove it
too” and does not mention Restore; (3) a damaged photo gives only “Something went wrong (500)”, as in 1B. Only on the new
screen, to fix before it is enabled: (4) names typed but not saved are lost on refresh, Back or “Cover or crop”, as is any
unsaved choice; (5) when two people edit one deal, the refused person’s unsaved words and answers are lost without saying so;
(6) the small-print note suggests “Original shape”, which is only inside “Cover or crop”.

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

**Trusted live ledger (built in B1, mock-tested only; no live enablement):** no ordinary command
creates a ledger any more (`status` and `preflight` report "missing" and create nothing). A live
ledger is made only by `init-live-ledger first-time`, once per installation, together with an
installation record in the secrets folder; both carry a fixed identity. A missing, blank,
damaged, mock or mismatched ledger or installation record blocks new spending; there is no
automatic replacement or recovery (exceptional recovery is a separately reviewed owner decision).
If both are lost, the laptop no longer knows what was spent or is open; only OpenAI's records,
reviewed by the owner, can show that. The 12,000 output / 3,000 reference image token figures
stay exposure allowances, not provider caps.

**B1 live-readiness controls (mock-tested; delivered with `LIVE_AUTHORISED = False` and
`PILOT_MANIFEST = None`):** live work needs a reviewed approval list (`PILOT_MANIFEST`) bound to
the trusted ledger's identity; an empty list sends nothing. Only an exact approved request is
reserved (pilot envelope, category, endpoint, mode, model, exact payload digest including the
picture bytes, one item, at most its approved maximum; the reservation is recomputed and a lower
offered amount refused). One open pilot request at a time and one request per pilot Batch,
checked inside the ledger transaction. Every live condition is rechecked before the upload, batch
creation and a standard request. An attempted request never gets another paid attempt (even after
release, expiry or cancellation); a proven pre-send stop stays eligible. Recovery-only clients
(resume, cancel) can look up, retrieve or cancel, never upload, create or send. `live-on` /
`live-off` set the laptop live setting (never the web app); an environment key is refused for live
work; `credit_balance_exhausted` and `organization_usage_limit_exceeded` also freeze. All money
rules are unchanged. Review corrections (PR #14): an ordinary open never creates or repairs schema,
and a ledger missing any required table, trigger or index is untrusted; the last checks (switch,
freeze, job and reservation state, trusted ledger, exact approval, earlier attempt) run inside the
same write transaction that records the attempt, with network I/O after it commits; each request
is rechecked against its exact approval before the upload and before dispatch; one attempt per
approved operation (mode, endpoint, payload digest), whatever the local target or version labels;
non-zero or inconsistent cache-write usage stays unresolved (not settled as ordinary input);
`preflight` reports `dispatch_possible` with its blocking conditions and counts all open pilot rows.

**The private 1A B2 experiment is paused and blocked (all four requests on hold):** OpenAI publishes no output or reference-image token
count for `gpt-image-2.5-flare` at 1024×1280 medium, so the three image requests have no
demonstrable maximum; for the copy request the output cap includes reasoning, but the serialised
byte length does not prove the billable input maximum and cache writes are unaccounted. Also open:
the minimum project/key hard limit, Batch acceptance of edit data URLs, 1024×1280 acceptance in
practice, billing-month timing, and the USD 5 minimum credit purchase (owner decision).
USD 0.755777 is the original simulated reservation, never a bill; the 63/31 figures only show how
many full reservations fit, not limits or forecasts.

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

- **Now:** 1A Stage A mock-only OpenAI integration (PR #13) and the B1 readiness controls (PR #14,
  mock-only) are merged. Both are off by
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
| 1A | Optional OpenAI integration, spending controls, Batch, recovery, local fallback. **Stage A (PR #13) and B1 offline readiness (PR #14) merged; B2 blocked.** Any live pilot needs separate permission. |
| 1B | Essential factual verification and source safeguards; unsupported claims stay out of production. **Built and reviewed (PR #15).** |
| 2 | Developer-deal intake and preparation first (proposed 2A/2B), then professional AI-assisted poster design, imagery and stronger calls to action (2C). See "Developer deals" below. |
| 2D | **Multi-developer compatibility testing: mandatory after the private demonstration** (owner, 25 Dec 2026). Shows that flyers from different developers go through the whole deal workflow. **Chavelle and Azizi** are the selected preliminary samples for the demonstration. Also for 2D: easier confirmation after small wording changes, joining the promotion and extra-offer questions, and taking more from a permit code once a genuine one has been seen. **Preliminary research and an execution plan of six work packages are complete (reported by the owner, 25 Dec 2026; the plan is not kept here).** Implementation is deferred until after the demonstration and needs its own authorisation. |
| 3 | Automated Dubai news and project research, six daily posts, rolling advance preparation, broader verification. Scheduling begins here. |
| 4 | Hosted access and shared family use: Render, as a separate service, after the contract generator. Not authorised. |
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
- **Many formats, one simple action (future requirement, 22 Dec 2026; not implemented):** developer
  material arrives in many formats, layouts and quality levels. A future OpenAI integration must evaluate
  what was supplied and recommend whether to preserve, clean, adapt or completely redesign the advert; the
  user never chooses a processing method. 2A covers understanding the material and structured extraction.
  2C must include AI creative design and image processing for **both** regular posts and developer adverts.
  Authentic property imagery, verified facts, company branding, permit requirements, approvals and the
  existing spending controls are preserved throughout.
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
- **Hosting (stage 4):** on Render, after the contract generator; adds cost and sign-in. Lovable is dropped: the renderer can't run in its environment.
- **Scheduling and auto-publishing (3 and 5):** human approval safeguards must exist first.
- **Not planned:** new footer experiments, sync overhaul, backend rewrite, expanding generator
  features that AI may replace. Low value for the two objectives.

## 14. Latest handover and next authorised decision

22 Dec 2026: the owner authorised Milestone 1B (three changes plus usability amendments, offline,
USD 0). It is complete on `poster-1b-safeguards` from `fea9480` in three commits:
(1) exact-content approval, permit QR and checked hand-over, (2) claims and sources, (3) offer expiry
and this handover. Results, tap counts and limitations are in sections 7 and 9. No provider traffic,
key or spend; `LIVE_AUTHORISED = False` and `PILOT_MANIFEST = None` are unchanged, as are the B2
branch and its ledger. A focused closeout then found that an ended offer could be renewed with its
old caption and flyer: renewal now needs a person to confirm that both match the current terms, with
direct ways to cover old wording or use the new flyer. It also restored test assertions and made the
CLAUDE.md rule say that Granddad, Uncle or the owner can check and approve alone.

The independent review of `974b59d` then found four defects, corrected in `1a8fec0` with tests
written first: (1) a Keep must carry the identity of the exact material opened (`review_token`), and
old ticks and seen slides never carry over; (2) one classification (`claims.is_developer`/`is_offer`)
recognises developer files in any layout, slide or background, and generic ticks never clear a deal;
(3) a figure and its label in separate fields, and promises in a source line, are checked; (4) an
ended flyer keeps that history through renewal, copies and re-uploads, copies reuse the current terms
already recorded, and "no end stated" is refused when the same material has a recorded date.

The final correction closes the contact-details gap: a post kept, or a check screen opened, before the public
phone, email, website or confirmed WhatsApp changed could still be approved with details nobody had seen. One
normalised identity (`posts.contacts_token`, from the existing `contact_fingerprint`) is now part of Keep, slides
seen, the approval page, Try again and the individual check screen (ordinary posts and deals), enforced by the
server. The same details written another way, other settings and Posted history are unaffected.

The independent review of `e343c53` passed, with one last defect fixed from the reviewer's patch: a Ready post
reviewed again after the WhatsApp number changed showed its old stored caption in Today, while approval wrote
the new number. Today now shows the caption that will be approved; current Ready and Posted posts still show
their stored one.

Known test-only issue: `test_b1_two_different_approved_requests_racing_leave_exactly_one_open` (1A) once
deadlocked inside the SQLite library (one thread opening, one closing). Rerun it if a suite stalls there.

Milestone 1B is closed and merged (`abd5b3a`).

22 Dec 2026, later: the owner authorised one offline increment of 2A, the single-flyer deal screen, off by
default (sections 1, 7, 8 and 9). The rules live in `app/deals.py` and `posts.deal_hold`. No AI, spend, packages
or tables. An external review of `6bfed2e` then showed that a deleted post could still be approved from an open page, copied,
saved and marked as posted (already so in 1B), and that a newly chosen permit “Not sure” was dropped when words were saved. Both
are corrected, tests first; an independent check found related gaps, also closed: a video finishing after a deletion, a repeated
press from before it, a doubt with an empty name, and a phone approval of a post deleted on the laptop.
PR #16 is merged (`ab7b4ce`).

22 Dec 2026, later still: the owner authorised Stage 1a, offline only, on `poster-2a-flyer-reading` (sections 1, 7, 8 and 9).
The independent review then required two corrections, both reproduced first: a changed meaning beside the same figure (“Up to”
for “From”, another purpose, a second price, another area) passed, and any extra cover cleared a reading's warning. Both are
corrected (sections 8 and 9); the printed deadline must now also match the end date that was answered.

22 Dec 2026, last: the owner authorised merging PR #17 (`df8d144`) and building the offline half of the OpenAI flyer reading
(sections 1, 7, 8 and 9). Two requirements recorded earlier are now built: a proven stop before sending does not use up the
reading, and the picture shown, counted and read is one file. The private ledger, B2, keys and OpenAI were not touched.
Before one genuine flyer reading (live use of 2A), each separately decided by the owner: (1) a check that no pilot charge is open, the ledger is compatible
and spending is not frozen; (2) written approval of the two amounts, then `READING_APPROVED`; (3) the settlement of the count as
decided in section 8; (4) which real flyer, the developer's permission to send it to an AI provider, and who inspected the exact picture (name, date,
fingerprint); (5) both exact requests, count and reading, named separately in the reviewed approval list; (6) when the private files are
deleted, and on which computer it runs; (7) a reviewed go-live change of `LIVE_AUTHORISED` and `PILOT_MANIFEST`.
23 Dec 2026: the independent review found that private files were first created readable by others and that a failed permission change was ignored.
Corrected with tests first and confirmed by the review, which then found that recovery still accepted a saved answer that others could
read or that had been replaced by a link. That is corrected too, on both recovery routes. The review
accepted the increment and it was merged as PR #18 (`447f446`); its suite was reported as 1,312 passed.

23 Dec 2026, later: the owner authorised building Milestone 2B offline, without a commit, install or spend (sections 1, 7, 8
and 9). An independent check of the approval rule led to five gaps, each reproduced and closed: an exemption outlived changed words,
a permit outlived a changed caption when the deal had no typed details,
an ended permit hid a missing promotion, a post could be recorded for a day before its permit began, and one genuinely posted before its
permit was stopped could not be recorded. The independent review then found that an unwanted code seen only in the smaller copy, and the
issued code shown twice, were accepted; corrected with tests first (section 8). That correction was accepted. The owner then
authorised `zxing-cpp` 3.2.2 on the Mac: its first real run showed that our adapter cut the issued code one pixel too wide and too tall; corrected
with tests first, in `tests/test_2b_real_reader.py`, which uses the real package only. The independent review
accepted that as well, and it was merged as PR #19 (`82589c6`).

23 Dec 2026, last: the owner authorised 2C steps C0 to C4, offline only, ending before any commit. The safety check led to these additions:
scenes are refused beside offers, landmarks and other scripts; an artwork file is compared at every gate; re-saved artwork is recognised; clean-up needs
typed lines, a recorded permission and a look at the exact request picture; small additions and codes in an answer are refused. The independent review then showed
that waiting artwork files could be read by others, that links were followed and that a replaced details file could call a stand-in genuine. Corrected with
tests first (`tests/test_2c_private.py`, section 8); the same work found that one artwork could have been requested again in the other sending mode, and that
a paid result could be left unfinished after a stop or an unclear cost. The last
architectural check (56 existing test cases, and the unmodified web app on synthetic data beside a live-type, missing and blank ledger and without a trial folder)
found no sending, no ledger change and no new ledger. The work was then accepted; its three points for later are in section 9. The owner then authorised its merge (PR #20, `97a980b`).
**Before C5**, each decided separately: (1) acceptance and merge of the readiness corrections; (2) the model, price, request format and maximum cost, checked against official pages;
(3) written approval of the amounts, then `CREATIVE_APPROVED`; (4) batch or standard, which artwork, and its exact entry from `art-approval` in the reviewed approval list, inside the USD 1 pilot; (5) for clean-up,
the developer's written permission; (6) a reviewed go-live change. The 2B release gates (section 9) apply to every 2C advert.

23 Dec 2026, regulatory audit and correction: a read-only audit found that property adverts could be released without the permit rule. The owner accepted a plan with
refinements and confirmed the company name. Eighteen ways round the rule were reproduced on the unchanged app first, then closed (sections 1, 7, 8 and 9). One
independent check (gep-correctness, made-up examples only) made seven points: five were real and fixed with tests first (an earlier “nothing extra” outliving a later “yes”, an area after
“to” or “from”, a home with its price beside it, an advert split over lines, stars treated as decoration); two were already covered. Financial and AI safeguards were not changed.
Every milestone remains a separate decision.

24 Dec 2026, classification correction: the owner accepted the above in principle and asked for three gaps to be closed: a price before its currency, a property and its price in different parts of
one post, and an unknown name with a price. All were reproduced first (39 of 42 cases got through). The new rule is in `app/content/purpose.py` and `app/content/amounts.py` (section 8). One independent
check (gep-correctness, made-up examples only) made ten points; the real ones were reproduced and closed. Shared test posts now carry the stored answer (`tests/conftest.py`); the rule itself always runs, and `test_reg_*` get no help.
The long-placeholder defect found on the way was not fixed (section 9). The independent review accepted the whole correction the same day, and the owner authorised its commit and draft PR; merging is a separate decision.

24 Dec 2026, readiness for the first token count: PR #21 was merged at `eba694c`. A read-only assessment found that the pilot was not ready, and the owner authorised **Change A** only (offline).
The gaps were reproduced first: the ledger's fingerprint was never shown in full; an interrupted count could not be closed while the locks were shut; preflight said that a request could go although its amounts
were not approved; looking changed a new ledger's journal setting and opened the key; and a refusal did not say which field was wrong. An oddly shaped refusal also crashed the client.
The external review then found that looking beside a living writer changed SQLite's helper file (byte 104 of `-shm`; reproduced on the Mac when both are in one process), because the setting used against it,
`readonly_shm`, is undocumented and did not prevent it. It is gone: looking now refuses instead.
Before that, the specialist's review showed that a window that had slept could send after its request had been written off, and that a zero could be entered without a reason. Both are closed.
The independent reviewer checked the new files against their fingerprints, ran the read-only look with SQLite 3.46.1 (open writer refused with nothing changed, reservation kept after closing, concurrent change noticed,
unfinished journal refused) and accepted Change A. The owner then authorised its commit and draft PR only.
**Change B is not authorised.** It is a separately reviewed go-live change, best on a branch that never reaches `main`: `LIVE_AUTHORISED`, `READING_APPROVED` and an approval list with **only** the exact count
(at most 27,500 micro-USD). The reading is a later, separate approval. OpenAI's pages are being checked independently; no model name, price, amount or request field was changed here.

24 Dec 2026, creative artwork readiness: PR #22 was merged at `b4cd21a`, and the owner authorised focused offline corrections for one first artwork. The gaps were reproduced first: of the final tests, 87 of 139 fail on the
unmodified app. Among them: the creative lock was not asked again before sending, an artwork's window held no mark, the same words could be approved under another name, artwork recovery needed permission to spend, a lost batch was given up at once, and a decision
in another data folder lost the picture. The safety check (gep-safety, sanitised excerpts) found one more, corrected with tests first: a batch that was not found could be closed at zero while it might still run.
The external review of the finished work asked whether a link, another owner or a failed change of rights could reach the opening of the ledger. All could; 36 of the first 38 new tests failed, and the opening now refuses them (section 8). The reviewer then
checked the patches, the new test file's fingerprint and the raw logs, and accepted the work. The owner authorised its commit and draft PR only.
**Safe recovery of an artwork:** (1) `art-recover` with every lock closed: it contacts nobody and says what is held and what to do; (2) if it says "at OpenAI", either `--retrieve` with a permission in code, or a day later `--by-hand`; (3) `reconcile`
with what OpenAI's usage page shows; (4) an interrupted yes or no is simply repeated on the same screen, in the same data folder; (5) accepted artwork missing after an older backup: `art-recover --look-again`, then look and decide again. None of these pays again.

24 Dec 2026, later: PR #23 was merged at `fc5f50b`. 25 Dec 2026: with the owner's exact list, 1,997 old test folders were deleted (22.4 GB) after 4,793 evidence files had been copied to `.local/evidence/` and compared. The owner then authorised
efficiency stages 1 and 2 only. The architecture check found that data kept because its records failed would have been deleted by the next run, and that workers of a killed runner went on without the disk guard; the testing check found
skipped subtests, whole files that skip themselves and unexpected passes that went unseen. All were fixed with tests. The independent review accepted stage 1 and showed three gaps in stage 2: a plan alone let data be deleted, a linked parent
folder was accepted, and the first list of known tests was compared with nothing. Corrected with tests first (section 8, [testing-policy.md](testing-policy.md)). Its second look showed that intact records of a crashed part still let its data be deleted; that is corrected too. The independent review then checked the fingerprints and tried the completion rule itself, and accepted both stages; the owner authorised the commit and a draft PR only. **Next:** independent PR review; then the next full suite that is due anyway runs through the runner, which also records the first list of known tests.

25 Dec 2026, later: PR #24 was merged at `d67d1d7` and the checkout released. The owner clarified the permit workflow (section 8), accepted a read-only gap assessment and authorised the QR-only correction. The document had been our own
assumption: nothing on the advert, no date, coverage or picture check used it. Two wordings follow from the specialist's look: the one tick also says that the code was opened, and a filled-in detail says where it comes from. The independent review then accepted the application changes and the changed older tests, and the owner asked for the accepted test list to be brought up to date. That was accepted too, and the owner authorised the commit and a draft PR only. **Next:** independent PR review; then, each decided separately, the merge, the private demonstration (Chavelle and Azizi as preliminary samples), and Milestone 2D.

**Accepted operational pilot procedures (25 Dec 2026).** All three are accepted in principle or as procedures; **none is authorised to run**. The full texts are in the owner's chats, not here.
- *2B private demonstration and acceptance:* sample code only, in its own data folder, on `127.0.0.1`; the red SAMPLE band shows and nothing can be approved. Since the QR-only correction it needs no sample document, and no scan of the finished advert. A genuine permit is tried
  first in a separate private data folder and not posted. Commercial release needs section 9's gates and the owner's written approval.
- *2A first token count and reading:* the conditions of 22 and 24 Dec above, on a strictly local go-live branch that never reaches `main`.
- *2C first artwork:* one decorative artwork by Batch, only after the flyer pilot is finished, its cost is settled and the checkout is released to 2C. Same private local branch. Filled approval lists, private fingerprints and live-enabled patches are never shared. Narrow synthetic tests
  on the live branches: only the one approved artwork can go out, and the collecting branch cannot send. One explicit authorisation covers every external Batch step, how often to look and for how long; collecting never allows another submission. If OpenAI's charge differs from the ledger, stop and report.

Sessions in this folder are read-only unless the owner says otherwise.

References: [USER_GUIDE](../USER_GUIDE.md) · [README](../README.md) ·
[Workflow](../../docs/development/workflow.md) · [Playbook](MARKETING_PLAYBOOK.md) ·
[Round 3 plan (historical)](ROUND3_RESEARCH_AND_PLAN.md) · [0C note](0C-feasibility.md) ·
[R1](milestones/R1-footer.md) · [R2](milestones/R2-safety.md)
