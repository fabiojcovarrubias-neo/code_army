"""The DONE contract and its row projection, and the Hypothesis pin check (schema
"`test_contract.json`", "The Hypothesis pin")."""

from __future__ import annotations

import lt_contract
import pytest
import tf_tests_phase
from conftest import HYPOTHESIS_VERSION, split_evaluation, split_write, write_files
from lt_contract import SCHEMA, build_contract, pin_errors, project_row, project_rows

STATE = {
    "run_id": "r1",
    "spec": "spec.md",
    "spec_sha256": "a" * 64,
    "hypothesis_version": HYPOTHESIS_VERSION,
}


def rules_by_id() -> dict[str, dict]:
    return {r["id"]: r for r in split_evaluation()["rules"]}


def test_a_row_takes_its_highest_tier_first_rule_and_default_forces():
    row = dict(split_write()["tests"][2], rules=["R6", "R3", "R1"])
    projected = project_row(row, rules_by_id(), split_evaluation()["seams"])
    assert projected["risk"] == "high" and projected["behaviour"] == "R6"
    assert projected["forces"] == {
        "incremental": {"tier": "every_change", "impact_note": ""},
        "parallel": {"resources": [], "isolation": "none", "serial_with": [],
                     "determined_by": lt_contract.PARALLEL_DETERMINED_BY},
    }
    assert "expected_kills" not in projected and "no_kill_reason" not in projected


def test_the_rows_own_scheduling_fields_become_its_forces():
    row = dict(
        split_write()["tests"][3],
        tier="checkpoint",
        resources=["db"],
        isolation="tmp_dir",
        serial_with=["T1"],
    )
    projected = project_row(row, rules_by_id(), split_evaluation()["seams"])
    assert projected["forces"] == {
        "incremental": {"tier": "checkpoint", "impact_note": ""},
        "parallel": {"resources": ["db"], "isolation": "tmp_dir", "serial_with": ["T1"],
                     "determined_by": lt_contract.PARALLEL_DETERMINED_BY},
    }
    assert not {"tier", "resources", "isolation", "serial_with"} & set(projected)
    assert projected["risk"] == "low"


def test_projection_leaves_the_row_it_reads_unchanged():
    row = dict(split_write()["tests"][0], tier="checkpoint")
    before = dict(row)
    project_row(row, rules_by_id(), split_evaluation()["seams"])
    assert row == before


def test_the_done_contract_is_lean_and_carries_what_pass_two_reads():
    contract = build_contract(STATE, split_evaluation(), split_write()["tests"])
    assert contract["schema"] == SCHEMA == "lean-tests/1"
    assert contract["test_deps"] == {"hypothesis": HYPOTHESIS_VERSION}
    assert contract["component"] == {
        "name": "billing.split",
        "spec": "spec.md",
        "spec_sha256": "a" * 64,
    }
    assert contract["mutation_tool"]["name"] == "pytest-gremlins"
    assert [t["id"] for t in contract["tests"]] == ["T1", "T2", "T3", "T4"]
    for test in contract["tests"]:
        assert {
            "test_file",
            "test_name",
            "stubs",
            "forces",
            "given",
            "when",
            "then",
            "anti_gaming",
            "seam",
            "in_process",
            "risk",
            "behaviour",
        } <= set(test)
        assert "expected_kills" not in test
    assert [r["id"] for r in contract["rules"]] == ["R1", "R2", "R3", "R4", "R5", "R6"]


# ---------------------------------------------------------------- the PARALLEL determination

SECOND_SEAM = {"name": "billing.split.round_cents", "path": "src/billing/cache.py",
               "symbol": "round_cents", "signature": "def round_cents(value)", "resources": []}


def evaluation_with(*seam_resources: list[str]) -> dict:
    """The split_bill evaluation with split_bill's resources, then a second seam's, as given."""
    evaluation = split_evaluation()
    evaluation["seams"][0]["resources"] = list(seam_resources[0])
    if len(seam_resources) > 1:
        evaluation["seams"].append(dict(SECOND_SEAM, resources=list(seam_resources[1])))
    return evaluation


def parallel_of(rows: list[dict], evaluation: dict, test_id: str) -> dict:
    projected = project_rows(rows, evaluation)
    return next(t for t in projected if t["id"] == test_id)["forces"]["parallel"]


def test_a_row_takes_the_resources_of_its_seam():
    parallel = parallel_of(split_write()["tests"], evaluation_with(["ledger file"]), "T1")
    assert parallel["resources"] == ["ledger file"]
    assert parallel["resources"] or parallel["serial_with"]  # not mutant-parallel-safe in ptm


