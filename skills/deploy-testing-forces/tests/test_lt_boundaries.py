"""Boundary binding on the test source (schema "Boundary binding"): one call's arguments, with one
parametrize row or one @example, must supply a boundary's values together."""

from __future__ import annotations

import pytest
from conftest import make_split_project, split_evaluation, split_write, write_files
from lt_boundaries import boundary_bindings

HEAD = "import pytest\nfrom hypothesis import example, given, strategies as st\n\n"
HEAD += "from billing.split import split_bill\n\n\n"


def bind(project, rows=None, evaluation=None):
    return boundary_bindings(project, rows or split_write()["tests"], evaluation or split_evaluation())  # noqa: E501


def only_bd1(evaluation: dict) -> dict:
    evaluation["boundaries"] = [b for b in evaluation["boundaries"] if b["id"] == "BD1"]
    return evaluation


def claim_bd1_in(project, source: str, kind: str = "table"):
    """T3 rewritten as `source` (its function `test_edges`), claiming BD1 alone."""
    write_files(project, {"tests/test_split_rejections.py": HEAD + source})
    rows = split_write()["tests"]
    rows[2].update(boundaries=["BD1"], kind=kind)
    return bind(project, rows, only_bd1(split_evaluation()))


@pytest.fixture
def project(tmp_path):
    return make_split_project(tmp_path / "p")


def test_every_boundary_of_the_split_project_binds_jointly(project):
    bindings, errors = bind(project)
    assert errors == []
    assert {bid: b["binding"] for bid, b in bindings.items()} == {
        "BD1": "joint", "BD2": "joint", "BD3": "joint", "BD4": "joint"}
    assert bindings["BD1"]["test"] == "T3"


def test_a_renamed_test_parameter_binds_through_the_call(project):
    source = ('@pytest.mark.parametrize("total, n", [(10, 0)])\n'
              "def test_edges(total, n):\n    with pytest.raises(ValueError):\n"
              "        split_bill(total, n)\n")
    bindings, errors = claim_bd1_in(project, source)
    assert errors == [] and bindings["BD1"]["binding"] == "joint"


def test_values_split_across_two_rows_are_refused(project):
    source = ('@pytest.mark.parametrize("total_cents, people, expected", [(10, 1, [10]), (0, 0, ValueError)])\n'  # noqa: E501
              "def test_edges(total_cents, people, expected):\n    split_bill(total_cents, people)\n")  # noqa: E501
    _, errors = claim_bd1_in(project, source)
    assert any("BD1" in e and "not found" in e for e in errors)


def test_stacked_parametrize_rows_combine_as_a_product(project):
    source = ('@pytest.mark.parametrize("total", [10, 20])\n@pytest.mark.parametrize("people", [0])\n'  # noqa: E501
              "def test_edges(total, people):\n    with pytest.raises(ValueError):\n"
              "        split_bill(total, people)\n")
    bindings, errors = claim_bd1_in(project, source)
    assert errors == [] and bindings["BD1"]["binding"] == "joint"


def test_a_literal_bound_to_the_wrong_argument_is_refused(project):
    source = "def test_edges():\n    with pytest.raises(ValueError):\n        split_bill(0, 10)\n"
    _, errors = claim_bd1_in(project, source)
    assert any("BD1" in e for e in errors)


def test_keyword_literals_bind_by_name(project):
    source = ("def test_edges():\n    with pytest.raises(ValueError):\n"
              "        split_bill(people=0, total_cents=10)\n")
    bindings, errors = claim_bd1_in(project, source)
    assert errors == [] and bindings["BD1"]["binding"] == "joint"


def test_a_boundary_claimed_by_a_property_without_an_example_is_refused(project):
    source = ("@given(st.integers(0, 10), st.integers(0, 5))\n"
              "def test_edges(total, people):\n    split_bill(total, people)\n")
    _, errors = claim_bd1_in(project, source, kind="property")
    assert any("BD1" in e and "not found" in e for e in errors)


