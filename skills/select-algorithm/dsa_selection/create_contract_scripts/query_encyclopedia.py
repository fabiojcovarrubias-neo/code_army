"""Query the algorithm encyclopedia without loading it into an agent's context.

INTENT: Give a coding agent one catalogue entry or library dossier in full, a class's vocabulary, or a
    keyword search, without loading the catalogue into its context.
OWNS: The CLI and its output shapes.
INPUTS / USAGE:
    query_encyclopedia.py classes                          list problem classes
    query_encyclopedia.py problems [--class C]             list problem ids (a component names one)
    query_encyclopedia.py operations [--class C]           canonical operation names per class
        (a cost bound names one), their aliases, and every name the class's records use
    query_encyclopedia.py search "<words>" [--class C]     match names, aliases, summaries
    query_encyclopedia.py show <id> [<id> ...]             full entries
    query_encyclopedia.py library <lib-id> [<lib-id> ...]  library dossiers (developer verdict, fails_when,
        incompatibilities, sources), e.g. pypi:networkx
OUTPUTS: JSON on stdout. Exit 2 on an unknown id.
INVARIANTS: Library verdicts and warnings come from the catalogue records as stored; select-algorithm's tool
    imports `_verdict`, `_warnings` and `_native_line` (dsa_selection create_contract_rules.REQUIRED_NAMES).
SOURCE_OF_TRUTH: references/algorithm-selection.md.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import encyclopedia  # noqa: E402

CONCISE_FIELDS = ("id", "name", "kind", "problem_class", "summary", "determinism", "exactness", "modes", "assumptions")


WARNINGS_PER_LIBRARY = 4  # the shortlist stays short; `library <id>` and `show <id>` give the rest


def _concise(entry: dict, libraries: dict | None = None) -> dict:
    out = {key: entry[key] for key in CONCISE_FIELDS}
    out["costs"] = [f"{c['operation'] or 'all'} {c['measure']} {c['case']} O({c['expr']}) [{c['model']}]" for c in entry["costs"]]
    out["libraries"] = [f"{i['library']} ({i['role']}, {_verdict(i)}): {i['import']}" for i in entry["implementations"]]
    out["native"] = [_native_line(n) for n in entry.get("native_implementations", [])]
    out["warnings"] = {record["library"]: _warnings(record, libraries or {})
                       for record in [*entry["implementations"], *entry.get("native_implementations", [])]}
    if entry.get("rejected"):
        out["rejected"] = [f"{r['library']}: {r['reason']}" for r in entry["rejected"]]
    out["loc_estimate"] = entry["from_scratch"]["loc_estimate"]
    return out


def _verdict(record: dict) -> str:
    assessment = record.get("assessment") or {}
    return assessment.get("verdict", "unassessed") + (", substitute" if assessment.get("substitute") else "")


def _warnings(record: dict, libraries: dict) -> list[str]:
    """When this library fails for this algorithm, then what breaks it in general (incompatibilities)."""
    assessment = record.get("assessment") or {}
    dossier = libraries.get(record.get("library_id"), {})
    lines = [*assessment.get("fails_when", []), *assessment.get("pitfalls", [])]
    lines += [f"{i['with']}: {i['problem']}" for i in dossier.get("incompatibilities", [])]
    return lines[:WARNINGS_PER_LIBRARY]


def _native_line(native: dict) -> str:
    binding = native["python_binding"]
    reach = (f"pip {binding['existing_package']}" if binding["existing_package"]
             else f"wrapper data/{binding['wrapper_dir']} ({binding['mechanism']}, "
                  f"{'built' if binding['build_verified'] else 'build unverified'})" if binding["wrapper_dir"]
             else "no Python binding")
    # The license is shown because copyleft native code (CGAL, TPIE) changes what the repo may ship.
    return (f"{native['language']} {native['library']}=={native['version_checked']} [{native['fit']}, "
            f"{native['license']}]: {reach}")


def operations(book: dict, class_id: str | None) -> dict:
    """Per class: the canonical vocabulary (definition, aliases, how many entries record it) and the
    other names its records use, so a bound is named from the data rather than guessed (M11)."""
    if class_id and class_id not in {c["id"] for c in book["classes"]}:
        raise KeyError(f"unknown class {class_id!r}")
    vocab = book["vocab"].get("operations", {})
    classes = [class_id] if class_id else sorted({e["problem_class"] for e in book["entries"]})
    out = {}
    for problem_class in classes:
        recorded: dict[str, set[str]] = {}
        for entry in book["entries"]:
            if entry["problem_class"] == problem_class:
                for cost in entry["costs"]:
                    if cost["operation"]:
                        recorded.setdefault(cost["operation"], set()).add(entry["id"])
        canonical = {name: {**spec, "recorded_by": len(recorded.get(name, ()))}
                     for name, spec in vocab.get(problem_class, {}).items()}
        out[problem_class] = {"canonical": canonical,
                              "recorded": {name: len(ids) for name, ids in sorted(recorded.items())
                                           if name not in canonical}}
    return out


def search(book: dict, words: str, class_id: str | None) -> list[dict]:
    needles = [w.lower() for w in words.split()]
    hits = []
    for entry in book["entries"]:
        if class_id and class_id not in (entry["problem_class"], *entry["secondary_classes"]):
            continue
        hay = " ".join([entry["id"], entry["name"], *entry["aliases"], entry["summary"], *entry["when_to_use"]]).lower()
        matched = sum(n in hay for n in needles)
        if matched:
            hits.append((matched, entry))
    hits.sort(key=lambda h: (-h[0], h[1]["id"]))
    return [_concise(e, book.get("libraries")) for _, e in hits[:20]]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("classes")
    p_problems = sub.add_parser("problems")
    p_problems.add_argument("--class", dest="class_id")
    p_operations = sub.add_parser("operations")
    p_operations.add_argument("--class", dest="class_id")
    p_search = sub.add_parser("search")
    p_search.add_argument("words")
    p_search.add_argument("--class", dest="class_id")
    p_library = sub.add_parser("library")
    p_library.add_argument("ids", nargs="+", help="library ids such as pypi:networkx, stdlib:heapq, crate:rayon")
    p_show = sub.add_parser("show")
    p_show.add_argument("ids", nargs="+")
    args = parser.parse_args(argv)
    book = encyclopedia.load()
    try:
        if args.command == "classes":
            result: object = book["classes"]
        elif args.command == "problems":
            problems = book["vocab"].get("problems", {})
            result = {pid: p for pid, p in problems.items() if not args.class_id or p.get("class") == args.class_id}
        elif args.command == "operations":
            result = operations(book, args.class_id)
        elif args.command == "search":
            result = search(book, args.words, args.class_id)
        elif args.command == "library":
            libraries = book.get("libraries", {})
            unknown = [i for i in args.ids if i not in libraries]
            if unknown:
                raise KeyError(f"unknown library ids {unknown}")
            result = [libraries[i] for i in args.ids]
        else:
            by_id = encyclopedia.entries_by_id(book)
            unknown = [i for i in args.ids if i not in by_id]
            if unknown:
                raise KeyError(f"unknown ids {unknown}")
            result = [by_id[i] for i in args.ids]
    except (KeyError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
