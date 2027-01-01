"""CS-1 SR-1 to SR-10: which change of an existing production file a scoped run may make
(`lt_scope.outside_changes`; AC-6, AC-7 and the accepted forms beside them).

Every case returns the exact list: one error for the changed file, or none. `changed` gives the
whole text of each file the scoped run left, None for one it deleted; `stubs` are the stubs its
one row names."""

from __future__ import annotations

from functools import cache
from pathlib import Path

import lt_gate
import lt_init
import lt_kept
import lt_scope
import pytest
from scoped_project import (
    DECORATED_SLICE,
    FEES,
    FEES_CODE,
    FRESH,
    HALF_BILL,
    HELPER_CHANGED,
    LATE,
    LATE_CODE,
    NEW_TEST,
    PACKAGE,
    RATES,
    RATES_CODE,
    SHARED_HELPER,
    SPLIT,
    SPLIT_CODE,
    SPLIT_STUB,
    TAX,
    TAX_CODE,
    UNTESTED_SLICE,
    Templates,
    edited,
    recorded_pytest_runs,
    row,
    stub,
    write,
)

RAISE = "raise NotImplementedError"
FRESH_IN_TAX = stub(TAX, FRESH)
TIP = "def tip_bill(total, percent):\n    return 0\n"
SHARE = "    @staticmethod\n    @cache\n    def share(total):\n        return total\n"
PRAGMA = "  # pragma: no cover"
FRESH_CLASS = f"class Fresh:\n    def late(self):\n        {RAISE}\n"
STUB_HELPER = "def shares(total):\n    raise NotImplementedError\n"
TIP_STUB = f"def tip_bill(total, percent):\n    {RAISE}\n"
NEW_TIP = f'def tip_bill(total, percent, cap=9):\n    """The tip."""\n    {RAISE}\n'
TIP_BUILT = "def tip_bill(total, percent):\n    return 5\n"
TAX_CLASS = "class Tax:\n    def rate(self):\n        return RATE\n"
OTHER_STUB = f"def other(x):\n    {RAISE}\n"
ASYNC_FRESH = f"async def fresh(x):\n    {RAISE}\n"
DOUBLE = f"    def double(self):\n        {RAISE}\n"
DOUBLE_IN_SLIP = stub(FEES, DOUBLE, "Slip")
once = cache(lt_gate.lean_baseline)


@pytest.fixture(autouse=True)
def lighter_target_runs(monkeypatch):
    """Target pytest runs load no installed plugin; the real lean baseline runs once per file."""
    monkeypatch.setenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")
    monkeypatch.delenv("PYTEST_ADDOPTS", raising=False)
    for module in (lt_gate, lt_init, lt_kept):
        monkeypatch.setattr(module, "lean_baseline", once)


def outside(templates: Templates, target: Path, changed: dict[str, str | None],
            stubs: list[dict], start: str = "one-test", test_file: str = NEW_TEST,
            entry: str = "T2") -> tuple[list[str], list[str]]:
    """What `outside_changes` returns after the scoped run over `entry` left `changed`, and the
    pytest runs it started. The entry's test is `test_new`: a rewritten one moves to `test_file`."""
    scoped = templates.scoped(start, entry, target / "p")
    rows = [row(entry, test_file, "test_new", stubs)]
    scoped.accept_evaluation(rows)
    write(scoped.project, {test_file: "def test_new():\n    assert True\n",
                           **{rel: text for rel, text in changed.items() if text is not None}})
    for rel in (rel for rel, text in changed.items() if text is None):
        (scoped.project / rel).unlink()
    with recorded_pytest_runs() as pytest_runs:
        errors = lt_scope.outside_changes(scoped.run, rows)
    return errors, pytest_runs


def blocked(*files: str) -> tuple[list[str], list[str]]:
    return [f"{rel}: changed outside the scope" for rel in files], []


def in_tax(code: str, *changes: tuple[str, str]) -> dict[str, str]:
    """The older tax.py with `changes`, and `code` after it."""
    return {TAX: edited(TAX_CODE, *changes) + code}


