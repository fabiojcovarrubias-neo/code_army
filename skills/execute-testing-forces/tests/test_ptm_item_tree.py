"""An item's process tree on real processes: ended whole, and never left unseen by a dead runner."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import ptm_item_tree
import pytest
from ptm_backend import Item, LocalBackend, source_id, stored_keys
from ptm_gremlins import SessionKillFailure
from ptm_item_tree import ItemTree
from runner_items import PY, assert_no_more_beats, beating_tree, end_leftovers, runs, stamped, until

WINDOWS = sys.platform == "win32"
needs_proc = pytest.mark.skipif(not Path("/proc/self/stat").exists(), reason="reads /proc")


def quiet(evidence: Path) -> bool:
    size = (evidence / "beats").stat().st_size
    time.sleep(2)
    return (evidence / "beats").stat().st_size == size


@pytest.mark.parametrize("shape", [{"own_session": True}, pytest.param({"orphan": True, "own_session": True}, marks=(
    pytest.mark.skipif(not WINDOWS, reason="a stated limit: only a job holds a process whose parent has exited")))])
def test_a_timeout_ends_a_process_that_left_the_items_own_session(project, evidence, tmp_path, shape):
    item = Item(id="slow", kind="test", argv=(PY, "-c", beating_tree(evidence, **shape)), timeout_s=20)
    [result] = LocalBackend(project, tmp_path / "store", workers=1).run(source_id(project), [item])
    assert (result.status, "started" in result.output) == ("timeout", True)
    assert_no_more_beats(evidence)


@needs_proc
def test_a_leftover_is_found_after_the_items_first_process_has_ended(evidence, tmp_path):
    """Only its session still ties the child to the item: its parent is gone."""
    record = tmp_path / "running-x.json"
    tree = ItemTree([PY, "-c", beating_tree(evidence)], record)
    until((evidence / "beats").exists)
    tree.process.kill()
    tree.process.wait()
    [line] = ptm_item_tree.leftovers(tmp_path)
    assert line.startswith(f"item process {tree.process.pid}: ")
    end_leftovers(tmp_path)
    assert_no_more_beats(evidence)
    assert not record.exists()


@needs_proc
def test_the_whole_tree_is_stopped_before_any_of_it_is_killed(project, evidence, tmp_path, monkeypatch):
    """A parent killed while it still runs could just have started a child that nothing leads to any more."""
    real_kill, seen = ptm_item_tree._kill_tree, []

    def states(pid: int) -> list[str]:
        family = ptm_item_tree._family({(pid, ptm_item_tree._processes(str(pid))[pid][2])})
        return [Path(f"/proc/{member}/stat").read_text().rpartition(")")[2].split()[0] for member, _ in family]

    def look_then_kill(process):
        limit = time.monotonic() + 10  # a stop takes effect a moment after it is sent
        while set(now := states(process.pid)) != {"T"} and time.monotonic() < limit:
            time.sleep(0.05)
        seen.extend(now)
        real_kill(process)

    monkeypatch.setattr(ptm_item_tree, "_kill_tree", look_then_kill)
    item = Item(id="slow", kind="test", argv=(PY, "-c", beating_tree(evidence, own_session=True)), timeout_s=20)
    LocalBackend(project, tmp_path / "store", workers=1).run(source_id(project), [item])
    assert seen == ["T", "T"]  # the item and the child in a session of its own
    assert_no_more_beats(evidence)


def test_an_item_a_killed_runner_left_never_runs_beside_the_next_run(project, evidence, tmp_path):
    store, source, after = tmp_path / "store", source_id(project), stamped("after", evidence)
    runner = (f"import sys\nsys.path[:0] = {[p for p in sys.path if p]!r}\n"
              f"import ptm_backend\nfrom pathlib import Path\n"
              f"item = ptm_backend.Item(id='left', kind='test', argv={(PY, '-c', beating_tree(evidence))!r})\n"
              f"ptm_backend.LocalBackend(Path({str(project)!r}), Path({str(store)!r}), 1).run({source!r}, [item])\n")
    process = subprocess.Popen([PY, "-c", runner])
    try:
        until(lambda: (evidence / "beats").exists() and (WINDOWS or any(store.glob("running-*.json"))))
    finally:
        process.kill()  # the runner process alone: no `except` or `finally` of its own runs
        process.wait()
    if not WINDOWS:
        [record] = store.glob("running-*.json")
        with pytest.raises(SessionKillFailure, match=rf"still running.*\b{json.loads(record.read_text())[0]}\b"):
            LocalBackend(project, store, workers=1).run(source, [after])
        assert runs(evidence) == []
        end_leftovers(store)
    until(lambda: quiet(evidence))  # Windows ends the item a moment after the runner; the item itself beats for 120 s
    LocalBackend(project, store, workers=1).run(source, [after])
    assert [name for name, _, _ in runs(evidence)] == ["after"]
    assert list(store.glob("running-*")) == []


@needs_proc
@pytest.mark.parametrize(("later", "boot"), [(1, ""), (0, "another boot")])
def test_a_record_whose_process_id_now_belongs_to_another_process_is_dropped(tmp_path, later, boot):
    """This test's own id, recorded with another start time or in another boot, stands for a reused id."""
    record = tmp_path / "running-x.json"
    start = ptm_item_tree._processes(str(os.getpid()))[os.getpid()][2]
    assert ptm_item_tree._boot_id()
    record.write_text(json.dumps([os.getpid(), start, ptm_item_tree._boot_id()]))
    [line] = ptm_item_tree.leftovers(tmp_path)
    assert line.startswith(f"item process {os.getpid()}: ")
    record.write_text(json.dumps([os.getpid(), start - later, boot or ptm_item_tree._boot_id()]))
    assert ptm_item_tree.leftovers(tmp_path) == []
    assert not record.exists()


