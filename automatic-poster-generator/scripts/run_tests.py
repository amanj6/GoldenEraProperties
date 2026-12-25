"""The shared test runner for the poster app (Mac, developers only; the app itself never uses it).

    .venv/bin/python scripts/run_tests.py full                  every test
    .venv/bin/python scripts/run_tests.py group money approval  whole protected groups
    .venv/bin/python scripts/run_tests.py files tests/test_footer.py
    .venv/bin/python scripts/run_tests.py groups                show the groups (runs nothing)
    .venv/bin/python scripts/run_tests.py clean                 remove leftovers of stopped runs (runs nothing)

Rules it keeps (docs/testing-policy.md says when to run what):
* One heavy run at a time. Workers end with the runner, even if it is killed; until then they hold its lock.
* Every worker gets its own new home, data, secrets, photo and trial folders and none of our switches or keys.
* Every test that was collected must be accounted for once. Anything missing makes the run INCOMPLETE.
* Two places, never mixed. Throwaway test data: .local/tmp/test-runner/, deleted only when its records are proven
  unchanged and show that every test ran to its end; anything uncertain stays. Records (logs, results): .local/test-runs/, never deleted by this script.
* Nothing is written or deleted through a link, in another owner's folder, on another disk or around a Git repository.
* Nothing is taken over from an earlier run except how long a test took and which tests there were. The first such list
  must agree with scripts/accepted_tests.json, which only a reviewed change can alter.

Result codes: 0 passed, 1 a test failed, 2 nothing was run, 3 incomplete, 4 another run is busy.
"""
from __future__ import annotations

import argparse
import contextlib
import fnmatch
import hashlib
import heapq
import json
import math
import os
import re
import shutil
import signal
import stat
import statistics
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
VERSION = 1
OWNER = "golden-era-test-runner"
GIB = 1024 ** 3
PASSED, FAILED, NOT_RUN, INCOMPLETE, BUSY = 0, 1, 2, 3, 4
MIN_FREE = {True: 15, False: 5}                                # GB needed to start a full run, any other run (provisional)
STOP_FREE = 2                                                  # GB; a running run stops itself below this
RUN_NAME = re.compile(r"run-[0-9]{8}-[0-9]{6}-[0-9a-f]{6}")

# The protected groups. A test file may belong to several; every file must belong to at least one (tests/test_runner.py).
GROUPS = {
    "money": "ai_1a auth_and_ai 2a_openai 2a_recovery 2a_readiness 2a_private_files 2c_private 2c_artwork 2c_cleanup 2c_readiness",
    "approval": "0b_final 1b_* r2 r3a today trust 2a_single_flyer video_hold",
    "regulatory": "reg_* 2b_permits 2b_real_reader 1b_claims 1b_expiry",
    "data": "sync recovery r2 phone_node whatsapp 1b_contacts",
    "picture": "footer posters carousels photos deals video 2c_designs reg_picture 2b_real_reader r3a",
    "content": "news swipe_auto round3 2a_facts 2a_reading reg_purpose reg_general",
    "runner": "runner",
}
# What decides a result. The family's own photos are never read.
SOURCE = ("app", "scripts", "static", "tests", "photos", "requirements.txt", "requirements-dev.txt", "requirements-qr.txt")
PRIVATE = ("photos/my-photos",)
# Folders that a few tests make themselves, outside their own folder. Only reported if they stay behind.
STRAYS = ("sentinel-1a-*", "tmp/pytest-1a-*", "tmp/link-1a-*")


class Stop(Exception):
    """Nothing (more) can be run; the text says why."""

    def __init__(self, text: str, code: int = NOT_RUN):
        super().__init__(text)
        self.code = code


def shared_base(app: Path) -> Path:
    """The .local folder of the one real checkout, also for a worktree or a throwaway copy inside that .local."""
    parts = app.parts
    return Path(*parts[:parts.index(".local") + 1]) if ".local" in parts else app.parent / ".local"


def group_files(name: str, tests: Path) -> list[str]:
    names = sorted(p.stem[5:] for p in tests.glob("test_*.py"))
    return [f"tests/test_{n}.py" for n in names if any(fnmatch.fnmatch(n, g) for g in GROUPS[name].split())]


# ------------------------------------------------------------------ files

