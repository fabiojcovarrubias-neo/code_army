"""Structural checks of the standalone master-coder-ICAA Skill and its icaa-auditor agent.

INTENT: Keep the Architect-approved master-coder-ICAA clone (2026-10-20) installable and carrying the review parameters the
    Architect decided.
OWNS: Checks of `skills/master-coder-ICAA/**` and `agents/icaa-auditor.md`.
INPUTS: The Skill, reference and agent files; the Code Commander files named by explicit globs.
OUTPUTS: Pass/fail per check.
EXCLUDES: The ICAA review flow itself (segment scopes, audit order, fix absorption). It cannot
    be observed statically; only a paired pilot run against master-coder can test it.
SOURCE_OF_TRUTH: `MASTER_CODER_SKILL_CONTRACT_v1.8.md` §10.1 (inspection-only reviewers),
    §47 (retention record fields); the Architect's 2026-10-20 decisions: 100/500-line run
    sizing, at most 4 coding checkpoints, at most 3 audit rounds below 100 lines (raised to 10
    by the Architect on 2026-12-13), 500-line file limit; ADR-CC-ICAA-ONLY-IMPLEMENTATION
    (2026-11-20), which replaces "never used by Code Commander" with "the only coding Skill of a
    Code Commander run".
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
SKILL_DIR = REPO_ROOT / "skills" / "master-coder-ICAA"
SKILL = SKILL_DIR / "SKILL.md"
REFERENCES = SKILL_DIR / "references"
REVIEW_REFERENCE = REFERENCES / "icaa-review.md"
AUDITOR = REPO_ROOT / "agents" / "icaa-auditor.md"

CODE_COMMANDER_GLOBS = (
    "agents/cc-*.md",
    "skills/code-commander/SKILL.md",
    "hooks/tools/code_commander/**/*.py",
    "skills/code-commander/references/CODE_COMMANDER_CONTRACT_V3.2.md",
)
RETENTION_FIELDS = (
    "mechanism:",
    "failure mode protected:",
    "expected benefit:",
    "measured benefit:",
    "cost / latency:",
    "false-positive or nuisance rate:",
    "removal threshold:",
    "decision date:",
)
DECIDED_PARAMETERS = {
    "SMALL_RUN_MAX_LINES": "100",
    "RUN_MAX_LINES": "500",
    "FILE_MAX_LINES": "500",
    "MAX_CODING_CHECKPOINTS": "4",
    "SMALL_RUN_MAX_AUDIT_ROUNDS": "10",
}


def _frontmatter(path: Path) -> str:
    return path.read_text(encoding="utf-8").split("---", 2)[1]


def _expand(globs: tuple[str, ...]) -> list[Path]:
    return sorted({path for pattern in globs for path in REPO_ROOT.glob(pattern) if path.is_file()})


def _files_mentioning(paths: list[Path], pattern: str) -> list[Path]:
    """Return the files whose text matches pattern, case-insensitively."""
    needle = re.compile(pattern, re.IGNORECASE)
    return [
        path for path in paths if needle.search(path.read_text(encoding="utf-8", errors="ignore"))
    ]


def _referenced_names(text: str) -> set[str]:
    return set(re.findall(r"references/([A-Za-z0-9_.-]+\.md)", text))


def _parameter_table(text: str) -> dict[str, str]:
    return dict(re.findall(r"^\|\s*`([A-Z_]+)`\s*\|\s*(\d+)\s*\|", text, re.MULTILINE))


def test_skill_name_matches_its_directory() -> None:
    assert re.search(r"^name:\s*master-coder-ICAA\s*$", _frontmatter(SKILL), re.MULTILINE)


def test_description_names_both_routes_into_the_skill() -> None:
    description = " ".join(_frontmatter(SKILL).split("description:", 1)[1].split())
    assert "Use only when the user names master-coder-ICAA" in description
    assert "or through cc-implementer, which enters it for every Code Commander unit" in description


def test_every_named_reference_exists() -> None:
    texts = [SKILL.read_text(encoding="utf-8")]
    texts += [path.read_text(encoding="utf-8") for path in REFERENCES.glob("*.md")]
    for name in set().union(*(_referenced_names(text) for text in texts)):
        assert (REFERENCES / name).is_file(), name


def test_no_reference_is_orphaned() -> None:
    named = _referenced_names(SKILL.read_text(encoding="utf-8"))
    for path in REFERENCES.glob("*.md"):
        assert path.name in named, path.name


def test_review_reference_carries_the_decided_parameters() -> None:
    assert _parameter_table(REVIEW_REFERENCE.read_text(encoding="utf-8")) == DECIDED_PARAMETERS


def test_auditor_is_inspection_only() -> None:
    frontmatter = _frontmatter(AUDITOR)
    assert re.search(r"^name:\s*icaa-auditor\s*$", frontmatter, re.MULTILINE)
    tools_line = next(line for line in frontmatter.splitlines() if line.startswith("tools:"))
    assert {tool.strip() for tool in tools_line.split(":", 1)[1].split(",")} == {
        "Read",
        "Grep",
        "Glob",
    }


def test_auditor_carries_a_complete_retention_record() -> None:
    text = AUDITOR.read_text(encoding="utf-8")
    for field in RETENTION_FIELDS:
        assert re.search(rf"^{re.escape(field)}\s*\S", text, re.MULTILINE), field


def test_code_commander_routes_production_code_only_through_icaa() -> None:
    code_commander_files = _expand(CODE_COMMANDER_GLOBS)
    assert len(code_commander_files) >= 5
    implementer = REPO_ROOT / "agents" / "cc-implementer.md"
    assert implementer in _files_mentioning(code_commander_files, r"master-coder-ICAA")
    # The retired opt-in (2026-11-10): ICAA only when a handoff carried a SKILL line.
    assert _files_mentioning(code_commander_files, r"SKILL: master-coder-ICAA") == []


def test_mention_detector_finds_a_planted_name(tmp_path: Path) -> None:
    planted = tmp_path / "cc-implementer.md"
    planted.write_text("Enter master-coder-ICAA through the Skill tool.\n", encoding="utf-8")
    clean = tmp_path / "other.md"
    clean.write_text("Enter master-coder through the Skill tool.\n", encoding="utf-8")
    assert _files_mentioning([planted, clean], r"icaa") == [planted]


def test_reference_detector_finds_a_missing_reference() -> None:
    assert _referenced_names("Load `references/absent.md`.") == {"absent.md"}
    assert not (REFERENCES / "absent.md").exists()


@pytest.mark.parametrize(
    ("table", "expected"),
    [
        ("| `RUN_MAX_LINES` | 500 |\n", {"RUN_MAX_LINES": "500"}),
        ("| `RUN_MAX_LINES` | 600 |\n", {"RUN_MAX_LINES": "600"}),
    ],
)
def test_parameter_parser_reads_changed_values(table: str, expected: dict[str, str]) -> None:
    assert _parameter_table(table) == expected


def test_tests_first_scope_is_confirmed_and_cites_the_gate_stub_rule() -> None:
    """A deploy-testing-forces author's ICAA review is tests-first (ruled 2026-12-13): confirmed from the run folder, stub-only by the gate's own rule, and never a fallback
    to the checkpoint review. Wording guard, plus the cited rule's existence."""
    import ast

    text = " ".join(REVIEW_REFERENCE.read_text(encoding="utf-8").split())
    scope = text.split("**Tests-first scope.**", 1)[1].split("## 3.", 1)[0]
    for phrase in ("`LT_RUN`", "`TREE`", "state.json", "_is_stub_body", "_is_stub_class",
                   "tests-first scope denied", "no implementation satisfying the spec",
                   "is never a finding here", "seam `path` of the accepted evaluation",
                   "never stub-checked"):
        assert phrase in scope, phrase
    sizing = text.split("## 1.", 1)[1].split("## 2.", 1)[0]
    assert "never falls back to the checkpoint review" in sizing and "still count" in sizing
    gate = REPO_ROOT / "skills/testing-forces/scripts/tf_code_checks.py"
    defined = {node.name for node in ast.walk(ast.parse(gate.read_text(encoding="utf-8")))
               if isinstance(node, ast.FunctionDef)}
    assert {"_is_stub_body", "_is_stub_class"} <= defined
