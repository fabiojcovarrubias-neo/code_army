"""CS-1 at DONE: a scoped run that adds or replaces stubs in existing files merges with every test
red at the kept stubs, or ends BLOCKED and leaves the finished run as it was
(`lt_scope.merge`, reached directly or through the run's own commands; AC-1 to AC-5, AC-8, AC-10
to AC-12)."""

from __future__ import annotations

from functools import cache
from pathlib import Path

import lt_gate
import lt_init
import lt_kept
import lt_scope
import pytest
from lt_contract import build_contract
from scoped_project import (
    FINISHED,
    FRESH,
    LOAD_TIME_CALL,
    NEW_TEST,
    RECEIPT_CODE,
    RECEIPT_STUBS,
    RECEIPT_TEST,
    SPLIT,
    SPLIT_CODE,
    SPLIT_STUB,
    TAX,
    TAX_CODE,
    commit,
    edited,
    kept_code,
    normalized,
    not_red_at_kept_stubs,
    persisted,
    pytest_file,
    read_json,
    row,
    start_scoped,
    stub,
    write,
)
from tf_loop import GateError

RAISE = "raise NotImplementedError"
INVOICE = "class Invoice:\n    total = 3\n"
READ_INVOICE = f"def read_invoice(item: Invoice):\n    {RAISE}\n"
DOUBLE = f"    def double(self):\n        {RAISE}\n"
OWED = f"def owed(item: Invoice):\n    {RAISE}\n"
TAX_WITH_OWED = "from billing.split import Invoice\n" + TAX_CODE + OWED
OWED_TEST = pytest_file("from billing.split import Invoice\nfrom billing.tax import owed",
                        "test_new", "owed(Invoice()) == 3")
FRESH_IN_SPLIT_TEST = pytest_file("from billing.split import fresh", "test_new", "fresh(2) == 4")
# Loads beside the built split_bill, as at the gate, but not at its stub, as in the joined file.
LOADED_BY_SPLIT_BILL_TEST = pytest_file(
    "from billing.split import fresh, split_bill\n\nHALVES = split_bill(4, 2)", "test_new",
    "fresh(2) == 4")
DECIMAL = "from decimal import Decimal\n"
TIP = "def tip_bill(total, percent):\n    return 0\n"
TIP_STUB = f"def tip_bill(total, percent):\n    {RAISE}\n"
NEW_TIP = f"def tip_bill(total, percent, cap=9):\n    {RAISE}\n"
READ_RECEIPT_TOTAL = f"def read_invoice(item: Receipt):\n    {RAISE}\n"
DATACLASS = "from dataclasses import dataclass\n"
INVOICE_BUILT = ("class Invoice:\n", INVOICE)  # a class no test stubs keeps its built field
once = cache(lt_gate.lean_baseline)


@pytest.fixture(autouse=True)
def lighter_target_runs(monkeypatch):
    """Target pytest runs load no installed plugin; the real lean baseline runs once per file."""
    monkeypatch.setenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")
    monkeypatch.delenv("PYTEST_ADDOPTS", raising=False)
    for module in (lt_gate, lt_init, lt_kept):
        monkeypatch.setattr(module, "lean_baseline", once)


def new_row(*stubs: dict) -> dict:
    return row("T2", NEW_TEST, "test_new", list(stubs))


def contract_ids(folder: Path) -> list[str]:
    return [t["id"] for t in read_json(folder / "test_contract.json")["tests"]]


def phase(folder: Path) -> str:
    return read_json(folder / "state.json")["phase"]


def in_file(rel: str, code: str, owner: str = "") -> dict[str, dict]:
    return {rel: stub(rel, code, owner)}


@pytest.mark.parametrize(("start", "files", "stubs", "test", "joined"), [
    ("one-test", {SPLIT: DECIMAL + SPLIT_CODE + FRESH}, in_file(SPLIT, FRESH), FRESH_IN_SPLIT_TEST,
     {SPLIT: DECIMAL + SPLIT_STUB + INVOICE + FRESH}),
    ("one-test", {TAX: TAX_WITH_OWED}, in_file(TAX, OWED), OWED_TEST, {}),
], ids=["file-slice-1-built", "import-from-a-tested-file"])
def test_a_stub_put_in_an_existing_file_merges(
        templates, tmp_path, start, files, stubs, test, joined):
    """AC-1 in split.py, and AC-10 without the package's import: from the evaluation to DONE.
    A file not in `joined` is kept as the project holds it."""
    scoped = templates.scoped(start, "T2", tmp_path / "p")
    write(scoped.project, files | {NEW_TEST: test})
    scoped.finish([new_row(*stubs.values())])
    assert phase(scoped.folder) == "DONE"
    assert contract_ids(scoped.parent) == [r["id"] for r in FINISHED[start].rows] + ["T2"]
    for rel, text in files.items():
        kept = kept_code(scoped.parent, rel)
        assert kept_code(scoped.folder, rel) == kept
        if rel in joined:
            assert normalized(kept) == normalized(joined[rel])
        else:
            assert kept == text
    assert not_red_at_kept_stubs(scoped.parent) == []
    assert {rel: (scoped.project / rel).read_text(encoding="utf-8") for rel in files} == files


