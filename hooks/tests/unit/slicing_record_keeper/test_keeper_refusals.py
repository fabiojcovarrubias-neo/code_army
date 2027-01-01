"""What every call refuses, and what no call touches (RK-25, 26, 28, 31 and contract §3)."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest
from record_keeper_files import (
    CALLS,
    CONTRACT,
    RECORD,
    RUN,
    A,
    D,
    disk,
    empty_record,
    entry,
    filled_contract,
    filled_given,
    filled_record,
    given_slice,
    phase,
    read_contract,
    read_record,
    run_folder,
    write_files,
    write_filled_files,
)

from tools.code_commander.slicing_record import (
    SlicingRecordError,
    plan_history,
    record_audit_request,
    record_finished_slice,
    record_plan_verdict,
    record_planning_rounds,
    record_started_slices,
    slice_progress,
)

MISSING = object()


def _with(document: dict, place: tuple, value: object) -> bytes:
    """Return the document's text with one value set, added, or taken out when it is MISSING."""
    *parents, last = place
    parent = document
    for step in parents:
        parent = parent[step]
    if value is MISSING:
        del parent[last]
    elif isinstance(parent, list) and last == len(parent):
        parent.append(value)
    else:
        parent[last] = value
    return json.dumps(document, indent=2, ensure_ascii=False).encode("utf-8")


NOT_A_DOCUMENT = {
    "no text": b"",
    "cut off": b'{"slices": [',
    "not JSON": b"slices: none",
    "a list": b"[]",
    "null": b"null",
    "an empty object": b"{}",
    "the byte 0xFF": b"\xff",
    "nested too deeply": b"[" * 10**5 + b"]" * 10**5,
}
RECORD_FAULTS = {
    "no audited digest": (("audited_plan_digest",), MISSING),
    "no accepted digest": (("accepted_plan_digest",), MISSING),
    "no reasons": (("accepted_replan_reasons",), MISSING),
    "no verdicts": (("verdicts",), MISSING),
    "no rounds": (("planning_rounds",), MISSING),
    "no slices": (("slices",), MISSING),
    "a field more": (("note",), "x"),
    "audited digest a number": (("audited_plan_digest",), 5),
    "accepted digest a list": (("accepted_plan_digest",), []),
    "reasons a text": (("accepted_replan_reasons",), "x"),
    "a reason a number": (("accepted_replan_reasons", 0), 5),
    "verdicts an object": (("verdicts",), {}),
    "rounds a text": (("planning_rounds",), "3"),
    "rounds null": (("planning_rounds",), None),
    "rounds true": (("planning_rounds",), True),
    "rounds a fraction": (("planning_rounds",), 1.5),
    "slices null": (("slices",), None),
    "slices an object": (("slices",), {}),
    "a verdict a text": (("verdicts", 1), "REJECTED"),
    "a verdict without digest": (("verdicts", 1, "plan_digest"), MISSING),
    "a verdict without word": (("verdicts", 1, "verdict"), MISSING),
    "a verdict without defects": (("verdicts", 0, "defects"), MISSING),
    "a verdict with a field more": (("verdicts", 1, "note"), "x"),
    "a verdict on null": (("verdicts", 0, "plan_digest"), None),
    "an unknown verdict": (("verdicts", 1, "verdict"), "MAYBE"),
    "a verdict word a list": (("verdicts", 1, "verdict"), ["REJECTED"]),
    "defects an object": (("verdicts", 0, "defects"), {}),
    "a defect a text": (("verdicts", 1, "defects", 0), "size"),
    "a defect value a number": (("verdicts", 1, "defects", 0, "detail"), 600),
    "a slice a text": (("slices", 1), "S2"),
    "a slice without id": (("slices", 1, "slice_id"), MISSING),
    "a slice without state": (("slices", 0, "state"), MISSING),
    "a slice without run": (("slices", 2, "run_name"), MISSING),
    "a slice with a field more": (("slices", 0, "note"), "x"),
    "a slice id a number": (("slices", 1, "slice_id"), 5),
    "a slice id a list": (("slices", 1, "slice_id"), ["S2"]),
    "a run null": (("slices", 0, "run_name"), None),
    "a state a list": (("slices", 0, "state"), ["done"]),
    "an unknown state": (("slices", 2, "state"), "paused"),
    "a slice twice": (("slices", 3), entry("S1", "started", "r1-S1-2")),
}
CONTRACT_FAULTS = {
    "no phases": (("phases",), MISSING),
    "a field more": (("note",), "x"),
    "phases null": (("phases",), None),
    "phases an object": (("phases",), {}),
    "a phase a text": (("phases", 1), "S2"),
    "a phase without id": (("phases", 0, "slice_id"), MISSING),
    "a phase without requirements": (("phases", 1, "requirements"), MISSING),
    "a phase without what to build": (("phases", 2, "what_to_build"), MISSING),
    "a phase with a field more": (("phases", 1, "state"), "started"),
    "a phase id null": (("phases", 1, "slice_id"), None),
    "a phase id a list": (("phases", 1, "slice_id"), ["S2"]),
    "requirements an object": (("phases", 0, "requirements"), {}),
    "what to build null": (("phases", 2, "what_to_build"), None),
    "a requirement a text": (("phases", 0, "requirements", 1), "FR-2"),
    "a requirement without id": (("phases", 0, "requirements", 1, "requirement_id"), MISSING),
    "a requirement without text": (("phases", 2, "requirements", 0, "text"), MISSING),
    "a requirement with a field more": (("phases", 0, "requirements", 0, "note"), "x"),
    "a requirement id a number": (("phases", 1, "requirements", 0, "requirement_id"), 2),
    "a requirement text null": (("phases", 0, "requirements", 1, "text"), None),
    "a phase twice": (("phases", 3), phase("S1", [], "other")),
}


