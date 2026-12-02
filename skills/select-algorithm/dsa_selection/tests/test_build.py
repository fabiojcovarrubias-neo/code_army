"""CC-8 builder rows T-1 to T-4: snapshot shape, logical hash, rejection report, cascade."""
import hashlib
import json
import time

import pyarrow.parquet as pq

from build_support import (ARTIFACTS, BP, BP_C, C_A, COLUMNS, CONCEPTS, PC, PC_BP, TABLES, USES,
                           assert_every_record_accounted_for, concept_row, entry, folder,
                           library_links, manifest, membership, parsed, published_build, report,
                           report_row)
from conftest import REAL, table


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def test_t01_folder_name_and_current_are_the_catalogue_sha256(real_root):
    expected = hashlib.sha256(REAL.read_bytes()).hexdigest()
    assert (real_root / "current").read_text(encoding="utf-8").strip() == expected
    assert (real_root / expected).is_dir()
    assert manifest(real_root)["catalogue_hash"] == expected


def test_t01_eight_tables_with_pinned_columns_plus_report_and_manifest(real_root):
    names = {p.name for p in folder(real_root).iterdir()}
    assert names >= {f"{name}.parquet" for name in TABLES} | {"rejection_report.json", "manifest.json"}
    assert len([n for n in names if n.endswith(".parquet")]) == 8
    for name, columns in COLUMNS.items():
        assert columns <= set(pq.read_schema(folder(real_root) / f"{name}.parquet").names), name


def test_t01_manifest_records_counts_hash_version_and_timestamp(real_root):
    recorded = manifest(real_root)
    assert recorded["schema_version"]
    assert recorded["build_timestamp"]
    assert len(recorded["logical_hash"]) == 64
    assert recorded["row_counts"] == {name: len(table(real_root, name)) for name in TABLES}


def test_t01_one_concept_row_per_valid_entry_and_one_class_row_per_class(real_root, real_catalogue):
    classes = {c["id"] for c in real_catalogue["classes"]}
    valid = [e["id"] for e in real_catalogue["entries"]
             if e.get("id") and e.get("name") and e.get("kind") and e.get("problem_class") in classes]
    assert sorted(r["dsa_concept_id"] for r in table(real_root, CONCEPTS)) == sorted(valid)
    assert sorted(r["problem_class_id"] for r in table(real_root, PC)) == sorted(classes)


def test_t01_catalogue_record_json_is_the_whole_entry_with_original_kind(real_root, real_catalogue):
    by_id = {e["id"]: e for e in real_catalogue["entries"]}
    for row in table(real_root, CONCEPTS):
        assert json.loads(row["catalogue_record_json"]) == by_id[row["dsa_concept_id"]]
    assert json.loads(concept_row(real_root, "react")["catalogue_record_json"])["kind"] == "algorithm"
    assert concept_row(real_root, "dijkstra")["catalogue_record_json"] == canonical(entry(real_catalogue, "dijkstra"))


def test_t01_properties_the_catalogue_lacks_hold_unknown(real_root):
    assert all(r["pseudocode"] == "UNKNOWN" for r in table(real_root, CONCEPTS))
    for name in (PC, BP, CONCEPTS):
        assert all(r["created_at"] == "UNKNOWN" and r["updated_at"] == "UNKNOWN"
                   for r in table(real_root, name)), name


def test_t01_artifact_records_urls_as_unchecked(real_root, real_catalogue):
    rows = table(real_root, ARTIFACTS)
    assert rows
    assert all(r["url_verification_status"] == "unchecked" for r in rows)
    for row in rows:
        assert json.loads(row["catalogue_record_json"]) == real_catalogue["libraries"][row["software_artifact_id"]]


def test_t01_class_row_keeps_operations_with_aliases_and_recorded_names(real_root, real_catalogue):
    rows = {r["problem_class_id"]: r for r in table(real_root, PC)}
    operations = parsed(rows["ds_dictionary"]["operations_json"])
    assert "find" in operations["search"]["aliases"]
    for class_id, row in rows.items():
        recorded = {cost["operation"] for e in real_catalogue["entries"] if e["problem_class"] == class_id
                    for cost in e.get("costs") or [] if cost.get("operation")}
        assert set(parsed(row["recorded_operations_json"])) >= recorded, class_id


