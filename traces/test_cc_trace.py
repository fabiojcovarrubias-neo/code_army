"""The traces warn of each kind of trouble, leak no free text and survive damaged records."""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cc_trace

HEADER = "ts kind claim state_key verdict evidence writer ladder round question".split()
SECRET = "SECRET free text"
START = time.time() - 20 * 3600


def _still(path: Path, text: str) -> None:
    """Write a file that has been still long enough to be read."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    os.utime(path, (START, START))


def _run(root: Path, name: str, *rows: tuple[int, str, dict[str, str]]) -> None:
    """Write a run's ledger from rows of (minute, kind, other cells)."""
    lines = ["\t".join(HEADER)]
    for minute, kind, cells in rows:
        stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(START + minute * 60))
        row = {"ts": stamp, "kind": kind, "question": SECRET, **cells}
        lines.append("\t".join(row.get(column, "") for column in HEADER))
    _still(root / ".code_commander" / "runs" / name / "ledger.tsv", "\n".join(lines) + "\n")


def _troubled_run(root: Path, name: str = "r1") -> None:
    _run(root, name,
         (0, "start", {}),
         (60, "idle", {"evidence": "2400"}),
         (61, "waiting", {"evidence": SECRET}),
         (90, "idle", {"evidence": "1200"}),
         (91, "no-progress", {"evidence": SECRET}),
         (92, "skill-run", {"claim": ".proving_tests/p1"}),
         (95, "skill-run", {"claim": ".proving_tests/p2"}),
         (99, "report-digest", {"claim": ".proving_tests/p2"}),
         (100, "audit-launch", {"claim": "all", "evidence": "a1"}),
         (110, "audit-launch", {"claim": "all", "evidence": "a2"}),
         (120, "verdict", {"claim": "all", "verdict": "INCONCLUSIVE",
                           "evidence": f"{SECRET} a2; none"}),
         (130, "verdict", {"claim": SECRET, "verdict": "ACCEPTED", "evidence": SECRET}),
         (140, "closed", {"evidence": SECRET}))
    _still(root / ".lean_tests" / "d1" / "state.json", json.dumps(
        {"started": START + 60, "ended": START + 600, "phase": "BLOCKED", "round": 10}))
    for proof, phase in (("p1", "BASELINE"), ("p2", "DONE")):
        _still(root / ".proving_tests" / proof / "state.json",
               json.dumps({"phase": phase, "failures": {"x": 1}, "note": SECRET}))


def _trace(root: Path, name: str) -> list[dict]:
    path = root / ".code_commander" / "traces" / f"{name}.json"
    return json.loads(path.read_text(encoding="utf-8"))["data"]


def _warnings(spans: list[dict]) -> list[str]:
    return sorted(span["status_message"] for span in spans if span["status_code"] == "ERROR")


def test_each_trouble_of_a_run_is_one_warning(tmp_path: Path) -> None:
    _troubled_run(tmp_path)
    cc_trace.main([str(tmp_path)])
    assert _warnings(_trace(tmp_path, "r1")) == [
        "audit verdict: INCONCLUSIVE", "audit verdict: LOST", "nothing moved after start",
        "runs not finished: 1", "runs not finished: 1, many rounds",
        "the run stopped itself: no-progress"]


@pytest.mark.parametrize(("phase", "blocked", "quiet", "expected"), [
    ("HUMAN_DECISION", 1, 1, ["the run waits for a person"]),
    ("IMPLEMENTING", 10, 10, []),
    ("IMPLEMENTING", 20, 20, ["nothing moved after block"]),
    ("IMPLEMENTING", 90, 20, []),
])
def test_a_live_run_warns_when_it_waits_or_stalls(
        tmp_path: Path, phase: str, blocked: int, quiet: int, expected: list[str]) -> None:
    _run(tmp_path, "r1", (0, "start", {}), (20 * 60 - blocked, "block", {}))
    _still(tmp_path / ".code_commander" / "current", "r1")
    folder = tmp_path / ".code_commander" / "runs" / "r1"
    _still(folder / "run.json", json.dumps({"phase": phase}))
    _still(folder / "last_event", "")
    os.utime(folder / "last_event", (time.time() - quiet * 60,) * 2)
    cc_trace.main([str(tmp_path)])
    assert _warnings(_trace(tmp_path, "r1")) == expected


