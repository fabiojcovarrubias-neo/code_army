"""CS-1 SR-11 to SR-13 and SR-15 to SR-16: the file each red check uses
(`lt_scope.stub_sources`, `lt_scope.gate`) and the red check before a merge
(`lt_kept.merged_errors`), each called directly on a scoped run."""

from __future__ import annotations

from functools import cache
from pathlib import Path

import lt_gate
import lt_init
import lt_kept
import lt_scope
import pytest
from lt_contract import project_rows
from scoped_project import (
    FEES,
    FEES_CODE,
    FRESH,
    LOAD_TIME_CALL,
    NEW_TEST,
    OTHER,
    OTHER_CODE,
    OTHER_STUBS,
    RATES,
    RATES_CODE,
    RECEIPT_CODE,
    RECEIPT_STUBS,
    SPLIT,
    SPLIT_CODE,
    SPLIT_STUB,
    T1,
    TAX,
    TAX_CODE,
    Scoped,
    edited,
    normalized,
    persisted,
    pytest_file,
    recorded_pytest_runs,
    row,
    stub,
    write,
)

FRESH_ROW = row("T2", NEW_TEST, "test_new", [stub(SPLIT, FRESH)])
SPLIT_AND_FRESH_ROW = dict(T1, stubs=[*T1["stubs"], stub(SPLIT, FRESH)])
FRESH_TEST = pytest_file("from billing.split import fresh", "test_new", "fresh(2) == 4")
INVOICE = "class Invoice:\n    total = 3\n"
JOINED = normalized(SPLIT_STUB + INVOICE + FRESH)  # split.py after `fresh` joined it
UNPAID = edited(RECEIPT_CODE, ("    def paid(self):\n        return self.total\n", ""))
OTHER_JOINED = "from functools import cache\n" + edited(
    OTHER_STUBS, ("class Levy:\n", "class Levy:\n    rate = 8\n")) + FRESH
TIP_STUB = "def tip_bill(total, percent):\n    raise NotImplementedError\n"
TIP_STUBBED = edited(TAX_CODE, ("def tip_bill(total, percent):\n    return 0\n", TIP_STUB))
once = cache(lt_gate.lean_baseline)


@pytest.fixture(autouse=True)
def lighter_target_runs(monkeypatch):
    """Target pytest runs load no installed plugin; the real lean baseline runs once per file."""
    monkeypatch.setenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")
    monkeypatch.delenv("PYTEST_ADDOPTS", raising=False)
    for module in (lt_gate, lt_init, lt_kept):
        monkeypatch.setattr(module, "lean_baseline", once)


def chosen_file(scoped: Scoped, rel: str, source: Path) -> str:
    """Which file `source` is: "project", "kept", or a joined file, given as its code."""
    if source.resolve() == (scoped.project / rel).resolve():
        return "project"
    if source.resolve() == (scoped.parent / "kept" / "stubs" / rel).resolve():
        return "kept"
    assert source.resolve().is_relative_to(scoped.folder.resolve())
    return normalized(source.read_text(encoding="utf-8"))


