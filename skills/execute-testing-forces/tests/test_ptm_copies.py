"""The repeated runs of tests through the runner: a stopped run goes on from its finished copies, a copy
that times out or cannot be ended, driven through the run's own commands on real projects."""

from __future__ import annotations

import _thread
import json
import threading
import time

import ptm_backend
import ptm_copies
import ptm_item_tree
import pytest
from conftest import ptm_cli, ptm_state
from ptm_backend import SessionKillFailure
from ptm_depmap import artifact_path, staging_path
from ptm_run import Run
from runner_items import end_leftovers, limit_copies, watch_copies
from test_ptm_run import ADULT, TOTAL, init, project_with, run_folder

COUNTED = ("import os\nimport pathlib\nimport time\nfrom calc.core import is_adult, total\n\n"
           "HERE = pathlib.Path(__file__).parents[1]\n\n\ndef test_{name}():\n"
           "    if not os.environ.get('PTM_SUITE_NODES') and not os.environ.get('PTM_PEAK_FILE'):\n"
           "        with (HERE / 'ran-{name}.log').open('a') as log:\n            log.write('x')\n{body}"
           "    assert {check}\n")
HELD = "        while (HERE / 'HOLD').exists():\n            time.sleep(0.05)\n"


def counted_project(tmp_path, monkeypatch, files: dict[str, str] | None = None):
    """T1 passes at once; T2's copies wait while the file HOLD is there. Each copy logs that it ran."""
    files = files or {"tests/test_adult.py": COUNTED.format(name="adult", body="", check="is_adult(30)"),
                      "tests/test_total.py": COUNTED.format(name="total", body=HELD, check="total(2, 3) == 5")}
    project, contract = project_with(tmp_path, files, [ADULT, TOTAL], monkeypatch)
    init(project, contract)
    monkeypatch.setattr(ptm_copies, "worker_count", lambda _jobs, _memory: 6)  # both tests' copies at once
    return project


def ran(project, name: str) -> int:
    log = project / f"ran-{name}.log"
    return len(log.read_text()) if log.exists() else 0


def stop_once_filed(project, monkeypatch, test_id: str = "T1", status: str = "exited") -> None:
    """Interrupt `advance`, as Ctrl-C does, once a test's three copies are in the runner's store."""
    monkeypatch.setattr(ptm_backend, "CONFIRM_EVERY_S", 0.0)
    store, limit = run_folder(project) / "runs" / "copies", time.monotonic() + 120

    def filed() -> int:
        try:
            results = [json.loads(p.read_text()) for p in store.glob("[!p]*/*.json")]
        except OSError:  # Windows, on a file being moved in: counted at the next look
            return 0
        return sum(r["id"].startswith(f"{test_id}#") and r["status"] == status for r in results)

    def interrupt() -> None:
        while filed() < 3 and time.monotonic() < limit:
            time.sleep(0.05)
        _thread.interrupt_main()

    threading.Thread(target=interrupt, daemon=True).start()
    with pytest.raises(KeyboardInterrupt):
        ptm_cli("advance")


@pytest.mark.parametrize(("change", "t1_runs"), [("nothing", 3), ("code", 6), ("--full", 6)])
def test_a_stopped_run_goes_on_from_its_finished_copies(tmp_path, monkeypatch, change, t1_runs):
    """Only for the same files, and never under --full: else every copy runs again."""
    project = counted_project(tmp_path, monkeypatch)
    (project / "HOLD").touch()
    stop_once_filed(project, monkeypatch)
    assert ran(project, "adult") == 3
    (project / "HOLD").unlink()
    if change == "code":
        core = project / "src" / "calc" / "core.py"
        core.write_text(core.read_text(encoding="utf-8") + "# changed\n", encoding="utf-8")
    code, out = ptm_cli(*(["--full"] if change == "--full" else []), "advance")
    assert code == 0, out
    assert ran(project, "adult") == t1_runs
    log = (run_folder(project) / "evidence" / "runs.jsonl").read_text(encoding="utf-8").splitlines()
    reused = [entry["item"] for entry in map(json.loads, log) if entry["kind"] == "copies" and not entry["ran"]]
    assert reused == (["T1"] if t1_runs == 3 else [])
    record = json.loads((run_folder(project) / "runs" / "checkpoint-1.json").read_text(encoding="utf-8"))
    assert {t: r["outcomes"] for t, r in record["tests"].items()} == {"T1": ["passed"] * 3, "T2": ["passed"] * 3}
    assert set(ptm_state(project)["plain_seconds"]) == {"T1", "T2"}
    assert not (run_folder(project) / "runs" / "copies").exists()


