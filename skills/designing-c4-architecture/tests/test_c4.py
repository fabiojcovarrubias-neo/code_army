"""Behaviour of the designing-c4-architecture gates (c4_model.py) and hooks (c4_hook.py).

Every test drives the real CLI entry points or the hook's `main` over a run folder on disk.
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import c4_diagram  # noqa: E402
import c4_hook  # noqa: E402
import c4_model  # noqa: E402

BRIEF = {
    "system": {"name": "Trip Booker", "description": "Book and pay for trips."},
    "goals": [{"id": "G1", "text": "Book a trip in under 3 minutes."}],
    "constraints": [{"id": "C1", "text": "Card data never touches our servers."}],
    "choices": [{"id": "A1", "text": "PostgreSQL for bookings.", "kind": "hard"}],
}
CONTEXT = {
    "actors": [{"id": "traveller", "name": "Traveller", "description": "Books trips."}],
    "external_systems": [{"id": "stripe", "name": "Stripe", "description": "Card payments."}],
}
CONTAINERS = {
    "containers": [
        {
            "id": "web-app",
            "name": "Web App",
            "technology": "React",
            "responsibility": "Booking UI.",
            "serves": ["G1", "C1"],
            "data_owned": [],
        },
        {
            "id": "booking-service",
            "name": "Booking Service",
            "technology": "FastAPI + PostgreSQL",
            "responsibility": "Bookings.",
            "serves": ["G1", "A1"],
            "data_owned": ["bookings"],
        },
    ],
    "interfaces": [
        {
            "id": "booking-ui",
            "provider": "web-app",
            "consumers": ["traveller"],
            "kind": "ui",
            "description": "Booking screens.",
        },
        {
            "id": "booking-api",
            "provider": "booking-service",
            "consumers": ["web-app"],
            "kind": "sync-api",
            "description": "Create bookings with a payment token.",
        },
        {
            "id": "stripe-js",
            "provider": "stripe",
            "consumers": ["web-app"],
            "kind": "sync-api",
            "description": "Tokenises cards.",
        },
    ],
}
BOOKING_DATA = [
    {"name": "trip_id", "type": "string"},
    {"name": "payment_token", "type": "string", "description": "Stripe card token."},
]
CARD_DATA = [{"name": "card_number", "type": "string"}]
TOKEN_DATA = [{"name": "payment_token", "type": "string"}]
COMPONENTS = {
    "web-app/booking-page": {
        "serves": ["G1", "C1"],
        "implements": ["booking-ui"],
        "relations": [
            {"to": "booking-api", "kind": "calls", "description": "Books."},
            {"to": "stripe-js", "kind": "calls", "description": "Tokenises."},
        ],
        "inputs": [
            {
                "name": "card",
                "from": "traveller",
                "description": "Card typed in.",
                "data": CARD_DATA,
            },
            {"name": "token", "from": "stripe", "description": "Card token.", "data": TOKEN_DATA},
        ],
        "outputs": [
            {"name": "card", "to": "stripe", "description": "Card to tokenise.", "data": CARD_DATA},
            {
                "name": "booking-request",
                "to": "booking-controller",
                "description": "The booking to make.",
                "data": BOOKING_DATA,
            },
        ],
    },
    "booking-service/booking-controller": {
        "serves": ["G1", "A1"],
        "implements": ["booking-api"],
        "relations": [{"to": "booking-store", "kind": "calls", "description": "Persists."}],
        "inputs": [
            {
                "name": "booking-request",
                "from": "booking-page",
                "description": "The booking to make.",
                "data": BOOKING_DATA,
            }
        ],
        "outputs": [
            {"name": "booking", "to": "booking-store", "description": "Row.", "data": BOOKING_DATA}
        ],
    },
    "booking-service/booking-store": {
        "implements": [],
        "relations": [],
        "inputs": [
            {
                "name": "booking",
                "from": "booking-controller",
                "description": "Row.",
                "data": BOOKING_DATA,
            }
        ],
        "outputs": [],
    },
}
PASS = {"verdict": "PASS", "findings": []}
CRITICAL = {
    "verdict": "FINDINGS",
    "findings": [
        {
            "id": "F1",
            "severity": "critical",
            "refs": ["C1"],
            "issue": "x",
            "evidence": "y",
            "proposal": "z",
        }
    ],
}


def put(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def cli(*args: str) -> int:
    return c4_model.main(list(args))


def hook(event: dict, monkeypatch) -> dict | None:
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(event)))
    out = io.StringIO()
    monkeypatch.setattr(sys, "stdout", out)
    assert c4_hook.main() == 0
    monkeypatch.setattr(sys, "stdout", sys.__stdout__)
    text = out.getvalue().strip()
    return json.loads(text) if text else None


def denied(response) -> bool:
    return bool(response) and response["hookSpecificOutput"].get("permissionDecision") == "deny"


@pytest.fixture
def run(tmp_path, monkeypatch) -> Path:
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    assert cli("init", "trip") == 0
    return tmp_path / ".c4_design" / "trip"


def phase(run: Path) -> str:
    return json.loads((run / "state.json").read_text())["phase"]


def approve(run: Path, monkeypatch) -> None:
    put(run / "brief.json", BRIEF)
    hook({"hook_event_name": "UserPromptSubmit", "prompt": "approve brief"}, monkeypatch)
    assert cli("advance") == 0


def write_containers(run: Path) -> None:
    put(run / "model" / "context.json", CONTEXT)
    put(run / "model" / "containers.json", CONTAINERS)


def write_components(run: Path) -> None:
    for key, extra in COMPONENTS.items():
        container, comp = key.split("/")
        put(
            run / "model" / "components" / container / f"{comp}.json",
            {
                "id": comp,
                "container": container,
                "name": comp,
                "technology": "t",
                "responsibility": "r",
                "serves": ["G1"],
                **extra,
            },
        )


def to_components(run: Path, monkeypatch) -> None:
    approve(run, monkeypatch)
    write_containers(run)
    for cid in ("web-app", "booking-service"):
        put(run / "audits" / "containers" / f"{cid}.r1.json", {"target": cid, "round": 1, **PASS})
    assert cli("advance") == 0 and phase(run) == "CHALLENGE"
    put(run / "challenge" / "containers.c1.json", {"target": "containers", "round": 1, **PASS})
    assert cli("advance") == 0 and phase(run) == "COMPONENTS"


# ---------------------------------------------------------------- intake gate


def test_intake_needs_the_humans_approval_of_the_current_brief(run, monkeypatch):
    put(run / "brief.json", BRIEF)
    assert cli("advance") == 1
    response = hook(
        {"hook_event_name": "UserPromptSubmit", "prompt": "Approve brief."}, monkeypatch
    )
    assert "approved" in response["hookSpecificOutput"]["additionalContext"]
    put(
        run / "brief.json",
        {**BRIEF, "goals": BRIEF["goals"] + [{"id": "G2", "text": "Added later."}]},
    )
    assert cli("advance") == 1  # the approval was for the earlier brief
    hook({"hook_event_name": "UserPromptSubmit", "prompt": "approve brief"}, monkeypatch)
    assert cli("advance") == 0 and phase(run) == "CONTAINERS"


def test_an_ordinary_prompt_records_no_approval(run, monkeypatch):
    put(run / "brief.json", BRIEF)
    assert (
        hook(
            {"hook_event_name": "UserPromptSubmit", "prompt": "I approve brief changes later"},
            monkeypatch,
        )
        is None
    )
    assert not (run / "approval.json").exists()


def test_an_invalid_brief_is_not_approved(run, monkeypatch):
    put(run / "brief.json", {**BRIEF, "goals": [{"id": "X1", "text": "bad id"}]})
    response = hook({"hook_event_name": "UserPromptSubmit", "prompt": "approve brief"}, monkeypatch)
    assert "NOT recorded" in response["hookSpecificOutput"]["additionalContext"]
    assert not (run / "approval.json").exists()


# ---------------------------------------------------------------- model checks


@pytest.mark.parametrize("kind", [None, "firm", ""])
def test_a_choice_must_be_marked_hard_or_soft(run, kind):
    choice = {"id": "A1", "text": "PostgreSQL for bookings."}
    put(
        run / "brief.json",
        {**BRIEF, "choices": [choice if kind is None else {**choice, "kind": kind}]},
    )
    assert any("A1" in e and "kind" in e for e in c4_model.check_model(run, "brief")[0])
    put(run / "brief.json", {**BRIEF, "choices": [{**choice, "kind": "soft"}]})
    assert c4_model.check_model(run, "brief")[0] == []


def test_every_brief_id_must_be_served_or_excepted(run):
    put(run / "brief.json", BRIEF)
    write_containers(run)
    doc = json.loads(json.dumps(CONTAINERS))
    doc["containers"][0]["serves"] = ["G1"]  # nobody serves C1 now
    put(run / "model" / "containers.json", doc)
    errors, _ = c4_model.check_model(run, "containers")
    assert any("no container serves C1" in e for e in errors)
    doc["coverage_exceptions"] = [{"id": "C1", "reason": "handled by Stripe"}]
    put(run / "model" / "containers.json", doc)
    assert c4_model.check_model(run, "containers")[0] == []


def test_interfaces_must_connect_known_elements(run):
    put(run / "brief.json", BRIEF)
    write_containers(run)
    doc = json.loads(json.dumps(CONTAINERS))
    doc["interfaces"][1]["consumers"] = ["ghost"]
    put(run / "model" / "containers.json", doc)
    errors, _ = c4_model.check_model(run, "containers")
    assert any("consumer 'ghost'" in e for e in errors)


def test_a_cross_container_relation_must_target_an_interface_not_a_component(run):
    put(run / "brief.json", BRIEF)
    write_containers(run)
    write_components(run)
    assert c4_model.check_model(run, "components")[0] == []
    put(
        run / "model" / "components" / "web-app" / "booking-page.json",
        {
            "id": "booking-page",
            "container": "web-app",
            "name": "p",
            "technology": "t",
            "responsibility": "r",
            "serves": ["G1"],
            "implements": ["booking-ui"],
            "relations": [
                {"to": "booking-controller", "kind": "calls", "description": "direct"},
                {"to": "stripe-js", "kind": "calls", "description": "Tokenises."},
            ],
        },
    )
    errors, _ = c4_model.check_model(run, "components")
    assert any("crosses containers" in e for e in errors)
    assert any("consumes booking-api but no component relates to it" in e for e in errors)


def test_a_provided_interface_needs_an_implementing_component(run):
    put(run / "brief.json", BRIEF)
    write_containers(run)
    write_components(run)
    path = run / "model" / "components" / "booking-service" / "booking-controller.json"
    doc = json.loads(path.read_text())
    doc["implements"] = []
    put(path, doc)
    errors, _ = c4_model.check_model(run, "components")
    assert any("no component implements its interface booking-api" in e for e in errors)


# ---------------------------------------------------------------- review rounds


def test_an_accepted_critical_finding_forces_a_second_round(run, monkeypatch):
    approve(run, monkeypatch)
    write_containers(run)
    put(
        run / "audits" / "containers" / "web-app.r1.json",
        {"target": "web-app", "round": 1, **CRITICAL},
    )
    assert cli("advance") == 1  # booking-service not audited yet
    put(
        run / "audits" / "containers" / "booking-service.r1.json",
        {"target": "booking-service", "round": 1, **PASS},
    )
    assert cli("advance") == 1  # no disposition for F1
    decision = {"review": "audits/containers/web-app.r1.json", "finding": "F1", "rationale": "ok"}
    put(
        run / "decisions" / "containers.r1.json",
        {"round": 1, "dispositions": [{**decision, "decision": "ACCEPTED"}]},
    )
    gaps = c4_model.gate(run, "CONTAINERS")
    assert any("round 2 review needed" in g for g in gaps)
    for cid in ("web-app", "booking-service"):
        put(run / "audits" / "containers" / f"{cid}.r2.json", {"target": cid, "round": 2, **PASS})
    assert cli("advance") == 0 and phase(run) == "CHALLENGE"


def test_a_rejected_critical_finding_closes_after_one_round(run, monkeypatch):
    approve(run, monkeypatch)
    write_containers(run)
    put(
        run / "audits" / "containers" / "web-app.r1.json",
        {"target": "web-app", "round": 1, **CRITICAL},
    )
    put(
        run / "audits" / "containers" / "booking-service.r1.json",
        {"target": "booking-service", "round": 1, **PASS},
    )
    put(
        run / "decisions" / "containers.r1.json",
        {
            "round": 1,
            "dispositions": [
                {
                    "review": "audits/containers/web-app.r1.json",
                    "finding": "F1",
                    "decision": "REJECTED",
                    "rationale": "A1 rules it out",
                }
            ],
        },
    )
    assert cli("advance") == 0


def test_a_pass_verdict_with_findings_is_malformed(run, monkeypatch):
    approve(run, monkeypatch)
    write_containers(run)
    for cid in ("web-app", "booking-service"):
        put(
            run / "audits" / "containers" / f"{cid}.r1.json",
            {"target": cid, "round": 1, "verdict": "PASS", "findings": CRITICAL["findings"]},
        )
    assert cli("advance") == 1


def test_full_run_reaches_done_and_renders(run, monkeypatch):
    to_components(run, monkeypatch)
    write_components(run)
    assert cli("advance") == 1  # components not audited
    for comp in ("booking-page", "booking-controller", "booking-store"):
        put(run / "audits" / "components" / f"{comp}.r1.json", {"target": comp, "round": 1, **PASS})
    assert cli("advance") == 0 and phase(run) == "CONTAINER_INTEGRATION"
    for cid in ("web-app", "booking-service"):
        put(run / "integration" / f"{cid}.r1.json", {"target": cid, "round": 1, **PASS})
    assert cli("advance") == 0
    put(run / "integration" / "global.r1.json", {"target": "global", "round": 1, **PASS})
    assert cli("advance") == 0 and phase(run) == "DONE"
    text = (run / "architecture.md").read_text(encoding="utf-8")
    assert "Booking Service" in text and "web-app -->" in text and "Model check errors" not in text
    assert (run / "architecture.html").is_file()


# ---------------------------------------------------------------- data in and out


def component_file(run: Path, key: str) -> Path:
    container, comp = key.split("/")
    return run / "model" / "components" / container / f"{comp}.json"


def edit_component(run: Path, key: str, change) -> None:
    path = component_file(run, key)
    item = json.loads(path.read_text(encoding="utf-8"))
    change(item)
    put(path, item)


def cli_out(*args: str) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = cli(*args)
    return code, out.getvalue()


def validate(*level: str) -> tuple[int, str]:
    return cli_out("validate", *level)


def test_the_fixture_model_is_valid_at_every_level(run):
    finished_model(run)
    assert validate() == (0, "valid\n")
    assert validate("--level", "global") == (0, "valid\n")


@pytest.mark.parametrize(
    "change, expected",
    [
        (lambda c: c.pop("inputs"), "inputs: must be a list"),
        (lambda c: c.update(inputs=[], outputs=[]), "has no inputs and no outputs"),
        (lambda c: c["outputs"][0].update(data=[]), "card: data must list"),
        (lambda c: c["outputs"][0]["data"][0].pop("type"), "card: data field card_number"),
        (lambda c: c["outputs"][0].update(to="nowhere"), "'nowhere' is not a component"),
        (lambda c: c["inputs"][0].pop("from"), "card: from"),
        (
            lambda c: c["outputs"].append(dict(c["outputs"][0])),
            "output card to stripe is listed twice",
        ),
    ],
)
def test_a_component_lists_its_inputs_and_outputs_with_their_data(run, change, expected):
    finished_model(run)
    edit_component(run, "web-app/booking-page", change)
    code, out = validate()
    assert code == 1 and expected in out


def test_an_output_needs_the_matching_input_on_the_receiving_component(run):
    finished_model(run)
    edit_component(run, "booking-service/booking-store", lambda c: c.update(inputs=[]))
    code, out = validate()
    assert code == 1
    assert "booking-controller output booking goes to booking-store" in out


def test_an_input_needs_the_matching_output_on_the_sending_component(run):
    finished_model(run)
    edit_component(run, "booking-service/booking-controller", lambda c: c.update(outputs=[]))
    code, out = validate()
    assert code == 1
    assert "booking-store input booking comes from booking-controller" in out


def test_data_sent_and_received_must_have_the_same_structure(run):
    finished_model(run)
    edit_component(
        run,
        "booking-service/booking-store",
        lambda c: c["inputs"][0].update(data=[{"name": "trip_id", "type": "integer"}]),
    )
    code, out = validate()
    assert code == 1 and "booking: the data sent and the data received differ" in out


def test_flows_between_containers_are_checked_at_global_integration(run, monkeypatch):
    to_components(run, monkeypatch)
    write_components(run)
    edit_component(run, "booking-service/booking-controller", lambda c: c.update(inputs=[]))
    assert validate() == (0, "valid\n")  # designers work per container
    code, out = validate("--level", "global")
    assert code == 1 and "booking-page output booking-request goes to booking-controller" in out
    for comp in ("booking-page", "booking-controller", "booking-store"):
        put(run / "audits" / "components" / f"{comp}.r1.json", {"target": comp, "round": 1, **PASS})
    assert cli("advance") == 0
    for cid in ("web-app", "booking-service"):
        put(run / "integration" / f"{cid}.r1.json", {"target": cid, "round": 1, **PASS})
    assert cli("advance") == 0 and phase(run) == "GLOBAL_INTEGRATION"
    put(run / "integration" / "global.r1.json", {"target": "global", "round": 1, **PASS})
    assert cli("advance") == 1 and phase(run) == "GLOBAL_INTEGRATION"


def test_a_flow_may_name_the_interface_until_global_integration(run):
    finished_model(run)

    def via_interface(item):
        item["outputs"][1]["to"] = "booking-api"

    edit_component(run, "web-app/booking-page", via_interface)
    edit_component(
        run,
        "booking-service/booking-controller",
        lambda c: c["inputs"][0].update({"from": "booking-ui"}),
    )
    assert validate() == (0, "valid\n")
    code, out = validate("--level", "global")
    assert code == 1
    assert "booking-request: to 'booking-api' is an interface; name the component" in out
    assert "booking-request: from 'booking-ui' is an interface; name the component" in out


def test_done_writes_the_model_json_with_descriptions_and_data(run, monkeypatch):
    finished_model(run)
    assert cli("render") == 0
    model = json.loads((run / "architecture-model.json").read_text(encoding="utf-8"))
    assert set(model) == {"context", "containers", "components"}
    assert model["context"] == CONTEXT and model["containers"] == CONTAINERS
    controller = model["components"]["booking-service"]["booking-controller"]
    assert controller["responsibility"] == "r" and "_file" not in controller
    assert controller["inputs"] == COMPONENTS["booking-service/booking-controller"]["inputs"]
    assert controller["outputs"][0]["to"] == "booking-store"
    assert set(model["components"]["web-app"]) == {"booking-page"}


# ---------------------------------------------------------------- the HTML diagram


def diagram_parts(page: str) -> tuple[list, dict]:
    """The edges and help texts embedded in the page's script."""
    script = page.split("<script>")[1]
    edges = json.loads(script.split("const E=")[1].split(",H=")[0])
    help_texts = json.loads(script.split(",H=")[1].split(";\n")[0])
    return edges, help_texts


