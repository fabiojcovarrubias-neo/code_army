"""CC-8 row T-26 and CC-12's four CQ-40 cases: libraries through `dsa.py select` (seam S-3).

Expected from EDGE-2, CC-2 "How select decides", CC-10's `usable_implementation` and create-contract's
`_has_library`: an implementation counts when its maturity is stdlib, mature or maintained and it is
no substitute; an exact native counts when it is no substitute and has an existing package or wrapper.
`pypi:bintrees` is reject-rated in the raw catalogue; `pypi:networkx` and `pypi:scipy` are not.
A row rejected for `loc_budget` still carries the flag and its native lines, per CC-12's "flagged,
rejected and has the native listed".
"""
import copy

import pytest

from build_support import report_row
from select_support import (add_concept, add_problem, answered, built_copy, candidate, failed, implementation_of,
                            native_of, rejected, request_for)

TARGET = "proof-libraries"
REJECT_RATED = "pypi:bintrees"
NO_ECOSYSTEM = "pypi:proof-no-ecosystem"
BLOCK_REASON = "proof-only block for this one entry"
SMALL = {"loc_estimate": 40, "fits_500_loc": True, "notes": ""}
BIG = {"loc_estimate": 600, "fits_500_loc": False, "notes": ""}
UNUSABLE_FAMILIES = ["reject-only", "blocked-only", "no-ecosystem-only"]


def add_unusable_family(data, family, implementations, **fields):
    """The same no-usable-library concept twice: small stays flagged, big is rejected by the budget."""
    return [add_concept(data, f"{family}-{size}", [TARGET], implementations=implementations,
                        native_implementations=[native_of(data)], from_scratch=scratch, **fields)
            for size, scratch in (("small", SMALL), ("big", BIG))]


def library_concepts(data):
    networkx = implementation_of(data, "pypi:networkx", "networkx")
    scipy = implementation_of(data, "pypi:scipy", "scipy")
    bintrees = implementation_of(data, REJECT_RATED, "bintrees")
    no_ecosystem = implementation_of(data, NO_ECOSYSTEM, "proof-no-ecosystem")
    block = {"library": "pypi:networkx", "reason": BLOCK_REASON, "sources": []}
    return [
        add_concept(data, "reject-beside-usable", [TARGET], implementations=[bintrees, scipy]),
        add_concept(data, "blocked-a", [TARGET], implementations=[networkx, scipy], rejected=[block]),
        add_concept(data, "offers-b", [TARGET], implementations=[networkx]),
        *add_unusable_family(data, "reject-only", [bintrees]),
        *add_unusable_family(data, "blocked-only", [networkx], rejected=[block]),
        *add_unusable_family(data, "no-ecosystem-only", [no_ecosystem]),
        add_concept(data, "low-maturity", [TARGET], from_scratch=BIG,
                    implementations=[implementation_of(data, "pypi:networkx", "networkx", maturity="experimental")]),
        add_concept(data, "substitute", [TARGET], from_scratch=BIG,
                    implementations=[implementation_of(data, "pypi:networkx", "networkx", substitute=True)]),
        add_concept(data, "native-with-binding", [TARGET], from_scratch=BIG, implementations=[],
                    native_implementations=[native_of(data, existing_package="proof-binding")]),
        add_concept(data, "native-no-binding", [TARGET], from_scratch=BIG, implementations=[],
                    native_implementations=[native_of(data)]),
    ]


@pytest.fixture(scope="module")
def built(real_catalogue, tmp_path_factory):
    def change(data):
        assert data["libraries"][REJECT_RATED]["recommendation"] == "reject"
        add_problem(data, TARGET)
        bare = copy.deepcopy(data["libraries"]["pypi:networkx"])
        bare["id"] = NO_ECOSYSTEM
        del bare["ecosystem"]
        data["libraries"][NO_ECOSYSTEM] = bare
        return library_concepts(data)
    copy_built = built_copy(real_catalogue, tmp_path_factory.mktemp("libraries"), change)
    assert report_row(copy_built.root, "library", NO_ECOSYSTEM)["reason"]
    return copy_built


@pytest.fixture(scope="module")
def out(built):
    return answered(request_for(problem=TARGET), built.root, built.catalogue)


def offered(row):
    return {item["library_id"] for item in row["implementations"]}


def blocked_reasons(row):
    return {item["library"]: item["reason"] for item in row["rejected_libraries"]}


def test_t26_a_reject_rated_library_is_never_offered_and_appears_with_its_reason(out, real_catalogue):
    row = candidate(out, "reject-beside-usable")
    assert offered(row) == {"pypi:scipy"}
    assert blocked_reasons(row)[REJECT_RATED] == real_catalogue["libraries"][REJECT_RATED]["recommendation_reason"]
    assert row["no_usable_implementation"] is False


def test_t26_an_entry_block_applies_to_that_entry_only(out):
    blocked = candidate(out, "blocked-a")
    assert offered(blocked) == {"pypi:scipy"}
    assert blocked_reasons(blocked)["pypi:networkx"] == BLOCK_REASON

    other = candidate(out, "offers-b")
    assert offered(other) == {"pypi:networkx"}
    assert "pypi:networkx" not in blocked_reasons(other)
    assert other["no_usable_implementation"] is False


@pytest.mark.parametrize("family", UNUSABLE_FAMILIES)
def test_t26_a_concept_with_no_usable_library_stays_flagged_with_natives_listed(out, family):
    row = candidate(out, f"{family}-small")
    assert row["no_usable_implementation"] is True
    assert len(row["native"]) == 1 and "Boost.Graph" in row["native"][0] and "no Python binding" in row["native"][0]


@pytest.mark.parametrize("family", UNUSABLE_FAMILIES)
def test_t26_a_concept_with_no_usable_library_and_an_estimate_over_budget_is_rejected(out, family):
    row = rejected(out, f"{family}-big")
    assert failed(row) == {"loc_budget"}
    assert row["no_usable_implementation"] is True


@pytest.mark.parametrize("concept_id", ["low-maturity", "substitute"])
def test_t26_cq40_an_only_implementation_of_low_maturity_or_a_substitute_is_flagged_and_rejected(out, concept_id):
    row = rejected(out, concept_id)
    assert failed(row) == {"loc_budget"}
    assert row["no_usable_implementation"] is True


def test_t26_cq40_an_exact_native_with_an_existing_binding_is_neither_flagged_nor_rejected(out):
    assert candidate(out, "native-with-binding")["no_usable_implementation"] is False


def test_t26_cq40_an_exact_native_with_no_binding_is_flagged_rejected_and_listed(out):
    row = rejected(out, "native-no-binding")
    assert failed(row) == {"loc_budget"}
    assert row["no_usable_implementation"] is True
    assert len(row["native"]) == 1 and "no Python binding" in row["native"][0]
