"""Hard-constraint eligibility and trade-off scoring of encyclopedia entries for one component.

INTENT: One implementation of "does this entry satisfy this contract component, and how well
    does it serve the ranked trade-offs", shared by the query tool and the decision validator so
    selecting and checking can never disagree.
OWNS: Loading the encyclopedia, the hard-constraint rules, the score, the tie tolerance.
INPUTS: `data/algorithms.json`; one component object from a contract's
    `create-contract:requirements` block (see references/contract-template.md).
OUTPUTS: Violation lists (empty = eligible) and scores in [0, 1].
INVARIANTS: A missing fact makes an entry ineligible for a constraint that needs it (fail
    closed). The score depends only on declared ratings and the contract's weights. A bound's
    operation name is resolved only inside the component's own problem classes (vocab.operations).
    It fails closed, never picks one, when the name is an alias in one of those classes and canonical
    or recorded verbatim in another, or an alias of two different names. A name canonical in two
    classes with different meanings (`search`: key search vs pattern search) is NOT detected; the
    problem gate, which runs first, keeps the wrong class's entries out.
EXCLUDES: Semantic fit to the objective (select-algorithm's judges own that).
SOURCE_OF_TRUTH: none — skill-internal rules stated in references/algorithm-selection.md.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

import complexity

import os

DATA = Path(os.environ.get("CREATE_CONTRACT_ENCYCLOPEDIA", Path(__file__).resolve().parent.parent / "data" / "algorithms.json"))
PRIMARY_KINDS = ("algorithm", "data_structure")
TIE_TOLERANCE = 0.90  # a choice within 90% of the best eligible score counts as "roughly the same"
# Process faults are ordered; transient (arbitrary state corruption, self-stabilisation) is a separate
# dimension: crash/omission/Byzantine tolerance does not imply recovery from corrupted state.
FAILURE_ORDER = ["none", "crash", "omission", "byzantine"]
# oracle_calls counts calls to a black-box model, tool or environment one after another (agent loops, RL).
SEQUENTIAL_MODELS = ("comparison", "word_ram", "real_ram", "pointer_machine", "cell_probe", "external_memory",
                     "cache_oblivious", "streaming", "oracle_calls")
TIMING_COVERS = {
    "asynchronous": {"asynchronous", "partially_synchronous", "synchronous"},
    "partially_synchronous": {"partially_synchronous", "synchronous"},
    "synchronous": {"synchronous"},
}


@lru_cache(maxsize=1)
def load(path: str = str(DATA)) -> dict:
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def entries_by_id(book: dict) -> dict[str, dict]:
    return {entry["id"]: entry for entry in book["entries"]}


class AmbiguousOperationError(ValueError):
    """A bound's operation name means different operations in two of the component's classes."""


def class_aliases(operations: dict, problem_class: str) -> dict[str, str]:
    """{alias: canonical} for one class of vocab.operations; {} for a class with no vocabulary."""
    return {alias: canonical for canonical, spec in operations.get(problem_class, {}).items()
            for alias in spec["aliases"]}


def recorded_operations(book: dict, problem_classes: list[str]) -> set[str]:
    """Every operation name recorded by an entry whose primary class is one of these classes."""
    return {cost["operation"] for entry in book["entries"]
            if entry["problem_class"] in problem_classes
            for cost in entry["costs"] if cost["operation"]}


def _class_meaning(book: dict, problem_class: str, name: str) -> str | None:
    """What `name` means in one class: itself when declared canonical or recorded verbatim there,
    its canonical when declared an alias there, None when the class does not use it."""
    vocabulary = book["vocab"].get("operations", {})
    aliases = class_aliases(vocabulary, problem_class)
    if name in aliases:
        return aliases[name]
    declared = vocabulary.get(problem_class, {})
    if name in declared or name in recorded_operations(book, [problem_class]):
        return name
    return None


def canonical_operation(book: dict, problem_classes: list[str], name: str | None) -> str | None:
    """The canonical name of a bound's operation inside the component's classes.

    Records are canonical in their own classes (validate_encyclopedia enforces it), so only the
    bound side is resolved. Scoping by the component's classes keeps union-find `find` and a
    suffix array's `lookup` apart from a dictionary search. A name that is an alias in one listed
    class and canonical or recorded verbatim in another, or an alias of two different names,
    raises instead of choosing (M11). A name canonical in two listed classes is returned as is,
    even when the meanings differ; the component's problem gate is what separates those.
    """
    if name is None:
        return None
    meanings = {_class_meaning(book, problem_class, name) for problem_class in problem_classes}
    meanings.discard(None)
    if len(meanings) > 1:
        raise AmbiguousOperationError(
            f"operation {name!r} names {sorted(meanings)} across {problem_classes}")
    return meanings.pop() if meanings else name


def _cost_ok(entry: dict, bound: dict, relations: dict) -> bool:
    wanted = complexity.parse(bound["expr"])
    # No models named: a sequential bound. A PRAM or work-span "time" record must not satisfy it.
    models = set(bound.get("models") or SEQUENTIAL_MODELS)
    for cost in entry["costs"]:
        if cost["bound"] == "Omega" or cost.get("incomplete") or cost["measure"] != bound["measure"]:
            continue
        if cost["operation"] != bound.get("operation"):
            continue
        if models and cost["model"] not in models:
            continue
        if complexity.case_satisfies(bound["case"], cost["case"]) and complexity.sum_leq(
            cost["terms"], wanted, relations
        ):
            return True
    return False


def violations(entry: dict, component: dict, book: dict | None = None) -> list[str]:
    """Return every hard constraint of the component the entry fails; [] means eligible.

    Bound operation names resolve against `book` (default: the loaded encyclopedia), the same
    book ranked() screens with, so both resolve a name identically.
    """
    out: list[str] = []
    if entry["kind"] not in PRIMARY_KINDS or entry["problem_class"] in ("analysis_technique", "design_paradigm"):
        # Techniques, paradigms and analysis methods guide a design (also_uses / see_also) but carry
        # representative or proof-only costs, so they are never the component's concrete choice.
        out.append(f"kind: a {entry['kind']} cannot be a primary choice (only algorithms and data structures)")
    if not any(c["bound"] != "Omega" and not c.get("incomplete") for c in entry["costs"]):
        # Lower bounds and impossibility results say what cannot be done; they never solve a component.
        out.append("costs: no complete upper-bound record (lower bound or impossibility result)")
    problem = component.get("problem")
    if not problem:
        out.append("component: name its problem (query_encyclopedia.py problems --class <class>)")
    elif problem not in entry.get("solves", []):
        # Classes are coarse (selection and sorting share sort_select); the problem id is what
        # proves the entry computes the required output (re-audit: median-of-medians as a sort).
        out.append(f"problem: entry does not declare that it solves {problem!r}")
    if entry["problem_class"] not in component["problem_classes"]:
        # Secondary classes help search but do not prove the entry solves that class's problem
        # (accuracy audit: BFS under graph_paths, k-clique listing under graph_hard), so fail closed.
        out.append(f"problem_class: primary class {entry['problem_class']} not in {component['problem_classes']}"
                   + (" (matches a secondary class only)" if set(entry["secondary_classes"]) & set(component["problem_classes"]) else ""))
    if entry["determinism"] not in component["determinism_allowed"]:
        out.append(f"determinism: {entry['determinism']} not allowed")
    if entry["exactness"] not in component["exactness_allowed"]:
        out.append(f"exactness: {entry['exactness']} not allowed")
    missing_modes = set(component.get("modes_required", [])) - set(entry["modes"])
    if missing_modes:
        out.append(f"modes: lacks {sorted(missing_modes)}")
    unmet = set(entry["assumptions"]) - set(component.get("assumptions_guaranteed", []))
    if unmet:
        out.append(f"assumptions: inputs do not guarantee {sorted(unmet)}")
    for flag in ("stable", "in_place"):
        if component.get(f"{flag}_required") and entry[flag] is not True:
            out.append(f"{flag}: required")
    out.extend(_distributed_violations(entry, component.get("distributed")))
    relations = complexity.parse_relations(component.get("param_relations"))
    for bound in component.get("cost_bounds", []):
        out.extend(_bound_violations(entry, bound, component["problem_classes"], book or load(),
                                     relations))
    loc_budget = min(int(component.get("loc_budget", 500)), 500)  # the 500-line from-scratch ceiling
    if not _has_library(entry) and entry["from_scratch"]["loc_estimate"] > loc_budget:
        out.append(f"loc: no library and from-scratch estimate {entry['from_scratch']['loc_estimate']} > {loc_budget}")
    return out


OPERATIONS_HINT = "see query_encyclopedia.py operations --class <class>"


def operation_known(book: dict, problem_classes: list[str], name: str | None) -> bool:
    """True for a whole-algorithm bound or a name some listed class declares or records."""
    return name is None or any(_class_meaning(book, problem_class, name)
                               for problem_class in problem_classes)


def _bound_violations(entry: dict, bound: dict, problem_classes: list[str], book: dict,
                      relations: dict) -> list[str]:
    """The one cost bound the entry fails, named by its canonical operation; an ambiguous or
    unknown name fails closed for every entry and says where the class's names are listed (M11)."""
    try:
        name = canonical_operation(book, problem_classes, bound.get("operation"))
    except AmbiguousOperationError as exc:
        return [f"cost: {exc}; name the bound with one class's canonical operation "
                f"({OPERATIONS_HINT})"]
    if not operation_known(book, problem_classes, name):
        return [f"cost: {name!r} is not an operation of {problem_classes} ({OPERATIONS_HINT})"]
    if _cost_ok(entry, {**bound, "operation": name}, relations):
        return []
    op = name or "whole"
    return [f"cost: no {bound['case']} {bound['measure']} ({op}) record within O({bound['expr']})"]