def finished_model(run: Path) -> None:
    put(run / "brief.json", BRIEF)
    write_containers(run)
    write_components(run)


def test_the_diagram_has_a_description_on_every_container_component_and_outside_party(run):
    finished_model(run)
    page = c4_diagram.diagram(run)
    _, help_texts = diagram_parts(page)
    expected = {
        "traveller",
        "stripe",
        "container:web-app",
        "container:booking-service",
        "booking-page",
        "booking-controller",
        "booking-store",
    }
    assert set(help_texts) == expected
    assert page.count('class="qm"') == len(expected) and 'class="em"' not in page
    assert help_texts["container:booking-service"]["parts"][0] == ["Responsibility", "Bookings."]


def test_the_diagram_draws_calls_and_labels_cross_container_ones_with_their_interface(run):
    finished_model(run)
    edges, _ = diagram_parts(c4_diagram.diagram(run))
    assert ["booking-api", "booking-page", "booking-controller"] in edges  # via the interface
    assert ["stripe-js", "booking-page", "stripe"] in edges  # to an external provider
    assert ["booking-ui", "traveller", "booking-page"] in edges  # a person using the UI
    assert ["", "booking-controller", "booking-store"] in edges  # inside one container
    assert len(edges) == 4


def test_model_text_cannot_break_out_of_the_diagram(run):
    finished_model(run)
    doc = json.loads(json.dumps(CONTAINERS))
    doc["containers"][1]["responsibility"] = "</script><b>x</b> {{EDGES}}"
    doc["containers"][1]["name"] = "<i>Bookings</i>"
    put(run / "model" / "containers.json", doc)
    page = c4_diagram.diagram(run)
    assert page.count("</script>") == 1 and "<b>x</b>" not in page
    markup = page.split("<script>")[0]
    assert "<i>Bookings</i>" not in markup and "&lt;i&gt;Bookings&lt;/i&gt;" in markup
    _, help_texts = diagram_parts(page)
    assert help_texts["container:booking-service"]["parts"][0][1] == "</script><b>x</b> {{EDGES}}"


