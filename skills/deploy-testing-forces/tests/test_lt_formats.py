"""The format and coverage checks of the evaluation, write and audit files (schema "Format and
coverage", "Audit"), each on the real check with one defect added to a valid split_bill document."""

from __future__ import annotations

import pytest
from conftest import audit, finding, split_evaluation, split_write
from lt_formats import check_audit, check_evaluation, check_icaa, check_write

REQUIRED_ROW_FIELDS = (
    "id",
    "rules",
    "kind",
    "seam",
    "given",
    "when",
    "then",
    "anti_gaming",
    "boundaries",
    "test_file",
    "test_name",
    "stubs",
    "in_process",
)


def write_errors(
    doc: dict,
    evaluation: dict | None = None,
    previous: dict | None = None,
    cut: frozenset[str] = frozenset(),
) -> list[str]:
    return check_write(doc, evaluation or split_evaluation(), previous, cut)


def with_rows(doc: dict, **changes: dict) -> dict:
    for test_id, change in changes.items():
        row = next(r for r in doc["tests"] if r["id"] == test_id)
        row.update(change)
    return doc


# ---------------------------------------------------------------- evaluation


def test_the_split_bill_evaluation_is_valid():
    assert check_evaluation(split_evaluation()) == []


def test_a_budget_above_its_tier_default_needs_a_reason():
    doc = split_evaluation()
    doc["rules"][2]["budget"] = 2
    assert any("budget_reason" in e for e in check_evaluation(doc))
    doc["rules"][2]["budget_reason"] = "two independent rejections"
    assert check_evaluation(doc) == []


@pytest.mark.parametrize(
    "change, needle",
    [
        ({"args": {"total": 10, "people": 0}}, "total"),
        ({"seam": "billing.split.other"}, "seam"),
        ({"rule": "R9"}, "rule"),
        ({"args": {}}, "args"),
    ],
)
def test_a_boundary_must_name_a_rule_a_seam_and_that_seams_parameters(change, needle):
    doc = split_evaluation()
    doc["boundaries"][0].update(change)
    assert any(needle in e for e in check_evaluation(doc))


def test_a_seam_signature_must_parse_and_a_tier_must_be_known():
    doc = split_evaluation()
    doc["seams"][0]["signature"] = "split_bill(total_cents, people)"
    doc["rules"][0]["risk"] = "critical"
    errors = check_evaluation(doc)
    assert any("signature" in e for e in errors) and any("risk" in e for e in errors)


def test_a_seam_without_resources_is_refused():
    doc = split_evaluation()
    del doc["seams"][0]["resources"]
    assert any("seams[0]" in e and "resources" in e for e in check_evaluation(doc))


@pytest.mark.parametrize("resources", [[1], "db", [""]])
def test_a_seams_resources_are_strings(resources):
    doc = split_evaluation()
    doc["seams"][0]["resources"] = resources
    assert any("seams[0].resources" in e for e in check_evaluation(doc))


def test_a_state_free_seam_and_a_named_resource_are_both_accepted():
    doc = split_evaluation()
    assert doc["seams"][0]["resources"] == [] and check_evaluation(doc) == []
    doc["seams"][0]["resources"] = ["the ledger file at a fixed path"]
    assert check_evaluation(doc) == []


# ---------------------------------------------------------------- write: coverage and budget


def test_the_split_bill_write_is_valid():
    assert write_errors(split_write()) == []


def test_a_rule_without_a_test_is_refused():
    doc = split_write()
    doc["tests"] = [r for r in doc["tests"] if r["id"] != "T4"]
    assert any("R6" in e and "no test" in e for e in write_errors(doc))


def test_a_rule_over_its_budget_is_refused():
    doc = split_write()
    extra = dict(doc["tests"][3], id="T5", test_name="test_more_types")
    doc["tests"].append(extra)
    assert any("R6" in e and "budget" in e for e in write_errors(doc))


@pytest.mark.parametrize("field", REQUIRED_ROW_FIELDS)
def test_a_missing_required_row_field_is_refused(field):
    doc = split_write()
    del doc["tests"][0][field]
    assert any(field in e for e in write_errors(doc))


def test_a_high_tier_row_needs_anti_gaming_and_a_low_tier_row_does_not():
    assert any(
        "anti_gaming" in e for e in write_errors(with_rows(split_write(), T1={"anti_gaming": []}))
    )
    assert write_errors(with_rows(split_write(), T4={"anti_gaming": []})) == []


def test_an_id_cut_in_an_earlier_round_is_never_reused():
    assert any("T2" in e and "cut" in e for e in write_errors(split_write(), cut=frozenset({"T2"})))


