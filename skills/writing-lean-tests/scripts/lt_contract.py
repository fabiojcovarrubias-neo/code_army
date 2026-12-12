"""The pass-2 input of a writing-lean-tests run, and the Hypothesis pin it depends on.

INTENT: Turn the accepted rows into the `lean-tests/1` contract proving-tests-with-mutants reads,
    through one projection the gate also keys its red records on, and refuse a target that does
    not pin the Hypothesis version the run's interpreter has.
OWNS: SCHEMA; the row projection (`project_row`: risk, behaviour, FORCES defaults); the DONE
    contract (`build_contract`); the dependency-pin check (`pin_errors`).
INPUTS: The run state (run id, spec, Hypothesis version), the accepted evaluation and rows; the
    target project's pyproject.toml and requirements files.
OUTPUTS: Projected rows and the contract document; a list of pin errors, empty when pinned.
INVARIANTS: A projected row has no expected_kills, no_kill_reason, forces.mutation or
    forces.improvement; its risk is the highest tier of its rules; projecting never changes the
    row it reads; the same row always projects to the same entry.
EXCLUDES: Writing files (lt_run.py); deciding when DONE is reached; installing or pinning anything
    in the target (the human does, decision Q4).
DEPENDS_ON: the standard library (tomllib).
SOURCE_OF_TRUTH: references/schema.md "`test_contract.json` (DONE only)", "The Hypothesis pin";
    owner ruling 1 (no pre-code kill plan) and decision Q4.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

from lt_formats import TIER_ORDER

SCHEMA = "lean-tests/1"
MUTATION_TOOL = {"name": "pytest-gremlins", "min_version": "1.15.1"}  # as testing-forces names it
# The row fields that schedule a test; they leave the row and become its FORCES determinations.
SCHEDULING_DEFAULTS = {"tier": "every_change", "resources": [], "isolation": "none",
                       "serial_with": []}
PIN = re.compile(r"^\s*hypothesis\s*==\s*(?P<version>[^\s;#\[]+)\s*(#.*)?$", re.IGNORECASE)
REQUIREMENTS_GLOB = "requirements*dev*.txt"


def project_row(row: dict, rules_by_id: dict[str, dict]) -> dict:
    """The contract entry of one accepted row: the same row always gives the same entry, so the red
    records the gate keys on it stay valid at DONE."""
    projected = {k: v for k, v in row.items() if k not in SCHEDULING_DEFAULTS}
    chosen = {k: row.get(k, default) for k, default in SCHEDULING_DEFAULTS.items()}
    tiers = [rules_by_id[rid]["risk"] for rid in row["rules"]]
    projected["risk"] = max(tiers, key=TIER_ORDER.index)
    projected["behaviour"] = row["rules"][0]  # pass-2 code and agents that name one behaviour
    projected["forces"] = {
        "incremental": {"tier": chosen["tier"], "impact_note": ""},
        "parallel": {"resources": list(chosen["resources"]), "isolation": chosen["isolation"],
                     "serial_with": list(chosen["serial_with"])},
    }
    return projected


def project_rows(rows: list[dict], evaluation: dict) -> list[dict]:
    rules_by_id = {r["id"]: r for r in evaluation["rules"]}
    return [project_row(row, rules_by_id) for row in rows]


def build_contract(state: dict, evaluation: dict, rows: list[dict]) -> dict:
    """The `lean-tests/1` contract: what pass 2 reads, with no planned kills (ruling 1)."""
    first_seam = evaluation["seams"][0]["name"]
    return {
        "schema": SCHEMA, "run_id": state["run_id"],
        "component": {"name": first_seam.rpartition(".")[0] or first_seam, "spec": state["spec"],
                      "spec_sha256": state["spec_sha256"]},
        "rules": evaluation["rules"], "seams": evaluation["seams"],
        "boundaries": evaluation.get("boundaries", []),
        "open_questions": evaluation.get("open_questions", []),
        "test_deps": {"hypothesis": state["hypothesis_version"]},
        "mutation_tool": dict(MUTATION_TOOL), "tests": project_rows(rows, evaluation),
    }


# ---------------------------------------------------------------- the pin (decision Q4)


def pin_errors(project: Path, version: str) -> list[str]:
    """Empty when the target pins `hypothesis==<version>` in a named place; otherwise one error that
    says where to put it. An unreadable pyproject.toml is an error, never an exception."""
    found, errors = _pyproject_pins(project / "pyproject.toml")
    for path in sorted(project.glob(REQUIREMENTS_GLOB)):
        lines = path.read_text(encoding="utf-8").splitlines()
        found += [m["version"] for line in lines if (m := PIN.match(line))]
    if version in found:
        return []
    seen = f" (found {', '.join(sorted(set(found)))})" if found else ""
    return errors + [f"the project does not pin hypothesis=={version}{seen}: add it to "
                     "pyproject.toml [dependency-groups] (for example dev) or "
                     f"[project.optional-dependencies], or to a {REQUIREMENTS_GLOB} file"]


def _pyproject_pins(path: Path) -> tuple[list[str], list[str]]:
    if not path.is_file():
        return [], []
    try:
        doc = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        return [], [f"pyproject.toml does not parse ({exc})"]
    groups = list(_lists(doc.get("dependency-groups")))
    groups += list(_lists(doc.get("project", {}).get("optional-dependencies")))
    items = [item for group in groups for item in group if isinstance(item, str)]
    return [m["version"] for item in items if (m := PIN.match(item))], []


def _lists(table: object):
    """The list values of a TOML table of requirement lists; anything else yields nothing."""
    if isinstance(table, dict):
        yield from (value for value in table.values() if isinstance(value, list))