def in_slip(code: str, *changes: tuple[str, str]) -> dict[str, str]:
    """The older fees.py with `changes`, and `code` last in its class Slip."""
    end = "# end of fees\n"
    return {FEES: edited(FEES_CODE, (end, code + end), *changes)}


def with_line(line: str) -> dict[str, str]:
    """The older tax.py with `line` above it and the stub `fresh` after it."""
    return in_tax(FRESH, ("RATE = 8\n", f"{line}\nRATE = 8\n"))


def replaced_tip(code: str) -> dict:
    """The arguments of a case whose stub `code` stands in place of tip_bill."""
    return {"changed": in_tax("", (TIP, code)), "stubs": [stub(TAX, code)]}


def replaced_share(decorators: str) -> dict:
    code = f"{decorators}    def share(total):\n        {RAISE}\n"
    return {"changed": {RATES: edited(RATES_CODE, (SHARE, code))},
            "stubs": [stub(RATES, "def share(total): ...", "Levy")]}


def replaced_due(signature: str) -> dict:
    old = 'def due(total, at=Decimal("1")):\n    return round(total * at)\n'
    code = f"def due({signature}):\n    {RAISE}\n"
    return {"changed": {RATES: edited(RATES_CODE, (old, code))}, "stubs": [stub(RATES, code)]}


def replaced_settle(signature: str) -> dict:
    old = "async def settle(total: range(9)):\n    return total\n"
    code = f"async def settle({signature}):\n    {RAISE}\n"
    return {"changed": {FEES: edited(FEES_CODE, (old, code))}, "stubs": [stub(FEES, code)]}


def replaced_dues(comment: str, signature: str = "") -> tuple[dict[str, str], list[dict]]:
    """A stub in place of rates.py's dues, with `comment` where the older one stands above it."""
    old = ("# one for each levy\ndef dues():\n    def inner():\n        return 1\n"
           "    return inner()\n")
    code = f"def dues({signature}):\n    {RAISE}\n"
    return {RATES: edited(RATES_CODE, (old, comment + code))}, [stub(RATES, code)]


ROUND = f"def round(x):\n    {RAISE}\n"
DUE_REPLACED = replaced_due('total, at=Decimal("1")')


