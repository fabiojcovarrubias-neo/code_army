"""INTENT: shape one selection's evaluated concepts into the printed `trace` object.

OWNS: the trace's keys and row forms, within-tolerance marking, the whole-trace unresolved list.
INVARIANTS: a pure function of its arguments, so one request on one snapshot prints identically.
EXCLUDES: deciding any outcome and ordering rows (`selection`).
SOURCE_OF_TRUTH: dsa_selection_contract B-8, B-11, TRD-1 source fields, EDGE-2, CC-12 CP4 `within_tolerance`;
    plan Task 25 output keys.
"""

from collections import namedtuple

from create_contract_rules import UNRESOLVED, VIOLATED

# Catalogue fields every row's content is read from, besides those its findings name (TRD-1).
ROW_SOURCE_FIELDS = {"characteristics", "solves", "costs", "implementations", "native_implementations", "rejected", "references", "sources", "verified_at"}
# Library keys both row kinds carry; `create_contract_rules.library_view` also returns `implementations`, `warnings`.
SHARED_LIBRARY_KEYS = ("native", "rejected_libraries", "no_usable_implementation")
# findings: dicts holding constraint, source_field, outcome, term and reason. entry: the catalogue record.
# fit_patterns: the chosen patterns it supports. libraries: `create_contract_rules.library_view`.
EvaluatedConcept = namedtuple("EvaluatedConcept", "id score findings entry fit_patterns libraries")


def is_rejected(concept):
    return any(finding["outcome"] == VIOLATED for finding in concept.findings)


def _violation(finding):
    return {key: finding[key] for key in ("constraint", "source_field", "reason")}


def _condition(finding):
    return {key: finding[key] for key in ("constraint", "term", "outcome", "source_field")}


def _evidence(entry):
    """B-8: where the record's claims come from and when they were checked; reported, not judged."""
    return {
        "references": entry.get("references") or [],
        "sources": entry.get("sources") or [],
        "verified_at": entry.get("verified_at"),
    }


def _source_fields(concept):
    return sorted(ROW_SOURCE_FIELDS | {finding["source_field"] for finding in concept.findings})


def _shared_library_keys(concept):
    return {key: concept.libraries[key] for key in SHARED_LIBRARY_KEYS}


def _candidate_row(concept, tolerance_floor):
    return {
        "id": concept.id,
        "score": concept.score,
        "within_tolerance": concept.score is not None and concept.score >= tolerance_floor,
        "fit": {"patterns": concept.fit_patterns},
        "conditions": [_condition(finding) for finding in concept.findings],
        "complexity": concept.entry.get("costs") or [],
        "implementations": concept.libraries["implementations"],
        "evidence": _evidence(concept.entry),
        "source_fields": _source_fields(concept),
        "warnings": concept.libraries["warnings"],
        **_shared_library_keys(concept),
    }


def _rejected_row(concept):
    violations = [finding for finding in concept.findings if finding["outcome"] == VIOLATED]
    reasons = [_violation(finding) for finding in violations]
    return {"id": concept.id, "score": concept.score, "violations": reasons, **_shared_library_keys(concept)}


def _unresolved_items(candidates):
    return [
        {"id": concept.id, "constraint": finding["constraint"], "term": finding["term"]}
        for concept in candidates
        for finding in concept.findings
        if finding["outcome"] == UNRESOLVED
    ]


def trace(snapshot_name, warnings, problem_classes, patterns, ranked, tie_tolerance):
    """Build the `trace` outcome from concepts already ordered by `selection`."""
    candidates = [concept for concept in ranked if not is_rejected(concept)]
    scores = [concept.score for concept in candidates if concept.score is not None]
    tolerance_floor = tie_tolerance * max(scores, default=0)
    return {
        "outcome": "trace",
        "snapshot": snapshot_name,
        "warnings": warnings,
        "problem_classes": problem_classes,
        "patterns": patterns,
        "eligible": [_candidate_row(concept, tolerance_floor) for concept in candidates],
        "ineligible_nearest": [_rejected_row(concept) for concept in ranked if is_rejected(concept)],
        "unresolved": _unresolved_items(candidates),
    }