@pytest.mark.parametrize("without", ["raise AssertionError('no package')", "__import__('pytest').skip('no package')"])
def test_a_stopped_run_runs_again_a_test_that_had_not_passed(tmp_path, monkeypatch, without):
    """T1 needs something no digest covers, as an installed package is: put right after the stop, the old
    outcome must not come back. A skip exits 0 as a pass does."""
    needs = f"        if not (HERE / 'installed').exists():\n            {without}\n"
    files = {"tests/test_adult.py": COUNTED.format(name="adult", body=needs, check="is_adult(30)"),
             "tests/test_total.py": COUNTED.format(name="total", body=HELD, check="total(2, 3) == 5")}
    project = counted_project(tmp_path, monkeypatch, files)
    (project / "HOLD").touch()
    stop_once_filed(project, monkeypatch)
    (project / "HOLD").unlink()
    (project / "installed").touch()
    code, out = ptm_cli("advance")
    assert code == 0 and ran(project, "adult") == 6, out
    record = json.loads((run_folder(project) / "runs" / "checkpoint-1.json").read_text(encoding="utf-8"))
    assert record["tests"]["T1"]["outcomes"] == ["passed"] * 3


def test_a_stopped_run_runs_again_a_copy_that_had_passed_its_limit(tmp_path, monkeypatch):
    """A timeout is no finished copy, though T2's hang after their report says passed: the machine may have
    been busy. The limit is the same both times, so the request is; T1 keeps the run going after it."""
    hangs = "        if (HERE / 'HOLD').exists():\n            __import__('atexit').register(time.sleep, 600)\n"
    files = {"tests/test_adult.py": COUNTED.format(name="adult", body=HELD, check="is_adult(30)"),
             "tests/test_total.py": COUNTED.format(name="total", body=hangs, check="total(2, 3) == 5")}
    project = counted_project(tmp_path, monkeypatch, files)
    (project / "HOLD").touch()
    limit_copies(monkeypatch, "T2", 45.0)
    stop_once_filed(project, monkeypatch, "T2", "timeout")
    reports = [run_folder(project) / "runs" / "copies" / f"T2-{n}.xml" for n in (1, 2, 3)]
    assert ran(project, "total") == 3 and all(report.is_file() for report in reports)
    (project / "HOLD").unlink()
    code, out = ptm_cli("advance")
    assert code == 0 and ran(project, "total") == 6, out


def test_nothing_an_earlier_start_of_a_copy_left_is_read(tmp_path, monkeypatch):
    """One of T1's results was never filed, as after a hard kill, though its passing report is there. T1 now
    ends without a report: the old one must not stand in, nor an old coverage part join the new data."""
    crashes = "        if (HERE / 'CRASH').exists():\n            os._exit(3)\n"
    files = {"tests/test_adult.py": COUNTED.format(name="adult", body=crashes, check="is_adult(30)"),
             "tests/test_total.py": COUNTED.format(name="total", body=HELD, check="total(2, 3) == 5")}
    project = counted_project(tmp_path, monkeypatch, files)
    (project / "HOLD").touch()
    stop_once_filed(project, monkeypatch)
    store = run_folder(project) / "runs" / "copies"
    next(p for p in store.glob("[!p]*/*.json") if json.loads(p.read_text())["id"] == "T1#2").unlink()
    data = staging_path(run_folder(project), Run(run_folder(project)).tests()[0])
    data.with_name(f"{data.name}.old").write_bytes(b"an earlier start's part")
    (project / "HOLD").unlink()
    (project / "CRASH").touch()
    found = []

    def look(command, _env):
        if f"--data-file={data}" in command:
            found.append(sorted(p.name for p in data.parent.glob(f"{data.name}*")))

    watch_copies(monkeypatch, start=look)
    code, out = ptm_cli("advance")
    assert code == 1 and "T1: pytest wrote no report (exit 3)" in out
    assert found == [[]]


def test_a_damaged_report_of_a_stopped_run_is_no_pass(tmp_path, monkeypatch):
    """A power loss can keep the runner's filed result and cut the report pytest wrote."""
    project = counted_project(tmp_path, monkeypatch)
    (project / "HOLD").touch()
    stop_once_filed(project, monkeypatch)
    (run_folder(project) / "runs" / "copies" / "T1-2.xml").write_text("<testsuites><testsu", encoding="utf-8")
    (project / "HOLD").unlink()
    code, out = ptm_cli("advance")
    assert code == 0 and ran(project, "adult") == 6, out


