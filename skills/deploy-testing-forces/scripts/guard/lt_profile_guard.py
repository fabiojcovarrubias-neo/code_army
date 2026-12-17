"""A pytest plugin the gate loads into every red check: Hypothesis runs under the lean profile only.

INTENT: Make the Hypothesis profile a runtime fact rather than a reading of the source, because a
    static allow-list of Python cannot be complete (Run C audits: `inspect.getmembers`, a rebound
    `getattr`, `pkgutil.resolve_name` each reach `settings` past any denylist).
OWNS: The check at Hypothesis's run seam (`hypothesis.core.StateForActualGivenExecution`, which
    receives the settings a run really uses, in 6.148.7) that those settings equal the lean profile
    on every material setting, for any test, table rows included; the ProfileViolation it raises,
    which the red judge counts as not red (it is raised here, not in a stub); one log line per run
    in `LT_GUARD_LOG` naming the node, its problems, this file and the lean values it compared
    with, so the gate can prove which guard ran against which baseline. `lean_material`, which the
    gate runs in a clean interpreter to obtain that baseline.
INPUTS: LT_GUARD_LOG (a folder) and LT_GUARD_LEAN (the gate's baseline, JSON); the running item.
OUTPUTS: ProfileViolation at the seam; JSON lines, one file per process.
INVARIANTS: The baseline comes from the gate's clean interpreter, never from this process's
    settings, so neither a conftest nor an earlier plugin redefines "lean"; the check's constants
    are bound when the seam is wrapped, not read from module globals; nothing here changes a
    setting.
EXCLUDES: The static allow-list (lt_source_checks.py); deciding red (testing-forces' red judge);
    loading the plugin and reading its log (lt_gate.py). Known limit: code in the test's own
    process that rebinds the seam again can defeat any in-process check (schema "Known limit").
DEPENDS_ON: pytest; hypothesis 6.148.7 (`hypothesis.core.StateForActualGivenExecution.__init__`).
SOURCE_OF_TRUTH: references/schema.md "The profile guard".
"""

from __future__ import annotations

import functools
import json
import os
from pathlib import Path

import hypothesis.core
import pytest
from hypothesis import Phase, settings

PHASES = (Phase.explicit, Phase.reuse, Phase.generate, Phase.target, Phase.shrink)
# What changes which examples run, or how many, or whether a failure is kept: not reporting.
MATERIAL = ("backend", "database", "deadline", "derandomize", "max_examples", "phases",
            "suppress_health_check", "stateful_step_count", "report_multiple_bugs")
NODE = {"id": "outside a test"}  # the item being run, for the log


class ProfileViolation(Exception):
    """A Hypothesis run used settings other than the lean profile."""


def material(profile: settings, keys: tuple[str, ...] = MATERIAL) -> dict:
    return {name: repr(getattr(profile, name)) for name in keys}


def lean_material() -> dict:
    """The lean profile's material values on `settings.default` as Hypothesis set it at import
    (`default`, or `ci` under a CI variable), exactly what the root pair's profile builds on; the
    gate calls this in a process that loads no conftest."""
    return material(settings(settings.default, derandomize=True, database=None, deadline=None,
                             phases=PHASES))


def _write(line: dict, folder: str | None = os.environ.get("LT_GUARD_LOG")) -> None:
    if not folder:
        return
    path = Path(folder) / f"guard-{os.getpid()}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as log:
        log.write(json.dumps(line) + "\n")


def checked_init(self, stuff, test, run_settings, *args, original, lean: dict, keys: tuple,
                 guard: str, write, error, node: dict, measure, **kwargs):
    """The seam's `__init__`; `original`, `measure` and the check's values are bound by
    `partialmethod` when the seam is wrapped, so rebinding this module's globals later changes
    nothing."""
    found = measure(run_settings, keys)
    problems = [f"{k} is {v}, the lean profile has {lean[k]}" for k, v in found.items()
                if v != lean[k]]
    write({"node": node["id"], "problems": problems, "guard": guard, "lean": lean})
    if problems:
        raise error("; ".join(problems))
    return original(self, stuff, test, run_settings, *args, **kwargs)


_LEAN = json.loads(os.environ["LT_GUARD_LEAN"]) if os.environ.get("LT_GUARD_LEAN") \
    else lean_material()
_SEAM = hypothesis.core.StateForActualGivenExecution
_SEAM.__init__ = functools.partialmethod(
    checked_init, original=_SEAM.__init__, lean=_LEAN, keys=MATERIAL,
    guard=str(Path(__file__).resolve()), write=_write, error=ProfileViolation, node=NODE,
    measure=material)


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_call(item: pytest.Item):
    NODE["id"] = item.nodeid
    try:
        return (yield)
    finally:
        NODE["id"] = "outside a test"
