"""INTENT: report what can be decided mechanically about a selection's decision record.

OWNS: the record's text form, its required fields and every `check-record` violation.
INPUTS: one Markdown or text file holding a fenced `selection-record` JSON block; a snapshot location.
OUTPUTS: one result object: `record_ok`, `record_violations`, `request_error`, or the outcome that stopped a re-run.
INVARIANTS: reads only; eligibility comes from re-running each stored request, never from a stored trace;
    the KG design is checked against the KG judges' choice and the re-run, the pragmatist's design from its
    recorded fields, and both designs' evaluations and the final decision from their recorded fields (CQ-48);
    a violation an Architect ruling acknowledges by need and name is not reported again.
EXCLUDES: judging meaning, including whether a cited source supports a term, whether a judge's evaluation is right
    and whether a choice was right (the skill's agents); running the selection process (the skill).
SOURCE_OF_TRUTH: dsa_selection_contract B-30, B-32, B-39, B-40, CC-2 "The selection process", CC-10 `decision_record`.
"""

import json
import re
from pathlib import Path

import design_record
import selection
from design_record import CRITICAL, KG, PRAGMATIST, SEVERITIES, SIDES
from snapshot_store import SnapshotLocation

RECORD_BLOCK = re.compile(r"```selection-record[^\n]*\n(.*?)\n```", re.DOTALL)
TOP_FIELDS = ("snapshot", "needs", "rulings")
NEED_FIELDS = (
    "rank", "need", "importance_reason", "result", "classification", "audit", "fixed_conditions_used", "request",
    "designs", "pragmatist_none_reason", "evaluations", "final_decision", "concept_ranking", "options_assessed",
    "chosen_concept", "chosen_library", "request_term_sources", "conditions_added", "agent_runs",
)
# One design version in the shared form both proposers use (CC-10, CQ-48).
DESIGN_FIELDS = ("id", "library", "design", "assumptions", "cost", "sources")
# The roles a design judge must differ from, besides the other design judges (B-39).
PROPOSER_AND_FINAL_ROLES = ("kg_helper", "pragmatist", "final_judge")
DECIDED = "decided"
FAILED_VERDICT = "fail"
# Fields a decided need cannot leave empty, since each names what the decision rests on.
DECIDED_NOT_EMPTY = ("request", "chosen_concept", "conditions_added", "agent_runs")
TERM_FIELDS = ("assumptions_guaranteed", "assumptions_denied")


class RecordUnreadable(Exception):
    """The file holds no parseable record; `condition` names why (EDGE-15)."""

    def __init__(self, condition, reason):
        super().__init__(reason)
        self.condition = condition


def _violation(need, code, detail):
    return {"need": need, "violation": code, "detail": detail}


def _read_record(record_path):
    try:
        found = RECORD_BLOCK.search(Path(record_path).read_text(encoding="utf-8"))
    except OSError as unreadable:
        raise RecordUnreadable("unreadable_record", str(unreadable)) from unreadable
    if not found:
        raise RecordUnreadable("no_record_block", "no fenced selection-record block")
    try:
        record = json.loads(found.group(1))
    except ValueError as unparseable:
        raise RecordUnreadable("unparseable_record", str(unparseable)) from unparseable
    if not isinstance(record, dict):
        raise RecordUnreadable("unparseable_record", "a record is one JSON object")
    return record


def _missing_top_fields(record):
    return [_violation(None, "missing_field", field) for field in TOP_FIELDS if field not in record]


def _missing_need_fields(need):
    return [_violation(need.get("rank"), "missing_field", field) for field in NEED_FIELDS if field not in need]


def _empty_decided_fields(need):
    if need.get("result") != DECIDED:
        return []
    return [_violation(need["rank"], "empty_field", field) for field in DECIDED_NOT_EMPTY if not need[field]]


def _rank_order(needs):
    ranks = [need.get("rank") for need in needs]
    return [] if ranks == list(range(1, len(needs) + 1)) else [_violation(None, "rank_order", str(ranks))]


def _pattern_class(need, classes):
    classification = need["classification"] or {}
    pattern, stated = classification.get("pattern"), classification.get("class")
    if pattern is None or classes.get(pattern) == stated:
        return []
    return [_violation(need["rank"], "pattern_class", f"{pattern} is not in {stated}")]


def _request_pattern(need):
    request, classification = need["request"], need["classification"] or {}
    if not request or request.get("patterns") == [classification.get("pattern")]:
        return []
    return [_violation(need["rank"], "request_pattern", f"request names {request.get('patterns')}")]


