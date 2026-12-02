"""CC-8 Mutant review M-1 to M-5, and the wrong variants of the guard rows T-4, T-12, T-13, T-16, T-25, T-29.

Each test copies the tool, patches one production symbol, and requires its named killing test to fail
by assertion in that copy, having reached the patched line. An unpatched copy must pass the same tests.

Guard tests are named `test_gvar_` with no row number, since the claims select with `-k t13` and the like.
"""
import ast
import os
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from collections import namedtuple
from pathlib import Path

TOOL_DIR = Path(__file__).resolve().parents[1]
# The interpreter running this suite has the pinned requirements, on any OS.
SUITE_PYTHON = Path(sys.executable)
# Copies run many subprocesses over deep temp trees; on Windows keep the path short (MAX_PATH),
# by setting DSA_TEST_TEMP to a short folder if the system temp folder is deep.
SHORT_ROOT = Path(os.environ.get("DSA_TEST_TEMP") or tempfile.gettempdir())
NOT_COPIED = shutil.ignore_patterns(".venv", "snapshot", "__pycache__", ".pytest_cache", ".ruff_cache", ".build-*")
RUN_TIMEOUT_SECONDS = 600
PYTEST_FAILED_EXIT = 1

# Runs in the patched subprocess: leaves a file only if control passes through the mutated line.
REACHED = '__import__("pathlib").Path(__import__("os").environ["DSA_MUTANT_REACHED"]).touch()'

Patch = namedtuple("Patch", "pattern replacement count")
Variant = namedtuple("Variant", "key module symbol patches test_file test_function must_fail")


def _patch(pattern, *replacement_lines):
    """One replacement expected exactly once; continuation lines take the matched line's indentation."""
    return Patch(pattern, "\n".join(replacement_lines), 1)


