"""Decide which repository paths are governed production code for the master-coder entry gate.

INTENT: Tell the entry gate whether one checkout-relative path is production code that must be
    edited from inside a master-coder skill.
OWNS: The governed suffixes, the built-in non-production folders and test-file names, and the
    reading of a checkout's own extra non-production roots.
INPUTS: A checkout-relative path; optionally the checkout root, whose
    `.claude/master-coder-non-production.txt` lists extra roots (one per line, `#` comments).
OUTPUTS: A governed-production boolean.
INVARIANTS: Unknown source is governed: a source file is excluded only by a non-production
    folder anywhere in its path, a test-file name, or a root the checkout lists.
EXCLUDES: Hook I/O and the entry decision (`claude_hook`); languages other than Python.
SOURCE_OF_TRUTH: master-coder skill contract, Authority boundary (every production edit enters
    the skill) and its rule that uncatalogued source is never silently ungoverned.
"""

from __future__ import annotations

from pathlib import Path, PurePosixPath

GOVERNED_SOURCE_SUFFIXES = (".py", ".pyi", ".ipynb")
NON_PRODUCTION_DIRS = frozenset(
    {"tests", "test", "docs", ".venv", "venv", "node_modules", ".git", ".claude", ".tox"}
)
ROOTS_FILE = Path(".claude") / "master-coder-non-production.txt"


def normalize_path(path: str) -> str:
    """Return a checkout-relative posix path without a leading ./."""
    cleaned = path.replace("\\", "/").strip()
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    return cleaned.lstrip("/")


def is_test_file(name: str) -> bool:
    """Return whether a file name is a pytest test module or fixture file."""
    return name == "conftest.py" or name.startswith("test_") or name.endswith("_test.py")


def configured_roots(checkout: Path) -> frozenset[str]:
    """Return the extra non-production roots a checkout lists, normalized; none when absent."""
    listing = checkout / ROOTS_FILE
    if not listing.is_file():
        return frozenset()
    lines = listing.read_text(encoding="utf-8").splitlines()
    return frozenset(
        normalize_path(line).rstrip("/") for line in lines if line.strip() and not line.startswith("#")
    )


def under_root(posix: PurePosixPath, roots: frozenset[str]) -> bool:
    """Return whether a path lies inside one of the given checkout-relative roots."""
    return any(PurePosixPath(root) in posix.parents for root in roots if root)


def is_governed_production_path(path: str, extra_roots: frozenset[str] = frozenset()) -> bool:
    """Return whether a checkout-relative path is production code that enters master-coder."""
    posix = PurePosixPath(normalize_path(path))
    if posix.suffix not in GOVERNED_SOURCE_SUFFIXES:
        return False
    if NON_PRODUCTION_DIRS.intersection(posix.parts[:-1]) or is_test_file(posix.name):
        return False
    return not under_root(posix, extra_roots)
