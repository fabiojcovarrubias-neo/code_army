"""What the plan gate answers when the record, the plan or the contract cannot be read.

SOURCE_OF_TRUTH: cc-slicing/plan_gate.md PG-1 to 4, 11, 22 and §6.
"""

from __future__ import annotations

import copy
import json
import os
import shutil
from pathlib import Path

import pytest
from plan_files import (
    BUILD_FILE,
    PLAN_FILE,
    RECORD_FILE,
    Project,
    as_json,
    plan_of,
    planned,
    recorded,
    requirement,
    sha256,
    snapshot,
    sound_plan,
    triples,
    verdict,
)

from tools.code_commander.plan_gate import plan_standing
from tools.code_commander.slicing_record import SlicingRecordError

SOUND = as_json(sound_plan())


@pytest.mark.parametrize("plan", [SOUND, None, b"{"], ids=["sound", "missing", "not-json"])
@pytest.mark.parametrize(("run_name", "damaged", "damage"), [
    pytest.param("../r1", "", b"", id="run-name"),
    pytest.param("", "", b"", id="run-name-empty"),
    pytest.param("r1", "slicing_record.json", b"{", id="record"),
    pytest.param("r1", "build_contract.json", b"[]", id="build-contract"),
])
def test_a_damaged_record_or_a_bad_run_name_raises(
        tmp_path: Path, run_name: str, damaged: str, damage: bytes, plan: bytes | None) -> None:
    project = Project(tmp_path)
    project.write_record()
    if plan is not None:
        project.write_plan(plan)
    if damaged:
        (project.run_folder / damaged).write_bytes(damage)
    else:  # the folder that "../r1" would reach
        shutil.copytree(project.run_folder, tmp_path / ".code_commander" / "r1")
    before = snapshot(tmp_path)

    with pytest.raises(SlicingRecordError):
        plan_standing(tmp_path, run_name)

    assert snapshot(tmp_path) == before


def _changed(change) -> bytes:
    """The sound plan after `change` was applied to it."""
    plan = copy.deepcopy(sound_plan(["x"]))
    change(plan)
    return as_json(plan)


# The objects a fault is put in, with their level: the first and the last one of each list.
PLACES = {"plan": ("plan", lambda plan: plan),
          "requirement": ("requirement", lambda plan: plan["requirements"][0]),
          "last-requirement": ("requirement", lambda plan: plan["requirements"][1]),
          "first-slice": ("slice", lambda plan: plan["slices"][0]),
          "slice": ("slice", lambda plan: plan["slices"][1])}
