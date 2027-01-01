"""Keep a live run the only run around its session: deny the calls that would plant another.

INTENT: A second run's pointer, or a new checkout (`.git`) holding one, makes the governing run
    unknown, and that run conflict lets every stop through (ADR-CCTF-CC-TEST-FLOW ruling of
    2026-12-21). A session that could plant one, forge its binding, or rewrite its ledger or
    pointer could so end its run without passing its gates; this gate closes those paths while a
    run is live.
OWNS: The denial of a file edit inside any `.code_commander` folder but the live run's own (a
    pointer, or another run's ledger, whose end row makes that run ended), inside any session
    bindings folder (`.code_commander/sessions`, its own included), of the run's own pointer
    (but a new run's id once the run is over; emptying it at BLOCKED releases the run), its
    ledger, its session marks (`run_binding`) or another run's folder under its own
    `.code_commander`, or that creates a `.git` entry; the `released` row; the denial of a
    command whose path words, normalised (`./` collapsed, `..` resolved, slashes unified), name
    a run pointer, the session bindings or marks, a `.code_commander` folder itself (to delete
    or move it), another run's folder, a glob touching `.code_commander`, a `cd` into or under
    it, a run's ledger or expectation log with any program but a known reader, or (but under a
    released run, which has no gate a new checkout could switch off) that create a `.git` entry.
INPUTS: One PreToolUse call and the live run.
OUTPUTS: A deny decision, or None for every other call (the other gates then apply); the
    `released` ledger row when a session asks to empty a BLOCKED run's pointer.
INVARIANTS: While a run is live or the Architect STOPPED it, no file tool (Write, Edit,
    MultiEdit, NotebookEdit) reaches a `.code_commander` folder other than the run's own or
    creates a `.git` file or directory (a released run keeps only the first rule), above or
    inside the run root; an edit inside an existing `.git` creates nothing and passes. Inside
    its own folder a file tool reaches only the run's own working files. Its pointer never goes
    empty (that would leave every hook-owned file ungated, so the run's end could be erased and
    the run revived): emptying a BLOCKED run's pointer (Code Commander's step 10) is denied, and
    recorded as a `released` row that ends the run only when `on_stop` would let that BLOCKED
    stop through (no pause, blocker explained: the caller's `may_release`); once the run is over
    a Write may name only a new run, one with no folder yet. Names compare case-insensitively,
    as Windows resolves them. No command naming a run pointer, its own included, passes, nor one
    naming a run folder other than the run's own by its id; a command is denied if its text or
    its normalised text is.
ASSUMES: `host_events.project_root` counts a directory with a `.git` entry as a checkout and a
    non-empty `.code_commander/current` as its run; the target is the resolved path, spelled
    with its long names (an 8.3 short name such as `CODE_C~1` is not recognised). Code
    Commander's own scripts append ledger rows through `tools.code_commander` modules and write
    the expectation log with a file tool, never by a command, so no command of theirs is denied.
PRESERVES: Every other gate's decision; the conflict pass itself (`hook_failures`); reading the
    run's files by command with a known reader (`RUN_FILE_READERS`).
EXCLUDES: The command check is best-effort: it reads only the command text, so it cannot see a
    script or program written earlier and then run, a path built at run time (variables,
    concatenation, encoded commands, a path spliced by quotes, backslashes or brace expansion),
    a reader shadowed by a function or alias the command defines, a reader option that runs a
    program (`rg --pre`), a path relative to a directory entered by other means than `cd`,
    `pushd` or `Set-Location`, a tool it does not know that creates a checkout (`gh repo clone`,
    `cargo new`), or a pointer reached through a link. It also denies some harmless text: a
    commit message or a search naming `git init`, a `.git` copied from, or a glob such as `.*`.
    A run created before this run started, or by another session, is not this gate's concern;
    `project_root` fails closed on it. Whether the run may stop as BLOCKED is `claude_hook`'s
    stop gate, passed in.
DEPENDS_ON: `host_events.ToolCall`, `run_state` (the run and its ledger), `run_binding` (the
    session marks, the run's end), `evidence_binding` (the audit folders' names),
    `testing_run.deny`.
SOURCE_OF_TRUTH: ADR-CCTF-CC-TEST-FLOW section "Ruling of 2026-12-21 01:03 UTC", its "Derived,
    not ruled" paragraph on the creation gate, and the 03:25 section's derived rules;
    CODE_COMMANDER_CONTRACT_V3.2.md Appendix A row "Fail-closed run hooks".
"""