M1 = Variant(
    "M-1", "snapshot_store", "publish",
    [_patch(
        "validate_folder(temp_folder)",
        REACHED,
        'Path(snapshot_root).mkdir(exist_ok=True)',
        '(Path(snapshot_root) / "current").write_text(catalogue_hash, encoding="utf-8")',
        "validate_folder(temp_folder)",
    )],
    "test_build_publish.py", "test_t05_broken_catalogue_exits_1_and_changes_nothing", ["duplicate_entry_id"],
)
M2 = Variant(
    "M-2", "selection", "assumption_outcome",
    [_patch(
        'return SATISFIED if term in (request.get("assumptions_guaranteed") or []) else UNRESOLVED',
        'if term not in (request.get("assumptions_guaranteed") or []):',
        f"    {REACHED}",
        "return SATISFIED",
    )],
    "test_select_walk.py", "test_t14_an_unmentioned_assumption_leaves_dijkstra_a_candidate_marked_unresolved", [None],
)
M3 = Variant(
    "M-3", "create_contract_rules", "cost_outcome",
    [_patch(
        "decidable = [cost for cost in readable if _is_decidable(cost, bound, operation, relations)]",
        REACHED,
        "decidable = readable",
    )],
    "test_select_unresolved.py", "test_t17_a_bound_with_no_decidable_record_stays_a_candidate_with_it_unresolved",
    ["proof-wrong-case"],
)
M4 = Variant(
    "M-4", "create_contract_rules", "usable_implementation",
    # The filter now sits behind `_offers_in_form`; these two calls are where this symbol applies it.
    [
        _patch("readable = {", REACHED, "readable = {"),
        _patch(
            '_offers_in_form(entry, "implementations", _is_readable_implementation, artifacts)',
            '[record for record in _records(entry, "implementations") if _is_readable_implementation(record)]',
        ),
        _patch(
            '_offers_in_form(entry, "native_implementations", _is_readable_native, artifacts)',
            '[record for record in _records(entry, "native_implementations") if _is_readable_native(record)]',
        ),
    ],
    "test_select_libraries.py", "test_t26_a_concept_with_no_usable_library_stays_flagged_with_natives_listed",
    ["reject-only"],
)
M5 = Variant(
    "M-5", "snapshot_store", "logical_hash",
    # `logical_hash` receives no manifest, and `_manifest_defects` recomputes it during the same build,
    # so the clock is held for the process: the build's own timestamp enters while validation still passes.
    [_patch(
        "digest = hashlib.sha256()",
        "digest = hashlib.sha256()",
        REACHED,
        'digest.update(globals().setdefault("_BUILD_CLOCK", __import__("time").time_ns()).__str__().encode("utf-8"))',
    )],
    "test_build.py", "test_t02_equal_logical_hash_and_differing_timestamps", [None],
)
GUARD_LIBRARIES = Variant(
    "T-4-guard", "ontology_mapping", "_alive",
    # The plan names `map_catalogue`; the re-check lives in `_alive`, which `_cascade` calls each pass.
    [_patch(
        'alive["linked"] = {library for entry in alive["entry"].values() for library in _artifact_links(entry, library_ids)}',
        REACHED,
        'alive["linked"] = {library for _, entry in records["entry"] for library in _artifact_links(entry, library_ids)}',
    )],
    "test_build.py", "test_t04_class_with_no_label_cascades_and_no_published_row_names_it", [None],
)
GUARD_FIND = Variant(
    "T-12-guard", "selection", "find",
    [_patch(
        "hits = _hits(patterns, folder) if patterns else []",
        "if not patterns:",
        f"    {REACHED}",
        "    patterns = read(folder, PATTERN_ROWS)",
        "hits = _hits(patterns, folder) if patterns else []",
    )],
    "test_find.py", "test_t12_text_with_no_word_in_any_pattern_gives_a_gap_and_no_hits", [None],
)
GUARD_NON_SUPPORT = Variant(
    "T-13-guard", "selection", "_concept_findings",
    # The plan names `selection.select`; the findings are assembled here.
    [_patch(
        'return [*findings, *_assumptions(entry, request), *_preconditions(entry), *_ratings(entry, request.get("weights") or {})]',
        'every = [*findings, *_assumptions(entry, request), *_preconditions(entry), *_ratings(entry, request.get("weights") or {})]',
        'if any(f["outcome"] == VIOLATED and f["constraint"] != NOT_SUPPORTED for f in every):',
        "    return every",
        'if any(f["outcome"] == VIOLATED for f in every):',
        f"    {REACHED}",
        'return [{**f, "outcome": SATISFIED} if f["constraint"] == NOT_SUPPORTED else f for f in every]',
    )],
    "test_select_walk.py", "test_t13_dijkstra_under_general_weights_with_nothing_denied_names_non_support_only", [None],
)
GUARD_CONCEPT_TYPE = Variant(
    "T-16-guard", "selection", "_concrete_choice",
    [_patch(
        "holds = kind in CONCRETE_KINDS and home not in NOT_CONCRETE_CLASSES",
        REACHED,
        'mapping = __import__("ontology_mapping")',
        'concept_type = "AGENTIC_METHOD" if home in mapping.AGENTIC_CLASSES else mapping.KIND_TO_CONCEPT_TYPE[kind]',
        'holds = concept_type in {"ALGORITHM", "DATA_STRUCTURE"}',
    )],
    "test_select_constraints.py",
    "test_t16_an_algorithm_in_agent_control_is_a_candidate_though_its_concept_type_is_agentic", [None],
)
GUARD_SPLIT_ID = Variant(
    "T-25-guard", "selection", "_expanded_patterns",
    [_patch(
        'chosen.update((row["id"], row["problem_class_id"]) for row in matches)',
        "if len(matches) > 1:",
        f"    {REACHED}",
        "    matches = matches[:1]",
        'chosen.update((row["id"], row["problem_class_id"]) for row in matches)',
    )],
    "test_select_walk.py", "test_t25_a_split_id_makes_the_concepts_of_every_split_pattern_candidates",
    ["problem", "patterns"],
)
GUARD_ALL_REJECTED = Variant(
    "T-29-guard", "selection", "_answer",
    # CC-8's guard column is empty for T-29; the wrong variant is the plan's, Task 35.
    [_patch(
        "return _trace(chosen, request, folder, warnings)",
        "answered = _trace(chosen, request, folder, warnings)",
        'if not answered["eligible"]:',
        f"    {REACHED}",
        "    return _knowledge_gap([], request, warnings)",
        "return answered",
    )],
    "test_select_walk.py", "test_t29_every_reached_concept_rejected_is_a_trace_with_no_candidates_not_a_gap", [None],
)
VARIANTS = [
    M1, M2, M3, M4, M5, GUARD_LIBRARIES, GUARD_FIND, GUARD_NON_SUPPORT, GUARD_CONCEPT_TYPE, GUARD_SPLIT_ID,
    GUARD_ALL_REJECTED,
]
_passed_controls = set()


def _copied_tool(holder):
    tool = holder / "t"
    shutil.copytree(TOOL_DIR, tool, ignore=NOT_COPIED)
    return tool


def _node_ids(variants):
    return [f"tests/{variant.test_file}::{variant.test_function}" for variant in variants]


def _run_named_tests(tool, node_ids, reached_marker):
    """Run only the named tests in the copy; return (exit code, {test name: failure or error element or None}, output)."""
    junit = tool.parent / "junit.xml"
    env = {**os.environ, "DSA_MUTANT_REACHED": str(reached_marker), "PYTHONDONTWRITEBYTECODE": "1"}
    completed = subprocess.run(
        [str(SUITE_PYTHON), "-m", "pytest", "-c", "pytest.ini", "-q", "-p", "no:cacheprovider",
         f"--basetemp={tool.parent / 'b'}", f"--junitxml={junit}", *node_ids],
        cwd=tool, env=env, capture_output=True, text=True, encoding="utf-8", timeout=RUN_TIMEOUT_SECONDS,
    )
    output = completed.stdout + completed.stderr
    assert junit.is_file(), f"no test report, so nothing ran: exit {completed.returncode}\n{output}"
    outcomes = {}
    for case in ET.parse(junit).getroot().iter("testcase"):
        problems = [child for child in case if child.tag in ("failure", "error")]
        outcomes[case.get("name")] = problems[0] if problems else None
    return completed.returncode, outcomes, output


