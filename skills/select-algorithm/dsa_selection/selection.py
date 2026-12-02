"""INTENT: answer from a published snapshot: the closed `classes` and `patterns` lists, the `find` word
    lookup, and the `select` ontology walk.

OWNS: the word rule, stop-word list, hit ranking and hit payload, staleness warnings; the framework check,
    the denied-term check against the snapshot; id expansion, the
    walk from chosen patterns to concepts, which constraints apply, the outcomes not delegated, row order
    (B-7, TRD-2 for candidates; score then id for rejected concepts).
INVARIANTS: reads only, through `snapshot_store.read`; a word match never decides suitability; suitability
    comes from snapshot rows, never the catalogue; only recorded data contradicting a request rejects.
EXCLUDES: choosing among hits (the calling agent, B-4); the snapshot's file form (`snapshot_store`);
    the request file and field forms (`request_validation`); create-contract's formulas and the cost,
    distributed and loc outcomes (`create_contract_rules`); the printed row forms (`selection_trace`).
SOURCE_OF_TRUTH: dsa_selection_contract B-4 to B-7, B-9, B-15, B-17, EDGE-3, EDGE-6, EDGE-10, CC-10 "selection",
    CC-2 hit payload, "What a request contains" and "How select decides".
"""

import hashlib
import json
import re
from collections import namedtuple
from pathlib import Path

import create_contract_rules as rules
from create_contract_rules import SATISFIED, UNRESOLVED, VIOLATED
from ontology_mapping import AGENTIC_CLASSES
from request_validation import RequestInvalid, check_request_form, named_ids, parse_request
from selection_trace import EvaluatedConcept, is_rejected, trace
from snapshot_store import SnapshotUnavailable, read, stored_catalogue_hash

# Letters and digits in any script: \w without the underscore (B-4).
WORD = re.compile(r"[^\W_]+")
# Function words only. Words naming an algorithmic idea stay searchable, so this list has no
# "non", "all", "first", "between", "over", "same", "most" or "min".
STOP_WORDS = frozenset(
    "a an the and or but if then than so of to in on at by for from with as is are was were be been "
    "it its this that these those which who whom when where how what why no not do does did can will "
    "would should must may has have had i we you he she they my our your their".split()
)

PATTERN_ROWS = """
    SELECT pattern.behavioral_pattern_id AS id, pattern.name, pattern.description, pattern.aliases_json,
           pattern.problem_id, link.problem_class_id
    FROM behavioral_patterns AS pattern
    JOIN problem_class_behavioral_patterns AS link USING (behavioral_pattern_id)
"""
ARTIFACT_RECORDS = "SELECT software_artifact_id, catalogue_record_json FROM software_artifacts"
CLASS_OPERATIONS = "SELECT problem_class_id, operations_json, recorded_operations_json FROM problem_classes"
CLASS_ROWS = "SELECT problem_class_id, name, description, operations_json, recorded_operations_json FROM problem_classes"
# Ontology 11's path, as B-17 walks it: class -> patterns -> SUPPORTED_BY -> concepts.
CLASS_CONCEPTS = """
    SELECT DISTINCT link.problem_class_id, concept.catalogue_record_json
    FROM problem_class_behavioral_patterns AS link
    JOIN behavioral_pattern_dsa_concepts AS support USING (behavioral_pattern_id)
    JOIN dsa_concepts AS concept USING (dsa_concept_id)
"""
# The same path, one row per SUPPORTED_BY edge, for the classes `select` walks.
SUPPORT_EDGES = """
    SELECT link.problem_class_id, support.behavioral_pattern_id, concept.dsa_concept_id,
           concept.catalogue_record_json
    FROM problem_class_behavioral_patterns AS link
    JOIN behavioral_pattern_dsa_concepts AS support USING (behavioral_pattern_id)
    JOIN dsa_concepts AS concept USING (dsa_concept_id)
"""

