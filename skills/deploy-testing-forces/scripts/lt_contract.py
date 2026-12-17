"""The pass-2 input of a deploy-testing-forces run, and the Hypothesis pin it depends on.

INTENT: Turn the accepted rows into the `lean-tests/1` contract execute-testing-forces reads,
    through one projection the gate also keys its red records on, and refuse a target that does
    not pin the Hypothesis version the run's interpreter has.
OWNS: SCHEMA and the contract's file name (CONTRACT_FILE); the row projection (`project_row`:
    risk, behaviour, FORCES defaults); the PARALLEL
    determination (`parallel_determination`: the resources an entry reaches through its row and
    seams, PARALLEL_DETERMINED_BY); the refusal to project from a seam without `resources`
    (`UndeterminedSeamResources`); the DONE contract (`build_contract`); the parallel amendment of
    a DONE contract on disk (`amend_contract`: the merge, the drift check `ContractDrift`, the
    re-projection); the dependency-pin check (`pin_errors`).
INPUTS: The run state (run id, spec, Hypothesis version), the accepted evaluation (its rules and
    seams) and rows; the
    target project's pyproject.toml and requirements files.
OUTPUTS: Projected rows and the contract document; a list of pin errors, empty when pinned.
INVARIANTS: A projected row has no expected_kills, no_kill_reason, forces.mutation or
    forces.improvement; its risk is the highest tier of its rules; projecting never changes the
    row it reads; the same row and seams always project to the same entry, whatever the seams'
    order; a projected PARALLEL determination comes from audited seam resources and the row, never
    a default: a seam without `resources` refuses the projection; an amended entry differs from
    the disk entry only in `forces.parallel`, and an amendment never drops a stub the red check
    ran against.
EXCLUDES: Writing files (lt_run.py, lt_amend.py); deciding when DONE is reached; installing or
    pinning anything in the target (the human does, decision Q4).
DEPENDS_ON: lt_formats (TIER_ORDER); the standard library (copy, tomllib).
SOURCE_OF_TRUTH: references/schema.md "`test_contract.json` (DONE only)", "Evaluation" (a seam's
    `resources`), "The Hypothesis pin"; owner ruling 1 (no pre-code kill plan) and decision Q4;
    ISSUES.md R4 (gap G-15: parallel safety established, not assumed); references/schema.md
    "Parallel amendment" (WP-amend spec_1 §3.4, decision D4: re-project only the PARALLEL
    determination).
"""

from __future__ import annotations

import copy
import re
import tomllib
from pathlib import Path

from lt_formats import TIER_ORDER

SCHEMA = "lean-tests/1"
CONTRACT_FILE = "test_contract.json"  # the contract's name in the run folder
MUTATION_TOOL = {"name": "pytest-gremlins", "min_version": "1.15.1"}  # as testing-forces names it
# The row fields that schedule a test; they leave the row and become its FORCES determinations.
# `resources` has no default: the projection joins the row's own with its seams' (R4).
SCHEDULING_DEFAULTS = {"tier": "every_change", "isolation": "none", "serial_with": []}
SCHEDULING_FIELDS = (*SCHEDULING_DEFAULTS, "resources")
# Names who made a projected PARALLEL determination, so pass 2 tells it from a pre-R4 default.
PARALLEL_DETERMINED_BY = "lean evaluation"
PIN = re.compile(r"^\s*hypothesis\s*==\s*(?P<version>[^\s;#\[]+)\s*(#.*)?$", re.IGNORECASE)
REQUIREMENTS_GLOB = "requirements*dev*.txt"


class UndeterminedSeamResources(ValueError):
    """An accepted evaluation's seam has no `resources` (evaluated before seams carried them):
    nobody determined whether its tests may run in parallel, so nothing is projected."""


class ContractDrift(ValueError):
    """The contract on disk is not this run's DONE contract: it differs from the projection of the
    accepted rows beyond `forces.parallel` and a widened stub list."""


def project_row(row: dict, rules_by_id: dict[str, dict], seams: list[dict]) -> dict:
    """The contract entry of one accepted row: the same row and seams always give the same entry,
    so the red records the gate keys on it stay valid at DONE."""
    parallel = parallel_determination(row, seams, row["stubs"])
    projected = {k: v for k, v in row.items() if k not in SCHEDULING_FIELDS}
    tiers = [rules_by_id[rid]["risk"] for rid in row["rules"]]
    projected["risk"] = max(tiers, key=TIER_ORDER.index)
    projected["behaviour"] = row["rules"][0]  # pass-2 code and agents that name one behaviour
    projected["forces"] = {
        "incremental": {"tier": row.get("tier", SCHEDULING_DEFAULTS["tier"]), "impact_note": ""},
        "parallel": parallel,
    }
    return projected


def parallel_determination(row: dict, seams: list[dict], stubs: list[dict]) -> dict:
    """The audited PARALLEL setting of one entry: `resources` reached through the row and the seams
    `stubs` sit at, `isolation` and `serial_with` from the row, and who determined it. The one
    owner of the setting, for the projection and for an amendment of a contract on disk."""
    chosen = {k: row.get(k, default) for k, default in SCHEDULING_DEFAULTS.items()}
    return {"resources": shared_resources(row, seams, stubs), "isolation": chosen["isolation"],
            "serial_with": list(chosen["serial_with"]), "determined_by": PARALLEL_DETERMINED_BY}


