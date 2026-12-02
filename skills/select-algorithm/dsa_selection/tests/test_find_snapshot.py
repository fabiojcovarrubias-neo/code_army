"""CC-8 row T-11, the snapshot and staleness behaviours of `dsa.py find` (seam S-2).

Expected values come from EDGE-3 (CQ-13.1 to CQ-13.3), CC-10 "Outcomes" and "Staleness" (SHA-256 of
the catalogue's bytes) and the `--snapshot` clause of the Testing Decisions. The output key
`warnings` is the existing `find` output; warning prose is not asserted, only its kind and hashes.
"""
import hashlib
import re

from build_support import entry, folder, published_build, tree
from conftest import REAL, run

KNOWN_WORD = "dictionary"
NO_HIT_TEXT = "teleport quantum"


def find(text, root, catalogue, *extra):
    return run("find", "--text", text, "--catalogue", catalogue, "--snapshot-root", root, *extra)


def catalogue_hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def is_staleness_unknown(warning):
    return "staleness unknown" in warning.lower().replace("_", " ")


def assert_stale_warning(out, built_hash, current_hash):
    assert len(out["warnings"]) == 1
    warning = out["warnings"][0]
    assert not is_staleness_unknown(warning)
    assert built_hash in warning and current_hash in warning
    assert built_hash != current_hash


def whitespace_changed_copy(tmp_path):
    changed = tmp_path / "whitespace_changed.json"
    changed.write_bytes(REAL.read_bytes() + b" \n")
    return changed


def test_t11_no_snapshot_is_a_typed_error_telling_the_caller_to_run_the_builder(tmp_path):
    root = tmp_path / "absent"
    code, out = find(KNOWN_WORD, root, REAL)
    assert code == 2
    assert out["outcome"] == "snapshot_error"
    assert out["outcome"] != "knowledge_gap"
    assert not out.get("hits")
    assert re.search(r"\bbuild\b", out["reason"].lower())
    assert not root.exists()


def test_t11_a_named_snapshot_that_is_absent_is_an_error_and_does_not_fall_back_to_current(real_root, tmp_path):
    code, out = find(KNOWN_WORD, real_root, REAL, "--snapshot", tmp_path / "no_such_folder")
    assert code == 2
    assert out["outcome"] == "snapshot_error"
    assert not out.get("hits")


def test_t11_an_unchanged_catalogue_gives_no_warning(real_root):
    code, out = find(KNOWN_WORD, real_root, REAL)
    assert code == 0
    assert out["outcome"] == "hits"
    assert out["warnings"] == []


def test_t11_a_whitespace_only_catalogue_change_answers_with_a_stale_warning_naming_both_hashes(real_root, tmp_path):
    changed = whitespace_changed_copy(tmp_path)
    before = tree(real_root)
    code, out = find(KNOWN_WORD, real_root, changed)
    assert code == 0
    assert out["outcome"] == "hits" and out["hits"]
    assert_stale_warning(out, catalogue_hash(REAL), catalogue_hash(changed))
    assert tree(real_root) == before


def test_t11_a_knowledge_gap_on_a_stale_snapshot_still_carries_the_stale_warning(real_root, tmp_path):
    changed = whitespace_changed_copy(tmp_path)
    code, out = find(NO_HIT_TEXT, real_root, changed)
    assert code == 0
    assert out["outcome"] == "knowledge_gap"
    assert_stale_warning(out, catalogue_hash(REAL), catalogue_hash(changed))


def test_t11_an_unreadable_catalogue_answers_with_a_staleness_unknown_warning(real_root, tmp_path):
    before = tree(real_root)
    code, out = find(KNOWN_WORD, real_root, tmp_path / "no_such_catalogue.json")
    assert code == 0
    assert out["outcome"] == "hits" and out["hits"]
    assert len(out["warnings"]) == 1
    assert is_staleness_unknown(out["warnings"][0])
    assert tree(real_root) == before


def test_t11_named_snapshot_wins_over_current_and_is_checked_for_staleness(tmp_path, catalogue_copy):
    alias = "zorblatt"
    earlier = catalogue_copy(lambda data: entry(data, "master-theorem")["aliases"].append(alias))
    root = published_build(earlier, tmp_path / "snapshot")
    earlier_folder = folder(root)
    assert earlier_folder.name == catalogue_hash(earlier)
    published_build(REAL, root)
    assert folder(root) != earlier_folder

    code, from_current = find(alias, root, REAL)
    assert code == 0
    assert from_current["outcome"] == "knowledge_gap"

    code, from_named = find(alias, root, earlier, "--snapshot", earlier_folder)
    assert code == 0
    assert [hit["id"] for hit in from_named["hits"]] == ["master-theorem:behaviour"]
    assert from_named["warnings"] == []

    code, stale_named = find(alias, root, REAL, "--snapshot", earlier_folder)
    assert code == 0
    assert [hit["id"] for hit in stale_named["hits"]] == ["master-theorem:behaviour"]
    assert_stale_warning(stale_named, catalogue_hash(earlier), catalogue_hash(REAL))
