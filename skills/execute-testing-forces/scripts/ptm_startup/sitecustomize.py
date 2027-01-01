"""Start coverage in every Python subprocess a measured copy's test starts.

INTENT: Credit a test with the production lines it reaches in the subprocesses it starts, so its
    dependency map holds them (CODE_COMMANDER_CONTRACT_V3.2 §3.6.3 item 8, §12.12 check 3).
OWNS: Nothing but the start-up call: Python imports `sitecustomize` at start-up from PYTHONPATH,
    which only a measured copy's environment points here (ptm_child_coverage.measured_env).
INVARIANTS: Measures only when coverage asked for it (COVERAGE_PROCESS_CONFIG, which `patch =
    subprocess` sets, or COVERAGE_PROCESS_START); never fails a process start-up; runs the
    interpreter's own `sitecustomize`, if any, after this one, so the project sees no difference.
EXCLUDES: Which processes are measured, where their data goes and its combining (ptm_child_coverage.py).
ASSUMES: coverage 7.10 or later in the project's interpreter (`patch = subprocess`); a process
    started with an environment that drops PYTHONPATH is not measured.
SOURCE_OF_TRUTH: CODE_COMMANDER_CONTRACT_V3.2 §3.6.3 item 8; coverage.py "Measuring subprocesses".
"""

import importlib
import os
import sys

if os.environ.get("COVERAGE_PROCESS_CONFIG") or os.environ.get("COVERAGE_PROCESS_START"):
    try:
        import coverage
    except ImportError:  # the interpreter has no coverage: nothing to measure, never a failed start
        pass
    else:
        coverage.process_startup()


def _chain_to_the_interpreters_own() -> None:
    """Import the next `sitecustomize` on sys.path, the one this file shadows."""
    here = os.path.normcase(os.path.dirname(os.path.abspath(__file__)))
    rest = [p for p in sys.path if os.path.normcase(os.path.abspath(p or os.curdir)) != here]
    mine = sys.modules.pop("sitecustomize", None)
    saved, sys.path[:] = sys.path[:], rest
    try:
        importlib.import_module("sitecustomize")
    except ImportError:
        if mine is not None:
            sys.modules["sitecustomize"] = mine
    finally:
        sys.path[:] = saved


_chain_to_the_interpreters_own()
