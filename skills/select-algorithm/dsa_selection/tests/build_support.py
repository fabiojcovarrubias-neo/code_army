"""Read-side helpers for the builder proofs: pinned names and raw-catalogue counts.

Everything here reads the published files or the raw catalogue JSON, never the tool's code.
"""
import copy
import json
import shutil
from pathlib import Path

from conftest import run, table

PC = "problem_classes"
BP = "behavioral_patterns"
CONCEPTS = "dsa_concepts"
ARTIFACTS = "software_artifacts"
PC_BP = "problem_class_behavioral_patterns"
BP_C = "behavioral_pattern_dsa_concepts"
C_A = "dsa_concept_software_artifacts"
USES = "dsa_concept_uses"

# Ontology 17.3 columns, with the additions and replacements of CC-10 and CC-12.
COLUMNS = {
    PC: {"problem_class_id", "name", "description", "input_structure_json", "objective_json",
         "workload_dimensions_json", "quality_constraints_json", "created_at", "updated_at",
         "record_version", "operations_json", "recorded_operations_json"},
    BP: {"behavioral_pattern_id", "name", "description", "required_operations_json",
         "semantic_invariants_json", "state_and_execution_model_json", "quality_attributes_json",
         "acceptance_tests_json", "created_at", "updated_at", "record_version", "problem_id",
         "aliases_json"},
    CONCEPTS: {"dsa_concept_id", "name", "concept_type", "description", "pseudocode",
               "preconditions_json", "postconditions_json", "invariants_json",
               "time_complexity_json", "space_complexity_json", "implementation_complexity",
               "anti_patterns_json", "capabilities_json", "evidence_ids_json", "created_at",
               "updated_at", "record_version", "catalogue_record_json", "strengths_catalog",
               "weaknesses_catalog", "strengths_repo", "weaknesses_repo"},
    ARTIFACTS: {"software_artifact_id", "name", "artifact_type", "language", "package_name",
                "repository_url", "documentation_url", "version", "release_date",
                "supported_runtime_json", "api_and_capabilities_json",
                "installation_and_deployment_json", "known_limitations_json",
                "repository_evidence_json", "developer_forum_evidence_json", "last_verified_at",
                "record_version", "catalogue_record_json", "url_verification_status"},
    PC_BP: {"problem_class_id", "behavioral_pattern_id"},
    BP_C: {"behavioral_pattern_id", "dsa_concept_id", "support_mode", "modes_json",
           "applicability_status", "preconditions_json", "limitations_json",
           "complexity_profile_json", "evidence_ids_json", "source_updated_at", "record_version"},
    C_A: {"dsa_concept_id", "software_artifact_id", "status", "reason"},
    USES: {"dsa_concept_id", "used_dsa_concept_id"},
}
TABLES = tuple(COLUMNS)

AGENTIC_CLASSES = {"agent_control", "agent_infrastructure", "agent_memory",
                   "llm_program_optimization", "retrieval_rag"}
KIND_TO_TYPE = {"algorithm": "ALGORITHM", "data_structure": "DATA_STRUCTURE",
                "technique": "TECHNIQUE", "paradigm": "PARADIGM"}
EXACTNESS_TO_SUPPORT = {"exact": "EXACT", "approx_factor": "APPROXIMATE",
                        "approx_scheme": "APPROXIMATE", "probabilistic_answer": "APPROXIMATE",
                        "heuristic": "HEURISTIC", "not_applicable": "NOT_APPLICABLE"}


def build(catalogue, root):
    return run("build", "--catalogue", catalogue, "--snapshot-root", root)


def published_build(catalogue, root):
    code, out = build(catalogue, root)
    assert code == 0
    assert out["outcome"] == "published"
    return root


def folder(root):
    return Path(root) / (Path(root) / "current").read_text(encoding="utf-8").strip()


def manifest(root):
    return json.loads((folder(root) / "manifest.json").read_text(encoding="utf-8"))


def report(root):
    """Rows of rejection_report.json: kind, id, reason, edges (and section, position with no id)."""
    return json.loads((folder(root) / "rejection_report.json").read_text(encoding="utf-8"))["records"]