def _has_library(entry: dict) -> bool:
    """A reliable implementation exists: a Python library, or an exact mature Rust/C++ one that Python
    reaches through an existing binding or the shipped wrapper (then the wrapper is the code to own)."""
    # A substitute gives the capability without implementing this algorithm (library review), so it
    # never counts as the entry's library.
    if any(impl["maturity"] in ("stdlib", "mature", "maintained") and not _substitute(impl)
           for impl in entry["implementations"]):
        return True
    return any(native["fit"] == "exact" and not _substitute(native)
               and (native["python_binding"]["existing_package"] or native["python_binding"]["wrapper_dir"])
               for native in entry.get("native_implementations", []))


def _substitute(record: dict) -> bool:
    return bool((record.get("assessment") or {}).get("substitute"))


def _distributed_violations(entry: dict, wanted: dict | None) -> list[str]:
    if not wanted:
        return []
    model = entry["distributed_model"]
    if model is None:
        return ["distributed: entry declares no distributed model"]
    out = []
    # Unknown names fail closed (round-3 audit: "crash_recovery" made every entry eligible).
    if wanted.get("timing") not in TIMING_COVERS:
        return [f"distributed.timing: {wanted.get('timing')!r} is not one of {sorted(TIMING_COVERS)}"]
    if wanted.get("failures") not in (*FAILURE_ORDER, "transient"):
        return [f"distributed.failures: {wanted.get('failures')!r} is not one of {[*FAILURE_ORDER, 'transient']}"]
    if wanted["timing"] not in TIMING_COVERS[model["timing"]]:
        out.append(f"distributed.timing: entry assumes {model['timing']}, contract has {wanted['timing']}")
    have, need = model["failures"], wanted["failures"]
    if (need == "transient") != (have == "transient") and need != "none":
        out.append(f"distributed.failures: entry tolerates {have}, contract needs {need}")
    elif need in FAILURE_ORDER and have in FAILURE_ORDER and FAILURE_ORDER.index(have) < FAILURE_ORDER.index(need):
        out.append(f"distributed.failures: entry tolerates {have}, contract needs {need}")
    if wanted.get("communication") and wanted["communication"] != model["communication"]:
        out.append("distributed.communication: mismatch")
    return out


def score(entry: dict, weights: dict[str, float]) -> float:
    """Weighted mean rating on the contract's trade-off weights, scaled to [0, 1]."""
    total = sum(weights.values())
    if total <= 0:
        return 0.0
    ratings = entry["characteristics"]
    return round(sum(w * ratings[k] for k, w in weights.items()) / (5 * total), 4)


def ranked(book: dict, component: dict) -> list[tuple[dict, float, list[str]]]:
    """All entries in the component's classes: (entry, score, violations), eligible first, best first."""
    wanted = set(component["problem_classes"])
    rows = []
    for entry in book["entries"]:
        if not ({entry["problem_class"], *entry["secondary_classes"]} & wanted):
            continue
        rows.append((entry, score(entry, component["weights"]),
                     violations(entry, component, book)))
    rows.sort(key=lambda row: (bool(row[2]), -row[1], row[0]["id"]))
    return rows
