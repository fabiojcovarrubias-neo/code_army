"""INTENT: map catalogue records to ontology rows. Pure: no file, clock or network.

OWNS: required-field and vocabulary rules, the rejection cascade, pattern splits, row contents.
INPUTS: a catalogue that passed `ontology_build`'s shape and referential checks.
OUTPUTS: (tables, report): rows per table in `snapshot_store.TABLE_COLUMNS`; `{"records": [...]}`.
INVARIANTS: every class, problem, entry and library is in a table or in the report; a record's
    `catalogue_record_json` is the whole record; a property the catalogue lacks is `UNKNOWN`.
EXCLUDES: repairing a record by guessing; validating or writing the snapshot.
SOURCE_OF_TRUTH: dsa_selection_contract B-1, B-3, B-13 to B-16, B-18, EDGE-1, EDGE-7, EDGE-9.
"""

import re

from snapshot_store import ARTIFACTS, BP, BP_C, C_A, CONCEPTS, PC, PC_BP, TABLE_COLUMNS, UNKNOWN, USES, canonical_json

KIND_TO_CONCEPT_TYPE = {
    "algorithm": "ALGORITHM",
    "data_structure": "DATA_STRUCTURE",
    "technique": "TECHNIQUE",
    "paradigm": "PARADIGM",
}
AGENTIC_CLASSES = {"agent_control", "agent_infrastructure", "agent_memory", "llm_program_optimization", "retrieval_rag"}
SUPPORT_MODES = {
    "exact": "EXACT",
    "approx_factor": "APPROXIMATE",
    "approx_scheme": "APPROXIMATE",
    "probabilistic_answer": "APPROXIMATE",
    "heuristic": "HEURISTIC",
    "not_applicable": "NOT_APPLICABLE",
}
# The catalogue's own values, which is what B-18 extends the ontology's vocabularies with.
ENTRY_VOCABULARIES = {
    "kind": set(KIND_TO_CONCEPT_TYPE),
    "exactness": set(SUPPORT_MODES),
    "determinism": {"deterministic", "nondeterministic_scheduling", "monte_carlo", "las_vegas", "stochastic_model"},
    "modes": {
        "offline",
        "online",
        "streaming",
        "parallel",
        "distributed",
        "concurrent",
        "fully_dynamic",
        "incremental",
        "decremental",
        "external_memory",
        "persistent",
        "retroactive",
    },
}
STREAMING_MODES = {"streaming", "online"}
SECTIONS = {"class": "classes", "entry": "entries"}


def _row(table, **known):
    return {column: UNKNOWN for column in TABLE_COLUMNS[table]} | known


def _json_or_unknown(value):
    return UNKNOWN if value is None else canonical_json(value)


def _text(value):
    return value if value and isinstance(value, str) else UNKNOWN


def _class_row(record, entries, operations):
    recorded = {
        cost["operation"]
        for entry in entries
        if entry["problem_class"] == record["id"]
        for cost in entry.get("costs") or []
        if cost.get("operation")
    }
    return _row(
        PC,
        problem_class_id=record["id"],
        name=record["label"],
        description=_text(record.get("scope")),
        operations_json=canonical_json(operations.get(record["id"]) or {}),
        recorded_operations_json=canonical_json(sorted(recorded)),
    )


def _pattern_row(pattern_id, name, description, problem_id, aliases):
    return _row(
        BP,
        behavioral_pattern_id=pattern_id,
        name=name,
        description=description,
        problem_id=problem_id,
        aliases_json=canonical_json(aliases),
    )


def _claims(entry, field):
    """B-14: catalogue claims name no source, so each is marked unverified. Absent stays UNKNOWN."""
    claims = entry.get(field)
    return _json_or_unknown(
        None if claims is None else [{"claim": claim, "verification": "unverified"} for claim in claims]
    )


def _costs(entry, measure):
    costs = entry.get("costs")
    return _json_or_unknown(None if costs is None else [cost for cost in costs if cost.get("measure") == measure])


def _concept_row(entry):
    agentic = entry["problem_class"] in AGENTIC_CLASSES
    return _row(
        CONCEPTS,
        dsa_concept_id=entry["id"],
        name=entry["name"],
        concept_type="AGENTIC_METHOD" if agentic else KIND_TO_CONCEPT_TYPE[entry["kind"]],
        description=_text(entry.get("summary")),
        preconditions_json=_json_or_unknown(entry.get("preconditions")),
        time_complexity_json=_costs(entry, "time"),
        space_complexity_json=_costs(entry, "space"),
        anti_patterns_json=_json_or_unknown(entry.get("when_not_to_use")),
        capabilities_json=_json_or_unknown(entry.get("characteristics")),
        evidence_ids_json=_json_or_unknown(entry.get("references")),
        catalogue_record_json=canonical_json(entry),
        strengths_catalog=_claims(entry, "strengths"),
        weaknesses_catalog=_claims(entry, "weaknesses"),
        strengths_repo="[]",
        weaknesses_repo="[]",
    )


