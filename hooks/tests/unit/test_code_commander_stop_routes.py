"""The "Runner stops routed" view: each testing-skill stop, read from a real run, to its route.

INTENT: Discriminate the read-only view that maps every stop of `deploy-testing-forces` and
    `execute-testing-forces` to the route of §3.6.1, on run folders captured from real
    `lt_run.py` and `ptm_run.py` runs, and its refusal of an unknown phase or a missing file the
    phase requires.
OWNS: Behavioural checks of `skill_runs.deploy_stop`, `skill_runs.execute_stop` and
    `skill_runs.open_questions`.
INPUTS: `tests/fixtures/code_commander/skill_stops/<case>/`, captured by
    `capture_skill_stops.py` from the skills' own CLIs (`manifest.json` names their blobs).
OUTPUTS: Pass/fail per stop.
EXCLUDES: The gates that act on a route (`test_code_commander_stop_route_gates`).
SOURCE_OF_TRUTH: CODE_COMMANDER_CONTRACT_V3.2.md §3.6.1 "What the skills' stops mean", "At the
    end", "Writing the tests"; §10 row "Runner stops routed".
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from tools.code_commander import skill_runs

CAPTURED = Path(__file__).resolve().parents[1] / "fixtures" / "code_commander" / "skill_stops"
MANIFEST = json.loads((CAPTURED / "manifest.json").read_text(encoding="utf-8"))


def captured(tmp_path: Path, case: str) -> Path:
    """A copy of the captured run folder `case`, so a test may break it."""
    folder = tmp_path / case
    shutil.copytree(CAPTURED / case, folder)
    return folder


def test_every_fixture_was_captured_from_a_real_skill_run() -> None:
    cases = {path.name for path in CAPTURED.iterdir() if path.is_dir()}
    assert cases == set(MANIFEST) and len(cases) == 13
    for case, record in MANIFEST.items():
        assert set(record["skill_blobs"]) == {"lt_run.py", "ptm_run.py"}
        assert sorted(p.name for p in (CAPTURED / case).iterdir()) == sorted(record["files"])


@pytest.mark.parametrize("case, route, tests, item", [
    ("execute_waiting_builder", skill_runs.IMPLEMENTER_REPAIR, ("T1",), ""),
    ("execute_fix_phase", skill_runs.REPAIR_ONE_TEST, ("T1",), "FIX-T1"),
    ("execute_improve_phase", skill_runs.REPAIR_ONE_TEST, (), "IMPROVE-core_9357_g003"),
    ("execute_blocked_undecided", skill_runs.UNDECIDED_RESUME, ("T1",), ""),
    ("execute_blocked", skill_runs.HUMAN_DECISION, (), ""),
    ("execute_done", skill_runs.CONVERGE, (), ""),
])
def test_each_execute_stop_maps_to_its_route(tmp_path: Path, case: str, route: str,
                                             tests: tuple[str, ...], item: str) -> None:
    stop = skill_runs.execute_stop(captured(tmp_path, case))
    assert (stop.route, stop.tests, stop.item) == (route, tests, item)


def test_a_spec_gap_is_a_semantic_question_naming_each_gap(tmp_path: Path) -> None:
    folder = captured(tmp_path, "execute_waiting_spec")
    gaps = json.loads((folder / "spec_gaps.json").read_text(encoding="utf-8"))["gaps"]
    stop = skill_runs.execute_stop(folder)
    assert stop.route == skill_runs.SPEC_QUESTION and len(gaps) == 2
    assert stop.questions == tuple(gap["behaviour"] for gap in gaps)


@pytest.mark.parametrize("case, route", [
    ("execute_waiting_builder", skill_runs.FINAL_FAILED),
    ("execute_done", skill_runs.VERIFIED),
    ("execute_waiting_spec", skill_runs.SPEC_QUESTION),
])
def test_in_the_final_full_run_a_waiting_builder_is_failed_and_done_is_verified(
        tmp_path: Path, case: str, route: str) -> None:
    assert skill_runs.execute_stop(captured(tmp_path, case), final=True).route == route


@pytest.mark.parametrize("case", ["execute_baseline", "execute_diagnosis"])
def test_a_working_phase_is_no_stop(tmp_path: Path, case: str) -> None:
    assert skill_runs.execute_stop(captured(tmp_path, case)).route == skill_runs.ADVANCE


@pytest.mark.parametrize("case, route, questions", [
    ("deploy_done_open_questions", skill_runs.OPEN_QUESTIONS,
     ("Does a split of zero shares raise or return an empty list?",
      "Is the rounding remainder given to the first share or the last?")),
    ("deploy_done", skill_runs.CONVERGE, ()),
    ("deploy_blocked", skill_runs.HUMAN_DECISION, ()),
    ("deploy_write", skill_runs.ADVANCE, ()),
])
def test_each_deploy_stop_maps_to_its_route(tmp_path: Path, case: str, route: str,
                                            questions: tuple[str, ...]) -> None:
    stop = skill_runs.deploy_stop(captured(tmp_path, case))
    assert (stop.route, stop.questions) == (route, questions)


def test_open_questions_are_read_from_the_written_contract(tmp_path: Path) -> None:
    folder = captured(tmp_path, "deploy_done_open_questions")
    assert len(skill_runs.open_questions(folder / "test_contract.json")) == 2
    assert skill_runs.open_questions(captured(tmp_path, "deploy_done")
                                     / "test_contract.json") == ()


@pytest.mark.parametrize("case, required", [
    ("execute_waiting_builder", "defects.json"),
    ("execute_waiting_spec", "spec_gaps.json"),
    ("execute_fix_phase", "cc_contract.md"),
    ("execute_improve_phase", "cc_contract.md"),
    ("execute_done", "report.json"),
    ("deploy_done_open_questions", "test_contract.json"),
    ("execute_blocked", "state.json"),
])
def test_a_missing_file_the_phase_requires_is_refused(tmp_path: Path, case: str,
                                                      required: str) -> None:
    folder = captured(tmp_path, case)
    (folder / required).unlink()
    read = skill_runs.deploy_stop if case.startswith("deploy") else skill_runs.execute_stop
    with pytest.raises(skill_runs.StopError):
        read(folder)


def test_a_phase_file_that_names_another_phase_is_refused(tmp_path: Path) -> None:
    folder = captured(tmp_path, "execute_fix_phase")
    contract = folder / "cc_contract.md"
    contract.write_text(contract.read_text(encoding="utf-8").replace("FIX-T1", "FIX-T9"),
                        encoding="utf-8")
    with pytest.raises(skill_runs.StopError):
        skill_runs.execute_stop(folder)


@pytest.mark.parametrize("case", ["execute_waiting_builder", "deploy_done"])
@pytest.mark.parametrize("phase", ["WAITING_REVIEW", "done", ""])
def test_an_unknown_phase_is_refused(tmp_path: Path, case: str, phase: str) -> None:
    folder = captured(tmp_path, case)
    state = json.loads((folder / "state.json").read_text(encoding="utf-8"))
    (folder / "state.json").write_text(json.dumps(dict(state, phase=phase)), encoding="utf-8")
    read = skill_runs.deploy_stop if case.startswith("deploy") else skill_runs.execute_stop
    with pytest.raises(skill_runs.StopError):
        read(folder)


def test_a_deploy_phase_is_unknown_to_the_execute_view(tmp_path: Path) -> None:
    with pytest.raises(skill_runs.StopError):
        skill_runs.execute_stop(captured(tmp_path, "deploy_write"))
