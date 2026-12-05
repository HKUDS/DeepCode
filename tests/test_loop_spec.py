"""Tests for declarative LOOP spec validation and planning."""

from __future__ import annotations

import json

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