@pytest.mark.parametrize(("start", "files", "stubs", "test", "joined"), [
    ("one-test", {TAX: TAX_CODE + FRESH, SPLIT: SPLIT_CODE + FRESH},
     in_file(TAX, FRESH) | in_file(SPLIT, FRESH),
     pytest_file("from billing import split, tax", "test_new", "split.fresh(tax.fresh(2)) == 4"),
     {SPLIT: SPLIT_STUB + INVOICE + FRESH}),
    ("one-test", {SPLIT: SPLIT_CODE + READ_INVOICE}, in_file(SPLIT, READ_INVOICE),
     pytest_file("from billing.split import Invoice, read_invoice", "test_new",
                 "read_invoice(Invoice()) == 3"),
     {SPLIT: SPLIT_STUB + INVOICE + READ_INVOICE}),
], ids=["two-files", "function-over-a-built-class"])
def test_stubs_in_two_files_or_over_a_built_class_merge(
        templates, tmp_path, start, files, stubs, test, joined):
    """AC-1 in both files at once, and AC-2: from the evaluation to DONE.
    A file not in `joined` is kept as the project holds it."""
    scoped = templates.scoped(start, "T2", tmp_path / "p")
    write(scoped.project, files | {NEW_TEST: test})
    scoped.finish([new_row(*stubs.values())])
    assert phase(scoped.folder) == "DONE"
    assert contract_ids(scoped.parent) == [r["id"] for r in FINISHED[start].rows] + ["T2"]
    for rel, text in files.items():
        kept = kept_code(scoped.parent, rel)
        assert kept_code(scoped.folder, rel) == kept
        if rel in joined:
            assert normalized(kept) == normalized(joined[rel])
        else:
            assert kept == text
    assert not_red_at_kept_stubs(scoped.parent) == []
    assert {rel: (scoped.project / rel).read_text(encoding="utf-8") for rel in files} == files


@pytest.mark.parametrize(("start", "files", "stubs", "test", "joined"), [
    ("one-test", {SPLIT: SPLIT_CODE + DOUBLE}, in_file(SPLIT, DOUBLE, "Invoice"),
     pytest_file("from billing.split import Invoice", "test_new", "Invoice().double() == 6"),
     {SPLIT: SPLIT_STUB + INVOICE + DOUBLE}),
    ("one-test", {TAX: edited(TAX_CODE, ("return RATE", RAISE))},
     in_file(TAX, "def rate(self): ...", "Tax"),
     pytest_file("from billing.tax import Tax", "test_new", "Tax().rate() == 9"), {}),
], ids=["method-of-a-built-class", "an-older-method-replaced"])
def test_a_method_stub_in_an_existing_class_merges(
        templates, tmp_path, start, files, stubs, test, joined):
    """AC-3, and AC-5 for `Tax.rate`: from the evaluation to DONE.
    A file not in `joined` is kept as the project holds it."""
    scoped = templates.scoped(start, "T2", tmp_path / "p")
    write(scoped.project, files | {NEW_TEST: test})
    scoped.finish([new_row(*stubs.values())])
    assert phase(scoped.folder) == "DONE"
    assert contract_ids(scoped.parent) == [r["id"] for r in FINISHED[start].rows] + ["T2"]
    for rel, text in files.items():
        kept = kept_code(scoped.parent, rel)
        assert kept_code(scoped.folder, rel) == kept
        if rel in joined:
            assert normalized(kept) == normalized(joined[rel])
        else:
            assert kept == text
    assert not_red_at_kept_stubs(scoped.parent) == []
    assert {rel: (scoped.project / rel).read_text(encoding="utf-8") for rel in files} == files