@pytest.mark.parametrize(("changed", "stubs", "expected"), [
    pytest.param(in_tax(FRESH_CLASS), [stub(TAX, FRESH_CLASS)], blocked(), id="a-class-stub"),
    pytest.param(in_tax(ASYNC_FRESH), [stub(TAX, ASYNC_FRESH)], blocked(), id="an-async-stub"),
    # split.py, which slice 1 created, ends with its class Invoice, which holds code.
    pytest.param({SPLIT: "from decimal import Decimal\n" + SPLIT_CODE + DOUBLE + FRESH},
                 [stub(SPLIT, DOUBLE, "Invoice"), stub(SPLIT, FRESH)], blocked(),
                 id="a-method-of-a-class-with-code-and-a-function-below-an-import"),
    pytest.param(with_line("from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n"
                           "    from decimal import Decimal"),
                 [FRESH_IN_TAX], blocked(), id="an-import-for-type-checking"),
    pytest.param({RATES: edited(RATES_CODE, ("import Decimal", "import Decimal, ROUND_UP"))
                  + FRESH}, [stub(RATES, FRESH)], blocked(), id="an-import-gains-a-name"),
    pytest.param({RATES: edited(RATES_CODE, ("import xml.dom\n", "")) + FRESH},
                 [stub(RATES, FRESH)], blocked(RATES), id="an-older-import-goes"),
    pytest.param(in_tax(FRESH, ("RATE = 8\n", "RATE = 8\nimport os; RATE = 9\n")), [FRESH_IN_TAX],
                 blocked(TAX), id="an-assignment-added"),
    pytest.param(in_tax(FRESH + "LIMIT = 5\n"), [FRESH_IN_TAX], blocked(TAX),
                 id="a-constant-added"),
    pytest.param(in_tax(FRESH + '__all__ = ["fresh"]\n'), [FRESH_IN_TAX], blocked(TAX),
                 id="an-export-list-added"),
    pytest.param({TAX: '"""Taxes."""\n' + TAX_CODE + FRESH}, [FRESH_IN_TAX], blocked(TAX),
                 id="a-docstring-added"),
    pytest.param(in_tax(FRESH, ("return x  #", "return 1  #")), [FRESH_IN_TAX], blocked(TAX),
                 id="an-older-body-changed"),
    pytest.param(in_tax(FRESH, ("a\n\nb", "a\nb")), [FRESH_IN_TAX], blocked(TAX),
                 id="a-blank-line-of-a-string-goes"),
    pytest.param(in_tax(FRESH + OTHER_STUB), [FRESH_IN_TAX], blocked(TAX),
                 id="a-stub-no-row-names"),
    # The row names `other` for rates.py and `fresh` for tax.py alone.
    pytest.param(in_tax(FRESH) | {RATES: RATES_CODE + FRESH + OTHER_STUB},
                 [FRESH_IN_TAX, stub(RATES, OTHER_STUB)], blocked(RATES),
                 id="a-stub-named-for-another-file"),
    pytest.param(in_tax(f"    def fresh(self):\n        {RAISE}\n" + FRESH), [FRESH_IN_TAX],
                 blocked(TAX), id="a-scoped-name-in-another-place"),
    # Slip has the form of a stub class itself.
    pytest.param(in_slip(DOUBLE), [DOUBLE_IN_SLIP], blocked(),
                 id="a-method-stub-in-a-class-of-stub-form"),
    pytest.param(in_slip(DOUBLE + f"    def other(self):\n        {RAISE}\n"), [DOUBLE_IN_SLIP],
                 blocked(FEES), id="a-method-no-row-names-beside-a-scoped-one"),
    pytest.param(in_slip("    bonus: int\n" + DOUBLE), [DOUBLE_IN_SLIP], blocked(FEES),
                 id="a-field-beside-a-scoped-method"),
    pytest.param({TAX: edited(TAX_CODE, (TIP, "")) + TIP_STUB}, [stub(TAX, TIP_STUB)],
                 blocked(TAX), id="a-replacing-stub-in-another-place"),
    pytest.param(in_tax(FRESH, ("RATE = 8\n", ""), ('b"""\n', 'b"""\nRATE = 8\n')), [FRESH_IN_TAX],
                 blocked(TAX), id="an-older-statement-moved"),
    pytest.param(in_tax(FRESH, (f"def helper(x):\n    return x{PRAGMA}\n", "")), [FRESH_IN_TAX],
                 blocked(TAX), id="an-older-function-deleted"),
])
def test_only_scoped_stubs_and_imports_may_join_an_older_file(templates, tmp_path, changed, stubs,
                                                              expected):
    assert outside(templates, tmp_path, changed, stubs) == expected


def fresh_in(helper: str) -> tuple[dict[str, str], list[dict]]:
    """`fresh` added to tax.py and to the shared helper too."""
    return in_tax(FRESH) | {helper: SHARED_HELPER + FRESH}, [FRESH_IN_TAX, stub(helper, FRESH)]