# Constraint names a request field does not supply (select_support's pinned names).
NOT_A_CONCRETE_CHOICE = "concrete_choice"
NO_COMPLETE_COST = "complete_cost"
NOT_SUPPORTED = "pattern_support"
DENIED = "assumptions_denied"
ASSUMPTION = "assumptions"
PRECONDITION = "preconditions"
RATING = "ratings"
SIMPLICITY = "simplicity"
UNLISTED_RECORD = "library_record"
CONCRETE_KINDS = {"algorithm", "data_structure"}
NOT_CONCRETE_CLASSES = {"analysis_technique", "design_paradigm"}
RECORDED_VALUE_CONSTRAINTS = (("exactness_allowed", "exactness"), ("determinism_allowed", "determinism"))
REQUIRED_FLAG_CONSTRAINTS = (("stable_required", "stable"), ("in_place_required", "in_place"))
# What one evaluation needs besides the concept: the request, its chosen patterns, and its bound context.
AskedSelection = namedtuple("AskedSelection", "request patterns relations class_rows artifacts")
NOT_SELECTED = {"outcome": "not_selected", "reason": "not selected: framework component"}
# The condition for a request the imported grammar refuses; the reason carries which rule.
OUTSIDE_RULES = "outside_create_contract_rules"


def _words(text):
    return set(WORD.findall(text.lower()))


def _pattern_words(pattern):
    return _words(" ".join([pattern["name"], pattern["description"], *json.loads(pattern["aliases_json"])]))


def _ranked_patterns(asked, folder):
    """Patterns holding at least one asked word: most distinct words first, then id (B-4)."""
    counted = ((len(asked & _pattern_words(pattern)), pattern) for pattern in read(folder, PATTERN_ROWS))
    matching = [(count, pattern) for count, pattern in counted if count]
    return [pattern for _, pattern in sorted(matching, key=lambda match: (-match[0], match[1]["id"]))]


def _operations_by_class(folder):
    """{class id: {operation name: aliases}}."""
    return {
        row["problem_class_id"]: {name: operation["aliases"] for name, operation in json.loads(row["operations_json"]).items()}
        for row in read(folder, CLASS_OPERATIONS)
    }


def _assumption_terms_by_class(folder):
    """{class id: the union of assumption terms of the concepts reached through that class}."""
    terms = {}
    for row in read(folder, CLASS_CONCEPTS):
        concept = json.loads(row["catalogue_record_json"])
        terms.setdefault(row["problem_class_id"], set()).update(concept.get("assumptions") or [])
    return terms


def _hits(patterns, folder):
    operations = _operations_by_class(folder)
    terms = _assumption_terms_by_class(folder)
    return [
        {
            "id": pattern["id"],
            "definition": pattern["description"],
            "class": pattern["problem_class_id"],
            "operations": operations[pattern["problem_class_id"]],
            "assumption_terms": sorted(terms.get(pattern["problem_class_id"], ())),  # a class may reach no concept
        }
        for pattern in patterns
    ]


def _staleness_warnings(folder, catalogue_path):
    """EDGE-3: a differing catalogue names both hashes; an unreadable one says staleness is unknown."""
    built_from = stored_catalogue_hash(folder)
    try:
        current = hashlib.sha256(Path(catalogue_path).read_bytes()).hexdigest()
    except OSError as unreadable:
        return [f"staleness_unknown: catalogue unreadable: {unreadable}"]
    return [] if current == built_from else [f"stale_snapshot: built from catalogue {built_from}, catalogue is {current}"]


def find(text, snapshot, catalogue_path):
    """Return outcome `hits`, `knowledge_gap` (no hit, B-9) or `snapshot_error` (EDGE-3)."""
    try:
        folder = snapshot.folder()
        warnings = _staleness_warnings(folder, catalogue_path)
        patterns = _ranked_patterns(_words(text) - STOP_WORDS, folder)
        hits = _hits(patterns, folder) if patterns else []
    except SnapshotUnavailable as failure:
        return {"outcome": "snapshot_error", "reason": str(failure)}
    except (ValueError, TypeError, KeyError, AttributeError) as malformed:
        # Row content is arbitrary data here: the builder checks list shapes, not their items, and
        # a named folder is not validated at all. Any of these means rows of the wrong form.
        reason = f"snapshot_malformed: {type(malformed).__name__}: {malformed}"
        return {"outcome": "snapshot_error", "reason": reason}
    return {"outcome": "hits" if hits else "knowledge_gap", "hits": hits, "warnings": warnings}


