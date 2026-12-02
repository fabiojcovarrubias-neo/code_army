"""INTENT: read the two-design part of one need in a decision record: its designs, evaluations and winner.

OWNS: the accessors and form checks every two-design violation in `decision_record` reads through.
INPUTS: one need from a decision record, as a parsed JSON object.
OUTPUTS: plain values: design versions, evaluations, judges, the winner, and whether the fields hold CC-10's form.
INVARIANTS: reads only and reports nothing; a missing or malformed field reads as empty, never as a choice.
EXCLUDES: deciding or reporting a violation (`decision_record`); judging a design (the skill's agents).
SOURCE_OF_TRUTH: dsa_selection_contract CC-2 "The selection process" steps 3 to 9, B-39, B-40, CC-10 `decision_record`.
"""

# The two proposals' sides (CC-10, CQ-48).
KG, PRAGMATIST = "kg", "pragmatist"
SIDES = (KG, PRAGMATIST)
# The design judges' severities (CC-2 step 6); the first two earn a fix round, and a critical one never wins.
CRITICAL = "critical"
FIX_SEVERITIES = (CRITICAL, "major")
SEVERITIES = (*FIX_SEVERITIES, "minor")
REVISED_EVALUATIONS = 2
CHOSEN_VERDICT = "chosen"


def design_versions(need, side):
    """One side's design versions in order; empty when that side proposed none."""
    return (need["designs"] or {}).get(side) or []


def final_version(need, side):
    versions = design_versions(need, side)
    return versions[-1] if versions else {}


def side_evaluations(need, side):
    return [item for item in need["evaluations"] or [] if item.get("side") == side]


def kg_concept(need):
    return final_version(need, KG).get("id")


def winner(need):
    return (need["final_decision"] or {}).get("winner")


def is_name(value):
    return value is None or isinstance(value, str)


def version_shaped(version):
    return isinstance(version, dict) and is_name(version.get("id")) and is_name(version.get("library"))


def evaluation_shaped(evaluation):
    modes = evaluation.get("failure_modes") if isinstance(evaluation, dict) else None
    return isinstance(modes, list) and all(isinstance(mode, dict) for mode in modes) and is_name(evaluation.get("judge_run"))


def sides_shaped(designs):
    sides = [designs.get(side) or [] for side in SIDES]
    return all(isinstance(versions, list) and all(map(version_shaped, versions)) for versions in sides)


def designs_shaped(need):
    """The designs, evaluations and final decision hold CC-10's form, so the other checks can read them."""
    designs, evaluations, final = need["designs"], need["evaluations"], need["final_decision"]
    if not (isinstance(designs, dict) and isinstance(evaluations, list) and isinstance(final, dict)):
        return False
    return sides_shaped(designs) and all(map(evaluation_shaped, evaluations)) and final.get("winner") in (*SIDES, None)


def chosen_option(need, concept):
    assessed = [item for item in need["options_assessed"] or [] if item.get("concept") == concept]
    chosen = [option.get("option") for item in assessed for option in item.get("options") or [] if option.get("verdict") == CHOSEN_VERDICT]
    return chosen[0] if chosen else None


def needs_fix(evaluation):
    return any(mode.get("severity") in FIX_SEVERITIES for mode in evaluation.get("failure_modes") or [])


def expected_evaluations(evaluations):
    """Two rounds, plus a fix round exactly when the second has a critical or major failure mode (B-39)."""
    revised = evaluations[REVISED_EVALUATIONS - 1] if len(evaluations) >= REVISED_EVALUATIONS else {}
    return REVISED_EVALUATIONS + (1 if needs_fix(revised) else 0)


def side_judges(need, side):
    return {item.get("judge_run") for item in side_evaluations(need, side)}


def final_evaluation(need, side):
    evaluations = side_evaluations(need, side)
    return evaluations[-1] if evaluations else {}