@pytest.mark.parametrize(("changed", "stubs", "expected"), [
    pytest.param(in_tax(FRESH) | {RATES: "import json\n" + RATES_CODE}, [FRESH_IN_TAX],
                 blocked(RATES), id="an-import-in-a-file-without-a-scoped-stub"),
    # The row names split_bill, which split.py holds built.
    pytest.param({SPLIT: "import os\n" + SPLIT_CODE}, [stub(SPLIT, SPLIT_STUB)], blocked(SPLIT),
                 id="an-import-in-a-file-whose-named-stub-is-built"),
    pytest.param(in_tax(FRESH) | {RATES: None}, [FRESH_IN_TAX], blocked(RATES),
                 id="an-older-file-deleted"),
    pytest.param(in_tax(FRESH) | {"notes.txt": "newer notes\n"}, [FRESH_IN_TAX],
                 blocked("notes.txt"), id="a-file-that-is-not-python"),
    pytest.param(in_tax(FRESH) | {"tests/expect.py": STUB_HELPER},
                 [FRESH_IN_TAX, stub("tests/expect.py", STUB_HELPER)], blocked("tests/expect.py"),
                 id="a-stub-in-a-tests-folder"),
    pytest.param(in_tax(FRESH) | {"tests/support/expect.py": STUB_HELPER},
                 [FRESH_IN_TAX, stub("tests/support/expect.py", STUB_HELPER)],
                 blocked("tests/support/expect.py"), id="a-stub-below-a-tests-folder"),
    pytest.param({"src/billing/tests/expect.py": STUB_HELPER},
                 [stub("src/billing/tests/expect.py", STUB_HELPER)],
                 blocked("src/billing/tests/expect.py"), id="a-stub-in-a-deeper-tests-folder"),
    pytest.param({"src/contests/expect.py": STUB_HELPER},
                 [stub("src/contests/expect.py", STUB_HELPER)], blocked(),
                 id="a-folder-name-that-only-contains-tests"),
    # `more/` holds the scoped run's test file, `checks/` one of the finished run's and
    # `checks/older/` none, so a file there is production code.
    pytest.param(*fresh_in("more/expect.py"), blocked("more/expect.py"),
                 id="a-stub-beside-the-scoped-run-s-test-file"),
    pytest.param(*fresh_in("checks/expect.py"), blocked("checks/expect.py"),
                 id="a-stub-beside-a-test-file-of-the-finished-run"),
    pytest.param(*fresh_in("checks/older/expect.py"), blocked(),
                 id="a-stub-below-a-test-files-folder"),
])
def test_only_a_production_file_that_holds_a_scoped_stub_may_change(templates, tmp_path, changed,
                                                                    stubs, expected):
    assert outside(templates, tmp_path, changed, stubs, "older-tested",
                   "more/test_new.py") == expected


@pytest.mark.parametrize(("changed", "stubs", "expected"), [
    pytest.param(with_line("from decimal import Decimal as Tax"),
                 [FRESH_IN_TAX], blocked(TAX), id="import-binds-an-older-name"),
    pytest.param(in_tax(f"def RATE(x):\n    {RAISE}\n"), [stub(TAX, "def RATE(x): ...")],
                 blocked(TAX), id="stub-binds-an-older-name"),
    # `due` alone uses `round`: the replaced function is read as it was.
    pytest.param({RATES: DUE_REPLACED["changed"][RATES] + ROUND},
                 [*DUE_REPLACED["stubs"], stub(RATES, ROUND)], blocked(RATES),
                 id="a-name-only-a-replaced-function-used"),
    pytest.param({RATES: RATES_CODE + f"def sep(x):\n    {RAISE}\n"},
                 [stub(RATES, "def sep(x): ...")], blocked(RATES),
                 id="a-name-read-as-an-attribute"),
    pytest.param({RATES: edited(RATES_CODE, (
                     "return os.sep\n",
                     f"return os.sep\n    def share(self):\n        {RAISE}\n"))},
                 [stub(RATES, "def share(self): ...", "Duty")], blocked(RATES),
                 id="a-method-name-of-another-class"),
    pytest.param(with_line("from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n"
                           "    from decimal import Decimal as Tax"),
                 [FRESH_IN_TAX], blocked(TAX), id="type-checking-import-binds-an-older-name"),
    pytest.param(with_line("from __future__ import annotations"),
                 [FRESH_IN_TAX], blocked(TAX), id="a-future-import"),
    pytest.param(in_tax(f"    def __len__(self):\n        {RAISE}\n"),
                 [stub(TAX, "def __len__(self): ...", "Tax")], blocked(TAX), id="a-special-method"),
    pytest.param(in_tax(f"    def _Tax__due(self):\n        {RAISE}\n"),
                 [stub(TAX, "def _Tax__due(self): ...", "Tax")], blocked(TAX),
                 id="a-private-method"),
    pytest.param(with_line("from decimal import *"), [FRESH_IN_TAX],
                 blocked(TAX), id="a-star-import"),
    pytest.param(with_line("from billing.tax import helper as older"),
                 [FRESH_IN_TAX], blocked(TAX), id="its-own-module"),
    pytest.param({PACKAGE: 'from billing import LOCALE as older\nLOCALE = "en"\n' + FRESH},
                 [stub(PACKAGE, FRESH)], blocked(PACKAGE), id="a-package-s-own-module"),
    pytest.param(with_line("from . import split"), [FRESH_IN_TAX],
                 blocked(TAX), id="from-dot-import"),
    pytest.param(with_line("from helper.table import lines"),
                 [FRESH_IN_TAX], blocked(TAX), id="a-module-path-part-is-an-older-name"),
    pytest.param({RATES: "import xml.sax\n" + RATES_CODE + FRESH}, [stub(RATES, FRESH)], blocked(),
                 id="a-module-path-part-bound-to-the-same-module"),
])
def test_an_added_name_is_new_to_the_older_file(templates, tmp_path, changed, stubs, expected):
    assert outside(templates, tmp_path, changed, stubs) == expected


