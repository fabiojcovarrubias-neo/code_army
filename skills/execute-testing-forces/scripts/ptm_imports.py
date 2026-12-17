"""pytest plugin of a test's measured copy (copy 1): a module's own execution is never a test-time line.

INTENT: Keep the lines a module runs while it executes (its import, wherever the first `import` sits, a
    lazy import inside a test body included) out of the test-time label `PTM_TEST_<key>|<node>`: they are
    recorded under the static context alone, as for a module imported at collection. They stay the test's
    own lines for deps (schema D23, SESSION_RULINGS §8.2), while the test-time lines unmutated_lines reads
    never list a module-level or `def` line run at import (§7). Not loaded by the suite, whose coverage
    feeds no attribution (D23).
OWNS: Wrapping the file loaders' `exec_module` so the running coverage's dynamic context is empty while a
    module executes and the running test's node id again afterwards; tracking that node id at setup and
    teardown, the points where ptm_contexts switches to it (a copy of ptm_contexts' switch points: ptm_contexts
    is outside WP-batch's files; the restore is right only while it switches nowhere else).
INPUTS: A measured copy's pytest run under `coverage run --context=PTM_TEST_<key>` with ptm_contexts.
OUTPUTS: Coverage contexts: lines run during a module's execution with an empty dynamic context.
INVARIANTS: Without a running coverage the wrapper only executes the module (coverage, which runs the
    measured copy, is the one module it imports). Nested imports switch once, at
    the outermost module, and restore the node id once it finishes, so a module's lines after a nested
    import stay outside the test-time label too. No module of the code under test is imported that the
    session would not import. Hook order with ptm_contexts does not matter: both set the same node id before
    any fixture runs.
ASSUMES: Imports run on pytest's main thread; the code under test loads through SourceFileLoader or
    SourcelessFileLoader.
EXCLUDES: Switching to a test's node id at setup and teardown (ptm_contexts.py); reading the contexts and
    the test-time filter (ptm_baseline.lines_by_test).
DEPENDS_ON: pytest, coverage and the standard library: it runs in the target project's interpreter.
SOURCE_OF_TRUTH: schema D23 (copy 1's labels) and SESSION_RULINGS §7-§8.2 ("Code: test-time lines only").
"""

from __future__ import annotations

import importlib.machinery

import pytest

_node = [""]  # the context ptm_contexts switched to last: the running test's node id
_depth = [0]  # modules executing now, nested imports included


def _switch(context: str) -> None:
    import coverage

    cov = coverage.Coverage.current()
    if cov is not None:
        cov.switch_context(context)


def _outside_tests(exec_module):
    def exec_module_outside_tests(self, module) -> None:
        _depth[0] += 1
        if _depth[0] == 1:
            _switch("")
        try:
            exec_module(self, module)
        finally:
            _depth[0] -= 1
            if _depth[0] == 0:
                _switch(_node[0])

    return exec_module_outside_tests


def pytest_configure(config) -> None:
    for loader in (importlib.machinery.SourceFileLoader, importlib.machinery.SourcelessFileLoader):
        loader.exec_module = _outside_tests(loader.exec_module)


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_setup(item) -> None:
    _node[0] = item.nodeid


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_teardown(item) -> None:
    _node[0] = item.nodeid
