"""CC-8 builder rows T-7 to T-10: concept types, claim provenance, pattern splits, connections."""
from build_support import (AGENTIC_CLASSES, ARTIFACTS, BP, BP_C, C_A, CONCEPTS, EXACTNESS_TO_SUPPORT,
                           KIND_TO_TYPE, PC, PC_BP, USES, added_concept, concept_row, entry, library_links,
                           membership, no_link_libraries, parsed, published_build, raw_uses, report, report_row)
from conftest import table

PINNED_NO_LINK_LIBRARIES = 23  # measured on the unchanged catalogue, 2026-10-30 (plan Task 13)
PINNED_USES_EDGES = 843


def test_t07_named_entries_have_their_concept_type(real_root):
    expected = {"react": "AGENTIC_METHOD", "dijkstra": "ALGORITHM", "static-array": "DATA_STRUCTURE",
                "word-ram-model": "TECHNIQUE", "divide-and-conquer": "PARADIGM"}
    for concept_id, concept_type in expected.items():
        assert concept_row(real_root, concept_id)["concept_type"] == concept_type, concept_id


def test_t07_every_entry_follows_the_mapping_counted_from_raw_json(real_root, real_catalogue):
    types = {r["dsa_concept_id"]: r["concept_type"] for r in table(real_root, CONCEPTS)}
    seen_agentic = set()
    for e in real_catalogue["entries"]:
        if e["problem_class"] in AGENTIC_CLASSES:
            seen_agentic.add(e["problem_class"])
            assert types[e["id"]] == "AGENTIC_METHOD", e["id"]
        else:
            assert types[e["id"]] == KIND_TO_TYPE[e["kind"]], e["id"]
    assert seen_agentic == AGENTIC_CLASSES


def test_t07_analysis_technique_stays_out_of_agentic_method(real_root, real_catalogue):
    types = {r["dsa_concept_id"]: r["concept_type"] for r in table(real_root, CONCEPTS)}
    members = [e["id"] for e in real_catalogue["entries"] if e["problem_class"] == "analysis_technique"]
    assert members
    assert all(types[m] != "AGENTIC_METHOD" for m in members)


def test_t08_catalogue_claims_are_marked_unverified_and_repo_fields_empty(real_root, real_catalogue):
    row = concept_row(real_root, "dijkstra")
    raw = entry(real_catalogue, "dijkstra")
    assert parsed(row["strengths_catalog"]) == [{"claim": c, "verification": "unverified"} for c in raw["strengths"]]
    assert parsed(row["weaknesses_catalog"]) == [{"claim": c, "verification": "unverified"} for c in raw["weaknesses"]]
    assert parsed(row["strengths_repo"]) == []
    assert parsed(row["weaknesses_repo"]) == []


def test_t08_every_concept_keeps_catalogue_claims_out_of_repo_fields(real_root, real_catalogue):
    raw = {e["id"]: e for e in real_catalogue["entries"]}
    rows = table(real_root, CONCEPTS)
    assert not {"strengths_json", "weaknesses_json"} & set(rows[0])
    for row in rows:
        claims = parsed(row["strengths_catalog"])
        assert [c["claim"] for c in claims] == raw[row["dsa_concept_id"]]["strengths"]
        assert {c["verification"] for c in claims} <= {"unverified"}
        assert parsed(row["strengths_repo"]) == [] and parsed(row["weaknesses_repo"]) == []


SPLIT_PROBLEMS = {"t9-p": "both splits", "t9-q": "not_applicable beside exact only",
                  "t9-r": "online beside offline", "t9-s": "family with both modes"}


def splits_catalogue(data):
    for problem, purpose in SPLIT_PROBLEMS.items():
        data["vocab"]["problems"][problem] = {"class": "graph_paths", "definition": f"proof problem: {purpose}"}
    rows = [("x-stream", "exact", ["streaming"], "t9-p"), ("x-off", "exact", ["offline"], "t9-p"),
            ("x-dual", "exact", ["streaming", "offline"], "t9-p"), ("x-parallel", "exact", ["parallel"], "t9-p"),
            ("x-nomode", "exact", [], "t9-p"), ("h-off", "heuristic", ["offline"], "t9-p"),
            ("f-off", "approx_factor", ["offline"], "t9-p"), ("sc-off", "approx_scheme", ["offline"], "t9-p"),
            ("pa-off", "probabilistic_answer", ["offline"], "t9-p"), ("na-off", "not_applicable", ["offline"], "t9-p"),
            ("u-off", None, ["offline"], "t9-p"),
            ("q-x", "exact", ["offline"], "t9-q"), ("q-na", "not_applicable", ["offline"], "t9-q"),
            ("r-on", "exact", ["online"], "t9-r"), ("r-off", "exact", ["offline"], "t9-r"),
            ("s-x", "exact", ["offline"], "t9-s"), ("s-st", "heuristic", ["streaming"], "t9-s"),
            ("s-off", "heuristic", ["offline"], "t9-s")]
    for concept_id, exactness, modes, problem in rows:
        added_concept(data, concept_id, exactness, modes, [problem])