@pytest.mark.parametrize(("code", "expected"), [
    pytest.param(f"def fresh(x=print(1)):\n    {RAISE}\n", blocked(TAX), id="call-in-a-default"),
    pytest.param(f"def fresh(x: print(1)):\n    {RAISE}\n", blocked(TAX),
                 id="call-in-an-annotation"),
    pytest.param(f"def fresh(x=(y := 1)):\n    {RAISE}\n", blocked(TAX), id="walrus"),
    pytest.param(f"@(lambda f: f)\ndef fresh(x):\n    {RAISE}\n", blocked(TAX), id="lambda"),
    pytest.param(f"@helper\ndef fresh(x):\n    {RAISE}\n", blocked(TAX), id="older-decorator"),
    pytest.param("class Fresh(Tax):\n    pass\n", blocked(TAX), id="older-base"),
    pytest.param("class Fresh(metaclass=Tax):\n    pass\n", blocked(TAX), id="older-keyword"),
    pytest.param(f'@staticmethod\ndef fresh(x=5):\n    {RAISE}("later")\n', blocked(),
                 id="a-call-only-in-the-body"),
])
def test_an_added_stub_runs_nothing_when_the_file_loads(templates, tmp_path, code, expected):
    assert outside(templates, tmp_path, in_tax(code), [stub(TAX, code)]) == expected