def _class_row(row):
    operations = {*json.loads(row["operations_json"]), *json.loads(row["recorded_operations_json"])}
    return {"id": row["problem_class_id"], "name": row["name"], "description": row["description"], "operations": sorted(operations)}


def _malformed_snapshot(malformed):
    return {"outcome": "snapshot_error", "reason": f"snapshot_malformed: {type(malformed).__name__}: {malformed}"}


def classes(snapshot, catalogue_path):
    """B-4: every problem class, the closed list a classifier chooses from."""
    try:
        folder = snapshot.folder()
        rows = sorted((_class_row(row) for row in read(folder, CLASS_ROWS)), key=lambda row: row["id"])
        return {"outcome": "classes", "classes": rows, "warnings": _staleness_warnings(folder, catalogue_path)}
    except SnapshotUnavailable as failure:
        return {"outcome": "snapshot_error", "reason": str(failure)}
    except (ValueError, TypeError, KeyError) as malformed:
        return _malformed_snapshot(malformed)


def patterns(class_id, snapshot, catalogue_path):
    """B-4, EDGE-15: one class's behavioural patterns; a class the snapshot lacks is a typed error."""
    try:
        folder = snapshot.folder()
        if class_id not in _operations_by_class(folder):
            return _request_error("unknown_class", f"no problem class {class_id}")
        members = [row for row in read(folder, PATTERN_ROWS) if row["problem_class_id"] == class_id]
        rows = _hits(sorted(members, key=lambda row: row["id"]), folder)
        return {"outcome": "patterns", "class": class_id, "patterns": rows, "warnings": _staleness_warnings(folder, catalogue_path)}
    except SnapshotUnavailable as failure:
        return {"outcome": "snapshot_error", "reason": str(failure)}
    except (ValueError, TypeError, KeyError) as malformed:
        return _malformed_snapshot(malformed)


def pattern_classes(snapshot):
    """{pattern id: its problem class}, which `check-record` compares a classification with."""
    return {row["id"]: row["problem_class_id"] for row in read(snapshot.folder(), PATTERN_ROWS)}


def _finding(constraint, source_field, outcome, reason=None, term=None):
    return {"constraint": constraint, "source_field": source_field, "outcome": outcome, "term": term, "reason": reason}


def _decided(constraint, source_field, holds, reason):
    return _finding(constraint, source_field, SATISFIED if holds else VIOLATED, reason)


def _pattern_support(supported, chosen):
    """B-5: a concept reached only through a sibling pattern cannot serve the chosen behaviour."""
    reason = f"supports none of the chosen patterns {chosen}"
    return [_decided(NOT_SUPPORTED, "solves", bool(supported & set(chosen)), reason)]


def _concrete_choice(entry):
    """B-5: reads the original `kind`, which `concept_type` does not replace (B-18)."""
    kind, home = entry["kind"], entry["problem_class"]
    holds = kind in CONCRETE_KINDS and home not in NOT_CONCRETE_CLASSES
    agentic_method = kind == "technique" and home in AGENTIC_CLASSES  # CQ-45
    return [_decided(NOT_A_CONCRETE_CHOICE, "kind", holds or agentic_method, f"a {kind} in {home} is not a concrete choice")]


def _is_lower_or_incomplete(cost):
    return cost.get("bound") == "Omega" or bool(cost.get("incomplete"))


def _complete_cost(entry):
    """B-5: no recorded cost is a gap, not a rejection; only lower or incomplete records contradict."""
    costs = entry.get("costs") or []
    holds = not costs or not all(_is_lower_or_incomplete(cost) for cost in costs)
    return [_decided(NO_COMPLETE_COST, "costs", holds, "every recorded cost is a lower bound or incomplete")]