def test_a_finished_run_is_not_shell_guarded(run, monkeypatch):
    approve(run, monkeypatch)
    event = {
        "hook_event_name": "PreToolUse",
        "tool_name": "Bash",
        "tool_input": {"command": "python -c \"open('.c4_design/trip/brief.json')\""},
    }
    assert denied(hook(event, monkeypatch))
    assert cli("block", "stop here") == 0
    assert hook(event, monkeypatch) is None


# ---------------------------------------------------------------- hook: spawns


def spawn(agent: str, lines: str, caller: str | None = None) -> dict:
    event = {
        "hook_event_name": "PreToolUse",
        "tool_name": "Agent",
        "tool_input": {"subagent_type": agent, "prompt": lines},
    }
    if caller:
        event["agent_type"] = caller
    return event


def test_spawns_are_held_to_their_phase_spawner_and_task_lines(run, monkeypatch):
    approve(run, monkeypatch)
    ok = "C4_TASK: design-containers\nC4_TARGET: containers\nC4_RUN: x"
    assert hook(spawn("c4-architect", ok), monkeypatch) is None
    assert denied(hook(spawn("c4-architect", "design the containers please"), monkeypatch))
    assert denied(
        hook(
            spawn("c4-component-designer", "C4_TASK: design-components\nC4_TARGET: web-app"),
            monkeypatch,
        )
    )  # wrong phase
    audit = "C4_TASK: audit-container\nC4_TARGET: web-app\nC4_ROUND: 1"
    assert denied(
        hook(spawn("c4-container-auditor", audit), monkeypatch)
    )  # the coordinator may not
    assert hook(spawn("c4-container-auditor", audit, caller="c4-architect"), monkeypatch) is None
    assert denied(
        hook(
            spawn("c4-container-auditor", audit.replace("1", "3"), caller="c4-architect"),
            monkeypatch,
        )
    )  # over the round cap
    assert denied(
        hook(
            spawn(
                "c4-container-auditor",
                "C4_TASK: audit-container\nC4_TARGET: web-app",
                caller="c4-architect",
            ),
            monkeypatch,
        )
    )  # no round
    assert hook(spawn("Explore", "anything"), monkeypatch) is None


