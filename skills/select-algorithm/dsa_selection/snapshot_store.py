"""INTENT: the on-disk form of an ontology snapshot and the only code that writes, publishes or reads it.

OWNS: table schemas, canonical JSON, the logical hash, folder validation, publishing, `current`, reads.
INVARIANTS: `publish` validates, moves, then replaces `current`, so a failed build changes nothing;
    every column is a string or null, so stored rows hash exactly as freshly mapped rows do.
EXCLUDES: catalogue semantics (`ontology_mapping`), build orchestration (`ontology_build`).
SOURCE_OF_TRUTH: dsa_selection_contract CC-10; EDGE-5; ontology 17.2, 17.3, 17.8.
"""

import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

SCHEMA_VERSION = "1"
UNKNOWN = "UNKNOWN"
REPORT_FILE = "rejection_report.json"
MANIFEST_FILE = "manifest.json"
MANIFEST_KEYS = {"schema_version", "catalogue_hash", "logical_hash", "row_counts", "build_timestamp"}

PC = "problem_classes"
BP = "behavioral_patterns"
CONCEPTS = "dsa_concepts"
ARTIFACTS = "software_artifacts"
PC_BP = "problem_class_behavioral_patterns"
BP_C = "behavioral_pattern_dsa_concepts"
C_A = "dsa_concept_software_artifacts"
USES = "dsa_concept_uses"

TABLE_COLUMNS = {
    PC: (
        "problem_class_id",
        "name",
        "description",
        "input_structure_json",
        "objective_json",
        "workload_dimensions_json",
        "quality_constraints_json",
        "created_at",
        "updated_at",
        "record_version",
        "operations_json",
        "recorded_operations_json",
    ),
    BP: (
        "behavioral_pattern_id",
        "name",
        "description",
        "required_operations_json",
        "semantic_invariants_json",
        "state_and_execution_model_json",
        "quality_attributes_json",
        "acceptance_tests_json",
        "created_at",
        "updated_at",
        "record_version",
        "problem_id",
        "aliases_json",
    ),
    CONCEPTS: (
        "dsa_concept_id",
        "name",
        "concept_type",
        "description",
        "pseudocode",
        "preconditions_json",
        "postconditions_json",
        "invariants_json",
        "time_complexity_json",
        "space_complexity_json",
        "implementation_complexity",
        "anti_patterns_json",
        "capabilities_json",
        "evidence_ids_json",
        "created_at",
        "updated_at",
        "record_version",
        "catalogue_record_json",
        "strengths_catalog",
        "weaknesses_catalog",
        "strengths_repo",
        "weaknesses_repo",
    ),
    ARTIFACTS: (
        "software_artifact_id",
        "name",
        "artifact_type",
        "language",
        "package_name",
        "repository_url",
        "documentation_url",
        "version",
        "release_date",
        "supported_runtime_json",
        "api_and_capabilities_json",
        "installation_and_deployment_json",
        "known_limitations_json",
        "repository_evidence_json",
        "developer_forum_evidence_json",
        "last_verified_at",
        "record_version",
        "catalogue_record_json",
        "url_verification_status",
    ),
    PC_BP: ("problem_class_id", "behavioral_pattern_id"),
    BP_C: (
        "behavioral_pattern_id",
        "dsa_concept_id",
        "support_mode",
        "modes_json",
        "applicability_status",
        "preconditions_json",
        "limitations_json",
        "complexity_profile_json",
        "evidence_ids_json",
        "source_updated_at",
        "record_version",
    ),
    C_A: ("dsa_concept_id", "software_artifact_id", "status", "reason"),
    USES: ("dsa_concept_id", "used_dsa_concept_id"),
}
PRIMARY_KEYS = {
    PC: "problem_class_id",
    BP: "behavioral_pattern_id",
    CONCEPTS: "dsa_concept_id",
    ARTIFACTS: "software_artifact_id",
}
# Relationship table -> ((column, entity table) for each endpoint); ontology 17.8.
ENDPOINTS = {
    PC_BP: (("problem_class_id", PC), ("behavioral_pattern_id", BP)),
    BP_C: (("behavioral_pattern_id", BP), ("dsa_concept_id", CONCEPTS)),
    C_A: (("dsa_concept_id", CONCEPTS), ("software_artifact_id", ARTIFACTS)),
    USES: (("dsa_concept_id", CONCEPTS), ("used_dsa_concept_id", CONCEPTS)),
}
# Entities that must be connected to the canonical path: (table, relationship holding them); B-17.
CONNECTED = ((BP, PC_BP), (CONCEPTS, BP_C), (ARTIFACTS, C_A))
VOCABULARIES = {
    (CONCEPTS, "concept_type"): {"ALGORITHM", "DATA_STRUCTURE", "TECHNIQUE", "PARADIGM", "AGENTIC_METHOD"},
    (BP_C, "support_mode"): {"EXACT", "APPROXIMATE", "HEURISTIC", "NOT_APPLICABLE", UNKNOWN},
    (BP_C, "applicability_status"): {"conditional", "unknown", "not_applicable"},
    (C_A, "status"): {"ORDINARY", "REJECTED"},
}


