"""CS-1 SR-7: a scoped run's stub may not stand in place of a function, a class or anything inside
it that a kept test stubs (`lt_scope.outside_changes`; AC-7 and the accepted forms beside it).

The cases beside those of `test_outside_changes`, whose helpers and fixture they share."""

from __future__ import annotations

import pytest
from scoped_project import RATES, RATES_CODE, TAX, edited, stub
from test_outside_changes import (
    DUE_REPLACED,
    PRAGMA,
    RAISE,
    blocked,
    in_tax,
    lighter_target_runs,  # noqa: F401 - autouse: lightens the target runs of this file too
    outside,
)


@pytest.mark.parametrize(("start", "entry", "changed", "stubs", "expected"), [
    pytest.param("older-tested", "T3", in_tax("", (f"return x{PRAGMA}", RAISE)),
                 [stub(TAX, "def helper(x): ...")], blocked(TAX),
                 id="kept-stub-of-the-test-the-scope-rewrites"),
    pytest.param("older-tested", "T2",
                 {RATES: edited(RATES_CODE, ("        return total\n", f"        {RAISE}\n"))},
                 [stub(RATES, "def share(total): ...", "Levy")], blocked(RATES),
                 id="a-method-of-a-class-a-kept-test-stubs"),
    pytest.param("older-tested", "T2",
                 {RATES: edited(RATES_CODE, (
                     "    def inner():\n        return 1\n    return inner()\n",
                     f"    {RAISE}\n"))},
                 [stub(RATES, "def dues(): ...")], blocked(RATES),
                 id="a-function-holding-one-a-kept-test-stubs"),
    pytest.param("older-tested", "T2", {RATES: edited(RATES_CODE, ("return os.sep", RAISE))},
                 [stub(RATES, "def paid_late(self): ...", "Duty")], blocked(),
                 id="a-method-beside-one-a-kept-test-stubs"),
    # `due` begins the name of the kept stub dues.inner, as Duty.paid begins Duty.paid_late.
    pytest.param("older-tested", "T2", DUE_REPLACED["changed"], DUE_REPLACED["stubs"], blocked(),
                 id="a-name-that-begins-a-kept-stub-s-name"),
])
def test_a_stub_replaces_only_a_function_no_kept_test_stubs(templates, tmp_path, start, entry,
                                                            changed, stubs, expected):
    assert outside(templates, tmp_path, changed, stubs, start, entry=entry) == expected
