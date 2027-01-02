"""Validate a C4 design run and move it through its phases.

INTENT: Give the designing-c4-architecture skill one deterministic authority for what its run files
    must contain and when a phase is finished, so phase order and model integrity do not depend on
    any agent remembering the procedure.
OWNS: The run-file layout, the JSON schemas of the brief, model, review and decision files, the
    review-round rule, the phase gates (c4_challenge.py owns the container challenge's), and
    `state.json` (only this script writes it).
INPUTS: The run folder `<project>/.c4_design/<run-id>/` named by `<project>/.c4_design/current`;
    `CLAUDE_PROJECT_DIR` (else the working directory) as the project.
OUTPUTS: CLI subcommands `init`, `status`, `validate`, `advance`, `block`, `render`; exit 0 on
    success, 1 when a check or gate fails (the reasons on stdout), 2 on misuse. At DONE and on
    `render`: architecture.md, architecture.html and architecture-model.json.
INVARIANTS: A phase advances only when its gate holds on the files as they are now. The brief
    is frozen once approved: the approval is bound to the brief's digest.
EXCLUDES: Judging design quality (the auditors and integrators do that); recording the human
    approval (the hook does that from the human's own prompt); any network or LLM call.
SOURCE_OF_TRUTH: the skill's SKILL.md and references/schema.md.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

PHASES = (
    "INTAKE",
    "CONTAINERS",
    "CHALLENGE",  # c4_challenge.py: may send the run back to CONTAINERS for a rework pass
    "COMPONENTS",
    "CONTAINER_INTEGRATION",
    "GLOBAL_INTEGRATION",
    "DONE",
)
STOPPABLE = frozenset({"INTAKE", "DONE", "BLOCKED"})
REVIEW_CAP = 2  # audit rounds for containers and for each integration check
SEVERITIES = ("critical", "major", "minor")
DECISIONS = ("ACCEPTED", "PARTIAL", "REJECTED")
INTERFACE_KINDS = ("sync-api", "async-event", "data-store", "file", "ui", "other")
RELATION_KINDS = ("calls", "publishes-to", "subscribes-to", "reads", "writes", "uses")
BRIEF_PREFIX = {"goals": "G", "constraints": "C", "choices": "A"}
CHOICE_KINDS = ("hard", "soft")  # required at intake only: runs and JAAO briefs before it lack it
ELEMENT_ID = re.compile(r"^[a-z][a-z0-9-]*$")
RUN_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
ROOT = ".c4_design"
RUN_FOLDERS = frozenset({"model", "audits", "integration", "decisions", "challenge"})  # run top
DIAGRAM_LABEL = 40  # characters of a container's technology shown in the container diagram


class C4Error(RuntimeError):
    """A run file is missing or unreadable."""


def project_dir() -> Path:
    return Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd())


def active_run(project: Path | None = None) -> Path | None:
    """The active run folder, or None when no run is active."""
    root = (project or project_dir()) / ROOT
    pointer = root / "current"
    if not pointer.is_file():
        return None
    run_id = pointer.read_text(encoding="utf-8").strip()
    run = root / run_id
    return run if run_id and RUN_ID.match(run_id) and (run / "state.json").is_file() else None


def _label(path: Path) -> str:
    """A run file's name with enough of its folder to tell a review from a decision."""
    parts = path.parts
    depth = next((k for k in (3, 2) if len(parts) >= k and parts[-k] in RUN_FOLDERS), 1)
    return "/".join(parts[-depth:])