def test_one_example_on_a_property_binds_and_two_half_examples_do_not(project):
    joint = ("@given(st.integers(0, 10), st.integers(0, 5))\n@example(10, 0)\n"
             "def test_edges(total, people):\n    split_bill(total, people)\n")
    bindings, errors = claim_bd1_in(project, joint, kind="property")
    assert errors == [] and bindings["BD1"]["binding"] == "joint"
    split = ("@given(st.integers(0, 10), st.integers(0, 5))\n@example(10, 1)\n@example(0, 0)\n"
             "def test_edges(total, people):\n    split_bill(total, people)\n")
    _, errors = claim_bd1_in(project, split, kind="property")
    assert any("BD1" in e for e in errors)


def test_an_example_maps_onto_the_parameters_given_fills(project):
    source = ("@given(people=st.integers(0, 5))\n@example(people=0)\n"
              '@pytest.mark.parametrize("total", [10])\n'
              "def test_edges(total, people):\n    split_bill(total, people)\n")
    bindings, errors = claim_bd1_in(project, source, kind="property")
    assert errors == [] and bindings["BD1"]["binding"] == "joint"


def test_a_packed_row_is_accepted_by_presence_and_flagged(project):
    source = ('@pytest.mark.parametrize("args, expected", [((10, 0), ValueError)])\n'
              "def test_edges(args, expected):\n    with pytest.raises(expected):\n"
              "        split_bill(*args)\n")
    bindings, errors = claim_bd1_in(project, source)
    assert errors == [] and bindings["BD1"]["binding"] == "presence"


def test_presence_needs_every_value_as_a_literal(project):
    source = ('@pytest.mark.parametrize("args", [(10, 5)])\n'
              "def test_edges(args):\n    split_bill(*args)\n")
    _, errors = claim_bd1_in(project, source)
    assert any("BD1" in e for e in errors)


def test_true_is_not_one(project):
    evaluation = only_bd1(split_evaluation())
    evaluation["boundaries"][0]["args"] = {"total_cents": 10, "people": 1}
    write_files(project, {"tests/test_split_rejections.py": HEAD + (
        "def test_edges():\n    assert split_bill(10, True) == [10]\n")})
    rows = split_write()["tests"]
    rows[2]["boundaries"] = ["BD1"]
    _, errors = bind(project, rows, evaluation)
    assert any("BD1" in e for e in errors)


def test_a_boundary_on_a_second_seam_binds_to_that_seams_call(project):
    second = {"name": "billing.split.round_cents", "path": "src/billing/split.py",
              "symbol": "round_cents", "signature": "def round_cents(value)"}
    evaluation = split_evaluation()
    evaluation["seams"].append(second)
    evaluation["boundaries"] = [{"id": "BD5", "rule": "R1", "seam": second["name"],
                                 "args": {"value": 7}, "expect": "7"}]
    rows = split_write()["tests"]
    rows[0].update(boundaries=["BD5"], stubs=rows[0]["stubs"] + [
        {"path": second["path"], "symbol": "round_cents", "signature": second["signature"]}])
    header = "from billing.split import round_cents, split_bill\n\n\n"
    write_files(project, {"tests/test_split_properties.py": header + (
        "def test_shares_sum_to_total():\n    assert split_bill(7, 1) == [round_cents(3)]\n")})
    _, errors = bind(project, rows, evaluation)
    assert any("BD5" in e for e in errors)
    write_files(project, {"tests/test_split_properties.py": header + (
        "def test_shares_sum_to_total():\n    assert split_bill(3, 1) == [round_cents(7)]\n")})
    bindings, errors = bind(project, rows, evaluation)
    assert errors == [] and bindings["BD5"]["binding"] == "joint"


@pytest.mark.parametrize("store", ["people = 1", "people += 1", "for people in (1, 2):\n        pass",  # noqa: E501
                                   "(people := 1)", "del people\n    people = 1"])
def test_a_parameter_reassigned_before_the_call_does_not_bind(project, store):
    source = ('@pytest.mark.parametrize("total_cents, people", [(10, 0)])\n'
              f"def test_edges(total_cents, people):\n    {store}\n    split_bill(total_cents, people)\n")  # noqa: E501
    bindings, errors = claim_bd1_in(project, source)
    assert bindings.get("BD1", {}).get("binding") != "joint", bindings


