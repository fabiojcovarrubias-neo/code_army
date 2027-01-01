"""The runner interface's local backend, on a real git project and real child processes.

Each item is a small Python command that leaves its own evidence (a run log, start and end stamps),
so what ran, how often and with what overlap is read from the processes themselves, never from the
backend's own report.
"""

from __future__ import annotations

import _thread
import errno
import json
import re
import signal
import subprocess
import sys
import threading
import time

import ptm_backend
import ptm_gremlins
import ptm_item_tree
import pytest
from ptm_backend import Item, LocalBackend, SourceMismatch, load_result, source_id
from runner_items import PY, assert_no_more_beats, beating_tree, end_leftovers, meet, runs, stamped, until

EDITOR = Item(id="edit", kind="test", argv=(PY, "-c", "open('code.py', 'a').write('Y = 2\\n')"))


def overlaps(a: tuple[str, float, float], b: tuple[str, float, float]) -> bool:
    return a[1] < b[2] and b[1] < a[2]


def most_at_once(intervals: list[tuple[str, float, float]]) -> int:
    return max(sum(1 for other in intervals if other[1] <= this[1] < other[2]) for this in intervals)


def test_results_are_keyed_by_source_id_and_seed_in_item_order(project, evidence, tmp_path):
    source = source_id(project)
    items = [stamped("b", evidence, code=3, seed=7), stamped("a", evidence, code=0, seed=None),
             stamped("b", evidence, code=5, seed=8)]
    results = LocalBackend(project, tmp_path / "store", workers=3).run(source, items)
    assert [(r.source, r.id, r.seed, r.status, r.returncode) for r in results] == [
        (source, "b", 7, "exited", 3), (source, "a", None, "exited", 0), (source, "b", 8, "exited", 5)]
    assert [("token-" + r.id) in r.output for r in results] == [True, True, True]
    assert load_result(tmp_path / "store", source, ("b", 8)).returncode == 5


def test_a_resumed_run_reruns_only_the_missing_keys(project, evidence, tmp_path):
    store = tmp_path / "store"
    source = source_id(project)
    items = [stamped(name, evidence) for name in ("a", "b", "c")]
    LocalBackend(project, store, workers=3).run(source, items)
    ptm_backend._key_file(store, source, ("b", None)).unlink()
    results = LocalBackend(project, store, workers=3).run(source, items)
    assert sorted(name for name, _, _ in runs(evidence)) == ["a", "b", "b", "c"]
    assert [r.id for r in results] == ["a", "b", "c"]


def test_a_write_cut_short_keeps_the_earlier_result_whole_and_leaves_no_partial_file(tmp_path, monkeypatch):
    store = tmp_path / "store"
    earlier = ptm_backend.Result("s", "t", "test", None, "exited", 0, 1.0, "out")
    ptm_backend.save_result(store, earlier)

    def half_dump(obj, sink, **kwargs):
        sink.write(json.dumps(obj)[:10])
        sink.flush()
        raise OSError("disk full")

    with monkeypatch.context() as patched, pytest.raises(OSError, match="disk full"):
        patched.setattr(ptm_backend.json, "dump", half_dump)
        ptm_backend.save_result(store, ptm_backend.Result("s", "t", "test", None, "exited", 1, 2.0, "new"))
    assert load_result(store, "s", ("t", None)) == earlier
    assert [p.suffix for p in (store / "s").iterdir()] == [".json"]