from __future__ import annotations

import fnmatch
import os
import posixpath
import re
from collections.abc import Callable
from pathlib import Path

from tools.code_commander.evidence_binding import READS_DIR, RESULTS_DIR
from tools.code_commander.host_events import ToolCall
from tools.code_commander.run_binding import RELEASED_KIND, RUN_MARKS, released, run_over
from tools.code_commander.run_state import ActiveRun, append_ledger
from tools.code_commander.testing_run import deny

CHECKOUT_MARK = ".git"
RUN_FOLDER = ".code_commander"
POINTER = "current"
LEDGER = "ledger.tsv"
LEDGER_LOCK = "ledger.lock"  # `run_state.ActiveRun`'s lock and last-event marker
LAST_EVENT = "last_event"
RUNS = "runs"
SESSIONS_FOLDER = "sessions"
# A path word of a command: what `normalised_command` rewrites and the glob check reads.
PATH_WORD = re.compile(r"""[^\s"'`;&|<>()]+""")
GLOB_CHARACTERS = frozenset("*?[")
# A run pointer, a session binding (`run_binding`) or a run's session marks: all hook-owned.
POINTER_IN_COMMAND = re.compile(
    r"""\.code_commander[\\/]+(?:runs[\\/]+[^\\/\s"';&|<>]+[\\/]+)?(?:current|sessions)\b""",
    re.IGNORECASE)
# The `.code_commander` folder itself (to delete or move it, and every pointer and binding in
# it): the name ends there, not in a path under it nor in a module name such as
# `tools.code_commander`.
RUN_ROOT_IN_COMMAND = re.compile(r"(?<!\w)\.code_commander[\\/]*(?=$|[\s\"'`;|&)<>])",
                                 re.IGNORECASE)
# A run folder named in a command: its path word before it, and the run id after it, if any.
RUN_FOLDER_IN_COMMAND = re.compile(
    r"""(?P<prefix>[^\s"';&|<>]*?)\.code_commander[\\/]+runs\b(?:[\\/]+(?P<run_id>[^\\/\s"';&|<>]+))?""",
    re.IGNORECASE)
OWN_FOLDER_PREFIXES = ("", "./", ".\\")
# An environment assignment or an option naming the path (`REPORT=<path>`, `--work=<path>`):
# no place, so it is not part of the folder's prefix (verify-jev-probe's `JPC_MUTANT_REPORT`).
ASSIGNMENT_PREFIX = re.compile(r"^(?:[A-Za-z_]\w*|--?[\w-]+)=")
# A command entering a directory, and the directory it enters.
CHANGE_DIRECTORY = re.compile(
    r"""(?:^|[\s;&|(])(?:cd|chdir|pushd|Push-Location|Set-Location|sl)\s+["']?(?P<target>[^\s;&|)"']+)""",
    re.IGNORECASE)
# A run folder itself, or a hook-owned entry in it (its ledger, expectation log, ledger lock,
# last-event marker, session marks, audit reads and results): a command naming one passes only as
# a known reader, since a writer list is never complete (RECHECK6 F-2, P-3). Other files in the
# run's own folder (proof transcripts, logs) stay open to commands.
HOOK_OWNED_RUN_ENTRIES = (LEDGER, "expectations.tsv", LEDGER_LOCK, LAST_EVENT, RUN_MARKS,
                          READS_DIR, RESULTS_DIR)
RUN_FILE = re.compile(r"""\.code_commander/+runs/+[^/\s"';&|<>()`]+(?:/+\.?)?"""
                      r"""(?:(?=$|[\s"';&|<>()`])|/*(?:"""
                      + "|".join(re.escape(entry) for entry in HOOK_OWNED_RUN_ENTRIES)
                      + r")(?![\w.-]))", re.IGNORECASE)
RUN_FILE_REDIRECT = re.compile(r""">{1,2}\s*["']?[^\s"';&|<>]*""" + RUN_FILE.pattern,
                               re.IGNORECASE)
RUN_FILE_READERS = frozenset({"cat", "head", "tail", "grep", "rg", "wc", "type", "get-content",
                              "gc", "select-string", "sls", "ls", "dir", "stat", "diff", "file"})