WRONG = {
    "plan": {"contract": [None, 1, ["docs/c.md"]], "requirements": [None, {}, "FR-1", ["FR-1"]],
             "slices": [None, {}, "S1", ["S1"]],
             "replan_reasons": [None, "x", [1], [None], ["x", 1], [1, "x"]]},
    "requirement": {"id": [None, 1, "", " \n"], "text": [None, 1, ["Add."]]},
    "slice": {"id": [None, 2, "S0", "s1", "S01", "S", "S2 ", "S2\n", "XS2", "S2\u0663", ""],
              "requirement_ids": [None, "FR-2", {}, [2], [None], [["FR-2"]], ["FR-2", 2],
                                  [2, "FR-2"]],
              "what_to_build": [None, 1, []],
              "depends_on": [None, "S1", {}, [1], [None], [["FR-2"]], ["S1", 1], [1, "S1"]],
              "risk": [None, "", "HIGH", "none", 1, ["low"]],
              "estimated_production_lines": [None, True, False, 1.0, 300.5, "300", [300]]},
}
TWICE = {  # also with the pair at one end of the list only, and in the first slice
    "requirements": lambda plan: plan["requirements"].append(requirement("FR-1", "sum.")),
    "requirements-at-the-start":
        lambda plan: plan["requirements"].insert(1, requirement("FR-1", "sum.")),
    "requirements-at-the-end":
        lambda plan: plan["requirements"].append(requirement("FR-2", "sum.")),
    "slices": lambda plan: plan["slices"].append(planned("S1", [], "more")),
    "slices-at-the-start": lambda plan: plan["slices"].insert(1, planned("S1", [], "more")),
    "slices-at-the-end": lambda plan: plan["slices"].append(planned("S2", [], "more")),
    "requirement-ids": lambda plan: plan["slices"][1].update(requirement_ids=["FR-2", "FR-2"]),
    "first-requirement-ids-at-the-start":
        lambda plan: plan["slices"][0].update(requirement_ids=["FR-1", "FR-1", "FR-2"]),
    "requirement-ids-at-the-end":
        lambda plan: plan["slices"][1].update(requirement_ids=["FR-1", "FR-2", "FR-2"]),
    "depends-on": lambda plan: plan["slices"][1].update(depends_on=["S1", "S1"]),
    "first-depends-on-at-the-start":
        lambda plan: plan["slices"][0].update(depends_on=["S2", "S2", "S3"]),
    "depends-on-at-the-end":
        lambda plan: plan["slices"][1].update(depends_on=["S3", "S1", "S1"]),
}
NO_OBJECT = {  # beside sound ones
    "first-requirement": lambda plan: plan["requirements"].insert(0, "FR-3"),
    "last-requirement": lambda plan: plan["requirements"].append("FR-3"),
    "first-slice": lambda plan: plan["slices"].insert(0, "S3"),
    "last-slice": lambda plan: plan["slices"].append("S3"),
}


def _out_of_format() -> list:
    """The sound plan with each field, at each place, missing, unknown or of a wrong type."""
    cases = []
    for place, (level, at) in PLACES.items():
        for field, values in WRONG[level].items():
            cases.append(pytest.param(_changed(lambda plan: at(plan).pop(field)),
                                      id=f"{place}-{field}-missing"))
            cases += [pytest.param(_changed(lambda plan: at(plan).update({field: value})),
                                   id=f"{place}-{field}-{value!r}") for value in values]
        cases.append(pytest.param(_changed(lambda plan: at(plan).update(note="n")),
                                  id=f"{place}-unknown-field"))
    return cases + [pytest.param(_changed(change), id=f"twice-in-{name}")
                    for name, change in TWICE.items()] + [
        pytest.param(_changed(change), id=f"{name}-no-object")
        for name, change in NO_OBJECT.items()]


UNREADABLE_BYTES = [
    pytest.param(b"", id="empty"),
    pytest.param(b"# plan", id="not-json"),
    pytest.param(b"[]", id="a-list"),
    pytest.param(b"[" * 100_000, id="nested-too-deep"),  # RecursionError
    pytest.param(b"\xef\xbb\xbf" + SOUND, id="byte-order-mark"),
    pytest.param(SOUND.replace(b"core", b"cor\xe9"), id="not-utf-8"),
    pytest.param(SOUND.decode("utf-8").encode("utf-16-le"), id="utf-16"),
    pytest.param(SOUND.replace(b'{', b'{"contract": "docs/c.md", ', 1), id="key-twice-plan"),
    pytest.param(SOUND.replace(b'"text": "Add."', b'"text": "Add.", "text": "Add."'),
                 id="key-twice-requirement"),
    pytest.param(SOUND.replace(b'"risk": "low"', b'"risk": "low", "risk": "low"'),
                 id="key-twice-slice"),
]
UNREADABLE = [("plan-unreadable", "", PLAN_FILE)]
GONE = ("started-slice-gone", "S1", "")
NO_REASON = ("replan-without-new-reason", "", "")
WHOLE_BUT_EMPTY = as_json(plan_of([], []))
BLANK_AND_FAR = as_json(plan_of(
    [requirement("FR-1", " "), requirement("FR-2", "")],
    [planned("S7", [], "", lines=-(10**12)), planned("S8", [], " ", lines=0)], [""], contract=""))