def _rerun(need, location, catalogue_path):
    """`select`'s answer to the stored request, or the violation saying it could not run."""
    answer = selection.select_request(need["request"], location, catalogue_path)
    if answer["outcome"] != "trace":
        return None, _violation(need["rank"], "request_not_runnable", answer["outcome"])
    return answer, None


def _designs_recorded(need):
    """A need with a result records both designs, their evaluations and the final decision in CC-10's form (B-30)."""
    absent = [field for field in ("designs", "evaluations", "final_decision") if need[field] is None]
    if absent:
        return [_violation(need["rank"], "designs_missing", ", ".join(absent))]
    if not design_record.designs_shaped(need):
        return [_violation(need["rank"], "designs_malformed", "designs, evaluations or final_decision")]
    return []


def _pragmatist_none_explained(need):
    if design_record.design_versions(need, PRAGMATIST) or need["pragmatist_none_reason"]:
        return []
    return [_violation(need["rank"], "pragmatist_none_unexplained", "the pragmatist proposed no design")]


def _kg_concept_ranked(need):
    """The KG design adapts a concept the KG concept judge ranked (B-38)."""
    concept = design_record.kg_concept(need)
    if concept is None or concept in (need["concept_ranking"] or []):
        return []
    return [_violation(need["rank"], "kg_design_not_choice", f"concept {concept}")]


def _kg_library_chosen(need):
    """The KG design keeps the library the KG library judge chose, unless it is a from-scratch build (B-38)."""
    final = design_record.final_version(need, KG)
    if not final or final.get("from_scratch") is True or final.get("library") == design_record.chosen_option(need, final.get("id")):
        return []
    return [_violation(need["rank"], "kg_design_not_choice", f"library {final.get('library')}")]


def _version_missing(version):
    return [field for field in DESIGN_FIELDS if field not in version] + ([] if version.get("sources") else ["sources"])


def _design_fields(need):
    """Every version of every design has the shared form's fields and a non-empty source list (B-37, B-38)."""
    missing = {(side, number, field) for side in SIDES
               for number, version in enumerate(design_record.design_versions(need, side), 1) for field in _version_missing(version)}
    return [_violation(need["rank"], "design_field_missing", f"{side} v{number}: {field}") for side, number, field in sorted(missing)]


def _revisions_keep_choice(need):
    """A revision keeps its design's concept and library (B-39)."""
    changed = [side for side in SIDES if len({(v.get("id"), v.get("library")) for v in design_record.design_versions(need, side)}) > 1]
    return [_violation(need["rank"], "revision_changed_choice", side) for side in changed]


def _evaluations_match_versions(need, side):
    """A side's evaluations number two or three by rule, one per version, in version order."""
    versions, evaluations = design_record.design_versions(need, side), design_record.side_evaluations(need, side)
    numbers = [item.get("version") for item in evaluations]
    return len(evaluations) == design_record.expected_evaluations(evaluations) and numbers == list(range(1, len(versions) + 1))


def _evaluation_count(need):
    wrong = [side for side in SIDES if design_record.design_versions(need, side) and not _evaluations_match_versions(need, side)]
    return [_violation(need["rank"], "evaluation_count", side) for side in wrong]


def _evaluation_malformed(evaluation):
    if not isinstance(evaluation.get("real_fit"), bool):
        return True
    return any(mode.get("severity") not in SEVERITIES or not mode.get("reason") for mode in evaluation["failure_modes"])


def _evaluations_well_formed(need):
    """Each evaluation states real fit and grades every failure mode on the rubric's severities (B-39)."""
    malformed = [item for item in need["evaluations"] if _evaluation_malformed(item)]
    return [_violation(need["rank"], "evaluation_malformed", f"{item.get('side')} v{item.get('version')}") for item in malformed]


def _judge_kept(need):
    """Each design keeps one design judge for all its rounds (B-39)."""
    changed = [side for side in SIDES if len(design_record.side_judges(need, side)) > 1]
    return [_violation(need["rank"], "judge_run_changed", side) for side in changed]


def _judges_separate(need):
    """The two designs' judges differ from each other, the proposers and the final judge (B-39)."""
    agent_runs = need["agent_runs"] or {}
    others = {agent_runs.get(role) for role in PROPOSER_AND_FINAL_ROLES} | {need["final_decision"].get("judge_run")}
    kg_judges, pragmatist_judges = design_record.side_judges(need, KG), design_record.side_judges(need, PRAGMATIST)
    reused = (kg_judges & pragmatist_judges) | ((kg_judges | pragmatist_judges) & (others - {None}))
    return [_violation(need["rank"], "judge_run_reused", run) for run in sorted(reused, key=str)]