@pytest.mark.parametrize(
    ("name", "content"),
    [
        *(
            pytest.param(name, content, id=f"{name}: {fault}")
            for name in (RECORD, CONTRACT)
            for fault, content in NOT_A_DOCUMENT.items()
        ),
        pytest.param(
            RECORD,
            _with(filled_record(), ("slices", 0, "run_name"), "#").replace(b"#", b"\xff"),
            id="slicing_record.json: 0xFF inside a text",
        ),
        pytest.param(
            CONTRACT,
            _with(filled_contract(), ("phases", 0, "what_to_build"), "#").replace(b"#", b"\xff"),
            id="build_contract.json: 0xFF inside a text",
        ),
        pytest.param(
            RECORD,
            json.dumps(filled_record()).encode("utf-16"),
            id="slicing_record.json: whole, but in UTF-16",
        ),
        pytest.param(
            CONTRACT,
            json.dumps(filled_contract()).encode("utf-16"),
            id="build_contract.json: whole, but in UTF-16",
        ),
        *(
            pytest.param(RECORD, _with(filled_record(), *fault), id=f"slicing_record.json: {why}")
            for why, fault in RECORD_FAULTS.items()
        ),
        *(
            pytest.param(
                CONTRACT, _with(filled_contract(), *fault), id=f"build_contract.json: {why}"
            )
            for why, fault in CONTRACT_FAULTS.items()
        ),
    ],
)
def test_a_damaged_file_is_refused_by_every_call(tmp_path: Path, name: str, content: bytes) -> None:
    # In one project the other file is whole, in the other it is absent.
    beside, alone = tmp_path / "beside", tmp_path / "alone"
    (write_filled_files(beside) / name).write_bytes(content)
    (write_files(alone, None, None) / name).write_bytes(content)
    before = disk(tmp_path)

    for root in (beside, alone):
        for call in CALLS.values():
            with pytest.raises(SlicingRecordError) as raised:
                call(root)
            assert isinstance(raised.value, RuntimeError)
            assert disk(tmp_path) == before


FOLDER_MAKING_CALLS = [
    CALLS["audit request"],
    CALLS["rejected verdict"],
    CALLS["accepted verdict"],
    CALLS["planning rounds"],
    lambda root: record_started_slices(root, RUN, [given_slice("S1", "r1-S1-1", [A], "core")]),
]


def _folder_instead_of(name: str) -> Callable[[Path], None]:
    def prepare(root: Path) -> None:
        path = write_filled_files(root) / name
        path.unlink()
        path.mkdir()

    return prepare


def _file_instead_of(folder: str) -> Callable[[Path], None]:
    def prepare(root: Path) -> None:
        path = root / folder
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"in the way")

    return prepare


@pytest.mark.parametrize(
    ("prepare", "calls"),
    [
        pytest.param(_folder_instead_of(RECORD), list(CALLS.values()), id="folder at the record"),
        pytest.param(
            _folder_instead_of(CONTRACT), list(CALLS.values()), id="folder at the build contract"
        ),
        pytest.param(
            _file_instead_of(".code_commander/slicing/r1"),
            FOLDER_MAKING_CALLS,
            id="file at the run folder",
        ),
        pytest.param(
            _file_instead_of(".code_commander/slicing"),
            FOLDER_MAKING_CALLS,
            id="file at the folder of the runs",
        ),
        pytest.param(
            _file_instead_of(".code_commander"), FOLDER_MAKING_CALLS, id="file at the top folder"
        ),
    ],
)
def test_an_obstacle_on_disk_is_refused_and_stays(
    tmp_path: Path, prepare: Callable[[Path], None], calls: list[Callable[[Path], object]]
) -> None:
    prepare(tmp_path)
    before = disk(tmp_path)

    for call in calls:
        with pytest.raises(SlicingRecordError):
            call(tmp_path)
        assert disk(tmp_path) == before