# ---------------------------------------------------------------- hook: writes


def write(path: Path, agent: str | None) -> dict:
    event = {
        "hook_event_name": "PreToolUse",
        "tool_name": "Write",
        "tool_input": {"file_path": str(path)},
    }
    if agent:
        event["agent_type"] = agent
    return event


def test_each_agent_writes_only_its_own_files(run, monkeypatch):
    approve(run, monkeypatch)
    assert denied(hook(write(run / "model" / "containers.json", None), monkeypatch))
    assert denied(hook(write(run / "brief.json", None), monkeypatch))  # frozen after intake
    assert hook(write(run / "model" / "containers.json", "c4-architect"), monkeypatch) is None
    assert denied(
        hook(write(run / "audits" / "containers" / "web-app.r1.json", "c4-architect"), monkeypatch)
    )
    assert (
        hook(
            write(run / "audits" / "containers" / "web-app.r1.json", "c4-container-auditor"),
            monkeypatch,
        )
        is None
    )
    assert denied(hook(write(run / "state.json", "c4-architect"), monkeypatch))
    assert denied(hook(write(run.parent / "current", None), monkeypatch))
    assert hook(write(run.parent.parent / "notes.md", None), monkeypatch) is None  # outside the run


def test_the_next_component_waits_for_the_previous_audit(run, monkeypatch):
    to_components(run, monkeypatch)
    folder = run / "model" / "components" / "booking-service"
    put(
        folder / "booking-controller.json",
        {"id": "booking-controller", "container": "booking-service"},
    )
    nxt = write(folder / "booking-store.json", "c4-component-designer")
    assert denied(hook(nxt, monkeypatch))
    assert (
        hook(write(folder / "booking-controller.json", "c4-component-designer"), monkeypatch)
        is None
    )
    put(
        run / "audits" / "components" / "booking-controller.r1.json",
        {"target": "booking-controller", "round": 1, **CRITICAL},
    )
    assert denied(hook(nxt, monkeypatch))  # finding without disposition
    put(
        run / "decisions" / "components" / "booking-controller.r1.json",
        {
            "round": 1,
            "dispositions": [
                {
                    "review": "audits/components/booking-controller.r1.json",
                    "finding": "F1",
                    "decision": "ACCEPTED",
                    "rationale": "fixed",
                }
            ],
        },
    )
    assert hook(nxt, monkeypatch) is None
    other = write(
        run / "model" / "components" / "web-app" / "booking-page.json", "c4-component-designer"
    )
    assert hook(other, monkeypatch) is None  # containers are independent


def test_shell_writes_into_the_run_are_denied(run, monkeypatch):
    event = {
        "hook_event_name": "PreToolUse",
        "tool_name": "Bash",
        "tool_input": {"command": "echo '{}' > .c4_design/trip/state.json"},
    }
    assert denied(hook(event, monkeypatch))
    event["tool_input"]["command"] = "python3.12 -I c4_model.py advance"
    assert hook(event, monkeypatch) is None
    event["tool_input"]["command"] = "ls .c4_design/trip"
    assert hook(event, monkeypatch) is None


# ---------------------------------------------------------------- hook: stops


def test_the_coordinator_cannot_stop_mid_run(run, monkeypatch):
    assert hook({"hook_event_name": "Stop"}, monkeypatch) is None  # INTAKE waits for the human
    approve(run, monkeypatch)
    response = hook({"hook_event_name": "Stop"}, monkeypatch)
    assert response["decision"] == "block" and "CONTAINERS" in response["reason"]
    assert hook({"hook_event_name": "Stop", "stop_hook_active": True}, monkeypatch) is None
    assert cli("block", "brief contradicts itself") == 0
    assert hook({"hook_event_name": "Stop"}, monkeypatch) is None


def test_an_agent_cannot_finish_without_its_output(run, monkeypatch, tmp_path):
    approve(run, monkeypatch)
    write_containers(run)
    transcript = tmp_path / "agent.jsonl"
    prompt = "C4_TASK: audit-container\nC4_TARGET: web-app\nC4_ROUND: 1\nC4_RUN: x"
    transcript.write_text(
        json.dumps({"type": "user", "message": {"role": "user", "content": prompt}}) + "\n"
    )
    event = {
        "hook_event_name": "SubagentStop",
        "agent_type": "c4-container-auditor",
        "agent_transcript_path": str(transcript),
    }
    assert hook(event, monkeypatch)["decision"] == "block"
    put(
        run / "audits" / "containers" / "web-app.r1.json", {"target": "web-app", "round": 1, **PASS}
    )
    assert hook(event, monkeypatch) is None


