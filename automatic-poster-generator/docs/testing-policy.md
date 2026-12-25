# Testing policy

Accepted by the owner on 24 Dec 2026. It applies to the poster app only.

## Principles

1. Keep every existing test and protected group. Never remove, skip, weaken or rewrite a test to save time.
2. Choose tests by risk. If the effect is uncertain, use the higher level.
3. Say exactly what was run, and on which version. Never call a targeted run a full pass.
4. One heavy test run at a time on the Mac, always through the shared runner.
5. Finish code, test and documentation edits before acceptance runs.

## Which level

**Level 1, while developing.** The tests for the changed behaviour and for its direct callers.

**Level 2, accepting a small increment.** On the final files: the whole group that owns the change, plus neighbouring groups it can
affect. A protected area always gets its whole owning group. A full suite is not automatic.

**Level 3, full suite.** Required when any of these is true:

- A shared part changed: database structure, storage, sync, backup or restore, the common approval, release or permit rule, ledger or
  sending rules, login, shared drawing code, shared test helpers (`conftest.py`, `helpers.py`), Python or packages.
- The change crosses two or more protected areas in behaviour, not just in wording.
- It adds or removes a way to approve, release, spend, send or bypass a permit.
- The effect cannot be explained with confidence, or a test failed in an area thought unaffected.
- Five small increments were accepted, or seven days of active development passed, since the last full suite (provisional).
  Documentation-only changes do not count.
- A major milestone is being accepted.
- The app goes to production. That run must be on the exact version being deployed, without exceptions.

**After a correction.** Rerun the failed tests and the affected groups. Repeat the full suite only if the correction itself meets a
Level 3 condition. For a milestone an earlier full suite may stand after a narrow correction, if the report names both versions and
gives the reason. For production it never may.

**Mutation testing.** For new or changed rules on money, permissions, approval, permits and data integrity, once the code is final.
Stop at the first failing test. A mutation has survived only after its whole owning group passes. Repeat only the mutations that a
correction affects.

**Failures.** Investigate every one. A pass on a second try is reported as unstable, not clean.

**Report.** What was run and why, what was not run, counts, failures, skips, duration, slowest tests, earlier results relied on, and
the date and version of the last full suite.

## Decision matrix

| Change | Minimum at acceptance | Full suite when | Mutation testing |
|---|---|---|---|
| Documentation | Check facts and links | Not needed | No |
| Screen wording or style | Affected tests and a browser check | Shared screen code changes widely | No |
| News, guides, captions | Content; add Regulatory if public claims change | Classification rules change broadly | Changed rules |
| One poster design | Picture | Shared drawing, footer or fonts change | Picture-check rules |
| Approval or posting, narrow | Approval | The common approval or release rule changes | Changed rules |
| Permits, claims, expiry, narrow | Regulatory; add Approval if release is affected | The common permit rule changes or a route is added | Changed rules |
| Money or AI, narrow | Money | Ledger, reservation, sending or recovery rules change | Changed rules |
| Login or permissions | Money and Approval | Always: access is shared | Changed rules |
| Database, sync, backup, restore | Data and affected owners | Always: storage is shared | Changed integrity rules |
| One test file | That file and any file importing it | A shared helper changes | No |
| The test runner | Runner | Its first acceptance; after that when it changes how tests are isolated or counted | Its counting and deletion rules |
| Python or packages | All groups | Always | No |

The groups are defined once, in `scripts/run_tests.py` (`GROUPS`). A test fails if a test file belongs to no group.

## The shared runner

```bash
.venv/bin/python scripts/run_tests.py full
```
```bash
.venv/bin/python scripts/run_tests.py group approval regulatory
```
```bash
.venv/bin/python scripts/run_tests.py files tests/test_footer.py --quick
```

- **Lock.** A second heavy run is refused and told who is busy; `--wait MINUTES` waits instead. `--quick` (one worker, at most 150
  tests) is allowed beside a heavy run. Worktrees and throwaway copies inside this checkout's `.local/` share the lock.