def test_ids_and_nodes_are_unique_and_a_file_holds_at_most_ten_rows():
    duplicate = split_write()
    duplicate["tests"][1]["id"] = "T1"
    assert any("T1" in e for e in write_errors(duplicate))
    same_node = with_rows(split_write(), T2={"test_name": "test_shares_sum_to_total"})
    assert any("test_file::test_name" in e for e in write_errors(same_node))


def test_a_file_with_eleven_rows_is_refused():
    evaluation = split_evaluation()
    evaluation["rules"][5]["budget"], evaluation["rules"][5]["budget_reason"] = 11, "eleven shapes"
    doc = split_write()
    doc["tests"] += [
        dict(
            doc["tests"][3],
            id=f"T{n}",
            test_name=f"test_type_{n}",
            test_file="tests/test_split_types.py",
        )
        for n in range(5, 15)
    ]
    assert any("10" in e for e in write_errors(doc, evaluation))


def test_one_signature_per_shared_stub_and_the_seams_own_signature():
    other = with_rows(
        split_write(),
        T2={
            "stubs": [
                dict(split_write()["tests"][1]["stubs"][0], signature="def split_bill(total, n)")
            ]
        },
    )
    errors = write_errors(other)
    assert any("T1" in e or "declares" in e for e in errors) and any("seam" in e for e in errors)


def test_a_stub_in_a_file_pytest_collects_is_refused():
    stubs = [{"path": "tests/test_split.py", "symbol": "helper", "signature": "def helper()"}]
    doc = with_rows(split_write(), T4={"stubs": split_write()["tests"][3]["stubs"] + stubs})
    assert any("collect" in e for e in write_errors(doc))


def test_a_row_must_name_an_evaluation_seam():
    assert any(
        "seam" in e for e in write_errors(with_rows(split_write(), T1={"seam": "billing.other"}))
    )


# ---------------------------------------------------------------- write: boundaries


def test_every_boundary_is_claimed():
    doc = with_rows(split_write(), T3={"boundaries": ["BD1", "BD2", "BD3"]})
    assert any("BD4" in e for e in write_errors(doc))


def test_a_claim_needs_the_boundary_rule_and_its_seam_stub():
    no_rule = with_rows(
        split_write(), T3={"boundaries": ["BD1", "BD2", "BD3"]}, T4={"boundaries": ["BD4"]}
    )
    assert any("BD4" in e and "R3" in e for e in write_errors(no_rule))
    evaluation = split_evaluation()
    evaluation["seams"].append(
        {
            "name": "billing.split.round_cents",
            "path": "src/billing/split.py",
            "symbol": "round_cents",
            "signature": "def round_cents(value)",
        }
    )
    evaluation["boundaries"].append(
        {
            "id": "BD5",
            "rule": "R1",
            "seam": "billing.split.round_cents",
            "args": {"value": 3},
            "expect": "3",
        }
    )
    no_seam = with_rows(split_write(), T1={"boundaries": ["BD5"]})
    assert any("BD5" in e and "round_cents" in e for e in write_errors(no_seam, evaluation))


def test_an_unknown_boundary_id_is_refused():
    assert any(
        "BD9" in e for e in write_errors(with_rows(split_write(), T1={"boundaries": ["BD9"]}))
    )


# ---------------------------------------------------------------- write: responses (round 2 on)


def test_round_two_answers_every_holding_finding_and_drops_a_cut_test():
    previous = audit(
        [
            finding("F1", "major", test="T1"),
            finding("F2", "redundant", test="T2", covered_by=["T1"]),
            finding("F3", "minor"),
        ]
    )
    doc = split_write(2)
    assert any("F1" in e for e in write_errors(doc, previous=previous))
    doc["responses"] = [
        {"finding": "F1", "action": "fixed", "note": "n"},
        {"finding": "F2", "action": "cut", "note": "n"},
    ]
    assert any("T2" in e and "cut" in e for e in write_errors(doc, previous=previous))
    doc["tests"] = [r for r in doc["tests"] if r["id"] != "T2"]
    doc["tests"][0]["rules"] = ["R1", "R2"]
    assert write_errors(doc, previous=previous) == []


def test_responses_are_required_from_round_two():
    doc = split_write(2)
    del doc["responses"]
    assert any("responses" in e for e in write_errors(doc, previous=audit()))


# ---------------------------------------------------------------- ICAA fields


@pytest.mark.parametrize(
    "change",
    [
        {"icaa_outcome": None},
        {"icaa_outcome": "DONE"},
        {"icaa_open": None},
        {"icaa_audits": None},
        {"evaluation_defects": None},
    ],
)
def test_missing_or_unknown_icaa_fields_make_the_file_invalid(change):
    doc = split_write()
    for key, value in change.items():
        if value is None:
            del doc[key]
        else:
            doc[key] = value
    assert check_icaa(doc) != []