# A HookEvent argument binds jointly only through the production decoder chain (schema "Boundary
# binding"): read_event(json.dumps(<literal dict>).encode("utf-8")), read_event and json pinned.

STOP = {"hook_event_name": "Stop", "session_id": "s1"}
ROUTE = {"name": "code_commander.claude_hook.route_event",
         "path": "tools/code_commander/claude_hook.py", "symbol": "route_event",
         "signature": "def route_event(event: HookEvent) -> dict | None", "resources": []}
IMPORTS = ("import json\n\nfrom tools.code_commander.claude_hook import route_event\n"
           "from tools.code_commander.host_events import read_event\n\n\n")
PAYLOAD = '{"hook_event_name": "Stop", "session_id": "s1"}'
CHAIN = f'read_event(json.dumps({PAYLOAD}).encode("utf-8"))'


def bind_event(root, body: str, head: str = IMPORTS, signature: str = ROUTE["signature"],
               parameters: str = ""):
    """`test_stop(<parameters>)` with `body`, after `head`, claiming one boundary on route_event's
    event."""
    source = f"{head}def test_stop({parameters}):\n    {body}\n"
    write_files(root, {"tests/test_route.py": source})
    seam = dict(ROUTE, signature=signature)
    evaluation = split_evaluation()
    evaluation["seams"] = [seam]
    evaluation["boundaries"] = [{"id": "BD1", "rule": "R1", "seam": seam["name"],
                                 "args": {"event": dict(STOP)}, "expect": "None"}]
    row = split_write()["tests"][0]
    row.update(boundaries=["BD1"], seam=seam["name"], test_file="tests/test_route.py",
               test_name="test_stop")
    return boundary_bindings(root, [row], evaluation)


def refused(result) -> bool:
    bindings, errors = result
    return "BD1" not in bindings and any("BD1" in e and "not found" in e for e in errors)


@pytest.mark.parametrize("body", [f"route_event({CHAIN})", f"assert route_event(event={CHAIN}) is None"])  # noqa: E501
def test_the_production_chain_binds_a_hook_event_jointly(tmp_path, body):
    bindings, errors = bind_event(tmp_path, body)
    assert errors == [] and bindings == {"BD1": {"test": "T1", "binding": "joint"}}


ENCODINGS = [f"read_event(json.dumps({PAYLOAD}){tail})" for tail in
             ("", ".encode()", '.encode("utf8")', '.encode("latin-1")', '.encode(encoding="utf-8")',
              '.encode("utf-8", "strict")')]


@pytest.mark.parametrize("argument", [
    f'parse_event(json.dumps({PAYLOAD}).encode("utf-8"))',  # another decoder
    f'read_event(json.dumps({PAYLOAD}, sort_keys=True).encode("utf-8"))',  # another dumps call
    f'read_event(simplejson.dumps({PAYLOAD}).encode("utf-8"))',  # another serialiser
    'read_event(json.dumps(dict(hook_event_name="Stop", session_id="s1")).encode("utf-8"))',
    'read_event(json.dumps(EVENT).encode("utf-8"))',  # a module-level dict, not a literal
    f'read_event(json.dumps({{**{PAYLOAD}}}).encode("utf-8"))',  # an unpacked dict display
    f"stop_event({PAYLOAD})",  # a test-file helper wrapping the chain
    *ENCODINGS,
])
def test_another_expression_for_a_hook_event_is_refused(tmp_path, argument):
    head = IMPORTS + f"EVENT = {PAYLOAD}\n\n\ndef stop_event(payload):\n"
    head += '    return read_event(json.dumps(payload).encode("utf-8"))\n\n\n'
    assert refused(bind_event(tmp_path, f"route_event({argument})", head))


@pytest.mark.parametrize("body", [
    'EVENT["session_id"] = "s2"\n    route_event(read_event(json.dumps(EVENT).encode("utf-8")))',
    'event = {"hook_event_name": "Stop"}\n    event["session_id"] = "s1"\n'
    '    route_event(read_event(json.dumps(event).encode("utf-8")))',
    f"event = {CHAIN}\n    route_event(event)",  # a stored intermediate
])
def test_a_built_mutated_or_stored_event_is_refused(tmp_path, body):
    head = IMPORTS + f"EVENT = {PAYLOAD}\n\n\n"
    assert refused(bind_event(tmp_path, body, head))


