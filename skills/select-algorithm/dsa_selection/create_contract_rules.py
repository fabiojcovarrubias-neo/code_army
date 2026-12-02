"""INTENT: use create-contract's own selection rules on one concept record, turning its booleans into outcomes.

OWNS: locating and lazily importing the skill's `scripts`; the guards that keep missing or wrong-typed
    record values away from imported functions; CC-6's decidability test; operation resolution over class rows;
    which libraries an entry may offer, and their shortlist forms (EDGE-2).
INVARIANTS: an imported function only sees data of the form it reads, so a catalogue gap is `unresolved`
    and never an exception or a rejection (EDGE-6); nothing is written into the skill.
EXCLUDES: which constraints a request sets and their order (`selection`); the rule formulas themselves,
    which live in create-contract's `scripts`. This tool ships a pinned, unmodified copy of the three it
    imports in `create_contract_scripts/` (SHA-256: complexity.py 55ceddbc...747f, encyclopedia.py
    63e06a77...cfcdf, query_encyclopedia.py 0399d498...9c9f); `CREATE_CONTRACT_SCRIPTS` points at another copy.
SOURCE_OF_TRUTH: dsa_selection_contract CC-10 "create_contract_rules", CC-6 decidability, EDGE-2, EDGE-6, CC-12 CP4,
    CC-2 "How select decides" (the two meanings of rejected for libraries).
"""

import importlib
import os
import sys
from collections import namedtuple
from functools import lru_cache
from pathlib import Path

SCRIPTS_OVERRIDE = "CREATE_CONTRACT_SCRIPTS"
DEFAULT_SCRIPTS = Path(__file__).resolve().parent / "create_contract_scripts"
MAX_LOC_BUDGET = 500
# Far above any rating, power or weight, and low enough that the skill's float arithmetic cannot overflow.
NUMBER_LIMIT = 1e100
SATISFIED = "satisfied"
VIOLATED = "violated"
UNRESOLVED = "unresolved"
UNKNOWN_LANGUAGE = "UNKNOWN"
PYTHON_ECOSYSTEMS = {"pypi", "stdlib"}
NATIVE_LINE_FIELDS = {"language", "library", "version_checked", "license", "fit"}
NATIVE_BINDING_FIELDS = {"existing_package", "wrapper_dir", "mechanism", "build_verified"}
# Every name this adapter reads from the skill, so a changed skill fails at the import seam.
REQUIRED_NAMES = {
    "encyclopedia": (
        "score",
        "TIE_TOLERANCE",
        "SEQUENTIAL_MODELS",
        "TIMING_COVERS",
        "FAILURE_ORDER",
        "_cost_ok",
        "_distributed_violations",
        "_has_library",
    ),
    "complexity": ("KEYS", "parse", "substitute", "case_satisfies"),
    "query_encyclopedia": ("_verdict", "_warnings", "_native_line"),
}
Skill = namedtuple("Skill", "encyclopedia complexity shortlist")


class RulesUnavailable(Exception):
    """The skill's `scripts` cannot be used; `find` does not need them, `select` does."""


class RequestOutsideRules(Exception):
    """A request's bound, relation or distributed name is outside what create-contract's rules can read."""


def _imported(module_name):
    try:
        module = importlib.import_module(module_name)
    except Exception as failed:
        # Any failure, not only ImportError: CC-10 gives every failed import one outcome, and OR-1
        # expects a changed skill here, whose code may raise anything while it loads.
        raise RulesUnavailable(f"rules_unavailable: {module_name}: {failed}") from failed
    absent = [name for name in REQUIRED_NAMES[module_name] if not hasattr(module, name)]
    if absent:
        raise RulesUnavailable(f"rules_unavailable: {module_name} lacks {absent}")
    return module


@lru_cache(maxsize=1)
def _skill():
    """Import the skill's modules once, writing no bytecode beside them (CC-12 CP4)."""
    sys.dont_write_bytecode = True
    sys.path.append(os.environ.get(SCRIPTS_OVERRIDE) or str(DEFAULT_SCRIPTS))
    return Skill(_imported("encyclopedia"), _imported("complexity"), _imported("query_encyclopedia"))


def require_available():
    """Raise RulesUnavailable unless the skill's rules can be used."""
    _skill()


def tie_tolerance():
    return _skill().encyclopedia.TIE_TOLERANCE


