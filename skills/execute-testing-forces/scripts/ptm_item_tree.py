"""One runner item's process tree: started, ended whole, and found again after the runner died.

INTENT: Never leave the runner blind to a process an item started: not to one that left the item's
    process group before a timeout, and not to one still alive after the runner itself was killed.
OWNS: `ItemTree`, one item's process with everything it starts; on Windows the job object that holds
    them; on Linux the `running-*.json` record of the item in the store, and reading it back
    (`leftovers`).
INPUTS: The command and its `Popen` arguments; the record's path, in the runner's store.
OUTPUTS: The started process; from `leftovers`, one line per earlier item whose processes still run.
INVARIANTS: Windows: the item is in its job before its first instruction runs, so every process it
    starts is too, whatever becomes of its parents. `end` ends them all and waits until none is
    left; the system ends them when the runner dies, and `close` ends those a finished item left.
    So nothing is left to find there, and `leftovers` is always empty. Linux: `end` ends the
    item's session and every descendant whose line of parents is unbroken when it is called, in any
    session: it stops them all before it kills any, so none can start another unseen, and waits
    until none is left. A record holds the item's process id, its start time and the system's boot
    id, so a reused id is not taken for it; `leftovers` reports a record while a process of that session,
    or a descendant of one, lives, and removes it otherwise. A tree still alive after the wait
    raises `SessionKillFailure`. Nothing but process tables is read: never a process's
    environment, which can hold secrets.
ASSUMES: One run at a time per store: on Linux a second one is told the first one's items still run.
EXCLUDES: On Linux: a descendant whose parents ended before `end` was called, or before the next run
    looked, and that has a session of its own; what a normally finished item leaves running; an item
    whose runner died after starting it and before its record was on the disk; telling an ended item's
    session from a later one that reused its id in the same boot and whose leader has ended too
    (the next run then refuses though nothing is left; deleting the record lifts it). On Windows:
    what an item asks a system service to start; a process its runner died too early to resume,
    which never runs. Systems with neither jobs nor `/proc`: only what
    `_kill_tree` ends there is ended, and nothing is found. Refusing a run (ptm_backend.py).
DEPENDS_ON: ptm_gremlins.py (`_kill_tree`, `SessionKillFailure`); the standard library (ctypes on Windows).
SOURCE_OF_TRUTH: burst-scaling design (the Architect, 2026-12-21): a crash or resumed run reruns only what is
    missing. Finding leftover processes is provisional.
"""

from __future__ import annotations

import contextlib
import ctypes
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

from ptm_gremlins import SessionKillFailure, _kill_tree

RECORDS = "running-*.json"
END_WAIT_S = 30.0
CREATE_SUSPENDED = 0x4
KILL_ON_JOB_CLOSE = 0x2000
Seen = set[tuple[int, int]]  # (process id, start time): an id alone can be reused


class _Job:
    """A Windows job object that ends every process in it when its last handle closes."""

    def __init__(self) -> None:
        from ctypes import wintypes  # Windows only

        def ints(*names: str, kind=ctypes.c_size_t) -> list:
            return [(name, kind) for name in names]

        class Limits(ctypes.Structure):  # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
            _fields_ = [*ints("process_time", "job_time", kind=ctypes.c_int64), ("flags", wintypes.DWORD),
                        *ints("min_set", "max_set"), ("active_limit", wintypes.DWORD), *ints("affinity"),
                        *ints("priority", "scheduling", kind=wintypes.DWORD), ("io", ctypes.c_uint64 * 6),
                        *ints("process_memory", "job_memory", "peak_process", "peak_job")]

        class Accounting(ctypes.Structure):  # JOBOBJECT_BASIC_ACCOUNTING_INFORMATION
            _fields_ = [("times", ctypes.c_int64 * 4),
                        *ints("faults", "total", "active", "terminated", kind=wintypes.DWORD)]

        self._accounting = Accounting
        self._kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self._kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        self._kernel.CreateJobObjectW.restype = wintypes.HANDLE
        information = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        self._kernel.SetInformationJobObject.argtypes = information
        self._kernel.QueryInformationJobObject.argtypes = [*information, ctypes.c_void_p]
        self._kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        self._kernel.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
        self._kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        self._resume = ctypes.WinDLL("ntdll").NtResumeProcess
        self._resume.argtypes = [wintypes.HANDLE]
        self._handle = self._checked(self._kernel.CreateJobObjectW(None, None))
        try:
            limits = Limits(flags=KILL_ON_JOB_CLOSE)
            self._checked(self._kernel.SetInformationJobObject(
                self._handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)))
        except OSError:
            self.close()
            raise

    @staticmethod
    def _checked(answer: int) -> int:
        if not answer:
            raise ctypes.WinError(ctypes.get_last_error())
        return answer

    def adopt(self, process: subprocess.Popen) -> None:
        """Take in a process started suspended, then let it run."""
        self._checked(self._kernel.AssignProcessToJobObject(self._handle, int(process._handle)))
        if status := self._resume(int(process._handle)):
            raise OSError(f"NtResumeProcess failed with status {status & 0xFFFFFFFF:#x}")

    def terminate(self) -> None:
        self._checked(self._kernel.TerminateJobObject(self._handle, 1))

    def active(self) -> int:
        count = self._accounting()
        self._checked(self._kernel.QueryInformationJobObject(
            self._handle, 1, ctypes.byref(count), ctypes.sizeof(count), None))
        return count.active

    def close(self) -> None:
        self._kernel.CloseHandle(self._handle)


