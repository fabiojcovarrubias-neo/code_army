"""Two owed proofs added to T-17 (EDGE-6) and one to T-23 (EDGE-10), driven through `select` (seam S-3).

ASM: missing data never rejects. An empty `modes` list records nothing, so `modes_required` is undecided.
A record whose `library` cannot name what it offers cannot be listed, and the trace says so with
`library_record` rather than dropping it silently. `framework` is a boolean in CC-2, so "yes" is a
malformed field and neither a framework component nor an ordinary one.
"""
import pytest

from select_support import (SSSP_NONNEG, add_concept, add_problem, answered, built_copy, candidate,
                            ids, implementation_of, request_for, select, unresolved)

TARGET = "proof-owed"
USABLE = "networkx"
USABLE_ID = "pypi:networkx"
BESIDE = "proof-library-null-beside-usable"
NOT_LISTABLE = {
    "proof-library-null": lambda record: record.update(library=None),
    "proof-library-list": lambda record: record.update(library=[USABLE]),
    "proof-library-absent": lambda record: record.pop("library"),
}


def spoiled(data, spoil):
    record = implementation_of(data, USABLE_ID, USABLE)
    spoil(record)
    return record


def owed_concepts(data):
    added = [add_concept(data, "proof-modes-empty", [TARGET], modes=[])]
    for concept_id, spoil in NOT_LISTABLE.items():
        added.append(add_concept(data, concept_id, [TARGET], implementations=[spoiled(data, spoil)]))
    beside = [spoiled(data, NOT_LISTABLE["proof-library-null"]), implementation_of(data, USABLE_ID, USABLE)]
    return added + [add_concept(data, BESIDE, [TARGET], implementations=beside)]


@pytest.fixture(scope="module")
def owed(real_catalogue, tmp_path_factory):
    def change(data):
        add_problem(data, TARGET)
        return owed_concepts(data)
    built = built_copy(real_catalogue, tmp_path_factory.mktemp("owed"), change)
    return answered(request_for(problem=TARGET, modes_required=["offline"]), built.root, built.catalogue)


def listed(row):
    return [implementation["library"] for implementation in row["implementations"]]


def top_level(out, concept_id, constraint):
    return [item for item in out["unresolved"] if item["id"] == concept_id and item["constraint"] == constraint]


def test_t17_empty_modes_under_modes_required_stay_a_candidate_with_them_unresolved(owed):
    assert "proof-modes-empty" not in ids(owed["ineligible_nearest"])
    assert "modes_required" in unresolved(candidate(owed, "proof-modes-empty"))
    assert top_level(owed, "proof-modes-empty", "modes_required")


@pytest.mark.parametrize("concept_id", NOT_LISTABLE)
def test_t17_an_unlistable_offered_record_is_unresolved_and_not_listed(owed, concept_id):
    row = candidate(owed, concept_id)
    assert "library_record" in unresolved(row)
    assert listed(row) == []
    assert top_level(owed, concept_id, "library_record")


def test_t17_an_unlistable_record_leaves_a_usable_sibling_listed(owed):
    row = candidate(owed, BESIDE)
    assert "library_record" in unresolved(row)
    assert listed(row) == [USABLE]


def test_t23_framework_given_as_text_is_a_malformed_field(real_root):
    code, out = select(request_for(problem=SSSP_NONNEG, framework="yes"), real_root)
    assert code == 2
    assert out["outcome"] == "request_error"
    assert out["condition"] == "malformed_field"
    assert not out.get("eligible")