def test_slices_hang_under_their_slicing_run(tmp_path: Path) -> None:
    _run(tmp_path, "s-S1-1", (0, "start", {}), (5, "closed", {}))
    slicing = tmp_path / ".code_commander" / "slicing" / "s"
    _still(slicing / "slicing_record.json", json.dumps({
        "planning_rounds": 4,
        "verdicts": [{"verdict": "REJECTED", "defects": [{"what": SECRET}]},
                     {"verdict": "ACCEPTED", "defects": []}],
        "slices": [{"slice_id": "S1", "state": "started", "run_name": "s-S1-1"}]}))
    _still(slicing / "slice_plan.json", json.dumps({"slices": [{}, {}], "contract": SECRET}))
    os.utime(slicing, (START, START))
    cc_trace.main([str(tmp_path)])
    spans = _trace(tmp_path, "s")
    assert _warnings(spans) == ["many planning rounds", "plan verdict: REJECTED",
                                "slicing is not finished and nothing moves"]
    slice_span = next(span for span in spans if span["name"] == "slice S1: cc-testing s-S1-1")
    assert slice_span["parent_id"] == spans[0]["context"]["span_id"]
    assert len({span["context"]["trace_id"] for span in spans}) == 1
    assert SECRET not in json.dumps(spans)


def test_a_second_look_finds_only_new_warnings(tmp_path: Path) -> None:
    rows = [(0, "start", {}), (1, "skill-run", {"claim": ".proving_tests/p1"}),
            (2, "skill-run", {"claim": ".proving_tests/p2"}), (20, "idle", {"evidence": "1000"}),
            (60, "idle", {"evidence": "1000"})]
    for proof, phase in (("p1", "BASELINE"), ("p2", "DONE"), ("p3", "DONE")):
        _still(tmp_path / ".proving_tests" / proof / "state.json", json.dumps({"phase": phase}))
    files = cc_trace.ReplacedFiles()
    _run(tmp_path, "s-S1-1", *rows)
    _still(tmp_path / ".code_commander" / "slicing" / "s" / "slice_plan.json", "{}")
    _, first = cc_trace.look([tmp_path], None, files)
    _run(tmp_path, "s-S1-1", *rows, (61, "skill-run", {"claim": ".proving_tests/p3"}),
         (62, "no-progress", {}))
    _run(tmp_path, "s-S1-2", (63, "start", {}))
    _, second = cc_trace.look([tmp_path], None, files)
    assert [message for _, message in first] == ["runs not finished: 1"]
    assert [message for _, message in second.keys() - first.keys()] == [
        "the run stopped itself: no-progress"]


def test_no_free_text_is_copied(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _troubled_run(tmp_path)
    cc_trace.main([str(tmp_path)])
    assert SECRET not in capsys.readouterr().out + json.dumps(_trace(tmp_path, "r1"))


def test_damaged_records_are_named_and_the_rest_is_traced(tmp_path: Path) -> None:
    _troubled_run(tmp_path)
    ledger = tmp_path / ".code_commander" / "runs" / "r1" / "ledger.tsv"
    ledger.write_text(ledger.read_text(encoding="utf-8") + "2026-", encoding="utf-8", newline="\n")
    _still(tmp_path / ".proving_tests" / "p1" / "state.json", "{")
    cc_trace.main([str(tmp_path)])
    first = _trace(tmp_path, "r1")
    cc_trace.main([str(tmp_path)])
    assert "damaged record in p1" in _warnings(first)
    assert "audit verdict: LOST" in _warnings(first)
    assert [span["context"] for span in first] == [
        span["context"] for span in _trace(tmp_path, "r1")]
    assert len({span["context"]["span_id"] for span in first}) == len(first)


def test_a_file_just_replaced_is_left_to_its_writer(tmp_path: Path) -> None:
    path = tmp_path / "state.json"
    path.write_text('{"phase": "DONE"}', encoding="utf-8")
    files = cc_trace.ReplacedFiles()
    assert files.mapping(path) == {}
    os.utime(path, (START, START))
    assert files.mapping(path) == {"phase": "DONE"}
