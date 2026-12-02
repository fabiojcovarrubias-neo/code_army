"""CC-8 rows T-33, T-34 (B-4, EDGE-15): the closed lists an agent classifies against (seam S-4).

Expected values come from the raw catalogue and the contract, never from tool output.
"""
from conftest import run

GRAPH_PATHS = "graph_paths"
NONNEG = "sssp-nonneg-weights"
GENERAL = "sssp-general-weights"


def test_t33_classes_lists_every_catalogue_class(real_root, real_catalogue):
    code, out = run("classes", "--snapshot-root", real_root)
    assert (code, out["outcome"]) == (0, "classes")
    listed = {row["id"]: row for row in out["classes"]}
    assert set(listed) == {row["id"] for row in real_catalogue["classes"]}
    assert {"id", "name", "description", "operations"} <= set(listed[GRAPH_PATHS])
    assert listed[GRAPH_PATHS]["name"]


def test_t33_a_changed_catalogue_gives_the_stale_warning(real_root, catalogue_copy):
    changed = catalogue_copy(lambda data: data.update(schema_note="changed"))
    code, out = run("classes", "--snapshot-root", real_root, "--catalogue", changed)
    assert code == 0
    assert any(warning.startswith("stale_snapshot") for warning in out["warnings"])


def test_t34_patterns_returns_exactly_the_class_patterns(real_root, real_catalogue):
    code, out = run("patterns", "--class", GRAPH_PATHS, "--snapshot-root", real_root)
    assert (code, out["outcome"]) == (0, "patterns")
    listed = {row["id"]: row for row in out["patterns"]}
    catalogue_problems = {
        problem for problem, record in real_catalogue["vocab"]["problems"].items() if record["class"] == GRAPH_PATHS
    }
    assert {pattern.split(":")[0] for pattern in listed} >= catalogue_problems
    assert NONNEG in listed
    assert all(row["class"] == GRAPH_PATHS for row in listed.values())
    assert "nonneg_weights" in listed[GENERAL]["assumption_terms"]
    assert {"id", "definition", "class", "operations", "assumption_terms"} <= set(listed[NONNEG])


def test_t34_an_unknown_class_is_a_typed_error_not_a_gap(real_root):
    code, out = run("patterns", "--class", "no_such_class", "--snapshot-root", real_root)
    assert (code, out["outcome"], out["condition"]) == (2, "request_error", "unknown_class")
    assert "patterns" not in out


def test_t34_a_missing_snapshot_is_a_snapshot_error(tmp_path):
    for arguments in (("classes",), ("patterns", "--class", GRAPH_PATHS)):
        code, out = run(*arguments, "--snapshot-root", tmp_path / "absent")
        assert (code, out["outcome"]) == (2, "snapshot_error")