def split_root(tmp_path, catalogue_copy):
    return published_build(catalogue_copy(splits_catalogue), tmp_path / "snapshot")


def test_t09_split_yields_exactly_the_literal_pattern_ids(tmp_path, catalogue_copy):
    root = split_root(tmp_path, catalogue_copy)
    patterns = {r["behavioral_pattern_id"]: r for r in table(root, BP)}

    def of(problem):
        return {p for p in patterns if p == problem or p.startswith(f"{problem}:")}

    assert of("t9-p") == {"t9-p:exact:streaming", "t9-p:exact:batch", "t9-p:approximate"}
    assert of("t9-q") == {"t9-q"}
    assert of("t9-r") == {"t9-r:streaming", "t9-r:batch"}
    assert of("t9-s") == {"t9-s:exact", "t9-s:approximate:streaming", "t9-s:approximate:batch"}
    assert all(patterns[p]["problem_id"] == "t9-p" for p in of("t9-p"))
    assert all("proof problem: both splits" in patterns[p]["description"] for p in of("t9-p"))
    owner = {r["behavioral_pattern_id"]: r["problem_class_id"] for r in table(root, PC_BP)}
    assert all(owner[p] == "graph_paths" for p in of("t9-p") | of("t9-q") | of("t9-r") | of("t9-s"))


def test_t09_split_pattern_name_carries_its_family_and_mode_words(tmp_path, catalogue_copy):
    names = {r["behavioral_pattern_id"]: r["name"].lower() for r in table(split_root(tmp_path, catalogue_copy), BP)}
    for pattern, words in {"t9-p:exact:streaming": ("exact", "streaming"), "t9-p:exact:batch": ("exact", "batch"),
                           "t9-p:approximate": ("approximate",), "t9-r:streaming": ("streaming",),
                           "t9-r:batch": ("batch",), "t9-s:approximate:batch": ("approximate", "batch")}.items():
        assert all(word in names[pattern] for word in words), pattern


def test_t09_concepts_land_in_their_patterns_with_their_support_mode(tmp_path, catalogue_copy):
    links = membership(split_root(tmp_path, catalogue_copy))
    assert links["x-stream"] == {"t9-p:exact:streaming": "EXACT"}
    assert links["x-off"] == {"t9-p:exact:batch": "EXACT"}
    assert links["x-dual"] == {"t9-p:exact:streaming": "EXACT", "t9-p:exact:batch": "EXACT"}
    assert links["x-nomode"] == {"t9-p:exact:batch": "EXACT"}
    assert links["h-off"] == {"t9-p:approximate": "HEURISTIC"}
    assert links["f-off"] == {"t9-p:approximate": "APPROXIMATE"}
    assert links["sc-off"] == {"t9-p:approximate": "APPROXIMATE"}
    assert links["pa-off"] == {"t9-p:approximate": "APPROXIMATE"}
    assert links["na-off"] == {"t9-p:exact:batch": "NOT_APPLICABLE", "t9-p:approximate": "NOT_APPLICABLE"}
    assert links["u-off"] == {"t9-p:exact:batch": "UNKNOWN", "t9-p:approximate": "UNKNOWN"}
    assert links["q-x"] == {"t9-q": "EXACT"}
    assert links["q-na"] == {"t9-q": "NOT_APPLICABLE"}
    assert links["r-on"] == {"t9-r:streaming": "EXACT"}
    assert links["r-off"] == {"t9-r:batch": "EXACT"}
    assert links["s-x"] == {"t9-s:exact": "EXACT"}
    assert links["s-st"] == {"t9-s:approximate:streaming": "HEURISTIC"}
    assert links["s-off"] == {"t9-s:approximate:batch": "HEURISTIC"}


def test_t09_parallel_only_concept_is_in_batch_with_parallel_an_edge_property(tmp_path, catalogue_copy):
    root = split_root(tmp_path, catalogue_copy)
    assert membership(root)["x-parallel"] == {"t9-p:exact:batch": "EXACT"}
    edge = next(r for r in table(root, BP_C) if r["dsa_concept_id"] == "x-parallel")
    assert parsed(edge["modes_json"]) == ["parallel"]
    assert not [r for r in table(root, BP) if "parallel" in r["behavioral_pattern_id"].split(":")[1:]]


def test_t09_support_mode_follows_exactness_across_the_real_catalogue(real_root, real_catalogue):
    raw = {e["id"]: e["exactness"] for e in real_catalogue["entries"]}
    for row in table(real_root, BP_C):
        assert row["support_mode"] == EXACTNESS_TO_SUPPORT[raw[row["dsa_concept_id"]]], row["dsa_concept_id"]