def write_json(path: Path, data) -> None:
    """All or nothing. Every writer has a new file of its own, so two at once cannot mix, and no link is followed."""
    tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex}.new")
    try:
        with open(tmp, "x") as f:
            json.dump(data, f, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def flush_disk(folder: Path) -> None:
    """Also empty the drive's own memory, so that a power cut cannot lose records whose test data is already deleted."""
    import fcntl
    fd = os.open(folder, os.O_RDONLY)
    try:
        os.fsync(fd)
        with contextlib.suppress(OSError):                     # not every disk offers it
            fcntl.fcntl(fd, getattr(fcntl, "F_FULLFSYNC", fcntl.F_GETFD))
    finally:
        os.close(fd)


def read_json(path: Path):
    """None if the file is not there; ValueError if it is damaged."""
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return None


def digest(path: Path) -> str:
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def fingerprint(app: Path) -> str:
    """One fingerprint of everything that decides a test result, so a report names an exact version."""
    h = hashlib.sha256()
    for top in SOURCE:
        root = app / top
        files = [root] if root.is_file() else sorted(p for p in root.rglob("*") if p.is_file() or p.is_symlink())
        for p in files:
            rel = p.relative_to(app).as_posix()
            if "__pycache__" in rel or p.name == ".DS_Store" or rel.startswith(PRIVATE):
                continue
            h.update(f"{rel}\0{os.readlink(p) if p.is_symlink() else digest(p)}\n".encode())
    return h.hexdigest()


look = os.lstat                                                # never follows a link


def chain_problem(path: Path, inside: Path | None = None) -> str:
    """Why a folder may not be used; "" if it may. Every folder above it counts as well: one link there would send
    everything somewhere else. From the first folder of ours downwards all must be ours; above it only the system's.
    From ``inside`` (our .local) downwards all must be on the checkout's own disk and in no other Git repository."""
    if not path.is_absolute() or ".." in path.parts:
        return f"{path} is not a plain full path"
    ours, disk = False, None
    if inside is not None:
        if not path.is_relative_to(inside):
            return f"{path} is not inside {inside}"
        disk = look(inside.parent).st_dev
    for p in [*reversed(path.parents), path]:
        st = look(p)
        if not stat.S_ISDIR(st.st_mode):
            return f"{p} is a link or not a folder"
        if st.st_uid != os.getuid() and (ours or st.st_uid != 0):
            return f"{p} belongs to somebody else"
        ours = ours or st.st_uid == os.getuid()
        if inside is not None and p.is_relative_to(inside):
            if st.st_dev != disk:
                return f"{p} is on another disk"
            if os.path.lexists(p / ".git"):
                return f"{p} is a Git repository or worktree"
    return "" if ours else f"{path} belongs to somebody else"


def real_dir(path: Path, inside: Path | None = None) -> Path:
    """Make a folder of ours, one step at a time, so that nothing is ever made behind a link."""
    try:
        for p in [*reversed(path.parents), path]:
            above = inside if inside is not None and p.parent.is_relative_to(inside) else None
            if ".." not in path.parts and not os.path.lexists(p) and not chain_problem(p.parent, above):
                with contextlib.suppress(FileExistsError):     # another run made it just now
                    p.mkdir()
        why = chain_problem(path, inside)
    except OSError as e:
        why = f"{path}: {e.strerror}"
    if why:
        raise Stop(f"{why}. Nothing was run.")
    return path


def tree_problem(root: Path) -> str:
    """Why a folder may not be deleted as a whole; "" if it may. Links in it are only unlinked, never followed."""
    def cannot_read(e):
        raise e
    disk = look(root.parent).st_dev
    for folder, dirs, files in os.walk(root, onerror=cannot_read):
        names = {n.lower() for n in dirs + files}
        if ".git" in names or {"head", "objects", "refs"} <= names:
            return f"{folder} is a Git repository or worktree"
        for p in [Path(folder), *(Path(folder, n) for n in files)]:
            st = look(p)
            if st.st_uid != os.getuid():
                return f"{p} belongs to somebody else"
            if st.st_dev != disk:
                return f"{p} is on another disk"
    return ""


def size_of(root: Path) -> int:
    total = 0
    for folder, _, names in os.walk(root):
        for n in names:
            with contextlib.suppress(OSError):
                total += os.lstat(os.path.join(folder, n)).st_blocks * 512
    return total


def free_space(path: Path) -> int:
    return shutil.disk_usage(path).free


def gib(n: float) -> str:
    return f"{n / GIB:.1f} GB" if n >= GIB / 10 else f"{n / 1024 ** 2:.0f} MB"


def remove(d: Path) -> None:
    """Delete one run's folder, its owner mark last: if this is interrupted, the next sweep still recognises the rest."""
    for p in sorted(d.iterdir()):
        if p.name == "owner.json":
            continue
        shutil.rmtree(p) if p.is_dir() and not p.is_symlink() else p.unlink()
    if left := [p.name for p in d.iterdir() if p.name != "owner.json"]:
        raise OSError(f"{', '.join(left)} came back while {d} was deleted")
    (d / "owner.json").unlink(missing_ok=True)
    d.rmdir()


# ------------------------------------------------------------------ locks

def take_lock(path: Path, wait: float = 0, make: bool = True) -> int | None:
    """An exclusive lock that the Mac lets go of when the last process holding it ends. None: somebody else has it."""
    import fcntl
    fd = os.open(path, os.O_RDWR | os.O_NOFOLLOW | (os.O_CREAT if make else 0), 0o600)
    end = time.monotonic() + wait
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return fd
        except BlockingIOError:
            if time.monotonic() >= end:
                os.close(fd)
                return None
            time.sleep(min(1, max(0.05, end - time.monotonic())))


def note_in(fd: int, data: dict) -> None:
    os.ftruncate(fd, 0)
    os.pwrite(fd, json.dumps(data).encode(), 0)


def heavy_lock(records: Path, wait: float, about: dict) -> int:
    path = records / "heavy.lock"
    fd = take_lock(path)
    if fd is None:
        try:
            who = json.loads(path.read_text())
            text = f"{who['what']}, started {who['started']} (process {who['pid']}, run {who['run']})"
        except (ValueError, KeyError, OSError):
            text = "a run that left no details"
        print(f"Another heavy test run is busy: {text}.", flush=True)
        if wait:
            print(f"Waiting up to {wait / 60:.0f} minutes for it.", flush=True)
            fd = take_lock(path, wait)
    if fd is None:
        raise Stop("Nothing was run. Try again when the other run has finished, or use --wait MINUTES.", BUSY)
    note_in(fd, about)
    return fd


# ------------------------------------------------------------------ throwaway data

RECORDS = (".log", ".jsonl", ".spec.json")


def unfinished(code: int | None, events: list[dict], ids: list[str] | None) -> str:
    """Why a worker did not do all it was asked to, by its own steps and by how it ended; "" if it did. Failed tests that
    ran to their end are complete. ``ids`` None: it only had to list the tests."""
    ends = [e["end"] for e in events if "end" in e]
    if not ends:
        return f"stopped before the end (code {code})"
    if len(ends) != 1 or "end" not in events[-1]:
        return "its steps do not end once, at the end"
    tests = results_of(events)
    if ids is None:
        lists = [e["collected"] for e in events if "collected" in e]
        return "" if code == ends[0] == 0 and len(lists) == 1 and lists[0] and not tests else f"the tests could not be listed (code {code})"
    if code != ends[0] or code != int(any(t["result"] == "failed" for t in tests.values())):
        return f"pytest ended with code {code}, which does not fit its results"
    if not ids or set(tests) != set(ids) or any(t["runs"] != 1 or not t["finished"] or t["result"] == "unresolved" for t in tests.values()):
        return "not every test it was given ran once to its end"
    return ""


def part_problem(rec: Path, name: str) -> str:
    """Why a part's records do not prove that it ran completely; "" if they do. The one rule before its test data is
    deleted, for finish(), close() and sweep(). Intact records of a crash prove only the crash, so its data stays."""
    try:
        r = read_json(rec / f"{name}.result.json")
        if r is None:
            return f"{name} has no result record"
        if r["name"] != name or set(r["files"]) != {name + end for end in RECORDS}:
            return f"the result record of {name} is not complete"
        for f in (*r["files"], f"{name}.result.json"):
            if not stat.S_ISREG(look(rec / f).st_mode):
                return f"{f} is not an ordinary file"
        if any(digest(rec / f) != h for f, h in r["files"].items()):
            return f"the records of {name} have changed"
        events = read_events(rec / f"{name}.jsonl")
        if any("damaged" in e for e in events):
            return f"the record of {name} has damaged lines"
        if r["tests"] != results_of(events):
            return f"the result record of {name} does not fit its log"
        plan, ids = read_json(rec / "plan.json"), read_json(rec / f"{name}.spec.json")["ids"]
        if (ids is None) != (name == "collect"):
            return f"the order of {name} does not fit its name"
        if plan["state"] == "running" and (set(ids) - set(plan["ids"]) if ids is not None else
                                           [i for e in events for i in e.get("collected", ())] != plan["ids"]):
            return f"the tests of {name} do not fit its plan"
        why = r["problem"] or unfinished(r["code"], events, ids)
        return f"{name} is not complete: {why}" if why else ""
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        return f"the records of {name} cannot be read ({type(e).__name__})"


def only_folders(root: Path) -> bool:
    """Nothing in it that could be evidence. What cannot be read counts as something."""
    try:
        return all(stat.S_ISDIR(look(x).st_mode) for x in root.rglob("*"))
    except OSError:
        return False


def run_problem(d: Path, rec: Path) -> str:
    """Why one run's test data must stay; "" if everything in it is recorded. The one rule for every whole deletion.

    A plan alone proves nothing: each part with files needs its own proven records. Whatever the plan does not know stays."""
    try:
        if why := chain_problem(d) or chain_problem(rec):
            return why
        try:
            p = read_json(rec / "plan.json")
            if p is None:
                return "its records are missing"
            if p["run"] != rec.name or p["state"] not in ("preparing", "running"):
                return "its plan does not match"
            parts = {"collect", *(p["parts"] if p["state"] == "running" else ())}
        except (ValueError, KeyError, TypeError, AttributeError):
            return "its plan is damaged"
        for e in sorted(d.iterdir()):
            if e.name == "owner.json":
                continue
            if e.is_symlink() or not e.is_dir():
                return f"{e.name} is not known to its plan"
            if e.name == "pycache" or only_folders(e):
                continue                                       # compiled Python only, or folders without anything in them
            if e.name not in parts:
                return f"{e.name} is not known to its plan"
            if why := part_problem(rec, e.name):
                return why
        return tree_problem(d)
    except OSError as e:
        return f"it cannot be checked: {e.strerror}"


def sweep(scratch: Path, records: Path) -> dict:
    """Delete throwaway data that this runner made for runs that are over and proven recorded. The rest is only reported."""
    done, kept, freed = [], [], 0
    for d in sorted(scratch.iterdir()):
        why, fd = None, None
        mark = d / "owner.json"
        try:
            if d.is_symlink() or not d.is_dir() or not RUN_NAME.fullmatch(d.name):
                why = "kept on purpose, a person must decide" if d.name.startswith("kept-") else "not made by this runner"
            elif not any(d.iterdir()) and time.time() - look(d).st_mtime > 3600:
                d.rmdir()                                      # the last step of an interrupted deletion; never a run that is just starting
                done.append(d.name)
                continue
            elif mark.is_symlink() or not mark.is_file():
                why = "no owner mark"
            else:
                fd = take_lock(mark, make=False)               # never make one: the run may be ending just now
                if fd is None:
                    continue                                   # still running
                try:
                    if json.loads(mark.read_text()) != {"owner": OWNER, "run": d.name}:
                        why = "owner mark does not match"
                except ValueError:
                    why = "owner mark cannot be read"
                why = why or run_problem(d, records / d.name)
            if why:
                kept.append(f"{d.name}: {why} ({gib(size_of(d))})")
            else:
                n = size_of(d)
                remove(d)
                freed += n
                done.append(d.name)
        except OSError as e:
            kept.append(f"{d.name}: {e.strerror or e}")
        finally:
            if fd is not None:
                os.close(fd)
    return {"removed": done, "kept": kept, "freed": freed}


FOLDERS = ("home", "data", "photos", "secrets", "base", "trial", "tmp")


def make_folders(root: Path) -> None:
    """Every folder a worker needs, made and tried before any worker starts."""
    for name in FOLDERS:
        (root / name).mkdir(parents=True)
    probe = root / "tmp" / "probe"
    probe.write_bytes(b"x")
    probe.unlink()


def worker_env(root: Path, cache: Path) -> dict:
    """Only harmless settings are passed on: no key, switch, proxy or Python setting of the window that started this."""
    env = {k: v for k, v in os.environ.items() if k in ("PATH", "USER", "LOGNAME", "SHELL", "TZ", "LANG") or k.startswith("LC_")}
    env.update(HOME=str(root / "home"), TMPDIR=str(root / "tmp"), GEP_DATA_DIR=str(root / "data"),
               GEP_MY_PHOTOS_DIR=str(root / "photos"), GEP_SECRETS_DIR=str(root / "secrets"), GEP_BASE_DIR=str(root / "base"),
               GEP_AI_TRIAL_DIR=str(root / "trial"), GEP_HOST="127.0.0.1", GEP_NO_BROWSER="1",
               PYTHONPYCACHEPREFIX=str(cache))         # made new for each run, so it can never be out of date
    return env


# ------------------------------------------------------------------ inside a worker

def plain(reason) -> str:
    return str(reason).removeprefix("Skipped: ").split("\n")[0][:300]


class Recorder:
    """A pytest plugin: keeps only the wanted tests and writes one line for everything that happens, at once."""

    def __init__(self, spec: dict):
        self.want = set(spec["ids"]) if spec["ids"] is not None else None
        self.out = open(spec["events"], "a", buffering=1)

    def say(self, **line) -> None:
        self.out.write(json.dumps(line) + "\n")

    def pytest_collection_modifyitems(self, session, config, items):
        if self.want is None:
            self.say(collected=[i.nodeid for i in items])
        else:
            items[:] = [i for i in items if i.nodeid in self.want]

    def pytest_collectreport(self, report):
        if report.failed:
            self.say(broken=report.nodeid or "tests")
        elif report.skipped:                                   # a whole file that skips itself never shows its tests
            self.say(left_out=report.nodeid, reason=plain(report.longrepr[2] if isinstance(report.longrepr, tuple) else report.longrepr))

    def pytest_runtest_logstart(self, nodeid, location):
        self.say(start=nodeid)

    def pytest_runtest_logreport(self, report):
        reason = ""
        if report.skipped:
            reason = report.longrepr[2] if isinstance(report.longrepr, tuple) else str(getattr(report, "wasxfail", ""))
        elif report.failed:
            crash = getattr(report.longrepr, "reprcrash", None)
            reason = str(crash.message if crash else report.longrepr).split("\n")[0]
        self.say(test=report.nodeid, when=report.when, outcome=report.outcome, secs=round(report.duration, 4),
                 xfail=hasattr(report, "wasxfail"), reason=plain(reason))

    def pytest_runtest_logfinish(self, nodeid, location):
        self.say(finish=nodeid)

    def pytest_sessionfinish(self, session, exitstatus):
        self.say(end=int(exitstatus))


def worker(spec_file: str) -> int:
    spec = json.loads(Path(spec_file).read_text())

    alive = os.dup(0)                                          # pytest puts something else in place of 0

    def end_with_the_runner():
        os.read(alive, 1)                                          # returns only when the runner is gone, even if it was killed
        os.killpg(os.getpgrp(), signal.SIGKILL)                # our own group: this worker and what its tests started
    threading.Thread(target=end_with_the_runner, daemon=True).start()
    sys.path[0] = spec["app"]                                  # as "python -m pytest" does
    sys.argv = ["pytest"]
    import pytest
    args = ["-q", "-p", "no:cacheprovider", f"--basetemp={spec['root']}/bt", "-o", "tmp_path_retention_policy=none",
            f"--rootdir={spec['app']}"]
    return int(pytest.main(args + (["--collect-only"] if spec["ids"] is None else []) + spec["files"], plugins=[Recorder(spec)]))


# ------------------------------------------------------------------ planning and counting

def plan(ids: list[str], secs: dict, workers: int) -> list[dict]:
    """Balanced parts: neighbours in a file stay together and in order, the longest parts come first."""
    known: dict[str, list[float]] = {}
    for i in ids:
        if i in secs:
            known.setdefault(i.split("::")[0], []).append(secs[i])
    guess = {f: statistics.median(v) for f, v in known.items()}
    cost = [max(0.02, secs.get(i, guess.get(i.split("::")[0], 0.5))) for i in ids]
    total = sum(cost)
    count = max(1, min(workers * 5, len(ids), math.ceil(total / 5)))
    chunks: list[tuple[float, list[int]]] = []
    for n, i in enumerate(ids):
        if chunks and chunks[-1][0] < total / count / 4 and ids[chunks[-1][1][-1]].split("::")[0] == i.split("::")[0]:
            chunks[-1] = (chunks[-1][0] + cost[n], chunks[-1][1] + [n])
        else:
            chunks.append((cost[n], [n]))
    heap: list[tuple[float, int, list[int]]] = [(0.0, k, []) for k in range(count)]
    for c, members in sorted(chunks, key=lambda x: -x[0]):
        t, k, have = heapq.heappop(heap)
        heapq.heappush(heap, (t + c, k, have + members))
    parts = sorted((p for p in heap if p[2]), key=lambda p: -p[0])
    return [{"ids": [ids[n] for n in sorted(m)], "expected_secs": round(t, 1)} for t, _, m in parts]


def read_events(path: Path) -> list[dict]:
    lines = []
    if path.exists():
        for raw in path.read_text(errors="replace").splitlines():
            try:
                line = json.loads(raw)
            except ValueError:
                line = {"damaged": True}
            lines.append(line if isinstance(line, dict) else {"damaged": True})
    return lines


WORST = ("failed", "xfailed", "skipped", "xskipped", "xpassed", "passed")


def results_of(events: list[dict]) -> dict:
    """What happened to each test of one part. Only a test that finished every step has a result."""
    tests: dict[str, dict] = {}
    for e in events:
        if "start" in e:
            t = tests.setdefault(e["start"], {"runs": 0, "steps": {}, "finished": False, "secs": 0.0, "reason": ""})
            t["runs"] += 1
        elif "test" in e and e["test"] in tests:
            t = tests[e["test"]]
            step = "x" + e["outcome"] if e["xfail"] else e["outcome"]
            t["steps"][e["when"]] = min(step, t["steps"].get(e["when"], step), key=WORST.index)      # a subtest reports as well
            t["secs"] = round(t["secs"] + e["secs"], 4)
            t["reason"] = t["reason"] or e["reason"]
        elif "finish" in e and e["finish"] in tests:
            tests[e["finish"]]["finished"] = True
    for t in tests.values():
        s = t["steps"]
        if "failed" in s.values() or "xfailed" in s.values():
            t["result"] = "failed"
        elif not t["finished"] or "teardown" not in s:
            t["result"] = "unresolved"
        elif "skipped" in s.values():
            t["result"] = "skipped"
        elif "xskipped" in s.values():
            t["result"] = "expected failure"
        elif s.get("call") == "xpassed":
            t["result"] = "unexpected pass"
        elif s.get("call") == "passed":
            t["result"] = "passed"
        else:
            t["result"] = "unresolved"
    return tests


KINDS = ("passed", "failed", "skipped", "expected failure", "unexpected pass", "unresolved")
WEAKER = ("skipped", "expected failure", "unexpected pass")          # results that check less than a plain pass


def account(expected: list[str], parts: list[dict]) -> dict:
    """Every expected test exactly once. The counts must add up, whatever a worker says about itself."""
    problems, tests = [], {}
    wanted = set(expected)
    if len(wanted) != len(expected):
        problems.append(f"{len(expected) - len(wanted)} tests share a name with another test")
    for p in parts:
        if p.get("problem"):
            problems.append(f"part {p['name']}: {p['problem']}")
        for i, t in p["tests"].items():
            if i not in wanted:
                problems.append(f"not expected, but run: {i}")
            elif i in tests or t["runs"] != 1:
                problems.append(f"run more than once: {i}")
            if i not in tests or t["result"] == "failed":
                tests[i] = t
    for i in expected:
        tests.setdefault(i, {"result": "unresolved", "secs": 0.0, "reason": "never started"})
    counts = {k: sum(tests[i]["result"] == k for i in wanted) for k in KINDS}
    if counts["unresolved"]:
        problems.append(f"{counts['unresolved']} of {len(wanted)} tests have no result")
    if sum(counts.values()) != len(wanted):
        problems.append("the counts do not add up")
    return {"tests": tests, "counts": counts, "expected": len(wanted), "problems": problems}


def compare(known: dict | None, ids: list[str], files: list[str] | None, tests: dict, left_out: dict) -> list[str]:
    """Tests that the known list has and this run lost, or that now check less. ``files`` None: all."""
    if known is None:
        return ["there is no accepted list of tests to compare with"]
    have, old, reasons = set(ids), known["tests"], known.get("reasons", {})
    lost = [i for i in old if i not in have and (files is None or i.split("::")[0] in files)]
    weaker = [i for i in ids if tests[i]["result"] in WEAKER]
    new = [i for i in weaker if old.get(i) != tests[i]["result"]]
    other = [i for i in weaker if i not in new and i in reasons and reasons[i] != tests[i]["reason"]]
    return ([f"no longer there: {i}" for i in lost]
            + [f"newly {'skipped' if tests[i]['result'] == 'skipped' else 'marked as expected to fail'}: {i} ({tests[i]['reason']})" for i in new]
            + [f"now {tests[i]['result']} for another reason: {i} ({tests[i]['reason']})" for i in other]
            + [f"file newly skips itself: {f} ({why})" for f, why in left_out.items() if f not in known["left_out"]])


def accepted_list(app: Path) -> dict | None:
    """The reviewed list that the first full run must agree with (scripts/accepted_tests.json)."""
    a = read_json(app / "scripts" / "accepted_tests.json")
    if a is None:
        return None
    ids = [f"{f}::{n}" for f, names in a["tests"].items() for n in names]
    skips = dict(a["skips"])
    if len(set(ids)) != len(ids) or not set(skips) <= set(ids):
        raise ValueError("the list contradicts itself")
    return {"tests": {i: "skipped" if i in skips else "passed" for i in ids}, "reasons": skips, "left_out": {}}


def last_full(path: Path) -> dict:
    """What the last complete full run found."""
    b = read_json(path)
    if not (b["tests"] and set(b["tests"].values()) <= {"passed", *WEAKER} and isinstance(b["left_out"], dict)):
        raise ValueError("not a list of a complete run")
    return b


# ------------------------------------------------------------------ one run

class Run:
    def __init__(self, app: Path, base: Path, args):
        self.app, self.base, self.args = app, base, args
        self.name = f"run-{datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:6]}"
        self.records, self.scratch = base / "test-runs", base / "tmp" / "test-runner"
        self.rec, self.tmp = self.records / self.name, self.scratch / self.name
        self.locks: list[int] = []
        self.live: dict[str, dict] = {}
        self.kept: list[str] = []                              # why this run's test data must stay
        self.mine = False                                      # True once self.tmp was made and marked by this run
        self.peak = 0

    # -- workers
    def start(self, name: str, files: list[str], ids: list[str] | None) -> dict:
        root = self.tmp / name
        spec = {"app": str(self.app), "root": str(root), "files": files, "ids": ids, "events": str(self.rec / f"{name}.jsonl")}
        write_json(self.rec / f"{name}.spec.json", spec)
        with open(self.rec / f"{name}.log", "wb") as log:
            proc = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--worker", str(self.rec / f"{name}.spec.json")],
                                    cwd=self.app, env=worker_env(root, self.tmp / "pycache"), stdin=subprocess.PIPE, stdout=log,
                                    stderr=subprocess.STDOUT, start_new_session=True, pass_fds=self.locks)
        now = time.monotonic()
        part = {"name": name, "proc": proc, "ids": ids, "began": now, "moved": now, "seen": -1}
        self.live[name] = part
        return part

    @staticmethod
    def kill(part: dict) -> None:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(part["proc"].pid, signal.SIGKILL)        # its own group only: this worker and what it started
        part["proc"].wait()
        part["proc"].stdin.close()

    def finish(self, part: dict, problem: str = "") -> dict:
        """Read and check a part's records first; only then delete its throwaway data."""
        self.kill(part)                                        # also ends anything a test left running
        self.live.pop(part["name"], None)
        name, code = part["name"], part["proc"].returncode
        events = read_events(self.rec / f"{name}.jsonl")
        tests = results_of(events)
        problem = problem or unfinished(code, events, part["ids"])
        if any("damaged" in e for e in events):
            problem = problem or "its record has damaged lines"
        done = {"name": name, "secs": round(time.monotonic() - part["began"], 1), "code": code, "problem": problem, "tests": tests,
                "collected": next((e["collected"] for e in events if "collected" in e), None),
                "broken": [e["broken"] for e in events if "broken" in e],
                "left_out": {e["left_out"]: e["reason"] for e in events if "left_out" in e}}
        self.peak = max(self.peak, size_of(self.tmp))
        try:
            for end_of_name in RECORDS:                        # on the disk before anything that depends on them is deleted
                with open(self.rec / (name + end_of_name), "rb") as f:
                    os.fsync(f.fileno())
            write_json(self.rec / f"{name}.result.json", done | {"files": {name + s: digest(self.rec / (name + s)) for s in RECORDS}})
            flush_disk(self.rec)
            why = part_problem(self.rec, name)
        except OSError as e:
            why = f"{name}: {e.strerror}"
        if why:
            done["problem"] = problem or f"its records could not be kept ({why})"
        else:
            try:
                why = chain_problem(self.tmp, self.base) or tree_problem(self.tmp / name)
            except OSError as e:
                why = f"{name}: {e.strerror}"
        if why:
            if not only_folders(self.tmp / name):              # nothing in it: nothing to keep
                self.kept.append(why)
        else:
            shutil.rmtree(self.tmp / name, ignore_errors=True)  # what this leaves goes with the run's folder
        return done

    def space(self) -> None:
        free, used = free_space(self.base), size_of(self.tmp)
        self.peak = max(self.peak, used)
        if free < self.args.stop_free * GIB:
            raise Stop(f"Stopped: only {gib(free)} of disk space is left (limit {self.args.stop_free:g} GB).", INCOMPLETE)
        if used > self.args.max_scratch * GIB:
            raise Stop(f"Stopped: this run's test data grew to {gib(used)} (limit {self.args.max_scratch:g} GB).", INCOMPLETE)

    def drive(self, parts: list[dict], workers: int) -> tuple[list[dict], str]:
        """Run the parts, at most ``workers`` at once. Returns what finished and why it stopped early, if it did."""
        waiting, done, looked = list(parts), [], 0.0
        try:
            while waiting or self.live:
                while waiting and len(self.live) < workers:
                    p = waiting.pop(0)
                    self.start(p["name"], p["files"], p["ids"])
                time.sleep(0.05)
                now = time.monotonic()
                for part in list(self.live.values()):
                    if part["proc"].poll() is not None:
                        done.append(self.finish(part))
                        if len(parts) > 1:
                            print(f"  {len(done)} of {len(parts)} parts done", flush=True)
                        continue
                    with contextlib.suppress(OSError):
                        size = os.stat(self.rec / f"{part['name']}.jsonl").st_size
                        if size != part["seen"]:
                            part.update(seen=size, moved=now)
                    if now - part["moved"] > self.args.stall:
                        done.append(self.finish(part, f"no progress for {self.args.stall:g} seconds, stopped"))
                if now - looked > 5:
                    looked = now
                    self.space()
            return done, ""
        except (Stop, KeyboardInterrupt) as e:
            why = str(e) or "Stopped by the person or program that started it."
            return done + [self.finish(p, "stopped with the whole run") for p in list(self.live.values())], why

    # -- the whole run
    def go(self, what: str, files: list[str], full: bool) -> int:
        a = self.args
        if full and a.quick:
            raise Stop("A full run is never a quick one. Leave --quick out.")
        real_dir(self.records, self.base)
        real_dir(self.scratch, self.base)
        about = {"what": what, "run": self.name, "pid": os.getpid(), "started": f"{datetime.now():%Y-%m-%d %H:%M}"}
        if not a.quick:
            self.locks.append(heavy_lock(self.records, a.wait * 60, about))
            swept = sweep(self.scratch, self.records)           # never by a quick run: it may start beside another one
            if swept["removed"]:
                print(f"Removed test data of {len(swept['removed'])} stopped run(s): {gib(swept['freed'])}.")
            for k in swept["kept"]:
                print(f"Left alone in {self.scratch}: {k}")
        free, need = free_space(self.base), max(MIN_FREE[full], a.min_free or 0)
        if free < need * GIB:
            raise Stop(f"Not started: {gib(free)} of disk space is free, {need:g} GB is needed.")
        self.rec.mkdir()
        write_json(self.rec / "plan.json", about | {"version": VERSION, "state": "preparing"})
        self.tmp.mkdir()
        fd = take_lock(self.tmp / "owner.json", 30)          # a sweep may be looking at it
        if fd is None:
            raise Stop(f"{self.tmp} is in use by something else.")
        note_in(fd, {"owner": OWNER, "run": self.name})
        self.locks.append(fd)
        self.mine = True
        strays = self.strays()
        source = fingerprint(self.app)
        began = time.monotonic()

        make_folders(self.tmp / "collect")
        got, why = self.drive([{"name": "collect", "files": files, "ids": None}], 1)
        ids = got[0]["collected"] if got else None
        if why or got[0]["problem"] or got[0]["broken"] or not ids:
            raise Stop((why or f"The tests could not be listed: {', '.join(got[0]['broken']) or got[0]['problem'] or 'none found'}.")
                       + f" See {self.rec / 'collect.log'}", INCOMPLETE if why else NOT_RUN)
        left_out = got[0]["left_out"]
        if a.quick and len(ids) > a.quick_max:
            raise Stop(f"--quick is for at most {a.quick_max} tests; this is {len(ids)}. Leave --quick out.")
        workers = 1 if a.quick else a.workers
        times = self.times()
        parts = plan(ids, times["tests"], workers)
        for n, p in enumerate(parts, 1):
            p.update(name=f"p{n:02d}", files=list(dict.fromkeys(i.split("::")[0] for i in p["ids"])))
            make_folders(self.tmp / p["name"])
        write_json(self.rec / "plan.json", about | {"version": VERSION, "state": "running", "full": full, "files": files, "workers": workers, "source": source,
                                                   "commit": self.commit(), "python": sys.version.split()[0], "ids": ids, "left_out": left_out,
                                                   "parts": {p["name"]: p["expected_secs"] for p in parts}})
        print(f"{what}: {len(ids)} tests in {len(parts)} parts, {workers} at a time. Records: {self.rec}", flush=True)
        done, why = self.drive(parts, workers)
        wall = time.monotonic() - began

        acc = account(ids, done)
        if why:
            acc["problems"].insert(0, why)
        if fingerprint(self.app) != source:
            acc["problems"].append("app or test files changed during the run, so the results belong to no single version")
        # A reason on the command line is enough for a change since a complete full run, never for the first list itself.
        last, known = self.records / "baseline.json", None
        first = not os.path.lexists(last)
        source_of = "the accepted list (scripts/accepted_tests.json)" if first else "the last complete full run"
        try:
            known = accepted_list(self.app) if first else last_full(last)
            changed = compare(known, ids, None if full else files, acc["tests"], left_out)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            known, changed = None, [f"the list of {source_of} is damaged, so nothing could be compared"]
        excusable = known is not None and not (full and first)
        if changed and not (excusable and a.accept_changed_tests):
            acc["problems"].append(f"{len(changed)} difference(s) from {source_of}; " + (
                'if intended, give --accept-changed-tests "reason"' if excusable else "this needs a reviewed correction, a reason here is not enough"))
        verdict = "FAILED" if acc["counts"]["failed"] else "INCOMPLETE" if acc["problems"] else "PASSED"
        busy = sum(p["secs"] for p in done)
        left = [s for s in self.strays() if s not in strays]
        slow = sorted(((t["secs"], i) for i, t in acc["tests"].items()), reverse=True)[:15]
        before = times["runs"].get(what)
        summary = about | {
            "version": VERSION, "full": full, "verdict": verdict, "expected": acc["expected"], "counts": acc["counts"],
            "problems": acc["problems"], "changed_tests": changed, "compared_with": source_of,
            "new_tests": [i for i in ids if known and i not in known["tests"]], "accepted_because": a.accept_changed_tests,
            "source": source, "commit": self.commit(), "python": sys.version.split()[0], "wall_secs": round(wall, 1), "workers": workers,
            "busy_share": round(busy / max(0.1, wall * min(workers, len(parts))), 2), "previous_wall_secs": before,
            "parts": {p["name"]: p["secs"] for p in done}, "slowest": slow, "peak_test_data": self.peak, "strays": left,
            "left_out": left_out, "failed": {i: t["reason"] for i, t in acc["tests"].items() if t["result"] == "failed"},
            "skipped": {i: t["reason"] for i, t in acc["tests"].items() if t["result"] in WEAKER}}
        write_json(self.rec / "summary.json", summary)
        report = self.report(summary)
        (self.rec / "report.txt").write_text(report)
        if verdict == "PASSED" and full:                       # only a full run gets here with the heavy lock, so never two at once
            write_json(self.records / "baseline.json", {
                "run": self.name, "compared_with": source_of, "left_out": left_out, "tests": {i: acc["tests"][i]["result"] for i in ids},
                "reasons": {i: acc["tests"][i]["reason"] for i in ids if acc["tests"][i]["result"] in WEAKER}})
        self.save_times({i: t["secs"] for i, t in acc["tests"].items() if t["result"] == "passed"}, {what: round(wall, 1)} if verdict == "PASSED" else {})
        print(report)
        return {"PASSED": PASSED, "FAILED": FAILED, "INCOMPLETE": INCOMPLETE}[verdict]

    def times(self) -> dict:
        """Only used for balancing, so a missing or damaged file does no harm."""
        try:
            t = read_json(self.records / "timings.json")
            return {"tests": {k: float(v) for k, v in t["tests"].items()}, "runs": dict(t["runs"])}
        except (ValueError, KeyError, TypeError, AttributeError):
            return {"tests": {}, "runs": {}}

    def save_times(self, tests: dict, runs: dict) -> None:
        """Added to what is there now, not to what was there when this run began: quick runs may end at the same time."""
        fd = take_lock(self.records / "timings.lock", 10)
        if fd is None:
            return                                             # only balancing suffers
        try:
            t = self.times()
            write_json(self.records / "timings.json", {"tests": t["tests"] | tests, "runs": t["runs"] | runs})
        finally:
            os.close(fd)

    def strays(self) -> list[str]:
        local = self.app.parent / ".local"
        return sorted(str(p) for s in STRAYS for p in local.glob(s))

    def commit(self) -> str:
        env = {"PATH": os.environ.get("PATH", ""), "HOME": os.environ.get("HOME", ""), "GIT_OPTIONAL_LOCKS": "0"}
        try:
            head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.app, env=env, capture_output=True, text=True, timeout=20)
            edits = subprocess.run(["git", "status", "--porcelain", "--", *SOURCE], cwd=self.app, env=env, capture_output=True, text=True, timeout=60)
        except (OSError, subprocess.TimeoutExpired):
            return "unknown"
        return (head.stdout.strip() + (" with uncommitted changes" if edits.stdout.strip() else "")) if head.returncode == 0 else "unknown"

    def report(self, s: dict) -> str:
        c, lines = s["counts"], []
        kind = "Full suite" if s["full"] else "Targeted run (not a full pass)"
        lines.append(f"\n{s['verdict']}: {kind}, {s['what']}")
        lines.append(f"{s['expected']} tests = " + " + ".join(f"{c[k]} {k}" for k in KINDS))
        was = f" (last time {s['previous_wall_secs']:.0f} s)" if s["previous_wall_secs"] else ""
        lines.append(f"Time {s['wall_secs']:.0f} s{was}, {s['workers']} workers, busy {s['busy_share']:.0%}; most test data at once {gib(s['peak_test_data'])}")
        lines.append(f"Version {s['commit']}, source {s['source'][:16]}")
        lines.append(f"Compared with {s['compared_with']}")
        for title, rows in (("Problems", s["problems"]), ("Changed tests", s["changed_tests"]), ("New tests", s["new_tests"]),
                            ("Failed", [f"{i}: {r}" for i, r in s["failed"].items()]), ("Skipped or expected to fail", [f"{i}: {r}" for i, r in s["skipped"].items()]),
                            ("Files that skip themselves; their tests are not counted", [f"{f}: {r}" for f, r in s["left_out"].items()]),
                            ("Left behind by tests, not removed", s["strays"])):
            if rows:
                lines.append(f"{title} ({len(rows)}):")
                lines += [f"  {r}" for r in rows[:40]] + ([f"  ... and {len(rows) - 40} more in summary.json"] if len(rows) > 40 else [])
        if s["accepted_because"]:
            lines.append(f"Changed tests accepted because: {s['accepted_because']}")
        lines.append("Slowest:")
        lines += [f"  {t:.1f} s {i}" for t, i in s["slowest"]]
        size = size_of(self.records)
        if size > self.args.warn_records * GIB:
            lines.append(f"Records have grown to {gib(size)} in {self.records}. They are never deleted automatically; decide which old runs may go.")
        return "\n".join(lines) + "\n"

    def close(self) -> None:
        """Whatever happened: stop our own workers, write their records, then delete our own test data if all is proven."""
        for p in list(self.live.values()):
            try:
                self.finish(p, "stopped with the whole run")
            except Exception as e:                             # its records are then not proven, so its data stays
                self.kept.append(f"{p['name']}: {type(e).__name__}")
                self.kill(p)
        if self.mine and self.tmp.is_dir():
            try:
                unsafe = chain_problem(self.tmp, self.base)
                why = unsafe or "; ".join(self.kept) or run_problem(self.tmp, self.rec)
                if unsafe:                                     # not even a new name: it could be somewhere else by now
                    print(f"Nothing was tidied up: {unsafe}")
                elif why:                                        # another name, so that no later clean-up takes it for finished
                    self.tmp = self.tmp.rename(self.scratch / f"kept-{self.name}")
                    print(f"Test data left in {self.tmp}: {why}")
                else:
                    remove(self.tmp)
            except OSError as e:
                print(f"Could not tidy up {self.tmp}: {e}")
        for fd in self.locks:
            os.close(fd)                                       # never unlock: a worker that is still there keeps the lock