def _recorded_value(entry, request, constraint, source_field):
    """EDGE-6: an absent value is unresolved; only a recorded value outside the allowed list rejects."""
    allowed = request.get(constraint)
    if allowed is None:
        return []
    value = entry.get(source_field)
    if value is None:
        return [_finding(constraint, source_field, UNRESOLVED)]
    return [_decided(constraint, source_field, value in allowed, f"{source_field} {value} is not in {allowed}")]


def _required_modes(entry, request):
    """EDGE-6: absent or empty modes are unresolved, `[]` recording no mode; only recorded modes lacking a required one reject."""
    required = request.get("modes_required")
    if not required:
        return []
    modes = entry.get("modes")
    if not modes:
        return [_finding("modes_required", "modes", UNRESOLVED)]
    lacking = sorted(set(required) - set(modes))
    return [_decided("modes_required", "modes", not lacking, f"lacks {lacking}")]


def _problem_class(entry, request):
    allowed = request.get("problem_classes")
    if allowed is None:
        return []
    home = entry["problem_class"]
    return [_decided("problem_classes", "problem_class", home in allowed, f"primary class {home} is not in {allowed}")]


def _required_flag(entry, request, constraint, source_field):
    """EDGE-6: a null flag is unresolved (it says nothing); only a recorded false rejects."""
    if not request.get(constraint):
        return []
    recorded = entry.get(source_field)
    if not isinstance(recorded, bool):
        return [_finding(constraint, source_field, UNRESOLVED)]
    return [_decided(constraint, source_field, recorded, f"recorded {source_field} is false")]


def assumption_outcome(term, request):
    """CQ-6: one required assumption is denied, satisfied, or, when the request is silent, unresolved."""
    if term in (request.get("assumptions_denied") or []):
        return "denied"
    return SATISFIED if term in (request.get("assumptions_guaranteed") or []) else UNRESOLVED


def _assumption(term, request):
    outcome = assumption_outcome(term, request)
    if outcome == "denied":
        return _finding(DENIED, "assumptions", VIOLATED, f"the request denies assumption {term}", term)
    return _finding(ASSUMPTION, "assumptions", outcome, term=term)


def _assumptions(entry, request):
    return [_assumption(term, request) for term in entry.get("assumptions") or []]


def _preconditions(entry):
    """CQ-6.3: nothing in a request can settle free text, so it is always unresolved."""
    return [_finding(PRECONDITION, "preconditions", UNRESOLVED, term=text) for text in entry.get("preconditions") or []]


def _ratings(entry, weights):
    """CC-12: a missing weighted rating, or a missing simplicity rating the tie-break reads, is unresolved."""
    return [_finding(RATING, "characteristics", UNRESOLVED, term=name) for name in rules.unrated(entry, {*weights, SIMPLICITY})]


def _unlisted_records(entry, asked):
    """EDGE-6: an offered library record too malformed to show is a catalogue gap the trace must name."""
    return [_finding(UNLISTED_RECORD, section, UNRESOLVED) for section in rules.unlisted_sections(entry, asked.artifacts)]


def _bound_label(bound):
    return f"{bound.get('operation') or 'whole'} {bound['case']} {bound['measure']} O({bound['expr']})"


def _bound_finding(entry, bound, asked):
    label = _bound_label(bound)
    outcome = rules.cost_outcome(entry, bound, asked.relations, asked.class_rows)
    return _finding("cost_bounds", "costs", outcome, f"recorded costs exceed {label}", label)


def _cost_bounds(entry, asked):
    return [_bound_finding(entry, bound, asked) for bound in asked.request.get("cost_bounds") or []]


def _distributed(entry, request):
    wanted = request.get("distributed")
    if not wanted:
        return []
    outcome = rules.distributed_outcome(entry, wanted)
    return [_finding("distributed", "distributed_model", outcome, f"recorded model contradicts {wanted}")]