def test_t10_every_concept_has_supported_by_and_a_path_to_a_class(real_root):
    classes = {r["problem_class_id"] for r in table(real_root, PC)}
    class_of_pattern = {r["behavioral_pattern_id"]: r["problem_class_id"] for r in table(real_root, PC_BP)}
    links = membership(real_root)
    for row in table(real_root, CONCEPTS):
        patterns = links.get(row["dsa_concept_id"])
        assert patterns, row["dsa_concept_id"]
        assert all(class_of_pattern[p] in classes for p in patterns), row["dsa_concept_id"]


def test_t10_every_published_artifact_has_an_edge(real_root):
    linked = {r["software_artifact_id"] for r in table(real_root, C_A)}
    assert {r["software_artifact_id"] for r in table(real_root, ARTIFACTS)} == linked


def test_t10_entry_solving_nothing_gets_its_own_pattern(real_root, real_catalogue):
    raw = entry(real_catalogue, "master-theorem")
    row = next(r for r in table(real_root, BP) if r["behavioral_pattern_id"] == "master-theorem:behaviour")
    assert raw["inputs"] in row["description"] and raw["outputs"] in row["description"]
    assert row["name"] == raw["name"]
    assert parsed(row["aliases_json"]) == raw["aliases"]
    assert set(membership(real_root)["master-theorem"]) == {"master-theorem:behaviour"}
    owner = [r["problem_class_id"] for r in table(real_root, PC_BP)
             if r["behavioral_pattern_id"] == "master-theorem:behaviour"]
    assert owner == ["analysis_technique"]


def test_t10_no_link_libraries_are_reported_not_published(real_root, real_catalogue):
    assert report_row(real_root, "library", "crate:diesel")["reason"] == "no_link"
    assert "crate:diesel" not in {r["software_artifact_id"] for r in table(real_root, ARTIFACTS)}
    reported = {r["id"] for r in report(real_root) if r["kind"] == "library" and r["reason"] == "no_link"}
    assert reported == no_link_libraries(real_catalogue)
    assert len(reported) == PINNED_NO_LINK_LIBRARIES


def edge_rows(root):
    rows = {}
    for row in table(root, C_A):
        key = (row["dsa_concept_id"], row["software_artifact_id"])
        assert key not in rows, key
        rows[key] = row
    return rows


def test_t10_library_linked_only_through_a_native_implementation_has_an_ordinary_edge(real_root, real_catalogue):
    implemented, native, rejected = library_links(real_catalogue)
    library = next(lib for lib in native if lib not in implemented and lib not in rejected)
    assert library in {r["software_artifact_id"] for r in table(real_root, ARTIFACTS)}
    rows = edge_rows(real_root)
    for concept in native[library]:
        assert rows[(concept, library)]["status"] != "REJECTED"


def rejected_reason(catalogue, concept, library):
    return next(i["reason"] for i in entry(catalogue, concept)["rejected"] if i["library"] == library)


def test_t10_library_only_in_a_rejected_list_has_a_rejected_edge_with_its_reason(real_root, real_catalogue):
    implemented, native, rejected = library_links(real_catalogue)
    library = next(lib for lib in rejected if lib not in implemented and lib not in native)
    assert library in {r["software_artifact_id"] for r in table(real_root, ARTIFACTS)}
    rows = edge_rows(real_root)
    for concept in rejected[library]:
        assert rows[(concept, library)]["status"] == "REJECTED"
        assert rows[(concept, library)]["reason"] == rejected_reason(real_catalogue, concept, library)


def test_t10_library_implementing_a_and_rejected_by_b_has_both_rows(real_root, real_catalogue):
    implemented, _, rejected = library_links(real_catalogue)
    library = next(lib for lib in rejected if implemented.get(lib, set()) - rejected[lib])
    rows = edge_rows(real_root)
    a = sorted(implemented[library] - rejected[library])[0]
    b = sorted(rejected[library] - implemented[library])[0]
    assert rows[(a, library)]["status"] != "REJECTED"
    assert rows[(b, library)]["status"] == "REJECTED"
    assert rows[(b, library)]["reason"] == rejected_reason(real_catalogue, b, library)


def test_t10_one_row_per_concept_and_library_with_rejected_winning(tmp_path, real_catalogue, catalogue_copy):
    library = entry(real_catalogue, "dijkstra")["implementations"][0]["library_id"]

    def change(data):
        entry(data, "dijkstra")["rejected"].append({"library": library, "reason": "blocked here", "sources": []})

    rows = edge_rows(published_build(catalogue_copy(change), tmp_path / "snapshot"))
    assert rows[("dijkstra", library)]["status"] == "REJECTED"
    assert rows[("dijkstra", library)]["reason"] == "blocked here"


def test_t10_uses_rows_equal_the_raw_relations_uses(real_root, real_catalogue):
    rows = [(r["dsa_concept_id"], r["used_dsa_concept_id"]) for r in table(real_root, USES)]
    assert sorted(rows) == sorted(raw_uses(real_catalogue))
    assert len(rows) == PINNED_USES_EDGES