def _require_control(variant):
    """Once per test module: an unpatched copy passes every killing test named from that module."""
    if variant.test_file in _passed_controls:
        return
    same_module = [other for other in VARIANTS if other.test_file == variant.test_file]
    holder = Path(tempfile.mkdtemp(prefix="dm", dir=SHORT_ROOT))
    try:
        code, outcomes, output = _run_named_tests(_copied_tool(holder), _node_ids(same_module), holder / "reached")
    finally:
        shutil.rmtree(holder, ignore_errors=True)
    failed = [name for name, problem in outcomes.items() if problem is not None]
    assert code == 0 and outcomes and not failed, f"unpatched control fails {failed}, exit {code}\n{output}"
    _passed_controls.add(variant.test_file)


def _symbol_span(source, symbol):
    """Line span of a module-level function, so a patch cannot land outside the named symbol."""
    found = [node for node in ast.parse(source).body if isinstance(node, ast.FunctionDef) and node.name == symbol]
    assert len(found) == 1, f"production symbol {symbol} not found exactly once"
    return found[0].lineno - 1, found[0].end_lineno


def _patched_body(body, patch):
    count = body.count(patch.pattern)
    assert count == patch.count, f"pattern seen {count} times, expected {patch.count}: {patch.pattern}"
    line_start = body.rfind("\n", 0, body.index(patch.pattern)) + 1
    indent = body[line_start:len(body) - len(body[line_start:].lstrip(" "))]
    return body.replace(patch.pattern, patch.replacement.replace("\n", "\n" + indent)), count


def _apply(variant, tool):
    """str.replace inside the named symbol only; return the number of replacements made."""
    path = tool / f"{variant.module}.py"
    source = path.read_bytes().decode("utf-8")
    first, last = _symbol_span(source, variant.symbol)
    lines = source.splitlines(keepends=True)
    body = "".join(lines[first:last])
    patch_count = 0
    for patch in variant.patches:
        body, count = _patched_body(body, patch)
        patch_count += count
    patched = "".join(lines[:first]) + body + "".join(lines[last:])
    ast.parse(patched)
    path.write_bytes(patched.encode("utf-8"))
    return patch_count


def _require_killed(variant):
    _require_control(variant)
    holder = Path(tempfile.mkdtemp(prefix="dm", dir=SHORT_ROOT))
    reached = holder / "reached"
    try:
        tool = _copied_tool(holder)
        patch_count = _apply(variant, tool)
        code, outcomes, output = _run_named_tests(tool, _node_ids([variant]), reached)
        was_reached = reached.exists()
    finally:
        shutil.rmtree(holder, ignore_errors=True)
    assert code == PYTEST_FAILED_EXIT, f"{variant.key} SURVIVED or broke the run: exit {code}\n{output}"
    assert was_reached, f"{variant.key}: the patched line was never executed\n{output}"
    errors = [name for name, problem in outcomes.items() if problem is not None and problem.tag == "error"]
    assert not errors, f"{variant.key}: setup or collection errors, not a kill: {errors}\n{output}"
    failed = {name: problem for name, problem in outcomes.items() if problem is not None}
    messages = []
    for parameter in variant.must_fail:
        name = variant.test_function + (f"[{parameter}]" if parameter else "")
        assert name in failed, f"{variant.key}: expected {name} to fail; failed: {sorted(failed)}\n{output}"
        message = failed[name].get("message") or ""
        assert message.startswith(("assert", "AssertionError")), f"{variant.key}: {name} failed without an assertion: {message}\n{output}"
        messages.append(message.splitlines()[0][:160])
    print(f"KILLED {variant.key} symbol={variant.module}.{variant.symbol} patches={patch_count} "
          f"killer={variant.test_function} failed={len(failed)}/{len(outcomes)}: {sorted(failed)} because {messages}")


def test_m1_current_updated_before_validation_is_killed():
    _require_killed(M1)


def test_m2_unknown_treated_as_satisfied_is_killed():
    _require_killed(M2)


def test_m3_cost_ok_with_no_decidability_test_is_killed():
    _require_killed(M3)


def test_m4_filter_skipped_is_killed():
    _require_killed(M4)


def test_m5_clock_in_the_hash_is_killed():
    _require_killed(M5)


def test_gvar_libraries_not_rechecked_is_killed():
    _require_killed(GUARD_LIBRARIES)


def test_gvar_find_returns_all_on_no_match_is_killed():
    _require_killed(GUARD_FIND)


def test_gvar_non_support_only_on_rejected_is_killed():
    _require_killed(GUARD_NON_SUPPORT)


def test_gvar_concrete_choice_reads_concept_type_is_killed():
    _require_killed(GUARD_CONCEPT_TYPE)


def test_gvar_split_id_expands_to_first_only_is_killed():
    _require_killed(GUARD_SPLIT_ID)


def test_gvar_all_rejected_is_a_gap_is_killed():
    _require_killed(GUARD_ALL_REJECTED)