def test_parallel_items_run_together_within_the_budget_and_serial_items_alone(project, evidence, tmp_path):
    pairs = (("p0", "p1"), ("p1", "p0"), ("p2", "p3"), ("p3", "p2"))
    items = [stamped(own, evidence, sleep=0.6, before=meet(own, other)) for own, other in pairs]
    items += [stamped(f"s{n}", evidence, sleep=0.3, serial=True) for n in range(2)]
    started = time.monotonic()
    results = LocalBackend(project, tmp_path / "store", workers=2).run(source_id(project), items)
    wall = time.monotonic() - started
    assert [r.returncode for r in results] == [0] * 6  # 9 for an item whose partner never ran beside it
    log = runs(evidence)
    parallel = [run for run in log if run[0].startswith("p")]
    serial = [run for run in log if run[0].startswith("s")]
    assert len(parallel) == 4 and len(serial) == 2
    assert most_at_once(parallel) == 2
    assert not any(overlaps(s, other) for s in serial for other in log if other is not s)
    own_time = {name: end - start for name, start, end in log}
    assert all(own_time[r.id] - 0.05 <= r.duration_s <= wall for r in results)


def test_a_wrong_source_runs_nothing(project, evidence, tmp_path):
    with pytest.raises(SourceMismatch):
        LocalBackend(project, tmp_path / "store", workers=2).run("0" * 40, [stamped("a", evidence)])
    assert runs(evidence) == []


def test_a_tree_changed_during_the_run_files_no_result(project, evidence, tmp_path):
    store = tmp_path / "store"
    source = source_id(project)
    with pytest.raises(SourceMismatch, match="code.py"):
        LocalBackend(project, store, workers=2).run(source, [EDITOR, stamped("a", evidence)])
    assert load_result(store, source, ("edit", None)) is None
    assert load_result(store, source, ("a", None)) is None


def test_a_timeout_ends_the_item_and_every_process_it_started(project, evidence, tmp_path):
    item = Item(id="slow", kind="mutant", argv=(PY, "-c", beating_tree(evidence)), timeout_s=20)
    started = time.monotonic()
    [result] = LocalBackend(project, tmp_path / "store", workers=2).run(source_id(project), [item])
    assert time.monotonic() - started < 100  # not the 120 s the item sleeps
    assert (result.status, result.returncode, result.kind) == ("timeout", None, "mutant")
    assert "started" in result.output
    assert_no_more_beats(evidence)


@pytest.mark.parametrize("name", ["no-such-binary", "not-a-program.txt"])
def test_a_command_that_can_never_start_is_a_launch_error_result(project, tmp_path, name):
    (tmp_path / "not-a-program.txt").write_text("plain text\n")
    item = Item(id="unusable", kind="test", argv=(str(tmp_path / name),))
    [result] = LocalBackend(project, tmp_path / "store", workers=2).run(source_id(project), [item])
    assert (result.status, result.returncode) == ("launch_error", None)


@pytest.mark.parametrize("refusal", [OSError(errno.ENOMEM, "refused"), OSError(errno.EINVAL, "refused"),
                                     pytest.param(PermissionError(errno.EACCES, "refused"), marks=pytest.mark.skipif(
                                         sys.platform != "win32", reason="a lasting refusal elsewhere"))])
def test_a_refusal_to_start_that_may_pass_files_nothing_so_the_next_run_runs_the_item(
        project, evidence, tmp_path, monkeypatch, refusal):
    real_popen, store, source = subprocess.Popen, tmp_path / "store", source_id(project)
    item = stamped("a", evidence)

    def refuses_items(command, *args, **kwargs):
        if command[0] == PY:
            raise refusal
        return real_popen(command, *args, **kwargs)

    with monkeypatch.context() as patched, pytest.raises(OSError, match="refused"):
        patched.setattr(ptm_backend.subprocess, "Popen", refuses_items)
        LocalBackend(project, store, workers=1).run(source, [item])
    assert load_result(store, source, ("a", None)) is None
    [result] = LocalBackend(project, store, workers=1).run(source, [item])
    assert (result.status, result.returncode) == ("exited", 0)


def test_duplicate_keys_in_one_request_are_refused_before_anything_runs(project, evidence, tmp_path):
    items = [stamped("a", evidence, seed=1), stamped("a", evidence, seed=1)]
    with pytest.raises(ValueError, match="duplicate"):
        LocalBackend(project, tmp_path / "store", workers=2).run(source_id(project), items)
    assert runs(evidence) == []