COMMAND_SEGMENT = re.compile(r"&&|\|\||[;|&\n]")
# A command run inside a segment (`$(...)`, backticks, `<(...)`, a PowerShell group or block):
# its program is not the reader.
INNER_COMMAND = re.compile(r"\$\(|`|<\(|>\(|[({]")
# A git subcommand that makes a checkout; global options such as `-C dir` may come first.
CHECKOUT_COMMAND = re.compile(
    r"\bgit(?:\s+-{1,2}[\w-]+(?:[=\s]+(?!init\b|clone\b|worktree\b|submodule\b)\S+)?)*\s+"
    r"(?:init|clone|worktree\s+add|submodule\s+add)\b", re.IGNORECASE)
# A path word that is `.git` or ends in `/.git` or `\.git`; `.gitignore` and `repo.git` are not.
CHECKOUT_PATH = r"""(?:[^\s"';&|<>]*[\\/])?\.git["']?(?=$|[\s;&|)])"""
CHECKOUT_REDIRECT = re.compile(r""">{1,2}\s*["']?""" + CHECKOUT_PATH, re.IGNORECASE)
# A command that creates or copies to its path arguments, with such a path among them.
CREATING_COMMAND = re.compile(
    r"\b(?:cp|mv|mkdir|md|touch|ln|install|rsync|tee|copy|move|xcopy|robocopy|New-Item|ni|"
    r"Copy-Item|cpi|Move-Item|mi|Set-Content|Out-File|Add-Content)\b[^;&|\n]*?"
    r"""(?<![^\s"'=])""" + CHECKOUT_PATH, re.IGNORECASE)
HOOK_FILE_COMMANDS = (POINTER_IN_COMMAND, RUN_ROOT_IN_COMMAND, RUN_FILE_REDIRECT)
CHECKOUT_PATTERNS = (CHECKOUT_COMMAND, CHECKOUT_REDIRECT, CREATING_COMMAND)
PLANTS_A_RUN = ("while a run is live, nothing may create another run's pointer or a `.git` "
                "checkout, change another run's folder, or write this run's pointer, ledger or "
                "session bindings: that would make the governing run unknown or ended and let "
                "the session stop ungated (ADR-CCTF-CC-TEST-FLOW, 2026-12-21).")


def never_released(run: ActiveRun) -> bool:
    """The release check of a caller that cannot tell whether the run may stop: never."""
    return False


def creation_gate(call: ToolCall, run: ActiveRun,
                  may_release: Callable[[ActiveRun], bool] = never_released) -> dict | None:
    """Deny an edit or a command that would plant a second run around the session.
    `may_release` tells whether the run could stop as BLOCKED now (`claude_hook`, which owns the
    stop gate); only then does emptying its pointer release it."""
    if call.edits_a_file and call.target is not None:
        if _same_path(call.target, (run.root / RUN_FOLDER / POINTER).resolve()):
            return pointer_gate(call, run, may_release)
        return deny(PLANTS_A_RUN) if _edit_plants_a_run(call.target, run) else None
    if call.runs_command and any(_command_plants_a_run(text, run) for text in (
            call.command, normalised_command(call.command))):
        return deny(PLANTS_A_RUN)
    return None


def normalised_command(command: str) -> str:
    """Return `command` with each path word normalised: slashes unified, `./` collapsed, `..`
    resolved, so `.code_commander/./current` reads as the pointer it names."""
    return PATH_WORD.sub(lambda word: posixpath.normpath(word[0].replace("\\", "/")), command)


def _same_path(left: Path, right: Path) -> bool:
    return os.path.normcase(str(left)) == os.path.normcase(str(right))


def pointer_gate(call: ToolCall, run: ActiveRun,
                 may_release: Callable[[ActiveRun], bool]) -> dict | None:
    """Decide an edit of the run's own pointer. It never goes empty, which would leave every
    hook-owned file ungated, so a session could erase the run's end and revive it: emptying a
    BLOCKED run's pointer (Code Commander step 10) releases the run instead and keeps the
    pointer; once the run is over, a Write may name a new run, one with no folder yet."""
    named = call.written_text.strip()
    if not named and call.replaces_whole_file and not run_over(run) and may_release(run):
        append_ledger(run, RELEASED_KIND, writer="hook", evidence="BLOCKED pointer emptied")
        return deny(f"Code Commander released BLOCKED run {run.directory.name}: it is over and "
                    "never resumes, and later sessions run ungated but for its hook-owned files "
                    "(ledger, expectations, audit results, session marks, this pointer). A new "
                    "run starts by writing its id to the pointer.")
    if call.replaces_whole_file and run_over(run) and _new_run_id(named, run):
        return None
    return deny(PLANTS_A_RUN)


