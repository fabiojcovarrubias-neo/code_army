"""CC-8 find rows T-11 and T-12, driven through the `dsa.py find` command (seam S-2).

Expected values come from B-4, B-9, the hit payload in CC-2 and counts made here from the raw
catalogue or the published tables. The tool's selection code is never imported.
"""
import re

from build_support import BP, PC_BP, added_concept, entry, parsed, published_build
from conftest import REAL, run, table

# CC-2 names the payload in words and CC-12 leaves output key names open, so these are this
# proof's reading of those words.
HIT_FIELDS = {"id", "definition", "class", "operations", "assumption_terms"}
RANKING_TEXT = "Shortest PATH, non-negative weights!"


def find(text, root, catalogue=REAL):
    return run("find", "--text", text, "--catalogue", catalogue, "--snapshot-root", root)


def found(text, root, catalogue=REAL):
    code, out = find(text, root, catalogue)
    assert code == 0
    assert out["outcome"] == "hits"
    return out["hits"]


def hit_ids(hits):
    return [hit["id"] for hit in hits]


def assert_gap(text, root):
    code, out = find(text, root)
    assert code == 0
    assert out["outcome"] == "knowledge_gap"
    assert not out.get("hits")


def words(text):
    """B-4's word rule: lower-cased, split on anything that is not a letter or digit."""
    return set(re.findall(r"[^\W_]+", text.lower()))


def pattern_words(row):
    aliases = parsed(row["aliases_json"]) or []
    return words(" ".join([row["name"], row["description"], *aliases]))


def expected_order(text, root):
    """B-4's ranking counted from the published tables: distinct words descending, then id."""
    asked = words(text)
    scored = [(-len(asked & pattern_words(row)), row["behavioral_pattern_id"]) for row in table(root, BP)]
    return [pattern for score, pattern in sorted(scored) if score < 0]


def operation_aliases(operations):
    """{operation name: aliases} from either a mapping or a list; CC-2 fixes neither shape."""
    if isinstance(operations, dict):
        return {name: value["aliases"] if isinstance(value, dict) else value for name, value in operations.items()}
    return {item["name"]: item["aliases"] for item in operations}


def test_t11_text_hits_and_ranks_the_pattern_matching_most_distinct_words(real_root):
    ids = hit_ids(found(RANKING_TEXT, real_root))
    # sssp-nonneg-weights holds shortest, non, negative, weights; sssp-general-weights lacks non.
    assert ids[0] == "sssp-nonneg-weights"
    assert ids[1] == "sssp-general-weights"


def test_t11_hit_list_equals_a_separate_count_including_the_id_tie_break(real_root):
    expected = expected_order(RANKING_TEXT, real_root)
    assert len(expected) > 2
    assert hit_ids(found(RANKING_TEXT, real_root)) == expected


def test_t11_each_hit_has_its_id_definition_class_operations_and_terms(real_root, real_catalogue):
    hits = found(RANKING_TEXT, real_root)
    rows = {row["behavioral_pattern_id"]: row for row in table(real_root, BP)}
    owner = {row["behavioral_pattern_id"]: row["problem_class_id"] for row in table(real_root, PC_BP)}
    for hit in hits:
        assert HIT_FIELDS <= set(hit), hit["id"]
        assert hit["definition"] == rows[hit["id"]]["description"]
        assert hit["class"] == owner[hit["id"]]
    first = hits[0]
    assert first["definition"] == real_catalogue["vocab"]["problems"]["sssp-nonneg-weights"]["definition"]
    assert first["class"] == "graph_paths"


def test_t11_general_weights_terms_hold_what_dijkstra_brings_through_the_class(real_root, real_catalogue):
    dijkstra = entry(real_catalogue, "dijkstra")
    assert "sssp-general-weights" not in dijkstra["solves"] and "nonneg_weights" in dijkstra["assumptions"]
    hit = next(h for h in found(RANKING_TEXT, real_root) if h["id"] == "sssp-general-weights")
    terms = set(hit["assumption_terms"])
    assert "nonneg_weights" in terms

    # Floor: concepts owned by the class. Ceiling: those plus concepts solving one of its problems.
    problems = {p for p, v in real_catalogue["vocab"]["problems"].items() if v["class"] == "graph_paths"}
    owned, solving = set(), set()
    for raw in real_catalogue["entries"]:
        assumptions = set(raw.get("assumptions") or [])
        if raw["problem_class"] == "graph_paths":
            owned |= assumptions
        if set(raw.get("solves") or []) & problems:
            solving |= assumptions
    assert owned <= terms <= owned | solving


def test_t11_each_hit_lists_its_class_operation_names_with_aliases(real_root, real_catalogue):
    expected = {name: value["aliases"] for name, value in real_catalogue["vocab"]["operations"]["ds_dictionary"].items()}
    hit = next(h for h in found("dictionary", real_root) if h["id"] == "dictionary-static:batch")
    assert hit["class"] == "ds_dictionary"
    listed = operation_aliases(hit["operations"])
    for name, aliases in expected.items():
        assert set(listed[name]) == set(aliases), name


def test_t11_a_substring_of_a_pattern_word_alone_gives_a_gap(real_root):
    assert not [row for row in table(real_root, BP) if "pat" in pattern_words(row)]
    assert [row for row in table(real_root, BP) if "pat" in row["description"]]
    assert_gap("pat", real_root)


def test_t11_a_word_does_not_match_a_longer_word_containing_it(real_root):
    ids = hit_ids(found("weight", real_root))
    assert ids == expected_order("weight", real_root)
    assert "sssp-nonneg-weights" not in ids


def test_t11_stop_words_alone_give_a_gap(real_root):
    assert_gap("the of and", real_root)


def test_t11_family_and_mode_words_reach_split_patterns(tmp_path, catalogue_copy):
    def change(data):
        data["vocab"]["problems"]["t11-p"] = {"class": "graph_paths", "definition": "proof problem"}
        added_concept(data, "t11-stream", "exact", ["streaming"], ["t11-p"])
        added_concept(data, "t11-off", "exact", ["offline"], ["t11-p"])
        added_concept(data, "t11-heur", "heuristic", ["offline"], ["t11-p"])

    catalogue = catalogue_copy(change)
    root = published_build(catalogue, tmp_path / "snapshot")
    split = {"t11-p:exact:streaming", "t11-p:exact:batch", "t11-p:approximate"}
    expected = {"streaming": {"t11-p:exact:streaming"}, "batch": {"t11-p:exact:batch"},
                "approximate": {"t11-p:approximate"},
                "exact": {"t11-p:exact:streaming", "t11-p:exact:batch"}}
    for word, patterns in expected.items():
        assert set(hit_ids(found(word, root, catalogue))) & split == patterns, word


def test_t11_a_pattern_alias_is_searched(tmp_path, catalogue_copy):
    catalogue = catalogue_copy(lambda data: entry(data, "master-theorem")["aliases"].append("zorblatt"))
    root = published_build(catalogue, tmp_path / "snapshot")
    assert hit_ids(found("zorblatt", root, catalogue)) == ["master-theorem:behaviour"]


def test_t12_text_with_no_word_in_any_pattern_gives_a_gap_and_no_hits(real_root):
    text = "teleport quantum"
    assert not [row for row in table(real_root, BP) if words(text) & pattern_words(row)]
    assert_gap(text, real_root)