def _artifact_row(library_id, record):
    return _row(
        ARTIFACTS,
        software_artifact_id=library_id,
        name=record["name"],
        repository_url=_text(record.get("repo_url")),
        documentation_url=_text(record.get("docs_url")),
        last_verified_at=_text(record.get("verified_at")),
        catalogue_record_json=canonical_json(record),
        url_verification_status="unchecked",
    )


def _applicability(entry, support_mode):
    if support_mode == "NOT_APPLICABLE":
        return "not_applicable"
    return "conditional" if entry.get("assumptions") or entry.get("preconditions") else "unknown"


def _support_row(pattern_id, entry):
    support_mode = SUPPORT_MODES.get(entry.get("exactness"), UNKNOWN)
    return _row(
        BP_C,
        behavioral_pattern_id=pattern_id,
        dsa_concept_id=entry["id"],
        support_mode=support_mode,
        modes_json=_json_or_unknown(entry.get("modes")),
        applicability_status=_applicability(entry, support_mode),
        preconditions_json=_json_or_unknown(entry.get("preconditions")),
        limitations_json=_json_or_unknown(entry.get("when_not_to_use")),
        complexity_profile_json=_json_or_unknown(entry.get("costs")),
        evidence_ids_json=_json_or_unknown(entry.get("references")),
        source_updated_at=_text(entry.get("verified_at")),
    )


def _is_rejected_list(items):
    return isinstance(items, (list, type(None))) and all(
        isinstance(item, dict) and isinstance(item.get("library"), (str, type(None))) for item in items or []
    )


def _artifact_links(entry, library_ids):
    """{library: (status, reason)} for one entry; a `rejected` item overrides an ordinary link."""
    links = {
        item["library_id"]: ("ORDINARY", None)
        for section in ("implementations", "native_implementations")
        for item in entry.get(section) or []
    }
    # A malformed list still reports its readable items as edges touching the rejected record (EDGE-7).
    listed = entry.get("rejected")
    rejected_items = [
        item for item in (listed if isinstance(listed, list) else [])
        if isinstance(item, dict) and isinstance(item.get("library"), str)
    ]
    links |= {item.get("library"): ("REJECTED", _text(item.get("reason"))) for item in rejected_items}
    return {library: link for library, link in links.items() if library in library_ids}


def _uses(entry):
    return (entry.get("relations") or {}).get("uses") or []


def _missing(record, fields):
    return next(
        (f"missing_field:{field}" for field in fields if not (record.get(field) and isinstance(record[field], str))),
        None,
    )


def _class_defect(_id, record, _alive):
    return _missing(record, ("id", "label"))


def _problem_defect(_id, record, alive):
    missing = _missing(record, ("class", "definition"))
    return missing or (None if record["class"] in alive["class"] else f"rejected_class:{record['class']}")


def _malformed_field(record):
    """B-3: a field mapping reads as a list, holding anything else, cannot be mapped."""
    for field in ("modes", "strengths", "weaknesses", "costs", "aliases", "assumptions", "preconditions"):
        if not isinstance(record.get(field), (list, type(None))):
            return f"malformed_field:{field}"
    if not isinstance(record.get("characteristics"), (dict, type(None))):
        return "malformed_field:characteristics"
    if not _is_rejected_list(record.get("rejected")):
        return "malformed_field:rejected"
    if None in (record.get("modes") or []):
        return "out_of_vocabulary:modes"
    for cost in record.get("costs") or []:
        if not (isinstance(cost, dict) and isinstance(cost.get("operation"), (str, type(None)))):
            return "malformed_field:costs"
    return None


def _is_text_list(items):
    return isinstance(items, list) and all(isinstance(item, str) for item in items)


def _non_text_item(record):
    """B-3: an alias or assumption term that is not text cannot be mapped."""
    for field in ("aliases", "assumptions"):
        if not _is_text_list(record.get(field) or []):
            return f"malformed_field:{field}"
    return None


def _out_of_vocabulary(record):
    for field, allowed in ENTRY_VOCABULARIES.items():
        values = record.get(field) if field == "modes" else [record.get(field)]
        if any(value is not None and (not isinstance(value, str) or value not in allowed) for value in values or []):
            return f"out_of_vocabulary:{field}"
    return None


def _rejected_home(record, alive):
    home = record["problem_class"]
    return None if home in alive["class"] else f"rejected_class:{home}"


def _entry_defect(_id, record, alive):
    return (
        _missing(record, ("id", "name", "kind", "problem_class"))
        or _malformed_field(record)
        or _non_text_item(record)
        or _out_of_vocabulary(record)
        or _rejected_home(record, alive)
    )