def _loc_budget(entry, asked):
    budget = asked.request.get("loc_budget")
    reason = f"no usable library and a from-scratch estimate over the budget {budget}"
    return [_finding("loc_budget", "from_scratch", rules.loc_outcome(entry, budget, asked.artifacts), reason)]


def _concept_findings(entry, supported, asked):
    """Every outcome for one reached concept, so a rejected row lists every failed constraint (B-5)."""
    request = asked.request
    findings = [*_pattern_support(supported, asked.patterns), *_concrete_choice(entry), *_complete_cost(entry)]
    for constraint, source_field in RECORDED_VALUE_CONSTRAINTS:
        findings += _recorded_value(entry, request, constraint, source_field)
    findings += _required_modes(entry, request)
    findings += _problem_class(entry, request)
    for constraint, source_field in REQUIRED_FLAG_CONSTRAINTS:
        findings += _required_flag(entry, request, constraint, source_field)
    findings += [*_distributed(entry, request), *_cost_bounds(entry, asked), *_loc_budget(entry, asked), *_unlisted_records(entry, asked)]
    return [*findings, *_assumptions(entry, request), *_preconditions(entry), *_ratings(entry, request.get("weights") or {})]


def _expanded_patterns(named, pattern_rows):
    """{chosen pattern id: class id} and the names matching no pattern; a split problem id means all its patterns (B-15)."""
    chosen = {}
    absent = []
    for name in named:
        matches = [row for row in pattern_rows if name in (row["id"], row["problem_id"])]
        chosen.update((row["id"], row["problem_class_id"]) for row in matches)
        absent += [] if matches else [name]
    return chosen, absent


def _reached_concepts(folder, classes):
    """B-17: {concept id: (entry, the patterns it supports within the walked classes)}."""
    reached = {}
    for edge in read(folder, SUPPORT_EDGES):
        if edge["problem_class_id"] in classes:
            _, supported = reached.setdefault(edge["dsa_concept_id"], (json.loads(edge["catalogue_record_json"]), set()))
            supported.add(edge["behavioral_pattern_id"])
    return reached


def _score_order(concept):
    """CC-10: score descending, a `None` score after every number."""
    return concept.score is None, -(concept.score or 0)


def _candidate_order(concept):
    """B-7: only exactly equal scores tie: fewer unresolved, higher simplicity, a missing rating last, then id."""
    unresolved_count = sum(finding["outcome"] == UNRESOLVED for finding in concept.findings)
    simplicity = (concept.entry.get("characteristics") or {}).get(SIMPLICITY)
    simplicity_order = -simplicity if rules.is_number(simplicity) else float("inf")
    return *_score_order(concept), unresolved_count, simplicity_order, concept.id


def _rejected_order(concept):
    """CC-2: rejected concepts by score, then id, with none of B-7's tie-breaks."""
    return *_score_order(concept), concept.id


def _ranked(concepts):
    """Candidates by B-7, then rejected concepts by score and id alone (CC-2 "How select decides")."""
    rejected = [concept for concept in concepts if is_rejected(concept)]
    candidates = [concept for concept in concepts if not is_rejected(concept)]
    return [*sorted(candidates, key=_candidate_order), *sorted(rejected, key=_rejected_order)]


def _published_artifacts(folder):
    """{library id: its catalogue record}: the libraries this snapshot published (CC-10)."""
    return {row["software_artifact_id"]: json.loads(row["catalogue_record_json"]) for row in read(folder, ARTIFACT_RECORDS)}


def _evaluated(concept_id, entry, supported, asked):
    """One reached concept with its score, outcomes, the chosen patterns it serves and its libraries."""
    score = rules.score_entry(entry, asked.request.get("weights") or {})
    fit_patterns = sorted(supported & set(asked.patterns))
    libraries = rules.library_view(entry, asked.artifacts)
    return EvaluatedConcept(concept_id, score, _concept_findings(entry, supported, asked), entry, fit_patterns, libraries)


