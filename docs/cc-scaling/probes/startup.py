"""Start-up cost of one pytest process: one processor, no bytecode or cache written. usage: startup.py <folder> <test> [label...]"""
import ctypes, os, subprocess, sys, time
k = ctypes.WinDLL("kernel32"); k.GetCurrentProcess.restype = ctypes.c_void_p
k.SetProcessAffinityMask.argtypes = [ctypes.c_void_p, ctypes.c_size_t]; assert k.SetProcessAffinityMask(k.GetCurrentProcess(), 1 << 15)
PY = "<SOURCE_REPO>/.venv/Scripts/python.exe"
folder, test = sys.argv[1:3]
class FT(ctypes.Structure): _fields_ = [("lo", ctypes.c_uint32), ("hi", ctypes.c_uint32)]
def run(cmd, env):
    """Processor seconds of the process that runs pytest (the venv's launcher starts a child, so a job counts both)."""
    k.CreateJobObjectW.restype = ctypes.c_void_p; job = k.CreateJobObjectW(None, None)
    code = "import subprocess,sys; sys.exit(subprocess.run(sys.argv[1:], stdin=subprocess.DEVNULL).returncode)"
    p = subprocess.Popen(cmd, cwd=folder, env=os.environ | {"PYTHONDONTWRITEBYTECODE": "1"} | env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, stdin=subprocess.DEVNULL, creationflags=0x4)
    assert k.AssignProcessToJobObject(ctypes.c_void_p(job), ctypes.c_void_p(int(p._handle)))
    ctypes.WinDLL("ntdll").NtResumeProcess(ctypes.c_void_p(int(p._handle)))
    out = p.communicate()[0]
    buf = (ctypes.c_int64 * 6)(); assert k.QueryInformationJobObject(ctypes.c_void_p(job), 1, buf, 48, None)
    k.CloseHandle(ctypes.c_void_p(job)); return round((buf[0] + buf[1]) / 1e7, 2), p.returncode, out
base = ["-m", "pytest", "-q", "-p", "no:cacheprovider", test]
cases = {"bare python": (["-c", "pass"], {}), "import pytest": (["-c", "import pytest"], {}), "normal": (base, {}),
         "no plugin autoload": (base, {"PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"}),
         "no autoload, no conftest": ([*base, "--noconftest"], {"PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"})}
for name, (args, env) in cases.items():
    out = []
    for _ in range(2):
        r = run([PY, *args], env); out.append(r[0])
    print(name, "cpu s", out, "exit", r[1], r[2][-100:].strip().splitlines()[-1:], flush=True)
r = subprocess.run([PY, "-X", "importtime", *base], cwd=folder, env=os.environ | {"PYTHONDONTWRITEBYTECODE": "1"}, capture_output=True, text=True, stdin=subprocess.DEVNULL)
rows = []
for line in r.stderr.splitlines():
    if line.startswith("import time:") and "|" in line and "self" not in line:
        a, b, n = line[12:].split("|"); rows.append((int(b), len(n) - len(n.lstrip()), n.strip()))
print("imports", len(rows), "top-level ms:", sorted(((b // 1000, n) for b, d, n in rows if d <= 3), reverse=True)[:25])