def _is_operation(operation):
    """`aliases` is required: `find` reads it from every operation of every class."""
    return isinstance(operation, dict) and _is_text_list(operation.get("aliases"))


def _are_operations(class_operations):
    """Null reads as absent, as for an entry's list fields; a class need not declare operations."""
    if class_operations is None:
        return True
    return isinstance(class_operations, dict) and all(map(_is_operation, class_operations.values()))


def _classes_with_malformed_operations(class_records, operations):
    """{position: reason}, seeding the cascade: operations are in `vocab`, not on the class."""
    return {
        position: "malformed_field:operations"
        for position, (class_id, _) in enumerate(class_records)
        if not _are_operations(operations.get(class_id))
    }


def _library_defect(library_id, record, alive):
    return _missing(record, ("id", "name", "ecosystem")) or (None if library_id in alive["linked"] else "no_link")


DEFECT_RULES = {"class": _class_defect, "problem": _problem_defect, "entry": _entry_defect, "library": _library_defect}


def _survivors(records, rejected, kind):
    return [pair for position, pair in enumerate(records[kind]) if position not in rejected[kind]]


def _alive(records, rejected):
    alive = {kind: dict(_survivors(records, rejected, kind)) for kind in records}
    library_ids = dict(records["library"])
    alive["linked"] = {library for entry in alive["entry"].values() for library in _artifact_links(entry, library_ids)}
    return alive


def _cascade(records, operations):
    """{kind: {position: reason}}, repeated until stable so a rejection reaches what relied on it (EDGE-7).

    Positions, not ids, so that a duplicate id with one bad record still reaches validation.
    """
    rejected = {kind: {} for kind in records}
    rejected["class"] = _classes_with_malformed_operations(records["class"], operations)
    while True:
        count_before = sum(map(len, rejected.values()))
        for kind, defect_of in DEFECT_RULES.items():
            alive = _alive(records, rejected)
            for position, (record_id, record) in enumerate(records[kind]):
                reason = None if position in rejected[kind] else defect_of(record_id, record, alive)
                if reason:
                    rejected[kind][position] = reason
        if sum(map(len, rejected.values())) == count_before:
            return rejected


def _edge(table, source, target):
    return {"table": table, "from": source, "to": target}


def _class_edges(class_id, _record, records):
    own_patterns = [
        f"{entry_id}:behaviour"
        for entry_id, entry in records["entry"]
        if entry.get("problem_class") == class_id and not entry.get("solves")
    ]
    problems = [problem_id for problem_id, problem in records["problem"] if problem.get("class") == class_id]
    return [_edge(PC_BP, class_id, pattern) for pattern in problems + own_patterns]


def _problem_edges(problem_id, record, records):
    solvers = [entry_id for entry_id, entry in records["entry"] if problem_id in (entry.get("solves") or [])]
    return [_edge(PC_BP, record.get("class"), problem_id)] + [_edge(BP_C, problem_id, entry_id) for entry_id in solvers]


def _entry_edges(entry_id, record, records):
    patterns = record.get("solves") or [f"{entry_id}:behaviour"]
    users = [other for other, entry in records["entry"] if entry_id in _uses(entry)]
    return (
        [_edge(BP_C, pattern, entry_id) for pattern in patterns]
        + [_edge(C_A, entry_id, library) for library in _artifact_links(record, dict(records["library"]))]
        + [_edge(USES, entry_id, used) for used in _uses(record)]
        + [_edge(USES, user, entry_id) for user in users]
    )


def _library_edges(library_id, _record, records):
    return [
        _edge(C_A, entry_id, library_id)
        for entry_id, entry in records["entry"]
        if library_id in _artifact_links(entry, {library_id})
    ]


EDGE_RULES = {"class": _class_edges, "problem": _problem_edges, "entry": _entry_edges, "library": _library_edges}


def _report_row(kind, position, reason, records):
    record_id, record = records[kind][position]
    row = {"kind": kind, "id": record_id, "reason": reason}
    if record_id:
        return row | {"edges": EDGE_RULES[kind](record_id, record, records)}
    # A record with no id can only be named by where it sits, and no edge can name it.
    return row | {"edges": [], "section": SECTIONS.get(kind, kind), "position": position}


def _is_neutral(entry):
    """`not_applicable` or absent exactness: joins every family and causes no split (B-16, plan Task 12)."""
    return SUPPORT_MODES.get(entry.get("exactness"), "NOT_APPLICABLE") == "NOT_APPLICABLE"


def _families(entries):
    """B-15: split on exactness only when both families have a member."""
    neutral = [entry for entry in entries if _is_neutral(entry)]
    exact = [entry for entry in entries if entry.get("exactness") == "exact"]
    approximate = [entry for entry in entries if not _is_neutral(entry) and entry.get("exactness") != "exact"]
    if not (exact and approximate):
        return {"": entries}
    return {":exact": exact + neutral, ":approximate": approximate + neutral}