@pytest.mark.parametrize("head", [
    IMPORTS.replace("tools.code_commander.host_events", "tests.support.events"),
    IMPORTS.replace("import read_event", "import read_event as read_event"),
    IMPORTS + "def read_event(raw):\n    return raw\n\n\n",  # a local definition shadows it
    IMPORTS + "read_event = staticmethod(read_event)\n\n\n",
    "import json\n\nfrom tools.code_commander.claude_hook import route_event\n\n\n",  # no import
])
def test_read_event_must_be_the_production_import(tmp_path, head):
    assert refused(bind_event(tmp_path, f"route_event({CHAIN})", head))


def test_a_read_event_rebound_inside_the_test_is_refused(tmp_path):
    body = f"read_event = lambda raw: raw\n    route_event({CHAIN})"
    assert refused(bind_event(tmp_path, body))


@pytest.mark.parametrize("head", [
    IMPORTS.replace("import json\n", "from tests.support import json\n"),
    IMPORTS.replace("import json\n", "import simplejson as json\n"),
    IMPORTS + "json = __import__('simplejson')\n\n\n",
])
def test_json_must_be_the_standard_library(tmp_path, head):
    assert refused(bind_event(tmp_path, f"route_event({CHAIN})", head))


@pytest.mark.parametrize("payload", ['{"hook_event_name": "Stop", "session_id": "s2"}',
                                     '{"hook_event_name": "Stop"}',
                                     '{"hook_event_name": "Stop", "session_id": "s1", "cwd": "x"}',
                                     '{"hook_event_name": "Stop", "session_id": 1}'])
def test_an_event_differing_from_the_boundary_args_is_refused(tmp_path, payload):
    assert refused(bind_event(tmp_path, f"route_event({CHAIN.replace(PAYLOAD, payload)})"))


def test_the_chain_binds_only_a_parameter_typed_hook_event(tmp_path):
    signature = "def route_event(event: dict) -> dict | None"
    assert refused(bind_event(tmp_path, f"route_event({CHAIN})", signature=signature))


@pytest.mark.parametrize("argument", ["lambda: None", "read_event((lambda: 0).encode())"])
def test_an_unreadable_hook_event_argument_is_refused_not_raised(tmp_path, argument):
    assert refused(bind_event(tmp_path, f"route_event({argument})"))


@pytest.mark.parametrize("head", [IMPORTS + "from tests.support.events import *\n\n\n",
                                  "import json\nfrom tests.support import *\n"
                                  + IMPORTS.removeprefix("import json\n")])
def test_a_star_import_unpins_the_chain(tmp_path, head):
    assert refused(bind_event(tmp_path, f"route_event({CHAIN})", head))


@pytest.mark.parametrize("patch", ['json.dumps = lambda d: "{}"',
                                   'monkeypatch.setattr(json, "dumps", str)',
                                   "json.dumps.__code__ = str.__code__",
                                   'json.__dict__["dumps"] = str',
                                   "read_event.__wrapped__ = str"])
def test_a_patched_json_or_read_event_unpins_the_chain(tmp_path, patch):
    assert refused(bind_event(tmp_path, f"{patch}\n    route_event({CHAIN})"))


@pytest.mark.parametrize("alias, patch", [
    ("import json as j", "j.dumps = str"),
    ("import json as j", 'monkeypatch.setattr(j, "dumps", str)'),
    ("from tools.code_commander.host_events import read_event as decode",
     "decode.__code__ = str.__code__"),
])
def test_a_second_name_for_json_or_read_event_unpins_the_chain(tmp_path, alias, patch):
    head = IMPORTS + alias + "\n\n\n"
    assert refused(bind_event(tmp_path, f"{patch}\n    route_event({CHAIN})", head))


