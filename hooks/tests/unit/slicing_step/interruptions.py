"""A call that is cut off, a git command that fails and commands that are slow.

INTENT: Break a call where it meets the operating system, whatever functions it is made of: at the
    processes it starts and the files it puts in place.
OWNS: The replacements of `subprocess.Popen`, its two waiting methods and `os.replace` while a
    context is open.
EXCLUDES: Assertions; which effect counts as done (the tests say).
SOURCE_OF_TRUTH: slicing_step.md ST-29, ST-31 and §8 (no time limit);
    slicing_record_keeper.md RK-22 (`os.replace`).
"""

from __future__ import annotations

import itertools
import os
import subprocess
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

FAILURE = r"import sys; sys.stderr.buffer.write(b'fatal: \xc3\x8d.md'); sys.exit(128)"


class CutOff(BaseException):
    """The process ends here; no handler of the code under test may answer it."""


@contextmanager
def cut_off_after(effect: Callable[[], bool]) -> Iterator[None]:
    """End the call as soon as `effect` shows, looked for at each process it starts and each file
    it replaces. `effect` starts no process itself."""
    start, replace = subprocess.Popen, os.replace

    def cut() -> None:
        if effect():
            raise CutOff

    def start_unless_cut(args, *more, **options):
        cut()
        return start(args, *more, **options)

    def replace_and_cut(*paths, **options):
        cut()
        replace(*paths, **options)
        cut()

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(subprocess, "Popen", start_unless_cut)
        patch.setattr(os, "replace", replace_and_cut)
        yield


@contextmanager
def slower_than_any_limit() -> Iterator[None]:
    """Let every process outlast a time limit that is set for it, without taking any time."""
    communicate, wait = subprocess.Popen.communicate, subprocess.Popen.wait

    def expire(process: subprocess.Popen, timeout: float | None) -> None:
        if timeout is not None:
            raise subprocess.TimeoutExpired(process.args, timeout)

    def slow_communicate(process, input=None, timeout=None):
        expire(process, timeout)
        return communicate(process, input)

    def slow_wait(process, timeout=None):
        expire(process, timeout)
        return wait(process)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(subprocess.Popen, "communicate", slow_communicate)
        patch.setattr(subprocess.Popen, "wait", slow_wait)
        yield


def _is_git(command: object) -> bool:
    first = command.split()[0] if isinstance(command, str) else str(command[0])
    return Path(first).stem.lower() == "git"


@contextmanager
def failing_git(number: int) -> Iterator[list[str]]:
    """Let the git command with this number fail with a message that names `Í.md` in UTF-8. Yield
    the failed command's arguments, which stay empty when fewer commands were run."""
    numbers, failed, start = itertools.count(1), [], subprocess.Popen

    def start_or_fail(args, *more, **options):
        if _is_git(args) and next(numbers) == number:
            failed.extend([args] if isinstance(args, str) else map(str, args))
            args = [sys.executable, "-c", FAILURE]
        return start(args, *more, **options)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(subprocess, "Popen", start_or_fail)
        yield failed
