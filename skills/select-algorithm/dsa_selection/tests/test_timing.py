"""CC-8 row T-32 (TRD-1): real catalogue, `build` at most 60 s and `select` at most 2 s, slowest of three.

Each measurement times the whole command, interpreter start included, since that is what a caller waits
for. Inner loops leave this file out with `-k "not timing"`, which matches the file name; the owning
suite and this row's `-k t32` both run it, so the claim is unchanged.
"""
import subprocess
import sys
import time

from conftest import REAL, TOOL
from select_support import SSSP_NONNEG, _request_file, request_for

BUILD_LIMIT_SECONDS = 60
SELECT_LIMIT_SECONDS = 2
RUNS = 3


def seconds_for(*arguments):
    start = time.perf_counter()
    done = subprocess.run([sys.executable, str(TOOL), *map(str, arguments)], capture_output=True)
    elapsed = time.perf_counter() - start
    assert done.returncode == 0, done.stderr
    return elapsed


def test_t32_timing_build_slowest_of_three_is_within_its_ceiling(tmp_path):
    slowest = max(seconds_for("build", "--catalogue", REAL, "--snapshot-root", tmp_path / str(run))
                  for run in range(RUNS))
    assert slowest <= BUILD_LIMIT_SECONDS, slowest


def test_t32_timing_select_slowest_of_three_is_within_its_ceiling(real_root, tmp_path):
    request_file = _request_file(tmp_path, request_for(problem=SSSP_NONNEG))
    slowest = max(seconds_for("select", "--request", request_file, "--catalogue", REAL, "--snapshot-root", real_root)
                  for _ in range(RUNS))
    assert slowest <= SELECT_LIMIT_SECONDS, slowest