def _processes(which: str = "[0-9]*") -> dict[int, tuple[int, int, int]]:
    """Each live process's (parent, session, start time) from `/proc`; empty where there is none."""
    table = {}
    for stat in Path("/proc").glob(f"{which}/stat"):
        with contextlib.suppress(OSError):  # it ended meanwhile
            fields = stat.read_text(errors="replace").rpartition(")")[2].split()
            if fields[0] not in "ZX":  # a zombie runs nothing
                table[int(stat.parent.name)] = (int(fields[1]), int(fields[3]), int(fields[19]))
    return table


def _family(seen: Seen) -> Seen:
    """The live processes among `seen`, in a session one of them led, or descended from either."""
    table, leaders = _processes(), {pid for pid, _ in seen}
    live = {pid for pid, (_, session, start) in table.items() if (pid, start) in seen or
            (session in leaders and (session not in table or (session, table[session][2]) in seen))}
    while more := {pid for pid, (parent, _, _) in table.items() if parent in live} - live:
        live |= more
    return {(pid, table[pid][2]) for pid in live}


def _boot_id() -> str:
    with contextlib.suppress(OSError):
        return Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    return ""


class ItemTree:
    """One item's process and everything it starts."""

    def __init__(self, command: list[str], record: Path, **popen) -> None:
        """Start `command`. An OSError is `Popen`'s own refusal. A tree that cannot be held is ended
        and raises RuntimeError, or SessionKillFailure when it cannot be ended either."""
        self._record = record
        self._job = _Job() if sys.platform == "win32" else None
        flags = {"start_new_session": True} if self._job is None else {
            "creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | CREATE_SUSPENDED}
        try:
            self.process = subprocess.Popen(command, **flags, **popen)
        except BaseException:
            self.close()
            raise
        self._root = (self.process.pid, self._start_time())
        try:
            if self._job is None:
                self._write_record()
            else:
                self._job.adopt(self.process)
        except Exception as exc:
            try:
                self.end()
            finally:
                self.close()
            raise RuntimeError(f"process {self.process.pid} was ended: its tree could not be held ({exc})") from exc

    def __enter__(self) -> ItemTree:
        return self

    def __exit__(self, kind, _exc, _traceback) -> None:
        """A tree that could not be ended keeps its record, so the next run still finds it."""
        self.close(keep_record=kind is not None and issubclass(kind, SessionKillFailure))

    def _start_time(self) -> int:
        row = _processes(str(self.process.pid)).get(self.process.pid)
        return row[2] if row else -1  # ended already, or no `/proc` here

    def _write_record(self) -> None:
        whole = self._record.with_suffix(".tmp")
        with whole.open("w") as sink:
            json.dump([*self._root, _boot_id()], sink)
            sink.flush()
            os.fsync(sink.fileno())  # else a power loss can leave an empty record
        os.replace(whole, self._record)

    def end(self) -> None:
        """End every process of the tree; SessionKillFailure when one outlives END_WAIT_S or the
        kill cannot be made, whatever stopped it (a full machine may refuse even that)."""
        pid = self.process.pid
        try:
            seen = self._stop_all()
            _kill_tree(self.process)
            deadline = time.monotonic() + END_WAIT_S
            while left := self._still_running(seen):
                if time.monotonic() > deadline:
                    raise SessionKillFailure(f"process {pid} was ended but left running: {left}")
                time.sleep(0.05)
        except SessionKillFailure:
            raise
        except Exception as exc:
            raise SessionKillFailure(f"process {pid} may still be running: its kill failed ({exc})") from exc

    def _stop_all(self) -> Seen:
        """The Linux tree, every process of it stopped: one killed at once could have started a child
        since the last look, and nothing would lead to that child any more."""
        stopped: Seen = set()
        while new := _family({self._root, *stopped}) - stopped:
            for pid, _ in new:
                with contextlib.suppress(ProcessLookupError):
                    os.kill(pid, signal.SIGSTOP)
            stopped |= new
        return {self._root, *stopped}

    def _still_running(self, seen: Seen) -> str:
        """Kill once more what is left of the tree, and name it; empty when nothing is."""
        if self._job is not None:
            self._job.terminate()
            count = self._job.active()
            return f"{count} of its processes" if count else ""
        seen |= (live := _family(seen))
        for pid, _ in live:
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, signal.SIGKILL)
        return ", ".join(f"process {pid}" for pid, _ in sorted(live))

    def close(self, keep_record: bool = False) -> None:
        """Let go of the tree: its record goes, and its job ends whatever is still in it."""
        if self._job is not None:
            self._job.close()
        if not keep_record:
            self._record.unlink(missing_ok=True)


def leftovers(store: Path) -> list[str]:
    """The processes an earlier run's items left alive, one line per item; a record of none is removed."""
    found = []
    for record in sorted(store.glob(RECORDS)):
        pid, start, boot = json.loads(record.read_text())
        if live := _family({(pid, start)}) if boot == _boot_id() else set():
            found.append(f"item process {pid}: " + ", ".join(str(member) for member, _ in sorted(live)))
        else:
            record.unlink(missing_ok=True)
    return found