def test_a_row_takes_the_resources_of_every_seam_its_stubs_sit_at():
    rows = split_write()["tests"]
    rows[0]["stubs"] = rows[0]["stubs"] + [
        {k: SECOND_SEAM[k] for k in ("path", "symbol", "signature")}]
    evaluation = evaluation_with([], ["cache"])
    assert "cache" in parallel_of(rows, evaluation, "T1")["resources"]
    assert parallel_of(rows, evaluation, "T2")["resources"] == []  # no stub at the second seam


def test_a_state_free_row_stays_parallel():
    projected = project_rows(split_write()["tests"], evaluation_with([], []))
    assert projected[0]["forces"]["parallel"] == {
        "resources": [], "isolation": "none", "serial_with": [],
        "determined_by": lt_contract.PARALLEL_DETERMINED_BY}
    assert tf_tests_phase._may_overlap(projected[0], projected[1])


def test_the_rows_own_resources_join_its_seams():
    rows = split_write()["tests"]
    rows[0]["resources"] = ["db"]
    parallel = parallel_of(rows, evaluation_with(["ledger file", "db"]), "T1")
    assert parallel["resources"] == ["db", "ledger file"]


def test_projection_is_independent_of_seam_order():
    rows = split_write()["tests"]
    rows[0]["resources"] = ["zeta"]
    rows[0]["stubs"] = rows[0]["stubs"] + [
        {k: SECOND_SEAM[k] for k in ("path", "symbol", "signature")}]
    evaluation = evaluation_with(["ledger file"], ["cache"])
    reversed_seams = dict(evaluation, seams=list(reversed(evaluation["seams"])))
    assert project_rows(rows, evaluation) == project_rows(rows, reversed_seams)
    assert parallel_of(rows, evaluation, "T1")["resources"] == ["cache", "ledger file", "zeta"]


def test_every_projected_parallel_names_its_determination():
    contract = build_contract(STATE, split_evaluation(), split_write()["tests"])
    assert lt_contract.PARALLEL_DETERMINED_BY == "lean evaluation"
    assert [t["forces"]["parallel"]["determined_by"] for t in contract["tests"]] == [
        lt_contract.PARALLEL_DETERMINED_BY] * 4


def test_an_evaluation_without_seam_resources_never_projects():
    evaluation = split_evaluation()
    del evaluation["seams"][0]["resources"]  # accepted before seams carried resources
    rows = split_write()["tests"]
    with pytest.raises(lt_contract.UndeterminedSeamResources):
        project_row(rows[0], rules_by_id(), evaluation["seams"])
    with pytest.raises(lt_contract.UndeterminedSeamResources):
        build_contract(STATE, evaluation, rows)


# ---------------------------------------------------------------- the pin


@pytest.mark.parametrize(
    "files",
    [
        {"pyproject.toml": f'[dependency-groups]\ndev = ["hypothesis=={HYPOTHESIS_VERSION}"]\n'},
        {
            "pyproject.toml": f'[project]\nname = "x"\n[project.optional-dependencies]\ntest = ["hypothesis == {HYPOTHESIS_VERSION}"]\n'  # noqa: E501
        },
        {
            "pyproject.toml": "[tool.pytest.ini_options]\n",
            "requirements-dev.txt": f"pytest\nhypothesis=={HYPOTHESIS_VERSION}  # pinned\n",
        },
    ],
)
def test_the_pin_is_accepted_in_each_named_place(tmp_path, files):
    write_files(tmp_path, files)
    assert pin_errors(tmp_path, HYPOTHESIS_VERSION) == []


@pytest.mark.parametrize(
    "files",
    [
        {"pyproject.toml": '[tool.pytest.ini_options]\ntestpaths = ["tests"]\n'},
        {"pyproject.toml": '[dependency-groups]\ndev = ["hypothesis==1.0.0"]\n'},
        {"pyproject.toml": f'[dependency-groups]\ndev = ["hypothesis>={HYPOTHESIS_VERSION}"]\n'},
        {
            "pyproject.toml": f'[project]\nname = "x"\ndependencies = ["hypothesis=={HYPOTHESIS_VERSION}"]\n'  # noqa: E501
        },
        {"requirements.txt": f"hypothesis=={HYPOTHESIS_VERSION}\n"},
        {},
    ],
)
def test_no_pin_a_wrong_version_or_another_place_is_refused(tmp_path, files):
    write_files(tmp_path, files)
    errors = pin_errors(tmp_path, HYPOTHESIS_VERSION)
    assert errors and HYPOTHESIS_VERSION in errors[0]


def test_an_unreadable_pyproject_is_refused_not_raised(tmp_path):
    write_files(tmp_path, {"pyproject.toml": "[dependency-groups\n"})
    assert any("pyproject.toml" in e for e in pin_errors(tmp_path, HYPOTHESIS_VERSION))