def test_t01_second_build_of_a_changed_catalogue_moves_current(tmp_path, catalogue_copy):
    root = tmp_path / "snapshot"
    published_build(REAL, root)
    first = (root / "current").read_text(encoding="utf-8").strip()

    def change(data):
        data["entries"][0]["summary"] += " changed"

    changed = catalogue_copy(change)
    published_build(changed, root)
    second = (root / "current").read_text(encoding="utf-8").strip()
    assert second == hashlib.sha256(changed.read_bytes()).hexdigest()
    assert second != first
    assert (root / first).is_dir()


def test_t02_equal_logical_hash_and_differing_timestamps(tmp_path, real_root):
    time.sleep(1.1)  # past one second, so a timestamp of whole seconds still differs (plan Task 3)
    other = published_build(REAL, tmp_path / "other")
    assert manifest(other)["logical_hash"] == manifest(real_root)["logical_hash"]
    assert manifest(other)["build_timestamp"] != manifest(real_root)["build_timestamp"]


def test_t02_changing_one_summary_changes_the_logical_hash(tmp_path, real_root, catalogue_copy):
    def change(data):
        entry(data, "dijkstra")["summary"] += " changed"

    changed = published_build(catalogue_copy(change), tmp_path / "changed")
    assert manifest(changed)["logical_hash"] != manifest(real_root)["logical_hash"]


def test_t03_entry_with_no_name_is_reported_with_every_edge_touching_it(tmp_path, real_catalogue, catalogue_copy):
    def change(data):
        del entry(data, "dijkstra")["name"]

    root = published_build(catalogue_copy(change), tmp_path / "snapshot")
    row = report_row(root, "entry", "dijkstra")
    assert row["reason"] == "missing_field:name"

    dijkstra = entry(real_catalogue, "dijkstra")
    edges = {(e["table"], e["from"], e["to"]) for e in row["edges"]}
    users = [e["id"] for e in real_catalogue["entries"] if "dijkstra" in e["relations"]["uses"]]
    assert users
    for used in dijkstra["relations"]["uses"]:
        assert (USES, "dijkstra", used) in edges
    for user in users:
        assert (USES, user, "dijkstra") in edges
    for item in dijkstra["implementations"]:
        assert (C_A, "dijkstra", item["library_id"]) in edges
    for problem in dijkstra["solves"]:
        assert any(t == BP_C and f.startswith(problem) and d == "dijkstra" for t, f, d in edges), problem

    published = {r["dsa_concept_id"] for r in table(root, CONCEPTS)}
    assert published == {e["id"] for e in real_catalogue["entries"]} - {"dijkstra"}
    assert not [r for r in table(root, BP_C) if r["dsa_concept_id"] == "dijkstra"]
    assert not [r for r in table(root, C_A) if r["dsa_concept_id"] == "dijkstra"]
    assert not [r for r in table(root, USES) if "dijkstra" in (r["dsa_concept_id"], r["used_dsa_concept_id"])]


def test_t03_each_invalid_record_kind_has_a_report_row_and_coverage_holds(tmp_path, real_catalogue, catalogue_copy):
    library = entry(real_catalogue, "dijkstra")["implementations"][0]["library_id"]

    def change(data):
        entry(data, "maximum-subarray-sum")["kind"] = "not-a-kind"
        del data["vocab"]["problems"]["cycle-detection-directed"]["definition"]
        del data["libraries"][library]["ecosystem"]

    path = catalogue_copy(change)
    root = published_build(path, tmp_path / "snapshot")
    assert report_row(root, "entry", "maximum-subarray-sum")["reason"] == "out_of_vocabulary:kind"
    assert report_row(root, "problem", "cycle-detection-directed")["reason"] == "missing_field:definition"
    library_row = report_row(root, "library", library)
    assert library_row["reason"] == "missing_field:ecosystem"
    assert (C_A, "dijkstra", library) in {(e["table"], e["from"], e["to"]) for e in library_row["edges"]}
    assert library not in {r["software_artifact_id"] for r in table(root, C_A)}
    assert "dijkstra" in {r["dsa_concept_id"] for r in table(root, CONCEPTS)}
    assert_every_record_accounted_for(root, json.loads(path.read_text(encoding="utf-8")))


def test_t03_real_catalogue_every_record_is_published_or_reported(real_root, real_catalogue):
    assert_every_record_accounted_for(real_root, real_catalogue)


