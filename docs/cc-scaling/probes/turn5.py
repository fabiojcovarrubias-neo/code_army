"""test_ptm_mutation.py alone, on a frozen copy of the commit, with the slowest tests listed."""
import subprocess, turn
folder = turn.copy("mut")
with open(turn.WORK / "mut.log", "w", encoding="utf-8") as log:
    code = subprocess.run([turn.PY, "-B", "-m", "pytest", "-p", "no:cacheprovider", "-v", "--durations=10",
                           "--basetemp=<WORK>/ccs/t_mut", "tests/test_ptm_mutation.py"], cwd=folder, stdout=log,
                          stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL).returncode
print("exit", code)
