"""CC-8 static checks SC-1 to SC-3, SC-6 and SC-7; SC-5 is in `test_zz_create_contract_unchanged.py`.

SC-4 (the work touched only allowed paths of its source repository) is not shipped: it checked that
repository's history and status, which a copy installed elsewhere does not have.

Each reads the repository's files, or runs git or `dsa.py`, because no command output can show these
(CC-7). Paths derive from this file, so a temporary copy under its own `git init` checks itself.
"""
import ast
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import REAL
from select_support import SSSP_NONNEG, request_for

TOOL_DIR = Path(__file__).resolve().parents[1]
SKILL = TOOL_DIR.parent / "SKILL.md"  # the tool ships inside the select-algorithm skill folder
# What a copy of the tool needs beside its scripts: the default catalogue and the pinned create-contract rules.
SHIPPED_FOLDERS = ("catalogue", "create_contract_scripts")
FILE_MAP_SCRIPTS = {"dsa.py", "ontology_build.py", "ontology_mapping.py", "snapshot_store.py", "selection.py",
                    "selection_trace.py", "create_contract_rules.py"}
SCRIPT_LINE_LIMIT = 500
FORBIDDEN_IMPORTS = ("openai", "anthropic", "langchain", "langgraph", "langsmith", "litellm", "cohere", "mistralai",
                     "google.generativeai", "ollama", "requests", "httpx", "aiohttp", "urllib3", "urllib.request",
                     "http.client", "socket", "neo4j", "kuzu", "gremlin_python", "pyTigerGraph")
# icacls specific rights, not (W): generic write also denies SYNCHRONIZE, which breaks reading.
DENY_WRITES = "(OI)(CI)(WD,AD,WA,WEA,DC,DE)"


def git(*arguments):
    return subprocess.run(["git", "-C", str(TOOL_DIR), *arguments], capture_output=True, text=True, encoding="utf-8")


def skill_sentences():
    text = SKILL.read_text(encoding="utf-8")
    return text, [s for s in re.split(r"(?<=[.!?:])\s+|\n", text) if s.strip()]


def any_sentence(*patterns):
    _, sentences = skill_sentences()
    return any(all(re.search(p, s, re.IGNORECASE) for p in patterns) for s in sentences)


@pytest.mark.parametrize("command", ["classes", "patterns", "select", "check-record"])
def test_sc1_the_skill_names_each_process_command(command):
    text, _ = skill_sentences()
    assert re.search(rf"dsa\.py\"?\s+{command}\b", text)  # the path may be quoted


@pytest.mark.parametrize(
    "role", ["adversarial audit", "kg concept judge", "kg library judge", "kg helper", "pragmatist", "design judge", "final judge"]
)
def test_sc1_the_skill_names_each_role(role):
    text, _ = skill_sentences()
    assert role in text.lower()


def test_sc1_the_skill_gives_no_find_command():
    text, _ = skill_sentences()
    assert not re.search(r"dsa\.py\"?\s+find\b", text)


def test_sc1_the_skill_tells_the_agent_to_choose_patterns():
    assert any_sentence(r"\b(choose|pick)\b", r"\bpatterns?\b")


def test_sc1_the_skill_tells_the_agent_to_add_denials():
    text, _ = skill_sentences()
    assert "assumptions_denied" in text
    assert any_sentence(r"\bden(y|ies|ial|ials|ied)\b|assumptions_denied", r"\b(add|write|list|put|include)\b")


def test_sc1_the_skill_labels_no_fit_as_a_knowledge_gap():
    assert any_sentence(r"\bknowledge.gap\b", r"\bfit\b")


def test_sc1_the_skill_names_the_venv_interpreter_and_setup_and_build_prerequisites():
    """CC-12 CP4."""
    text, _ = skill_sentences()
    assert ".venv/Scripts/python.exe" in text  # Windows venv layout
    assert ".venv/bin/python" in text  # macOS and Linux venv layout
    assert "requirements.txt" in text
    assert re.search(r"dsa\.py\"?\s+build\b", text)


def copy_tool(destination):
    """The scripts and what they read by default, never `snapshot/`, `.venv/` or caches."""
    for script in TOOL_DIR.glob("*.py"):
        shutil.copy2(script, destination)
    for folder in SHIPPED_FOLDERS:
        shutil.copytree(TOOL_DIR / folder, destination / folder, ignore=shutil.ignore_patterns("__pycache__"))


def test_sc1_a_default_root_build_serves_find_with_no_path_flags(tmp_path):
    """Plan task 37: the skill's bare commands work. A copy keeps the real `snapshot/` folder untouched."""
    copy_tool(tmp_path)

    def bare(*arguments):
        return subprocess.run([sys.executable, str(tmp_path / "dsa.py"), *arguments], capture_output=True, text=True,
                              encoding="utf-8", cwd=tmp_path)

    assert bare("build").returncode == 0
    assert (tmp_path / "snapshot" / "current").is_file()
    found = bare("find", "--text", "shortest path")
    assert found.returncode == 0
    assert json.loads(found.stdout)["outcome"] == "hits"


def test_sc2_each_script_is_within_the_line_limit():
    scripts = {path.name: len(path.read_text(encoding="utf-8").splitlines()) for path in TOOL_DIR.glob("*.py")}
    assert FILE_MAP_SCRIPTS <= set(scripts)
    assert not {name: lines for name, lines in scripts.items() if lines > SCRIPT_LINE_LIMIT}


def inside_a_git_checkout():
    done = git("rev-parse", "--is-inside-work-tree")
    return done.returncode == 0 and done.stdout.strip() == "true"