@pytest.mark.parametrize(("changed", "stubs", "expected"), [
    pytest.param(in_tax(FRESH + "# edited\n"), [FRESH_IN_TAX], blocked(TAX), id="added-at-the-end"),
    pytest.param(in_tax("# new\n" + FRESH), [FRESH_IN_TAX], blocked(TAX),
                 id="added-above-the-stub"),
    pytest.param(with_line("# the rate"), [FRESH_IN_TAX],
                 blocked(TAX), id="added-above-a-statement"),
    pytest.param(with_line("import os  # noqa: F401"), [FRESH_IN_TAX], blocked(TAX),
                 id="added-on-an-added-import"),
    pytest.param(with_line("# for the paths\nimport os"), [FRESH_IN_TAX], blocked(TAX),
                 id="added-above-an-added-import"),
    pytest.param(in_tax(FRESH, (PRAGMA, ""), ("return RATE", f"return RATE{PRAGMA}")),
                 [FRESH_IN_TAX], blocked(TAX), id="moved-to-another-statement"),
    pytest.param(in_tax(FRESH, (f"return x{PRAGMA}", "# pragma: no cover\n    return x")),
                 [FRESH_IN_TAX], blocked(TAX), id="moved-above-its-own-statement"),
    pytest.param(in_tax(FRESH, (PRAGMA, "")), [FRESH_IN_TAX], blocked(TAX), id="removed"),
    pytest.param({RATES: edited(RATES_CODE, ("# duties are owed whole\n", ""),
                                ("class Levy:\n", "# duties are owed whole\nclass Levy:\n"))
                  + FRESH},
                 [stub(RATES, FRESH)], blocked(RATES), id="moved-above-another-statement"),
    # Toll, Duty and Cess each hold the line `def paid(self):`.
    pytest.param({RATES: edited(RATES_CODE, ("  # as billed", ""), (
                     "class Cess:\n    def paid(self):",
                     "class Cess:\n    def paid(self):  # as billed"))
                  + FRESH},
                 [stub(RATES, FRESH)], blocked(RATES), id="moved-to-a-statement-of-the-same-text"),
    pytest.param({FEES: "# end of fees\n" + edited(FEES_CODE, ("# end of fees\n", "")) + FRESH},
                 [stub(FEES, FRESH)], blocked(FEES), id="moved-from-the-end"),
    pytest.param({FEES: edited(FEES_CODE, ("def fee", "import os\ndef fee")) + FRESH},
                 [stub(FEES, FRESH)], blocked(), id="an-import-between-it-and-its-statement"),
    pytest.param({RATES: edited(RATES_CODE, ("import Decimal  #", "import Decimal, ROUND_UP  #"))
                  + FRESH}, [stub(RATES, FRESH)], blocked(), id="on-an-import-that-gains-a-name"),
    pytest.param({FEES: edited(FEES_CODE, ("of the house", "of the shop")) + FRESH},
                 [stub(FEES, FRESH)], blocked(FEES), id="text-changed-in-the-first-of-two-lines"),
    pytest.param(in_slip(DOUBLE, ("# in cents", "# in euros")), [DOUBLE_IN_SLIP], blocked(FEES),
                 id="text-changed-in-a-class-that-gains-a-scoped-method"),
    pytest.param(in_tax(f"def fresh(x):\n    # later\n    {RAISE}  # soon\n"), [FRESH_IN_TAX],
                 blocked(), id="inside-the-stub"),
    pytest.param(in_tax("", (f"return x{PRAGMA}", RAISE)), [stub(TAX, "def helper(x): ...")],
                 blocked(), id="gone-with-a-replaced-body"),
    pytest.param(*replaced_dues("# one for each levy\n", "rate=1"), blocked(),
                 id="kept-above-a-replaced-function"),
    pytest.param(*replaced_dues(""), blocked(RATES), id="removed-above-a-replaced-function"),
    pytest.param(in_tax("", (TIP, f"# new\ndef tip_bill(total, percent):\n    {RAISE}\n")),
                 [stub(TAX, "def tip_bill(total, percent): ...")], blocked(TAX),
                 id="added-above-a-replaced-function"),
])
def test_older_comments_keep_their_text_and_place(templates, tmp_path, changed, stubs, expected):
    assert outside(templates, tmp_path, changed, stubs) == expected


@pytest.mark.parametrize(("start", "rel", "left", "expected"), [
    pytest.param("uncommitted-change", TAX, HELPER_CHANGED + FRESH, blocked(TAX),
                 id="change-kept"),
    pytest.param("uncommitted-change", TAX, TAX_CODE + FRESH, blocked(TAX),
                 id="change-taken-back"),
    pytest.param("untracked-file", LATE, LATE_CODE + FRESH, blocked(LATE),
                 id="not-in-the-start-commit"),
    pytest.param("crlf", TAX, (TAX_CODE + FRESH).replace("\n", "\r\n"), blocked(),
                 id="line-ends-only"),
])
def test_the_file_starts_as_its_start_commit_has_it(templates, tmp_path, start, rel, left,
                                                    expected):
    assert outside(templates, tmp_path, {rel: left}, [stub(rel, FRESH)], start) == expected


