"""What is kept of a slice whose work is committed (RK-12, 13, 16, 27, 29)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from hypothesis import example, given
from hypothesis import strategies as st
from record_keeper_files import (
    B2,
    CONTRACT,
    RUN,
    A,
    B,
    C,
    disk,
    entry,
    filled_contract,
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
    record_finished_slice,
    record_started_slices,
)

TEXTS = st.text(max_size=8)
E = {"requirement_id": "FR-4", "text": "Load."}
F = {"requirement_id": "FR-5", "text": "Sort."}
CORE = phase("S1", [A, B, C, E], "core")


@pytest.mark.parametrize(
    ("built", "run_name", "requirements", "what_to_build", "remaining"),
    [
        pytest.param(
            CORE, "r9", [A, B, C, E, F], "other", [A, B, C, E], id="another run and one more"
        ),
        pytest.param(CORE, "r1-S1-1", [A, C, E], "core", [A, C, E], id="one no longer given"),
        pytest.param(
            CORE, "r1-S1-1", [A, E], "core", [A, E], id="two side by side no longer given"
        ),
        pytest.param(CORE, "r1-S1-1", [], "", [], id="none given"),
        pytest.param(CORE, "r1-S1-1", [F], "core", [], id="only a new one given"),
        pytest.param(CORE, "r1-S1-1", [A, B2, C, E], "core", [A, B, C, E], id="a new text"),
        pytest.param(CORE, "r9", [E, C, B2, A], "other", [A, B, C, E], id="another order"),
        pytest.param(
            phase("S1", [], ""), "r9", [A], "other", [], id="nothing was left and no text"
        ),
    ],
)
def test_a_done_slice_keeps_what_was_built(
    tmp_path: Path,
    built: dict,
    run_name: str,
    requirements: list[dict],
    what_to_build: str,
    remaining: list[dict],
) -> None:
    before = filled_record() | {
        "slices": [entry("S1", "done", "r1-S1-1"), entry("S2", "started", "r1-S2-1")]
    }
    earlier = {"requirement_id": "FR-2", "text": "Print on paper."}
    write_files(tmp_path, before, {"phases": [built, phase("S2", [earlier], "print")]})

    record_started_slices(
        tmp_path,
        RUN,
        [
            given_slice("S1", run_name, requirements, what_to_build),
            given_slice("S2", "r1-S2-1", [B2], "print"),
        ],
    )

    # S2 has the same requirement id as S1's second one and takes the text given for it.
    assert read_record(tmp_path) == before
    assert read_contract(tmp_path) == {
        "phases": [built | {"requirements": remaining}, phase("S2", [B2], "print")]
    }


@pytest.mark.parametrize(
    ("contract", "requirements", "what_to_build"),
    [
        pytest.param(None, [A, B], "core", id="no build contract"),
        pytest.param({"phases": []}, [B2, A], "other", id="no phase at all"),
        pytest.param({"phases": []}, [], "", id="no phase at all and an empty one given"),
        pytest.param(
            {"phases": [phase("S2", [B], "print")]}, [A], "core", id="a phase of another slice only"
        ),
    ],
)
def test_a_done_slice_without_a_phase_gets_the_given_one(
    tmp_path: Path, contract: dict | None, requirements: list[dict], what_to_build: str
) -> None:
    before = filled_record() | {
        "slices": [entry("S1", "done", "r1-S1-1"), entry("S2", "started", "r1-S2-1")]
    }
    write_files(tmp_path, before, contract)

    record_started_slices(
        tmp_path,
        RUN,
        [
            given_slice("S1", "r9", requirements, what_to_build),
            given_slice("S2", "r1-S2-1", [B], "print"),
        ],
    )

    assert read_contract(tmp_path) == {
        "phases": [phase("S1", requirements, what_to_build), phase("S2", [B], "print")]
    }
    assert read_record(tmp_path) == before


@given(
    slices=st.lists(
        st.fixed_dictionaries(
            {
                "slice_id": TEXTS,
                "state": st.sampled_from(["started", "done"]),
                "run_name": TEXTS,
            }
        ),
        min_size=1,
        max_size=5,
        unique_by=lambda run: run["slice_id"],
    ),
    place=st.integers(min_value=0, max_value=4),
)
@example(
    slices=[
        entry("S1", "started", "r1-S1-1"),
        entry("S2", "started", "r1-S2-1"),
        entry("S3", "started", "r1-S3-1"),
    ],
    place=1,
)
@example(slices=[entry("S1", "done", "r1-S1-1"), entry("S2", "started", "r1-S2-1")], place=0)
@example(slices=[entry("S1", "done", "r1-S1-1"), entry("S2", "started", "r1-S2-1")], place=1)
def test_only_the_finished_slice_becomes_done(slices: list[dict], place: int) -> None:
    place %= len(slices)
    finished = slices[place]
    before = filled_record() | {"slices": slices}
    expected = [*slices[:place], finished | {"state": "done"}, *slices[place + 1 :]]
    with TemporaryDirectory() as folder:
        root = Path(folder)
        write_files(root, before, filled_contract())
        contract_file = run_folder(root) / CONTRACT
        contract_bytes = contract_file.read_bytes()

        for _ in range(2):  # Finishing it again changes nothing.
            assert record_finished_slice(root, RUN, finished["slice_id"]) is None

            assert read_record(root) == before | {"slices": expected}
            assert contract_file.read_bytes() == contract_bytes


def _no_file(root: Path) -> None:
    """Leave the project without a run folder."""


def _only_a_build_contract(root: Path) -> None:
    write_files(root, None, {"phases": [phase("S9", [A], "core")]})


@pytest.mark.parametrize(
    "prepare",
    [
        pytest.param(write_filled_files, id="other slices are recorded"),
        pytest.param(_no_file, id="no file exists"),
        pytest.param(_only_a_build_contract, id="it has a phase but is not recorded"),
    ],
)
def test_finishing_a_slice_that_is_not_recorded_is_refused(
    tmp_path: Path, prepare: Callable[[Path], object]
) -> None:
    prepare(tmp_path)
    before = disk(tmp_path)

    with pytest.raises(SlicingRecordError):
        record_finished_slice(tmp_path, RUN, "S9")

    assert disk(tmp_path) == before