def test_the_architect_cannot_finish_before_the_container_review_closes(run, monkeypatch, tmp_path):
    approve(run, monkeypatch)
    write_containers(run)
    transcript = tmp_path / "architect.jsonl"
    prompt = "C4_TASK: design-containers\nC4_TARGET: containers\nC4_RUN: x"
    transcript.write_text(
        json.dumps({"message": {"content": [{"type": "text", "text": prompt}]}}) + "\n"
    )
    event = {
        "hook_event_name": "SubagentStop",
        "agent_type": "c4-architect",
        "agent_transcript_path": str(transcript),
    }
    response = hook(event, monkeypatch)
    assert response["decision"] == "block" and "round 1 review missing" in response["reason"]


def test_nothing_is_enforced_without_an_active_run(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    assert hook({"hook_event_name": "Stop"}, monkeypatch) is None
    assert hook(write(tmp_path / ".c4_design" / "x" / "state.json", None), monkeypatch) is None


def test_the_coordinator_may_wait_while_agents_run_in_the_background(run, monkeypatch):
    approve(run, monkeypatch)
    event = {"hook_event_name": "Stop", "background_tasks": [{"id": "a1", "status": "running"}]}
    assert hook(event, monkeypatch) is None
    event["background_tasks"] = []
    assert hook(event, monkeypatch)["decision"] == "block"


# ---------------------------------------------------------------- escalations


def close_components_with_escalation(run: Path) -> None:
    write_components(run)
    for comp in ("booking-page", "booking-controller", "booking-store"):
        put(run / "audits" / "components" / f"{comp}.r1.json", {"target": comp, "round": 1, **PASS})
    put(
        run / "audits" / "components" / "booking-controller.r1.json",
        {"target": "booking-controller", "round": 1, **CRITICAL},
    )
    put(
        run / "decisions" / "components" / "booking-controller.r1.json",
        {
            "round": 1,
            "dispositions": [
                {
                    "review": "audits/components/booking-controller.r1.json",
                    "finding": "F1",
                    "decision": "PARTIAL",
                    "rationale": "needs an interface change",
                    "change": "x",
                    "escalate": "architect",
                }
            ],
        },
    )


def test_an_escalation_holds_the_phase_until_the_architect_decides_it(run, monkeypatch):
    to_components(run, monkeypatch)
    close_components_with_escalation(run)
    gaps = c4_model.gate(run, "COMPONENTS")
    assert gaps and "resolve-escalations" in gaps[0]
    lines = "C4_TASK: resolve-escalations\nC4_TARGET: escalations\nC4_RUN: x"
    assert hook(spawn("c4-architect", lines), monkeypatch) is None
    assert hook(write(run / "model" / "containers.json", "c4-architect"), monkeypatch) is None
    put(run / "decisions" / "escalations.components.json", {"dispositions": []})
    assert any("no decision on escalation" in g for g in c4_model.gate(run, "COMPONENTS"))
    decision = {"decisions": "decisions/components/booking-controller.r1.json", "finding": "F1"}
    put(
        run / "decisions" / "escalations.components.json",
        {"dispositions": [{**decision, "decision": "MAYBE", "rationale": "r"}]},
    )
    assert any("must be one of" in g for g in c4_model.gate(run, "COMPONENTS"))
    put(
        run / "decisions" / "escalations.components.json",
        {"dispositions": [{**decision, "decision": "ACCEPTED", "rationale": "r"}]},
    )
    assert cli("advance") == 0


def test_escalations_are_not_resolved_outside_their_phases(run, monkeypatch):
    approve(run, monkeypatch)
    lines = "C4_TASK: resolve-escalations\nC4_TARGET: escalations\nC4_RUN: x"
    assert denied(hook(spawn("c4-architect", lines), monkeypatch))  # CONTAINERS
    assert denied(
        hook(write(run / "decisions" / "escalations.containers.json", "c4-architect"), monkeypatch)
    )


# ---------------------------------------------------------------- messages, --run, render


def test_a_missing_decisions_file_is_named_with_its_folder(run, monkeypatch):
    to_components(run, monkeypatch)
    write_components(run)
    for comp in ("booking-page", "booking-controller", "booking-store"):
        put(run / "audits" / "components" / f"{comp}.r1.json", {"target": comp, "round": 1, **PASS})
    assert cli("advance") == 0
    put(run / "integration" / "web-app.r1.json", {"target": "web-app", "round": 1, **CRITICAL})
    gaps = c4_model.stage_gaps(run, c4_model.integration_stage(run, "web-app"))
    assert gaps == ["web-app integration: missing decisions/integration/web-app.r1.json"]


def test_the_run_option_finds_the_run_from_another_folder(run, tmp_path, monkeypatch, capsys):
    put(run / "brief.json", BRIEF)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(elsewhere))
    assert cli("validate", "--level", "brief") == 2
    assert cli("--run", str(run), "validate", "--level", "brief") == 0
    assert "valid" in capsys.readouterr().out


def test_the_container_diagram_shortens_long_technology_text(run, monkeypatch):
    put(run / "brief.json", BRIEF)
    write_containers(run)
    doc = json.loads(json.dumps(CONTAINERS))
    doc["containers"][1]["technology"] = "FastAPI service " * 10
    put(run / "model" / "containers.json", doc)
    diagram = "\n".join(c4_model.render(run).split("```mermaid")[1:2])
    assert "FastAPI service " * 3 not in diagram and "…" in diagram


def coverage_rows(text: str) -> dict[str, list[str]]:
    table = text.split("## Brief coverage", 1)[1].split("\n## ", 1)[0]
    rows = [r.strip("|").split("|") for r in table.splitlines() if r.startswith("| ")]
    return {r[0].strip(): [cell.strip() for cell in r[1:]] for r in rows[1:]}


def test_architecture_md_traces_every_brief_id_to_its_elements_or_exception(run):
    finished_model(run)
    brief = json.loads(json.dumps(BRIEF))
    brief["constraints"].append({"id": "C2", "text": "Bookings are kept for 7 years."})
    put(run / "brief.json", brief)
    doc = json.loads(json.dumps(CONTAINERS))
    doc["coverage_exceptions"] = [{"id": "C2", "reason": "Legal | records policy."}]
    put(run / "model" / "containers.json", doc)
    rows = coverage_rows(c4_model.render(run))
    assert list(rows) == ["G1", "C1", "C2", "A1"]
    assert rows["G1"][:3] == [
        "goal",
        "web-app, booking-service",
        "web-app/booking-page, booking-service/booking-controller, booking-service/booking-store",
    ]
    assert rows["C1"][1:3] == ["web-app", "web-app/booking-page"]
    assert rows["A1"][:3] == [
        "choice (hard)",
        "booking-service",
        "booking-service/booking-controller",
    ]
    assert rows["C2"] == ["constraint", "-", "-", "Legal / records policy."]


