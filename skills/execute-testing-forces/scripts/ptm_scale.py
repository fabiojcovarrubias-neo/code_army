"""The scale-up decision: does a bigger machine finish a run sooner, setup included, than this one?

INTENT: Before a heavy test or mutant run, estimate from past run times how long it would take on
    this machine and on each larger candidate machine, and pick a larger one only when it saves
    more than its setup time plus a margin. Per-slice runs normally stay local; a large full run
    may pay for a bigger test VM.
OWNS: `Machine` and `Plan`; the estimated makespan of a run on N workers
    (parallel items placed longest first on the least-loaded worker, serial items one after
    another after them, as ptm_backend.LocalBackend runs them); the choice of machine.
INPUTS: The items to run (ptm_backend.Item); past durations by item id (ptm_backend.durations);
    this machine's worker count; candidate machines, each with its worker count and setup time;
    a margin in seconds; a default duration for items with no history.
OUTPUTS: A `Plan`: the chosen machine, its estimate (setup included), the local estimate and the
    time saved against local (zero when local is chosen).
INVARIANTS: Local is chosen unless a candidate's setup plus estimate beats the local estimate by
    more than the margin. Among candidates that pass, the one with the smallest total is chosen;
    ties go to the earlier candidate in the caller's order. The decision depends only on its
    inputs: no clock, no machine probe.
EXCLUDES: Prices and budgets; starting, resizing or stopping a machine (the remote backend);
    running the items (ptm_backend.py).
DEPENDS_ON: ptm_backend.py (`Item`; `expected_durations`, each item's expected duration, the same
    one its local backend orders by); the standard library.
SOURCE_OF_TRUTH: burst-scaling design (the Architect, 2026-12-21): scale when the parallel work saved
    exceeds the overhead of a bigger VM (about 3 to 5 minutes) plus a margin, estimated from past
    run timings.
"""

from __future__ import annotations

import heapq
from dataclasses import dataclass

from ptm_backend import Item, expected_durations

SETUP_S = 300.0  # the upper end of a test VM's 3-5 minute resize, start, sync and pull-back
MARGIN_S = 60.0


@dataclass(frozen=True)
class Machine:
    name: str
    workers: int
    setup_s: float = SETUP_S


@dataclass(frozen=True)
class Plan:
    machine: Machine
    estimate_s: float
    local_s: float
    saved_s: float


def makespan(items: list[Item], seconds: list[float], workers: int) -> float:
    """Wall time to run `items` on `workers`: parallel items longest first, then serial items alone."""
    loads = [0.0] * max(1, workers)
    for duration in sorted((s for item, s in zip(items, seconds) if not item.serial), reverse=True):
        heapq.heapreplace(loads, loads[0] + duration)
    return max(loads) + sum(s for item, s in zip(items, seconds) if item.serial)


def decide(items: list[Item], past: dict[str, float], local: Machine, candidates: list[Machine], *,
           default_s: float, margin_s: float = MARGIN_S, stored: frozenset | set = frozenset()) -> Plan:
    """The machine to run `items` on; `local`'s setup time is ignored, it is already running. Pass the
    request the backend will get, so each item's expected duration is the one it orders by, and the
    keys it will skip (`ptm_backend.stored_keys`): only the rest are estimated."""
    every = expected_durations(items, past, default_s)
    todo = [(item, s) for item, s in zip(items, every) if item.key() not in stored]
    work, seconds = [item for item, _ in todo], [s for _, s in todo]
    local_s = makespan(work, seconds, local.workers)
    best = Plan(local, local_s, local_s, 0.0)
    for machine in candidates:
        total = machine.setup_s + makespan(work, seconds, machine.workers)
        if local_s - total > margin_s and total < best.estimate_s:
            best = Plan(machine, total, local_s, local_s - total)
    return best
