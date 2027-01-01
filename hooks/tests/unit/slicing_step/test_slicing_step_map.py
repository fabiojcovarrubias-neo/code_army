"""When the code map is updated, with what, and what a failed update leaves.

INTENT: Show ST-22 to ST-24: graphify runs only for a map that is not current, once in a call, over
    the present map, and a failed update starts and finishes nothing.
EXCLUDES: Which slice is started then (test_slicing_step_starting.py).
SOURCE_OF_TRUTH: cc-slicing/slicing_step.md ST-22 to ST-24, §6.
"""

from __future__ import annotations

import shutil
from collections.abc import Callable

import pytest
import stand_in_graphify as graphify
from slicing_repo import DEFECTS, MAP, S1_DONE, Repo, as_json, step

from tools.code_commander.slicing_step import next_step
from tools.graph_map import tracked_map

START_S1 = step("start slice", {"S1": "started", "S2": "not started"}, "S1")
S2_DONE = ("S2", "done", "r1-S2-1")
OLD_MAP = {"built_at_commit": "0" * 40, "links": ["requirement"]}
RESULT = "graphify-out/graph.json"
NO_TEXT = b"\xff"
NO_FOLDER = "no .planning folder"


@pytest.mark.parametrize(("map_text", "committed", "runs"), [
    ('{"built_at_commit": "<base>"}', None, 0),
    ('{"built_at_commit": "<head>"}', None, 0),
    ('{"built_at_commit": "<base>"}', "src/a.py", 1),
    ('{"built_at_commit": "<base>"}', ".planning/graphs/notes.md", 1),
    (f'{{"built_at_commit": "{"f" * 40}"}}', None, 1),
    ('{"built_at_commit": "<short head>"}', None, 1),
    ('{"built_at_commit": "HEAD"}', None, 1),
    ('{"built_at_commit": "<tree of head>"}', None, 1),
    ('{"built_at_commit": ""}', None, 1),
    ('{"built_at_commit": 7}', None, 1),
    ('{"built_at_commit": null}', None, 1),
    ('{"links": []}', None, 1),
    ("[]", None, 1),
    ("{", None, 1),
    (NO_TEXT, None, 1),
    (None, None, 1),
    (NO_FOLDER, None, 1),
])
def test_the_map_is_updated_only_when_it_is_not_current(
        repo: Repo, map_text: str | bytes | None, committed: str | None, runs: int) -> None:
    base = repo.git("rev-parse", "HEAD~1")  # only the map file differs between it and HEAD
    if committed is not None:
        repo.put(committed, "A = 2\n")
        repo.commit()
    if map_text is None:
        repo.remove(MAP)
    elif map_text == NO_FOLDER:
        shutil.rmtree((repo.root / MAP).parents[1])
    elif isinstance(map_text, bytes):
        (repo.root / MAP).write_bytes(map_text)
    else:
        ids = {"<base>": base, "<head>": repo.head(), "<short head>": repo.head()[:12],
               "<tree of head>": repo.tree("HEAD")}
        for name, object_id in ids.items():
            map_text = map_text.replace(name, object_id)
        repo.put(MAP, map_text)
    before, map_file = repo.head(), repo.content(MAP)

    result = next_step(repo.root, "r1", False)

    assert result == START_S1
    # The slicing record had no slice yet when graphify ran.
    assert [(run["arguments"], run["recorded"]) for run in graphify.runs(repo)] == (
        [(["update", "."], [])] * runs)
    assert (repo.content(MAP) != map_file) == bool(runs)
    assert runs == 0 or repo.load(MAP)["built_at_commit"] == before
    assert (repo.head(), repo.changed()) == (before, {MAP})


def _after_a_slice(repo: Repo) -> None:
    repo.accept_s1()


def _before_a_start(repo: Repo) -> None:
    repo.put("src/a.py", "A = 2\n")
    repo.commit()


def _before_a_correction(repo: Repo) -> None:
    repo.finish_s1()
    repo.record(S1_DONE, standing="rejected")


def _before_finished(repo: Repo) -> None:
    repo.finish_s1()
    repo.record(S1_DONE, S2_DONE)


