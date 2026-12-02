"""Helpers for the `select` proofs (seam S-3): drive the command, read its printed trace, shape copies.

The plan fixes the top-level keys (Task 25). The keys below them are this proof's reading, because
CC-12 leaves them to the plan and the plan leaves them open:

- `eligible` rows: `id`, `score`, `within_tolerance`, `fit`, `conditions`, `complexity`,
  `implementations`, `evidence`, `source_fields`, `warnings`, `native`, `rejected_libraries`,
  `no_usable_implementation`.
- `ineligible_nearest` rows: `id`, `score`, `violations`, plus the three library keys `native`,
  `rejected_libraries`, `no_usable_implementation`.
- a violation: `constraint`, `source_field`, `reason`. A condition: `constraint`, `term`, `outcome`,
  `source_field`. A top-level `unresolved` item: `id`, `constraint`, `term`.
- `constraint` is the request field that set the constraint, plus the names in `NOT_A_CONCRETE_CHOICE`,
  `NO_COMPLETE_COST`, `NOT_SUPPORTED`, `ASSUMPTION`, `PRECONDITION` and `RATING`.
"""
import copy
import json
import subprocess
import sys
import tempfile
from collections import namedtuple
from pathlib import Path

from build_support import added_concept, concept_row, entry, published_build
from conftest import REAL, TOOL, run

SSSP_NONNEG = "sssp-nonneg-weights"
SSSP_GENERAL = "sssp-general-weights"
DENIED_TERM = "nonneg_weights"
UNKNOWN_ID = "no-such-behaviour"

NOT_A_CONCRETE_CHOICE = "concrete_choice"
NO_COMPLETE_COST = "complete_cost"
NOT_SUPPORTED = "pattern_support"
DENIED = "assumptions_denied"
ASSUMPTION = "assumptions"
PRECONDITION = "preconditions"
RATING = "ratings"

ONLY_PERFORMANCE = {"performance": 1}

Built = namedtuple("Built", "catalogue root")


def request_for(**fields):
    """One component in create-contract's shape; a field given as None is left out."""
    component = {"id": "component", "summary": "a defined behaviour", "weights": ONLY_PERFORMANCE,
                 **fields}
    return {key: value for key, value in component.items() if value is not None}


def _request_file(folder, request):
    path = Path(folder) / "request.json"
    text = request if isinstance(request, str) else json.dumps(request)
    path.write_text(text, encoding="utf-8")
    return path


def select(request, root, catalogue=REAL, *extra, env=None):
    """Run `select` on one request; return (exit code, parsed result). A silent exit is a failure."""
    with tempfile.TemporaryDirectory() as folder:
        code, out = run("select", "--request", _request_file(folder, request), "--catalogue", catalogue,
                        "--snapshot-root", root, *extra, env=env)
    assert out is not None, f"select printed no JSON, exit {code}"
    return code, out


def answered(request, root, catalogue=REAL, *extra):
    """A request expected to give a trace."""
    code, out = select(request, root, catalogue, *extra)
    assert code == 0, out
    assert out["outcome"] == "trace", out
    return out


def printed_bytes(request, root, catalogue=REAL):
    """stdout's exact bytes, which `conftest.run` parses away, so two runs can be compared."""
    with tempfile.TemporaryDirectory() as folder:
        done = subprocess.run([sys.executable, str(TOOL), "select", "--request",
                               str(_request_file(folder, request)), "--catalogue", str(catalogue),
                               "--snapshot-root", str(root)], capture_output=True)
    return done.returncode, done.stdout


def ids(rows):
    return [row["id"] for row in rows]


def row_of(rows, concept_id):
    found = [row for row in rows if row["id"] == concept_id]
    assert len(found) == 1, (concept_id, ids(rows))
    return found[0]


def candidate(out, concept_id):
    return row_of(out["eligible"], concept_id)


def rejected(out, concept_id):
    return row_of(out["ineligible_nearest"], concept_id)


def failed(row):
    """The constraint names a rejected row lists."""
    return {violation["constraint"] for violation in row["violations"]}


def violation_of(row, constraint):
    found = [v for v in row["violations"] if v["constraint"] == constraint]
    assert found, (constraint, row["violations"])
    return found[0]


def conditions_of(row, outcome):
    return [c for c in row["conditions"] if c["outcome"] == outcome]


def unresolved(row):
    """The constraint names of a candidate's unresolved conditions."""
    return {c["constraint"] for c in conditions_of(row, "unresolved")}


def unresolved_terms(row, constraint):
    return {c["term"] for c in conditions_of(row, "unresolved") if c["constraint"] == constraint}


def assert_no_candidates(out):
    assert not out.get("eligible")


def expected_score(ratings, weights):
    """create-contract's `encyclopedia.score`, stated here so a test holds a value, not a call."""
    return round(sum(w * ratings[name] for name, w in weights.items()) / (5 * sum(weights.values())), 4)


def add_problem(data, problem_id, problem_class="graph_paths"):
    data["vocab"]["problems"][problem_id] = {"class": problem_class,
                                             "definition": f"proof-only behaviour {problem_id}"}


def add_concept(data, concept_id, solves, drop=(), ratings=None, **fields):
    """An exact, offline concept with no assumptions, preconditions or relations, shaped from dijkstra."""
    new = added_concept(data, concept_id, "exact", ["offline"], list(solves))
    new.update(assumptions=[], preconditions=[])
    new.update(fields)
    if ratings:
        new["characteristics"].update(ratings)
    for key in drop:
        del new[key]
    return new


def cost(expr, terms, measure="time", case="worst", model="real_ram", bound="O", operation=None, **extra):
    return {"operation": operation, "measure": measure, "case": case, "model": model, "bound": bound,
            "expr": expr, "terms": terms, "note": None, **extra}


def implementation_of(data, library_id, name, maturity="mature", substitute=False):
    """An implementation record with this library, shaped from dijkstra's first."""
    record = copy.deepcopy(entry(data, "dijkstra")["implementations"][0])
    record.update(library=name, library_id=library_id, maturity=maturity)
    record["assessment"]["substitute"] = substitute
    return record


def native_of(data, existing_package=None):
    """dag-relaxation's exact native record, with or without a binding."""
    record = copy.deepcopy(entry(data, "dag-relaxation")["native_implementations"][0])
    record["python_binding"].update(existing_package=existing_package, wrapper_dir=None)
    return record


def published_record(root, concept_id):
    return json.loads(concept_row(root, concept_id)["catalogue_record_json"])


def built_copy(real_catalogue, folder, change):
    """Apply one change to a copy, build it, and show every concept the change returned reached the snapshot.

    Returns (catalogue path, snapshot root). `change` returns the entries it added or edited; each
    must be published exactly as written, so a proof never passes on a change the builder dropped.
    """
    data = copy.deepcopy(real_catalogue)
    changed = change(data)
    path = Path(folder) / "catalogue.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    root = published_build(path, Path(folder) / "snapshot")
    for record in changed:
        assert published_record(root, record["id"]) == record, record["id"]
    return Built(path, root)
