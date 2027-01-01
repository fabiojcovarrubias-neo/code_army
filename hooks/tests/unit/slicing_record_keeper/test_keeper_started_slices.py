"""What `record_started_slices` makes of the slices given to it (RK-3, 9 to 14, 21, 29, 30)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import NamedTuple

import pytest
from hypothesis import example, given
from hypothesis import strategies as st
from record_keeper_files import (
    B2,
    CONTRACT,
    RECORD,
    RUN,
    A,
    B,
    C,
    disk,
    empty_record,
    entry,
    filled_contract,
    filled_record,
    given_slice,
    phase,
    read_contract,
    read_record,
    write_files,
    write_filled_files,
)

from tools.code_commander.slicing_record import (
    SlicingRecordError,
    record_audit_request,
    record_plan_verdict,
    record_planning_rounds,
    record_started_slices,
)

TEXTS = st.text(max_size=6)


@pytest.mark.parametrize(
    ("record_call", "file_names"),
    [
        pytest.param(
            record_audit_request,
            [RECORD],
            id="audit request",
        ),
        pytest.param(
            lambda root, run_name, digest: record_plan_verdict(
                root, run_name, digest, "REJECTED", [], []
            ),
            [RECORD],
            id="verdict",
        ),
        pytest.param(
            lambda root, run_name, digest: record_planning_rounds(root, run_name, len(digest)),
            [RECORD],
            id="planning rounds",
        ),
        pytest.param(
            lambda root, run_name, digest: record_started_slices(
                root, run_name, [given_slice("S1", digest, [A], "core")]
            ),
            [CONTRACT, RECORD],
            id="started slices",
        ),
    ],
)
@pytest.mark.parametrize("standing", ["", ".code_commander", ".code_commander/slicing"])
def test_a_recording_call_makes_the_run_folder(
    tmp_path: Path,
    record_call: Callable[[Path, str, str], object],
    file_names: list[str],
    standing: str,
) -> None:
    (tmp_path / standing).mkdir(parents=True, exist_ok=True)
    slicing = tmp_path / ".code_commander" / "slicing"

    runs = {}
    for run_name, digest in (("r1", "a"), ("Slicing-2", "bc"), ("2026-12-31", "def"), ("-r", "")):
        record_call(tmp_path, run_name, digest)
        runs[run_name] = disk(slicing / run_name)

    for run_name, files in runs.items():
        assert sorted(files) == file_names
        assert disk(slicing / run_name) == files  # The later runs left it as it was.
    assert len({files[RECORD] for files in runs.values()}) == len(runs)
    assert {path.name for path in slicing.iterdir()} == set(runs)
    assert [path.name for path in tmp_path.iterdir()] == [".code_commander"]
    assert [path.name for path in (tmp_path / ".code_commander").iterdir()] == ["slicing"]


@pytest.mark.parametrize(
    ("recorded", "slices", "expected"),
    [
        pytest.param(
            [],
            [
                given_slice("S9", "r1-S9-1", [A], "core"),
                given_slice("S10", "r1-S10-1", [B], "print"),
                given_slice("S2", "r1-S2-1", [C], "save"),
            ],
            [
                entry("S9", "started", "r1-S9-1"),
                entry("S10", "started", "r1-S10-1"),
                entry("S2", "started", "r1-S2-1"),
            ],
            id="several at once, not sorted",
        ),
        pytest.param(
            [entry("S5", "done", "r1-S5-1"), entry("S3", "started", "r1-S3-1")],
            [
                given_slice("S4", "r1-S4-1", [B], "print"),
                given_slice("S3", "r1-S3-1", [C], "save"),
                given_slice("S1", "r1-S1-1", [A], "load"),
                given_slice("S5", "r1-S5-1", [A], "core"),
            ],
            [
                entry("S5", "done", "r1-S5-1"),
                entry("S3", "started", "r1-S3-1"),
                entry("S4", "started", "r1-S4-1"),
                entry("S1", "started", "r1-S1-1"),
            ],
            id="new ones given before the recorded ones",
        ),
        pytest.param(
            [],
            [given_slice(f"S{n}", f"r1-S{n}-1", [], "") for n in range(10**4)],
            [entry(f"S{n}", "started", f"r1-S{n}-1") for n in range(10**4)],
            id="very many",
        ),
    ],
)
def test_new_slices_are_added_at_the_end_in_the_given_order(
    tmp_path: Path, recorded: list[dict], slices: list[dict], expected: list[dict]
) -> None:
    phases = [phase(run["slice_id"], [A], "core") for run in recorded]
    write_files(tmp_path, empty_record() | {"slices": recorded}, {"phases": phases})

    assert record_started_slices(tmp_path, RUN, slices) is None

    assert read_record(tmp_path)["slices"] == expected


@pytest.mark.parametrize(
    ("requirements", "what_to_build"),
    [
        pytest.param([B2], "print twice", id="changed"),
        pytest.param([B, A, C], "print", id="added"),
        pytest.param([], "", id="removed"),
        pytest.param([C, B2, A], "print", id="changed, added and in another order"),
        pytest.param([B], "print", id="only the run is another"),
    ],
)
def test_a_started_slice_takes_what_is_given_again(
    tmp_path: Path, requirements: list[dict], what_to_build: str
) -> None:
    write_filled_files(tmp_path)

    def give(second: dict) -> None:
        first = given_slice("S1", "r1-S1-1", [A, B], "core")
        third = given_slice("S3", "r1-S3-1", [C], "save")
        record_started_slices(tmp_path, RUN, [first, second, third])

    def assert_second(run_name: str, content: dict) -> None:
        slices = [
            entry("S1", "done", "r1-S1-1"),
            entry("S2", "started", run_name),
            entry("S3", "started", "r1-S3-1"),
        ]
        assert read_record(tmp_path) == filled_record() | {"slices": slices}
        first, _, third = filled_contract()["phases"]
        assert read_contract(tmp_path) == {"phases": [first, content, third]}

    give(given_slice("S2", "r1-S2-2", requirements, what_to_build))
    assert_second("r1-S2-2", phase("S2", requirements, what_to_build))

    # From the row's content back to another order of all three requirements.
    give(given_slice("S2", "r1-S2-3", [A, B, C], "again"))
    assert_second("r1-S2-3", phase("S2", [A, B, C], "again"))


S1_DONE = entry("S1", "done", "r1-S1-1")
S2_STARTED = entry("S2", "started", "r1-S2-1")
S3_STARTED = entry("S3", "started", "r1-S3-1")
S4_STARTED = entry("S4", "started", "r1-S4-1")


@pytest.mark.parametrize(
    ("recorded", "slices", "remaining"),
    [
        pytest.param(
            [S1_DONE, S2_STARTED, S3_STARTED],
            [
                given_slice("S1", "r1-S1-1", [A], "build S1"),
                given_slice("S3", "r1-S3-1", [A], "build S3"),
            ],
            [S1_DONE, S3_STARTED],
            id="one between others",
        ),
        pytest.param(
            [S2_STARTED, S3_STARTED, S1_DONE, S4_STARTED],
            [given_slice("S1", "r1-S1-1", [A], "build S1")],
            [S1_DONE],
            id="two side by side and the last",
        ),
        pytest.param([S2_STARTED, S3_STARTED], [], [], id="no slice is given"),
    ],
)
def test_a_started_slice_that_is_not_given_leaves_both_files(
    tmp_path: Path, recorded: list[dict], slices: list[dict], remaining: list[dict]
) -> None:
    before = filled_record() | {"slices": recorded}
    phases = {
        run["slice_id"]: phase(run["slice_id"], [A], f"build {run['slice_id']}") for run in recorded
    }
    write_files(tmp_path, before, {"phases": list(phases.values())})

    record_started_slices(tmp_path, RUN, slices)

    assert read_record(tmp_path) == before | {"slices": remaining}
    assert read_contract(tmp_path) == {"phases": [phases[run["slice_id"]] for run in remaining]}


@pytest.mark.parametrize(
    ("recorded", "with_phase", "slices"),
    [
        pytest.param([S1_DONE], ["S1"], [], id="no slice, only a done one recorded"),
        pytest.param(
            [S1_DONE, S2_STARTED], ["S1", "S2"], [], id="no slice, a started one recorded too"
        ),
        pytest.param(
            [S1_DONE, S2_STARTED],
            ["S1", "S2"],
            [given_slice("S2", "r1-S2-1", [A], "build S2")],
            id="only the started slice",
        ),
        pytest.param(
            [S1_DONE], ["S1"], [given_slice("S9", "r1-S9-1", [B], "print")], id="only a new slice"
        ),
        pytest.param(
            [S1_DONE, S2_STARTED],
            None,
            [given_slice("S2", "r1-S2-1", [A], "build S2")],
            id="no build contract",
        ),
        pytest.param(
            [S1_DONE, S2_STARTED],
            ["S2"],
            [given_slice("S2", "r1-S2-1", [A], "build S2")],
            id="the done slice has no phase",
        ),
        pytest.param(
            [S1_DONE, S2_STARTED, entry("S3", "done", "r1-S3-1")],
            ["S1", "S2", "S3"],
            [
                given_slice("S1", "r1-S1-1", [A], "build S1"),
                given_slice("S2", "r1-S2-2", [B], "print"),
                given_slice("S9", "r1-S9-1", [C], "save"),
            ],
            id="one of two done slices",
        ),
    ],
)
def test_a_done_slice_that_is_not_given_is_refused(
    tmp_path: Path, recorded: list[dict], with_phase: list[str] | None, slices: list[dict]
) -> None:
    contract = None
    if with_phase is not None:
        contract = {"phases": [phase(name, [A], f"build {name}") for name in with_phase]}
    write_files(tmp_path, filled_record() | {"slices": recorded}, contract)
    before = disk(tmp_path)

    with pytest.raises(SlicingRecordError):
        record_started_slices(tmp_path, RUN, slices)

    assert disk(tmp_path) == before


@pytest.mark.parametrize(
    ("recorded", "phases", "slices", "expected_slices", "expected_phases"),
    [
        pytest.param(
            [S1_DONE, S2_STARTED, S4_STARTED],
            [phase("S1", [A], "core"), phase("S2", [B], "print"), phase("S4", [C], "save")],
            [
                given_slice("S3", "r1-S3-1", [C], "load"),
                given_slice("S2", "r1-S2-1", [B], "print"),
                given_slice("S1", "r1-S1-1", [A], "core"),
            ],
            [S1_DONE, S2_STARTED, S3_STARTED],
            [phase("S1", [A], "core"), phase("S2", [B], "print"), phase("S3", [C], "load")],
            id="one new, one gone, given in another order",
        ),
        pytest.param(
            [S1_DONE],
            [phase("S1", [A], "core")],
            [
                {
                    "slice_id": "S1",
                    "run_name": "r1-S1-1",
                    "requirements": [],
                    "what_to_build": "core",
                }
            ],
            [S1_DONE],
            [phase("S1", [], "core")],
            id="a done slice with no requirement left",
        ),
        pytest.param(
            [S2_STARTED],
            [phase("S2", [B], "print")],
            [
                given_slice("S2", "r1-S2-1", [], "print"),
                given_slice("S3", "r1-S3-1", [], ""),
            ],
            [S2_STARTED, S3_STARTED],
            [phase("S2", [], "print"), phase("S3", [], "")],
            id="started slices without a requirement",
        ),
        pytest.param(
            [S2_STARTED, S3_STARTED],
            None,
            [
                given_slice("S3", "r1-S3-1", [C], "save"),
                given_slice("S2", "r1-S2-1", [B], "print"),
            ],
            [S2_STARTED, S3_STARTED],
            [phase("S2", [B], "print"), phase("S3", [C], "save")],
            id="no build contract",
        ),
        pytest.param(
            [S1_DONE, S2_STARTED, S3_STARTED],
            [phase("S1", [A], "core"), phase("S3", [C], "save")],
            [
                given_slice("S1", "r1-S1-1", [A], "core"),
                given_slice("S2", "r1-S2-1", [B], "print"),
                given_slice("S3", "r1-S3-1", [C], "save"),
            ],
            [S1_DONE, S2_STARTED, S3_STARTED],
            [phase("S1", [A], "core"), phase("S2", [B], "print"), phase("S3", [C], "save")],
            id="a phase was missing between two others",
        ),
        pytest.param(
            [S1_DONE],
            [phase("S1", [A], "core"), phase("S9", [B], "print")],
            [given_slice("S1", "r1-S1-1", [A], "core")],
            [S1_DONE],
            [phase("S1", [A], "core")],
            id="a phase of a slice that is not recorded",
        ),
        pytest.param(
            [],
            [phase("S9", [B], "print")],
            [],
            [],
            [],
            id="a phase left over and no slice at all",
        ),
        pytest.param(
            [S1_DONE, S2_STARTED],
            [phase("S2", [B], "print"), phase("S1", [A], "core")],
            [given_slice("S1", "r1-S1-1", [A], "core"), given_slice("S2", "r1-S2-1", [B], "print")],
            [S1_DONE, S2_STARTED],
            [phase("S1", [A], "core"), phase("S2", [B], "print")],
            id="the phases stood in another order",
        ),
    ],
)
def test_the_build_contract_has_one_phase_for_each_recorded_slice(
    tmp_path: Path,
    recorded: list[dict],
    phases: list[dict] | None,
    slices: list[dict],
    expected_slices: list[dict],
    expected_phases: list[dict],
) -> None:
    contract = None if phases is None else {"phases": phases}
    write_files(tmp_path, empty_record() | {"slices": recorded}, contract)

    record_started_slices(tmp_path, RUN, slices)

    assert read_record(tmp_path)["slices"] == expected_slices
    assert read_contract(tmp_path) == {"phases": expected_phases}


class Start(NamedTuple):
    """One call of `record_started_slices`: the files before it, its slices, the files after."""

    recorded: list[dict]
    phases: list[dict]
    slices: list[dict]
    recorded_after: list[dict]
    phases_after: list[dict]


@st.composite
def _done_requirements(draw: st.DrawFn) -> tuple[list[dict], list[dict], list[dict]]:
    """Return a done slice's recorded requirements, the given ones and those that must remain."""
    recorded, again, remaining = [], [], []
    fates = draw(st.lists(st.sampled_from(["remains", "leaves", "is new"]), max_size=5))
    for number, fate in enumerate(fates):
        old = {"requirement_id": f"FR-{number}", "text": draw(TEXTS)}
        if fate != "is new":
            recorded.append(old)
        if fate != "leaves":
            again.append(old | {"text": draw(TEXTS)})
        if fate == "remains":
            remaining.append(old)
    return recorded, draw(st.permutations(again)), remaining


