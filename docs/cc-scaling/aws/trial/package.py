"""Builds the trial's package from an explicit list of files, and prints that list and the checksum.

INTENT: Send the VM exactly what one small recorded run (return-rules-2) and the two skills need, and nothing else.
OWNS: FILES, the project's files by name, and SKILLS, the skills' script folders by name; the package's layout.
INPUTS: The project with the recorded run's contract; the skills at COMMIT, read from git; the folder of this script.
OUTPUTS: `trial.tar.gz`, `contents.txt` (checksum, size and path of every file), the package's checksum on screen.
INVARIANTS: A project file is packed only when it is named here; of a skill, only the `.py` files COMMIT
    holds in the named folders. A name that looks like a secret stops the build, as does a file that is no plain file.
    Text goes out with LF line ends. The same inputs give the same bytes.
SOURCE_OF_TRUTH: the coordinator's order of 26 December (an explicit list, checked by the auditor).
"""

from __future__ import annotations

import gzip
import hashlib
import io
import re
import subprocess
import sys
import tarfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT = Path("<WORK>/cc-slicing-core-returns")
WORKTREE = Path("<WORK>/cc-scaling-vm")
COMMIT = "28a27368"  # local main with the audited one-worker rule for shared resources
CONTRACT = ".lean_tests/cc-slicing-returns-5/test_contract.json"
TESTS = "tests/unit/cc_slice_returns"
FILES = [
    "features/006-cc-slicing/specs/slice_returns.md",
    "pytest.ini",
    "tests/__init__.py",
    "tests/conftest.py",
    f"{TESTS}/conftest.py",
    f"{TESTS}/generated_situations.py",
    f"{TESTS}/settle_case_notation.py",
    f"{TESTS}/settled_facts.py",
    f"{TESTS}/test_settled_return_facts.py",
    f"{TESTS}/test_settled_return_invariants.py",
    f"{TESTS}/test_settled_return_merges.py",
    f"{TESTS}/test_settled_return_moves.py",
    f"{TESTS}/test_settled_return_open_slice.py",
    f"{TESTS}/test_settled_return_refusals.py",
    "tools/code_commander/__init__.py",
    "tools/code_commander/slice_plan.py",
    "tools/code_commander/slice_returns.py",
    "tools/code_commander/slice_types.py",
]
OWN = ("work.py", "versions.txt", "no-child-processes.txt")  # of this folder
SKILLS = [".claude/skills/execute-testing-forces/scripts", ".claude/skills/testing-forces/scripts"]
SECRET = re.compile(r"\.env|secret|credential|password|token|\.pem$|\.key$|id_rsa", re.IGNORECASE)


def git(*arguments: str) -> bytes:
    return subprocess.run(["git", "-C", str(WORKTREE), *arguments], capture_output=True, check=True).stdout


def skill_names() -> list[str]:
    names = git("ls-tree", "-r", "--name-only", COMMIT, *SKILLS).decode("utf-8").splitlines()
    return [name for name in names if name.endswith(".py")]


def skill_files(names: list[str]) -> dict[str, bytes]:
    """The skills' scripts as COMMIT holds them, whatever the worktree holds now."""
    return {name.removeprefix(".claude/"): git("show", f"{COMMIT}:{name}") for name in names}


def disk_files() -> dict[str, Path]:
    packed = {name: HERE / name for name in OWN} | {"project/contract.json": PROJECT / CONTRACT}
    return packed | {f"project/{name}": PROJECT / name for name in FILES}


def refuse(reason: str, names: list[str]) -> None:
    if names:
        sys.exit(f"not packed, nothing written; {reason}: {', '.join(names)}")


def pack(contents: dict[str, bytes]) -> bytes:
    tar_bytes = io.BytesIO()
    with tarfile.open(fileobj=tar_bytes, mode="w") as tar:
        for name, data in sorted(contents.items()):
            entry = tarfile.TarInfo(name)
            entry.size, entry.mode = len(data), 0o644
            tar.addfile(entry, io.BytesIO(data))
    return gzip.compress(tar_bytes.getvalue(), mtime=0)


def main() -> None:
    files, scripts = disk_files(), skill_names()
    refuse("the name looks like a secret", [name for name in [*files, *scripts] if SECRET.search(name)])
    refuse("no plain file", [name for name, path in files.items() if path.is_symlink() or not path.is_file()])
    raw = {name: path.read_bytes() for name, path in files.items()} | skill_files(scripts)
    contents = {name: data.replace(b"\r\n", b"\n") for name, data in raw.items()}
    listing = [f"{hashlib.sha256(data).hexdigest()}  {len(data):>7}  {name}" for name, data in sorted(contents.items())]
    package = pack(contents)
    (HERE / "trial.tar.gz").write_bytes(package)
    (HERE / "contents.txt").write_text("\n".join(listing) + "\n", encoding="utf-8", newline="\n")
    print(f"{len(listing)} files, {len(package)} bytes\n{hashlib.sha256(package).hexdigest()}")


if __name__ == "__main__":
    main()