def _winner_valid(need):
    """A winner has a design, and its final evaluation has no critical failure mode (B-40)."""
    winner = design_record.winner(need)
    if winner is None:
        return []
    final_modes = design_record.final_evaluation(need, winner).get("failure_modes") or []
    if design_record.design_versions(need, winner) and not any(mode.get("severity") == CRITICAL for mode in final_modes):
        return []
    return [_violation(need["rank"], "winner_invalid", winner)]


def _chosen_is_winner(need):
    """The chosen concept and library are the winner's final design's, or nothing when there is no winner."""
    final = design_record.final_version(need, design_record.winner(need)) if design_record.winner(need) else {}
    expected = (final.get("id"), final.get("library"))
    if (need["chosen_concept"], need["chosen_library"]) == expected:
        return []
    return [_violation(need["rank"], "chosen_not_winner", f"{need['chosen_concept']} / {need['chosen_library']}")]


def _winner_real_fit(need):
    """A decided need rests on its winner's final evaluation stating a real fit (B-31)."""
    if need["result"] != DECIDED or design_record.final_evaluation(need, design_record.winner(need)).get("real_fit") is True:
        return []
    return [_violation(need["rank"], "winner_no_real_fit", design_record.winner(need))]


def _design_checks(need):
    """What the record states about the two designs, their judging and the winner (CQ-48)."""
    if need["result"] is None:
        return []
    recorded = _designs_recorded(need)
    if recorded:
        return recorded
    return [
        *_pragmatist_none_explained(need),
        *_kg_concept_ranked(need),
        *_kg_library_chosen(need),
        *_concept_order(need),
        *_design_fields(need),
        *_revisions_keep_choice(need),
        *_evaluation_count(need),
        *_evaluations_well_formed(need),
        *_judge_kept(need),
        *_judges_separate(need),
        *_winner_valid(need),
        *_chosen_is_winner(need),
        *_winner_real_fit(need),
        *_stated_assumptions_kept(need),
    ]


def _concept_eligible(need, eligible):
    concept = design_record.kg_concept(need)
    if not concept or concept in eligible:
        return []
    return [_violation(need["rank"], "concept_not_eligible", concept)]


def _pragmatist_reached(need, reached):
    """The pragmatist's design is none of the concepts `select` reached, eligible or rejected (B-37)."""
    concept = design_record.final_version(need, PRAGMATIST).get("id")
    if concept not in reached:
        return []
    return [_violation(need["rank"], "pragmatist_reached", concept)]


def _offers_library(row, library):
    offered = {name for item in row["implementations"] for name in (item["library"], item["library_id"])}
    return library in offered or any(library in line for line in row["native"])


def _library_offered(need, eligible):
    concept, library = design_record.kg_concept(need), design_record.final_version(need, KG).get("library")
    if not library or concept not in eligible or _offers_library(eligible[concept], library):
        return []
    return [_violation(need["rank"], "library_not_offered", library)]


def _all_options_failed(need, concept):
    assessed = [item for item in need["options_assessed"] or [] if item.get("concept") == concept]
    options = [option for item in assessed for option in item.get("options") or []]
    return bool(options) and all(option.get("verdict") == FAILED_VERDICT for option in options)


def _concept_order(need):
    """The KG library judge took no concept before every option of an earlier-ranked one failed (B-29)."""
    ranking, concept = need["concept_ranking"] or [], design_record.kg_concept(need)
    if concept not in ranking:
        return []
    passed_over = ranking[: ranking.index(concept)]
    return [_violation(need["rank"], "concept_order", skipped) for skipped in passed_over if not _all_options_failed(need, skipped)]


def _assumption_terms(row):
    return {item["term"] for item in row["conditions"] if item["constraint"] in ("assumptions", "assumptions_denied")}


def _library_version(row, library):
    for item in row["implementations"]:
        if library in (item["library"], item["library_id"]):
            return item["version"]
    return None


def _snapshot_conditions(need, eligible):
    """Terms a decided KG winner must carry forward, as the snapshot records them for its concept and library."""
    if need["result"] != DECIDED or design_record.winner(need) != KG:
        return set()
    row = eligible.get(need["chosen_concept"])
    if row is None:
        return set()
    version = _library_version(row, need["chosen_library"])
    return {*_assumption_terms(row), *({version} if version else ())}