@st.composite
def _requirements(draw: st.DrawFn) -> list[dict]:
    ids = draw(st.lists(TEXTS, unique=True, max_size=3))
    return [{"requirement_id": requirement_id, "text": draw(TEXTS)} for requirement_id in ids]


@st.composite
def starts(draw: st.DrawFn) -> Start:
    """Draw what becomes of each slice first and build the files before and after from it."""
    start = Start([], [], [], [], [])
    new = {}
    for slice_id in draw(st.lists(TEXTS, unique=True, max_size=6)):
        fate = draw(st.sampled_from(["done", "done without phase", "started", "leaves", "new"]))
        old_run, new_run, old_what, new_what = (draw(TEXTS) for _ in range(4))
        old_requirements, requirements, remaining = draw(_done_requirements())
        if fate != "done":
            requirements = draw(_requirements())
        given_again = given_slice(slice_id, new_run, requirements, new_what)
        given_phase = phase(slice_id, requirements, new_what)
        if fate == "new":
            new[slice_id] = given_phase
            start.slices.append(given_again)
            continue
        state = "done" if fate.startswith("done") else "started"
        start.recorded.append(entry(slice_id, state, old_run))
        if fate != "done without phase":
            start.phases.append(phase(slice_id, old_requirements, old_what))
        if fate == "leaves":
            continue
        start.slices.append(given_again)
        start.recorded_after.append(entry(slice_id, state, old_run if state == "done" else new_run))
        start.phases_after.append(
            phase(slice_id, remaining, old_what) if fate == "done" else given_phase
        )
    slices = draw(st.permutations(start.slices))
    for started in slices:
        if started["slice_id"] in new:
            start.recorded_after.append(entry(started["slice_id"], "started", started["run_name"]))
            start.phases_after.append(new[started["slice_id"]])
    return start._replace(slices=slices, phases=draw(st.permutations(start.phases)))


@given(start=starts())
@example(
    start=Start(
        recorded=[S1_DONE, S3_STARTED, S4_STARTED],
        phases=[phase("S1", [A, B], "core"), phase("S3", [B], "x"), phase("S4", [C], "y")],
        slices=[
            given_slice("S2", "r1-S2-1", [B2], "print"),
            given_slice("S3", "r1-S3-2", [C, B2], "save"),
            given_slice("S1", "r9", [C, B2], "other"),
        ],
        recorded_after=[S1_DONE, entry("S3", "started", "r1-S3-2"), S2_STARTED],
        phases_after=[
            phase("S1", [B], "core"),
            phase("S3", [C, B2], "save"),
            phase("S2", [B2], "print"),
        ],
    )
)
@example(start=Start([], [], [], [], []))
def test_both_files_follow_the_given_slices(start: Start) -> None:
    before = filled_record() | {"slices": start.recorded}
    with TemporaryDirectory() as folder:
        root = Path(folder)
        write_files(root, before, {"phases": start.phases})

        record_started_slices(root, RUN, start.slices)

        assert read_record(root) == before | {"slices": start.recorded_after}
        assert read_contract(root) == {"phases": start.phases_after}