# ---------------------------------------------------------------- brief coverage


def test_an_id_a_container_serves_must_be_carried_by_one_of_its_components_to_leave_integration(
    run, monkeypatch
):
    major = {**CRITICAL["findings"][0], "severity": "major"}

    def naming(out: str, cid: str, ident: str) -> tuple[int, str]:
        hits = [
            (i, line) for i, line in enumerate(out.splitlines()) if cid in line and ident in line
        ]
        assert len(hits) == 1, out
        return hits[0]

    to_components(run, monkeypatch)
    write_components(run)
    edit_component(run, "web-app/booking-page", lambda c: c["serves"].remove("C1"))
    edit_component(run, "booking-service/booking-controller", lambda c: c["serves"].remove("A1"))
    for comp in ("booking-page", "booking-controller", "booking-store"):
        put(run / "audits" / "components" / f"{comp}.r1.json", {"target": comp, "round": 1, **PASS})

    # 1. validate never reports an uncarried id (B2)
    assert validate() == (0, "valid\n")
    assert validate("--level", "global") == (0, "valid\n")

    # 2. the COMPONENTS exit ignores an uncarried id (B1)
    code, out = cli_out("advance")
    assert code == 0
    assert out == "COMPONENTS -> CONTAINER_INTEGRATION\n"
    assert phase(run) == "CONTAINER_INTEGRATION"

    # 3a. the route is chosen per container; coverage follows open stage gaps, in container id
    # order (B3, B4, B5, B6, B22)
    put(
        run / "integration" / "booking-service.r1.json",
        {
            "target": "booking-service",
            "round": 1,
            "verdict": "FINDINGS",
            "findings": [{**major, "refs": ["A1"]}],
        },
    )
    put(
        run / "decisions" / "integration" / "booking-service.r1.json",
        {
            "round": 1,
            "dispositions": [
                {
                    "review": "integration/booking-service.r1.json",
                    "finding": "F1",
                    "decision": "REJECTED",
                    "rationale": "r",
                }
            ],
        },
    )
    code, out = cli_out("status")
    i_a1, a1 = naming(out, "booking-service", "A1")
    assert "resolve-escalations" in a1
    assert "integrate-container" not in a1
    i_c1, c1 = naming(out, "web-app", "C1")
    assert "integrate-container" in c1
    assert "resolve-escalations" not in c1
    i_gap = next(i for i, line in enumerate(out.splitlines()) if "round 1 review missing" in line)
    assert i_gap < i_a1 < i_c1

    # 3b. a stage open between rounds keeps the review-loop route (B6b)
    put(
        run / "integration" / "web-app.r1.json",
        {
            "target": "web-app",
            "round": 1,
            "verdict": "FINDINGS",
            "findings": [{**major, "refs": ["C1"]}],
        },
    )
    put(
        run / "decisions" / "integration" / "web-app.r1.json",
        {
            "round": 1,
            "dispositions": [
                {
                    "review": "integration/web-app.r1.json",
                    "finding": "F1",
                    "decision": "ACCEPTED",
                    "rationale": "r",
                }
            ],
        },
    )
    code, out = cli_out("status")
    _, c1 = naming(out, "web-app", "C1")
    assert "integrate-container" in c1
    assert "resolve-escalations" not in c1

    # 3c. a stage closed at REVIEW_CAP with a serious disposition routes to the architect (B6)
    put(
        run / "integration" / "web-app.r2.json",
        {
            "target": "web-app",
            "round": 2,
            "verdict": "FINDINGS",
            "findings": [{**major, "refs": ["C1"]}],
        },
    )
    put(
        run / "decisions" / "integration" / "web-app.r2.json",
        {
            "round": 2,
            "dispositions": [
                {
                    "review": "integration/web-app.r2.json",
                    "finding": "F1",
                    "decision": "ACCEPTED",
                    "rationale": "r",
                }
            ],
        },
    )
    code, out = cli_out("status")
    _, c1 = naming(out, "web-app", "C1")
    assert "resolve-escalations" in c1
    assert "integrate-container" not in c1

    # 4. advance refuses on every uncarried id, in serves order (B3, B22)
    edit_component(run, "booking-service/booking-controller", lambda c: c["serves"].append("A1"))
    edit_component(run, "web-app/booking-page", lambda c: c.update(serves=["A1"]))
    code, out = cli_out("advance")
    assert code == 1
    assert phase(run) == "CONTAINER_INTEGRATION"
    i_g1, _ = naming(out, "web-app", "G1")
    i_c1, _ = naming(out, "web-app", "C1")
    assert i_g1 < i_c1
    edit_component(run, "web-app/booking-page", lambda c: c.update(serves=["G1"]))

    # 5. a coverage exception never excuses an id still on serves (B7)
    path = run / "model" / "containers.json"
    doc = json.loads(path.read_text(encoding="utf-8"))
    doc["coverage_exceptions"] = [{"id": "C1", "reason": "handled by Stripe"}]
    put(path, doc)
    code, out = cli_out("advance")
    assert code == 1
    naming(out, "web-app", "C1")

    # 6. a component of another container carrying the id does not count (B8)
    edit_component(run, "booking-service/booking-controller", lambda c: c["serves"].append("C1"))
    code, out = cli_out("advance")
    assert code == 1
    naming(out, "web-app", "C1")

    # 7. carrying the id on a component of the same container ends the phase (B9)
    edit_component(run, "web-app/booking-page", lambda c: c["serves"].append("C1"))
    code, out = cli_out("advance")
    assert code == 0
    assert out == "CONTAINER_INTEGRATION -> GLOBAL_INTEGRATION\n"
    assert phase(run) == "GLOBAL_INTEGRATION"

    # 8. GLOBAL_INTEGRATION holds the gap (B4, B10, B11, B15)
    edit_component(run, "web-app/booking-page", lambda c: c["serves"].remove("C1"))

    # 8a'. the gap shows while the global stage is open, after the stage gap
    code, out = cli_out("status")
    _, c1 = naming(out, "web-app", "C1")
    assert "fix-global" in c1
    assert "resolve-escalations" not in c1
    assert "integrate-container" not in c1
    assert "round 1 review missing" in out

    # 8a. model errors return alone
    edit_component(run, "booking-service/booking-controller", lambda c: c.update(inputs=[]))
    code, out = cli_out("advance")
    assert code == 1
    assert "booking-page output booking-request goes to booking-controller" in out
    assert not any("web-app" in line and "C1" in line for line in out.splitlines())
    edit_component(
        run,
        "booking-service/booking-controller",
        lambda c: c.update(inputs=COMPONENTS["booking-service/booking-controller"]["inputs"]),
    )

    # 8b. closed at round 1: the line names round 1
    put(run / "integration" / "global.r1.json", {"target": "global", "round": 1, **PASS})
    code, out = cli_out("advance")
    assert code == 1
    assert phase(run) == "GLOBAL_INTEGRATION"
    _, c1 = naming(out, "web-app", "C1")
    assert "fix-global" in c1
    assert "round 1" in c1
    assert "round 2" not in c1

    # 8c. closed at round 2: the line names round 2
    put(
        run / "integration" / "global.r1.json",
        {
            "target": "global",
            "round": 1,
            "verdict": "FINDINGS",
            "findings": [{**major, "refs": ["C1"]}],
        },
    )
    put(
        run / "decisions" / "global.r1.json",
        {
            "round": 1,
            "dispositions": [
                {
                    "review": "integration/global.r1.json",
                    "finding": "F1",
                    "decision": "ACCEPTED",
                    "rationale": "r",
                }
            ],
        },
    )
    put(run / "integration" / "global.r2.json", {"target": "global", "round": 2, **PASS})
    code, out = cli_out("advance")
    assert code == 1
    _, c1 = naming(out, "web-app", "C1")
    assert "fix-global" in c1
    assert "round 2" in c1
    assert "round 1" not in c1