def shared_resources(row: dict, seams: list[dict], stubs: list[dict]) -> list[str]:
    """The sorted union of the row's own `resources` and those of its `seam` and of every seam one
    of `stubs` sits at; raises UndeterminedSeamResources if any seam lacks `resources`."""
    undetermined = sorted(s["name"] for s in seams if "resources" not in s)
    if undetermined:
        raise UndeterminedSeamResources(
            f"seams {', '.join(undetermined)} have no resources (evaluated before seams carried "
            "them); no parallel determination can be projected: re-run EVALUATE, or for a DONE "
            "run, `lt_run.py amend-parallel`")
    places = {(stub["path"], stub["symbol"]) for stub in stubs}
    reached = [s for s in seams if s["name"] == row["seam"] or (s["path"], s["symbol"]) in places]
    return sorted(set(row.get("resources", [])).union(*(s["resources"] for s in reached)))


def project_rows(rows: list[dict], evaluation: dict) -> list[dict]:
    rules_by_id = {r["id"]: r for r in evaluation["rules"]}
    return [project_row(row, rules_by_id, evaluation["seams"]) for row in rows]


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


# ---------------------------------------------------------------- the parallel amendment


def amend_contract(state: dict, evaluation: dict, rows: list[dict], disk: dict,
                   amendment: dict) -> tuple[dict, list[str]]:
    """The disk contract with each seam's amended `resources` and each entry's `forces.parallel`
    re-projected (over the entry's own, possibly human-widened, stubs), and the ids whose stubs
    widen the projection. Raises ContractDrift when `disk` is not the projection of the accepted
    rows up to those parts. Reads its inputs, never changes them."""
    evaluation, rows = merge_amendment(evaluation, rows, amendment)
    projected = build_contract(state, evaluation, rows)
    _require_contract_shape(disk)
    _require_no_drift(disk, projected)
    widened = _widened_ids(disk, projected)
    rows_by_id = {row["id"]: row for row in rows}
    new = copy.deepcopy(disk)
    new["seams"] = projected["seams"]
    for entry in new["tests"]:
        entry["forces"]["parallel"] = parallel_determination(
            rows_by_id[entry["id"]], evaluation["seams"], entry["stubs"])
    return new, widened


def _widened_ids(disk: dict, projected: dict) -> list[str]:
    """The ids whose disk stubs add to the projected ones; ContractDrift if one drops a stub (the
    red check ran against every projected stub). Entries pair by position: the drift view equal."""
    pairs = list(zip(disk["tests"], projected["tests"], strict=True))
    dropped = [entry["id"] for entry, own in pairs
               if any(stub not in entry["stubs"] for stub in own["stubs"])]
    if dropped:
        raise ContractDrift(f"{', '.join(dropped)} dropped a stub its red check ran against")
    return [entry["id"] for entry, own in pairs if entry["stubs"] != own["stubs"]]


def merge_amendment(evaluation: dict, rows: list[dict], amendment: dict) -> tuple[dict, list[dict]]:
    """Copies of the accepted evaluation and rows, each seam given its amended `resources` and each
    row the sorted union of its own and its amended ones."""
    seams = {s["name"]: s["resources"] for s in amendment["seams"]}
    tests = {t["id"]: t["resources"] for t in amendment["tests"]}
    evaluation, rows = copy.deepcopy(evaluation), copy.deepcopy(rows)
    for seam in evaluation["seams"]:
        seam["resources"] = list(seams[seam["name"]])
    for row in rows:
        row["resources"] = sorted(set(row.get("resources", [])) | set(tests[row["id"]]))
    return evaluation, rows


def _require_contract_shape(contract: object) -> None:
    """An object whose `seams` and `tests` are lists of objects, each test with a `stubs` list
    and an object `forces.parallel`, as `build_contract` writes them; anything else is not this
    run's contract (ContractDrift), so the comparison never crashes on it."""
    if not (_lists_of_objects(contract) and all(map(_entry_shaped, contract["tests"]))):
        raise ContractDrift("it is not shaped like a lean-tests contract (seams, tests, their "
                            "stubs and forces.parallel)")


def _lists_of_objects(contract: object) -> bool:
    return isinstance(contract, dict) and all(
        isinstance(contract.get(key), list) and all(isinstance(x, dict) for x in contract[key])
        for key in ("seams", "tests"))


def _entry_shaped(entry: dict) -> bool:
    forces = entry.get("forces")
    return (isinstance(entry.get("stubs"), list) and isinstance(forces, dict)
            and isinstance(forces.get("parallel"), dict))


def _require_no_drift(disk: dict, projected: dict) -> None:
    if _drift_view(disk) != _drift_view(projected):
        raise ContractDrift("it differs from the projection of the accepted rows beyond "
                            "forces.parallel and the stubs (or in test order)")


def _drift_view(contract: dict) -> dict:
    """The contract without what an amendment re-projects (seam `resources`, `forces.parallel`
    `resources` and `determined_by`) or a human may widen (`stubs`)."""
    view = copy.deepcopy(contract)
    for seam in view.get("seams", []):
        seam.pop("resources", None)
    for entry in view.get("tests", []):
        entry.pop("stubs", None)
        for key in ("resources", "determined_by"):
            entry.get("forces", {}).get("parallel", {}).pop(key, None)
    return view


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
