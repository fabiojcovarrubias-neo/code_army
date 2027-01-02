"""Time the real mutant processes of return-rules-2 in three kinds of start, on one processor.

usage: mutant_start.py capture | mutant_start.py replay <HH:MM stop time>
INTENT: show where a mutant's seconds go, and whether a lighter start gives every mutant the same result.
OWNS: a scratch copy of the first case under WORK; `capture` (one real Gremlins session, cut after its first mutant,
    gives the command Gremlins itself built); `replay` (each recorded mutant in each case, order rotated).
OUTPUTS: WORK/replay.jsonl, one line per process: marks, elapsed and processor seconds, share of the computer in use,
    exit code, and the tests selected and failed.
INVARIANTS: this process and all it starts run on PROCESSOR only; nothing of theirs outlives it (job object); no
    process starts after the stop time; the recorded run is only read; .env files are never copied.
EXCLUDES: summarising (summary.py); any change to the runner.
SOURCE_OF_TRUTH: none: throwaway measurement asked for by the coordinator on 2026-12-26, 13:27 UTC.
"""
import ctypes
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from pytest_gremlins.node_id_file import write_node_ids_file

PROCESSOR = 5
HERE = Path(__file__).resolve().parent
WORK = Path("<WORK>/ccs/mutant-start")
RUN = Path("<WORK>/cc-slicing-core-returns/.proving_tests/return-rules-2")
SCRIPTS = "<HOME>/.claude/skills/execute-testing-forces/scripts"
COPIED = ("tools/code_commander", "tests/__init__.py", "tests/conftest.py", "tests/unit/cc_slice_returns", "pytest.ini",
          "pyproject.toml")
TESTS = [f"tests/unit/cc_slice_returns/{node}" for node in (  # T1 to T3, the one-worker group
    "test_settled_return_moves.py::test_work_done_early_moves_forward",
    "test_settled_return_open_slice.py::test_an_unfinished_open_slice_is_split_replaced_or_sent_back",
    "test_settled_return_merges.py::test_the_rest_of_the_plan_follows_the_stubs")]
NO_LANGSMITH = ["-p", "no:langsmith_plugin"]
CASES = {"normal": [], "no langsmith": NO_LANGSMITH, "no langsmith, no gremlins": [*NO_LANGSMITH, "-p", "no:gremlins"]}
LIMIT = 120  # seconds one process may take
kernel = ctypes.WinDLL("kernel32", use_last_error=True)
for name in ("GetCurrentProcess", "CreateJobObjectW"):
    getattr(kernel, name).restype = ctypes.c_void_p


def checked(result):
    if not result:
        raise ctypes.WinError(ctypes.get_last_error())
    return result


def processor_times():
    """(idle, total) processor seconds of the whole computer, summed over its processors."""
    idle, busy_and_idle, user = (ctypes.c_uint64() for _ in range(3))
    checked(kernel.GetSystemTimes(ctypes.byref(idle), ctypes.byref(busy_and_idle), ctypes.byref(user)))
    return idle.value / 1e7, (busy_and_idle.value + user.value) / 1e7


def bind_to_one_processor_and_job():
    """Children inherit both; the job ends them all when this process ends, however it ends."""
    me = ctypes.c_void_p(kernel.GetCurrentProcess())
    checked(kernel.SetProcessAffinityMask(me, ctypes.c_size_t(1 << PROCESSOR)))
    job = ctypes.c_void_p(checked(kernel.CreateJobObjectW(None, None)))
    limits = (ctypes.c_uint64 * 18)()  # JOBOBJECT_EXTENDED_LIMIT_INFORMATION, 144 bytes
    limits[2] = 0x2000  # LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    checked(kernel.SetInformationJobObject(job, 9, limits, ctypes.sizeof(limits)))
    checked(kernel.AssignProcessToJobObject(job, me))
    return job


def job_seconds(job):
    used = (ctypes.c_int64 * 6)()
    checked(kernel.QueryInformationJobObject(job, 1, used, ctypes.sizeof(used), None))
    return (used[0] + used[1]) / 1e7


def test_env(**more):
    """The variables the runner gives every process of a session (ptm_gremlins.session_env), plus the probe."""
    seed = json.loads((RUN / "state.json").read_text(encoding="utf-8"))["test_order"]["seed"]
    return os.environ | {"PYTHONPATH": os.pathsep.join([SCRIPTS, str(HERE)]), "TEMP": str(WORK / "temp"),
                         "TMP": str(WORK / "temp"),
                         "PYTEST_ADDOPTS": f"-p ptm_kill_guard --randomly-seed={seed} -p start_probe"} | more