def test_the_near_miss_head_still_binds_the_real_chain(tmp_path):
    head = IMPORTS + f"EVENT = {PAYLOAD}\n\n\ndef stop_event(payload):\n"
    head += '    return read_event(json.dumps(payload).encode("utf-8"))\n\n\n'
    bindings, errors = bind_event(tmp_path, f"route_event({CHAIN})", head)
    assert errors == [] and bindings["BD1"]["binding"] == "joint"


@pytest.mark.parametrize("decorator, parameters, body", [
    ("", "", f"route_event({PAYLOAD})"),
    (f'@pytest.mark.parametrize("event", [{PAYLOAD}])\n', "event", "route_event(event)"),
])
def test_a_hook_event_bound_before_the_chain_rule_still_binds(tmp_path, decorator, parameters,
                                                             body):
    head = "import pytest\n" + IMPORTS + decorator
    result = bind_event(tmp_path, body, head, parameters=parameters)
    assert result == ({"BD1": {"test": "T1", "binding": "joint"}}, [])


@pytest.mark.parametrize("patch", [
    'monkeypatch.setattr("json.dumps", str)',
    'mock.patch("tools.code_commander.host_events.read_event", str).start()',
    'globals()["read_event"] = str',
    "json.__dict__.update(dumps=str)",
    'sys.modules["json"].dumps = str',
    'exec("read_event = str")',
    'monkeypatch.setattr("tests.test_route.read_event", str)',
    'monkeypatch.setattr("tests.test_route.json", str)',
    'mock.patch(__name__ + ".read_event", str).start()',
    'mock.patch("tools.code_commander.host_events._decode", str).start()',  # the module path only
    "vars()[key] = str",  # reflection with no string naming the chain
    "sys.modules[__name__].read_event = str",
])
def test_a_string_target_or_reflective_patch_unpins_the_chain(tmp_path, patch):
    assert refused(bind_event(tmp_path, f"{patch}\n    route_event({CHAIN})"))


@pytest.mark.parametrize("name", ["run.json", "pointer.json", "a/b/run.json"])
def test_a_json_file_name_beside_the_chain_still_binds(tmp_path, name):
    write = f'(tmp_path / "{name}").write_text(json.dumps({{"a": 1}}))'
    result = bind_event(tmp_path, f"{write}\n    route_event({CHAIN})", parameters="tmp_path")
    assert result == ({"BD1": {"test": "T1", "binding": "joint"}}, [])


@pytest.mark.parametrize("patch", [
    'mock.patch(__name__ + ".json", str).start()',  # a computed prefix: not a file name
    'monkeypatch.setattr(m, "json", str)',  # a bare attribute name
    'monkeypatch.setattr("test_route.json", str)',  # the test module's own name
    'mock.patch("{}.json".format(__name__), str).start()',  # a prefix substituted at run time
    'mock.patch("%s.json" % __name__, str).start()',
    "(lambda: 0).__globals__.update(read_event=str)",  # only REFLECTIVE_ATTRIBUTES refuses it
])
def test_a_string_target_or_reflective_patch_of_bare_json_or_globals_unpins_the_chain(tmp_path,
                                                                                     patch):
    assert refused(bind_event(tmp_path, f"{patch}\n    route_event({CHAIN})"))


@pytest.mark.parametrize("extra, patch", [
    ("from tools.code_commander import host_events", 'monkeypatch.setattr(host_events, "_decode", str)'),  # noqa: E501
    ("import tools.code_commander.host_events", "tools.code_commander.host_events._decode = str"),
    ("import tools.code_commander.claude_hook", "tools.code_commander.host_events._decode = str"),
    ("", 'monkeypatch.setattr(json.encoder, "c_make_encoder", None)'),
    ("", "decode = read_event\n    route_event(decode(b'{}'))"),  # a local alias of read_event
    ("import sys as s", "s.modules[__name__].read_event = str"),
    ("from sys import modules", "modules[__name__].read_event = str"),
    ("import inspect as i", "i.currentframe().f_globals.update(read_event=str)"),
])
def test_a_module_object_or_aliased_reflection_unpins_the_chain(tmp_path, extra, patch):
    head = IMPORTS + extra + "\n\n\n"
    assert refused(bind_event(tmp_path, f"{patch}\n    route_event({CHAIN})", head))
