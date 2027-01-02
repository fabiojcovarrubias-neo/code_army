"""Where launcher test T19 spends its time: file calls timed from outside, in a copy (dd_a), test unchanged."""
import atexit, collections, io, os, pathlib, tempfile, shutil, time
n, sec = collections.Counter(), collections.Counter()
def wrap(owner, name, label):
    f = getattr(owner, name)
    def timed(*a, **k):
        t = time.perf_counter()
        try: return f(*a, **k)
        finally: n[label] += 1; sec[label] += time.perf_counter() - t
    setattr(owner, name, timed)
wrap(pathlib.Path, "read_text", "read"); wrap(pathlib.Path, "write_text", "write"); wrap(os, "replace", "replace")
wrap(pathlib.Path, "mkdir", "mkdir"); wrap(tempfile.TemporaryDirectory, "cleanup", "remove folder")
def pytest_runtest_logreport(report):
    if report.when == "call": print("\nCALL", round(report.duration, 1), "cpu", round(time.process_time(), 1), {k: (n[k], round(sec[k], 1)) for k in n})
