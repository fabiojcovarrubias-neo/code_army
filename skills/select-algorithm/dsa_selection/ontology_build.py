"""INTENT: turn one catalogue file into a published snapshot, or fail leaving the root unchanged.

OWNS: reading the catalogue, its shape and referential checks, the build's temporary folder.
INVARIANTS: nothing is written before the catalogue passes; a failed build changes nothing.
EXCLUDES: record mapping (`ontology_mapping`), the snapshot's file form (`snapshot_store`).
SOURCE_OF_TRUTH: dsa_selection_contract CC-10; EDGE-4, EDGE-5, EDGE-7 (CQ-22.2).
"""

import hashlib
import json
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from ontology_mapping import map_catalogue
from snapshot_store import SCHEMA_VERSION, SnapshotInvalid, logical_hash, publish, write_tables


class CatalogueInvalid(Exception):
    """The catalogue has the wrong shape or a reference naming no record; the build aborts."""


@dataclass(frozen=True)
class BuildResult:
    outcome: str
    details: dict = field(default_factory=dict)

    def as_output(self):
        return {"outcome": self.outcome, **self.details}


def _require_shape(catalogue):
    """Reject a file that is valid JSON but not a catalogue, so mapping can rely on the containers."""
    if not isinstance(catalogue, dict):
        raise CatalogueInvalid("catalogue_shape: top level is not an object")
    vocab = catalogue.get("vocab")
    problems = vocab.get("problems") if isinstance(vocab, dict) else None
    sections = {
        "classes": (catalogue.get("classes"), list),
        "entries": (catalogue.get("entries"), list),
        "vocab.problems": (problems, dict),
        "libraries": (catalogue.get("libraries"), dict),
    }
    for name, (section, container) in sections.items():
        if not isinstance(section, container):
            raise CatalogueInvalid(f"catalogue_shape: {name} is not a {container.__name__}")
    if not isinstance(vocab.get("operations") or {}, dict):
        raise CatalogueInvalid("catalogue_shape: vocab.operations is not a dict")
    for entry in _objects(catalogue["entries"]):
        _require_reference_shape(entry)


def _objects(records):
    """A non-object record is mapping's to report; references can only be read on objects (EDGE-7)."""
    return [record for record in records if isinstance(record, dict)]


def _is_list_of(value, item_type):
    return isinstance(value, list) and all(isinstance(item, item_type) for item in value)


def _require_reference_shape(entry):
    """Abort when a reference field cannot be read as one: EDGE-4 integrity, unlike a record defect."""
    relations = entry.get("relations") or {}
    link_items = [entry.get(name) or [] for name in ("implementations", "native_implementations")]
    well_formed = (
        isinstance(relations, dict)
        and all(_is_list_of(names, str) for names in relations.values())
        and _is_list_of(entry.get("solves") or [], str)
        and all(_is_list_of(items, dict) for items in link_items)
        and all(
            isinstance(item.get("library_id"), (str, type(None))) for items in link_items for item in items
        )
    )
    if not well_formed:
        raise CatalogueInvalid(f"catalogue_shape: entry {entry.get('id')} has an unreadable reference")


def _text_ids(records):
    return {record.get("id") for record in _objects(records) if isinstance(record.get("id"), str)}


def dangling_references(catalogue):
    """Yield each reference naming no catalogue record. A `rejected` name is not a reference (EDGE-7).

    A `class` or `problem_class` that is absent, empty or not text is a missing required field, not a reference.
    """
    classes = _text_ids(catalogue["classes"])
    problems = catalogue["vocab"]["problems"]
    entries = _text_ids(catalogue["entries"])
    libraries = catalogue["libraries"]
    for problem_id, problem in problems.items():
        owner = problem.get("class") if isinstance(problem, dict) else None
        if owner and isinstance(owner, str) and owner not in classes:
            yield f"problem {problem_id} class {owner}"
    for entry in _objects(catalogue["entries"]):
        source = entry.get("id")
        home = entry.get("problem_class")
        if home and isinstance(home, str) and home not in classes:
            yield f"entry {source} problem_class {home}"
        yield from (f"entry {source} solves {name}" for name in entry.get("solves") or [] if name not in problems)
        for relation, names in (entry.get("relations") or {}).items():
            yield from (f"entry {source} {relation} {name}" for name in names if name not in entries)
        for section in ("implementations", "native_implementations"):
            yield from (
                f"entry {source} {section} {item.get('library_id')}"
                for item in entry.get(section) or []
                if item.get("library_id") not in libraries
            )


def _publish_snapshot(tables, report, catalogue_hash, snapshot_root):
    content_hash = logical_hash(tables, report)
    row_counts = {name: len(rows) for name, rows in tables.items()}
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "catalogue_hash": catalogue_hash,
        "logical_hash": content_hash,
        "row_counts": row_counts,
        "build_timestamp": datetime.now(timezone.utc).isoformat(),
    }
    root = Path(snapshot_root).resolve()
    root.parent.mkdir(parents=True, exist_ok=True)
    # A sibling of the root: on one file system with it, and outside it if the build fails.
    with tempfile.TemporaryDirectory(prefix=".build-", dir=root.parent) as scratch:
        temp_folder = Path(scratch) / catalogue_hash
        write_tables(temp_folder, tables, report, manifest)
        publish(temp_folder, root, catalogue_hash, content_hash)
    return BuildResult(
        "published",
        {
            "snapshot": catalogue_hash,
            "logical_hash": content_hash,
            "row_counts": row_counts,
            "rejected": len(report["records"]),
        },
    )


def build(catalogue_path, snapshot_root):
    """Build and publish; every expected failure becomes the `build_error` outcome (EDGE-4)."""
    try:
        catalogue_bytes = Path(catalogue_path).read_bytes()
        catalogue = json.loads(catalogue_bytes)
        _require_shape(catalogue)
        dangling = list(dangling_references(catalogue))
        if dangling:
            raise CatalogueInvalid(f"dangling_reference: {dangling[0]} ({len(dangling)} in all)")
        tables, report = map_catalogue(catalogue)
        return _publish_snapshot(tables, report, hashlib.sha256(catalogue_bytes).hexdigest(), snapshot_root)
    except (OSError, ValueError, CatalogueInvalid, SnapshotInvalid) as failure:
        return BuildResult("build_error", {"reason": f"{type(failure).__name__}: {failure}"})
