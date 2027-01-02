"""The test turn: the four small files on a frozen copy of the commit, then one broken variant per module and rule.
A variant passes this script only when its patch was reached and its file fails."""
import concurrent.futures as cf, pathlib, shutil, subprocess, sys
WORK, REPO = pathlib.Path("<WORK>/ccs/s4"), "<WORK>/cc-scaling-vm"
PY = "<SOURCE_REPO>/.venv/Scripts/python.exe"
SKILL = ".claude/skills/execute-testing-forces"
VARIANTS = [  # name, module, old text, new text, test file
 ("serial", "ptm_scale", 'if line["group"].startswith("safe") else 1', 'if line["group"] else 1', "test_ptm_scale_pass.py"),
 ("overlap", "ptm_scale", "sum(other.workers for other in active)", "step.workers", "test_ptm_scale_pass.py"),
 ("nostop", "ptm_vm", '            _stop(cloud, f"command {command_id} {why}")\n', "", "test_ptm_vm.py"),
 ("running", "ptm_vm", 'if (state := cloud.state()) != "stopped":', 'if (state := cloud.state()) == "never":', "test_ptm_vm.py"),
 ("secret", "ptm_vm_files", "if is_secret(name)}", "if False}", "test_ptm_vm_files.py"),
 ("digest", "ptm_vm_files", "!= listing[member.name]:", "== None:", "test_ptm_vm_files.py"),
 ("longpath", "ptm_vm_files", "    target = extended(target)\n", "", "test_ptm_vm_files.py"),
]
def copy(name):
    root = WORK / name
    shutil.rmtree(root, ignore_errors=True); root.mkdir(parents=True)
    tar = subprocess.run(["git", "-C", REPO, "archive", "HEAD", ".claude/skills"], capture_output=True, check=True).stdout
    subprocess.run(["tar", "-xf", "-"], input=tar, cwd=root, check=True)
    return root / SKILL
def run(folder, name, files):
    done = subprocess.run([PY, "-B", "-m", "pytest", "-p", "no:cacheprovider", "-q", f"--basetemp=<WORK>/ccs/t_{name}",
                           *[f"tests/{f}" for f in files]], cwd=folder, capture_output=True, text=True, errors="replace",
                          stdin=subprocess.DEVNULL, timeout=900)
    (WORK / f"{name}.log").write_text(done.stdout + done.stderr, encoding="utf-8")
    return done.returncode, [x for x in done.stdout.splitlines() if x.startswith(("FAILED", "ERROR"))], done.stdout.strip().splitlines()[-1:]
def variant(v):
    name, module, old, new, test = v
    folder = copy(name); path = folder / "scripts" / f"{module}.py"
    text = path.read_bytes().decode().replace("\r\n", "\n")
    assert text.count(old) == 1, (name, text.count(old))
    path.write_bytes(text.replace(old, new).encode())
    return name, run(folder, name, [test])
if __name__ == "__main__":
    code, failed, last = run(copy("real"), "real", ["test_ptm_scale.py", "test_ptm_scale_pass.py", "test_ptm_vm.py", "test_ptm_vm_files.py"])
    print("REAL", code, *last, *failed, sep="\n  ")
    with cf.ThreadPoolExecutor(4) as pool:
        for name, (code, failed, last) in pool.map(variant, VARIANTS):
            print("CAUGHT" if code == 1 else f"NOT CAUGHT ({code})", name, *last, *failed, sep="\n  ")
