"""Check a goal_model.json against its idea text, and derive the C4 brief from it.

INTENT: Give the distilling-goals run a deterministic gate. A goal model whose quotes are not in the
    input, whose ladders do not reach a fundamental goal, or whose conjectures carry no alternative is
    rejected before any human or downstream skill sees it.
OWNS: The structural rules of references/schema.md, and the goal_model -> brief.json mapping.
INPUTS: goal_model.json and the idea text it was distilled from.
OUTPUTS: `validate`: the defects, one per line, with exit 1 if there are any. `brief`: brief.json,
    whose `choices` carry each architecture choice's kind and a strength.
INVARIANTS: Evidence and quotes are matched verbatim after whitespace is collapsed, never fuzzily.
    The brief is derived only from a goal model that passes validation.
EXCLUDES: Judging whether a goal is the right goal, or whether a choice is rightly hard or soft. That
    is the analyst's, the drafter's and the auditor's job.
SOURCE_OF_TRUTH: references/schema.md.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

KINDS = {"fundamental_goal", "means_goal", "hard_constraint", "preference", "domain_assumption"}
PROVENANCE = {"stated", "entailed", "conjecture"}
STOP_REASONS = {"valued_in_itself", "outside_system_control", "no_further_evidence"}
CLAIM_CLASSES = {"hard_constraint", "open_question", "preference"}
BRIEF_GOAL_KINDS = ("fundamental_goal", "means_goal", "preference")
CHOICE_KINDS = {"hard", "soft"}


def _normalise(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def _in_source(span: str, source: str) -> bool:
    return bool(span.strip()) and _normalise(span) in source


def _reaches_fundamental(item_id: str, items: dict[str, dict], seen: frozenset[str] = frozenset()) -> bool:
    if item_id in seen or item_id not in items:
        return False
    item = items[item_id]
    if item.get("kind") == "fundamental_goal":
        return True
    return any(_reaches_fundamental(parent, items, seen | {item_id}) for parent in item.get("refines", []))


def _item_defects(item: dict, items: dict[str, dict], source: str, question_targets: set[str]) -> list[str]:
    item_id = item.get("id", "?")
    defects = []
    if item.get("kind") not in KINDS:
        defects.append(f"{item_id}: kind {item.get('kind')!r} is not one of {sorted(KINDS)}")
    provenance = item.get("provenance")
    if provenance not in PROVENANCE:
        defects.append(f"{item_id}: provenance {provenance!r} is not one of {sorted(PROVENANCE)}")
    evidence = item.get("evidence", [])
    if provenance in {"stated", "entailed"} and not evidence:
        defects.append(f"{item_id}: {provenance} item has no evidence quote")
    defects += [f"{item_id}: evidence not found verbatim in the input: {quote!r}"
                for quote in evidence if not _in_source(quote, source)]
    if provenance == "entailed" and not item.get("inference", "").strip():
        defects.append(f"{item_id}: entailed item has no inference step")
    if provenance == "conjecture" and item_id not in question_targets and not item.get("inference", "").strip():
        defects.append(f"{item_id}: conjecture has neither an open question nor an inference")
    refines = item.get("refines", [])
    defects += [f"{item_id}: refines unknown item {parent}" for parent in refines if parent not in items]
    if item.get("kind") == "fundamental_goal":
        if refines:
            defects.append(f"{item_id}: a fundamental goal refines nothing")
        if item.get("stop_reason") not in STOP_REASONS:
            defects.append(f"{item_id}: fundamental goal needs stop_reason in {sorted(STOP_REASONS)}")
    elif item.get("kind") == "means_goal" and not _reaches_fundamental(item_id, items):
        defects.append(f"{item_id}: means goal has no path to a fundamental goal")
    return defects


def _serves_defects(entry: dict, items: dict[str, dict], noun: str) -> list[str]:
    """A wish or a choice serves a goal, a constraint or a preference, or is unjustified with a reason."""
    entry_id = entry.get("id", "?")
    serves = entry.get("serves", [])
    defects = [f"{entry_id}: serves unknown item {target}" for target in serves if target not in items]
    if entry.get("unjustified"):
        if serves or not entry.get("reason", "").strip():
            defects.append(f"{entry_id}: an unjustified {noun} serves nothing and gives a reason")
    elif not any(_reaches_fundamental(target, items) or items.get(target, {}).get("kind") in
                 {"hard_constraint", "preference"} for target in serves):
        defects.append(f"{entry_id}: serves no item that reaches a fundamental goal; mark it unjustified")
    return defects


def _wish_defects(wish: dict, items: dict[str, dict], source: str) -> list[str]:
    quoted = _in_source(wish.get("quote", ""), source)
    defects = [] if quoted else [f"{wish.get('id', '?')}: quote not found verbatim in the input"]
    return defects + _serves_defects(wish, items, "wish")


def _choice_defects(choice: dict, items: dict[str, dict], source: str) -> list[str]:
    choice_id = choice.get("id", "?")
    kind = choice.get("kind")
    defects = []
    if kind not in CHOICE_KINDS:
        defects.append(f"{choice_id}: choice kind {kind!r} is not one of {sorted(CHOICE_KINDS)}")
    evidence = choice.get("evidence", [])
    if not evidence:
        defects.append(f"{choice_id}: a choice needs an evidence quote; it is always explicit in the input")
    defects += [f"{choice_id}: evidence not found verbatim in the input: {quote!r}"
                for quote in evidence if not _in_source(quote, source)]
    if kind == "hard" and not choice.get("artifact", "").strip():
        defects.append(f"{choice_id}: a hard choice names its artifact")
    if kind == "soft" and not [point for point in choice.get("left_open", []) if point.strip()]:
        defects.append(f"{choice_id}: a soft choice lists what it leaves open")
    return defects + _serves_defects(choice, items, "choice")


def _claim_defects(claim: dict, items: dict[str, dict], questions: set[str], source: str) -> list[str]:
    quote = claim.get("quote", "")
    defects = [] if _in_source(quote, source) else [f"authority claim not found verbatim: {quote!r}"]
    classified = claim.get("classified_as")
    if classified not in CLAIM_CLASSES:
        defects.append(f"authority claim {quote!r}: classified_as {classified!r} not in {sorted(CLAIM_CLASSES)}")
    elif classified == "open_question" and claim.get("question") not in questions:
        defects.append(f"authority claim {quote!r}: names no existing open question")
    elif classified != "open_question" and claim.get("item") not in items:
        defects.append(f"authority claim {quote!r}: names no existing item")
    if classified == "hard_constraint" and claim.get("imposed_by", "unknown") in {"unknown", ""}:
        defects.append(f"authority claim {quote!r}: a hard constraint needs a known imposer")
    return defects


def validate(model: dict, idea_text: str) -> list[str]:
    """Return every structural defect of the goal model; empty when it passes."""
    source = _normalise(idea_text)
    item_list = model.get("items", [])
    items = {item.get("id"): item for item in item_list}
    choices = model.get("architecture_choices", [])
    ids = [entry.get("id") for entry in item_list + choices]
    defects = [] if len(set(ids)) == len(ids) else ["item and choice ids are not unique"]
    questions = {question.get("id") for question in model.get("open_questions", [])}
    question_targets = {target for question in model.get("open_questions", []) for target in question.get("affects", [])}
    if not any(item.get("kind") == "fundamental_goal" for item in item_list):
        defects.append("no fundamental goal")
    for item in item_list:
        defects += _item_defects(item, items, source, question_targets)
    for wish in model.get("wishes", []):
        defects += _wish_defects(wish, items, source)
    for choice in choices:
        defects += _choice_defects(choice, items, source)
    for claim in model.get("authority_claims", []):
        defects += _claim_defects(claim, items, questions, source)
    return defects


def to_brief(model: dict) -> dict:
    """Map a valid goal model onto designing-c4-architecture's brief.json."""
    def text_of(item: dict) -> str:
        prefix = "[conjecture: confirm] " if item.get("provenance") == "conjecture" else ""
        return f"{prefix}{item['text']} (from {item['id']})"

    def choice_of(n: int, choice: dict) -> dict:
        if choice["kind"] == "hard":
            prefix = "[hard choice: use as is] "
        else:
            prefix = f"[soft choice; left open: {'; '.join(choice['left_open'])}] "
        if choice.get("unjustified"):
            prefix = "[unjustified: confirm] " + prefix
        binding = choice["kind"] == "hard" and not choice.get("unjustified")
        return {"id": f"A{n}", "text": f"{prefix}{choice['text']} (from {choice['id']})",
                "kind": choice["kind"], "strength": "mandatory" if binding else "revisable"}

    items = model["items"]
    goals = [item for item in items if item["kind"] in BRIEF_GOAL_KINDS]
    constraints = [item for item in items if item["kind"] == "hard_constraint"]
    return {
        "system": model["system"],
        "goals": [{"id": f"G{n}", "text": text_of(item)} for n, item in enumerate(goals, 1)],
        "constraints": [{"id": f"C{n}", "text": text_of(item)} for n, item in enumerate(constraints, 1)],
        "choices": [choice_of(n, choice) for n, choice in enumerate(model.get("architecture_choices", []), 1)],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("validate", "brief"))
    parser.add_argument("goal_model", type=Path)
    parser.add_argument("idea", type=Path, help="the idea text the model was distilled from")
    parser.add_argument("--out", type=Path, help="brief.json path (brief only)")
    args = parser.parse_args(argv)
    model = json.loads(args.goal_model.read_text(encoding="utf-8"))
    defects = validate(model, args.idea.read_text(encoding="utf-8"))
    if defects:
        print("\n".join(defects))
        return 1
    if args.command == "brief":
        brief = json.dumps(to_brief(model), indent=2, ensure_ascii=False)
        if args.out:
            args.out.write_text(brief + "\n", encoding="utf-8")
        else:
            print(brief)
    else:
        print("OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
