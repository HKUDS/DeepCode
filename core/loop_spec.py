"""Declarative LOOP specification: validate and plan a delivery DAG.

A LOOP is a small, reviewable workflow description: Agent, Script, Human gate,
and Sub-LOOP nodes connected by directed edges. This module owns the schema,
validation, and the structural plan; execution stays with the runtime that
consumes the spec.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any

import yaml


class NodeKind(StrEnum):
    AGENT = "agent"
    SCRIPT = "script"
    HUMAN_GATE = "human_gate"
    SUB_LOOP = "sub_loop"


class JoinPolicy(StrEnum):
    ALL_SUCCESS = "all_success"
    NONE_FAILED_MIN_ONE_SUCCESS = "none_failed_min_one_success"


@dataclass(frozen=True, slots=True)
class NodeSpec:
    id: str
    kind: NodeKind
    prompt: str = ""
    command: str = ""
    role: str = ""
    spec: str = ""
    artifacts: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class EdgeSpec:
    source: str
    target: str
    label: str | None = None
    default: bool = False


@dataclass(frozen=True, slots=True)
class LoopSpec:
    name: str
    nodes: tuple[NodeSpec, ...]
    edges: tuple[EdgeSpec, ...]
    join_policy: JoinPolicy = JoinPolicy.ALL_SUCCESS

    # -- construction ------------------------------------------------------

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "LoopSpec":
        if not isinstance(data, dict):
            raise SpecError(["the document must be a mapping"])
        raw_nodes = data.get("nodes")
        if not isinstance(raw_nodes, list) or not raw_nodes:
            raise SpecError(["'nodes' must be a non-empty list"])
        nodes = tuple(
            _node_from_dict(item, index) for index, item in enumerate(raw_nodes)
        )
        raw_edges = data.get("edges", [])
        if raw_edges is None:
            raw_edges = []
        if not isinstance(raw_edges, list):
            raise SpecError(["'edges' must be a list"])
        edges = tuple(
            _edge_from_dict(item, index) for index, item in enumerate(raw_edges)
        )
        try:
            join_policy = JoinPolicy(str(data.get("join_policy", "all_success")))
        except ValueError as exc:
            raise SpecError(
                [f"unknown join_policy: {data.get('join_policy')!r}"]
            ) from exc
        return cls(
            name=str(data.get("name") or "loop"),
            nodes=nodes,
            edges=edges,
            join_policy=join_policy,
        )

    # -- validation --------------------------------------------------------

    def validate(self) -> list[str]:
        errors: list[str] = []
        ids: dict[str, NodeSpec] = {}
        for node in self.nodes:
            if not node.id.strip():
                errors.append("node id must not be empty")
                continue
            if node.id in ids:
                errors.append(f"duplicate node id: {node.id}")
                continue
            ids[node.id] = node
            if node.kind is NodeKind.AGENT and not (
                node.prompt.strip() or node.role.strip()
            ):
                errors.append(f"agent node {node.id!r} needs a prompt or role")
            if node.kind is NodeKind.SCRIPT and not node.command.strip():
                errors.append(f"script node {node.id!r} needs a command")
            if node.kind is NodeKind.HUMAN_GATE and not node.prompt.strip():
                errors.append(f"human gate {node.id!r} needs a prompt")
            if node.kind is NodeKind.SUB_LOOP and not node.spec.strip():
                errors.append(f"sub-loop node {node.id!r} needs a spec")

        seen_edges: set[tuple[str, str]] = set()
        labels_by_source: dict[str, list[str]] = {}
        default_by_source: dict[str, int] = {}
        for edge in self.edges:
            if edge.source not in ids:
                errors.append(f"edge source does not exist: {edge.source!r}")
            if edge.target not in ids:
                errors.append(f"edge target does not exist: {edge.target!r}")
            if edge.source == edge.target:
                errors.append(f"self edge is not allowed: {edge.source!r}")
            pair = (edge.source, edge.target)
            if pair in seen_edges:
                errors.append(f"duplicate edge: {edge.source!r} -> {edge.target!r}")
            seen_edges.add(pair)
            if edge.label:
                labels_by_source.setdefault(edge.source, []).append(edge.label)
            if edge.default:
                default_by_source[edge.source] = (
                    default_by_source.get(edge.source, 0) + 1
                )

        for source, labels in labels_by_source.items():
            if len(labels) != len(set(labels)):
                errors.append(f"duplicate route label on node {source!r}")
        for source, count in default_by_source.items():
            if count > 1:
                errors.append(f"node {source!r} has more than one default edge")

        if not errors and _has_cycle(ids, self.edges):
            errors.append("edges contain a cycle")
        return errors

    def require_valid(self) -> None:
        errors = self.validate()
        if errors:
            raise SpecError(errors)

    # -- planning ----------------------------------------------------------

    def topological_order(self) -> list[str]:
        self.require_valid()
        return _kahn(self.nodes, self.edges)[0]

    def plan_waves(self) -> list[list[str]]:
        """Structural waves: every node runs after all of its inbound edges."""

        self.require_valid()
        return _kahn(self.nodes, self.edges)[1]


class SpecError(ValueError):
    """One or more schema/validation errors, each safe to show to a user."""

    def __init__(self, errors: list[str]) -> None:
        super().__init__("; ".join(errors))
        self.errors = tuple(errors)


def load_spec(path: str | Path) -> LoopSpec:
    """Read a YAML or JSON LOOP document and validate it."""

    source = Path(path)
    try:
        data = yaml.safe_load(source.read_text(encoding="utf-8"))
    except OSError:
        raise
    except yaml.YAMLError as exc:
        raise SpecError([f"invalid YAML: {exc}"]) from exc
    if not isinstance(data, dict):
        raise SpecError(["the document must be a mapping"])
    spec = LoopSpec.from_dict(data)
    errors = spec.validate()
    if errors:
        raise SpecError(errors)
    return spec


def _node_from_dict(raw: Any, index: int) -> NodeSpec:
    if not isinstance(raw, dict):
        raise SpecError([f"nodes[{index}] must be a mapping"])
    node_id = str(raw.get("id") or "").strip()
    if not node_id:
        raise SpecError([f"nodes[{index}] needs an id"])
    try:
        kind = NodeKind(str(raw.get("kind") or ""))
    except ValueError as exc:
        raise SpecError(
            [f"nodes[{index}] has unknown kind: {raw.get('kind')!r}"]
        ) from exc
    artifacts = raw.get("artifacts") or []
    if not isinstance(artifacts, list) or not all(
        isinstance(item, str) and item.strip() for item in artifacts
    ):
        raise SpecError([f"nodes[{index}].artifacts must be a list of names"])
    return NodeSpec(
        id=node_id,
        kind=kind,
        prompt=str(raw.get("prompt") or ""),
        command=str(raw.get("command") or ""),
        role=str(raw.get("role") or ""),
        spec=str(raw.get("spec") or ""),
        artifacts=tuple(artifacts),
    )


def _edge_from_dict(raw: Any, index: int) -> EdgeSpec:
    if not isinstance(raw, dict):
        raise SpecError([f"edges[{index}] must be a mapping"])
    source = str(raw.get("source") or "").strip()
    target = str(raw.get("target") or "").strip()
    if not source or not target:
        raise SpecError([f"edges[{index}] needs source and target"])
    label = raw.get("label")
    if label is not None and (not isinstance(label, str) or not label.strip()):
        raise SpecError([f"edges[{index}].label must be a non-empty string"])
    default = raw.get("default", False)
    if not isinstance(default, bool):
        raise SpecError([f"edges[{index}].default must be a boolean"])
    return EdgeSpec(
        source=source,
        target=target,
        label=label.strip() if isinstance(label, str) else None,
        default=default,
    )


def _adjacency(
    nodes: tuple[NodeSpec, ...], edges: tuple[EdgeSpec, ...]
) -> tuple[dict[str, set[str]], dict[str, int]]:
    successors: dict[str, set[str]] = {node.id: set() for node in nodes}
    indegree: dict[str, int] = {node.id: 0 for node in nodes}
    for edge in edges:
        if edge.target not in successors[edge.source]:
            successors[edge.source].add(edge.target)
            indegree[edge.target] += 1
    return successors, indegree


def _has_cycle(ids: dict[str, NodeSpec], edges: tuple[EdgeSpec, ...]) -> bool:
    successors, indegree = _adjacency(tuple(ids.values()), edges)
    ready = [node_id for node_id, count in indegree.items() if count == 0]
    visited = 0
    while ready:
        node_id = ready.pop()
        visited += 1
        for target in successors[node_id]:
            indegree[target] -= 1
            if indegree[target] == 0:
                ready.append(target)
    return visited != len(ids)


def _kahn(
    nodes: tuple[NodeSpec, ...], edges: tuple[EdgeSpec, ...]
) -> tuple[list[str], list[list[str]]]:
    successors, indegree = _adjacency(nodes, edges)
    ready = sorted(node_id for node_id, count in indegree.items() if count == 0)
    order: list[str] = []
    waves: list[list[str]] = []
    while ready:
        wave = ready
        waves.append(wave)
        order.extend(wave)
        next_ready: list[str] = []
        for node_id in wave:
            for target in successors[node_id]:
                indegree[target] -= 1
                if indegree[target] == 0:
                    next_ready.append(target)
        ready = sorted(next_ready)
    return order, waves


__all__ = [
    "EdgeSpec",
    "JoinPolicy",
    "LoopSpec",
    "NodeKind",
    "NodeSpec",
    "SpecError",
    "load_spec",
]