# Each risk, ids of more digits and of any text, one id and one text in several places, and the
# fields in another order.
ALL_IN_FORMAT = as_json(dict(reversed(plan_of(
    [requirement("FR-1", "Add."), requirement("\u00a7 5 \u00fc", "Add.")],
    [planned("S1", ["FR-1"], "core", risk="low"),
     planned("S10", ["\u00a7 5 \u00fc", "X-1"], "print", ["S1"], risk="high"),
     planned("S205", ["\u00a7 5 \u00fc"], "print", ["S1", "S10"], risk="medium")],
    ["y", "y"]).items())))
NOT_AUDITED = as_json(sound_plan(["x", "y"]))  # without a defect, as the next one
ACCEPTED_BEFORE = as_json(sound_plan(["x", "z"]))
SPACES_AROUND = b"\n " + NOT_AUDITED + b"\n\n"  # white space of the file, outside the object


@pytest.mark.parametrize(("plan", "expected"), [
    pytest.param("no run folder", UNREADABLE, id="no-run-folder"),
    pytest.param("no plan", UNREADABLE, id="no-plan"),
    pytest.param("a folder", UNREADABLE, id="a-folder"),
    *[pytest.param(*case.values, UNREADABLE, id=case.id)
      for case in [*UNREADABLE_BYTES, *_out_of_format()]],
    pytest.param(WHOLE_BUT_EMPTY, [NO_REASON, GONE], id="in-format-lists-empty"),
    pytest.param(WHOLE_BUT_EMPTY.replace(b"\n", b"\r\n"), [NO_REASON, GONE],
                 id="in-format-lines-end-in-crlf"),
    pytest.param(BLANK_AND_FAR, [
        ("contract-unreadable", "", ""), ("estimate-out-of-range", "S7", ""),
        ("estimate-out-of-range", "S8", ""), ("nothing-to-build", "S7", ""),
        ("nothing-to-build", "S8", ""), NO_REASON, ("requirement-unplaced", "", "FR-1"),
        ("requirement-unplaced", "", "FR-2"), GONE], id="in-format-texts-blank"),
    pytest.param(ALL_IN_FORMAT, [
        ("requirement-repeated", "", "\u00a7 5 \u00fc"), ("requirement-unknown", "S10", "X-1"),
    ], id="in-format-every-risk-and-id"),
    pytest.param(NOT_AUDITED, [], id="in-format-not-audited"),
    pytest.param(ACCEPTED_BEFORE, [], id="in-format-accepted"),
    pytest.param(SPACES_AROUND, [], id="in-format-white-space-around"),
    pytest.param(SOUND, [], id="in-format-no-record"),
])
def test_only_a_plan_in_the_format_is_checked(
        tmp_path: Path, plan_reads: list[str], plan: str | bytes, expected: list) -> None:
    project = Project(tmp_path)
    project.write_record(accepted="aa", reasons=["x"],
                         verdicts=[verdict(sha256(ACCEPTED_BEFORE), "ACCEPTED"),
                                   verdict("aa", "ACCEPTED")],
                         started=[recorded("S1", "done", {"FR-1": "Add."}, "core")])
    digest = ""
    if plan == "no run folder":
        shutil.rmtree(tmp_path / ".code_commander")
    elif plan == "a folder":
        (project.run_folder / PLAN_FILE).mkdir()
    elif isinstance(plan, bytes):
        project.write_plan(plan)
        digest = sha256(plan)
    if plan == SOUND:  # a first plan: the run has no record yet
        (project.run_folder / RECORD_FILE).unlink()
        (project.run_folder / BUILD_FILE).unlink()
    before = snapshot(tmp_path)
    plan_reads.clear()

    answer = plan_standing(tmp_path, "r1")

    assert triples(answer["defects"]) == expected
    assert answer["standing"] == ("to be corrected" if expected else
                                  "accepted" if plan == ACCEPTED_BEFORE else "not audited")
    assert answer["plan_digest"] == digest
    assert len(plan_reads) == 1 or not isinstance(plan, bytes)
    if expected == UNREADABLE:
        assert (answer["contract"], answer["slices"]) == ("", [])
    else:
        assert answer["contract"] == json.loads(plan)["contract"]
        assert [one["slice_id"] for one in answer["slices"]] == [
            one["id"] for one in json.loads(plan)["slices"]]
    assert snapshot(tmp_path) == before