@pytest.mark.parametrize(("start", "files", "stubs", "test", "joined"), [
    ("one-test", {TAX: edited(TAX_CODE, (TIP, TIP_STUB))}, in_file(TAX, TIP_STUB),
     pytest_file("from billing.tax import tip_bill", "test_new", "tip_bill(50, 10) == 5"), {}),
    ("one-test", {TAX: edited(TAX_CODE, (TIP, NEW_TIP))},
     in_file(TAX, NEW_TIP),
     pytest_file("from billing.tax import tip_bill", "test_new", "tip_bill(500, 10) == 9"), {}),
], ids=["an-older-function-replaced", "an-older-function-replaced-with-a-new-signature"])
def test_a_stub_in_place_of_an_older_function_merges(
        templates, tmp_path, start, files, stubs, test, joined):
    """AC-5 for `tip_bill`, also with a new signature: from the evaluation to DONE.
    A file not in `joined` is kept as the project holds it."""
    scoped = templates.scoped(start, "T2", tmp_path / "p")
    write(scoped.project, files | {NEW_TEST: test})
    scoped.finish([new_row(*stubs.values())])
    assert phase(scoped.folder) == "DONE"
    assert contract_ids(scoped.parent) == [r["id"] for r in FINISHED[start].rows] + ["T2"]
    for rel, text in files.items():
        kept = kept_code(scoped.parent, rel)
        assert kept_code(scoped.folder, rel) == kept
        if rel in joined:
            assert normalized(kept) == normalized(joined[rel])
        else:
            assert kept == text
    assert not_red_at_kept_stubs(scoped.parent) == []
    assert {rel: (scoped.project / rel).read_text(encoding="utf-8") for rel in files} == files


@pytest.mark.parametrize(("start", "files", "stubs", "test", "joined"), [
    ("receipt", {SPLIT: RECEIPT_CODE + READ_RECEIPT_TOTAL}, in_file(SPLIT, READ_RECEIPT_TOTAL),
     pytest_file("from billing import split", "test_new",
                 "split.read_invoice(split.Receipt(5)) == 5"),
     {SPLIT: DATACLASS + edited(RECEIPT_STUBS, INVOICE_BUILT) + READ_RECEIPT_TOTAL}),
    ("receipt", {SPLIT: edited(RECEIPT_CODE, ("    total: int\n", "    total: int\n" + DOUBLE))},
     in_file(SPLIT, DOUBLE, "Receipt"),
     pytest_file("from billing import split", "test_new", "split.Receipt(5).double() == 10"),
     {SPLIT: DATACLASS + edited(RECEIPT_STUBS, ("class Invoice:\n", DOUBLE + INVOICE))}),
], ids=["function-beside-a-tested-dataclass", "method-of-a-tested-dataclass"])
def test_a_stub_beside_or_in_a_tested_dataclass_merges(
        templates, tmp_path, start, files, stubs, test, joined):
    """AC-12, both cases: from the evaluation to DONE.
    A file not in `joined` is kept as the project holds it."""
    scoped = templates.scoped(start, "T2", tmp_path / "p")
    write(scoped.project, files | {NEW_TEST: test})
    scoped.finish([new_row(*stubs.values())])
    assert phase(scoped.folder) == "DONE"
    assert contract_ids(scoped.parent) == [r["id"] for r in FINISHED[start].rows] + ["T2"]
    for rel, text in files.items():
        kept = kept_code(scoped.parent, rel)
        assert kept_code(scoped.folder, rel) == kept
        if rel in joined:
            assert normalized(kept) == normalized(joined[rel])
        else:
            assert kept == text
    assert not_red_at_kept_stubs(scoped.parent) == []
    assert {rel: (scoped.project / rel).read_text(encoding="utf-8") for rel in files} == files


RECEIPT = "class Receipt:\n    total = 5\n"
PAY = f"    def pay(self, slip: Receipt):\n        {RAISE}\n"