@pytest.mark.parametrize(("start", "entry", "changed", "stubs", "expected"), [
    pytest.param("one-test", "T2", in_tax("", ("return RATE", RAISE)),
                 [stub(TAX, "class Tax: ...")], blocked(TAX), id="a-class"),
    pytest.param("one-test", "T2", in_tax("", (TAX_CLASS, f"def Tax(rate):\n    {RAISE}\n")),
                 [stub(TAX, "def Tax(rate): ...")], blocked(TAX), id="a-class-by-a-function"),
    pytest.param("one-test", "T2", in_tax("", (TIP, TIP_BUILT)), [stub(TAX, TIP_BUILT)],
                 blocked(TAX), id="by-code-that-is-no-stub"),
    # Two replaced functions, the first by a longer text with a new signature, and an added one.
    pytest.param("one-test", "T2",
                 in_tax(FRESH, (TIP, NEW_TIP), (f"return x{PRAGMA}", RAISE)),
                 [stub(TAX, NEW_TIP), stub(TAX, "def helper(x): ..."), FRESH_IN_TAX], blocked(),
                 id="two-functions-of-one-file"),
    pytest.param("one-test", "T2", *replaced_settle("total: range(9)").values(), blocked(),
                 id="an-async-function"),
    # Slip has the form of a stub class before and after.
    pytest.param("one-test", "T2",
                 in_slip(f"    def late(self):\n        {RAISE}\n"),
                 [stub(FEES, "class Slip: ...")], blocked(FEES), id="a-class-without-code"),
    pytest.param("one-test", "T2",
                 {SPLIT: edited(SPLIT_CODE, ("return [total // people] * people", RAISE))},
                 [stub(SPLIT, "def split_bill(total, people): ...")], blocked(SPLIT),
                 id="a-function-a-kept-test-stubs"),
    # A kept test stubs Levy.share too, but the one of src/other/split.py.
    pytest.param("two-files", "T2",
                 {RATES: edited(RATES_CODE, ("        return total\n", f"        {RAISE}\n"))},
                 [stub(RATES, "def share(total): ...", "Levy")], blocked(),
                 id="a-kept-stub-of-its-name-in-another-file"),
    pytest.param("untested-slice", "T2", {TAX: edited(UNTESTED_SLICE, ("return 1", RAISE))},
                 [stub(TAX, "def tip_bill(total, percent): ...")], blocked(TAX),
                 id="changed-by-slice-1"),
    pytest.param("untested-slice", "T2",
                 {TAX: edited(UNTESTED_SLICE, ("late_bill(x):\n    return x\n",
                                               f"late_bill(x):\n    {RAISE}\n"))},
                 [stub(TAX, "def late_bill(x): ...")], blocked(TAX), id="added-by-slice-1"),
    pytest.param("untested-slice", "T2",
                 {SPLIT: SPLIT_CODE + edited(HALF_BILL, ("return total // 2", RAISE))},
                 [stub(SPLIT, "def half_bill(total): ...")], blocked(SPLIT),
                 id="in-a-file-slice-1-created"),
    pytest.param("untested-slice", "T2",
                 {TAX: edited(UNTESTED_SLICE, ("return RATE  # in percent", RAISE))},
                 [stub(TAX, "def rate(self): ...", "Tax")], blocked(TAX),
                 id="only-its-comment-changed-by-slice-1"),
    pytest.param("untested-slice", "T2", {RATES: edited(DECORATED_SLICE, ("return os.sep", RAISE))},
                 [stub(RATES, "def paid_late(self): ...", "Duty")], blocked(RATES),
                 id="only-its-decorators-changed-by-slice-1"),
    # The classes before and after Duty hold a `paid` too, which slice 1 left alone.
    pytest.param("one-test", "T2", {RATES: edited(RATES_CODE, ("return 2", RAISE))},
                 [stub(RATES, "def paid(self): ...", "Duty")], blocked(),
                 id="a-method-whose-name-other-classes-hold"),
    pytest.param("untested-slice", "T2", {RATES: edited(DECORATED_SLICE, ("return 5", RAISE))},
                 [stub(RATES, "def paid(self): ...", "Duty")], blocked(RATES),
                 id="changed-by-slice-1-in-one-of-the-classes-that-hold-its-name"),
    # Slice 1 changed Duty.paid, and left Toll.paid and Cess.paid alone.
    pytest.param("untested-slice", "T2", {RATES: edited(DECORATED_SLICE, ("return 4", RAISE))},
                 [stub(RATES, "def paid(self): ...", "Cess")], blocked(),
                 id="untouched-where-slice-1-changed-a-method-of-its-name"),
    pytest.param("untested-slice", "T2",
                 {TAX: edited(UNTESTED_SLICE, (f"return x{PRAGMA}", RAISE))},
                 [stub(TAX, "def helper(x): ...")], blocked(),
                 id="untouched-in-a-file-slice-1-changed"),
])
def test_a_stub_replaces_only_a_function_no_slice_touched(templates, tmp_path, start, entry,
                                                          changed, stubs, expected):
    assert outside(templates, tmp_path, changed, stubs, start, entry=entry) == expected