def test_durations_are_each_ids_mean_over_every_stored_result(tmp_path):
    store = tmp_path / "store"
    for source, seed, seconds in (("s1", 1, 2.0), ("s1", 2, 4.0), ("s2", 1, 6.0)):
        ptm_backend.save_result(store, ptm_backend.Result(source, "t", "test", seed, "exited", 0, seconds, ""))
    ptm_backend.save_result(store, ptm_backend.Result("s1", "u", "test", None, "exited", 0, 1.5, ""))
    for item in ("u", "never-started"):  # no run time: neither pulls a mean down nor counts as known
        ptm_backend.save_result(store, ptm_backend.Result("s2", item, "test", None, "launch_error", None, 0.0, ""))
    assert ptm_backend.durations(store) == {"t": 4.0, "u": 1.5}
    assert load_result(store, "s2", ("t", 1)).duration_s == 6.0


def test_a_by_product_left_in_the_tree_fails_the_run_and_names_the_file(project, tmp_path):
    """Items must leave the tree as they found it, by-products included, unless git ignores them."""
    item = Item(id="cache", kind="test", argv=(PY, "-c", "open('by_product.db', 'w').write('x')"))
    with pytest.raises(SourceMismatch, match="by_product.db"):
        LocalBackend(project, tmp_path / "store", workers=2).run(source_id(project), [item])
    (project / ".gitignore").write_text("by_product.db\n")
    [result] = LocalBackend(project, tmp_path / "store", workers=2).run(source_id(project), [item])
    assert (result.status, result.returncode) == ("exited", 0)


def test_a_new_source_reruns_every_item_and_keeps_the_old_sources_results(project, evidence, tmp_path):
    store = tmp_path / "store"
    items = [stamped(name, evidence) for name in ("a", "b")]
    first = source_id(project)
    LocalBackend(project, store, workers=2).run(first, items)
    (project / "code.py").write_text("X = 2\n")
    second = source_id(project)
    results = LocalBackend(project, store, workers=2).run(second, items)
    assert sorted(name for name, _, _ in runs(evidence)) == ["a", "a", "b", "b"]
    assert [r.source for r in results] == [second, second]
    assert [load_result(store, first, (name, None)).source for name in ("a", "b")] == [first, first]


@pytest.mark.parametrize("failure", [ptm_gremlins.SessionKillFailure, OSError, RuntimeError])
def test_items_that_survive_their_kills_file_nothing_and_are_all_named_to_the_next_run(
        project, tmp_path, monkeypatch, failure):
    """The other two stand for a kill that cannot be made; their own text names no process."""
    pids, both_failing = [], threading.Barrier(2)

    def unkillable(process):
        process.kill()
        process.wait()
        pids.append(process.pid)
        both_failing.wait(60)
        raise failure(f"process {process.pid} still running" if failure is ptm_gremlins.SessionKillFailure else "full")

    monkeypatch.setattr(ptm_item_tree, "_kill_tree", unkillable)
    store, source = tmp_path / "store", source_id(project)
    items = [Item(id=name, kind="mutant", argv=(PY, "-c", "import time; time.sleep(30)"), timeout_s=1.0)
             for name in ("calm", "still")]
    with pytest.raises(ptm_gremlins.SessionKillFailure):
        LocalBackend(project, store, workers=2).run(source, items)
    assert ptm_backend.stored_keys(store, source, items) == set()
    with pytest.raises(ptm_gremlins.SessionKillFailure, match="blocked") as refusal:
        LocalBackend(project, store, workers=2).run(source, items)
    assert len(pids) == 2 and all(re.search(rf"process {pid}\b", str(refusal.value)) for pid in pids)
    assert '"calm"' in str(refusal.value) and '"still"' in str(refusal.value)


