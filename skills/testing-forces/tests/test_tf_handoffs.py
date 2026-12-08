"""Tests of what the coordinator and the agents are told when work passes between them.

They drive `tf_run.main` on a real run folder through test_tf_run.py's helpers, and check that the
skill's documents state the rules a coordinator or an agent acts on.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import test_tf_run  # noqa: E402
import tf_run  # noqa: E402
from test_tf_run import (  # noqa: E402
    CONTRACT,
    EVALUATION,
    MAJOR,
    RED_BODY,
    accept,
    audit,
    check_doc,
    design,
    red_t1,
    run_cli,
    state,
    to_design,
    write,
    write_test,
)

# test_tf_run's fixtures, bound here so pytest finds them for this module's tests.
project = test_tf_run.project
run_folder = test_tf_run.run_folder

SKILL = Path(__file__).resolve().parents[1]


def doc_text(path: Path) -> str:
    """The document with its line wrapping folded to single spaces."""
    return " ".join(path.read_text(encoding="utf-8").split())


# ---------------------------------------------------------------- --run goes before the command


def test_run_goes_before_the_command(run_folder):
    assert run_cli("--run", str(run_folder), "status")[0] == 0
    with pytest.raises(SystemExit):
        run_cli("status", "--run", str(run_folder))
    assert "tf_run.py --run <run folder> <command>" in doc_text(SKILL / "SKILL.md")


# ---------------------------------------------------------------- red key and check digest


def test_the_schema_says_what_the_red_key_and_the_check_digest_cover():
    red = doc_text(SKILL / "references" / "schema.md").split("## The red check", 1)[1]
    assert "`test_file_sha256` covers the test file alone" in red
    assert "the final gate runs the stub check again and re-checks every test" in red


def test_check_test_says_its_digest_covers_the_test_file_alone():
    evaluator = doc_text(SKILL.parents[1] / "agents" / "tf-evaluator.md")
    check_test = evaluator.split("## Task `check-test`", 1)[1]
    assert "the test file alone" in check_test


# ---------------------------------------------------------------- advance exit codes


def test_advance_hands_the_round_to_the_auditor_with_exit_0(run_folder):
    code, out = run_cli("advance")
    assert code == 0 and "TF_TASK: evaluate-component" in out
    write(run_folder / "evaluation/r1.json", EVALUATION)
    code, out = run_cli("advance")
    assert code == 0 and "TF_TASK: audit-evaluation" in out
    assert state(run_folder)["phase"] == "EVALUATION"


def test_advance_hands_a_red_test_to_its_checker_with_exit_0(project, run_folder):
    red_t1(project, run_folder)
    code, out = run_cli("advance")
    assert code == 0 and "TF_TASK: check-test" in out


def test_the_round_cap_exits_1(run_folder):
    for n in range(1, tf_run.ROUND_CAP + 1):
        work = write(run_folder / f"evaluation/r{n}.json", dict(EVALUATION, round=n))
        audit(run_folder, work, n, [MAJOR])
        code, out = run_cli("advance")
    assert code == 1 and "BLOCKED" in out


def test_the_check_cap_exits_1(project, run_folder):
    red_t1(project, run_folder)
    for n in range(1, tf_run.CHECK_CAP + 1):
        mismatch = check_doc(project, n, "MISMATCH", [MAJOR])
        work = write(run_folder / f"checks/T1/r{n}.json", mismatch)
        audit(run_folder, work, n, targets=True)
        code, out = run_cli("advance")
        if n < tf_run.CHECK_CAP:
            write_test(project, RED_BODY + f"\n# fix {n}\n")
            assert run_cli("advance")[0] == 0  # measured red again
    assert code == 1 and "BLOCKED" in out


# ---------------------------------------------------------------- minors reach the next writer

MINOR = {"id": "F2", "severity": "minor", "issue": "the seam's why is vague",
         "evidence": "seams[0]"}


def test_minors_of_a_clean_audit_reach_the_next_writer(run_folder):
    work = write(run_folder / "evaluation/r1.json", EVALUATION)
    audit(run_folder, work, 1, [MINOR])
    code, out = run_cli("advance")
    assert code == 0 and "1 minor finding" in out and "TF_TASK: write-contract" in out
    minors = state(run_folder)["minors"]
    assert minors["item"] == "evaluation" and minors["findings"] == [MINOR]
    assert minors["audit"] == "evaluation/r1.audit.json"
    assert "1 minor finding" in run_cli("status")[1]


def test_a_clean_audit_without_minors_clears_the_last_ones(run_folder):
    work = write(run_folder / "evaluation/r1.json", EVALUATION)
    audit(run_folder, work, 1, [MINOR])
    run_cli("advance")
    accept(run_folder, CONTRACT, "contract/r1.json")
    assert "minors" not in state(run_folder)
    assert "minor finding" not in run_cli("status")[1]


def test_the_writers_read_the_minors():
    agents = SKILL.parents[1] / "agents"
    assert "`minors`" in doc_text(agents / "tf-author.md")
    forces = doc_text(agents / "tf-evaluator.md").split("## Task `evaluate-forces`", 1)[1]
    assert "`minors`" in forces.split("## Task `check-test`", 1)[0]


def test_minors_end_with_the_author_auditor_phases(run_folder):
    to_design(run_folder)
    work = write(run_folder / "design/T1/r1.json", design("T1"))
    audit(run_folder, work, 1, [MINOR])
    assert run_cli("advance")[0] == 0
    assert state(run_folder)["phase"] == "TESTS" and "minors" not in state(run_folder)