@pytest.mark.parametrize(
    "outcome",
    [
        "VERIFIED_LOCAL",
        "READY_FOR_PR_REVIEW",
        "INCOMPLETE",
        "BLOCKED",
        "FAILED",
        "WRITER_COLLISION",
    ],
)
def test_every_icaa_outcome_is_a_valid_value(outcome):
    assert check_icaa(dict(split_write(), icaa_outcome=outcome)) == []


# ---------------------------------------------------------------- audits


@pytest.mark.parametrize(
    "severity, holding",
    [("critical", True), ("major", True), ("redundant", True), ("minor", False)],
)
def test_issues_exactly_when_a_finding_holds_the_loop(severity, holding):
    extra = {"test": "T2", "covered_by": ["T1"]} if severity == "redundant" else {}
    doc = audit([finding("F1", severity, **extra)])
    assert check_audit(doc, {"T1", "T2"}) == []
    doc["verdict"] = "CLEAN" if holding else "ISSUES"
    assert any("verdict" in e for e in check_audit(doc, {"T1", "T2"}))


def test_a_redundant_finding_needs_an_existing_covered_by():
    assert any(
        "covered_by" in e
        for e in check_audit(audit([finding("F1", "redundant", test="T2")]), {"T1", "T2"})
    )
    missing = audit([finding("F1", "redundant", test="T2", covered_by=["T7"])])
    assert any("T7" in e for e in check_audit(missing, {"T1", "T2"}))


def test_an_evaluation_audit_has_no_redundant_finding():
    doc = audit([finding("F1", "redundant", test="T2", covered_by=["T1"])])
    assert any("redundant" in e for e in check_audit(doc, None))


def test_an_audit_target_must_be_a_digest():
    assert any("target_sha256" in e for e in check_audit(dict(audit(), target_sha256="abc"), None))


# ---------------------------------------------------------------- wrong types are refused, never raised  # noqa: E501


@pytest.mark.parametrize("where, key, value", [
    ("rules", "id", ["R1"]), ("rules", "risk", ["high"]), ("seams", "name", ["s"]),
    ("boundaries", "seam", ["s"]), ("boundaries", "rule", ["R4"]), ("boundaries", "id", ["BD1"]),
])
def test_a_wrong_typed_evaluation_field_is_an_error_not_an_exception(where, key, value):
    doc = split_evaluation()
    doc[where][0][key] = value
    assert any(key in e for e in check_evaluation(doc))


@pytest.mark.parametrize("change", [{"severity": ["major"]}, {"covered_by": 5, "severity": "redundant", "test": "T2"},  # noqa: E501
                                    {"covered_by": [["T1"]], "severity": "redundant", "test": "T2"},
                                    {"test": ["T2"], "covered_by": ["T1"], "severity": "redundant"}])  # noqa: E501
def test_a_wrong_typed_audit_field_is_an_error_not_an_exception(change):
    doc = {"round": 1, "target_sha256": "0" * 64, "verdict": "ISSUES",
           "findings": [dict(finding("F1", "major"), **change)]}
    assert check_audit(doc, {"T1", "T2"}) != []


@pytest.mark.parametrize("change", [{"stubs": 5}, {"rules": "R1"}, {"boundaries": [["BD1"]]}])
def test_a_wrong_typed_row_field_is_an_error_not_an_exception(change):
    assert write_errors(with_rows(split_write(), T1=change)) != []


def test_a_wrong_typed_response_is_an_error_not_an_exception():
    doc = split_write(2)
    doc["responses"] = [{"finding": ["F1"], "action": "fixed", "note": "n"}]
    assert any("responses" in e for e in write_errors(doc, previous=audit([finding("F1", "major")])))  # noqa: E501


def test_round_two_without_the_previous_audit_is_refused_not_waved_through():
    assert any("previous audit" in e for e in write_errors(split_write(2), previous=None))


@pytest.mark.parametrize("findings", [5, None, "F1"])
def test_findings_that_are_not_a_list_are_an_error_not_an_exception(findings):
    doc = {"round": 1, "target_sha256": "0" * 64, "verdict": "ISSUES", "findings": findings}
    assert any("findings" in e for e in check_audit(doc, None))


def test_a_repeated_boundary_id_is_refused():
    doc = split_evaluation()
    doc["boundaries"][1]["id"] = "BD1"
    assert any("BD1" in e and "repeats" in e for e in check_evaluation(doc))
