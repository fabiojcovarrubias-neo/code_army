"""Behaviour of goal_model.py: each rule rejects the defect it names and accepts the schema example."""

from __future__ import annotations

import copy
import importlib.util
import json
import re
from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("goal_model", SKILL / "scripts" / "goal_model.py")
goal_model = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(goal_model)

IDEA = ("No-shows are killing our schedule. We should send patients a text the day before their "
        "appointment, through Twilio's Programmable Messaging API. Patients who missed an appointment "
        "before should get a second, stronger reminder on the morning itself. Also, legal says we must "
        "keep everything for ten years.")


def schema_example() -> dict:
    text = (SKILL / "references" / "schema.md").read_text(encoding="utf-8")
    return json.loads(re.search(r"```json\n(.*?)```", text, re.S).group(1))


def defects_after(mutate) -> list[str]:
    model = schema_example()
    mutate(model)
    return goal_model.validate(model, IDEA)


def test_schema_example_is_valid():
    assert goal_model.validate(schema_example(), IDEA) == []


@pytest.mark.parametrize("mutate, expected", [
    (lambda m: m["items"][0]["evidence"].__setitem__(0, "patients hate waiting"), "evidence not found"),
    (lambda m: m["items"][0].update(evidence=[]), "has no evidence quote"),
    (lambda m: m["items"][0].update(inference=""), "entailed item has no inference"),
    (lambda m: m["items"][1].update(refines=[]), "no path to a fundamental goal"),
    (lambda m: m["items"][0].pop("stop_reason"), "needs stop_reason"),
    (lambda m: (m["open_questions"][0].update(affects=[]), m["items"][1].update(inference="")),
     "neither an open question nor an inference"),
    (lambda m: m["wishes"][0].update(serves=[]), "mark it unjustified"),
    (lambda m: m["wishes"][0].update(quote="send a carrier pigeon"), "quote not found"),
    (lambda m: m["authority_claims"][0].update(classified_as="hard_constraint", item="F1"),
     "needs a known imposer"),
    (lambda m: m["authority_claims"][0].update(question="Q9"), "names no existing open question"),
    (lambda m: m["items"].__setitem__(0, {**m["items"][0], "kind": "fundamental_goal", "refines": ["M1"]}),
     "a fundamental goal refines nothing"),
    (lambda m: [i.update(kind="means_goal", refines=["M1"]) for i in m["items"] if i["id"] == "F1"],
     "no fundamental goal"),
    (lambda m: m["architecture_choices"][0].update(kind="firm"), "choice kind"),
    (lambda m: m["architecture_choices"][0].update(evidence=[]), "A1: a choice needs an evidence quote"),
    (lambda m: m["architecture_choices"][0]["evidence"].__setitem__(0, "through AWS SNS"), "evidence not found"),
    (lambda m: m["architecture_choices"][0].pop("artifact"), "a hard choice names its artifact"),
    (lambda m: m["architecture_choices"][1].update(left_open=[]), "a soft choice lists what it leaves open"),
    (lambda m: m["architecture_choices"][1].update(serves=[]), "A2: serves no item that reaches"),
    (lambda m: m["architecture_choices"][1].update(serves=["Z9"]), "A2: serves unknown item Z9"),
    (lambda m: m["architecture_choices"][0].update(unjustified=True, reason="Taste."),
     "A1: an unjustified choice serves nothing and gives a reason"),
    (lambda m: m["architecture_choices"][1].update(id="F1"), "ids are not unique"),
])
def test_each_rule_rejects_its_defect(mutate, expected):
    assert any(expected in defect for defect in defects_after(mutate))


def test_constraint_with_known_imposer_and_implied_consequence_is_valid():
    def mutate(m):
        m["items"].append({"id": "H1", "kind": "hard_constraint", "text": "Records kept ten years.",
                           "provenance": "stated", "evidence": ["keep everything for ten years"], "refines": []})
        m["authority_claims"][0].update(classified_as="hard_constraint", item="H1", imposed_by="legal department",
                                        consequence_if_violated="implied: enforcement by the legal department")
    assert defects_after(mutate) == []


def test_unjustified_wish_with_reason_is_valid():
    assert defects_after(lambda m: m["wishes"][0].update(serves=[], unjustified=True, reason="No goal needs it.")) == []


def test_whitespace_differences_in_quotes_are_allowed():
    assert defects_after(lambda m: m["items"][0].update(evidence=["no-shows  are\nkilling our schedule"])) == []


def test_brief_marks_conjectures_and_keeps_order():
    brief = goal_model.to_brief(schema_example())
    assert [g["id"] for g in brief["goals"]] == ["G1", "G2"]
    assert brief["goals"][1]["text"].startswith("[conjecture: confirm] ")
    assert brief["goals"][0]["text"].endswith("(from F1)")
    assert brief["constraints"] == []


def test_brief_carries_choices_with_their_kind_and_strength():
    hard, soft = goal_model.to_brief(schema_example())["choices"]
    assert (hard["id"], hard["strength"], hard["kind"]) == ("A1", "mandatory", "hard")
    assert hard["text"].startswith("[hard choice: use as is] ") and hard["text"].endswith("(from A1)")
    assert (soft["id"], soft["strength"], soft["kind"]) == ("A2", "revisable", "soft")
    assert soft["text"].startswith("[soft choice; left open: what makes the second reminder stronger; ")


def test_brief_flags_an_unjustified_choice_and_never_makes_it_mandatory():
    model = schema_example()
    model["architecture_choices"][0].update(serves=[], unjustified=True, reason="Only named for fashion.")
    assert goal_model.validate(model, IDEA) == []
    hard = goal_model.to_brief(model)["choices"][0]
    assert hard["text"].startswith("[unjustified: confirm] [hard choice: use as is] ")
    assert (hard["strength"], hard["kind"]) == ("revisable", "hard")


def test_model_without_choices_is_valid_and_gives_no_choices():
    model = schema_example()
    del model["architecture_choices"]
    assert goal_model.validate(model, IDEA) == [] and goal_model.to_brief(model)["choices"] == []


def test_cli_refuses_brief_for_invalid_model(tmp_path, capsys):
    model = schema_example()
    model["items"][0]["evidence"] = ["not in the text"]
    (tmp_path / "gm.json").write_text(json.dumps(model), encoding="utf-8")
    (tmp_path / "idea.md").write_text(IDEA, encoding="utf-8")
    out = tmp_path / "brief.json"
    code = goal_model.main(["brief", str(tmp_path / "gm.json"), str(tmp_path / "idea.md"), "--out", str(out)])
    assert code == 1 and not out.exists()