def test_a_run_that_raises_after_changing_the_tree_removes_its_results_and_raises_its_own_error(
        project, evidence, tmp_path, monkeypatch):
    store = tmp_path / "store"
    source = source_id(project)
    real_save = ptm_backend.save_result

    def save_then_fail_on_serial(store_folder, result):
        if result.id == "late":
            raise OSError("disk full")
        real_save(store_folder, result)

    monkeypatch.setattr(ptm_backend, "save_result", save_then_fail_on_serial)
    with pytest.raises(OSError, match="disk full"):
        LocalBackend(project, store, workers=2).run(source, [EDITOR, stamped("late", evidence, serial=True)])
    assert load_result(store, source, ("edit", None)) is None


def test_after_an_item_fails_its_kill_no_queued_item_starts(project, evidence, tmp_path, monkeypatch):
    def unkillable(process):
        process.kill()
        process.wait()
        raise ptm_gremlins.SessionKillFailure("still running")

    monkeypatch.setattr(ptm_item_tree, "_kill_tree", unkillable)
    stuck = Item(id="stuck", kind="mutant", argv=(PY, "-c", "import time; time.sleep(30)"), timeout_s=1.0)
    queued = [stamped(name, evidence) for name in ("q1", "q2", "q3")]
    serial = stamped("s1", evidence, serial=True)
    store = tmp_path / "store"
    with pytest.raises(ptm_gremlins.SessionKillFailure):
        LocalBackend(project, store, workers=1).run(source_id(project), [stuck, *queued, serial])
    assert runs(evidence) == []
    with pytest.raises(ptm_gremlins.SessionKillFailure, match="blocked"):
        LocalBackend(project, store, workers=1).run(source_id(project), queued)
    assert runs(evidence) == []
    ptm_backend.clear_block(store)
    LocalBackend(project, store, workers=1).run(source_id(project), queued)
    assert sorted(name for name, _, _ in runs(evidence)) == ["q1", "q2", "q3"]


def test_parallel_items_start_longest_first_by_their_past_durations(project, evidence, tmp_path):
    store = tmp_path / "store"
    for name, seconds in (("short", 1.0), ("long", 50.0), ("mid", 10.0)):
        ptm_backend.save_result(store, ptm_backend.Result("old", name, "test", None, "exited", 0, seconds, ""))
    items = [stamped(name, evidence) for name in ("short", "new", "long", "mid")]
    LocalBackend(project, store, workers=1).run(source_id(project), items)
    # "new" has no history: it takes the known median, 10, and keeps its place before the equal "mid".
    assert [name for name, _, _ in runs(evidence)] == ["long", "new", "mid", "short"]


def test_the_start_order_is_the_longest_first_order_behind_the_scale_estimate(project, evidence, tmp_path):
    """Durations are expected over the whole request, serial items included, as ptm_scale.decide does."""
    store = tmp_path / "store"
    for name, seconds in (("serial_long", 100.0), ("p_known", 20.0)):
        ptm_backend.save_result(store, ptm_backend.Result("old", name, "test", None, "exited", 0, seconds, ""))
    request = [stamped("p_known", evidence), stamped("p_new", evidence), stamped("serial_long", evidence, serial=True)]
    # Over the request the known means are 20 and 100: "p_new" expects their median, 60, so it starts first.
    # Over the parallel items alone the median would be 20, a tie, and "p_known" would keep first place.
    assert ptm_backend.expected_durations(request, ptm_backend.durations(store), 1.0) == [20.0, 60.0, 100.0]
    LocalBackend(project, store, workers=1).run(source_id(project), request)
    assert [name for name, _, _ in runs(evidence)] == ["p_new", "p_known", "serial_long"]