def is_number(value):
    """A finite number the skill's arithmetic can carry; the comparison is also false for NaN."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and abs(value) < NUMBER_LIMIT


def unrated(entry, weights):
    """The weighted rating names the record lacks or holds in a form that is not a number, sorted."""
    ratings = entry.get("characteristics") or {}
    return sorted(name for name in weights if not is_number(ratings.get(name)))


def score_entry(entry, weights):
    """create-contract's score, or None when a weighted rating cannot be read (CC-10)."""
    return None if unrated(entry, weights) else _skill().encyclopedia.score(entry, weights)


def parsed_bound(expression):
    """A request's expression in the skill's grammar; a bad one is the request's defect, not the record's."""
    try:
        bound = _skill().complexity.parse(expression)
    except (ValueError, RecursionError) as unreadable:
        raise RequestOutsideRules(f"unparseable_bound: {type(unreadable).__name__}") from unreadable
    if not all(_is_term(term) for term in bound):
        # A huge exponent parses to inf or nan, which compares as if a record exceeded the bound.
        raise RequestOutsideRules("unparseable_bound: an exponent is too large to compare")
    return bound


def parsed_relations(raw_relations):
    return {variable: parsed_bound(expression) for variable, expression in (raw_relations or {}).items()}


def _are_powers(powers):
    """One variable's powers: at least one, each named in the skill's grammar. `{}` says nothing about growth."""
    return (
        isinstance(powers, dict)
        and bool(powers)
        and set(powers) <= set(_skill().complexity.KEYS)
        and all(is_number(power) for power in powers.values())
    )


def _is_term(term):
    """`{}` is the parser's own form of O(1), so a term may name no variable."""
    return isinstance(term, dict) and all(_are_powers(powers) for powers in term.values())


def _is_readable_cost(cost):
    """The form `_cost_ok` and `complexity` read; anything else says nothing about a bound."""
    return (
        isinstance(cost, dict)
        and isinstance(cost.get("operation", ""), (str, type(None)))
        and "operation" in cost
        and all(isinstance(cost.get(key), str) for key in ("measure", "model", "case", "bound"))
        and isinstance(cost.get("terms"), list)
        and bool(cost["terms"])  # `sum_leq` is vacuously true on no terms, so an empty list would meet any bound
        and all(_is_term(term) for term in cost["terms"])
    )


def _matches_bound(cost, bound, operation):
    """CC-6: a complete upper-bound record on the bound's operation, measure, models and a compatible case."""
    skill = _skill()
    models = set(bound.get("models") or skill.encyclopedia.SEQUENTIAL_MODELS)
    return (
        cost["bound"] != "Omega"
        and not cost.get("incomplete")
        and cost["measure"] == bound["measure"]
        and cost["operation"] == operation
        and cost["model"] in models
        and skill.complexity.case_satisfies(bound["case"], cost["case"])
    )


def _term_is_comparable(term, bound_variables, relations):
    """CC-12 CP2: a term's variables appear in the bound directly or after `param_relations`."""
    return set(term) <= bound_variables or set(_skill().complexity.substitute(term, relations)) <= bound_variables


def _is_decidable(cost, bound, operation, relations):
    bound_variables = {variable for term in parsed_bound(bound["expr"]) for variable in term}
    return _matches_bound(cost, bound, operation) and all(
        _term_is_comparable(term, bound_variables, relations) for term in cost["terms"]
    )


def _class_meaning(class_row, name):
    """`name` in one class: its canonical when an alias, itself when declared or recorded, else None."""
    operations = class_row["operations"]
    aliases = {alias: canonical for canonical, operation in operations.items() for alias in operation["aliases"]}
    if name in aliases:
        return aliases[name]
    return name if name in operations or name in class_row["recorded"] else None


def _operation_meanings(name, class_rows):
    """The canonical names a bound's operation has in these classes; a name no class uses stands for itself."""
    if name is None:
        return {None}
    meanings = {_class_meaning(class_row, name) for class_row in class_rows} - {None}
    return meanings or {name}


def cost_outcome(entry, bound, relations, class_rows):
    """CC-6: run `_cost_ok` only on records that speak to the bound; with none the bound is unresolved.

    A name meaning two operations across the classes selects no record, so it is unresolved too:
    the catalogue does not contradict the request.
    """
    meanings = _operation_meanings(bound.get("operation"), class_rows)
    if len(meanings) != 1:
        return UNRESOLVED
    operation = next(iter(meanings))
    readable = [cost for cost in entry.get("costs") or [] if _is_readable_cost(cost)]
    decidable = [cost for cost in readable if _is_decidable(cost, bound, operation, relations)]
    if not decidable:
        return UNRESOLVED
    resolved_bound = {**bound, "operation": operation}
    return SATISFIED if _skill().encyclopedia._cost_ok({"costs": decidable}, resolved_bound, relations) else VIOLATED