def load(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise C4Error(f"missing {_label(path)}") from None
    except (OSError, ValueError) as exc:
        raise C4Error(f"unreadable {_label(path)}: {exc}") from None


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else ""


def state(run: Path) -> dict:
    return load(run / "state.json")


def _write_state(run: Path, data: dict) -> None:
    (run / "state.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


# ---------------------------------------------------------------- model


@dataclass
class Model:
    brief_ids: set[str] = field(default_factory=set)
    containers: dict[str, dict] = field(default_factory=dict)
    interfaces: dict[str, dict] = field(default_factory=dict)
    context_ids: set[str] = field(default_factory=set)
    components: dict[str, dict] = field(default_factory=dict)  # id -> component (with "_file")


def _text(obj: dict, key: str, where: str, errors: list[str]) -> None:
    if not isinstance(obj.get(key), str) or not obj[key].strip():
        errors.append(f"{where}: `{key}` must be a non-empty string")


def _ids(items, where: str, errors: list[str]) -> list[dict]:
    if not isinstance(items, list):
        errors.append(f"{where}: must be a list")
        return []
    if not all(isinstance(i, dict) for i in items):
        errors.append(f"{where}: entries must be objects")
    return [i for i in items if isinstance(i, dict)]


def check_brief(run: Path, errors: list[str], intake: bool = False) -> set[str]:
    try:
        brief = load(run / "brief.json")
    except C4Error as exc:
        errors.append(str(exc))
        return set()
    seen: set[str] = set()
    system = brief.get("system") if isinstance(brief.get("system"), dict) else {}
    _text(system, "name", "brief.system", errors)
    _text(system, "description", "brief.system", errors)
    for section, prefix in BRIEF_PREFIX.items():
        entries = _ids(brief.get(section, []), f"brief.{section}", errors)
        if section == "goals" and not entries:
            errors.append("brief.goals: at least one goal is required")
        for entry in entries:
            ident = entry.get("id", "")
            if not re.fullmatch(rf"{prefix}\d+", str(ident)):
                errors.append(f"brief.{section}: id {ident!r} must look like {prefix}1")
            elif ident in seen:
                errors.append(f"brief: duplicate id {ident}")
            seen.add(str(ident))
            _text(entry, "text", f"brief {ident}", errors)
            if intake and section == "choices" and entry.get("kind") not in CHOICE_KINDS:
                errors.append(f"brief {ident}: `kind` must be hard or soft")
    return seen


def _serves(item: dict, where: str, brief_ids: set[str], errors: list[str], required: bool) -> None:
    serves = item.get("serves", [])
    if not isinstance(serves, list) or (required and not serves):
        errors.append(f"{where}: `serves` must list the brief ids it serves")
        return
    errors.extend(f"{where}: serves unknown brief id {s!r}" for s in serves if s not in brief_ids)


def _new_id(ident, where: str, taken: set[str], errors: list[str]) -> bool:
    if not isinstance(ident, str) or not ELEMENT_ID.match(ident):
        errors.append(f"{where}: id {ident!r} must be lower-kebab-case")
        return False
    if ident in taken:
        errors.append(f"{where}: id {ident!r} is already used by another element")
        return False
    taken.add(ident)
    return True


def _load_context(run: Path, model: Model, taken: set[str], errors: list[str]) -> None:
    try:
        context = load(run / "model" / "context.json")
    except C4Error as exc:
        errors.append(str(exc))
        return
    for key in ("actors", "external_systems"):
        for item in _ids(context.get(key, []), f"context.{key}", errors):
            if _new_id(item.get("id"), f"context.{key}", taken, errors):
                model.context_ids.add(item["id"])
            _text(item, "description", f"context {item.get('id')}", errors)


def _load_container_list(doc: dict, model: Model, taken: set[str], errors: list[str]) -> None:
    for item in _ids(doc.get("containers", []), "containers", errors):
        where = f"container {item.get('id')}"
        if _new_id(item.get("id"), "containers", taken, errors):
            model.containers[item["id"]] = item
        for key in ("name", "technology", "responsibility"):
            _text(item, key, where, errors)
        _serves(item, where, model.brief_ids, errors, required=True)
    if not model.containers:
        errors.append("containers: at least one container is required")


def _consumer_list(item: dict, where: str, errors: list[str]) -> list:
    consumers = item.get("consumers")
    if isinstance(consumers, list) and consumers:
        return consumers
    errors.append(f"{where}: `consumers` must name at least one consumer")
    return []


def _check_interface_ends(item: dict, where: str, model: Model, errors: list[str]) -> None:
    """Provider and consumers are known elements, and the interface touches this system."""
    endpoints = set(model.containers) | model.context_ids
    provider = item.get("provider")
    consumers = _consumer_list(item, where, errors)
    if provider not in endpoints:
        errors.append(
            f"{where}: provider {provider!r} is not a container, actor or external system"
        )
    errors.extend(
        f"{where}: consumer {c!r} is not another container, actor or external system"
        for c in consumers
        if c not in endpoints or c == provider
    )
    if provider not in model.containers and not any(c in model.containers for c in consumers):
        errors.append(f"{where}: neither its provider nor a consumer is a container of this system")


def _load_interfaces(doc: dict, model: Model, taken: set[str], errors: list[str]) -> None:
    for item in _ids(doc.get("interfaces", []), "interfaces", errors):
        where = f"interface {item.get('id')}"
        if _new_id(item.get("id"), "interfaces", taken, errors):
            model.interfaces[item["id"]] = item
        _text(item, "description", where, errors)
        if item.get("kind") not in INTERFACE_KINDS:
            errors.append(f"{where}: kind must be one of {', '.join(INTERFACE_KINDS)}")
        _check_interface_ends(item, where, model, errors)
        _serves(item, where, model.brief_ids, errors, required=False)


def _check_coverage(doc: dict, model: Model, errors: list[str]) -> None:
    """Every brief id is served by a container or excepted with a reason."""
    covered = {s for c in model.containers.values() for s in c.get("serves", [])}
    listed = _ids(doc.get("coverage_exceptions", []), "coverage_exceptions", errors)
    exceptions = {e.get("id"): e for e in listed}
    for ident, exc in exceptions.items():
        if ident not in model.brief_ids:
            errors.append(f"coverage_exceptions: unknown brief id {ident!r}")
        _text(exc, "reason", f"coverage exception {ident}", errors)
    errors.extend(
        f"coverage: no container serves {ident} and it has no coverage exception"
        for ident in sorted(model.brief_ids - covered - set(exceptions))
    )


def _check_reachable(model: Model, errors: list[str]) -> None:
    for cid in model.containers:
        ends = (
            i
            for i in model.interfaces.values()
            if cid == i.get("provider") or cid in i.get("consumers", [])
        )
        if next(ends, None) is None:
            errors.append(
                f"container {cid}: has no interface; nothing can reach it and it reaches nothing"
            )


def check_containers(run: Path, errors: list[str]) -> Model:
    model = Model(brief_ids=check_brief(run, errors))
    taken: set[str] = set()
    _load_context(run, model, taken, errors)
    try:
        doc = load(run / "model" / "containers.json")
    except C4Error as exc:
        errors.append(str(exc))
        return model
    _load_container_list(doc, model, taken, errors)
    _load_interfaces(doc, model, taken, errors)
    _check_coverage(doc, model, errors)
    _check_reachable(model, errors)
    return model


def load_components(run: Path, model: Model, errors: list[str]) -> None:
    folder = run / "model" / "components"
    for path in sorted(folder.glob("*/*.json")) if folder.is_dir() else []:
        rel = path.relative_to(run).as_posix()
        try:
            item = load(path)
        except C4Error as exc:
            errors.append(f"{rel}: {exc}")
            continue
        if not isinstance(item, dict):
            errors.append(f"{rel}: must be an object")
            continue
        if item.get("id") != path.stem or item.get("container") != path.parent.name:
            errors.append(f"{rel}: id and container must match the file name and folder")
        if path.parent.name not in model.containers:
            errors.append(f"{rel}: folder {path.parent.name!r} is not a container")
        if (
            item.get("id") in model.components
            or item.get("id") in model.containers
            or item.get("id") in model.interfaces
            or item.get("id") in model.context_ids
        ):
            errors.append(f"{rel}: id {item.get('id')!r} is already used by another element")
        item["_file"] = rel
        model.components[str(item.get("id"))] = item


def check_component(item: dict, model: Model, errors: list[str]) -> None:
    where, own = item["_file"], item.get("container")
    if not ELEMENT_ID.match(str(item.get("id"))):
        errors.append(f"{where}: id must be lower-kebab-case")
    for key in ("name", "technology", "responsibility"):
        _text(item, key, where, errors)
    _serves(item, where, model.brief_ids, errors, required=True)
    for ident in item.get("implements", []) or []:
        iface = model.interfaces.get(ident)
        if iface is None or iface.get("provider") != own:
            errors.append(
                f"{where}: implements {ident!r}, which is not an interface its container provides"
            )
    for rel in _ids(item.get("relations", []), f"{where} relations", errors):
        _text(rel, "description", f"{where} relation to {rel.get('to')}", errors)
        if rel.get("kind") not in RELATION_KINDS:
            errors.append(
                f"{where}: relation to {rel.get('to')!r} kind must be one of "
                f"{', '.join(RELATION_KINDS)}"
            )
        _check_relation_target(rel.get("to"), where, own, model, errors)
    _check_flows(item, model, errors)


# ---------------------------------------------------------------- data in and out

FLOW_ENDS = {"inputs": "from", "outputs": "to"}  # list key -> the field naming the other end


def _flows(item: dict, key: str) -> list[dict]:
    flows = item.get(key)
    return [f for f in flows if isinstance(f, dict)] if isinstance(flows, list) else []


def _shape(flow: dict) -> list[tuple]:
    """The data's structure: its field names and types, in a fixed order."""
    data = flow.get("data") if isinstance(flow.get("data"), list) else []
    return sorted((str(d.get("name")), str(d.get("type"))) for d in data if isinstance(d, dict))


def _check_flows(item: dict, model: Model, errors: list[str]) -> None:
    """A component's inputs and outputs: each names its other end and the data it carries."""
    where = item["_file"]
    flows = {key: _ids(item.get(key), f"{where} {key}", errors) for key in FLOW_ENDS}
    if not flows["inputs"] and not flows["outputs"]:
        errors.append(f"{where}: has no inputs and no outputs")
    for key, end in FLOW_ENDS.items():
        pairs = [(str(f.get("name")), str(f.get(end))) for f in flows[key]]  # one data, many ends
        errors += [
            f"{where}: {key[:-1]} {name} {end} {other} is listed twice"
            for name, other in sorted(set(pairs))
            if pairs.count((name, other)) > 1
        ]
        for flow in flows[key]:
            _check_flow(flow, f"{where} {key[:-1]} {flow.get('name')}", end, model, errors)


def _check_flow(flow: dict, label: str, end: str, model: Model, errors: list[str]) -> None:
    _text(flow, "name", label, errors)
    _text(flow, "description", label, errors)
    other = flow.get(end)
    known = model.components.keys() | model.context_ids | model.interfaces.keys()
    if other not in known:
        errors.append(f"{label}: {end} {other!r} is not a component, person or external system")
    data = flow.get("data")
    if not isinstance(data, list) or not data:
        errors.append(f"{label}: data must list at least one field")
        return
    errors += [
        f"{label}: data field {d.get('name') if isinstance(d, dict) else d} needs a text "
        "`name` and `type`"
        for d in data
        if not isinstance(d, dict)
        or not all(isinstance(d.get(k), str) and d[k].strip() for k in ("name", "type"))
    ]


def check_data_flows(model: Model, across: bool, errors: list[str]) -> None:
    """Both ends of each flow between components agree on it and on its data.

    `across` picks the flows between containers (checked once every container is designed)
    instead of the flows inside one container (checked when that container's design closes).
    Until then a flow crossing containers may name the interface it crosses, because designers
    of different containers work in parallel; from global integration it names the component.
    """
    if across:
        _check_flow_ends_are_components(model, errors)
    for comp_id, item in sorted(model.components.items()):
        for flow in _flows(item, "outputs"):
            _check_pair(
                comp_id, item, flow, ("outputs", "inputs", "goes to"), model, across, errors
            )
        for flow in _flows(item, "inputs"):
            _check_pair(
                comp_id, item, flow, ("inputs", "outputs", "comes from"), model, across, errors
            )


def _check_flow_ends_are_components(model: Model, errors: list[str]) -> None:
    errors += [
        f"{item['_file']} {key[:-1]} {flow.get('name')}: {end} {flow.get(end)!r} is an "
        "interface; name the component behind it"
        for item in model.components.values()
        for key, end in FLOW_ENDS.items()
        for flow in _flows(item, key)
        if flow.get(end) in model.interfaces
    ]


def _check_pair(
    comp_id: str, item: dict, flow: dict, sides: tuple, model: Model, across: bool, errors: list
) -> None:
    key, other_key, verb = sides
    other_id = flow.get(FLOW_ENDS[key])
    other = model.components.get(other_id)
    if other is None or (other.get("container") != item.get("container")) != across:
        return
    name = flow.get("name")
    match = [
        f
        for f in _flows(other, other_key)
        if f.get("name") == name and f.get(FLOW_ENDS[other_key]) == comp_id
    ]
    if not match:
        errors.append(
            f"{comp_id} {key[:-1]} {name} {verb} {other_id}, which lists no "
            f"{other_key[:-1]} {name} {FLOW_ENDS[other_key]} {comp_id}"
        )
    elif key == "outputs" and _shape(match[0]) != _shape(flow):
        errors.append(
            f"{comp_id} to {other_id}: {name}: the data sent and the data received differ"
        )


def _check_relation_target(target, where: str, own: str, model: Model, errors: list[str]) -> None:
    """A relation stays inside its container or crosses only through a consumed interface."""
    if target in model.components:
        if model.components[target].get("container") != own:
            errors.append(
                f"{where}: relation to {target!r} crosses containers; it must target the "
                "interface that container provides, not its component"
            )
        return
    iface = model.interfaces.get(target)
    if iface is None:
        errors.append(f"{where}: relation target {target!r} is not a component or interface")
    elif iface.get("provider") == own:
        errors.append(
            f"{where}: relation to its own container's interface {target!r}; "
            "relate to the implementing component instead"
        )
    elif own not in iface.get("consumers", []):
        errors.append(
            f"{where}: uses interface {target!r}, but its container is not a consumer of it"
        )


def check_container_components(cid: str, model: Model, errors: list[str]) -> None:
    """Completeness of one container's component set against its container-level promises."""
    mine = [c for c in model.components.values() if c.get("container") == cid]
    if not mine:
        errors.append(f"container {cid}: has no components")
        return
    implemented = {i for c in mine for i in c.get("implements", []) or []}
    used = {r.get("to") for c in mine for r in c.get("relations", []) or [] if isinstance(r, dict)}
    for iid, iface in model.interfaces.items():
        if iface.get("provider") == cid and iid not in implemented:
            errors.append(f"container {cid}: no component implements its interface {iid}")
        if cid in iface.get("consumers", []) and iid not in used:
            errors.append(f"container {cid}: consumes {iid} but no component relates to it")


def check_model(run: Path, level: str) -> tuple[list[str], Model]:
    errors: list[str] = []
    if level == "brief":
        check_brief(run, errors, intake=True)
        return errors, Model()
    model = check_containers(run, errors)
    if level in ("components", "global"):
        load_components(run, model, errors)
        for item in model.components.values():
            check_component(item, model, errors)
        for cid in model.containers:
            check_container_components(cid, model, errors)
        check_data_flows(model, False, errors)
    if level == "global":
        check_data_flows(model, True, errors)
    return errors, model


# ---------------------------------------------------------------- reviews


def check_review(path: Path, errors: list[str]) -> list[dict]:
    """The findings of one audit or integration report; schema errors appended to `errors`."""
    try:
        doc = load(path)
    except C4Error as exc:
        errors.append(str(exc))
        return []
    findings = _ids(doc.get("findings", []), f"{path.name} findings", errors)
    if doc.get("verdict") not in ("PASS", "FINDINGS") or (doc.get("verdict") == "PASS") != (
        not findings
    ):
        errors.append(
            f"{path.name}: verdict must be PASS with no findings or FINDINGS with findings"
        )
    for f in findings:
        if f.get("severity") not in SEVERITIES:
            errors.append(
                f"{path.name} {f.get('id')}: severity must be one of {', '.join(SEVERITIES)}"
            )
        for key in ("id", "issue", "proposal"):
            _text(f, key, f"{path.name} finding {f.get('id')}", errors)
    return findings


def check_decisions(
    path: Path, reviews: list[Path], run: Path, errors: list[str]
) -> list[tuple[dict, dict]]:
    """(finding, disposition) pairs; errors for any finding without a disposition."""
    by_key = dispositions(path, errors)
    if by_key is None:
        return []
    pairs = []
    for review in reviews:
        rel = review.relative_to(run).as_posix()
        for f in check_review(review, []):
            d = by_key.get((rel, f.get("id")))
            if d is None:
                errors.append(f"{_label(path)}: no disposition for {rel}#{f.get('id')}")
            else:
                pairs.append((f, d))
    return pairs


def dispositions(path: Path, errors: list[str]) -> dict[tuple, dict] | None:
    """A decisions file's dispositions by (review, finding); None when it cannot be read."""
    try:
        doc = load(path)
    except C4Error as exc:
        errors.append(str(exc))
        return None
    by_key = {}
    for d in _ids(doc.get("dispositions", []), f"{path.name} dispositions", errors):
        if d.get("decision") not in DECISIONS:
            errors.append(
                f"{path.name}: decision for {d.get('review')}#{d.get('finding')} must be "
                f"one of {', '.join(DECISIONS)}"
            )
        _text(d, "rationale", f"{path.name} {d.get('review')}#{d.get('finding')}", errors)
        by_key[(d.get("review"), d.get("finding"))] = d
    return by_key


@dataclass
class Stage:
    """One review loop: reviews of each target per round, one decisions file per round."""

    name: str
    review: callable  # (target, round) -> Path
    decisions: callable  # (round) -> Path
    targets: list[str]
    cap: int = REVIEW_CAP
    first: int = 1  # the stage's first round; a container rework pass starts after the last


def stage_gaps(run: Path, stage: Stage) -> list[str]:
    """What the stage still needs; empty when it is complete."""
    if not stage.targets:
        return [f"{stage.name}: nothing to review"]
    span = range(stage.first, stage.first + stage.cap)
    rounds = [r for r in span if any(stage.review(t, r).is_file() for t in stage.targets)]
    current = rounds[-1] if rounds else stage.first
    missing = [t for t in stage.targets if not stage.review(t, current).is_file()]
    if missing:
        return [f"{stage.name}: round {current} review missing for {', '.join(missing)}"]
    errors: list[str] = []
    reviews = [stage.review(t, current) for t in stage.targets]
    findings = [f for r in reviews for f in check_review(r, errors)]
    if errors:
        return [f"{stage.name}: {e}" for e in errors]
    if not findings:
        return []
    pairs = check_decisions(stage.decisions(current), reviews, run, errors)
    if errors:
        return [f"{stage.name}: {e}" for e in errors]
    serious = any(
        f.get("severity") != "minor" and d.get("decision") != "REJECTED" for f, d in pairs
    )
    if serious and current < span[-1]:
        return [
            f"{stage.name}: round {current} changed critical or major findings; "
            f"round {current + 1} review needed for {', '.join(stage.targets)}"
        ]
    return []


def container_stage(run: Path, model: Model) -> Stage:
    return Stage(
        "container review",
        lambda t, r: run / "audits" / "containers" / f"{t}.r{r}.json",
        lambda r: run / "decisions" / f"containers.r{r}.json",
        sorted(model.containers),
    )


def component_stage(run: Path, cid: str, model: Model) -> list[Stage]:
    """One single-round stage per component of container `cid`."""
    return [
        Stage(
            f"component {comp} review",
            lambda t, r: run / "audits" / "components" / f"{t}.r{r}.json",
            lambda r, comp=comp: run / "decisions" / "components" / f"{comp}.r{r}.json",
            [comp],
            cap=1,
        )
        for comp, item in sorted(model.components.items())
        if item.get("container") == cid
    ]


def integration_stage(run: Path, cid: str) -> Stage:
    return Stage(
        f"{cid} integration",
        lambda t, r: run / "integration" / f"{t}.r{r}.json",
        lambda r: run / "decisions" / "integration" / f"{cid}.r{r}.json",
        [cid],
    )


def global_stage(run: Path) -> Stage:
    return Stage(
        "global integration",
        lambda t, r: run / "integration" / f"global.r{r}.json",
        lambda r: run / "decisions" / f"global.r{r}.json",
        ["global"],
    )


def unclosed_components(run: Path, cid: str, model: Model) -> list[str]:
    """Components of `cid` whose single audit is missing or whose findings lack dispositions."""
    return [s.targets[0] for s in component_stage(run, cid, model) if stage_gaps(run, s)]


# ---------------------------------------------------------------- escalations

ESCALATION_SOURCES = {"COMPONENTS": "components", "CONTAINER_INTEGRATION": "integration"}


def escalation_file(run: Path, phase: str) -> Path:
    return run / "decisions" / f"escalations.{phase.lower()}.json"


def escalated(run: Path, phase: str) -> list[tuple[str, str]]:
    """(decisions file, finding) pairs a designer escalated to the architect in `phase`."""
    folder = run / "decisions" / ESCALATION_SOURCES.get(phase, "")
    pairs = []
    for path in sorted(folder.glob("*.json")) if phase in ESCALATION_SOURCES else []:
        try:
            doc = load(path)
        except C4Error:
            continue
        rel = path.relative_to(run).as_posix()
        pairs += [
            (rel, str(d.get("finding")))
            for d in doc.get("dispositions", [])
            if isinstance(d, dict) and d.get("escalate") == "architect"
        ]
    return pairs


def escalation_gaps(run: Path, phase: str) -> list[str]:
    """Escalations of `phase` the architect has not yet decided; empty when all are decided."""
    pending = escalated(run, phase)
    if not pending:
        return []
    path = escalation_file(run, phase)
    errors: list[str] = []
    try:
        doc = load(path)
    except C4Error:
        return [f"{len(pending)} escalation(s) wait for the architect (task resolve-escalations)"]
    decided = {}
    for d in _ids(doc.get("dispositions", []), f"{path.name} dispositions", errors):
        if d.get("decision") not in DECISIONS:
            errors.append(
                f"{path.name}: decision for {d.get('decisions')}#{d.get('finding')} "
                f"must be one of {', '.join(DECISIONS)}"
            )
        _text(d, "rationale", f"{path.name} {d.get('decisions')}#{d.get('finding')}", errors)
        decided[(d.get("decisions"), str(d.get("finding")))] = d
    errors += [
        f"{path.name}: no decision on escalation {rel}#{fid}"
        for rel, fid in pending
        if (rel, fid) not in decided
    ]
    return errors


# ---------------------------------------------------------------- brief coverage


def _served(item: dict) -> list:
    serves = item.get("serves")
    return serves if isinstance(serves, list) else []


def uncarried(model: Model) -> list[tuple[str, str]]:
    """(container, brief id) pairs a container serves and no component of it carries.

    Container id order, then `serves` order; reads `serves` only, never coverage exceptions.
    Called only by the integration gates and the container integrator's stop check, never by
    check_model: JAAO calls check_model on reduced designs (c4_brief_coverage_spec)."""
    carried: dict[str, list] = {}
    for comp in model.components.values():
        carried.setdefault(comp.get("container"), []).extend(_served(comp))
    return [
        (cid, ident)
        for cid in sorted(model.containers)
        for ident in _served(model.containers[cid])
        if ident not in carried.get(cid, [])
    ]


def _coverage_route(run: Path, phase: str, cid: str) -> str:
    """The task that repairs an uncarried id of `cid` now: its open review loop, else the
    architect; in GLOBAL_INTEGRATION `fix-global` at the last reviewed round (spec Decision (i))."""
    if phase == "GLOBAL_INTEGRATION":
        stage = global_stage(run)
        reviewed = [r for r in range(1, REVIEW_CAP + 1) if stage.review("global", r).is_file()]
        return f"fix-global, round {max(reviewed, default=1)}"
    if stage_gaps(run, integration_stage(run, cid)):
        return "integrate-container / fix-container-integration"
    return "resolve-escalations"


def coverage_gaps(run: Path, phase: str, model: Model) -> list[str]:
    """One gate line per uncarried id, naming the task that repairs it now in `phase`."""
    return [
        f"container {cid}: serves {ident} but no component of it carries it "
        f"(task {_coverage_route(run, phase, cid)})"
        for cid, ident in uncarried(model)
    ]


# ---------------------------------------------------------------- gates


def gate(run: Path, phase: str) -> list[str]:
    """Why `phase` cannot be left yet; empty when its exit gate holds."""
    if phase == "INTAKE":
        errors, _ = check_model(run, "brief")
        approval = load(run / "approval.json") if (run / "approval.json").is_file() else {}
        if approval.get("brief_sha256") != digest(run / "brief.json"):
            errors.append("the human has not approved the current brief (reply `approve brief`)")
        return errors
    if phase == "CONTAINERS":
        errors, model = check_model(run, "containers")
        return errors or _sibling("c4_challenge").containers_gaps(run, model)
    if phase == "CHALLENGE":
        return _sibling("c4_challenge").challenge_gaps(run)
    errors, model = check_model(run, "components")
    if errors:
        return errors
    if phase == "COMPONENTS":
        return [
            f"container {cid}: component {comp} has no closed audit"
            for cid in sorted(model.containers)
            for comp in unclosed_components(run, cid, model)
        ] or escalation_gaps(run, phase)
    if phase == "CONTAINER_INTEGRATION":
        stages = [
            g
            for cid in sorted(model.containers)
            for g in stage_gaps(run, integration_stage(run, cid))
        ]
        return (stages or escalation_gaps(run, phase)) + coverage_gaps(run, phase, model)
    if phase == "GLOBAL_INTEGRATION":
        errors, _ = check_model(run, "global")
        return errors or stage_gaps(run, global_stage(run)) + coverage_gaps(run, phase, model)
    return [f"phase {phase} has no exit"]


def advance(run: Path) -> tuple[bool, str]:
    data = state(run)
    phase = data["phase"]
    if phase in ("DONE", "BLOCKED"):
        return False, f"phase {phase} is final"
    gaps = gate(run, phase)
    if gaps:
        return False, "\n".join(gaps)
    data["phase"] = next_phase(run, phase)
    if phase == "INTAKE":
        data["brief_sha256"] = digest(run / "brief.json")
    if (phase, data["phase"]) == ("CHALLENGE", "CONTAINERS"):
        data["container_pass"] = data.get("container_pass", 1) + 1
        data["challenged_model"] = _sibling("c4_challenge").model_digest(run)
    outputs = write_outputs(run) if data["phase"] == "DONE" else []
    _write_state(run, data)
    return True, "\n".join([f"{phase} -> {data['phase']}", *(p.as_posix() for p in outputs)])


def next_phase(run: Path, phase: str) -> str:
    """The phase after `phase`; the container challenge may loop back to CONTAINERS."""
    if phase in ("CONTAINERS", "CHALLENGE"):
        return _sibling("c4_challenge").next_phase(run, phase)
    return PHASES[PHASES.index(phase) + 1]


def _sibling(name: str):
    """A module of this script folder; deferred, because each one imports this module."""
    if str(Path(__file__).resolve().parent) not in sys.path:  # -I drops the script folder
        sys.path.insert(0, str(Path(__file__).resolve().parent))
    return __import__(name)


def write_outputs(run: Path) -> list[Path]:
    """The finished run's views (architecture.md, architecture.html) and its model file."""
    markdown = run / "architecture.md"
    markdown.write_text(render(run), encoding="utf-8")
    return [markdown, _sibling("c4_diagram").write(run), write_model_file(run)]


def write_model_file(run: Path) -> Path:
    """architecture-model.json: the design files merged as written, components by container."""
    components: dict[str, dict] = {}
    for path in sorted((run / "model" / "components").glob("*/*.json")):
        components.setdefault(path.parent.name, {})[path.stem] = load(path)
    merged = {
        "context": load(run / "model" / "context.json"),
        "containers": load(run / "model" / "containers.json"),
        "components": components,
    }
    target = run / "architecture-model.json"
    target.write_text(json.dumps(merged, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return target


# ---------------------------------------------------------------- render


def _findings_table(run: Path) -> list[str]:
    lines = ["| Review | Finding | Severity | Decision | Rationale |", "|---|---|---|---|---|"]
    for path in sorted(run.glob("decisions/**/*.json")):
        try:
            doc = load(path)
        except C4Error:
            continue
        for d in doc.get("dispositions", []):
            review = run / str(d.get("review", ""))
            sev = next(
                (
                    f.get("severity")
                    for f in check_review(review, [])
                    if f.get("id") == d.get("finding")
                ),
                "?",
            )
            lines.append(
                f"| {d.get('review')} | {d.get('finding')} | {sev} | {d.get('decision')} | "
                f"{str(d.get('rationale', '')).replace('|', '/')} |"
            )
    return lines


def _container_diagram(context: dict, model: Model) -> list[str]:
    out = ["```mermaid", "flowchart LR"]
    for item in context.get("actors", []) + context.get("external_systems", []):
        out.append(f'  {item["id"]}(["{item.get("name", item["id"])}"])')
    for cid, c in model.containers.items():
        tech = c["technology"]
        tech = tech if len(tech) <= DIAGRAM_LABEL else tech[: DIAGRAM_LABEL - 1].rstrip() + "…"
        out.append(f'  {cid}["{c["name"]}<br/>{tech}"]')
    for iid, i in model.interfaces.items():
        out += [
            f'  {consumer} -->|"{iid} ({i["kind"]})"| {i["provider"]}'
            for consumer in i.get("consumers", [])
        ]
    return out + ["```", ""]


def _component_lines(comp: dict, model: Model) -> list[str]:
    out = [f'  {comp["id"]}["{comp.get("name", comp["id"])}"]']
    out += [f'  {iid}{{{{"{iid}"}}}} --> {comp["id"]}' for iid in comp.get("implements", []) or []]
    for rel in comp.get("relations", []) or []:
        target = rel.get("to")
        if target in model.interfaces:
            out.append(f'  {target}{{{{"{target}"}}}}')
        out.append(f"  {comp['id']} -->|{rel.get('kind')}| {target}")
    return out


def _container_section(cid: str, model: Model) -> list[str]:
    c = model.containers[cid]
    mine = [x for x in model.components.values() if x.get("container") == cid]
    out = [
        f"### {c['name']} (`{cid}`)",
        "",
        c["responsibility"],
        "",
        f"Technology: {c['technology']}. Serves: {', '.join(c.get('serves', []))}.",
        "",
        "```mermaid",
        "flowchart LR",
    ]
    out += [line for comp in mine for line in _component_lines(comp, model)]
    out += ["```", ""]
    out += [
        f"- **{comp.get('name')}** (`{comp['id']}`): {comp.get('responsibility')}" for comp in mine
    ]
    return out + [""]


def _coverage_table(brief: dict, exceptions: list, model: Model) -> list[str]:
    """One row per brief id: the containers and components serving it, or its exception."""
    reasons = {e.get("id"): str(e.get("reason", "")) for e in exceptions if isinstance(e, dict)}
    comps = model.components.values()
    ordered = [c for k in model.containers for c in comps if c.get("container") == k]
    lines = [
        "| Brief id | Kind | Containers | Components | Coverage exception |",
        "|---|---|---|---|---|",
    ]
    for section in BRIEF_PREFIX:
        for entry in brief.get(section, []):
            ident = entry["id"]
            kind = section[:-1] + (f" ({entry['kind']})" if entry.get("kind") else "")
            containers = [k for k, c in model.containers.items() if ident in _served(c)]
            components = [f"{c['container']}/{c['id']}" for c in ordered if ident in _served(c)]
            reason = reasons.get(ident, "").replace("|", "/")
            lines.append(
                f"| {ident} | {kind} | {', '.join(containers) or '-'} | "
                f"{', '.join(components) or '-'} | {reason} |"
            )
    return lines


def render(run: Path) -> str:
    errors, model = check_model(run, "components")
    brief = load(run / "brief.json")
    out = [f"# {brief['system']['name']} — C4 architecture", "", brief["system"]["description"], ""]
    if errors:
        out += ["> Model check errors:", *[f"> - {e}" for e in errors], ""]
    out += ["## Brief", ""]
    out += [
        f"- **{e['id']}** ({section[:-1]}): {e['text']}"
        for section in BRIEF_PREFIX
        for e in brief.get(section, [])
    ]
    exceptions = load(run / "model" / "containers.json").get("coverage_exceptions", [])
    out += ["", "## Brief coverage", "", *_coverage_table(brief, exceptions, model)]
    out += [
        "",
        "## Containers",
        "",
        *_container_diagram(load(run / "model" / "context.json"), model),
    ]
    out += [line for cid in model.containers for line in _container_section(cid, model)]
    out += ["## Review decisions", "", *_findings_table(run), ""]
    return "\n".join(out)


# ---------------------------------------------------------------- CLI


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="c4_model.py")
    parser.add_argument("--run", help="run folder (the C4_RUN line); default: the active run")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init").add_argument("run_id")
    sub.add_parser("status")
    sub.add_parser("validate").add_argument(
        "--level", choices=("brief", "containers", "components", "global"), default="components"
    )
    sub.add_parser("advance")
    sub.add_parser("block").add_argument("reason")
    sub.add_parser("render")
    args = parser.parse_args(argv)
    project = project_dir()
    if args.cmd == "init":
        return init_run(project, args.run_id)
    run = Path(args.run) if args.run else active_run(project)
    if run is None or not (run / "state.json").is_file():
        print("no C4 design run: pass --run <run folder> or start from the project folder")
        return 2
    try:
        return run_command(run, args)
    except C4Error as exc:
        print(str(exc))
        return 1


def init_run(project: Path, run_id: str) -> int:
    if not RUN_ID.match(run_id) or (project / ROOT / run_id).exists():
        print(f"run id {run_id!r} is invalid or already used")
        return 2
    run = project / ROOT / run_id
    for sub_dir in (
        "model/components",
        "audits/containers",
        "audits/components",
        "integration",
        "decisions/components",
        "decisions/integration",
        "challenge",
    ):
        (run / sub_dir).mkdir(parents=True)
    _write_state(run, {"run_id": run_id, "phase": "INTAKE"})
    (project / ROOT / "current").write_text(run_id + "\n", encoding="utf-8")
    print(f"run folder: {run.as_posix()}")
    return 0


def print_status(run: Path) -> int:
    data = state(run)
    phase = data["phase"]
    print(f"run {run.name}: phase {phase}, container pass {data.get('container_pass', 1)}")
    if phase in ("DONE", "BLOCKED"):
        print(f"- the run is {phase.lower()}; nothing to advance")
        return 0
    gaps = gate(run, phase)
    print("\n".join(f"- {g}" for g in gaps) or "- exit gate holds; run `advance`")
    return 0


def run_command(run: Path, args: argparse.Namespace) -> int:
    """One subcommand against an existing run; exit code as main documents."""
    if args.cmd == "status":
        return print_status(run)
    if args.cmd == "validate":
        errors, _ = check_model(run, args.level)
        print("\n".join(errors) or "valid")
        return 1 if errors else 0
    if args.cmd == "advance":
        moved, message = advance(run)
        print(message)
        return 0 if moved else 1
    if args.cmd == "block":
        data = state(run)
        data.update(phase="BLOCKED", blocked_in=data["phase"], blocker=args.reason)
        _write_state(run, data)
        print(f"blocked: {args.reason}")
        return 0
    print("\n".join(p.as_posix() for p in write_outputs(run)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