def test_an_interrupt_ends_the_running_item_and_starts_and_files_nothing_more(project, evidence, tmp_path):
    def interrupt_once_running():
        until((evidence / "beats").exists)
        _thread.interrupt_main()

    store, source = tmp_path / "store", source_id(project)
    items = [Item(id="running", kind="test", argv=(PY, "-c", beating_tree(evidence))), stamped("queued", evidence)]
    # A shell that starts the suite in the background leaves SIGINT ignored, and no interrupt would come.
    previous = signal.signal(signal.SIGINT, signal.default_int_handler)
    started = time.monotonic()
    try:
        threading.Thread(target=interrupt_once_running, daemon=True).start()
        with pytest.raises(KeyboardInterrupt):
            LocalBackend(project, store, workers=1).run(source, items)
    finally:
        signal.signal(signal.SIGINT, previous)
    assert time.monotonic() - started < 100  # the item was ended, not waited for: it sleeps 120 s
    assert_no_more_beats(evidence)
    assert runs(evidence) == []
    assert ptm_backend.stored_keys(store, source, items) == set()


def test_an_item_runs_outside_the_runners_console_group(project, evidence, tmp_path, monkeypatch):
    """Else a console Ctrl-C kills the item first and its death could be filed as its result."""
    real_popen, seen = subprocess.Popen, []

    def recorder(command, *args, **kwargs):
        if command[0] == PY:
            seen.append((kwargs.get("creationflags", 0) & 0x200, kwargs.get("start_new_session", False)))
        return real_popen(command, *args, **kwargs)

    monkeypatch.setattr(ptm_backend.subprocess, "Popen", recorder)
    LocalBackend(project, tmp_path / "store", workers=1).run(source_id(project), [stamped("a", evidence)])
    assert seen == [(0x200, False) if sys.platform == "win32" else (0, True)]


def test_a_changed_file_with_an_accented_name_fails_the_run_by_name(project, tmp_path):
    """0x81, the second UTF-8 byte of the capital A acute, has no meaning in Windows' cp1252."""
    store, source = tmp_path / "store", source_id(project)
    editor = Item(id="edit", kind="test", argv=(PY, "-c", "open('\\u00c1.py', 'w').write('Y = 2')"))
    with pytest.raises(SourceMismatch, match="\u00c1.py"):
        LocalBackend(project, store, workers=1).run(source, [editor])
    assert load_result(store, source, ("edit", None)) is None


def test_results_whose_last_source_check_cannot_be_made_are_never_filed(project, evidence, tmp_path, monkeypatch):
    store, source, item = tmp_path / "store", source_id(project), stamped("a", evidence)
    answers = iter([source])

    def fails_after_the_first(_project):
        for answer in answers:
            return answer
        raise subprocess.CalledProcessError(128, "git add")

    monkeypatch.setattr(ptm_backend, "source_id", fails_after_the_first)
    with pytest.raises(subprocess.CalledProcessError):
        LocalBackend(project, store, workers=1).run(source, [item])
    assert [name for name, _, _ in runs(evidence)] == ["a"]
    assert load_result(store, source, ("a", None)) is None


@pytest.mark.parametrize(("edits", "a_runs"), [(True, 2), (False, 1)])
def test_a_hard_stopped_run_keeps_only_confirmed_results(project, evidence, tmp_path, edits, a_runs):
    """The runner is killed while its second item runs. Edited meanwhile, then restored: "a" was never
    confirmed, so it reruns. Not edited, with a check due at once: "a" was filed, so it does not."""
    store, source, a = tmp_path / "store", source_id(project), stamped("a", evidence)
    edit = "open('code.py', 'a').write('Y = 2\\n')\n" if edits else ""
    hang = f"{edit}import pathlib, time\npathlib.Path({str(evidence / 'hanging')!r}).touch()\ntime.sleep(60)\n"
    runner = (f"import sys\nsys.path[:0] = {[p for p in sys.path if p]!r}\n"
              f"import ptm_backend\nfrom pathlib import Path\nptm_backend.CONFIRM_EVERY_S = {1e3 if edits else 0.0}\n"
              f"items = [ptm_backend.Item(id='a', kind='test', argv={a.argv!r}),\n"
              f"         ptm_backend.Item(id='hang', kind='test', argv={(PY, '-c', hang)!r})]\n"
              f"ptm_backend.LocalBackend(Path({str(project)!r}), Path({str(store)!r}), 1).run({source!r}, items)\n")
    process = subprocess.Popen([PY, "-c", runner])
    try:
        until((evidence / "hanging").exists)
        if not edits:
            until(lambda: load_result(store, source, ("a", None)) is not None)
    finally:
        process.kill()  # the runner process alone: no `except` or `finally` of its own runs
        process.wait()
    end_leftovers(store)
    (project / "code.py").write_text("X = 1\n")  # the fixture's own text
    LocalBackend(project, store, workers=1).run(source, [a])
    assert [name for name, _, _ in runs(evidence)] == ["a"] * a_runs