- **Workers.** 6 at most by default, `--workers 1` to `8`. Tests are spread by how long they took before.
- **Results.** `PASSED`, `FAILED` or `INCOMPLETE`. Every test that was found must have exactly one result. A crash, a missing or
  repeated test, a part without progress for 10 minutes, a changed source file, or a test that disappeared or now checks less than in the
  last complete full run makes it `INCOMPLETE`. An intended change needs `--accept-changed-tests "reason"`, which is recorded.
- **The first full run.** There is no earlier full run to compare with, so it must agree with `scripts/accepted_tests.json`: the 2,758 app
  tests (2,688 as merged in `fc5f50b`, 70 of the QR-only permit correction, taken from its complete full run of 25 Dec 2026), the runner's own tests, and
  the 11 recognised skips, all "a standard request has no upload". A lost test, any other skip or another reason makes it `INCOMPLETE`,
  and `--accept-changed-tests` does not help: only a reviewed change of that file does. New tests are allowed and listed. Until then
  targeted runs use the same file. A quick or targeted run never makes or replaces the list of known tests, and a damaged list is never
  replaced by itself.
- **Disk space (provisional).** 15 GB must be free to start a full run, 5 GB for any other. A run stops itself below 2 GB free, or when its
  own test data exceeds 4 GB. The options can only raise the limits for free space. **These are thresholds, not guaranteed caps:** the
  runner looks every 5 seconds, so a fast test can write more in between, other programs use the same disk, and kept data and records are not counted
  in the 4 GB.
- **Not a reuse of results.** Only test durations and the list of known tests come from earlier runs.

## Test data and evidence

The storage clean-up of 25 Dec 2026 removed 22.4 GB of old test folders. So that it does not build up again:

| Place | Holds | Deleted |
|---|---|---|
| `.local/tmp/test-runner/` | Throwaway databases, pictures and caches of the current run | Each part as soon as its records are proven; the rest at the end. Leftovers of a stopped run: at the start of the next heavy run, or with `clean`, and only if everything in them is proven recorded |
| `.local/test-runs/` | Logs, one line per test step, results, durations | Never automatically. The report warns above 0.5 GB; a person decides what may go |
| `.local/review/`, `.local/evidence/` | Review bundles and evidence | Never touched by the runner |

- The runner deletes only folders with its own name, its owner mark, no running owner and **proven records**: the plan belongs to that run,
  and every part has a result record whose fingerprints fit its files and whose results fit its log. A plan alone proves nothing.
- **Intact records are not enough: they must show that the part was completed.** Its worker ended by itself with a code that fits its results, and
  every test it was given ran exactly once to its end. The listing of the tests must have ended cleanly with the list in the plan. The data of a
  crashed, stopped, stalled or otherwise incomplete part stays; finished parts of the same run are still deleted. A test that failed but ran to
  its end counts as completed. A part that left only empty folders has nothing to keep.
- Anything uncertain is reported and left: a missing, changed or damaged record, or a file that the plan does not know. **If the
  runner itself is killed, the parts that were running have no result record, so that run's data stays.** A person deletes it after a look.
- If a part is incomplete or its records cannot be proven when a run ends, its data stays in a folder named `kept-…` and the run is `INCOMPLETE`. Kept folders are
  never deleted automatically; every heavy run names them and their size.
- Nothing is written or deleted through a link in any folder above ours, in another owner's folder, on another disk, or in a folder that holds
  a Git repository or worktree.
- Avoid plain `pytest` for anything but a quick look, and then add `-o tmp_path_retention_policy=none`; it uses neither the lock nor the clean-up.
- Mutation copies: one complete copy at a time per worker, deleted by the script that made it as soon as its result is saved.
- Claude may read `.local/test-runs/` (synthetic test records only). This opens no other part of `.local/`.

## Known limits

- Tests of one file can run in different processes, so a test that only works, or only fails, after another one can go unnoticed. Use
  `--workers 1` for a small file, or plain `pytest`, to check that.
- A changed or weakened assertion inside a test cannot be noticed; that is what review of the test changes is for.
- The folder checks protect against mistakes, not against a program of the same user that changes folders in the same instant.
- A program that a test starts in a process group of its own is not ended with the worker. No test does this now; avoid it.
- The lock covers poster tests started with the runner. Contract-generator tests, plain `pytest` and copies outside this checkout are not covered.
- Mac only. On Windows use `python -m pytest -q`.
