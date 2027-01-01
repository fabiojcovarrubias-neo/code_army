"""CS-1 SR-11 and SR-12: the file the gate's red check uses when it is the project's or the kept one
(`lt_scope.stub_sources` with `at_gate`), called directly on a scoped run.

The gate's cases beside those of `test_stub_choice`, whose helper and fixture they share."""

from __future__ import annotations

from pathlib import Path

import lt_kept
import lt_scope
import pytest
from lt_contract import project_rows
from scoped_project import (
    NEW_TEST,
    OTHER,
    OTHER_CODE,
    RECEIPT_CODE,
    SPLIT,
    SPLIT_CODE,
    T1,
    edited,
    persisted,
    recorded_pytest_runs,
    row,
    stub,
    write,
)
from test_stub_choice import (
    chosen_file,
    lighter_target_runs,  # noqa: F401 - autouse: lightens the target runs of this file too
)

SPLIT_REAL = "    return [total // people] * people\n"
HALF_STUBBED = edited(RECEIPT_CODE, (SPLIT_REAL, "    raise NotImplementedError\n"))
DOUBLE = "    def double(self):\n        raise NotImplementedError\n"
SETTLE = "async def settle(total):\n    raise NotImplementedError\n"


@pytest.mark.parametrize(("start", "test_row", "files", "at_gate", "chosen"), [
    # A stub for the scope's stub only, which a kept test stubs too: not enough at the gate.
    ("receipt", T1, {SPLIT: HALF_STUBBED}, True, {SPLIT: "kept"}),
    # A kept test stubs the class of the scope's stub, not the stub itself: enough at the gate.
    ("receipt", row("T2", NEW_TEST, "test_new", [stub(SPLIT, DOUBLE, "Receipt")]),
     {SPLIT: edited(RECEIPT_CODE, ("    total: int\n", "    total: int\n" + DOUBLE))}, True,
     {SPLIT: "project"}),
    # A kept test stubs `settle` too, but the one of the other file: each file is decided alone.
    ("two-files", row("T4", "tests/test_settle.py", "test_settle",
                      [stub(OTHER, SETTLE), stub(SPLIT, SETTLE)]),
     {OTHER: OTHER_CODE, SPLIT: SPLIT_CODE + SETTLE}, True, {OTHER: "kept", SPLIT: "project"}),
], ids=["gate-kept-stub-in-scope", "gate-kept-class-of-the-scoped-method", "gate-each-file-alone"])
def test_each_stub_file_at_the_gate_is_the_project_s_or_the_kept_one(
        templates, tmp_path, start, test_row, files, at_gate, chosen):
    scoped = templates.scoped(start, test_row["id"], tmp_path / "p")
    scoped.accept_evaluation([test_row])
    write(scoped.project, files)
    run = scoped.run
    projected = project_rows([test_row], run.evaluation())
    finished, tree = persisted(scoped.parent), lt_kept.tree_digests(scoped.project)
    with recorded_pytest_runs() as pytest_runs:
        result = lt_scope.stub_sources(run, projected, at_gate=at_gate)
    assert type(result) is tuple and len(result) == 2
    sources, errors = result
    assert type(errors) is list and errors == []
    assert type(sources) is dict and all(isinstance(p, Path) for p in sources.values())
    assert pytest_runs == []
    assert {rel: chosen_file(scoped, rel, p) for rel, p in sources.items()} == chosen
    assert persisted(scoped.parent) == finished
    assert lt_kept.tree_digests(scoped.project) == tree