def choose(args, app: Path) -> tuple[str, list[str], bool]:
    every = sorted(f"tests/{p.name}" for p in (app / "tests").glob("test_*.py"))
    if args.command == "full":
        return "full suite", every, True
    if args.command == "group":
        names = sorted(set(args.names))
        if bad := [n for n in names if n not in GROUPS]:
            raise Stop(f"No such group: {', '.join(bad)}. Groups: {', '.join(GROUPS)}")
        files = sorted({f for n in names for f in group_files(n, app / "tests")})
        what = "group " + " + ".join(names)
    else:
        files = sorted({(Path(n) if Path(n).is_absolute() else app / n).resolve().relative_to(app).as_posix()
                        if (Path(n) if Path(n).is_absolute() else app / n).resolve().is_relative_to(app) else n for n in args.names})
        if bad := [f for f in files if f not in every]:
            raise Stop(f"Not a test file here: {', '.join(bad)}")
        what = "files " + " ".join(files)
    if not files:
        raise Stop("No test files were found.")
    return what, files, False


def number(low: float, high: float, kind=float):
    def check(text: str):
        n = kind(text)
        if not low <= n <= high:
            raise argparse.ArgumentTypeError(f"must be from {low:g} to {high:g}")
        return n
    return check


def main(argv: list[str], app: Path = APP, base: Path | None = None) -> int:
    if sys.platform.startswith("win"):
        print("This runner is for the Mac. On Windows use: python -m pytest -q")
        return NOT_RUN
    ap = argparse.ArgumentParser(prog="run_tests.py", description="Shared test runner (see docs/testing-policy.md)")
    ap.add_argument("command", choices=("full", "group", "files", "groups", "clean"))
    ap.add_argument("names", nargs="*")
    ap.add_argument("--workers", type=number(1, 8, int), default=min(6, max(1, (os.cpu_count() or 2) - 2)))
    ap.add_argument("--wait", type=number(0, 240), default=0, metavar="MINUTES", help="wait for another heavy run")
    ap.add_argument("--quick", action="store_true", help="a short check: one worker, few tests, allowed beside a heavy run")
    ap.add_argument("--stall", type=number(1, 7200), default=600, metavar="SECONDS", help="stop a part without progress")
    ap.add_argument("--min-free", type=number(0, 1000), metavar="GB", help="ask for more free space to start than 15 GB (full) or 5 GB (other runs)")
    ap.add_argument("--stop-free", type=number(STOP_FREE, 1000), default=STOP_FREE, metavar="GB", help="stop the run below this")
    ap.add_argument("--max-scratch", type=number(0, 20), default=4, metavar="GB", help="most test data of one run")
    ap.add_argument("--accept-changed-tests", metavar="REASON", default="")
    args = ap.parse_args(argv)
    args.quick_max, args.warn_records = 150, 0.5
    base = base or shared_base(app)
    if bool(args.names) != (args.command in ("group", "files")):
        ap.error("'group' and 'files' need names; the other commands take none")
    if args.command == "groups":
        for g in GROUPS:
            print(f"{g}: {' '.join(Path(f).stem[5:] for f in group_files(g, app / 'tests'))}")
        return PASSED
    least = MIN_FREE[args.command == "full"]
    if args.min_free is not None and args.min_free < least:
        ap.error(f"--min-free can only raise the limit of {least} GB")
    run = Run(app, base, args)

    def stop(*_):
        raise KeyboardInterrupt
    old = {s: signal.signal(s, stop) for s in (signal.SIGTERM, signal.SIGHUP)}
    try:
        if args.command == "clean":
            print(json.dumps(sweep(real_dir(run.scratch, base), real_dir(run.records, base)), indent=1))
            return PASSED
        return run.go(*choose(args, app))
    except Stop as e:
        print(e)
        return e.code
    except KeyboardInterrupt:
        print("Stopped before the tests were finished.")
        return INCOMPLETE
    finally:
        old[signal.SIGINT] = signal.getsignal(signal.SIGINT)
        for s in old:
            signal.signal(s, signal.SIG_IGN)                   # a second signal must not interrupt the clean-up
        run.close()
        for s, h in old.items():
            signal.signal(s, h)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--worker"]:
        sys.exit(worker(sys.argv[2]))
    sys.exit(main(sys.argv[1:]))