def capture():
    """Copy the case, start its real session, and keep the command and folder of the first mutant."""
    project, captured, logs = WORK / "project", WORK / "captured", WORK / "killlog" / "capture"
    for folder in (project, logs, WORK / "temp"):
        folder.mkdir(parents=True)
    for part in COPIED:
        source, target = RUN / "gremlins/mirror/serial-in" / part, project / part
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.is_dir():
            shutil.copytree(source, target, ignore=shutil.ignore_patterns(".env*", "*.env", "__pycache__"))
        else:
            shutil.copyfile(source, target)
    command = [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", f"--rootdir={project}", *TESTS, "--gremlins",
               "--gremlin-targets=tools/code_commander/slice_returns.py", "--gremlin-report=json",
               "--gremlin-workers=1", "--gremlin-mutant-timeout=52", "--gremlin-coverage-timeout=120",
               "--gremlin-prescan-workers=1"]
    with (WORK / "capture.out").open("wb") as output:
        session = subprocess.Popen(command, cwd=project, stdin=subprocess.DEVNULL, stdout=output, stderr=output,
                                   env=test_env(PTM_KILL_LOG=str(logs), START_PROBE_CAPTURE=str(captured)))
        while not (captured / "command.json").exists():
            if session.poll() is not None:
                raise SystemExit(f"the session ended before its first mutant; see {WORK / 'capture.out'}")
            time.sleep(0.5)
    print("captured", captured)  # leaving closes the job, which ends the session


def replayed_command():
    """The captured command and environment, pointed at the kept copy, whose start script now notes its first moment."""
    captured = WORK / "captured"
    kept = json.loads((captured / "command.json").read_text(encoding="utf-8"))
    script = (captured / "gremlin_bootstrap.py").read_text(encoding="utf-8")
    note = "import os, time; os.environ['START_PROBE_T0'] = f'[{time.time()}, {time.process_time()}]'\n"
    (captured / "timed_bootstrap.py").write_text(note + script, encoding="utf-8")

    def moved(text):
        return text.replace(kept["source"], str(captured)).replace(Path(kept["source"]).as_posix(), captured.as_posix())

    argv = [moved(a).replace("gremlin_bootstrap.py", "timed_bootstrap.py") for a in kept["argv"][1:]]
    argv = [a for a in argv if not a.startswith("--gremlins-node-ids-file")]
    env = {k: moved(v) for k, v in kept["env"].items() if k != "PYTEST_CURRENT_TEST"}
    env.pop("START_PROBE_CAPTURE", None)
    return [sys.executable, *argv], os.environ | {"TEMP": str(WORK / "temp"), "TMP": str(WORK / "temp")} | env


def id_in_the_copy(recorded_id, captured_id):
    """The same mutant's id in the scratch copy: Gremlins' prefix holds a hash of the file's absolute path."""
    return captured_id.rsplit("_g", 1)[0] + "_g" + recorded_id.rsplit("_g", 1)[1]


def run_mutant(job, command, env, recorded_id, case):
    """Run one mutant in one case; its timings, the computer's load meanwhile, and its result under its recorded id."""
    mutant = id_in_the_copy(recorded_id, env["ACTIVE_GREMLIN"])
    logs = WORK / "killlog" / case.replace(" ", "-").replace(",", "")
    logs.mkdir(parents=True, exist_ok=True)
    marks, log = WORK / "marks.json", logs / f"{mutant}.json"
    for stale in (marks, log):
        stale.unlink(missing_ok=True)
    env = env | {"ACTIVE_GREMLIN": mutant, "PTM_KILL_LOG": str(logs), "START_PROBE_OUT": str(marks)}
    (idle, total), own, used, started = processor_times(), time.process_time(), job_seconds(job), time.time()
    process = subprocess.Popen(command, cwd=WORK / "project", env=env, stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        exit_code = process.wait(LIMIT)
    except subprocess.TimeoutExpired:
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True, check=False)
        exit_code = "time limit"
    ended, (idle_after, total_after) = time.time(), processor_times()
    result = json.loads(log.read_text(encoding="utf-8")) if log.exists() else None
    return {"mutant": recorded_id, "case": case, "started": started, "ended": ended, "exit": exit_code, "result": result,
            "processor_seconds": job_seconds(job) - used - (time.process_time() - own),
            "load": 1 - (idle_after - idle) / (total_after - total),
            "marks": json.loads(marks.read_text(encoding="utf-8")) if marks.exists() else None}


def replay(job, stop):
    command, env = replayed_command()
    recorded = json.loads((RUN / "gremlins/session-2.json").read_text(encoding="utf-8"))["results"]
    names = list(CASES)
    with (WORK / "replay.jsonl").open("x", encoding="utf-8", newline="\n") as lines:
        for index, mutant in enumerate(recorded):
            nodes = write_node_ids_file(mutant["selected_tests"], WORK / "captured")
            for case in names[index % 3:] + names[:index % 3]:
                if datetime.now().strftime("%H:%M") >= stop:
                    raise SystemExit(f"stop time reached before mutant {index + 1} of {len(recorded)}, {case}")
                full = [*command, *CASES[case], f"--gremlins-node-ids-file={nodes}"]
                lines.write(json.dumps(run_mutant(job, full, env, mutant["gremlin_id"], case)) + "\n")
                lines.flush()
            print(index + 1, "of", len(recorded), datetime.now().strftime("%H:%M:%S"), flush=True)


if __name__ == "__main__":
    own_job = bind_to_one_processor_and_job()
    if sys.argv[1] == "capture":
        capture()
    else:
        replay(own_job, sys.argv[2])
