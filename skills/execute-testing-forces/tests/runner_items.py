"""Items for the runner's tests: small Python commands that leave their own evidence of what ran; and the
one place a test may stand at a test copy's launch and end (`watch_copies`, `limit_copies`)."""

from __future__ import annotations

import contextlib
import json
import os
import signal
import sys
import time
from dataclasses import replace
from pathlib import Path

import ptm_backend
import ptm_copies
from ptm_backend import Item
from ptm_item_tree import leftovers

PY = sys.executable


def stamped(item_id: str, evidence: Path, *, sleep: float = 0.0, code: int = 0, seed: int | None = None,
            serial: bool = False, before: str = "") -> Item:
    """An item that files its own `<id> <start> <end>` evidence (one file per execution, so processes
    never share one), prints a token, and exits `code`; `before` runs between its start and its sleep."""
    script = (f"import pathlib, sys, time, uuid\nstart = time.time()\nevidence = pathlib.Path({str(evidence)!r})\n"
              f"{before}\ntime.sleep({sleep})\n"
              f"part = evidence / (uuid.uuid4().hex + '.part')\n"
              f"part.write_text('{item_id} %r %r' % (start, time.time()))\npart.rename(part.with_suffix('.run'))\n"
              f"print('token-{item_id}')\nsys.exit({code})\n")
    return Item(id=item_id, kind="test", argv=(PY, "-c", script), seed=seed, **({"serial": True} if serial else {}))


def runs(evidence: Path) -> list[tuple[str, float, float]]:
    """Every execution that finished, by start time."""
    lines = [path.read_text().split() for path in evidence.glob("*.run")]
    return sorted(((name, float(a), float(b)) for name, a, b in lines), key=lambda run: run[1])


def meet(own: str, other: str) -> str:
    """Item code that waits until `other` is running too: it exits 9 when the two never overlap."""
    return (f"(evidence / 'here-{own}').touch()\nlimit = time.time() + 60\n"
            f"while not (evidence / 'here-{other}').exists():\n"
            f"    if time.time() > limit: sys.exit(9)\n"
            f"    time.sleep(0.02)\n")


def until(condition, seconds: float = 60.0) -> None:
    limit = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < limit, "the awaited evidence never appeared"
        time.sleep(0.02)


def beating_tree(evidence: Path, *, own_session: bool = False, orphan: bool = False) -> str:
    """A script with a process that beats into `beats` for as long as it lives, at most two minutes: a
    child, in a session (Windows: a process group) of its own if asked; an `orphan`'s parent has exited."""
    child = (f"import time\nend = time.time() + 120\n"
             f"while time.time() < end:\n    open({str(evidence / 'beats')!r}, 'a').write('x')\n    time.sleep(0.05)\n")
    apart = f", {'creationflags=0x200' if sys.platform == 'win32' else 'start_new_session=True'}" if own_session else ""
    spawn = f"subprocess.Popen([sys.executable, '-c', {child!r}]{apart})"
    if orphan:
        spawn = f"subprocess.run([sys.executable, '-c', {'import subprocess, sys; ' + spawn!r}])"
    return (f"import pathlib, subprocess, sys, time\n{spawn}\n"
            f"while not pathlib.Path({str(evidence / 'beats')!r}).exists(): time.sleep(0.02)\n"
            f"print('started', flush=True)\ntime.sleep(120)\n")


def watch_copies(monkeypatch, *, start=None, end=None) -> None:
    """At every test copy's launch call `start(command, env)`, env None when it is given none, and once its
    processes ended `end(command, env, started)`, on the clock the copy is timed on. The copy itself is real."""

    class Watched(ptm_backend.ItemTree):
        def __init__(self, command, record, **popen) -> None:
            self.launch = (command, popen.get("env"), time.monotonic())
            if start:
                start(*self.launch[:2])
            super().__init__(command, record, **popen)

        def __exit__(self, *raised) -> None:
            super().__exit__(*raised)
            if end:
                end(*self.launch)

    monkeypatch.setattr(ptm_backend, "ItemTree", Watched)


def limit_copies(monkeypatch, test_id: str, seconds: float, copies: tuple[int, ...] = (1, 2, 3)) -> None:
    """These copies of the test get this limit in place of their own."""
    real = ptm_copies._copy

    def limited(run, test, number, conflicts):
        copy = real(run, test, number, conflicts)
        cut = test["id"] == test_id and number in copies
        return replace(copy, item=replace(copy.item, timeout_s=seconds)) if cut else copy

    monkeypatch.setattr(ptm_copies, "_copy", limited)


def assert_no_more_beats(evidence: Path) -> None:
    size = (evidence / "beats").stat().st_size
    time.sleep(2)  # forty beats of a living child
    assert (evidence / "beats").stat().st_size == size


def end_leftovers(store: Path) -> None:
    """End what a killed runner left running, as whoever killed it must on Linux."""
    for record in store.glob("running-*.json"):
        with contextlib.suppress(ProcessLookupError):
            os.killpg(json.loads(record.read_text())[0], signal.SIGKILL)
    until(lambda: not leftovers(store))