def test_a_further_slice_adds_a_stub_over_built_untested_code(templates, tmp_path):
    """AC-4 after AC-3: slice 2 is built with an untested class, which slice 3's method uses."""
    scoped = templates.scoped("one-test", "T2", tmp_path / "p")
    write(scoped.project, {SPLIT: SPLIT_CODE + DOUBLE, NEW_TEST: pytest_file(
        "from billing.split import Invoice", "test_new", "Invoice().double() == 6")})
    scoped.finish([new_row(stub(SPLIT, DOUBLE, "Invoice"))])
    built = edited(SPLIT_CODE, ("class Invoice", RECEIPT + "class Invoice")) + edited(
        DOUBLE, (RAISE, "return self.total * 2"))
    write(scoped.project, {SPLIT: built})
    commit(scoped.project)
    later = start_scoped(scoped.project, "T3", "s2")
    write(scoped.project, {SPLIT: built + PAY, "tests/test_third.py": pytest_file(
        "from billing.split import Invoice, Receipt", "test_third",
        "Invoice().pay(Receipt()) == 2")})
    later.finish([row("T3", "tests/test_third.py", "test_third", [stub(SPLIT, PAY, "Invoice")])])
    assert phase(later.folder) == "DONE" and contract_ids(later.parent) == ["T1", "T2", "T3"]
    assert normalized(kept_code(later.parent, SPLIT)) == normalized(
        SPLIT_STUB + RECEIPT + INVOICE + DOUBLE + PAY)
    assert not_red_at_kept_stubs(later.parent) == []


def test_a_test_rewritten_alone_keeps_the_kept_stub_file(templates, tmp_path):
    """AC-11: `Receipt` stays built, as a dataclass, while its test is rewritten; the merge itself,
    on an accepted write round."""
    scoped = templates.scoped("receipt", "T4", tmp_path / "p")
    rows = [row("T4", RECEIPT_TEST, "test_receipt", [stub(SPLIT, "class Receipt: ...")],
                then="the total is 7")]
    scoped.accept_evaluation(rows)
    write(scoped.project, {RECEIPT_TEST: pytest_file(
        "from billing.split import Receipt", "test_receipt", "Receipt(7).total == 7")})
    run = scoped.run
    merged = lt_scope.merge(run, rows, build_contract(run.state, run.evaluation(), rows))
    assert type(merged) is str
    assert Path(merged).resolve() == (scoped.parent / "test_contract.json").resolve()
    assert contract_ids(scoped.parent) == ["T1", "T4", "T5"]
    rewritten = read_json(scoped.parent / "test_contract.json")["tests"][1]
    assert rewritten["then"] == ["the total is 7"]
    assert kept_code(scoped.parent, SPLIT) == RECEIPT_STUBS
    assert kept_code(scoped.folder, SPLIT) == RECEIPT_STUBS
    assert not_red_at_kept_stubs(scoped.parent) == []


@pytest.mark.parametrize(("start", "files", "added", "named"), [
    ("load-time-call", {SPLIT: LOAD_TIME_CALL + FRESH, NEW_TEST: FRESH_IN_SPLIT_TEST},
     stub(SPLIT, FRESH), "T1"),
    ("package-import", {TAX: TAX_WITH_OWED, NEW_TEST: OWED_TEST}, stub(TAX, OWED), "T1"),
    ("one-test", {SPLIT: SPLIT_CODE + FRESH, NEW_TEST: LOADED_BY_SPLIT_BILL_TEST},
     stub(SPLIT, FRESH), "T2"),
    ("one-test", {TAX: edited(TAX_CODE, ("return x  #", "return 1  #")) + FRESH,
                  NEW_TEST: pytest_file("from billing.tax import fresh", "test_new",
                                        "fresh(2) == 4")},
     stub(TAX, FRESH), f"{TAX}: changed outside the scope"),
    ("one-test", {NEW_TEST: FRESH_IN_SPLIT_TEST}, stub(SPLIT, FRESH), SPLIT),
], ids=["a-load-time-call", "an-import-across-files", "the-new-test-cannot-load",
        "an-outside-change", "a-missing-stub"])
def test_a_blocked_merge_names_its_cause_and_leaves_the_finished_run(templates, tmp_path, start,
                                                                     files, added, named):
    """AC-8, AC-10, a new test that cannot load at the joined file, and the two blocks that
    come before the red check."""
    scoped = templates.scoped(start, "T2", tmp_path / "p")
    rows = [new_row(added)]
    scoped.accept_evaluation(rows)
    write(scoped.project, files)
    run, before = scoped.run, persisted(scoped.parent)
    contract = build_contract(run.state, run.evaluation(), rows)
    with pytest.raises(GateError) as stopped:
        lt_scope.merge(run, rows, contract)
    state = read_json(scoped.folder / "state.json")
    assert state["phase"] == "BLOCKED"
    assert named in state["blocked"] and named in str(stopped.value)
    assert persisted(scoped.parent) == before