def report_row(root, kind, record_id):
    rows = [r for r in report(root) if r["kind"] == kind and r["id"] == record_id]
    assert len(rows) == 1, (kind, record_id, rows)
    return rows[0]


def tree(root):
    """Every path under root, with file bytes, so any change at all shows as an inequality."""
    root = Path(root)
    return {p.relative_to(root).as_posix(): (p.read_bytes() if p.is_file() else None)
            for p in sorted(root.rglob("*"))}


def copied_root(real_root, tmp_path):
    target = tmp_path / "published" / "snapshot"
    shutil.copytree(real_root, target)
    return target


def parsed(value):
    """A JSON-holding column may be a JSON string or a nested Parquet value; a null stays None."""
    return json.loads(value) if isinstance(value, str) else value


def entry(catalogue, entry_id):
    return next(e for e in catalogue["entries"] if e["id"] == entry_id)


def concept_row(root, concept_id):
    rows = [r for r in table(root, CONCEPTS) if r["dsa_concept_id"] == concept_id]
    assert len(rows) == 1, (concept_id, rows)
    return rows[0]


def membership(root):
    """{concept id: {pattern id: support_mode}} from the SUPPORTED_BY table."""
    links = {}
    for row in table(root, BP_C):
        links.setdefault(row["dsa_concept_id"], {})[row["behavioral_pattern_id"]] = row["support_mode"]
    return links


def library_links(catalogue):
    """Raw counts, independent of the tool: {library id: entry ids} per link kind."""
    implemented, native, rejected = {}, {}, {}
    for e in catalogue["entries"]:
        for item in e.get("implementations") or []:
            implemented.setdefault(item["library_id"], set()).add(e["id"])
        for item in e.get("native_implementations") or []:
            native.setdefault(item["library_id"], set()).add(e["id"])
        for item in e.get("rejected") or []:
            if item["library"] in catalogue["libraries"]:
                rejected.setdefault(item["library"], set()).add(e["id"])
    return implemented, native, rejected


def no_link_libraries(catalogue):
    implemented, native, rejected = library_links(catalogue)
    return {lib for lib in catalogue["libraries"]
            if lib not in implemented and lib not in native and lib not in rejected}


def raw_uses(catalogue):
    return [(e["id"], used) for e in catalogue["entries"]
            for used in (e.get("relations") or {}).get("uses") or []]


def raw_ids(catalogue):
    return {"class": {c["id"] for c in catalogue["classes"]},
            "problem": set(catalogue["vocab"]["problems"]),
            "entry": {e["id"] for e in catalogue["entries"] if e.get("id")},
            "library": set(catalogue["libraries"])}


def published_ids(root):
    return {"class": {r["problem_class_id"] for r in table(root, PC)},
            "problem": {r["problem_id"] for r in table(root, BP)
                        if not r["behavioral_pattern_id"].endswith(":behaviour")},
            "entry": {r["dsa_concept_id"] for r in table(root, CONCEPTS)},
            "library": {r["software_artifact_id"] for r in table(root, ARTIFACTS)}}


def assert_every_record_accounted_for(root, catalogue):
    """Ids in tables plus report equal ids in the raw JSON, per kind, with no id in both."""
    published = published_ids(root)
    for kind, expected in raw_ids(catalogue).items():
        reported = {r["id"] for r in report(root) if r["kind"] == kind and r["id"] is not None}
        assert published[kind] | reported == expected, kind
        assert not published[kind] & reported, kind


def added_concept(data, concept_id, exactness, modes, solves):
    """Add one valid entry shaped from dijkstra, with no relations; exactness None means absent."""
    new = copy.deepcopy(entry(data, "dijkstra"))
    new.update(id=concept_id, name=concept_id, modes=modes, solves=solves, exactness=exactness,
               rejected=[], native_implementations=[])
    new["relations"] = {key: [] for key in new["relations"]}
    if exactness is None:
        del new["exactness"]
    data["entries"].append(new)
    return new