def _mode_groups(entries):
    """B-16: split when one concept is streaming and another offline; a lone dual-mode concept does not."""
    streaming = {entry["id"] for entry in entries if STREAMING_MODES & set(entry.get("modes") or [])}
    offline = {entry["id"] for entry in entries if "offline" in (entry.get("modes") or [])}
    deciding = {entry["id"] for entry in entries if not _is_neutral(entry)}
    if not (streaming & deciding and offline & deciding and len((streaming | offline) & deciding) > 1):
        return {"": entries}
    return {
        ":streaming": [entry for entry in entries if entry["id"] in streaming],
        ":batch": [entry for entry in entries if entry["id"] in offline or entry["id"] not in streaming],
    }


def _split_problem(entries):
    """{pattern id suffix: member concepts}, exactness first, then mode within each family (CQ-23.2)."""
    return {
        family + mode: members
        for family, in_family in _families(entries).items()
        for mode, members in _mode_groups(in_family).items()
    }


def _add_pattern(tables, pattern_row, class_id, members):
    pattern_id = pattern_row["behavioral_pattern_id"]
    tables[BP].append(pattern_row)
    tables[PC_BP].append(_row(PC_BP, problem_class_id=class_id, behavioral_pattern_id=pattern_id))
    tables[BP_C] += [_support_row(pattern_id, entry) for entry in members]


def _add_problem_patterns(tables, problems, entries):
    for problem_id, problem in problems.items():
        solvers = [entry for entry in entries if problem_id in (entry.get("solves") or [])]
        for suffix, members in _split_problem(solvers).items():
            name = re.sub(r"[-_:]+", " ", problem_id + suffix)
            row = _pattern_row(problem_id + suffix, name, problem["definition"], problem_id, [])
            _add_pattern(tables, row, problem["class"], members)


def _add_own_patterns(tables, problems, entries):
    """EDGE-9: a concept left with no problem gets its own pattern, so every concept connects."""
    for entry in entries:
        if not problems.keys() & set(entry.get("solves") or []):
            description = f"{_text(entry.get('inputs'))} -> {_text(entry.get('outputs'))}"
            row = _pattern_row(f"{entry['id']}:behaviour", entry["name"], description, None, entry.get("aliases") or [])
            _add_pattern(tables, row, entry["problem_class"], [entry])


def _add_links(tables, entries, libraries):
    published = {entry["id"] for entry in entries}
    for entry in entries:
        tables[C_A] += [
            _row(C_A, dsa_concept_id=entry["id"], software_artifact_id=library, status=status, reason=reason)
            for library, (status, reason) in _artifact_links(entry, libraries).items()
        ]
        tables[USES] += [
            _row(USES, dsa_concept_id=entry["id"], used_dsa_concept_id=used)
            for used in dict.fromkeys(_uses(entry))
            if used in published
        ]


def _stamp_record_version(tables, version):
    for row in (row for rows in tables.values() for row in rows if "record_version" in row):
        row["record_version"] = version


def _as_object(record):
    """A non-object record holds no field, so the required-field rule reports it (EDGE-7)."""
    return record if isinstance(record, dict) else {}


def _listed_record(record):
    record = _as_object(record)
    record_id = record.get("id")
    return (record_id if isinstance(record_id, str) else None, record)


def map_catalogue(catalogue):
    """Return (tables, report); see the module intent."""
    records = {
        "class": [_listed_record(record) for record in catalogue["classes"]],
        "problem": [(key, _as_object(record)) for key, record in catalogue["vocab"]["problems"].items()],
        "entry": [_listed_record(record) for record in catalogue["entries"]],
        "library": [(key, _as_object(record)) for key, record in catalogue["libraries"].items()],
    }
    operations = catalogue["vocab"].get("operations") or {}
    rejected = _cascade(records, operations)
    entries = [entry for _, entry in _survivors(records, rejected, "entry")]
    libraries = dict(_survivors(records, rejected, "library"))
    problems = dict(_survivors(records, rejected, "problem"))
    tables = {name: [] for name in TABLE_COLUMNS}
    tables[PC] = [_class_row(record, entries, operations) for _, record in _survivors(records, rejected, "class")]
    tables[CONCEPTS] = [_concept_row(entry) for entry in entries]
    tables[ARTIFACTS] = [_artifact_row(key, record) for key, record in libraries.items()]
    _add_problem_patterns(tables, problems, entries)
    _add_own_patterns(tables, problems, entries)
    _add_links(tables, entries, libraries)
    _stamp_record_version(tables, str(catalogue.get("schema_version", UNKNOWN)))
    return tables, {
        "records": [
            _report_row(kind, position, reason, records)
            for kind, reasons in rejected.items()
            for position, reason in sorted(reasons.items())
        ]
    }
