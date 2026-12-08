"""The container challenge: a devil's advocate on the size of the container design.

INTENT: Give the CHALLENGE phase and the container rework it can trigger one deterministic
    authority, so the loop between CONTAINERS and CHALLENGE ends after at most CHALLENGE_CAP
    challenges whatever any agent decides.
OWNS: The challenge file layout and schemas (proposals, their audit, the architect's decisions
    on them), the container pass and its audit rounds, the CHALLENGE gate, the rework part of a
    reopened CONTAINERS gate, and the phase that follows CONTAINERS and CHALLENGE.
INPUTS: The run folder; `state.json`'s `container_pass` (absent means pass 1) and
    `challenged_model`, the digest of the design the last challenge saw.
OUTPUTS: Gap lists (empty when a gate holds) and the next phase's name.
INVARIANTS: Challenge round k follows container pass k, and pass k+1 exists only when round k
    has a CONFIRMED critical or major finding. A pass after the first is re-audited and
    re-challenged only when its context or containers differ from those challenged; the files
    decide, not the architect's dispositions. No challenge round
    exceeds CHALLENGE_CAP, so a run makes at most CHALLENGE_CAP + 1 container passes.
EXCLUDES: Judging whether a slimming is sound (the evaluator, auditor and architect do that);
    web research; writing `state.json` (c4_model.advance does).
SOURCE_OF_TRUTH: the owner's 2026-12-07 decisions on the container challenge (after the
    CONTAINERS gate, an evaluator-auditor pair, at most two loops, confirmed critical or major
    findings reopen CONTAINERS); references/schema.md "Container challenge".
"""

from __future__ import annotations

import dataclasses
from pathlib import Path

import c4_model as m

CHALLENGE_CAP = 2  # challenge rounds per run
VERDICTS = ("CONFIRMED", "REFUTED")
SERIOUS = frozenset({"critical", "major"})
ADOPTED = frozenset({"ACCEPTED", "PARTIAL"})


def container_pass(run: Path) -> int:
    return int(m.state(run).get("container_pass", 1))


def pass_rounds(pass_: int) -> tuple[int, int]:
    """The container audit rounds of one pass: rounds 1-2, then 3-4, then 5-6."""
    return 2 * pass_ - 1, 2 * pass_


def proposals_file(run: Path, rnd: int) -> Path:
    return run / "challenge" / f"containers.c{rnd}.json"


def audit_file(run: Path, rnd: int) -> Path:
    return run / "challenge" / f"containers.c{rnd}.audit.json"


def decisions_file(run: Path, rnd: int) -> Path:
    return run / "decisions" / f"challenge.c{rnd}.json"


def check_proposals(path: Path, errors: list[str]) -> list[dict]:
    """The evaluator's findings: review findings that each cite at least one source."""
    findings = m.check_review(path, errors)
    for finding in findings:
        m._text(finding, "keeps", f"{path.name} finding {finding.get('id')}", errors)
        sources = finding.get("sources")
        if not isinstance(sources, list) or not sources:
            errors.append(f"{path.name} {finding.get('id')}: `sources` must list what it rests on")
            continue
        for source in m._ids(sources, f"{path.name} {finding.get('id')} sources", errors):
            m._text(source, "url", f"{path.name} {finding.get('id')} source", errors)
    return findings


def check_audit(path: Path, findings: list[dict], errors: list[str]) -> dict[str, dict]:
    """The auditor's verdict on each finding, by finding id; a gap for each one missing."""
    try:
        doc = m.load(path)
    except m.C4Error as exc:
        errors.append(str(exc))
        return {}
    verdicts = {}
    for entry in m._ids(doc.get("verdicts", []), f"{path.name} verdicts", errors):
        where = f"{path.name} {entry.get('finding')}"
        if entry.get("verdict") not in VERDICTS:
            errors.append(f"{where}: verdict must be CONFIRMED or REFUTED")
        if entry.get("severity") not in m.SEVERITIES:
            errors.append(f"{where}: severity must be one of {', '.join(m.SEVERITIES)}")
        m._text(entry, "reason", where, errors)
        verdicts[str(entry.get("finding"))] = entry
    errors += [
        f"{path.name}: no verdict on {f.get('id')}" for f in findings if f.get("id") not in verdicts
    ]
    return verdicts