@pytest.mark.parametrize(("moment", "states", "then"), [
    (_after_a_slice, {"S1": "done", "S2": "not started"},
     step("start slice", {"S1": "done", "S2": "started"}, "S2")),
    (_before_a_start, {"S1": "not started", "S2": "not started"}, START_S1),
    (_before_a_correction, {"S1": "done", "S2": "not started"},
     step("correct plan", {"S1": "done", "S2": "not started"}, defects=DEFECTS)),
    (_before_finished, {"S1": "done", "S2": "done"},
     step("finished", {"S1": "done", "S2": "done"})),
])
@pytest.mark.parametrize(("order", "reason"), [
    ({"exit": 1}, graphify.MESSAGE), ({"exit": 1, "odd_bytes": True}, graphify.MESSAGE),
    ({"removes": True}, "graph.json"), ({"leaves": "[]"}, "graph.json"),
    ({"leaves": "{"}, "graph.json"), (None, "graphify")])
def test_a_failed_update_pauses_and_the_next_call_tries_again(
        repo: Repo, moment: Callable[[Repo], None], states: dict[str, str], then: dict,
        order: dict | None, reason: str,
        install_graphify: Callable[[bool], None]) -> None:
    moment(repo)
    map_file = repo.content(MAP)
    install_graphify(order is not None)
    graphify.order(repo, **(order or {}))

    paused = next_step(repo.root, "r1", False)

    assert reason in paused["pause_reason"]
    assert {**paused, "pause_reason": ""} == step("paused", states)
    assert repo.content(MAP) == map_file
    assert [slice_id for slice_id, (state, _) in repo.runs().items() if state != "done"] == []
    assert repo.rounds() == 0
    tried, committed = len(graphify.runs(repo)), repo.head()
    assert tried == (order is not None)

    # The next update works, but leaves `built_at_commit` as it was: no failure, and one run only.
    install_graphify(True)
    graphify.order(repo, keeps_commit=True)
    assert next_step(repo.root, "r1", False) == then
    assert len(graphify.runs(repo)) == tried + 1
    assert repo.load(MAP)["nodes"] == ["mapped"]
    assert repo.head() == committed


@pytest.mark.parametrize(("present", "other", "given", "links"), [
    (OLD_MAP, None, OLD_MAP, ["requirement"]),
    (OLD_MAP, '{"links": ["of another map"]}', OLD_MAP, ["requirement"]),
    ([], None, None, []),
])
def test_graphify_works_over_the_present_map_and_its_result_replaces_it(
        repo: Repo, present: object, other: str | None, given: object, links: list[str]) -> None:
    repo.put(MAP, as_json(present))
    if other is not None:
        repo.put(RESULT, other)
    before = repo.head()

    assert next_step(repo.root, "r1", False) == START_S1

    assert [(run["arguments"], run["given"]) for run in graphify.runs(repo)] == [
        (["update", "."], given)]
    assert repo.load(MAP) == repo.load(RESULT)
    assert repo.load(MAP) == {"built_at_commit": before, "nodes": ["mapped"], "links": links}
    assert (repo.head(), repo.changed()) == (before, {MAP})


def test_the_map_keeps_every_record_with_one_record_on_a_line(repo: Repo) -> None:
    links = [{"source": "a", "target": "b", "weight": 1.0}, {"source": "ñ", "target": "a"}]
    repo.put(MAP, as_json({**OLD_MAP, "links": links}))

    assert next_step(repo.root, "r1", False) == START_S1

    assert repo.load(MAP) == repo.load(RESULT)
    assert repo.load(MAP)["links"] == links
    lines = repo.content(MAP).decode("utf-8").splitlines()
    assert '{"source":"a","target":"b","weight":1.0},' in lines
    assert '{"source":"ñ","target":"a"}' in lines


def test_a_map_too_large_to_push_pauses_and_leaves_the_old_one(
        repo: Repo, monkeypatch: pytest.MonkeyPatch) -> None:
    repo.put(MAP, as_json(OLD_MAP))
    map_file, head = repo.content(MAP), repo.head()
    monkeypatch.setattr(tracked_map, "SIZE_LIMIT_BYTES", 1)

    paused = next_step(repo.root, "r1", False)

    assert "1-byte limit" in paused["pause_reason"]
    assert (paused["step"], paused["slice"]) == ("paused", "")
    assert (repo.content(MAP), repo.head(), repo.runs()) == (map_file, head, {})