def check_request(request):
    """Raise RequestOutsideRules on what the skill cannot read, independently of what any record holds.

    Without this a bad expression surfaces only when some record is compared, and `_distributed_violations`
    reports a bad name as a violation, which would reject concepts no record contradicts (EDGE-6).
    """
    parsed_relations(request.get("param_relations"))
    for bound in request.get("cost_bounds") or []:
        parsed_bound(bound["expr"])
    wanted = request.get("distributed")
    if wanted:
        _check_distributed_names(wanted)


def _check_distributed_names(wanted):
    encyclopedia = _skill().encyclopedia
    known = wanted.get("timing") in encyclopedia.TIMING_COVERS
    if not known or wanted.get("failures") not in (*encyclopedia.FAILURE_ORDER, "transient"):
        raise RequestOutsideRules(f"unknown_distributed_names: {wanted}")


def _is_readable_model(model):
    """The form `_distributed_violations` reads, with values it can compare."""
    encyclopedia = _skill().encyclopedia
    return (
        isinstance(model, dict)
        and isinstance(model.get("timing"), str)
        and model["timing"] in encyclopedia.TIMING_COVERS
        and model.get("failures") in (*encyclopedia.FAILURE_ORDER, "transient")
        and isinstance(model.get("communication"), str)
    )


def distributed_outcome(entry, wanted):
    """EDGE-6: a null or unreadable recorded model is unresolved; only a readable one can contradict."""
    model = entry.get("distributed_model")
    if not _is_readable_model(model):
        return UNRESOLVED
    return VIOLATED if _skill().encyclopedia._distributed_violations(entry, wanted) else SATISFIED


def _is_readable_implementation(record):
    """The form `_has_library` reads; a display field it never reads cannot change usability (CC-2)."""
    return (
        isinstance(record, dict)
        and isinstance(record.get("maturity"), str)
        and isinstance(record.get("assessment"), (dict, type(None)))
    )


def _is_readable_native(record):
    """The form `_has_library` reads, as for an implementation."""
    binding = record.get("python_binding") if isinstance(record, dict) else None
    return (
        isinstance(binding, dict)
        and {"existing_package", "wrapper_dir"} <= set(binding)
        and "fit" in record
        and isinstance(record.get("assessment"), (dict, type(None)))
    )


def _is_listable_assessment(assessment):
    """The form `_verdict` and `_warnings` read."""
    if assessment is None:
        return True
    return (
        isinstance(assessment, dict)
        and isinstance(assessment.get("verdict", ""), str)
        and isinstance(assessment.get("fails_when", []), list)
        and isinstance(assessment.get("pitfalls", []), list)
    )


def _is_listable_implementation(record):
    """The form an implementation row reads, so one bad record cannot lose the whole trace."""
    return (
        isinstance(record, dict)
        and isinstance(record.get("library"), str)
        and _is_listable_assessment(record.get("assessment"))
    )


def _is_listable_native(record):
    """The form `_native_line` reads, so one bad record cannot lose the whole trace."""
    return (
        _is_readable_native(record)
        and isinstance(record.get("library"), str)
        and NATIVE_LINE_FIELDS <= set(record)
        and NATIVE_BINDING_FIELDS <= set(record["python_binding"])
        and _is_listable_assessment(record.get("assessment"))
    )


def _records(entry, section):
    listed = entry.get(section)
    return listed if isinstance(listed, list) else []


def _reject_rated(entry, artifacts):
    """{library id: reason} for the libraries this entry lists whose own record says reject."""
    records = [*_records(entry, "implementations"), *_records(entry, "native_implementations")]
    linked = {record.get("library_id") for record in records if isinstance(record, dict)} & set(artifacts)
    return {
        library_id: artifacts[library_id].get("recommendation_reason")
        for library_id in linked
        if artifacts[library_id].get("recommendation") == "reject"
    }


def _entry_blocks(entry):
    """{library: reason} from this entry's own `rejected` list, whose items may name no library record."""
    items = [item for item in _records(entry, "rejected") if isinstance(item, dict)]
    return {item["library"]: item.get("reason") for item in items if isinstance(item.get("library"), str)}


def _blocked_libraries(entry, artifacts):
    """Every library this entry may not offer, the entry's own reason winning as `REJECTED` edges do (CC-2)."""
    return {**_reject_rated(entry, artifacts), **_entry_blocks(entry)}


def _is_blocked(record, blocked):
    """Reject-rated or entry-blocked: withheld, and shown in `rejected_libraries` with its reason."""
    return isinstance(record, dict) and record.get("library_id") in blocked