def test_an_item_whose_tree_cannot_be_held_is_ended_and_files_nothing(project, evidence, tmp_path, monkeypatch):
    def cannot_hold(*_args):
        raise FileNotFoundError("the store is gone")  # on its own, this would read as a missing command

    real_popen, started = subprocess.Popen, []

    def recorder(command, *args, **kwargs):
        process = real_popen(command, *args, **kwargs)
        if command[0] == PY:
            started.append(process)
        return process

    owner, step = (ptm_item_tree._Job, "adopt") if WINDOWS else (ptm_item_tree.ItemTree, "_write_record")
    monkeypatch.setattr(owner, step, cannot_hold)
    monkeypatch.setattr(ptm_item_tree.subprocess, "Popen", recorder)
    source, item = source_id(project), stamped("a", evidence, sleep=60)
    with pytest.raises(RuntimeError, match="could not be held"):
        LocalBackend(project, tmp_path / "store", workers=1).run(source, [item])
    assert [process.poll() is not None for process in started] == [True]
    assert stored_keys(tmp_path / "store", source, [item]) == set()


@pytest.mark.parametrize(("looks", "wait_s", "fails"), [(3, 60.0, False), (10**6, 0.3, True)])
def test_an_end_waits_for_the_last_process_and_fails_when_one_stays(tmp_path, monkeypatch, looks, wait_s, fails):
    """What is left after the kill is scripted: a process that takes a while to go, or never does."""
    left = iter(["process 7"] * looks)
    monkeypatch.setattr(ItemTree, "_still_running", lambda _self, _seen: next(left, ""))
    monkeypatch.setattr(ptm_item_tree, "END_WAIT_S", wait_s)
    tree = ItemTree([PY, "-c", "import time; time.sleep(60)"], tmp_path / "running-x.json")
    if fails:
        with pytest.raises(SessionKillFailure, match="left running: process 7"), tree:
            tree.end()
        assert next(left) == "process 7"
        assert WINDOWS or (tmp_path / "running-x.json").exists()  # the next run must still find it
    else:
        with tree:
            tree.end()
        assert next(left, "") == ""
        assert not (tmp_path / "running-x.json").exists()
    assert tree.process.poll() is not None


def test_a_process_still_alive_after_the_kill_is_reported(tmp_path, monkeypatch):
    with ItemTree([PY, "-c", "import time; time.sleep(60)"], tmp_path / "running-x.json") as tree:
        if WINDOWS:
            monkeypatch.setattr(tree._job, "terminate", lambda: None)  # else it may be gone before the count
        left = tree._still_running({tree._root})
        assert (" of its processes" if WINDOWS else f"process {tree.process.pid}") in left
        monkeypatch.undo()
        tree.end()
        assert tree._still_running({tree._root}) == ""


def test_an_item_that_can_be_neither_held_nor_ended_blocks_the_store(project, tmp_path, monkeypatch):
    def refuse(*args):
        if isinstance(args[-1], subprocess.Popen) and args[-1].poll() is None:
            args[-1].kill()  # so the test itself leaves nothing behind
        raise FileNotFoundError("no taskkill")  # on its own, this would read as a missing command

    owner, step = (ptm_item_tree._Job, "adopt") if WINDOWS else (ptm_item_tree.ItemTree, "_write_record")
    monkeypatch.setattr(owner, step, refuse)
    monkeypatch.setattr(ptm_item_tree, "_kill_tree", refuse)
    source, item = source_id(project), Item(id="a", kind="test", argv=(PY, "-c", "import time; time.sleep(60)"))
    for reason in ("its kill failed", "blocked"):
        with pytest.raises(SessionKillFailure, match=reason):
            LocalBackend(project, tmp_path / "store", workers=1).run(source, [item])
    assert stored_keys(tmp_path / "store", source, [item]) == set()