REQUIRED_PROPERTIES = {
    PC: ("name", "description"),
    BP: ("name", "description"),
    CONCEPTS: ("name", "concept_type", "catalogue_record_json"),
    ARTIFACTS: ("name", "catalogue_record_json", "url_verification_status"),
}


class SnapshotInvalid(Exception):
    """A snapshot folder fails validation, or conflicts with the folder already published."""


class SnapshotUnavailable(Exception):
    """The snapshot asked for is missing or cannot be read; the caller must run the builder."""


def canonical_json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def logical_hash(tables, report):
    """SHA-256 of all rows, sorted so row order never counts, then the report; no clock enters."""
    digest = hashlib.sha256()
    sections = [(name, tables[name]) for name in TABLE_COLUMNS] + [(REPORT_FILE, report["records"])]
    for name, rows in sections:
        digest.update(f"{name}\n".encode("utf-8"))
        for line in sorted(canonical_json(row) for row in rows):
            digest.update(f"{line}\n".encode("utf-8"))
    return digest.hexdigest()


def write_tables(folder, tables, report, manifest):
    """Write one snapshot's eight tables, its report and its manifest into `folder`."""
    folder = Path(folder)
    folder.mkdir(parents=True)
    for name, columns in TABLE_COLUMNS.items():
        schema = pa.schema([(column, pa.string()) for column in columns])
        pq.write_table(pa.Table.from_pylist(tables[name], schema=schema), folder / f"{name}.parquet")
    (folder / REPORT_FILE).write_text(canonical_json(report), encoding="utf-8")
    (folder / MANIFEST_FILE).write_text(canonical_json(manifest), encoding="utf-8")


def read_folder(folder):
    """Return (tables, report) as stored in a snapshot folder."""
    folder = Path(folder)
    tables = {name: pq.read_table(folder / f"{name}.parquet").to_pylist() for name in TABLE_COLUMNS}
    return tables, json.loads((folder / REPORT_FILE).read_text(encoding="utf-8"))


@dataclass(frozen=True)
class SnapshotLocation:
    """Which snapshot to read: the named one when given, else the one `current` points at."""

    root: Path
    name: str | None = None

    def folder(self):
        """Return the snapshot's folder; never builds one (EDGE-3)."""
        try:
            name = self.name or (Path(self.root) / "current").read_text(encoding="utf-8").strip()
            folder = Path(self.root) / name
            found = bool(name) and folder.is_dir()
        except (OSError, ValueError) as unreadable:
            raise SnapshotUnavailable(f"snapshot_missing: run the build command: {unreadable}") from unreadable
        if not found:
            raise SnapshotUnavailable(f"snapshot_missing: run the build command: no folder {folder}")
        return folder


def read(folder, sql):
    """Run one query over a snapshot's tables through DuckDB, the only read path; returns row dicts.

    The in-memory connection holds only views, so nothing can reach the snapshot's files.
    """
    try:
        with duckdb.connect(":memory:") as connection:
            for name in TABLE_COLUMNS:
                parquet = (Path(folder) / f"{name}.parquet").as_posix().replace("'", "''")
                connection.execute(f"CREATE VIEW {name} AS SELECT * FROM read_parquet('{parquet}')")
            cursor = connection.execute(sql)
            columns = [column[0] for column in cursor.description]
            return [dict(zip(columns, row)) for row in cursor.fetchall()]
    except duckdb.Error as unreadable:
        # The queries are this tool's own, so a DuckDB failure means the files have the wrong form.
        raise SnapshotUnavailable(f"snapshot_unreadable: run the build command: {unreadable}") from unreadable


def stored_catalogue_hash(folder):
    """The hash of the catalogue this snapshot was built from, as its manifest records it."""
    try:
        return json.loads((Path(folder) / MANIFEST_FILE).read_text(encoding="utf-8"))["catalogue_hash"]
    except (OSError, ValueError, KeyError, TypeError) as unreadable:
        raise SnapshotUnavailable(f"snapshot_unreadable: run the build command: {unreadable}") from unreadable


def _key_defects(tables):
    for name, key in PRIMARY_KEYS.items():
        ids = [row[key] for row in tables[name]]
        if None in ids:
            yield f"null_primary_key:{name}"
        if len(ids) != len(set(ids)):
            yield f"duplicate_primary_key:{name}"


