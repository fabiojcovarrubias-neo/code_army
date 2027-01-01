"""The scale-up decision, on hand-computed runs.

Every expected value below is worked out by hand in the comment beside it, so a decision rule that
divides total work by workers, ignores setup, ignores serial items or ignores the margin gets a
different number.
"""

from __future__ import annotations

import pytest
from ptm_backend import Item
from ptm_backend import expected_durations as predicted
from ptm_scale import Machine, decide, makespan

LOCAL = Machine("local", 4, setup_s=0.0)


def items(n: int, *, prefix: str = "t", serial: bool = False) -> list[Item]:
    return [Item(id=f"{prefix}{k}", kind="test", argv=("true",), serial=serial) for k in range(n)]


def test_prediction_uses_the_past_mean_then_the_median_of_known_items_then_the_default():
    run = items(4)
    # t0, t1, t2 known (1, 2, 10): the unknown t3 gets their median, 2, not their mean, 13/3.
    assert predicted(run, {"t0": 1.0, "t1": 2.0, "t2": 10.0}, default_s=99.0) == [1.0, 2.0, 10.0, 2.0]
    assert predicted(run, {}, default_s=7.0) == [7.0] * 4


def test_makespan_places_the_longest_first_on_the_least_loaded_worker():
    run = items(5)
    # 2 workers, given 3 3 3 4 5, placed 5 4 3 3 3: [5|4] -> [5|7] -> [8|7] -> [8|10]: 10.
    # Total/2 would give 9; placing in the given order, [3|3] -> [6|3] -> [6|7] -> [11|7], gives 11.
    assert makespan(run, [3.0, 3.0, 3.0, 4.0, 5.0], 2) == 10.0
    # One long item bounds the run however many workers: 100, not 102/50.
    assert makespan(items(3), [100.0, 1.0, 1.0], 50) == 100.0


def test_serial_items_add_their_whole_time_after_the_parallel_ones():
    run = items(4) + items(2, prefix="s", serial=True)
    # Parallel 4 x 10 on 4 workers = 10; then serial 5 + 7 = 12 alone: 22.
    assert makespan(run, [10.0, 10.0, 10.0, 10.0, 5.0, 7.0], 4) == 22.0


def test_a_bigger_machine_is_chosen_when_it_saves_more_than_setup_plus_margin():
    run = items(40)
    past = {item.id: 60.0 for item in run}
    big = Machine("big", 64, setup_s=300.0)
    plan = decide(run, past, LOCAL, [big], default_s=1.0, margin_s=60.0)
    # Local: 40 x 60 on 4 = 600. Big: 300 + 60 = 360. Saved 240 > 60.
    assert (plan.machine, plan.estimate_s, plan.local_s, plan.saved_s) == (big, 360.0, 600.0, 240.0)


@pytest.mark.parametrize(("setup_s", "chosen"), [(479.0, "big"), (480.0, "local"), (500.0, "local")])
def test_local_is_kept_unless_the_saving_strictly_exceeds_the_margin(setup_s, chosen):
    run = items(40)
    past = {item.id: 60.0 for item in run}
    # Local 600; big = setup + 60. Saving = 540 - setup: 61 passes, 60 (equal to the margin) and 40 do not.
    plan = decide(run, past, LOCAL, [Machine("big", 64, setup_s=setup_s)], default_s=1.0, margin_s=60.0)
    assert plan.machine.name == chosen
    assert plan.saved_s == (540.0 - setup_s if chosen == "big" else 0.0)


def test_a_run_of_serial_work_stays_local_however_big_the_candidate():
    run = items(10, serial=True)
    past = {item.id: 60.0 for item in run}
    # Serial items never overlap: 600 everywhere, so any setup makes the big machine slower.
    plan = decide(run, past, LOCAL, [Machine("huge", 192, setup_s=1.0)], default_s=1.0, margin_s=0.0)
    assert (plan.machine, plan.saved_s) == (LOCAL, 0.0)


def test_the_candidate_with_the_smallest_total_wins_and_ties_go_to_the_first_listed():
    run = items(64)
    past = {item.id: 60.0 for item in run}
    # Local: 64 x 60 / 4 = 960. m16: 100 + 240 = 340. m32: 300 + 120 = 420. m32b: 220 + 120 = 340 (ties m16).
    m16, m32, m32b = Machine("m16", 16, 100.0), Machine("m32", 32, 300.0), Machine("m32b", 32, 220.0)
    assert decide(run, past, LOCAL, [m32, m16, m32b], default_s=1.0).machine == m16
    assert decide(run, past, LOCAL, [m32b, m16], default_s=1.0).machine == m32b


def test_items_without_history_are_estimated_from_the_known_ones():
    run = items(40)
    past = {"t0": 60.0, "t1": 60.0}
    # The 38 unknown items take the median 60, so this is the 600-versus-360 run above;
    # with the default 1 instead, local would be about 10 and nothing would scale.
    assert decide(run, past, LOCAL, [Machine("big", 64, 300.0)], default_s=1.0).machine.name == "big"


def test_a_resumed_request_estimates_only_the_keys_still_missing():
    run = items(40)
    past = {item.id: 60.0 for item in run}
    big = Machine("big", 64, setup_s=300.0)
    # The whole request scales (600 local against 360). With 38 stored, 2 x 60 on 4 workers = 60 locally.
    assert decide(run, past, LOCAL, [big], default_s=1.0).machine == big
    stored = {item.key() for item in run[:38]}
    plan = decide(run, past, LOCAL, [big], default_s=1.0, stored=stored)
    assert (plan.machine, plan.local_s) == (LOCAL, 60.0)