def _is_unpublished(record, artifacts):
    """Names no published artifact: withheld, with no recorded reason to show."""
    return isinstance(record, dict) and record.get("library_id") not in artifacts


def _offered(entry, section, artifacts):
    """CC-10's filter. A record that is not an object names nothing, so it stays for the form checks."""
    blocked = _blocked_libraries(entry, artifacts)
    allowed = [record for record in _records(entry, section) if not _is_blocked(record, blocked)]
    return [record for record in allowed if not _is_unpublished(record, artifacts)]


def _offers_in_form(entry, section, in_form, artifacts):
    return [record for record in _offered(entry, section, artifacts) if in_form(record)]


def _sections_are_lists(entry):
    return isinstance(entry.get("implementations"), list) and isinstance(entry.get("native_implementations") or [], list)


def _all_offers_readable(entry, artifacts):
    return all(map(_is_readable_implementation, _offered(entry, "implementations", artifacts))) and all(
        map(_is_readable_native, _offered(entry, "native_implementations", artifacts))
    )


def usable_implementation(entry, artifacts):
    """Whether `_has_library` accepts the entry after CC-10's filter: `satisfied`, `violated`, or `unresolved` when
    an unreadable record could have changed the answer. A readable usable record settles it whatever sits beside it."""
    readable = {
        "implementations": _offers_in_form(entry, "implementations", _is_readable_implementation, artifacts),
        "native_implementations": _offers_in_form(entry, "native_implementations", _is_readable_native, artifacts),
    }
    if _skill().encyclopedia._has_library(readable):
        return SATISFIED
    return VIOLATED if _sections_are_lists(entry) and _all_offers_readable(entry, artifacts) else UNRESOLVED


def _dossier(artifact):
    """The part of a library's record `_warnings` reads, keeping only incompatibilities of the form it reads."""
    items = _records(artifact, "incompatibilities")
    return {"incompatibilities": [i for i in items if isinstance(i, dict) and {"with", "problem"} <= set(i)]}


def _warnings(record, artifacts):
    library_id = record["library_id"]
    return _skill().shortlist._warnings(record, {library_id: _dossier(artifacts[library_id])})


def _language(record, artifacts):
    """B-8: only a Python ecosystem is known to mean Python here; the catalogue records no other language."""
    return "python" if artifacts[record["library_id"]].get("ecosystem") in PYTHON_ECOSYSTEMS else UNKNOWN_LANGUAGE


def _implementation_row(record, artifacts):
    return {
        "library": record["library"],
        "library_id": record["library_id"],
        "language": _language(record, artifacts),
        "version": record.get("version_checked"),
        "verdict": _skill().shortlist._verdict(record),
    }


def _unlisted(entry, section, in_form, artifacts):
    return [section for record in _offered(entry, section, artifacts) if not in_form(record)]


def unlisted_sections(entry, artifacts):
    """One section name per offered record `library_view` cannot show, so a dropped record is reported, not silent."""
    return [
        *_unlisted(entry, "implementations", _is_listable_implementation, artifacts),
        *_unlisted(entry, "native_implementations", _is_listable_native, artifacts),
    ]


def library_view(entry, artifacts):
    """EDGE-2 in the shortlist's forms: what is offered, what is blocked and why, and the no-usable flag.

    The flag is up unless a usable implementation is known: an unresolved answer never reads as usable.
    """
    implementations = _offers_in_form(entry, "implementations", _is_listable_implementation, artifacts)
    natives = _offers_in_form(entry, "native_implementations", _is_listable_native, artifacts)
    blocked = _blocked_libraries(entry, artifacts)
    return {
        "implementations": [_implementation_row(record, artifacts) for record in implementations],
        "warnings": {record["library"]: _warnings(record, artifacts) for record in [*implementations, *natives]},
        "native": [_skill().shortlist._native_line(record) for record in natives],
        "rejected_libraries": [{"library": library, "reason": reason} for library, reason in sorted(blocked.items())],
        "no_usable_implementation": usable_implementation(entry, artifacts) != SATISFIED,
    }


def loc_outcome(entry, loc_budget, artifacts):
    """B-5: only no usable library and a recorded estimate over min(budget, 500) rejects (CC-2)."""
    library = usable_implementation(entry, artifacts)
    if library != VIOLATED:
        return library
    from_scratch = entry.get("from_scratch")
    estimate = from_scratch.get("loc_estimate") if isinstance(from_scratch, dict) else None
    if not is_number(estimate):
        return UNRESOLVED
    budget = MAX_LOC_BUDGET if loc_budget is None else min(loc_budget, MAX_LOC_BUDGET)
    return VIOLATED if estimate > budget else SATISFIED