@pytest.mark.parametrize(
    "run_name",
    [
        "../x",
        "",
        "r 1",
        "r1\n",
        "r.1",
        "r1.",
        "r1 ",
        "r1/x",
        "r1\\x",
        "..",
        "r_1",
        "\u00e91",
        "r\u0661",
    ],
)
@pytest.mark.parametrize(
    "function",
    [
        "plan_history",
        "slice_progress",
        "record_audit_request",
        "record_plan_verdict",
        "record_planning_rounds",
        "record_started_slices",
        "record_finished_slice",
    ],
)
def test_a_run_name_of_another_form_is_refused(
    tmp_path: Path, function: str, run_name: str
) -> None:
    calls = {
        "plan_history": lambda root: plan_history(root, run_name),
        "slice_progress": lambda root: slice_progress(root, run_name),
        "record_audit_request": lambda root: record_audit_request(root, run_name, "a2"),
        "record_plan_verdict": lambda root: record_plan_verdict(
            root, run_name, "bb", "REJECTED", [D], []
        ),
        "record_planning_rounds": lambda root: record_planning_rounds(root, run_name, 5),
        "record_started_slices": lambda root: record_started_slices(root, run_name, filled_given()),
        "record_finished_slice": lambda root: record_finished_slice(root, run_name, "S2"),
    }
    # In one project nothing exists; in the other, whole files stand where the name would lead,
    # so that the name is the only reason to refuse the call.
    empty, filled = tmp_path / "empty", tmp_path / "filled"
    empty.mkdir()
    write_filled_files(filled, run_name.rstrip())  # Windows makes no folder that ends in a space.
    before = disk(tmp_path)

    for root in (empty, filled):
        with pytest.raises(SlicingRecordError):
            calls[function](root)
        assert disk(tmp_path) == before


def _lines(path: Path) -> list[str]:
    """Return the file's lines; their ends and a last empty line are not part of the contract."""
    return path.read_bytes().decode("utf-8").replace("\r\n", "\n").rstrip("\n").split("\n")


def test_the_files_are_indented_text_with_their_own_characters(tmp_path: Path) -> None:
    texts = ["§4 – ü", "日本 😀", 'a "quoted" \\ line\nand another']
    requirements = [
        {"requirement_id": f"FR-{number}", "text": text} for number, text in enumerate(texts)
    ]
    defect = {"kind": "size", "detail": "über 600 – §4"}

    record_started_slices(
        tmp_path, RUN, [given_slice("S1", "r1-S1-1", requirements, "Prüfen – §5")]
    )
    record_plan_verdict(tmp_path, RUN, "bb", "REJECTED", [defect], [])

    record = empty_record() | {
        "verdicts": [{"plan_digest": "bb", "verdict": "REJECTED", "defects": [defect]}],
        "slices": [entry("S1", "started", "r1-S1-1")],
    }
    contract = {"phases": [phase("S1", requirements, "Prüfen – §5")]}
    assert read_record(tmp_path) == record
    assert read_contract(tmp_path) == contract
    folder = run_folder(tmp_path)
    contract_bytes = (folder / CONTRACT).read_bytes()
    assert "§4 – ü".encode() in contract_bytes
    assert "日本 😀".encode() in contract_bytes
    assert "über 600 – §4".encode() in (folder / RECORD).read_bytes()
    for name, read in ((RECORD, read_record), (CONTRACT, read_contract)):
        whole = json.dumps(read(tmp_path), indent=2, ensure_ascii=False)
        assert _lines(folder / name) == whole.split("\n")
    text_lines = [line for line in _lines(folder / CONTRACT) if '"text": ' in line]
    assert len(text_lines) == len(texts)
    history = plan_history(tmp_path, RUN)
    assert history["started_slices"][0]["requirements"] == requirements
    assert history["verdicts"] == record["verdicts"]


@pytest.mark.parametrize(
    ("contract", "plan"),
    [
        pytest.param(
            {"phases": [phase("S1", [A], "core"), phase("S3", [A], "save")]},
            b"\xff not a plan",  # Reading it as text or JSON would fail.
            id="S2 has no phase, the plan is not JSON",
        ),
        pytest.param(
            None,
            json.dumps(filled_contract()).encode("utf-8"),
            id="no build contract, the plan has a phase for each slice",
        ),
    ],
)
@pytest.mark.parametrize("name", list(CALLS))
def test_the_slice_plan_is_neither_changed_nor_read(
    tmp_path: Path, name: str, contract: dict | None, plan: bytes
) -> None:
    with_plan, without_plan = tmp_path / "with", tmp_path / "without"
    plan_file = write_files(with_plan, filled_record(), contract) / "slice_plan.json"
    plan_file.write_bytes(plan)
    write_files(without_plan, filled_record(), contract)

    answer = CALLS[name](with_plan)

    assert answer == CALLS[name](without_plan)
    assert plan_file.read_bytes() == plan
    plan_file.unlink()
    assert disk(with_plan) == disk(without_plan)
