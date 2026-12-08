"""The baseline mechanisms: repeat copies under pass 1's scheduler, the code digest, workers."""

from __future__ import annotations

import threading
import time

import ptm_baseline
from conftest import make_project
from ptm_baseline import code_files, repeat_copies, source_roots, worker_count
from tf_tests_phase import run_red_checks

HOLD = 0.15  # seconds a recorded run stays active, so a forbidden overlap would be seen


class OverlapRecorder:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.active: set[str] = set()
        self.snapshots: list[frozenset[str]] = []

    def __call__(self, copy_id: str) -> list[str]:
        with self.lock:
            self.active.add(copy_id)
            self.snapshots.append(frozenset(self.active))
        time.sleep(HOLD)
        with self.lock:
            self.active.discard(copy_id)
        return []

    def overlapped(self, a: str, b: str) -> bool:
        return any(a in s and b in s for s in self.snapshots)


def parallel(**fields) -> dict:
    return {"forces": {"parallel": {"resources": [], "isolation": "tmp_dir", "serial_with": [], **fields}}}


def test_copies_of_one_test_and_of_its_serial_partners_never_overlap():
    tests = [dict(id="T1", **parallel(serial_with=["T2"])), dict(id="T2", **parallel(serial_with=["T1"])),
             dict(id="T3", **parallel())]
    recorder = OverlapRecorder()
    assert run_red_checks(repeat_copies(tests), recorder, 8) == []
    copies = {t: [f"{t}#{n}" for n in (1, 2, 3)] for t in ("T1", "T2", "T3")}
    for a in copies["T1"] + copies["T2"]:
        for b in copies["T1"] + copies["T2"]:
            assert a == b or not recorder.overlapped(a, b)
    assert all(not recorder.overlapped(a, b) for a in copies["T3"] for b in copies["T3"] if a != b)
    assert any(recorder.overlapped(c, d) for c in copies["T3"] for d in copies["T1"] + copies["T2"])


def test_a_test_without_a_determination_runs_alone():
    tests = [{"id": "T1", "forces": {}}, dict(id="T2", **parallel())]
    recorder = OverlapRecorder()
    run_red_checks(repeat_copies(tests), recorder, 8)
    assert all(len(s) == 1 for s in recorder.snapshots if any(c.startswith("T1#") for c in s))


def test_the_code_digest_covers_the_stub_package_but_not_tests_hidden_or_vendored_files(tmp_path):
    project = make_project(tmp_path, {
        "src/billing/__init__.py": "", "src/billing/split.py": "x = 1\n", "src/billing/money/__init__.py": "",
        "src/billing/money/round.py": "y = 2\n", "src/billing/test_inline.py": "",
        "src/billing/.cache/gen.py": "", "src/billing/site-packages/dep.py": "", "src/other.py": "",
        "tests/test_split.py": "", "tests/helpers.py": "", "loose.py": "", ".venv/lib/x.py": "",
        "src/billing/money/fixtures/data.py": ""})
    test_roots = ["tests", "src/billing/money/fixtures"]
    files = {p.relative_to(project).as_posix()
             for p in code_files(project, {"src/billing/money/round.py"}, test_roots)}
    assert files == {"src/billing/__init__.py", "src/billing/split.py", "src/billing/money/__init__.py",
                     "src/billing/money/round.py"}
    assert source_roots(project, {"loose.py"}) == [project / "loose.py"]
    assert code_files(project, {"loose.py"}, []) == [project / "loose.py"]


def test_workers_never_exceed_what_memory_allows_and_never_fall_below_one(monkeypatch):
    monkeypatch.setattr(ptm_baseline, "available_memory", lambda: 3 * 2**30)
    assert worker_count(jobs=40, memory_per_worker=1 * 2**30) == 3
    assert worker_count(jobs=40, memory_per_worker=8 * 2**30) == 1
    assert worker_count(jobs=2, memory_per_worker=2**20) == 2


def test_available_memory_is_read_from_the_system():
    assert 2**28 < ptm_baseline.available_memory() < 2**44