def test_a_refused_checkpoint_keeps_a_red_tests_failure_text(tmp_path, monkeypatch):
    """T1 is red and T2 times out: DIAGNOSIS reads T1's text from the next record, which only reuses T1."""
    red = COUNTED.format(name="adult", body="", check="is_adult(30) is False, 'the-red-reason'")
    files = {"tests/test_adult.py": red,
             "tests/test_total.py": COUNTED.format(name="total", body=HELD, check="total(2, 3) == 5")}
    project = counted_project(tmp_path, monkeypatch, files)
    (project / "HOLD").touch()
    with monkeypatch.context() as limited:
        limit_copies(limited, "T2", 15.0)
        assert ptm_cli("advance")[0] == 1
    (project / "HOLD").unlink()
    code, out = ptm_cli("advance")
    assert code == 0 and ran(project, "adult") == 3, out
    record = json.loads((run_folder(project) / "runs" / "checkpoint-1.json").read_text(encoding="utf-8"))
    assert record["tests"]["T1"]["verdict"] == "red" and "the-red-reason" in record["tests"]["T1"]["output"]


def test_an_edit_as_the_runs_start_is_a_counted_refusal(tmp_path, monkeypatch):
    project = counted_project(tmp_path, monkeypatch)
    real, core = ptm_copies._open_folder, project / "src" / "calc" / "core.py"

    def edited(*args):
        store = real(*args)
        core.write_text(core.read_text(encoding="utf-8") + "# changed\n", encoding="utf-8")
        return store

    monkeypatch.setattr(ptm_copies, "_open_folder", edited)
    code, out = ptm_cli("advance")
    assert code == 1 and "changed as the runs were starting" in out
    assert ptm_state(project)["failures"] == {"BASELINE": 1} and ran(project, "adult") == 0


@pytest.mark.parametrize("edit", ["code", "conftest", "unrelated"])
def test_a_measurement_is_published_only_when_its_files_stayed_the_same(tmp_path, monkeypatch, edit):
    """The edit falls between the copies' end and their judging; the outcomes stand either way."""
    project = counted_project(tmp_path, monkeypatch)
    real = ptm_copies._judge
    target = project / {"code": "src/calc/core.py", "conftest": "tests/conftest.py", "unrelated": "notes.txt"}[edit]

    def edited(run, copy, result):
        with target.open("a", encoding="utf-8") as sink:
            sink.write("# changed\n")
        return real(run, copy, result)

    monkeypatch.setattr(ptm_copies, "_judge", edited)
    run = Run(run_folder(project))
    outcomes = ptm_copies.per_test_runs(run, run.tests())
    assert outcomes == {"T1": ["passed"] * 3, "T2": ["passed"] * 3}
    published = [artifact_path(run.folder, test).exists() for test in run.tests()]
    assert published == [edit == "unrelated"] * 2


def test_a_copy_past_its_limit_refuses_the_checkpoint_and_its_test_runs_again_whole(tmp_path, monkeypatch):
    project = counted_project(tmp_path, monkeypatch)
    (project / "HOLD").touch()
    with monkeypatch.context() as limited:
        limit_copies(limited, "T2", 15.0)
        code, out = ptm_cli("advance")
    assert code == 1 and "T2: pytest did not finish within" in out
    kept = json.loads((run_folder(project) / "runs" / "checkpoint-pending.json").read_text(encoding="utf-8"))
    assert set(kept["tests"]) == {"T1"}
    (project / "HOLD").unlink()
    before = ran(project, "total")
    code, out = ptm_cli("advance")
    assert code == 0, out
    assert ran(project, "adult") == 3 and ran(project, "total") == before + 3


def test_a_copy_whose_processes_cannot_be_ended_blocks_the_run(tmp_path, monkeypatch):
    project = counted_project(tmp_path, monkeypatch)
    (project / "HOLD").touch()

    def refuses(_process):
        raise SessionKillFailure("process 4242 did not end")

    try:
        with monkeypatch.context() as broken:
            limit_copies(broken, "T2", 5.0)
            broken.setattr(ptm_item_tree, "_kill_tree", refuses)
            code, out = ptm_cli("advance")
        state = ptm_state(project)
        assert code == 1 and state["phase"] == "BLOCKED" and "4242" in state["blocked"], out
        code, out = ptm_cli("green-check", "T1")  # a gate is no way round the block
        assert code == 1 and "4242" in out and ran(project, "adult") <= 3
    finally:
        (project / "HOLD").unlink()
        end_leftovers(run_folder(project) / "runs" / "copies")