def challenge_gaps(run: Path) -> list[str]:
    """What the current challenge round still needs; empty when the CHALLENGE gate holds."""
    rnd, errors = container_pass(run), []
    findings = check_proposals(proposals_file(run, rnd), errors)
    if findings and not errors:
        check_audit(audit_file(run, rnd), findings, errors)
    return [f"container challenge: {e}" for e in errors]


def serious_findings(run: Path, rnd: int) -> list[dict]:
    """Round `rnd`'s findings the auditor CONFIRMED as critical or major."""
    errors: list[str] = []
    findings = check_proposals(proposals_file(run, rnd), errors)
    verdicts = check_audit(audit_file(run, rnd), findings, errors) if findings else {}
    return [
        f
        for f in findings
        if verdicts.get(f.get("id"), {}).get("verdict") == "CONFIRMED"
        and verdicts[f["id"]].get("severity") in SERIOUS
    ]


def model_digest(run: Path) -> str:
    """The container design as challenged: the digests of its context and containers files."""
    return "+".join(m.digest(run / "model" / name) for name in ("context.json", "containers.json"))


def rework_gaps(run: Path, pass_: int) -> list[str]:
    """The serious findings that reopened pass `pass_` (> 1) without a disposition, and an
    adopted one whose change never reached the design files."""
    rnd, errors = pass_ - 1, []
    path = decisions_file(run, rnd)
    decided = m.dispositions(path, errors)
    if decided is None:
        return [f"container rework: {e}" for e in errors]
    review = proposals_file(run, rnd).relative_to(run).as_posix()
    errors += [
        f"{path.name}: no disposition for {review}#{f.get('id')}"
        for f in serious_findings(run, rnd)
        if (review, f.get("id")) not in decided
    ]
    adopted = [d for d in decided.values() if d.get("decision") in ADOPTED]
    if adopted and not reworked(run, pass_):
        errors.append(f"{path.name} adopts findings, but the container design is unchanged")
    return [f"container rework: {e}" for e in errors]


def reworked(run: Path, pass_: int) -> bool:
    """Whether pass `pass_` holds a design not yet challenged: always so in the first pass."""
    return pass_ == 1 or model_digest(run) != m.state(run).get("challenged_model")


def containers_gaps(run: Path, model: m.Model) -> list[str]:
    """The CONTAINERS gate past the model check: the rework's decisions, then, if the design
    changed, the container review of this pass."""
    pass_ = container_pass(run)
    gaps = rework_gaps(run, pass_) if pass_ > 1 else []
    if gaps or not reworked(run, pass_):
        return gaps
    stage = m.container_stage(run, model)
    return m.stage_gaps(run, dataclasses.replace(stage, first=pass_rounds(pass_)[0]))


def next_phase(run: Path, phase: str) -> str:
    """The phase after CONTAINERS or CHALLENGE."""
    return after_containers(run) if phase == "CONTAINERS" else after_challenge(run)


def after_containers(run: Path) -> str:
    """A changed design is challenged, up to CHALLENGE_CAP rounds; otherwise COMPONENTS."""
    pass_ = container_pass(run)
    return "CHALLENGE" if pass_ <= CHALLENGE_CAP and reworked(run, pass_) else "COMPONENTS"


def after_challenge(run: Path) -> str:
    """A confirmed critical or major finding reopens CONTAINERS; otherwise COMPONENTS."""
    return "CONTAINERS" if serious_findings(run, container_pass(run)) else "COMPONENTS"