def _omitted(need, owed):
    added = {str(condition.get("value")) for condition in need["conditions_added"] or []}
    return [_violation(need["rank"], "condition_omitted", term) for term in sorted(owed - added)]


def _stated_assumptions_kept(need):
    """A decided pragmatist winner carries forward every assumption its final design states, from its own fields."""
    if need["result"] != DECIDED or design_record.winner(need) != PRAGMATIST:
        return []
    return _omitted(need, {str(term) for term in design_record.final_version(need, PRAGMATIST).get("assumptions") or []})


def _terms_sourced(need):
    request = need["request"] or {}
    cited = {item.get("term") for item in need["request_term_sources"] or [] if item.get("source")}
    terms = {term for field in TERM_FIELDS for term in request.get(field) or []}
    return [_violation(need["rank"], "term_unsourced", term) for term in sorted(terms - cited)]


def _fixed_conditions_kept(need, owed):
    used = set(need["fixed_conditions_used"] or [])
    return [_violation(need["rank"], "fixed_condition_dropped", condition) for condition in sorted(owed - used)]


def _non_decision_conditions(need):
    if need["result"] in (None, DECIDED) or not need["conditions_added"]:
        return []
    return [_violation(need["rank"], "non_decision_added_conditions", need["result"])]


def _roles_sharing_run(agent_runs):
    roles_by_run = {}
    for role, run_id in agent_runs.items():
        roles_by_run.setdefault(run_id, set()).add(role)
    return [roles for roles in roles_by_run.values() if len(roles) > 1]


def _shared_runs(need):
    shared = _roles_sharing_run(need["agent_runs"] or {})
    return [_violation(need["rank"], "shared_agent_run", ", ".join(sorted(roles))) for roles in shared]


def _rerun_checks(need, location, catalogue_path):
    if not need["request"] or need["result"] is None or not design_record.designs_shaped(need):
        return []
    answer, failure = _rerun(need, location, catalogue_path)
    if failure:
        return [failure]
    eligible = {row["id"]: row for row in answer["eligible"]}
    reached = set(eligible) | {row["id"] for row in answer["ineligible_nearest"]}
    return [
        *_concept_eligible(need, eligible),
        *_pragmatist_reached(need, reached),
        *_library_offered(need, eligible),
        *_omitted(need, _snapshot_conditions(need, eligible)),
    ]


def _need_violations(need, classes, owed, location, catalogue_path):
    return [
        *_empty_decided_fields(need),
        *_pattern_class(need, classes),
        *_request_pattern(need),
        *_terms_sourced(need),
        *_fixed_conditions_kept(need, owed),
        *_non_decision_conditions(need),
        *_shared_runs(need),
        *_design_checks(need),
        *_rerun_checks(need, location, catalogue_path),
    ]


def _added_ids(need):
    return {condition.get("id") for condition in need["conditions_added"] or []} if need["result"] == DECIDED else set()


def _sequence_violations(needs, location, catalogue_path):
    classes = selection.pattern_classes(location)
    violations, owed = _rank_order(needs), set()
    for need in needs:
        missing = _missing_need_fields(need)
        if missing:
            violations += missing
            continue
        violations += _need_violations(need, classes, owed, location, catalogue_path)
        owed |= _added_ids(need)
    return violations


def _acknowledged(rulings):
    acknowledgements = (ruling.get("acknowledges") or {} for ruling in rulings)
    return {(item.get("need"), item.get("violation")) for item in acknowledgements}


def _unacknowledged(violations, rulings):
    known = _acknowledged(rulings)
    return [item for item in violations if (item["need"], item["violation"]) not in known]


def _outcome(violations):
    return {"outcome": "record_violations" if violations else "record_ok", "violations": violations}


def check(record_path, snapshot_root, snapshot_name, catalogue_path):
    """Return the record's result (B-32); a run-stopping snapshot failure keeps its own outcome."""
    try:
        record = _read_record(record_path)
    except RecordUnreadable as unreadable:
        return {"outcome": "request_error", "condition": unreadable.condition, "reason": str(unreadable)}
    missing = _missing_top_fields(record)
    if missing:
        return _outcome(missing)
    if not record["needs"]:
        return _outcome(_unacknowledged([_violation(None, "no_needs", "the record has no needs")], record["rulings"]))
    location = SnapshotLocation(snapshot_root, snapshot_name or record["snapshot"])
    return _outcome(_unacknowledged(_sequence_violations(record["needs"], location, catalogue_path), record["rulings"]))