def _new_run_id(named: str, run: ActiveRun) -> bool:
    """Return whether `named` is a plain run id with no run folder yet: a new run's."""
    if not named or Path(named).name != named or named in {".", ".."}:
        return False
    return not (run.root / RUN_FOLDER / RUNS / named).exists()


def _edit_plants_a_run(target: Path, run: ActiveRun) -> bool:
    for path in (target, *target.parents):
        if path.name.casefold() == RUN_FOLDER:
            if not _same_path(path, (run.root / RUN_FOLDER).resolve()):
                return True
            parts = tuple(part.casefold() for part in target.relative_to(path).parts)
            return _hook_owned(parts, run)
    # A released run has no gate a new checkout could switch off (decision (a), 2026-12-21).
    return not released(run) and _creates_a_checkout_mark(target)


def _hook_owned(parts: tuple[str, ...], run: ActiveRun) -> bool:
    """Return whether a path in the run's own `.code_commander` folder is the hook's to write:
    the bindings, another run's folder, the run's ledger, ledger lock, last-event marker or
    session marks (the expectation log has its own gate, the audit folders theirs)."""
    if parts[:1] == (SESSIONS_FOLDER,):
        return True
    if parts[:1] != (RUNS,):
        return False
    if parts[1:2] != (run.directory.name.casefold(),):
        return True
    return parts[2:3] in ((LEDGER,), (LEDGER_LOCK,), (LAST_EVENT,), (RUN_MARKS,))


def _creates_a_checkout_mark(target: Path) -> bool:
    """Return whether writing `target` would bring a `.git` entry into being."""
    for path in (target, *target.parents):
        if path.name.casefold() == CHECKOUT_MARK:
            return not path.exists()
    return False


def _command_plants_a_run(command: str, run: ActiveRun) -> bool:
    patterns = HOOK_FILE_COMMANDS if released(run) else (*HOOK_FILE_COMMANDS, *CHECKOUT_PATTERNS)
    if any(pattern.search(command) for pattern in patterns) or _writes_a_run_file(command):
        return True
    if any(_touches_run_folder(word) for word in PATH_WORD.findall(command)
           if GLOB_CHARACTERS & set(word)):
        return True
    if any(_touches_run_folder(match["target"]) for match in CHANGE_DIRECTORY.finditer(command)):
        return True
    return any(not _names_own_run_folder(match, run)
               for match in RUN_FOLDER_IN_COMMAND.finditer(command))


def _writes_a_run_file(command: str) -> bool:
    """Return whether a segment of `command` names a run folder or a file in it with any program
    but a known reader (`RUN_FILE_READERS`), or runs another command inside the reader's."""
    return any(RUN_FILE.search(segment) and _not_a_plain_read(segment.strip().lstrip("({"))
               for segment in COMMAND_SEGMENT.split(command))


def _not_a_plain_read(segment: str) -> bool:
    words = segment.split()
    program = words[0].casefold() if words else ""
    return program not in RUN_FILE_READERS or INNER_COMMAND.search(segment) is not None


def _touches_run_folder(word: str) -> bool:
    """Return whether a path word names, or a glob in it may match, a `.code_commander` folder."""
    for segment in re.split(r"[\\/]", word.casefold()):
        if segment == RUN_FOLDER:
            return True
        literal = segment.strip("*?")
        if literal and GLOB_CHARACTERS & set(segment) and fnmatch.fnmatchcase(RUN_FOLDER, segment):
            return True
    return False


def _names_own_run_folder(match: re.Match[str], run: ActiveRun) -> bool:
    """Return whether a run folder named in a command is this run's own, by id and place."""
    if match["run_id"] != run.directory.name:
        return False
    prefix = ASSIGNMENT_PREFIX.sub("", match["prefix"], count=1)
    return prefix in OWN_FOLDER_PREFIXES or _same_path(Path(prefix), run.root)