def _class_rows(folder, classes):
    """CC-6: the operation names of the classes a bound's name resolves within."""
    return [
        {"operations": json.loads(row["operations_json"]), "recorded": json.loads(row["recorded_operations_json"])}
        for row in read(folder, CLASS_OPERATIONS)
        if row["problem_class_id"] in classes
    ]


def _trace(chosen, request, folder, warnings):
    patterns = sorted(chosen)
    classes = sorted(set(chosen.values()))
    scope = request.get("problem_classes") or classes
    relations = rules.parsed_relations(request.get("param_relations"))
    asked = AskedSelection(request, patterns, relations, _class_rows(folder, scope), _published_artifacts(folder))
    concepts = [
        _evaluated(concept_id, entry, supported, asked)
        for concept_id, (entry, supported) in _reached_concepts(folder, classes).items()
    ]
    return trace(folder.name, warnings, classes, patterns, _ranked(concepts), rules.tie_tolerance())


def _knowledge_gap(absent, request, warnings):
    """B-19 over B-9: a malformed request is never a gap, but a gap is answered without the skill (CC-12 CP4)."""
    try:
        rules.check_request(request)
    except rules.RulesUnavailable:
        pass  # The grammar lives in the skill, so with no skill this request's bounds stay unchecked.
    return {"outcome": "knowledge_gap", "absent_ids": absent, "warnings": warnings}


def _check_denied_terms(request, folder):
    """EDGE-10: the universe is the plan's snapshot assumption terms, the ones `find` shows an agent (CC-2)."""
    denied = set(request.get("assumptions_denied") or ())
    if not denied:
        return
    unknown = sorted(denied - set().union(*_assumption_terms_by_class(folder).values()))
    if unknown:
        raise RequestInvalid("unknown_denied_term", f"denied terms unknown to the snapshot: {unknown}")


def _answer(request, folder, warnings):
    """Decide the outcome in CC-12's order: request, then gap, and only then whether the rules are available."""
    _check_denied_terms(request, folder)
    chosen, absent = _expanded_patterns(named_ids(request), read(folder, PATTERN_ROWS))
    if absent:
        return _knowledge_gap(absent, request, warnings)
    rules.require_available()
    rules.check_request(request)
    return _trace(chosen, request, folder, warnings)


def _request_error(condition, invalid):
    return {"outcome": "request_error", "condition": condition, "reason": str(invalid)}


def _select_component(request, snapshot, catalogue_path):
    """CC-2: a framework component is answered before any request rule, and touches no snapshot."""
    if request.get("framework") is True:
        return NOT_SELECTED
    check_request_form(request)
    folder = snapshot.folder()
    return _answer(request, folder, _staleness_warnings(folder, catalogue_path))


def select(request_path, snapshot, catalogue_path):
    """Return outcome `trace`, `knowledge_gap` (B-9), `not_selected` (CC-2), `request_error`, `snapshot_error`
    or `rules_unavailable`."""
    try:
        request = parse_request(request_path)
    except RequestInvalid as invalid:
        return _request_error(invalid.condition, invalid)
    return select_request(request, snapshot, catalogue_path)


def select_request(request, snapshot, catalogue_path):
    """`select` for a request already read, which `check-record` re-runs from a decision record."""
    try:
        return _select_component(request, snapshot, catalogue_path)
    except RequestInvalid as invalid:
        return _request_error(invalid.condition, invalid)
    except rules.RequestOutsideRules as invalid:
        return _request_error(OUTSIDE_RULES, invalid)
    except SnapshotUnavailable as failure:
        return {"outcome": "snapshot_error", "reason": str(failure)}
    except rules.RulesUnavailable as failure:
        return {"outcome": "rules_unavailable", "reason": str(failure)}
    except (ValueError, TypeError, KeyError, AttributeError) as malformed:
        # `check_request_form` has checked every request field's form, so this is row content: a named
        # folder is not validated, and the rows may have the wrong form, as in `find`.
        return _malformed_snapshot(malformed)