@pytest.mark.parametrize(("start", "test_row", "files", "at_gate", "chosen"), [
    # The project's file is a stub for every stub in it, a kept test's included.
    ("one-test", FRESH_ROW, {SPLIT: SPLIT_STUB + FRESH}, False, {SPLIT: "project"}),
    # The project's file and the kept one both fit: the project's comes first.
    ("one-test", T1, {SPLIT: SPLIT_STUB + INVOICE}, False, {SPLIT: "project"}),
], ids=["done-kept-stub-unbuilt", "done-both-fit"])
def test_each_stub_file_comes_from_the_project_the_kept_files_or_a_join(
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
    if not at_gate:  # what a call without `at_gate` means
        by_default, _ = lt_scope.stub_sources(run, projected)
        assert {rel: p.read_bytes() for rel, p in by_default.items()} == {
            rel: p.read_bytes() for rel, p in sources.items()}


@pytest.mark.parametrize(("start", "test_row", "files", "at_gate", "chosen"), [
    # T1 rewritten with a new stub too: neither the project's file nor the kept one fits the gate.
    ("one-test", SPLIT_AND_FRESH_ROW, {SPLIT: SPLIT_CODE + FRESH}, True, {SPLIT: JOINED}),
    # A kept stub the project lacks goes last in its file or its class.
    ("one-test", FRESH_ROW, {SPLIT: INVOICE + FRESH}, False,
     {SPLIT: normalized(INVOICE + FRESH + SPLIT_STUB)}),
    ("receipt", FRESH_ROW, {SPLIT: UNPAID + FRESH}, False,
     {SPLIT: normalized("from dataclasses import dataclass\n" + edited(
         RECEIPT_STUBS, ("class Invoice:\n", "class Invoice:\n    total = 3\n")) + FRESH)}),
    # Each file of one scope has its own choice, and each joined file its own code.
    ("older-tested", row("T2", NEW_TEST, "test_new", [stub(rel, FRESH) for rel in (
        FEES, SPLIT, TAX)]),
     {FEES: FEES_CODE + FRESH, SPLIT: SPLIT_CODE + FRESH, TAX: TAX_CODE + FRESH}, False,
     {FEES: "project", SPLIT: JOINED, TAX: normalized(edited(TAX_CODE, (
         "return x  # pragma: no cover", "raise NotImplementedError")) + FRESH)}),
    # The kept file holds the older code of the scope's function, which is no stub.
    ("older-tested", row("T2", NEW_TEST, "test_new", [stub(TAX, TIP_STUB)]),
     {TAX: TIP_STUBBED}, False, {TAX: normalized(edited(TIP_STUBBED, (
         "return x  # pragma: no cover", "raise NotImplementedError")))}),
    # Kept stubs of a class, of a function inside a function and of a method whose name the
    # classes before and after its own hold too.
    ("older-tested", row("T2", NEW_TEST, "test_new", [stub(RATES, FRESH)]),
     {RATES: RATES_CODE + FRESH}, False, {RATES: normalized(edited(
         RATES_CODE, ("        return total\n", "        raise NotImplementedError\n"),
         ("        return 1\n", "        raise NotImplementedError\n"),
         ("        return 2\n", "        raise NotImplementedError\n")) + FRESH)}),
    # Two files of one name; a kept stub brings its own decorators, and may be async.
    ("two-files", row("T2", NEW_TEST, "test_new", [stub(SPLIT, FRESH), stub(OTHER, FRESH)]),
     {SPLIT: SPLIT_CODE + FRESH, OTHER: OTHER_CODE + FRESH}, False,
     {SPLIT: JOINED, OTHER: normalized(OTHER_JOINED)}),
], ids=["gate-joined", "joined-lacks-a-function", "joined-lacks-a-method", "three-files",
        "joined-over-kept-older-code", "joined-stub-inside-a-function", "two-files-of-one-name"])
def test_each_joined_file_holds_the_project_code_with_its_stubs_in_place(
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
    if not at_gate:  # what a call without `at_gate` means
        by_default, _ = lt_scope.stub_sources(run, projected)
        assert {rel: p.read_bytes() for rel, p in by_default.items()} == {
            rel: p.read_bytes() for rel, p in sources.items()}


def test_the_gate_takes_the_project_file_beside_built_tested_code(templates, tmp_path):
    """The gate of AC-8's project: a joined file could not load, so only the project's file, a stub
    for the scope's own stub, lets the new test fail at its stub."""
    scoped = templates.scoped("load-time-call", "T2", tmp_path / "p")
    scoped.accept_evaluation([FRESH_ROW])
    write(scoped.project, {SPLIT: LOAD_TIME_CALL + FRESH, NEW_TEST: FRESH_TEST})
    assert lt_scope.gate(scoped.run, [FRESH_ROW], "gate-r1")["errors"] == []


@pytest.mark.parametrize("rel", [SPLIT, TAX, "src/billing/new.py"],
                         ids=["a-kept-file", "a-file-not-kept", "a-file-never-written"])
def test_the_gate_names_the_file_when_no_file_holds_the_scoped_stub(templates, tmp_path, rel):
    scoped = templates.scoped("one-test", "T2", tmp_path / "p")
    rows = [row("T2", NEW_TEST, "test_new", [stub(rel, FRESH)])]
    scoped.accept_evaluation(rows)
    module = rel.removeprefix("src/").removesuffix(".py").replace("/", ".")
    write(scoped.project, {NEW_TEST: pytest_file(f"from {module} import fresh", "test_new",
                                                 "fresh(2) == 4")})
    result = lt_scope.gate(scoped.run, rows, "gate-r1")
    assert type(result) is dict and type(result["errors"]) is list
    assert all(type(e) is str for e in result["errors"])
    assert any(rel in e for e in result["errors"])
    _, at_done = lt_scope.stub_sources(scoped.run, project_rows(rows, scoped.run.evaluation()))
    assert type(at_done) is list and all(type(e) is str for e in at_done)
    assert any(rel in e for e in at_done)


@pytest.mark.parametrize(("start", "files", "test_row", "joined", "not_red"), [
    ("one-test", {SPLIT: SPLIT_CODE + FRESH, NEW_TEST: pytest_file(
        "from billing.split import fresh", "test_new", "callable(fresh)")}, FRESH_ROW,
     SPLIT_STUB + INVOICE + FRESH, ["T2"]),
    ("two-files", {OTHER: OTHER_CODE + FRESH, NEW_TEST: pytest_file(
        "from other.split import fresh", "test_new", "fresh(2) == 4")},
     row("T2", NEW_TEST, "test_new", [stub(OTHER, FRESH)]), OTHER_JOINED, []),
    ("fee-by-split", {SPLIT: SPLIT_CODE + FRESH, NEW_TEST: FRESH_TEST}, FRESH_ROW,
     SPLIT_STUB + INVOICE + FRESH, []),
], ids=["the-new-test-passes", "a-kept-test-with-a-given-and-a-kept-file",
        "a-kept-test-over-built-code-of-the-given-file"])
def test_every_test_of_the_merged_contract_is_red_before_the_merge(
        templates, tmp_path, start, files, test_row, joined, not_red):
    """A new test that passes at its joined file; a kept test with stubs in two files, of which the
    scope gives one; and one that calls built code of the given file, which it does not stub."""
    scoped = templates.scoped(start, "T2", tmp_path / "p")
    scoped.accept_evaluation([test_row])
    write(scoped.project, files)
    rel, run = test_row["stubs"][0]["path"], scoped.run
    rows = [*lt_kept.kept_rows(scoped.parent), test_row]
    write(scoped.folder, {"given/split.py": joined})
    projected = project_rows(rows, run.evaluation())
    errors = lt_kept.merged_errors(scoped.project, scoped.folder, run.state, projected,
                                   {rel: scoped.folder / "given" / "split.py"}, scoped.parent)
    assert type(errors) is list and all(type(e) is str for e in errors)
    assert [r["id"] for r in rows if any(r["id"] in e for e in errors)] == not_red
    assert bool(errors) == bool(not_red)
