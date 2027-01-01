"""Capture the testing skills' stops from real `lt_run.py` and `ptm_run.py` runs, as fixtures.

INTENT: Produce the run folders the "Runner stops routed" view reads from the skills' own CLIs, so
    the view's tests read what the skills write, never a hand-built `state.json`.
OWNS: Which run reaches which stop (each through the skills' own test helpers, which drive the real
    CLIs on scratch projects) and which of its files are kept: `state.json` and the file its phase
    requires, copied byte for byte.
INPUTS: The skills' test helpers; pytest's `tmp_path` (a scratch folder, never a live run folder).
OUTPUTS: `<case>/state.json` and the phase's file under this folder, and `manifest.json` naming
    the git blob of each skill CLI the capture ran.
EXCLUDES: Any assertion about routes (the view's tests own them).
SOURCE_OF_TRUTH: CODE_COMMANDER_CONTRACT_V3.2.md §10 row "Runner stops routed".

Run from the repository root, once per skill (their conftests share a module name):
    python -m pytest -p conftest --rootdir <scratch> -o cache_dir=<scratch> \
        tests/fixtures/code_commander/skill_stops/capture_skill_stops.py -k execute  (PYTHONPATH:
        .claude/skills/execute-testing-forces/tests), then -k deploy (PYTHONPATH: the deploy tests).
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
SCRIPTS = {"lt_run.py": ".claude/skills/deploy-testing-forces/scripts/lt_run.py",
           "ptm_run.py": ".claude/skills/execute-testing-forces/scripts/ptm_run.py"}


def keep(case: str, folder: Path, *files: str) -> None:
    """Copy `state.json` and `files` of a real run folder into the fixture `case`."""
    target = HERE / case
    shutil.rmtree(target, ignore_errors=True)
    target.mkdir()
    for name in ("state.json", *files):
        shutil.copyfile(folder / name, target / name)
    manifest_path = HERE / "manifest.json"
    manifest = (json.loads(manifest_path.read_text(encoding="utf-8"))
                if manifest_path.is_file() else {})
    blobs = {name: subprocess.run(["git", "hash-object", path], cwd=ROOT, check=True,
                                  capture_output=True, text=True).stdout.strip()
             for name, path in SCRIPTS.items()}
    manifest[case] = {"files": ["state.json", *files], "skill_blobs": blobs}
    text = json.dumps(manifest, indent=2, sort_keys=True) + "\n"
    manifest_path.write_text(text, encoding="utf-8")


# ---------------------------------------------------------------- execute-testing-forces


def test_execute_waiting_builder(tmp_path, monkeypatch):
    from test_ptm_diagnosis import CORE, FIXED, diagnose, diagnosis, red_run
    from test_ptm_run import run_folder

    files = {"src/calc/core.py": CORE.replace(">= 18", "> 18"),
             "tests/test_adult.py": FIXED.replace("is_adult(30)", "is_adult(18)")}
    project = red_run(tmp_path, monkeypatch, files)
    assert diagnose(project, diagnosis("CODE_DEFECT"))[0] == 0
    keep("execute_waiting_builder", run_folder(project), "defects.json")


def test_execute_fix_phase(tmp_path, monkeypatch):
    from test_ptm_diagnosis import diagnose, diagnosis, red_run
    from test_ptm_run import run_folder

    project = red_run(tmp_path, monkeypatch)
    assert diagnose(project, diagnosis())[0] == 0
    keep("execute_fix_phase", run_folder(project), "cc_contract.md")


def test_execute_blocked_undecided(tmp_path, monkeypatch):
    from test_ptm_cc_flow import undecided
    from test_ptm_diagnosis import red_run
    from test_ptm_run import run_folder

    project = red_run(tmp_path, monkeypatch)
    undecided(project)
    keep("execute_blocked_undecided", run_folder(project))


def test_execute_blocked(tmp_path, monkeypatch):
    from test_ptm_diagnosis import diagnose, diagnosis, red_run
    from test_ptm_run import run_folder

    project = red_run(tmp_path, monkeypatch)
    doc = diagnosis(fix_within_contract=False)
    doc.pop("fix")
    diagnose(project, doc)
    keep("execute_blocked", run_folder(project))


def test_execute_improve_phase(tmp_path, monkeypatch):
    from test_ptm_improve import DESIGN, improving, round_file, triage
    from test_ptm_run import run_folder

    project = improving(tmp_path, monkeypatch)
    from conftest import ptm_cli, ptm_state

    items = ptm_state(project)["improvement_items"]
    assert ptm_cli("advance")[0] == 0
    assert triage(project, "unspecified", for_test=None)[0] == 0
    assert triage(project, "weak_assertion", test="T1")[0] == 0
    assert round_file(project, "design", DESIGN | {"mutant": items[1]})[0] == 0
    keep("execute_improve_phase", run_folder(project), "cc_contract.md")


def test_execute_waiting_spec(tmp_path, monkeypatch):
    from test_ptm_run import run_folder
    from test_ptm_spec_gaps import stopped_on_gaps

    project, _, _ = stopped_on_gaps(tmp_path, monkeypatch)
    keep("execute_waiting_spec", run_folder(project), "spec_gaps.json")


def test_execute_baseline(tmp_path, monkeypatch):
    from test_ptm_run import ADULT, TOTAL, init, project_with, run_folder

    project, contract = project_with(tmp_path, {}, [ADULT, TOTAL], monkeypatch)
    assert init(project, contract)[0] == 0
    keep("execute_baseline", run_folder(project))


def test_execute_diagnosis(tmp_path, monkeypatch):
    from test_ptm_diagnosis import red_run
    from test_ptm_run import run_folder

    keep("execute_diagnosis", run_folder(red_run(tmp_path, monkeypatch)))


def test_execute_done(tmp_path, monkeypatch):
    from test_ptm_cc_flow import run_to_done
    from test_ptm_run import ADULT, TOTAL, baseline, init, project_with, run_folder

    project, contract = project_with(tmp_path, {}, [ADULT, TOTAL], monkeypatch)
    assert init(project, contract)[0] == 0
    baseline(project)
    run_to_done(project)
    keep("execute_done", run_folder(project), "report.json")


# ---------------------------------------------------------------- deploy-testing-forces


QUESTIONS = ["Does a split of zero shares raise or return an empty list?",
             "Is the rounding remainder given to the first share or the last?"]


def test_deploy_done_with_open_questions(tmp_path, monkeypatch):
    from conftest import init_run, make_split_project, reach_done, split_evaluation

    folder = init_run(make_split_project(tmp_path / "p"), monkeypatch)
    reach_done(folder, dict(split_evaluation(), open_questions=QUESTIONS))
    keep("deploy_done_open_questions", folder, "test_contract.json")


def test_deploy_done(tmp_path, monkeypatch):
    from conftest import init_run, make_split_project, reach_done

    folder = init_run(make_split_project(tmp_path / "p"), monkeypatch)
    reach_done(folder)
    keep("deploy_done", folder, "test_contract.json")


def test_deploy_write(tmp_path, monkeypatch):
    from conftest import accept_evaluation, init_run, make_split_project

    folder = init_run(make_split_project(tmp_path / "p"), monkeypatch)
    accept_evaluation(folder)
    keep("deploy_write", folder)


def test_deploy_blocked(tmp_path, monkeypatch):
    from conftest import init_run, lt_cli, make_split_project

    folder = init_run(make_split_project(tmp_path / "p"), monkeypatch)
    lt_cli("--run", str(folder), "block", "the spec names no seam for the split")  # exits 1: a stop
    assert json.loads((folder / "state.json").read_text(encoding="utf-8"))["phase"] == "BLOCKED"
    keep("deploy_blocked", folder)


if __name__ == "__main__":
    pytest.main([__file__])