def test_a_result_that_cannot_be_written_for_a_timeout_error_fails_the_run(project, evidence, tmp_path, monkeypatch):
    """TimeoutError is also the operating system's own (ETIMEDOUT): never taken for a wait still going on."""
    def timed_out(_store, _result):
        raise TimeoutError("the share did not answer")

    monkeypatch.setattr(ptm_backend, "save_result", timed_out)
    source, raised = source_id(project), []

    def run():
        try:
            LocalBackend(project, tmp_path / "store", workers=1).run(source, [stamped("a", evidence)])
        except TimeoutError as exc:
            raised.append(str(exc))

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    worker.join(60)
    assert raised == ["the share did not answer"]


def test_finished_results_are_filed_during_the_run_even_when_no_wait_ever_times_out(project, tmp_path, monkeypatch):
    """Many quick items: each is already finished when its turn to be waited for comes."""
    monkeypatch.setattr(ptm_backend, "CONFIRM_EVERY_S", 0.0)
    monkeypatch.setattr(ptm_backend, "WAIT_SLICE_S", 1000.0)
    store, source = tmp_path / "store", source_id(project)
    sees_the_first = (f"import pathlib, sys, time\nlimit = time.time() + 60\n"
                      f"while not list(pathlib.Path({str(store / source)!r}).glob('*.json')):\n"
                      f"    if time.time() > limit: sys.exit(7)\n    time.sleep(0.02)\n")
    items = [Item(id="first", kind="test", argv=(PY, "-c", "pass")),
             Item(id="second", kind="test", argv=(PY, "-c", sees_the_first))]
    results = LocalBackend(project, store, workers=1).run(source, items)
    assert [(r.id, r.returncode) for r in results] == [("first", 0), ("second", 0)]


def test_a_failed_run_raises_only_once_its_other_running_items_have_ended(project, evidence, tmp_path, monkeypatch):
    real_kill, ended = ptm_item_tree._kill_tree, []

    def slow_kill(process):
        time.sleep(1.5)  # long enough for a run that did not wait to have raised already
        real_kill(process)
        ended.append(process.returncode is not None)

    def fails(_store, _result):
        raise OSError("disk full")

    monkeypatch.setattr(ptm_item_tree, "_kill_tree", slow_kill)
    monkeypatch.setattr(ptm_backend, "save_result", fails)
    long = stamped("long", evidence, sleep=100, before="(evidence / 'long-runs').touch()")
    quick = stamped("quick", evidence, before="while not (evidence / 'long-runs').exists(): time.sleep(0.02)")
    with pytest.raises(OSError, match="disk full"):
        LocalBackend(project, tmp_path / "store", workers=2).run(source_id(project), [quick, long])
    assert ended == [True]


def test_the_source_is_not_checked_again_before_a_check_is_due(project, evidence, tmp_path, monkeypatch):
    """A check rehashes the whole tree: a short run makes the one before it and the one after it."""
    source, checks = source_id(project), []

    def counted(_project):
        checks.append(1)
        return source

    monkeypatch.setattr(ptm_backend, "CONFIRM_EVERY_S", 1000.0)
    monkeypatch.setattr(ptm_backend, "source_id", counted)
    items = [stamped(name, evidence, sleep=0.3) for name in ("a", "b")]
    LocalBackend(project, tmp_path / "store", workers=1).run(source, items)
    assert len(checks) == 2