def _link_folder(link: Path, target: Path) -> None:
    """A link to a folder that needs no privilege: a junction on Windows."""
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)


OF_NO_CONTRACT = [  # what the checks that need no contract find in the plan below
    ("dependency-not-earlier", "S3", "S3"), ("estimate-out-of-range", "S3", ""),
    ("requirement-added", "S1", "FR-8"), ("requirement-changed", "S1", "FR-1"),
    ("requirement-missing", "S1", "FR-9"), ("requirement-repeated", "", "FR-1"),
    ("requirement-unknown", "S3", "X-1"), ("what-to-build-changed", "S1", "")]
OF_A_CONTRACT = {  # what a contract that can be read adds, by what it holds
    "text": [("requirement-missing", "S1", "FR-3"), ("requirement-not-quoted", "", "FR-9"),
             ("started-slice-gone", "S2", "")],
    "nothing": [("requirement-not-quoted", "", item) for item in ("FR-1", "FR-8", "FR-9")]}


@pytest.mark.parametrize("root", ["root", "link-to-root"])
@pytest.mark.parametrize(("contract", "holds"), [
    pytest.param("docs/gone.md", None, id="missing"),
    pytest.param("docs", None, id="a-folder"),
    pytest.param("docs/latin.md", None, id="not-utf-8"),
    pytest.param("docs/c.md\0", None, id="no-path-at-all"),  # ValueError, not OSError
    pytest.param("<root>/docs/c.md", None, id="absolute"),
    pytest.param("../outside/c.md", None, id="outside-root"),
    pytest.param("../root-2/c.md", None, id="outside-root-with-the-same-beginning"),
    pytest.param("linked/c.md", None, id="a-link-out-of-root"),
    pytest.param("../root/docs/c.md", "text", id="out-and-back-in"),
    pytest.param("inner/c.md", "text", id="a-link-inside-root"),
    pytest.param("docs/empty.md", "nothing", id="an-empty-file"),
])
def test_an_unreadable_contract_leaves_the_other_checks(
        tmp_path: Path, contract: str, holds: str | None, root: str) -> None:
    text = "Add.\nLeft the slice.\nLeft with its slice.\n"
    project = Project(tmp_path / "root", contract_text=text)
    (project.root / "docs" / "latin.md").write_bytes(text.encode() + b"\xe9")
    (project.root / "docs" / "empty.md").write_bytes(b"")
    shutil.copytree(project.root / "docs", tmp_path / "outside")
    shutil.copytree(project.root / "docs", tmp_path / "root-2")
    _link_folder(project.root / "linked", tmp_path / "outside")
    _link_folder(project.root / "inner", project.root / "docs")
    _link_folder(tmp_path / "link-to-root", project.root)
    contract = contract.replace("<root>", project.root.as_posix())
    project.write_plan(plan_of(
        [requirement("FR-1", "Add."), requirement("FR-8", "Add."),
         requirement("FR-9", "Not in any contract.")],
        [planned("S1", ["FR-1", "FR-8"], "another core"),
         planned("S3", ["FR-9", "X-1", "FR-1"], "more", ["S3"], lines=501)],
        ["y"], contract=contract))
    project.write_record(accepted="aa", reasons=["x"], started=[
        recorded("S1", "done", {"FR-1": "Add one.", "FR-3": "Left the slice.",
                                "FR-9": "Not in any contract."}, "core"),
        recorded("S2", "started", {"FR-4": "Left with its slice."}, "print")])

    answer = plan_standing(tmp_path / root, "r1")

    of_the_contract = OF_A_CONTRACT[holds] if holds else [("contract-unreadable", "", contract)]
    assert triples(answer["defects"]) == sorted([*OF_NO_CONTRACT, *of_the_contract])
    assert answer["contract"] == contract