# `.gitignore` acts only inside a checkout; an installed copy of the skill usually is not one.
needs_git_checkout = pytest.mark.skipif(not inside_a_git_checkout(), reason="the tool is not inside a git checkout")


@needs_git_checkout
@pytest.mark.parametrize("path", ["snapshot/any.parquet", ".venv/pyvenv.cfg"])
def test_sc3_snapshots_and_the_venv_are_ignored(path):
    assert git("check-ignore", "-q", path).returncode == 0, path


@needs_git_checkout
def test_sc3_git_check_ignore_tells_an_unignored_path_apart():
    assert git("check-ignore", "-q", "dsa.py").returncode == 1


def test_sc3_requirements_pin_each_dependency_exactly():
    lines = (TOOL_DIR / "requirements.txt").read_text(encoding="utf-8").splitlines()
    for package in ("pyarrow", "duckdb", "pytest"):
        assert [line for line in lines if re.fullmatch(rf"{package}==\d[\w.]*", line.strip())], package


def denied_writes(root):
    """Enforce read-only for real: on Windows an NTFS deny entry, since the read-only attribute on a folder
    does not stop file creation there (plan task 44). Elsewhere, mode bits. Returns the undo."""
    if os.name == "nt":
        user = os.environ["USERNAME"]
        subprocess.run(["icacls", str(root), "/deny", f"{user}:{DENY_WRITES}"], check=True, capture_output=True)
        return lambda: subprocess.run(["icacls", str(root), "/remove:d", user], check=True, capture_output=True)
    for path in [root, *root.rglob("*")]:
        path.chmod(path.stat().st_mode & ~(stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))
    return lambda: [path.chmod(path.stat().st_mode | stat.S_IWUSR) for path in [root, *root.rglob("*")]]


def assert_writes_are_refused(root):
    """Without this control, a deny entry that failed to apply would leave the check proving nothing."""
    folder = root / (root / "current").read_text(encoding="utf-8").strip()
    for attempt in (lambda: (root / "probe").write_text("x"), lambda: (folder / "probe").write_text("x"),
                    lambda: (root / "current").write_text("x"), lambda: (root / "probe_dir").mkdir()):
        with pytest.raises(PermissionError):
            attempt()


def tree_state(root):
    """Every path under a root with its modification time and content hash: "no file written" is equality."""
    return {path.relative_to(root).as_posix(): (path.stat().st_mtime_ns,
                                                hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else "folder")
            for path in sorted(root.rglob("*"))}


def test_sc6_select_under_a_read_only_root_succeeds_and_writes_no_file(real_root, tmp_path):
    root = tmp_path / "read_only"
    shutil.copytree(real_root, root)
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    inputs = tmp_path / "inputs"
    inputs.mkdir()
    catalogue = shutil.copy2(REAL, inputs / "catalogue.json")
    request = inputs / "request.json"
    request.write_text(json.dumps(request_for(problem=SSSP_NONNEG)), encoding="utf-8")
    # A fresh copy of the scripts: `real_root`'s build may already have left bytecode beside the originals.
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    copy_tool(scripts)
    watched = [root, scratch, inputs, scripts]
    restore = denied_writes(root)
    try:
        assert_writes_are_refused(root)
        before = [tree_state(path) for path in watched]
        done = subprocess.run([sys.executable, str(scripts / "dsa.py"), "select", "--request", str(request),
                               "--catalogue", str(catalogue), "--snapshot-root", str(root)], capture_output=True,
                              text=True, encoding="utf-8", cwd=scratch,
                              env={**os.environ, "TEMP": str(scratch), "TMP": str(scratch), "TMPDIR": str(scratch)})
        after = [tree_state(path) for path in watched]
    finally:
        restore()
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["outcome"] == "trace"
    assert after == before


def imported_names(source):
    """Module names in `import`, `from` and constant `import_module` or `__import__` calls, nested ones included."""
    names = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            names |= {node.module, *(f"{node.module}.{alias.name}" for alias in node.names)}
        elif isinstance(node, ast.Call) and getattr(node.func, "attr", getattr(node.func, "id", "")) in (
                "import_module", "__import__") and node.args and isinstance(node.args[0], ast.Constant):
            names.add(str(node.args[0].value))
    return names


def test_sc6_no_tool_script_imports_an_llm_http_or_graph_database_client():
    scripts = list(TOOL_DIR.glob("*.py"))
    assert FILE_MAP_SCRIPTS <= {path.name for path in scripts}
    found = {path.name: name for path in scripts for name in imported_names(path.read_text(encoding="utf-8"))
             if any(name == bad or name.startswith((bad + ".", bad + "_")) for bad in FORBIDDEN_IMPORTS)}
    assert found == {}


def publish_calls():
    tree = ast.parse((TOOL_DIR / "snapshot_store.py").read_text(encoding="utf-8"))
    publish = next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == "publish")
    return [node for node in ast.walk(publish) if isinstance(node, ast.Call)]


def test_sc7_publish_replaces_current_with_os_replace():
    assert [call for call in publish_calls() if ast.unparse(call.func) == "os.replace" and len(call.args) == 2
            and "current" in ast.unparse(call.args[1]).lower()]


def test_sc7_publish_never_writes_current_directly():
    direct = [ast.unparse(call) for call in publish_calls() if "current" in ast.unparse(call).lower()
              and ast.unparse(call.func) != "os.replace"
              and re.search(r"write_text|write_bytes|open|move|rename|copy", ast.unparse(call.func))]
    assert direct == []