@pytest.mark.parametrize(("case", "expected"), [
    pytest.param(replaced_tip(f"@staticmethod\ndef tip_bill(total, percent):\n    {RAISE}\n"),
                 blocked(TAX), id="decorator-added"),
    pytest.param(replaced_share("    @cache\n    @staticmethod\n"), blocked(RATES),
                 id="decorators-reordered"),
    pytest.param(replaced_share("    @staticmethod\n"), blocked(RATES), id="decorator-removed"),
    pytest.param(replaced_share("    @staticmethod\n    @cache\n"), blocked(),
                 id="decorators-kept"),
    pytest.param(replaced_tip(f"def tip_bill(total, percent=print(1)):\n    {RAISE}\n"),
                 blocked(TAX), id="call-in-a-new-default"),
    pytest.param(replaced_tip(f"def tip_bill(total, percent=lambda: 1):\n    {RAISE}\n"),
                 blocked(TAX), id="lambda-in-a-new-default"),
    pytest.param(replaced_tip(f"def tip_bill(total, percent=(y := 1)):\n    {RAISE}\n"),
                 blocked(TAX), id="walrus-in-a-new-default"),
    pytest.param(replaced_tip(f"def tip_bill(total: print(1), percent):\n    {RAISE}\n"),
                 blocked(TAX), id="call-in-a-new-annotation"),
    pytest.param(replaced_tip(f"def tip_bill(total, percent, *rest: print(1)):\n    {RAISE}\n"),
                 blocked(TAX), id="call-in-a-new-star-annotation"),
    pytest.param(replaced_tip(f"def tip_bill(total, percent, **rest: print(1)):\n    {RAISE}\n"),
                 blocked(TAX), id="call-in-a-new-double-star-annotation"),
    pytest.param(replaced_tip(
        f"def tip_bill(total, percent, *, cap: print(1) = 9):\n    {RAISE}\n"),
                 blocked(TAX), id="call-in-a-new-keyword-only-annotation"),
    pytest.param(replaced_tip(f"def tip_bill(total: print(1), /, percent):\n    {RAISE}\n"),
                 blocked(TAX), id="call-in-a-new-positional-only-annotation"),
    pytest.param(replaced_tip(f"def tip_bill(total, percent) -> print(1):\n    {RAISE}\n"),
                 blocked(TAX), id="call-in-a-new-return-annotation"),
    pytest.param(replaced_tip(f"def tip_bill(total, percent, *, cap=print(1)):\n    {RAISE}\n"),
                 blocked(TAX), id="call-in-a-new-keyword-only-default"),
    pytest.param(replaced_due('total, at=Decimal("2")'), blocked(RATES),
                 id="call-in-a-changed-default"),
    pytest.param(replaced_due('total, at=Decimal("1"), cap=9'), blocked(),
                 id="call-in-the-older-default"),
    pytest.param(replaced_settle("total: range(8)"), blocked(FEES),
                 id="call-in-a-changed-annotation"),
    pytest.param(replaced_settle("total: range(9)"), blocked(),
                 id="async-call-in-the-older-annotation"),
])
def test_a_replacing_stub_keeps_decorators_and_computes_no_new_default(templates, tmp_path, case,
                                                                       expected):
    assert outside(templates, tmp_path, **case) == expected
