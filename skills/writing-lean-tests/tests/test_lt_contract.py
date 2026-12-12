"""The DONE contract and its row projection, and the Hypothesis pin check (schema
"`test_contract.json`", "The Hypothesis pin")."""

from __future__ import annotations

import pytest
from conftest import HYPOTHESIS_VERSION, split_evaluation, split_write, write_files
from lt_contract import SCHEMA, build_contract, pin_errors, project_row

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
    projected = project_row(row, rules_by_id())
    assert projected["risk"] == "high" and projected["behaviour"] == "R6"
    assert projected["forces"] == {
        "incremental": {"tier": "every_change", "impact_note": ""},
        "parallel": {"resources": [], "isolation": "none", "serial_with": []},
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
    projected = project_row(row, rules_by_id())
    assert projected["forces"] == {
        "incremental": {"tier": "checkpoint", "impact_note": ""},
        "parallel": {"resources": ["db"], "isolation": "tmp_dir", "serial_with": ["T1"]},
    }
    assert not {"tier", "resources", "isolation", "serial_with"} & set(projected)
    assert projected["risk"] == "low"


def test_projection_leaves_the_row_it_reads_unchanged():
    row = dict(split_write()["tests"][0], tier="checkpoint")
    before = dict(row)
    project_row(row, rules_by_id())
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
