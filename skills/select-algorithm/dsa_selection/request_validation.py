"""INTENT: turn a request file into a component whose field forms the selector can rely on, or a typed error.

OWNS: reading the request file; which fields a component may hold and the form of each; which ids it names;
    the condition each of these failures names.
INVARIANTS: after `check_request_form`, a value of the wrong form can no longer surface as a snapshot failure,
    and a named id is a non-empty string, so an empty id can never match a pattern row's null `problem_id`.
EXCLUDES: whether an id or term exists in the snapshot, and the framework check (`selection`).
SOURCE_OF_TRUTH: dsa_selection_contract B-4, B-19, EDGE-10, CC-2 "What a request contains",
    CC-12 CP4 "request-file parsing", CC-12 CP6 (framework fields stay known when `framework` is false).
"""

import json
from pathlib import Path

from create_contract_rules import is_number


class RequestInvalid(Exception):
    """A request cannot be read as one component naming its patterns; `condition` names why (B-19, EDGE-10)."""

    def __init__(self, condition, reason):
        super().__init__(reason)
        self.condition = condition


def _is_text(value):
    return isinstance(value, str) and bool(value)


def _is_text_list(value):
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def _is_weight(value):
    return is_number(value) and value >= 0


def _is_weights(value):
    """create-contract's rule: finite and non-negative with a positive sum, so an empty mapping fails."""
    return isinstance(value, dict) and all(_is_weight(weight) for weight in value.values()) and sum(value.values()) > 0


def _is_relations(value):
    return isinstance(value, dict) and all(_is_text(expression) for expression in value.values())


def _is_distributed(value):
    return isinstance(value, dict) and all(isinstance(item, (str, type(None))) for item in value.values())


def _is_flag(value):
    return isinstance(value, bool)


def _is_cost_bound(bound):
    return (
        isinstance(bound, dict)
        and all(_is_text(bound.get(key)) for key in ("measure", "case", "expr"))
        and isinstance(bound.get("operation"), (str, type(None)))
        and _is_text_list(bound.get("models") or [])
    )


def _is_cost_bounds(value):
    return isinstance(value, list) and all(_is_cost_bound(bound) for bound in value)


# An absent or null optional field is not a defect: create-contract's components write nulls.
FIELD_FORMS = {
    "problem_classes": _is_text_list,
    "determinism_allowed": _is_text_list,
    "exactness_allowed": _is_text_list,
    "modes_required": _is_text_list,
    "assumptions_guaranteed": _is_text_list,
    "assumptions_denied": _is_text_list,
    "weights": _is_weights,
    "loc_budget": is_number,
    "stable_required": _is_flag,
    "in_place_required": _is_flag,
    "param_relations": _is_relations,
    "distributed": _is_distributed,
    "cost_bounds": _is_cost_bounds,
    "framework": _is_flag,
}
# Fields accepted but never read by selection; `patterns` and `problem` have their own check (`named_ids`).
UNCHECKED_FIELDS = {"id", "summary", "params", "scale", "edge_cases", "tradeoffs", "framework_reason", "sources", "pinned_version"}
KNOWN_FIELDS = {*FIELD_FORMS, *UNCHECKED_FIELDS, "patterns", "problem"}
# A field whose malformed value is its own EDGE-10 condition; any other is `malformed_field`.
FIELD_CONDITIONS = {"weights": "invalid_weights"}


def named_ids(request):
    """The ids a form-checked request names: `patterns` is given instead of `problem`, never with it (B-4)."""
    return [request["problem"]] if "problem" in request else request["patterns"]


def _check_one_id_field(request):
    if "patterns" in request and "problem" in request:
        raise RequestInvalid("patterns_and_problem", "give only one of `patterns` and `problem`")
    if "patterns" not in request and "problem" not in request:
        raise RequestInvalid("no_patterns_or_problem", "give one of `patterns` and `problem`")


def _check_named_id_form(request):
    named = named_ids(request)
    if not (isinstance(named, list) and named and all(_is_text(name) for name in named)):
        raise RequestInvalid("malformed_field", "name at least one id, each a non-empty string")


def _check_known_fields(request):
    unknown = sorted(set(request) - KNOWN_FIELDS)
    if unknown:
        raise RequestInvalid("unknown_field", f"unknown fields {unknown}")


def _check_field_forms(request):
    for field, is_valid in FIELD_FORMS.items():
        if request.get(field) is not None and not is_valid(request[field]):
            raise RequestInvalid(FIELD_CONDITIONS.get(field, "malformed_field"), f"field `{field}` has the wrong form")


def _check_assumptions_agree(request):
    both = set(request.get("assumptions_guaranteed") or ()) & set(request.get("assumptions_denied") or ())
    if both:
        raise RequestInvalid("guaranteed_and_denied", f"both guaranteed and denied: {sorted(both)}")


def parse_request(request_path):
    """Return one JSON file's object, unchecked, so the framework check can precede the form rules (CC-2)."""
    try:
        request = json.loads(Path(request_path).read_text(encoding="utf-8"))
    except OSError as unreadable:
        raise RequestInvalid("unreadable_file", str(unreadable)) from unreadable
    except (ValueError, RecursionError) as unparseable:
        raise RequestInvalid("unparseable_json", f"{type(unparseable).__name__}: {unparseable}") from unparseable
    if not isinstance(request, dict):
        raise RequestInvalid("not_an_object", "a request is one JSON object")
    return request


def check_request_form(request):
    """Raise RequestInvalid on every EDGE-10 condition that needs no snapshot; the field forms come before the
    guaranteed-and-denied comparison, which relies on them."""
    _check_known_fields(request)
    _check_one_id_field(request)
    _check_named_id_form(request)
    _check_field_forms(request)
    _check_assumptions_agree(request)