def test_items_that_conflict_never_overlap_and_hold_up_no_other_item(project, evidence, tmp_path):
    """b names a, and a does not name b: one side is enough. c, asked for last, runs beside a, which waits
    for it: only a runner that passes over the waiting b can end a before its limit."""
    a = Item(id="a", kind="test", argv=stamped("a", evidence, before=(
        "limit = time.time() + 60\nwhile not (evidence / 'c-ran').exists():\n"
        "    assert time.time() < limit\n    time.sleep(0.02)")).argv)
    b = Item(id="b", kind="test", argv=stamped("b", evidence).argv, conflicts=frozenset({"a"}))
    c = stamped("c", evidence, before="(evidence / 'c-ran').touch()")
    results = LocalBackend(project, tmp_path / "store", workers=3).run(source_id(project), [a, b, c])
    assert [result.returncode for result in results] == [0, 0, 0]
    times = {name: (start, end) for name, start, end in runs(evidence)}
    assert set(times) == {"a", "b", "c"} and times["b"][0] >= times["a"][1]


def test_an_item_can_remove_a_variable_of_this_process(project, tmp_path, monkeypatch):
    monkeypatch.setenv("PTM_HERE", "1")
    show = (PY, "-c", "import os; print(os.environ.get('PTM_HERE'), os.environ.get('PTM_ADDED'))")
    [result] = LocalBackend(project, tmp_path / "store", workers=1).run(
        source_id(project), [Item(id="x", kind="test", argv=show, env={"PTM_HERE": None, "PTM_ADDED": "2"})])
    assert result.output.split() == ["None", "2"]


def test_a_caller_with_its_own_source_gets_the_results_of_a_changed_one_and_none_is_filed(tmp_path):
    """The project is no git repository, and only the file the caller names is its source."""
    folder = tmp_path / "plain"
    folder.mkdir()
    (folder / "code.py").write_text("X = 1\n")

    def named_file(root):
        return (root / "code.py").read_text().strip()

    edit = "import pathlib\npathlib.Path({!r}).write_text('X = 2\\n')\nprint('ran')"
    items = [Item(id=name, kind="test", argv=(PY, "-c", edit.format(name))) for name in ("other.py", "code.py")]
    backend = LocalBackend(folder, tmp_path / "store", workers=1, identify=named_file)
    assert backend.run("X = 1", items[:1])[0].returncode == 0  # another file is not the source
    with pytest.raises(SourceMismatch) as refused:
        backend.run("X = 1", items)
    assert [result.output.strip() for result in refused.value.results] == ["ran", "ran"]
    assert load_result(tmp_path / "store", "X = 1", ("code.py", None)) is None


@pytest.mark.parametrize("failure", [subprocess.CalledProcessError(128, "git add"), OSError("no more processes"), None])
def test_a_source_check_that_fails_during_the_run_leaves_the_results_to_the_last_one(
        project, evidence, tmp_path, monkeypatch, failure):
    """None stands for a tree that differs for a moment, as a running item's passing file makes it."""
    monkeypatch.setattr(ptm_backend, "CONFIRM_EVERY_S", 0.0)
    monkeypatch.setattr(ptm_backend, "WAIT_SLICE_S", 1000.0)  # so the failing check finds the result waiting
    source, checks = source_id(project), []

    def fails_the_second_time(_project):
        checks.append(1)
        if len(checks) != 2:
            return source
        if failure is not None:
            raise failure
        return "0" * 40

    monkeypatch.setattr(ptm_backend, "source_id", fails_the_second_time)
    results = LocalBackend(project, tmp_path / "store", workers=1).run(source, [stamped("a", evidence)])
    assert len(checks) == 3  # before the run, after the item, after the run
    assert [(r.id, r.status, r.returncode) for r in results] == [("a", "exited", 0)]
    assert [name for name, _, _ in runs(evidence)] == ["a"]