def test_the_container_integrator_must_report_each_uncarried_id_of_its_container(
    run, monkeypatch, tmp_path
):
    major = {**CRITICAL["findings"][0], "severity": "major"}
    finished_model(run)
    edit_component(run, "web-app/booking-page", lambda c: c["serves"].remove("C1"))

    def stop_event(target: str) -> dict:
        transcript = tmp_path / f"{target}.jsonl"
        prompt = f"C4_TASK: integrate-container\nC4_TARGET: {target}\nC4_ROUND: 1\nC4_RUN: x"
        transcript.write_text(
            json.dumps({"type": "user", "message": {"role": "user", "content": prompt}}) + "\n"
        )
        return {
            "hook_event_name": "SubagentStop",
            "agent_type": "c4-container-integrator",
            "agent_transcript_path": str(transcript),
        }

    # 1. a PASS review hiding an uncarried id is refused, naming that id only
    put(run / "integration" / "web-app.r1.json", {"target": "web-app", "round": 1, **PASS})
    r = hook(stop_event("web-app"), monkeypatch)
    assert r is not None and r["decision"] == "block"
    assert "C1" in r["reason"]
    assert "G1" not in r["reason"]

    # 2. a major finding whose refs miss the id does not report it
    finding = {**major, "refs": ["G1"], "issue": "C1 is carried by no component of web-app"}
    put(
        run / "integration" / "web-app.r1.json",
        {"target": "web-app", "round": 1, "verdict": "FINDINGS", "findings": [finding]},
    )
    r = hook(stop_event("web-app"), monkeypatch)
    assert r["decision"] == "block"
    assert "C1" in r["reason"]

    # 3. a minor finding on the id does not report it
    finding = {**major, "refs": ["C1"], "severity": "minor"}
    put(
        run / "integration" / "web-app.r1.json",
        {"target": "web-app", "round": 1, "verdict": "FINDINGS", "findings": [finding]},
    )
    r = hook(stop_event("web-app"), monkeypatch)
    assert r["decision"] == "block"
    assert "C1" in r["reason"]

    # 4. a major finding on the id reports it
    finding = {**major, "refs": ["C1"]}
    put(
        run / "integration" / "web-app.r1.json",
        {"target": "web-app", "round": 1, "verdict": "FINDINGS", "findings": [finding]},
    )
    assert hook(stop_event("web-app"), monkeypatch) is None

    # 5. a critical finding on the id reports it
    put(run / "integration" / "web-app.r1.json", {"target": "web-app", "round": 1, **CRITICAL})
    assert hook(stop_event("web-app"), monkeypatch) is None

    # 6. only the integrated container's own uncarried ids are owed
    put(
        run / "integration" / "booking-service.r1.json",
        {"target": "booking-service", "round": 1, **PASS},
    )
    assert hook(stop_event("booking-service"), monkeypatch) is None


# ---------------------------------------------------------------- container challenge

SOURCE = {
    "url": "https://example.org/post",
    "title": "One service is enough",
    "published": "2026-05",
}


def slimming(severity: str) -> dict:
    """A challenge proposal file with one finding of `severity`."""
    finding = {**CRITICAL["findings"][0], "severity": severity, "refs": ["web-app", "G1"]}
    return {
        "target": "containers",
        "verdict": "FINDINGS",
        "findings": [{**finding, "sources": [SOURCE], "keeps": "G1 stays in web-app."}],
    }


def verdict(verdict_text: str, severity: str) -> dict:
    return {
        "verdicts": [
            {"finding": "F1", "verdict": verdict_text, "severity": severity, "reason": "r"}
        ]
    }


def challenged(run: Path, k: int, severity: str, verdict_text: str = "CONFIRMED") -> None:
    put(run / "challenge" / f"containers.c{k}.json", {**slimming(severity), "round": k})
    put(
        run / "challenge" / f"containers.c{k}.audit.json",
        {"round": k, **verdict(verdict_text, severity)},
    )


def rework(run: Path, k: int, decision: str, edit: bool = True) -> None:
    """The architect's decision, in the next container pass, on challenge round `k`'s F1, and
    (when `edit`) a change to the container design."""
    disposition = {"review": f"challenge/containers.c{k}.json", "finding": "F1", "rationale": "r"}
    put(
        run / "decisions" / f"challenge.c{k}.json",
        {"dispositions": [{**disposition, "decision": decision}]},
    )
    if edit:
        design = json.loads((run / "model" / "containers.json").read_text(encoding="utf-8"))
        design["containers"][0]["responsibility"] += f" Reworked in pass {k + 1}."
        put(run / "model" / "containers.json", design)


def audit_containers(run: Path, rnd: int) -> None:
    for cid in ("web-app", "booking-service"):
        put(
            run / "audits" / "containers" / f"{cid}.r{rnd}.json",
            {"target": cid, "round": rnd, **PASS},
        )


def to_challenge(run: Path, monkeypatch) -> None:
    approve(run, monkeypatch)
    write_containers(run)
    audit_containers(run, 1)
    assert cli("advance") == 0 and phase(run) == "CHALLENGE"


@pytest.mark.parametrize(
    ("severity", "verdict_text"), [("minor", "CONFIRMED"), ("critical", "REFUTED")]
)
def test_a_challenge_without_a_confirmed_serious_finding_moves_on(
    run, monkeypatch, severity, verdict_text
):
    to_challenge(run, monkeypatch)
    challenged(run, 1, severity, verdict_text)
    assert cli("advance") == 0 and phase(run) == "COMPONENTS"


