import copy, json, os, subprocess, sys
from pathlib import Path
import pyarrow.parquet as pq
import pytest

TOOL = Path(__file__).resolve().parents[1] / "dsa.py"
REAL = Path(__file__).resolve().parents[1] / "catalogue" / "algorithms.json"  # the catalogue the tool ships

def run(*args, env=None):
    """Run one subcommand; return (exit code, parsed stdout)."""
    full_env = {**os.environ, **(env or {})}
    p = subprocess.run([sys.executable, str(TOOL), *map(str, args)],
                       capture_output=True, text=True, encoding="utf-8", env=full_env)
    return p.returncode, (json.loads(p.stdout) if p.stdout.strip() else None)

def table(root, name):
    folder = Path(root) / (Path(root) / "current").read_text(encoding="utf-8").strip()
    return pq.read_table(folder / f"{name}.parquet").to_pylist()

@pytest.fixture(scope="session")
def real_catalogue():
    return json.loads(REAL.read_text(encoding="utf-8"))

@pytest.fixture(scope="session")
def real_root(tmp_path_factory):
    root = tmp_path_factory.mktemp("real") / "snapshot"
    code, _ = run("build", "--catalogue", REAL, "--snapshot-root", root)
    assert code == 0
    return root

@pytest.fixture
def catalogue_copy(real_catalogue, tmp_path):
    """Return write(change) -> path: deep-copies the real catalogue, applies one recorded change."""
    def write(change):
        data = copy.deepcopy(real_catalogue)
        change(data)
        path = tmp_path / "catalogue.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        return path
    return write