def test_t03_entry_with_no_id_is_reported_by_section_and_position(tmp_path, real_catalogue, catalogue_copy):
    referenced = {name for e in real_catalogue["entries"] for names in e["relations"].values() for name in names}
    position, target = next((i, e["id"]) for i, e in enumerate(real_catalogue["entries"]) if e["id"] not in referenced)

    def change(data):
        del data["entries"][position]["id"]

    root = published_build(catalogue_copy(change), tmp_path / "snapshot")
    rows = [r for r in report(root) if r["kind"] == "entry" and r["id"] is None]
    assert len(rows) == 1
    assert rows[0]["section"] == "entries"
    assert rows[0]["position"] == position
    assert rows[0]["reason"] == "missing_field:id"
    assert target not in {r["dsa_concept_id"] for r in table(root, CONCEPTS)}


def exclusive_library_class(catalogue):
    """First class with problems holding every entry linked to some library, from the raw JSON."""
    class_of = {e["id"]: e["problem_class"] for e in catalogue["entries"]}
    with_problems = {p["class"] for p in catalogue["vocab"]["problems"].values()}
    implemented, native, rejected = library_links(catalogue)
    for library in catalogue["libraries"]:
        users = implemented.get(library, set()) | native.get(library, set()) | rejected.get(library, set())
        classes = {class_of[u] for u in users}
        if len(classes) == 1 and classes <= with_problems:
            return classes.pop(), library
    raise AssertionError("catalogue has no library exclusive to one class")


def test_t04_class_with_no_label_cascades_and_no_published_row_names_it(tmp_path, real_catalogue, catalogue_copy):
    class_id, library = exclusive_library_class(real_catalogue)
    class_entries = {e["id"] for e in real_catalogue["entries"] if e["problem_class"] == class_id}
    class_problems = {p for p, r in real_catalogue["vocab"]["problems"].items() if r["class"] == class_id}
    survivor = next(e["id"] for e in real_catalogue["entries"] if e["problem_class"] != class_id)
    problem = sorted(class_problems)[0]

    def change(data):
        next(c for c in data["classes"] if c["id"] == class_id).pop("label")
        entry(data, survivor)["solves"] = [problem]  # surviving class, its only problem is rejected

    root = published_build(catalogue_copy(change), tmp_path / "snapshot")
    assert report_row(root, "class", class_id)["reason"] == "missing_field:label"
    for problem_id in class_problems:
        assert class_id in report_row(root, "problem", problem_id)["reason"]
    for entry_id in class_entries:
        assert class_id in report_row(root, "entry", entry_id)["reason"]
    assert report_row(root, "library", library)["reason"] == "no_link"
    assert library not in {r["software_artifact_id"] for r in table(root, ARTIFACTS)}

    assert class_id not in {r["problem_class_id"] for r in table(root, PC)}
    assert class_id not in {r["problem_class_id"] for r in table(root, PC_BP)}
    assert not class_entries & {r["dsa_concept_id"] for r in table(root, CONCEPTS)}
    assert not class_problems & {r["problem_id"] for r in table(root, BP)}
    assert not class_entries & set(membership(root))
    assert set(membership(root)[survivor]) == {f"{survivor}:behaviour"}


def test_t04_problem_with_no_definition_gives_its_surviving_concept_its_own_pattern(tmp_path, real_catalogue, catalogue_copy):
    solvers = {}
    for e in real_catalogue["entries"]:
        for problem in e.get("solves") or []:
            solvers.setdefault(problem, []).append(e)
    problem, concept = next((p, s[0]) for p, s in solvers.items() if len(s) == 1 and len(s[0]["solves"]) == 1)

    def change(data):
        del data["vocab"]["problems"][problem]["definition"]

    root = published_build(catalogue_copy(change), tmp_path / "snapshot")
    assert report_row(root, "problem", problem)["reason"] == "missing_field:definition"
    own = f"{concept['id']}:behaviour"
    assert set(membership(root)[concept["id"]]) == {own}
    row = next(r for r in table(root, BP) if r["behavioral_pattern_id"] == own)
    assert concept["inputs"] in row["description"] and concept["outputs"] in row["description"]
    links = [r for r in table(root, PC_BP) if r["behavioral_pattern_id"] == own]
    assert [r["problem_class_id"] for r in links] == [concept["problem_class"]]