def test_challenge_findings_need_sources_and_a_complete_audit(run, monkeypatch):
    to_challenge(run, monkeypatch)
    assert any("containers.c1.json" in g for g in c4_model.gate(run, "CHALLENGE"))
    bare = slimming("major")
    del bare["findings"][0]["sources"]
    put(run / "challenge" / "containers.c1.json", {**bare, "round": 1})
    assert any("sources" in g for g in c4_model.gate(run, "CHALLENGE"))
    unkept = slimming("major")
    del unkept["findings"][0]["keeps"]
    put(run / "challenge" / "containers.c1.json", {**unkept, "round": 1})
    assert any("keeps" in g for g in c4_model.gate(run, "CHALLENGE"))
    put(run / "challenge" / "containers.c1.json", {**slimming("major"), "round": 1})
    assert any("containers.c1.audit.json" in g for g in c4_model.gate(run, "CHALLENGE"))
    put(run / "challenge" / "containers.c1.audit.json", {"round": 1, "verdicts": []})
    assert any("F1" in g for g in c4_model.gate(run, "CHALLENGE"))
    put(run / "challenge" / "containers.c1.audit.json", {"round": 1, **verdict("MAYBE", "major")})
    assert cli("advance") == 1


def test_a_confirmed_major_finding_reopens_the_containers_for_rework(run, monkeypatch):
    to_challenge(run, monkeypatch)
    challenged(run, 1, "major")
    assert cli("advance") == 0 and phase(run) == "CONTAINERS"
    assert any("challenge.c1.json" in g for g in c4_model.gate(run, "CONTAINERS"))
    rework(run, 1, "ACCEPTED")
    assert any("round 3 review missing" in g for g in c4_model.gate(run, "CONTAINERS"))
    audit_containers(run, 3)
    assert cli("advance") == 0 and phase(run) == "CHALLENGE"
    put(run / "challenge" / "containers.c2.json", {"target": "containers", "round": 2, **PASS})
    assert cli("advance") == 0 and phase(run) == "COMPONENTS"


def test_a_rework_that_rejects_everything_skips_the_reaudit_and_the_next_challenge(
    run, monkeypatch
):
    to_challenge(run, monkeypatch)
    challenged(run, 1, "critical")
    assert cli("advance") == 0
    rework(run, 1, "REJECTED", edit=False)
    assert cli("advance") == 0 and phase(run) == "COMPONENTS"


@pytest.mark.parametrize("decision", ["ACCEPTED", "PARTIAL"])
def test_an_adopted_finding_must_change_the_design(run, monkeypatch, decision):
    to_challenge(run, monkeypatch)
    challenged(run, 1, "critical")
    assert cli("advance") == 0
    rework(run, 1, decision, edit=False)
    assert any("unchanged" in g for g in c4_model.gate(run, "CONTAINERS"))
    assert cli("advance") == 1


def test_an_edited_design_is_reaudited_whatever_the_dispositions_say(run, monkeypatch):
    to_challenge(run, monkeypatch)
    challenged(run, 1, "critical")
    assert cli("advance") == 0
    rework(run, 1, "REJECTED", edit=True)
    assert any("round 3 review missing" in g for g in c4_model.gate(run, "CONTAINERS"))
    assert cli("advance") == 1


@pytest.mark.parametrize(
    ("proposed", "confirmed", "after"),
    [("minor", "major", "CONTAINERS"), ("critical", "minor", "COMPONENTS")],
)
def test_the_auditor_not_the_evaluator_grades_the_severity(
    run, monkeypatch, proposed, confirmed, after
):
    to_challenge(run, monkeypatch)
    put(run / "challenge" / "containers.c1.json", {**slimming(proposed), "round": 1})
    put(
        run / "challenge" / "containers.c1.audit.json",
        {"round": 1, **verdict("CONFIRMED", confirmed)},
    )
    assert cli("advance") == 0 and phase(run) == after


def test_only_intake_requires_a_choice_kind(run, monkeypatch):
    to_challenge(run, monkeypatch)
    brief = {**BRIEF, "choices": [{"id": "A1", "text": "PostgreSQL for bookings."}]}
    put(run / "brief.json", brief)
    assert not any("kind" in e for e in c4_model.check_model(run, "containers")[0])
    assert any("kind" in e for e in c4_model.check_model(run, "brief")[0])


def test_the_challenge_runs_at_most_twice(run, monkeypatch):
    to_challenge(run, monkeypatch)
    challenged(run, 1, "critical")
    assert cli("advance") == 0
    rework(run, 1, "PARTIAL")
    audit_containers(run, 3)
    assert cli("advance") == 0 and phase(run) == "CHALLENGE"
    challenged(run, 2, "major")
    assert cli("advance") == 0 and phase(run) == "CONTAINERS"
    rework(run, 2, "ACCEPTED")
    audit_containers(run, 5)
    assert cli("advance") == 0 and phase(run) == "COMPONENTS"


def test_challenge_spawns_and_writes_are_held_to_their_round_and_owner(run, monkeypatch):
    to_challenge(run, monkeypatch)
    task = "C4_TASK: challenge-containers\nC4_TARGET: containers\nC4_ROUND: {}"
    assert hook(spawn("c4-challenge-evaluator", task.format(1)), monkeypatch) is None
    assert denied(hook(spawn("c4-challenge-evaluator", task.format(2)), monkeypatch))
    audit = "C4_TASK: audit-challenge\nC4_TARGET: containers\nC4_ROUND: 1"
    assert hook(spawn("c4-challenge-auditor", audit), monkeypatch) is None
    proposals = run / "challenge" / "containers.c1.json"
    assert hook(write(proposals, "c4-challenge-evaluator"), monkeypatch) is None
    assert denied(hook(write(proposals, "c4-challenge-auditor"), monkeypatch))
    assert (
        hook(
            write(run / "challenge" / "containers.c1.audit.json", "c4-challenge-auditor"),
            monkeypatch,
        )
        is None
    )
    assert denied(hook(write(run / "model" / "containers.json", "c4-architect"), monkeypatch))
    challenged(run, 1, "major")
    assert cli("advance") == 0
    reworking = "C4_TASK: rework-containers\nC4_TARGET: containers\nC4_ROUND: 2"
    assert hook(spawn("c4-architect", reworking), monkeypatch) is None
    assert denied(hook(spawn("c4-architect", reworking.replace("2", "1")), monkeypatch))
    assert hook(write(run / "decisions" / "challenge.c1.json", "c4-architect"), monkeypatch) is None
    reaudit = "C4_TASK: audit-container\nC4_TARGET: web-app\nC4_ROUND: {}"
    assert (
        hook(spawn("c4-container-auditor", reaudit.format(3), "c4-architect"), monkeypatch) is None
    )
    assert denied(
        hook(spawn("c4-container-auditor", reaudit.format(1), "c4-architect"), monkeypatch)
    )


def test_a_challenger_cannot_finish_without_its_file(run, monkeypatch, tmp_path):
    to_challenge(run, monkeypatch)
    transcript = tmp_path / "challenger.jsonl"
    prompt = "C4_TASK: challenge-containers\nC4_TARGET: containers\nC4_ROUND: 1\nC4_RUN: x"
    transcript.write_text(json.dumps({"message": {"content": prompt}}) + "\n")
    event = {
        "hook_event_name": "SubagentStop",
        "agent_type": "c4-challenge-evaluator",
        "agent_transcript_path": str(transcript),
    }
    assert hook(event, monkeypatch)["decision"] == "block"
    put(run / "challenge" / "containers.c1.json", {**slimming("major"), "round": 1})
    assert hook(event, monkeypatch) is None
