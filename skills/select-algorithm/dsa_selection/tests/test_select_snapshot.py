"""CC-8 rows T-27, T-28 and T-30: snapshot choice, staleness and the imported rules (seam S-3).

Expected from EDGE-3, EDGE-5, CC-10 "Outcomes" and "Staleness" and CC-12's ("`rules_unavailable` is
decided after framework, request, snapshot and gap outcomes"). Warning prose is not asserted, only its
kind and hashes. Scores: weight on performance alone, so dijkstra's rating 5 gives 1.0 and rating 1
gives 0.2. No start state or timing machinery is needed: `tree` compares every byte, and T-30 sets
`CREATE_CONTRACT_SCRIPTS` to an empty folder for one child process.
"""
import hashlib
import re
from pathlib import Path

from build_support import entry, folder, published_build, tree
from conftest import REAL, run
from select_support import (DENIED_TERM, SSSP_NONNEG, UNKNOWN_ID, answered, assert_no_candidates, candidate, ids,
                            request_for, select)

KEPT = request_for(problem=SSSP_NONNEG, assumptions_guaranteed=[DENIED_TERM])


def catalogue_hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def is_staleness_unknown(warning):
    return "staleness unknown" in warning.lower().replace("_", " ")


def assert_stale_warning(out, built_hash, current_hash):
    assert built_hash != current_hash
    assert len(out["warnings"]) == 1
    warning = out["warnings"][0]
    assert not is_staleness_unknown(warning)
    assert built_hash in warning and current_hash in warning


def whitespace_changed_copy(tmp_path):
    changed = tmp_path / "whitespace_changed.json"
    changed.write_bytes(REAL.read_bytes() + b" \n")
    return changed


def test_t27_a_missing_snapshot_is_a_typed_error_telling_the_caller_to_build(tmp_path):
    root = tmp_path / "absent"
    code, out = select(KEPT, root)
    assert code == 2
    assert out["outcome"] == "snapshot_error"
    assert re.search(r"\bbuild\b", out["reason"].lower())
    assert_no_candidates(out)
    assert not root.exists()


def test_t27_a_matching_catalogue_answers_with_no_warning(real_root):
    assert answered(KEPT, real_root)["warnings"] == []


def test_t27_a_whitespace_only_catalogue_change_answers_with_both_hashes_and_the_same_candidates(real_root, tmp_path):
    changed = whitespace_changed_copy(tmp_path)
    fresh = answered(KEPT, real_root)
    before = tree(real_root)
    catalogue_before = changed.read_bytes()

    stale = answered(KEPT, real_root, changed)

    assert_stale_warning(stale, catalogue_hash(REAL), catalogue_hash(changed))
    assert stale["eligible"] == fresh["eligible"]
    assert tree(real_root) == before
    assert changed.read_bytes() == catalogue_before


def test_t27_a_gap_on_a_stale_snapshot_still_carries_the_warning(real_root, tmp_path):
    changed = whitespace_changed_copy(tmp_path)
    code, out = select(request_for(problem=UNKNOWN_ID), real_root, changed)
    assert code == 0
    assert out["outcome"] == "knowledge_gap"
    assert_stale_warning(out, catalogue_hash(REAL), catalogue_hash(changed))


def test_t27_an_unreadable_catalogue_answers_with_staleness_unknown_and_the_same_candidates(real_root, tmp_path):
    fresh = answered(KEPT, real_root)
    before = tree(real_root)
    missing = tmp_path / "no_such_catalogue.json"

    out = answered(KEPT, real_root, missing)

    assert len(out["warnings"]) == 1
    assert is_staleness_unknown(out["warnings"][0])
    assert out["eligible"] == fresh["eligible"]
    assert tree(real_root) == before
    assert not missing.exists()


def test_t28_named_snapshot_wins_over_current_and_the_trace_names_the_one_used(tmp_path, catalogue_copy):
    def lower_rating(data):
        entry(data, "dijkstra")["characteristics"]["performance"] = 1

    earlier = catalogue_copy(lower_rating)
    root = published_build(earlier, tmp_path / "snapshot")
    earlier_folder = folder(root)
    assert earlier_folder.name == catalogue_hash(earlier)
    published_build(REAL, root)
    current_folder = folder(root)
    assert current_folder != earlier_folder

    from_current = answered(KEPT, root, REAL)
    assert Path(from_current["snapshot"]).name == current_folder.name
    assert candidate(from_current, "dijkstra")["score"] == 1.0

    from_named = answered(KEPT, root, earlier, "--snapshot", earlier_folder)
    assert Path(from_named["snapshot"]).name == earlier_folder.name
    assert candidate(from_named, "dijkstra")["score"] == 0.2
    assert from_named["warnings"] == []


def test_t28_a_named_snapshot_is_itself_checked_for_staleness(tmp_path, catalogue_copy):
    def lower_rating(data):
        entry(data, "dijkstra")["characteristics"]["performance"] = 1

    earlier = catalogue_copy(lower_rating)
    root = published_build(earlier, tmp_path / "snapshot")
    out = answered(KEPT, root, REAL, "--snapshot", folder(root))
    assert_stale_warning(out, catalogue_hash(earlier), catalogue_hash(REAL))


def test_t28_a_named_snapshot_that_is_absent_is_an_error_with_no_fallback_to_current(real_root, tmp_path):
    code, out = select(KEPT, real_root, REAL, "--snapshot", tmp_path / "no_such_folder")
    assert code == 2
    assert out["outcome"] == "snapshot_error"
    assert_no_candidates(out)


def empty_scripts(tmp_path):
    scripts = tmp_path / "empty_scripts"
    scripts.mkdir()
    return {"CREATE_CONTRACT_SCRIPTS": str(scripts)}


def test_t30_an_empty_scripts_folder_gives_rules_unavailable_while_find_still_works(real_root, tmp_path):
    env = empty_scripts(tmp_path)
    code, out = select(KEPT, real_root, env=env)
    assert code == 2
    assert out["outcome"] == "rules_unavailable"
    assert_no_candidates(out)

    code, found = run("find", "--text", "shortest path", "--catalogue", REAL, "--snapshot-root", real_root, env=env)
    assert code == 0
    assert found["outcome"] == "hits"
    assert SSSP_NONNEG in ids(found["hits"])


def test_t30_rules_unavailable_is_decided_after_framework_request_snapshot_and_gap_outcomes(real_root, tmp_path):
    env = empty_scripts(tmp_path)
    framework = {"id": "f", "summary": "s", "framework": True, "framework_reason": "r", "sources": [],
                 "pinned_version": "1"}
    assert select(framework, real_root, env=env)[1]["outcome"] == "not_selected"
    assert select(request_for(problem=SSSP_NONNEG, bogus_field=1), real_root, env=env)[1]["outcome"] == "request_error"
    assert select(KEPT, tmp_path / "absent", env=env)[1]["outcome"] == "snapshot_error"
    assert select(request_for(problem=UNKNOWN_ID), real_root, env=env)[1]["outcome"] == "knowledge_gap"