def _relationship_defects(tables):
    known = {name: {row[key] for row in tables[name]} for name, key in PRIMARY_KEYS.items()}
    for name, ((left, left_table), (right, right_table)) in ENDPOINTS.items():
        pairs = [(row[left], row[right]) for row in tables[name]]
        if len(pairs) != len(set(pairs)):
            yield f"duplicate_relationship:{name}"
        if any(a not in known[left_table] or b not in known[right_table] for a, b in pairs):
            yield f"unresolved_endpoint:{name}"
    for name, relationship in CONNECTED:
        key = PRIMARY_KEYS[name]
        if known[name] - {row[key] for row in tables[relationship]}:
            yield f"unconnected_node:{name}"


def _form_defects(folder, report):
    for name, columns in TABLE_COLUMNS.items():
        if set(pq.read_schema(Path(folder) / f"{name}.parquet").names) != set(columns):
            yield f"wrong_columns:{name}"
    records = report.get("records") if isinstance(report, dict) else None
    if not (isinstance(records, list) and all(isinstance(r, dict) and {"kind", "id"} <= set(r) for r in records)):
        yield "report_malformed"


def _is_unverified_claims(value):
    return value == UNKNOWN or all(claim.get("verification") == "unverified" for claim in json.loads(value))


def _property_defects(tables):
    """Ontology 17.8: required properties present, claims marked unverified, B-14's repo fields empty."""
    for name, columns in REQUIRED_PROPERTIES.items():
        if any(row[column] is None for row in tables[name] for column in columns):
            yield f"null_required_property:{name}"
    for row in tables[CONCEPTS]:
        if not (_is_unverified_claims(row["strengths_catalog"]) and _is_unverified_claims(row["weaknesses_catalog"])):
            yield f"unmarked_claim:{row['dsa_concept_id']}"
        if row["strengths_repo"] != "[]" or row["weaknesses_repo"] != "[]":
            yield f"catalogue_claim_in_repo_field:{row['dsa_concept_id']}"


def _vocabulary_defects(tables):
    for (name, column), allowed in VOCABULARIES.items():
        if {row[column] for row in tables[name]} - allowed:
            yield f"out_of_vocabulary:{name}.{column}"


def _report_defects(tables, report):
    published = {"class": PC, "entry": CONCEPTS, "library": ARTIFACTS}
    for kind, name in published.items():
        ids = {row[PRIMARY_KEYS[name]] for row in tables[name]}
        if ids & {row["id"] for row in report["records"] if row["kind"] == kind}:
            yield f"published_and_reported:{kind}"


def _manifest_defects(folder, tables, report):
    manifest = json.loads((Path(folder) / MANIFEST_FILE).read_text(encoding="utf-8"))
    if MANIFEST_KEYS - set(manifest):
        yield "manifest_incomplete"
    elif manifest["row_counts"] != {name: len(rows) for name, rows in tables.items()}:
        yield "manifest_row_counts"
    elif manifest["logical_hash"] != logical_hash(tables, report):
        yield "manifest_logical_hash"


def validate_folder(folder):
    """Raise SnapshotInvalid unless `folder` satisfies ontology 17.8; duplicate ids fail here."""
    try:
        defects = _folder_defects(folder)
    except (OSError, ValueError, TypeError, AttributeError, KeyError) as malformed:
        # The folder's content is arbitrary data here, so any of these means it has the wrong form.
        raise SnapshotInvalid(f"snapshot_invalid: unreadable: {malformed}") from malformed
    if defects:
        raise SnapshotInvalid("snapshot_invalid: " + ", ".join(defects))


def _folder_defects(folder):
    tables, report = read_folder(folder)
    malformed = list(_form_defects(folder, report))
    if malformed:
        return malformed
    return [
        *_key_defects(tables),
        *_property_defects(tables),
        *_relationship_defects(tables),
        *_vocabulary_defects(tables),
        *_report_defects(tables, report),
        *_manifest_defects(folder, tables, report),
    ]


def _stored_logical_hash(folder):
    try:
        return logical_hash(*read_folder(folder))
    except (KeyError, TypeError) as malformed:
        raise SnapshotInvalid(f"stored_snapshot_malformed: {folder}") from malformed


def publish(temp_folder, snapshot_root, catalogue_hash, content_hash):
    """Validate, move into `<root>/<catalogue_hash>`, then atomically replace `current`.

    An existing folder with the same logical hash is kept and the new copy left for the caller to
    discard; a differing one is a conflict and nothing changes (EDGE-5).
    """
    validate_folder(temp_folder)
    root = Path(snapshot_root)
    target = root / catalogue_hash
    if target.exists():
        if _stored_logical_hash(target) != content_hash:
            raise SnapshotInvalid(f"logical_hash_conflict: {catalogue_hash}")
    else:
        root.mkdir(exist_ok=True)
        os.replace(temp_folder, target)
    pointer = root / "current.tmp"
    pointer.write_text(catalogue_hash, encoding="utf-8")
    os.replace(pointer, root / "current")
