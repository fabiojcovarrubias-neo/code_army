"""CC-8 builder rows T-5 and T-6: aborted builds change nothing; same-hash rebuilds."""
import copy
import hashlib
import json

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from build_support import C_A, CONCEPTS, build, concept_row, copied_root, entry, folder, published_build, tree
from conftest import REAL, table


def first_with_native(data):
    return next(e for e in data["entries"] if e.get("native_implementations"))


def dangling_uses(data):
    entry(data, "dijkstra")["relations"]["uses"].append("no-such-entry")


def dangling_other_relation(data):
    entry(data, "dijkstra")["relations"]["alternative_to"].append("no-such-entry")


def dangling_solves(data):
    entry(data, "dijkstra")["solves"].append("no-such-problem")


def dangling_implementation(data):
    entry(data, "dijkstra")["implementations"][0]["library_id"] = "pypi:no-such-library"


def dangling_native(data):
    first_with_native(data)["native_implementations"][0]["library_id"] = "crate:no-such-library"


def duplicate_entry_id(data):
    data["entries"].append(copy.deepcopy(data["entries"][0]))


def dangling_problem_class(data):
    entry(data, "dijkstra")["problem_class"] = "no-such-class"


def dangling_problem_owner(data):
    data["vocab"]["problems"]["sssp-unweighted"]["class"] = "no-such-class"


ABORTING_CHANGES = [dangling_uses, dangling_other_relation, dangling_solves, dangling_implementation,
                    dangling_native, duplicate_entry_id, dangling_problem_class, dangling_problem_owner]


def assert_aborted_and_unchanged(catalogue, root):
    before = tree(root)
    code, out = build(catalogue, root)
    assert code == 1
    assert out["outcome"] == "build_error"
    assert out["reason"]
    assert tree(root) == before


@pytest.mark.parametrize("change", ABORTING_CHANGES, ids=lambda c: c.__name__)
def test_t05_broken_catalogue_exits_1_and_changes_nothing(change, tmp_path, real_root, catalogue_copy):
    assert_aborted_and_unchanged(catalogue_copy(change), copied_root(real_root, tmp_path))


def test_t05_unparseable_catalogue_exits_1_and_changes_nothing(tmp_path, real_root):
    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")
    assert_aborted_and_unchanged(broken, copied_root(real_root, tmp_path))


def test_t05_unreadable_catalogue_exits_1_and_changes_nothing(tmp_path, real_root):
    assert_aborted_and_unchanged(tmp_path / "absent.json", copied_root(real_root, tmp_path))


def test_t05_failed_first_build_leaves_no_current_pointer(tmp_path, catalogue_copy):
    root = tmp_path / "snapshot"
    code, out = build(catalogue_copy(duplicate_entry_id), root)
    assert code == 1
    assert out["outcome"] == "build_error"
    assert not (root / "current").exists()


def test_t05_rejected_name_with_no_library_record_does_not_abort(tmp_path, catalogue_copy):
    def change(data):
        entry(data, "dijkstra")["rejected"].append(
            {"library": "pypi:no-record-at-all", "reason": "recorded nowhere", "sources": []})

    root = published_build(catalogue_copy(change), tmp_path / "snapshot")
    kept = json.loads(concept_row(root, "dijkstra")["catalogue_record_json"])["rejected"]
    assert [i["library"] for i in kept] == ["pypi:no-record-at-all"]
    assert "pypi:no-record-at-all" not in {r["software_artifact_id"] for r in table(root, C_A)}


def test_t06_rebuild_of_the_same_catalogue_leaves_the_folder_unchanged(tmp_path, real_root):
    root = copied_root(real_root, tmp_path)
    before = tree(root)
    published_build(REAL, root)
    assert tree(root) == before


def test_t06_building_a_then_b_then_a_leaves_current_on_a(tmp_path, catalogue_copy):
    def change(data):
        entry(data, "dijkstra")["summary"] += " changed"

    root = tmp_path / "snapshot"
    a_hash = hashlib.sha256(REAL.read_bytes()).hexdigest()
    published_build(REAL, root)
    other = catalogue_copy(change)
    published_build(other, root)
    assert (root / "current").read_text(encoding="utf-8").strip() == hashlib.sha256(other.read_bytes()).hexdigest()
    published_build(REAL, root)
    assert (root / "current").read_text(encoding="utf-8").strip() == a_hash


def test_t06_same_catalogue_hash_with_a_tampered_table_exits_1_and_changes_nothing(tmp_path, real_root):
    root = copied_root(real_root, tmp_path)
    path = folder(root) / f"{CONCEPTS}.parquet"
    rows = pq.read_table(path)
    names = rows.column("name").to_pylist()
    names[0] = names[0] + " tampered"
    pq.write_table(rows.set_column(rows.schema.get_field_index("name"), "name", pa.array(names)), path)
    assert_aborted_and_unchanged(REAL, root)
