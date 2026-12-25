"""The shared test runner (scripts/run_tests.py), tried on small made-up projects in this test's own folder: never on the
app's own tests, folders or lock."""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

APP = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(sys.platform.startswith("win"), reason="the runner is for the Mac only")
_spec = importlib.util.spec_from_file_location("gep_run_tests", APP / "scripts" / "run_tests.py")
rt = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rt)

OK = "def test_a(): pass\ndef test_b(): pass\n"


class Project:
    def __init__(self, root: Path, warm: Path):
        self.warm = warm
        self.app, self.base = root / "repo" / "poster", root / "repo" / ".local"
        (self.app / "tests").mkdir(parents=True)
        for d in ("app", "scripts", "static", "photos"):
            (self.app / d).mkdir()
        self.records, self.scratch = self.base / "test-runs", self.base / "tmp" / "test-runner"
        self.accept()

    def accept(self, *ids, **skips):
        """The accepted list that the first full run is compared with. ``skips``: test_x__test_a="reason"."""
        skips = {f"tests/{k.replace('__', '.py::', 1)}": why for k, why in skips.items()}
        tests: dict = {}
        for i in [*ids, *skips]:
            tests.setdefault(i.split("::")[0], []).append(i.split("::", 1)[1])
        (self.app / "scripts" / "accepted_tests.json").write_text(json.dumps({"skips": skips, "tests": tests}))

    def stopped(self) -> Path:
        """What a runner that was stopped during its deletion leaves: complete records, and data of its only part."""
        self.tests(x=OK)
        proven = self.warm / "proven"                                        # one real run, made once and copied for each test
        if not proven.exists():
            assert self.run("full") == rt.PASSED
            shutil.copytree(self.runs()[-1], proven / self.runs()[-1].name)
            shutil.rmtree(self.records)
        name = next(proven.iterdir()).name
        self.records.mkdir(parents=True, exist_ok=True)
        shutil.copytree(proven / name, self.records / name)
        d = self.scratch / name
        (d / "p01" / "data").mkdir(parents=True)
        (d / "p01" / "data" / "only-copy").write_text("evidence")
        (d / "owner.json").write_text(json.dumps({"owner": rt.OWNER, "run": name}))
        return d

    def tests(self, **files):
        for name, text in files.items():
            (self.app / "tests" / f"test_{name}.py").write_text(text)
        return self

    def run(self, *argv) -> int:
        return rt.main([str(a) for a in argv], app=self.app, base=self.base)

    def runs(self) -> list[Path]:
        return sorted((d for d in self.records.glob("run-*")), key=lambda d: d.stat().st_mtime_ns)

    def last(self) -> dict:
        return json.loads((self.runs()[-1] / "summary.json").read_text())

    def start(self, *argv) -> subprocess.Popen:
        """The same in another process, as another window would do it."""
        code = ("import importlib.util, sys; from pathlib import Path\n"
                f"s = importlib.util.spec_from_file_location('m', {str(APP / 'scripts' / 'run_tests.py')!r}); m = importlib.util.module_from_spec(s); s.loader.exec_module(m); m.free_space = lambda p: 100 * m.GIB\n"
                f"sys.exit(m.main({[str(a) for a in argv]!r}, app=Path({str(self.app)!r}), base=Path({str(self.base)!r})))")
        return subprocess.Popen([sys.executable, "-B", "-c", code], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

    def leftovers(self) -> list[str]:
        return [p.name for p in self.scratch.iterdir()] if self.scratch.exists() else []


@pytest.fixture(scope="session")
def warm(tmp_path_factory):
    return tmp_path_factory.mktemp("cache")


@pytest.fixture
def project(tmp_path, monkeypatch, warm, request):
    if "own_folders" not in request.node.name:                               # that test looks at the real arrangement
        real = rt.worker_env
        monkeypatch.setattr(rt, "worker_env", lambda root, cache: real(root, warm))
    monkeypatch.setattr(rt, "free_space", lambda p: 100 * rt.GIB)            # never depends on this Mac's disk
    yield Project(tmp_path, warm)
    for mark in [*tmp_path.rglob(".git"), *tmp_path.rglob("HEAD")]:          # or the runner would rightly keep this test's own data
        mark.rmdir() if mark.is_dir() else mark.unlink()


def wait_for(path: Path, secs: float = 30) -> None:
    end = time.monotonic() + secs
    while not path.exists():
        assert time.monotonic() < end, f"{path} never appeared"
        time.sleep(0.05)


SLOW = "import pathlib, time\ndef test_slow():\n    pathlib.Path({flag!r}).touch()\n    time.sleep({secs})\n"


# ------------------------------------------------------------------ groups and choosing

def test_every_test_file_of_the_app_belongs_to_a_protected_group():
    grouped = {f for g in rt.GROUPS for f in rt.group_files(g, APP / "tests")}
    assert {f"tests/{p.name}" for p in (APP / "tests").glob("test_*.py")} == grouped
    for name, patterns in rt.GROUPS.items():
        for p in patterns.split():
            assert list((APP / "tests").glob(f"test_{p}.py")), f"{name} names a test file that is gone: {p}"


def test_full_takes_every_file_and_a_targeted_run_never_calls_itself_full(project, capsys):
    project.tests(footer=OK, news=OK)
    assert project.run("full") == rt.PASSED
    assert "PASSED: Full suite" in capsys.readouterr().out and project.last()["expected"] == 4
    known = (project.records / "baseline.json").read_bytes()
    assert project.run("files", "tests/test_news.py") == rt.PASSED
    out = capsys.readouterr().out
    assert "Targeted run (not a full pass)" in out and "Full suite" not in out
    assert project.run("group", "picture") == rt.PASSED
    assert project.last()["expected"] == 2 and project.last()["full"] is False
    assert (project.records / "baseline.json").read_bytes() == known         # only a full run may replace it


@pytest.mark.parametrize("argv", [("group", "nothing"), ("files", "tests/test_missing.py"), ("files", "../elsewhere.py"), ("group", "money")])
def test_a_wrong_choice_runs_nothing(project, argv):
    project.tests(footer=OK)
    assert project.run(*argv) == rt.NOT_RUN
    assert not project.records.exists()


# ------------------------------------------------------------------ every test is accounted for

def test_all_kinds_of_results_add_up(project, capsys):
    project.tests(mixed="""import pytest
def test_ok(): pass
def test_bad(): assert 1 == 2, "one is not two"
@pytest.mark.skip(reason="not here")
def test_skip(): pass
@pytest.mark.xfail(reason="known")
def test_known(): assert False
@pytest.fixture
def broken(): yield; raise RuntimeError("after the test")
def test_teardown(broken): pass
@pytest.fixture
def early(): raise RuntimeError("before the test")
def test_setup(early): pass
@pytest.mark.parametrize("x", ["a b", "c::d", "[e]"])
def test_names(x): pass
""")
    assert project.run("full", "--workers", 3) == rt.FAILED
    s = project.last()
    assert s["counts"] == {"passed": 4, "failed": 3, "skipped": 1, "expected failure": 1, "unexpected pass": 0, "unresolved": 0} and s["expected"] == 9
    assert set(s["failed"]) == {f"tests/test_mixed.py::test_{n}" for n in ("bad", "teardown", "setup")}
    out = capsys.readouterr().out
    assert "one is not two" in out and "not here" in out
    assert not (project.records / "baseline.json").exists()


def test_a_crash_is_incomplete_and_says_which_tests_have_no_result(project, capsys):
    project.tests(crash="import os\ndef test_1(): pass\ndef test_2(): os._exit(0)\ndef test_3(): pass\n", fine=OK)
    assert project.run("full", "--workers", 1) == rt.INCOMPLETE
    s = project.last()
    assert s["verdict"] == "INCOMPLETE" and s["counts"]["unresolved"] == 4 and "stopped before the end" in " ".join(s["problems"])
    assert "INCOMPLETE" in capsys.readouterr().out and project.leftovers() == []


def test_a_part_without_progress_is_stopped_with_everything_it_started(project, tmp_path):
    flag, child = tmp_path / "flag", tmp_path / "child"
    project.tests(hang=f"""import pathlib, subprocess, sys, time
def test_hang():
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    pathlib.Path({str(child)!r}).write_text(str(p.pid))
    time.sleep(60)
""")
    assert project.run("full", "--stall", 8) == rt.INCOMPLETE
    assert "no progress" in " ".join(project.last()["problems"])
    with pytest.raises(ProcessLookupError):
        for _ in range(50):
            os.kill(int(child.read_text()), 0)
            time.sleep(0.05)
    assert project.leftovers() == [] and not flag.exists()


def test_a_file_that_cannot_be_read_stops_the_run_before_any_test(project, capsys):
    project.tests(broken="import nothing_like_this\n", fine=OK)
    assert project.run("full") == rt.NOT_RUN
    assert "tests/test_broken.py" in capsys.readouterr().out and project.leftovers() == []


def test_counting_finds_missing_repeated_and_unknown_tests():
    def t(result="passed", runs=1):
        return {"result": result, "runs": runs, "secs": 0.1, "reason": ""}
    good = rt.account(["a", "b"], [{"name": "1", "tests": {"a": t()}}, {"name": "2", "tests": {"b": t()}}])
    assert good["problems"] == [] and good["counts"]["passed"] == 2
    for parts in ([{"name": "1", "tests": {"a": t()}}],                                                        # b is missing
                  [{"name": "1", "tests": {"a": t(), "b": t()}}, {"name": "2", "tests": {"b": t()}}],          # b twice
                  [{"name": "1", "tests": {"a": t(), "b": t(runs=2)}}],                                       # b repeated in one part
                  [{"name": "1", "tests": {"a": t(), "b": t(), "c": t()}}],                                   # nobody asked for c
                  [{"name": "1", "tests": {"a": t(), "b": t("unresolved")}}],
                  [{"name": "1", "tests": {"a": t(), "b": t()}, "problem": "x"}]):
        assert rt.account(["a", "b"], parts)["problems"], parts
    assert rt.account(["a", "a"], [{"name": "1", "tests": {"a": t()}}])["problems"]
    twice = rt.account(["a"], [{"name": "1", "tests": {"a": t("failed")}}, {"name": "2", "tests": {"a": t()}}])
    assert twice["counts"]["failed"] == 1                                    # a later pass never hides a failure


def test_an_unfinished_test_is_never_a_pass():
    start, call = {"start": "a"}, {"test": "a", "when": "call", "outcome": "passed", "secs": 1, "xfail": False, "reason": ""}
    down, end = call | {"when": "teardown"}, {"finish": "a"}
    assert rt.results_of([start, call, down, end])["a"]["result"] == "passed"
    for events in ([start], [start, call], [start, call, down], [start, call, end], [start, down, end]):
        assert rt.results_of(events)["a"]["result"] == "unresolved", events


def test_lost_and_newly_skipped_tests_need_a_reason(project, capsys):
    project.tests(x=OK)
    assert project.run("full") == rt.PASSED
    project.tests(x="import pytest\n@pytest.mark.skip(reason='later')\ndef test_a(): pass\n")
    assert project.run("full") == rt.INCOMPLETE
    out = capsys.readouterr().out
    assert "newly skipped: tests/test_x.py::test_a (later)" in out and "no longer there: tests/test_x.py::test_b" in out
    assert project.run("files", "tests/test_x.py") == rt.INCOMPLETE          # a targeted run notices it as well
    assert project.run("full", "--accept-changed-tests", "b was replaced") == rt.PASSED
    assert project.last()["accepted_because"] == "b was replaced"
    assert project.run("full") == rt.PASSED                                  # now the known state


def test_a_deleted_test_file_is_noticed(project):
    project.tests(x=OK, y=OK)
    assert project.run("full") == rt.PASSED
    (project.app / "tests" / "test_y.py").unlink()
    assert project.run("full") == rt.INCOMPLETE and len(project.last()["changed_tests"]) == 2


WEAKENED = {
    "file": ("import pytest\npytest.importorskip('nothing_like_this')\n" + OK, "file newly skips itself: tests/test_x.py"),
    "xfail": ("import pytest\n@pytest.mark.xfail\ndef test_a(): pass\ndef test_b(): pass\n", "newly marked as expected to fail: tests/test_x.py::test_a"),
    "subtest": ("import pytest\ndef test_a(subtests):\n    with subtests.test('s'):\n        pytest.skip('later')\ndef test_b(): pass\n", "newly skipped: tests/test_x.py::test_a"),
    "new": (OK + "import pytest\n@pytest.mark.skip\ndef test_c(): pass\n", "newly skipped: tests/test_x.py::test_c"),
}


@pytest.mark.parametrize("how", WEAKENED)
def test_a_weakened_test_is_noticed(project, capsys, how):
    project.tests(x=OK, y=OK)
    assert project.run("full") == rt.PASSED
    before = (project.records / "baseline.json").read_bytes()
    text, said = WEAKENED[how]
    project.tests(x=text)
    assert project.run("full") == rt.INCOMPLETE
    assert said in capsys.readouterr().out and (project.records / "baseline.json").read_bytes() == before


def test_a_failed_subtest_and_an_early_end_are_never_a_pass(project):
    project.tests(x="def test_a(subtests):\n    with subtests.test('s'):\n        assert False\n")
    assert project.run("full") == rt.FAILED
    project.tests(x="import pytest\ndef test_a(): pytest.exit('enough', returncode=0)\ndef test_b(): assert False\n")
    assert project.run("full") == rt.INCOMPLETE and project.last()["counts"]["unresolved"] == 2


def test_a_damaged_list_of_the_last_full_run_is_not_ignored(project):
    project.tests(x=OK)
    assert project.run("full") == rt.PASSED
    (project.records / "baseline.json").write_text("{")
    assert project.run("full") == rt.INCOMPLETE


def test_files_changed_during_the_run_make_it_incomplete(project):
    target = project.app / "app" / "code.py"
    project.tests(x=f"import pathlib\ndef test_a(): pathlib.Path({str(target)!r}).write_text('x = 1')\n")
    assert project.run("full") == rt.INCOMPLETE
    assert "changed during the run" in " ".join(project.last()["problems"])


def test_nothing_is_taken_over_from_an_earlier_pass(project, tmp_path):
    count = tmp_path / "count"
    project.tests(x=f"def test_a(): open({str(count)!r}, 'a').write('x')\n")
    assert [project.run("full") for _ in range(2)] == [rt.PASSED] * 2 and count.read_text() == "xx"


# ------------------------------------------------------------------ isolation

def test_workers_get_their_own_folders_and_none_of_our_settings(project, monkeypatch, tmp_path):
    for k in ("GEP_OPENAI_API_KEY", "GEP_OPENAI_LIVE", "GEP_CREATIVE_DESIGN", "OPENAI_API_KEY", "HTTPS_PROXY", "PYTEST_ADDOPTS", "PYTHONPATH"):
        monkeypatch.setenv(k, "1")
    seen = tmp_path / "seen"
    seen.mkdir()
    body = f"import json, os, pathlib\ndef test_env(tmp_path): pathlib.Path({str(seen)!r}, str(os.getpid())).write_text(json.dumps(dict(os.environ) | {{'t': str(tmp_path)}}))\n"
    project.tests(x=body, y=body)
    project.records.mkdir(parents=True)
    rt.write_json(project.records / "timings.json", {"tests": {f"tests/test_{n}.py::test_env": 9 for n in "xy"}, "runs": {}})   # so: two parts
    assert project.run("full", "--workers", 2) == rt.PASSED
    envs = [json.loads(f.read_text()) for f in seen.iterdir()]
    assert len(envs) == 2
    for e in envs:
        assert not [k for k in e if "OPENAI" in k or "PROXY" in k or k in ("GEP_CREATIVE_DESIGN", "PYTEST_ADDOPTS", "PYTHONPATH")]
        for k in ("HOME", "TMPDIR", "GEP_DATA_DIR", "GEP_MY_PHOTOS_DIR", "GEP_SECRETS_DIR", "GEP_BASE_DIR", "GEP_AI_TRIAL_DIR", "t"):
            assert Path(e[k]).is_relative_to(project.scratch), k
    assert envs[0]["GEP_DATA_DIR"] != envs[1]["GEP_DATA_DIR"]
    assert not list(project.app.rglob("__pycache__")) and project.leftovers() == []


# ------------------------------------------------------------------ one heavy run at a time

def test_a_second_heavy_run_is_refused_and_a_quick_one_is_not(project, tmp_path, capsys):
    flag, done = tmp_path / "flag", tmp_path / "done"                         # it runs until told, however slow this Mac is
    project.tests(slow=f"""import pathlib, time
def test_slow():
    pathlib.Path({str(flag)!r}).touch()
    end = time.monotonic() + 90
    while not pathlib.Path({str(done)!r}).exists() and time.monotonic() < end:
        time.sleep(0.05)
""", x=OK)
    first = project.start("files", "tests/test_slow.py")
    try:
        wait_for(flag)
        assert project.run("full") == rt.BUSY
        assert "files tests/test_slow.py" in capsys.readouterr().out
        assert project.run("files", "tests/test_x.py", "--quick") == rt.PASSED
        assert project.run("clean") == rt.PASSED
        assert project.leftovers() == [project.runs()[0].name]                # the running one was not touched
        done.touch()
        assert project.run("files", "tests/test_x.py", "--wait", 1) == rt.PASSED
    finally:
        done.touch()
        out = first.communicate(timeout=60)[0]
    assert first.returncode == rt.PASSED, out


def test_a_killed_runner_takes_its_workers_along_and_its_unrecorded_data_stays(project, tmp_path, capsys):
    flag, pid = tmp_path / "flag", tmp_path / "pid"
    project.tests(slow=f"import os, pathlib\npathlib.Path({str(pid)!r}).write_text(str(os.getpid()))\n"
                       "(pathlib.Path(os.environ['HOME']) / 'only-copy').touch()\n" + SLOW.format(flag=str(flag), secs=60), x=OK)
    first = project.start("files", "tests/test_slow.py")
    wait_for(flag)
    worker = int(pid.read_text())
    os.kill(worker, signal.SIGSTOP)                                           # a worker that cannot end yet
    first.kill()
    first.communicate()
    try:
        assert project.run("files", "tests/test_x.py") == rt.BUSY             # it still holds the lock
        assert len(project.leftovers()) == 1
    finally:
        os.kill(worker, signal.SIGCONT)                                       # never leave a paused process behind
    assert project.run("files", "tests/test_x.py", "--wait", 1) == rt.PASSED
    out = capsys.readouterr().out
    assert "Removed test data" not in out and "p01 has no result record" in out
    left = project.leftovers()
    assert left == [project.runs()[0].name] and (project.scratch / left[0] / "p01" / "home" / "only-copy").exists() and len(project.runs()) == 2


def test_stopping_the_runner_stops_its_workers_and_keeps_the_records(project, tmp_path):
    flag = tmp_path / "flag"
    project.tests(slow=SLOW.format(flag=str(flag), secs=60))
    first = project.start("full")
    wait_for(flag)
    first.send_signal(signal.SIGTERM)
    out = first.communicate(timeout=30)[0]
    assert first.returncode == rt.INCOMPLETE, out
    assert project.leftovers() == [] and project.last()["counts"]["unresolved"] == 1
    fd = rt.take_lock(project.records / "heavy.lock")
    assert fd is not None
    os.close(fd)


def test_quick_is_for_few_tests_only(project):
    project.tests(many="import pytest\n@pytest.mark.parametrize('n', range(151))\ndef test_a(n): pass\n")
    assert project.run("files", "tests/test_many.py", "--quick") == rt.NOT_RUN and project.leftovers() == []


def test_worktrees_and_throwaway_copies_share_one_place():
    home = Path("/x/repo")
    assert rt.shared_base(home / "poster") == home / ".local"
    assert rt.shared_base(home / ".local" / "worktrees" / "w" / "poster") == home / ".local"
    assert rt.shared_base(home / ".local" / "tmp" / "copy" / ".local" / "tmp" / "poster") == home / ".local"


# ------------------------------------------------------------------ disk space

@pytest.mark.parametrize("argv, need", [(("full",), 15), (("files", "tests/test_x.py"), 5), (("files", "tests/test_x.py", "--quick"), 5), (("group", "picture"), 5),
                                        (("files", "tests/test_x.py", "--min-free", 8), 8)])
def test_too_little_space_starts_nothing(project, monkeypatch, capsys, argv, need):
    project.tests(x=OK, footer=OK)
    monkeypatch.setattr(rt, "free_space", lambda p: need * rt.GIB - 1)
    assert project.run(*argv) == rt.NOT_RUN
    assert f"{need} GB is needed" in capsys.readouterr().out and project.runs() == [] and project.leftovers() == []
    monkeypatch.setattr(rt, "free_space", lambda p: need * rt.GIB)
    assert project.run(*argv) == rt.PASSED


@pytest.mark.parametrize("argv", [("full", "--min-free", 14), ("files", "tests/test_x.py", "--min-free", 4), ("files", "tests/test_x.py", "--stop-free", 1)])
def test_the_space_limits_can_only_be_raised(project, argv):
    project.tests(x=OK)
    try:
        code = project.run(*argv)
    except SystemExit as e:
        code = e.code
    assert code == rt.NOT_RUN and project.runs() == []


@pytest.mark.parametrize("what", ["free", "own"])
def test_a_run_is_stopped_before_it_fills_the_disk(project, monkeypatch, tmp_path, what):
    flag = tmp_path / "flag"
    project.tests(slow=SLOW.format(flag=str(flag), secs=60))
    if what == "free":
        monkeypatch.setattr(rt, "free_space", lambda p: rt.GIB if flag.exists() else 20 * rt.GIB)
    else:
        real = rt.size_of
        monkeypatch.setattr(rt, "size_of", lambda p: 5 * rt.GIB if flag.exists() and p.parent == project.scratch else real(p))
    assert project.run("full") == rt.INCOMPLETE
    assert "Stopped:" in project.last()["problems"][0] and project.leftovers() == []


def test_test_data_is_deleted_after_each_part_not_only_at_the_end(project, tmp_path):
    seen = tmp_path / "seen"
    project.tests(a="def test_big(tmp_path): (tmp_path / 'big').write_bytes(b'x' * 5_000_000)\n",
                  b=f"import os, pathlib\ndef test_look(): pathlib.Path({str(seen)!r}).write_text(' '.join(os.listdir(pathlib.Path(os.environ['HOME']).parents[1])))\n")
    project.records.mkdir(parents=True)
    rt.write_json(project.records / "timings.json", {"tests": {"tests/test_a.py::test_big": 20, "tests/test_b.py::test_look": 10}, "runs": {}})
    assert project.run("full", "--workers", 1) == rt.PASSED
    assert "p01" not in seen.read_text().split() and "p02" in seen.read_text().split()


# ------------------------------------------------------------------ clean-up never takes anything else

def test_only_this_runners_finished_data_is_removed(project, tmp_path):
    project.tests(x=OK)
    assert project.run("full") == rt.PASSED
    done = project.runs()[0].name
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep").write_text("x")

    def make(name, owner=None, run=None):
        d = project.scratch / name
        d.mkdir()
        (d / "file").write_text("x")
        if owner is not None:
            (d / "owner.json").write_text(json.dumps({"owner": owner, "run": run or name}))
        return d
    ours = make(done, rt.OWNER)
    (ours / "file").unlink()
    (ours / "p01").mkdir()
    (ours / "p01" / "file").write_text("x")
    (ours / "p01" / "link").symlink_to(outside)
    others = [make("evidence", rt.OWNER), make("run-20260101-000000-aaaaaa"), make("run-20260101-000000-bbbbbb", "somebody"),
              make("run-20260101-000000-cccccc", rt.OWNER, done), make("run-20260101-000000-dddddd", rt.OWNER)]      # the last: no records
    for d in others[2:4]:                                                    # so that only the owner mark speaks against them
        (project.records / d.name).mkdir()
        (project.records / d.name / "plan.json").write_text("{}")
    damaged = make("run-20260101-000000-eeeeee")
    (damaged / "owner.json").write_text("{")
    link = project.scratch / "run-20260101-000000-ffffff"
    link.symlink_to(outside)
    kept_records = [(p, p.read_bytes()) for p in (project.records / done).iterdir()]
    assert project.run("clean") == rt.PASSED
    assert not ours.exists() and link.is_symlink() and (outside / "keep").exists()
    assert all((d / "file").exists() for d in [*others, damaged])
    assert all(p.read_bytes() == b for p, b in kept_records)


def test_data_stays_if_its_records_cannot_be_kept(project, monkeypatch, capsys):
    project.tests(x=LEAVES + "def test_a(): leave('only-copy')\n")
    real = rt.write_json

    def failing(path, data):
        if path.name == "p01.result.json":
            raise OSError(28, "No space left on device")
        real(path, data)
    monkeypatch.setattr(rt, "write_json", failing)
    assert project.run("full") == rt.INCOMPLETE
    assert "could not be kept" in " ".join(project.last()["problems"]) and "Test data left in" in capsys.readouterr().out
    kept = project.scratch / project.leftovers()[0]
    assert (kept / "p01" / "home" / "only-copy").exists() and kept.name.startswith("kept-run-")
    monkeypatch.setattr(rt, "write_json", real)
    assert project.run("full") == rt.PASSED and (kept / "p01" / "home" / "only-copy").exists()       # and no later run removes it
    assert "kept on purpose" in capsys.readouterr().out


def test_an_interrupted_deletion_is_finished_by_the_next_sweep(project, monkeypatch):
    project.tests(x="import os, pathlib\ndef test_a(): (pathlib.Path(os.environ['HOME']).parents[1] / 'zz-stuck').mkdir()\n")
    real = rt.shutil.rmtree

    def stuck(path, *a, **k):
        if Path(path).name == "zz-stuck":
            raise OSError(16, "Resource busy")
        real(path, *a, **k)
    monkeypatch.setattr(rt.shutil, "rmtree", stuck)
    assert project.run("full") == rt.PASSED
    assert len(project.leftovers()) == 1 and (project.scratch / project.leftovers()[0] / "owner.json").exists()
    monkeypatch.setattr(rt.shutil, "rmtree", real)
    assert project.run("clean") == rt.PASSED and project.leftovers() == []


@pytest.mark.parametrize("command", [("full",), ("clean",), ("files", "tests/test_x.py", "--quick")])
@pytest.mark.parametrize("which", ["test-runs", "tmp/test-runner", "tmp", "."])
def test_a_link_in_place_of_our_folders_or_above_them_is_refused(project, tmp_path, which, command):
    project.tests(x=OK)
    target = tmp_path / "target"
    target.mkdir()
    place = project.base / which
    place.parent.mkdir(parents=True, exist_ok=True)
    place.symlink_to(target)
    assert project.run(*command) == rt.NOT_RUN and list(target.iterdir()) == []


@pytest.mark.parametrize("exists", [True, False])
def test_a_folder_reached_through_a_linked_parent_is_refused(tmp_path, exists):
    (tmp_path / "elsewhere").mkdir()
    (tmp_path / "link").symlink_to(tmp_path / "elsewhere")
    if exists:
        (tmp_path / "elsewhere" / "ours").mkdir()
    with pytest.raises(rt.Stop):
        rt.real_dir(tmp_path / "link" / "ours")
    assert exists or list((tmp_path / "elsewhere").iterdir()) == []
    assert rt.real_dir(tmp_path / "a" / "b") == tmp_path / "a" / "b" and (tmp_path / "a" / "b").is_dir()      # an ordinary one is made
    (tmp_path / "b").mkdir()
    with pytest.raises(rt.Stop):
        rt.real_dir(tmp_path / "a" / ".." / "b")


def pretend(monkeypatch, where: Path, **changes) -> None:
    """Another owner or another disk for one path; making either for real needs an administrator."""
    real = os.lstat

    def look(path):
        st = real(path)
        if Path(path) != where:
            return st
        return SimpleNamespace(**{k: getattr(st, k) for k in ("st_mode", "st_uid", "st_dev", "st_blocks", "st_ino")} | changes)
    monkeypatch.setattr(rt, "look", look, raising=False)


@pytest.mark.parametrize("which", ["test-runs", "tmp/test-runner", "tmp", "."])
@pytest.mark.parametrize("change", [{"st_uid": 0}, {"st_uid": 12345}, {"st_dev": -7}])
def test_a_folder_of_somebody_else_or_on_another_disk_is_refused(project, monkeypatch, which, change):
    project.tests(x=OK)
    assert project.run("full") == rt.PASSED                                   # the same places are fine as they are
    pretend(monkeypatch, project.base / which, **change)
    assert project.run("full") == rt.NOT_RUN and len(project.runs()) == 1


@pytest.mark.parametrize("which", [".", "tmp", "tmp/test-runner"])
def test_our_folders_inside_an_unexpected_repository_are_refused(project, which):
    project.tests(x=OK)
    (project.app.parent / ".git").mkdir()                                    # the checkout itself is one, as it should be
    assert project.run("full") == rt.PASSED
    (project.base / which / ".git").mkdir()
    assert project.run("full") == rt.NOT_RUN and project.run("clean") == rt.NOT_RUN


def test_nothing_is_made_inside_an_unexpected_repository(project):
    project.tests(x=OK)
    (project.base / ".git").mkdir(parents=True)
    assert project.run("full") == rt.NOT_RUN and [p.name for p in project.base.iterdir()] == [".git"]


FOREIGN = ("repository", "worktree", "bare repository", "other disk", "other owner")


def foreign(monkeypatch, d: Path, what: str) -> None:
    d.mkdir(parents=True, exist_ok=True)
    (d / "work").write_text("not ours")
    if what == "repository":
        (d / ".git").mkdir()
    elif what == "worktree":
        (d / ".git").write_text("gitdir: /somewhere/.git/worktrees/x")
    elif what == "bare repository":
        (d / "HEAD").write_text("ref: refs/heads/main")
        (d / "objects").mkdir()
        (d / "refs").mkdir()
    else:
        pretend(monkeypatch, d, **({"st_dev": -7} if what == "other disk" else {"st_uid": 12345}))


@pytest.mark.parametrize("what", FOREIGN)
def test_nothing_is_deleted_around_a_repository_another_disk_or_somebody_elses_files(project, monkeypatch, capsys, what):
    d = project.stopped()
    foreign(monkeypatch, d / "p01" / "data" / "x", what)
    capsys.readouterr()
    assert project.run("clean") == rt.PASSED
    assert (d / "p01" / "data" / "x" / "work").exists() and (d / "p01" / "data" / "only-copy").exists() and d.name in capsys.readouterr().out


def test_a_part_that_made_a_repository_is_kept_and_said_so(project, capsys):
    project.tests(x="import os, pathlib\ndef test_a(): (pathlib.Path(os.environ['HOME']) / 'r' / '.git').mkdir(parents=True)\n")
    assert project.run("full") == rt.PASSED                                   # its results are complete; only the data stays
    kept = project.scratch / project.leftovers()[0]
    assert kept.name.startswith("kept-run-") and (kept / "p01" / "home" / "r" / ".git").is_dir() and "Git repository" in capsys.readouterr().out


def test_records_are_never_written_through_a_link(project, tmp_path):
    project.tests(x=OK)
    outside = tmp_path / "outside"
    outside.write_text("mine")
    project.records.mkdir(parents=True)
    for n in ("timings.json", "timings.json.new", "baseline.json.new"):
        (project.records / n).symlink_to(outside)
    assert project.run("full") == rt.PASSED and outside.read_text() == "mine"


# ------------------------------------------------------------------ balance and times

def test_parts_hold_every_test_once_in_order_and_are_balanced():
    ids = [f"tests/test_{f}.py::test_{n}" for f in "abc" for n in range(100)]
    secs = {i: (30.0 if i.endswith("a.py::test_7") else 0.5) for i in ids}
    parts = rt.plan(ids, secs, 6)
    assert sorted(i for p in parts for i in p["ids"]) == sorted(ids) and 1 < len(parts) <= 30
    for p in parts:
        assert p["ids"] == [i for i in ids if i in set(p["ids"])]
    costs = [p["expected_secs"] for p in parts]
    assert costs == sorted(costs, reverse=True) and max(costs[1:]) < 2 * min(costs[1:])
    assert len(rt.plan(ids[:4], {}, 6)) == 1                                 # not worth more than one worker


def test_times_are_recorded_and_a_damaged_file_does_no_harm(project):
    project.tests(x="import time\ndef test_a(): time.sleep(0.4)\ndef test_b(): pass\n")
    assert project.run("full") == rt.PASSED
    assert project.last()["slowest"][0][1].endswith("test_a") and project.last()["slowest"][0][0] >= 0.4
    assert project.run("full") == rt.PASSED and project.last()["previous_wall_secs"]
    (project.records / "timings.json").write_text('{"tests": [1]}')
    assert project.run("full") == rt.PASSED


# ------------------------------------------------------------------ evidence is never deleted on trust

def test_a_plan_alone_does_not_prove_that_anything_was_recorded(tmp_path):
    name = "run-20260101-000000-abcdef"
    data, rec = tmp_path / "scratch" / name, tmp_path / "records" / name
    data.mkdir(parents=True)
    rec.mkdir(parents=True)
    (data / "owner.json").write_text(json.dumps({"owner": rt.OWNER, "run": name}))
    (data / "unique-evidence").write_text("x")
    (rec / "plan.json").write_text("{}")
    assert rt.sweep(tmp_path / "scratch", tmp_path / "records")["removed"] == [] and (data / "unique-evidence").exists()


def change(path: Path, **new) -> None:
    path.write_text(json.dumps(json.loads(path.read_text()) | new))


def damaged_line(rec: Path) -> None:
    with open(rec / "p01.jsonl", "a") as f:
        f.write("{half a li")
    files = json.loads((rec / "p01.result.json").read_text())["files"]
    change(rec / "p01.result.json", files=files | {"p01.jsonl": rt.digest(rec / "p01.jsonl")})


def linked_record(rec: Path) -> None:
    (rec / "p01.log").rename(rec / "elsewhere")
    (rec / "p01.log").symlink_to(rec / "elsewhere")


HARM = {
    "empty plan": lambda rec, d: (rec / "plan.json").write_text("{}"),
    "no plan": lambda rec, d: (rec / "plan.json").unlink(),
    "damaged plan": lambda rec, d: (rec / "plan.json").write_text("{"),
    "plan of another run": lambda rec, d: change(rec / "plan.json", run="run-20260101-000000-abcdef"),
    "plan without this part": lambda rec, d: change(rec / "plan.json", parts={}),
    "no records": lambda rec, d: rec.rename(rec.with_name("moved")),
    "no result": lambda rec, d: (rec / "p01.result.json").unlink(),
    "damaged result": lambda rec, d: (rec / "p01.result.json").write_text("{"),
    "empty result": lambda rec, d: (rec / "p01.result.json").write_text("{}"),
    "result of another part": lambda rec, d: (rec / "p01.result.json").write_bytes((rec / "collect.result.json").read_bytes()),
    "result without fingerprints": lambda rec, d: change(rec / "p01.result.json", files={}),
    "result that differs from the log": lambda rec, d: change(rec / "p01.result.json", tests={}),
    "no log": lambda rec, d: (rec / "p01.log").unlink(),
    "changed log": lambda rec, d: (rec / "p01.log").write_text("something else"),
    "changed steps": lambda rec, d: (rec / "p01.jsonl").write_text(""),
    "changed order": lambda rec, d: (rec / "p01.spec.json").write_text("{}"),
    "damaged line": lambda rec, d: damaged_line(rec),
    "linked record": lambda rec, d: linked_record(rec),
    "an unknown file": lambda rec, d: (d / "notes.txt").write_text("x"),
    "an unknown folder": lambda rec, d: ((d / "extra").mkdir(), (d / "extra" / "x").write_text("x")),
}


@pytest.mark.parametrize("harm", [None, *HARM])
def test_a_stopped_runs_data_goes_only_if_every_record_is_proven(project, harm):
    d = project.stopped()
    rec = project.records / d.name
    if harm:
        HARM[harm](rec, d)
    before = {p.name: p.read_bytes() for p in rec.iterdir()} if rec.exists() else {}
    assert project.run("clean") == rt.PASSED
    assert (d / "p01" / "data" / "only-copy").exists() == bool(harm)
    assert before == ({p.name: p.read_bytes() for p in rec.iterdir()} if rec.exists() else {})


@pytest.mark.parametrize("harm", [None, "empty plan", "no result"])
def test_the_next_heavy_run_cleans_up_by_the_same_rule(project, harm):
    d = project.stopped()
    if harm:
        HARM[harm](project.records / d.name, d)
    assert project.run("files", "tests/test_x.py") == rt.PASSED and (d / "p01" / "data" / "only-copy").exists() == bool(harm)


def test_a_part_that_never_started_does_not_hold_its_run(project):
    d = project.stopped()
    change(project.records / d.name / "plan.json", parts={"p01": 1, "p02": 1})
    rt.make_folders(d / "p02")                                               # folders only
    assert project.run("clean") == rt.PASSED and not d.exists()


def test_data_with_damaged_records_is_kept_when_the_run_ends(project, monkeypatch):
    project.tests(x=LEAVES + "def test_a(): leave('only-copy')\n")
    real = rt.read_events
    monkeypatch.setattr(rt, "read_events", lambda p: real(p) + ([{"damaged": True}] if p.name == "p01.jsonl" else []))
    assert project.run("full") == rt.INCOMPLETE
    assert project.leftovers()[0].startswith("kept-run-") and (project.scratch / project.leftovers()[0] / "p01" / "home" / "only-copy").exists()


@pytest.mark.parametrize("error", [KeyboardInterrupt, RuntimeError])
def test_an_interruption_before_the_records_are_written_keeps_the_data(project, monkeypatch, error):
    project.tests(x="import os, pathlib\ndef test_a(): (pathlib.Path(os.environ['HOME']) / 'only-copy').touch()\n")
    real = rt.write_json

    def interrupted(path, data):
        if path.name == "p01.result.json":
            raise error
        real(path, data)
    monkeypatch.setattr(rt, "write_json", interrupted)
    try:
        assert project.run("full") == rt.INCOMPLETE
    except RuntimeError:
        assert error is RuntimeError
    monkeypatch.setattr(rt, "write_json", real)
    assert project.run("clean") == rt.PASSED
    assert len(project.leftovers()) == 1 and (project.scratch / project.leftovers()[0] / "p01" / "home" / "only-copy").exists()


def test_an_unexpected_error_still_records_running_parts_before_deleting(project, monkeypatch, tmp_path):
    flag = tmp_path / "flag"
    project.tests(slow=SLOW.format(flag=str(flag), secs=60))

    def space(self):
        if flag.exists():
            raise RuntimeError("something nobody thought of")
    monkeypatch.setattr(rt.Run, "space", space)
    with pytest.raises(RuntimeError):
        project.run("full")
    assert (project.runs()[0] / "p01.result.json").exists() and project.leftovers() == []


def test_closing_never_deletes_a_folder_that_this_run_did_not_make(project):
    run = rt.Run(project.app, project.base, SimpleNamespace())
    run.tmp.mkdir(parents=True)
    (run.tmp / "theirs").write_text("x")
    theirs = run.tmp / "theirs"
    run.close()
    assert theirs.exists()                                                   # neither deleted nor renamed


# ------------------------------------------------------------------ the first list of known tests

SKIP = "import pytest\ndef test_a(): pytest.skip('no upload step')\ndef test_b(): pass\n"
A, B = "tests/test_x.py::test_a", "tests/test_x.py::test_b"


def test_comparing_with_nothing_is_never_clean():
    t = {"result": "skipped", "secs": 0, "reason": "x"}
    assert rt.compare(None, ["a"], None, {"a": t}, {}) and rt.compare(None, ["a"], None, {"a": t | {"result": "passed"}}, {})


FIRST = {
    "same": (OK, lambda p: p.accept(A, B), None),
    "accepted skip": (SKIP, lambda p: p.accept(B, test_x__test_a="no upload step"), None),
    "a new test": (OK, lambda p: p.accept(A), None),
    "a skip nobody accepted": (SKIP, lambda p: p.accept(A, B), "newly skipped: " + A),
    "a new test that skips": (SKIP, lambda p: p.accept(B), "newly skipped: " + A),
    "another reason": (SKIP, lambda p: p.accept(B, test_x__test_a="something else"), "another reason: " + A),
    "a lost test": (OK, lambda p: p.accept(A, B, "tests/test_x.py::test_c"), "no longer there: tests/test_x.py::test_c"),
    "a lost file": (OK, lambda p: p.accept(A, B, "tests/test_y.py::test_c"), "no longer there: tests/test_y.py::test_c"),
    "no accepted list": (OK, lambda p: (p.app / "scripts" / "accepted_tests.json").unlink(), "no accepted list"),
    "a damaged accepted list": (OK, lambda p: (p.app / "scripts" / "accepted_tests.json").write_text("{"), "damaged"),
    "an empty file as accepted list": (OK, lambda p: (p.app / "scripts" / "accepted_tests.json").write_text("{}"), "damaged"),
}


@pytest.mark.parametrize("how", FIRST)
def test_the_first_full_list_is_checked_against_the_accepted_one(project, capsys, how):
    text, prepare, said = FIRST[how]
    project.tests(x=text)
    prepare(project)
    for argv in ((), ("--accept-changed-tests", "looks fine")):              # a reason on the command line is not enough here
        assert project.run("full", *argv) == (rt.INCOMPLETE if said else rt.PASSED)
        out = capsys.readouterr().out
        assert not said or said in out
        assert (project.records / "baseline.json").exists() == (not said)
    if how == "a new test":
        assert project.runs() and B in json.loads((project.runs()[0] / "summary.json").read_text())["new_tests"]


def test_a_targeted_run_before_the_first_full_one_uses_the_accepted_list(project, capsys):
    project.tests(x=SKIP, y=OK)
    project.accept(A, B, "tests/test_y.py::test_gone")
    assert project.run("files", "tests/test_x.py") == rt.INCOMPLETE
    out = capsys.readouterr().out
    assert "newly skipped: " + A in out and "test_gone" not in out            # only the chosen files are compared


def test_only_a_complete_full_run_makes_the_list_of_known_tests(project):
    project.tests(footer=OK)
    for argv in (("files", "tests/test_footer.py"), ("files", "tests/test_footer.py", "--quick"), ("group", "picture")):
        assert project.run(*argv) == rt.PASSED                               # although these are all the tests there are
    assert project.run("full", "--quick") == rt.NOT_RUN
    assert not (project.records / "baseline.json").exists()
    assert project.run("full") == rt.PASSED and (project.records / "baseline.json").exists()


@pytest.mark.parametrize("text", ["{", "{}", "[]", '{"tests": {}, "left_out": {}}'])
def test_a_damaged_list_cannot_be_replaced_by_giving_a_reason(project, text):
    project.tests(x=OK)
    assert project.run("full") == rt.PASSED
    (project.records / "baseline.json").write_text(text)
    assert project.run("full", "--accept-changed-tests", "looks fine") == rt.INCOMPLETE
    assert (project.records / "baseline.json").read_text() == text


def test_the_apps_accepted_list_is_the_one_that_was_reviewed():
    accepted = json.loads((APP / "scripts" / "accepted_tests.json").read_text())
    count = {f: len(names) for f, names in accepted["tests"].items()}
    assert set(count) == {f"tests/{p.name}" for p in (APP / "tests").glob("test_*.py")}
    assert all(len(set(names)) == len(names) for names in accepted["tests"].values())
    assert sum(n for f, n in count.items() if f != "tests/test_runner.py") == 2758                 # 2,688 as merged in fc5f50b + 70 of the QR-only permit correction
    assert len(accepted["skips"]) == 11 and set(accepted["skips"].values()) == {"a standard request has no upload"}
    assert {i.split("::")[0] for i in accepted["skips"]} == {"tests/test_2c_readiness.py"}


# ------------------------------------------------------------------ runs at the same time

def test_a_clean_up_at_any_moment_never_takes_a_quick_runs_data(project, monkeypatch):
    """The clean-up of a heavy run is tried at every step of a quick run, at exactly that step, not by chance."""
    project.tests(x=OK)
    seen = []

    def clean_up(step):
        r = rt.sweep(project.scratch, project.records)
        seen.append(step)
        assert r["removed"] == [], step

    def around(owner, name, when=lambda *a, **k: True):
        real = getattr(owner, name)

        def step(*a, **k):
            if not when(*a, **k):
                return real(*a, **k)
            clean_up("before " + name)
            result = real(*a, **k)
            clean_up("after " + name)
            return result
        monkeypatch.setattr(owner, name, step)
    around(rt, "take_lock", lambda path, wait=0, **k: path.name == "owner.json" and wait)
    around(rt, "note_in")
    around(rt, "make_folders")
    around(rt.Run, "finish")
    around(rt, "remove")
    around(rt.Path, "unlink", lambda p, **k: p.name == "owner.json")
    assert project.run("files", "tests/test_x.py", "--quick") == rt.PASSED and project.leftovers() == []
    assert len(set(seen)) == 12


def test_a_quick_run_waits_while_a_clean_up_looks_at_its_mark(project, monkeypatch):
    import fcntl
    project.tests(x=OK)
    real, sleep, held = rt.take_lock, time.sleep, []

    def looked_at(path, wait=0, **k):
        if path.name == "owner.json" and wait:
            held.append(os.open(path, os.O_RDWR | os.O_CREAT, 0o600))
            fcntl.flock(held[0], fcntl.LOCK_EX)

            def let_go(secs):
                monkeypatch.setattr(rt.time, "sleep", sleep)
                os.close(held[0])
            monkeypatch.setattr(rt.time, "sleep", let_go)
        return real(path, wait, **k)
    monkeypatch.setattr(rt, "take_lock", looked_at)
    assert project.run("files", "tests/test_x.py", "--quick") == rt.PASSED and held and project.leftovers() == []


def test_a_clean_up_never_makes_a_mark_for_a_run_that_is_just_ending(project, monkeypatch):
    d = project.stopped()
    real = rt.take_lock

    def ended_now(path, *a, **k):
        if path.name == "owner.json":
            path.unlink()
        return real(path, *a, **k)
    monkeypatch.setattr(rt, "take_lock", ended_now)
    assert rt.sweep(project.scratch, project.records)["removed"] == [] and not (d / "owner.json").exists()


def test_two_writers_of_one_record_do_not_disturb_each_other(tmp_path, monkeypatch):
    tmp_path = tmp_path / "records"
    tmp_path.mkdir()
    target, real, second = tmp_path / "timings.json", os.replace, []

    def other_writer_first(a, b):
        if not second:
            second.append(1)
            rt.write_json(target, {"who": "second"})
        real(a, b)
    monkeypatch.setattr(rt.os, "replace", other_writer_first)
    rt.write_json(target, {"who": "first"})
    assert json.loads(target.read_text()) == {"who": "first"} and [p.name for p in tmp_path.iterdir()] == ["timings.json"]


def test_a_run_adds_its_times_to_what_another_run_wrote_meanwhile(project):
    other = {"tests": {"tests/test_other.py::test_z": 3.5}, "runs": {"files other": 9}}
    project.tests(x=f"""import json, pathlib
def test_a(): pathlib.Path({str(project.records / 'timings.json')!r}).write_text(json.dumps({other!r}))
""")
    assert project.run("files", "tests/test_x.py", "--quick") == rt.PASSED
    t = json.loads((project.records / "timings.json").read_text())
    assert t["tests"]["tests/test_other.py::test_z"] == 3.5 and A in t["tests"] and len(t["runs"]) == 2


def test_quick_runs_at_the_same_time_keep_all_shared_records_whole(project):
    names = "abcd"
    project.tests(**{n: OK for n in names})
    assert project.run("full") == rt.PASSED
    known = (project.records / "baseline.json").read_bytes()
    (project.records / "timings.json").unlink()
    running = [project.start("files", f"tests/test_{n}.py", "--quick") for n in names]
    for p in running:
        out = p.communicate(timeout=90)[0]
        assert p.returncode == rt.PASSED, out
    times = json.loads((project.records / "timings.json").read_text())
    assert set(times["tests"]) == {f"tests/test_{n}.py::test_{t}" for n in names for t in "ab"} and len(times["runs"]) == 4
    assert (project.records / "baseline.json").read_bytes() == known and not list(project.records.glob("*.new")) and project.leftovers() == []


# ------------------------------------------------------------------ after the architecture review

def test_records_are_on_the_disk_before_the_data_is_deleted(project, monkeypatch):
    project.tests(x=OK)
    order, sync, rmtree = [], rt.os.fsync, rt.shutil.rmtree
    monkeypatch.setattr(rt.os, "fsync", lambda fd: (order.append("sync"), sync(fd))[1])
    monkeypatch.setattr(rt, "flush_disk", lambda d: order.append(f"flush {d.name}"), raising=False)
    monkeypatch.setattr(rt.shutil, "rmtree", lambda p, *a, **k: (order.append(f"delete {Path(p).name}"), rmtree(p, *a, **k))[1])
    assert project.run("full") == rt.PASSED
    at = order.index("delete p01")
    assert order[at - 1] == f"flush {project.runs()[0].name}" and order[at - 5:at - 1] == ["sync"] * 4     # three records and the result


def test_an_empty_folder_of_an_interrupted_deletion_goes_later(project):
    d = project.stopped()
    shutil.rmtree(d)
    d.mkdir()                                                                # stopped between the owner mark and the folder itself
    assert project.run("clean") == rt.PASSED and d.exists()                  # it could also be a run that is just starting
    os.utime(d, (time.time() - 7200,) * 2)
    assert project.run("clean") == rt.PASSED and not d.exists()
    d.mkdir()
    (d / "x").write_text("x")
    os.utime(d, (time.time() - 7200,) * 2)
    assert project.run("clean") == rt.PASSED and (d / "x").exists()


def test_the_owner_mark_stays_while_anything_else_is_there(project, monkeypatch):
    d = project.stopped()
    real = rt.shutil.rmtree

    def comes_back(path, *a, **k):
        real(path, *a, **k)
        (d / "late").write_text("x")
    monkeypatch.setattr(rt.shutil, "rmtree", comes_back)
    with pytest.raises(OSError):
        rt.remove(d)
    assert (d / "owner.json").exists() and (d / "late").exists()


def test_a_link_that_appears_during_the_run_stops_every_deletion_and_rename(project, tmp_path):
    moved = tmp_path / "moved"
    project.tests(x=f"""import pathlib
def test_a():
    pathlib.Path({str(project.scratch)!r}).rename({str(moved)!r})
    pathlib.Path({str(project.scratch)!r}).symlink_to({str(moved)!r})
""")
    project.run("full")
    assert [p.name for p in moved.iterdir()] == [project.runs()[0].name] and (moved / project.runs()[0].name / "p01").is_dir()


# ------------------------------------------------------------------ intact records of a part that never finished prove nothing

def rerecord(rec: Path, events=None, part: str = "p01", spec: dict | None = None, **result) -> None:
    """Honest, complete and correctly fingerprinted records of whatever is said to have happened."""
    if events is not None:
        (rec / f"{part}.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events))
    if spec is not None:
        change(rec / f"{part}.spec.json", **spec)
    change(rec / f"{part}.result.json", tests=rt.results_of(rt.read_events(rec / f"{part}.jsonl")),
           files={part + end: rt.digest(rec / (part + end)) for end in (".log", ".jsonl", ".spec.json")}, **result)


def log_of(rec: Path, part: str = "p01") -> list[dict]:
    return rt.read_events(rec / f"{part}.jsonl")


def failed_call(rec: Path) -> list[dict]:
    first = next(e["start"] for e in log_of(rec) if "start" in e)
    return [e | {"outcome": "failed"} if e.get("test") == first and e["when"] == "call" else e for e in log_of(rec)]


COMPLETE = {
    "passed": lambda rec: rerecord(rec),
    "a test failed, but everything ended": lambda rec: rerecord(rec, [e if "end" not in e else {"end": 1} for e in failed_call(rec)], code=1),
}
INCOMPLETE_PARTS = {
    "killed before the first test": lambda rec: rerecord(rec, [], code=-9, problem="stopped with the whole run"),
    "killed, but no problem noted": lambda rec: rerecord(rec, [], code=-9),
    "nothing happened, code 0": lambda rec: rerecord(rec, []),
    "killed after its last test": lambda rec: rerecord(rec, code=-9),
    "a problem was noted": lambda rec: rerecord(rec, problem="no progress for 600 seconds, stopped"),
    "no code": lambda rec: rerecord(rec, code=None),
    "no end": lambda rec: rerecord(rec, log_of(rec)[:-1]),
    "something after the end": lambda rec: rerecord(rec, [*log_of(rec), {"start": "x"}]),
    "two ends": lambda rec: rerecord(rec, [*log_of(rec), {"end": 0}]),
    "pytest was interrupted": lambda rec: rerecord(rec, [*log_of(rec)[:-1], {"end": 2}], code=2),
    "a failure, but code 0": lambda rec: rerecord(rec, failed_call(rec)),
    "code 1 without a failure": lambda rec: rerecord(rec, [*log_of(rec)[:-1], {"end": 1}], code=1),
    "a test never started": lambda rec: rerecord(rec, [e for e in log_of(rec) if A not in e.values()]),
    "a test never finished": lambda rec: rerecord(rec, [e for e in log_of(rec) if e.get("finish") != A]),
    "a failed test never finished": lambda rec: rerecord(rec, [e if "end" not in e else {"end": 1} for e in failed_call(rec) if e.get("finish") != A], code=1),
    "a test ran twice": lambda rec: rerecord(rec, [{"start": A}, *log_of(rec)]),
    "a test nobody asked for": lambda rec: rerecord(rec, spec={"ids": [A]}),
    "a test missing from its order": lambda rec: rerecord(rec, spec={"ids": [A, B, "tests/test_x.py::test_c"]}),
    "no tests ordered": lambda rec: rerecord(rec, [{"end": 0}], spec={"ids": []}),
    "an order like a collection's": lambda rec: rerecord(rec, [{"collected": [A, B]}, {"end": 0}], spec={"ids": None}),
    "tests that its plan does not know": lambda rec: change(rec / "plan.json", ids=[B]),
}


@pytest.mark.parametrize("how", [*COMPLETE, *INCOMPLETE_PARTS])
def test_intact_records_of_an_incomplete_part_keep_its_data(project, how):
    d = project.stopped()
    rec = project.records / d.name
    (COMPLETE | INCOMPLETE_PARTS)[how](rec)
    kept = how in INCOMPLETE_PARTS
    assert bool(rt.part_problem(rec, "p01")) == bool(rt.run_problem(d, rec)) == kept
    assert project.run("clean") == rt.PASSED and (d / "p01" / "data" / "only-copy").exists() == kept


COLLECTIONS = {
    "complete": lambda rec: None,
    "killed": lambda rec: rerecord(rec, [], part="collect", code=-9),
    "no list": lambda rec: rerecord(rec, [{"end": 0}], part="collect"),
    "an empty list": lambda rec: rerecord(rec, [{"collected": []}, {"end": 5}], part="collect", code=5),
    "a file could not be read": lambda rec: rerecord(rec, [{"broken": "tests/test_x.py"}, {"collected": [A, B]}, {"end": 2}], part="collect", code=2),
    "no end": lambda rec: rerecord(rec, log_of(rec, "collect")[:-1], part="collect"),
    "another list than its plan": lambda rec: rerecord(rec, [{"collected": [A]}, {"end": 0}], part="collect"),
    "an order like a part's": lambda rec: rerecord(rec, part="collect", spec={"ids": [A, B]}),
}


@pytest.mark.parametrize("how", COLLECTIONS)
def test_a_listing_is_complete_only_with_its_list_and_a_clean_end(project, how):
    d = project.stopped()
    (d / "collect").mkdir()
    (d / "collect" / "only-copy").write_text("evidence")
    COLLECTIONS[how](project.records / d.name)
    assert project.run("clean") == rt.PASSED and (d / "collect" / "only-copy").exists() == (how != "complete")
    assert rt.unfinished(0, [{"collected": []}, {"end": 0}], None) and not rt.unfinished(0, [{"collected": [A]}, {"end": 0}], None)


LEAVES = "import os, pathlib, time\ndef leave(n): (pathlib.Path(os.environ['HOME']) / n).write_text('evidence')\n"


@pytest.mark.parametrize("how", ["crash", "stall", "early end", "whole run stopped"])
def test_a_part_that_did_not_finish_keeps_its_data_and_a_finished_one_does_not(project, monkeypatch, tmp_path, how):
    flag = tmp_path / "flag"
    end = {"crash": "os._exit(3)", "stall": "time.sleep(60)", "early end": "pytest.exit('enough', returncode=0)", "whole run stopped": "time.sleep(60)"}[how]
    project.tests(good=LEAVES + "def test_good(): leave('good')\n",
                  bad=LEAVES + f"import pytest\ndef test_bad():\n    leave('bad')\n    pathlib.Path({str(flag)!r}).touch()\n    {end}\n")
    project.records.mkdir(parents=True)
    rt.write_json(project.records / "timings.json", {"tests": {"tests/test_good.py::test_good": 20, "tests/test_bad.py::test_bad": 10}, "runs": {}})
    if how == "whole run stopped":
        monkeypatch.setattr(rt, "free_space", lambda p: rt.GIB if flag.exists() else 100 * rt.GIB)
    assert project.run("full", "--workers", 1, "--stall", 8 if how == "stall" else 600) == rt.INCOMPLETE
    assert "could not be kept" not in " ".join(project.last()["problems"])   # its records are fine; the part is not
    for _ in range(2):                                                       # and no later clean-up takes it
        kept = project.scratch / project.leftovers()[0]
        assert kept.name.startswith("kept-run-") and not (kept / "p01").exists() and (kept / "p02" / "home" / "bad").read_text() == "evidence"
        assert project.run("clean") == rt.PASSED


def test_a_listing_that_failed_keeps_what_it_left(project):
    project.tests(broken=LEAVES + "leave('listing')\nimport nothing_like_this\n")
    assert project.run("full") == rt.NOT_RUN
    assert (project.scratch / project.leftovers()[0] / "collect" / "home" / "listing").exists()


def test_failed_tests_that_ran_to_their_end_leave_no_data(project):
    project.tests(x=LEAVES + "def test_a():\n    leave('x')\n    assert False\n")
    assert project.run("full") == rt.FAILED and project.leftovers() == []
