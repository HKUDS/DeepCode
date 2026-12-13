"""Declarative LOOP specification: validate and plan a delivery DAG.

A LOOP is a small, reviewable workflow description: Agent, Script, Human gate,
and Sub-LOOP nodes connected by directed edges. This module owns the schema,
validation, and the structural plan; execution stays with the runtime that
consumes the spec.

The document is read strictly. A key this module does not know, a value in a
field the node's kind does not use, a value of the wrong type, or the same key
written twice is an error rather than something to guess at: a workflow file
is reviewed by people, and what is silently dropped reviews as if it were
there.

For the same reason YAML is read as what it literally says (see
:class:`_StrictLoader`): a plain value is text, and the features that make a
file mean something other than what it shows (implicit numbers and dates,
tags, aliases, ``<<`` merges) are not accepted. Neither are the raw
characters that make a file display differently from what it holds: line
breaks an editor may not draw, the controls that reorder text, and
characters nothing draws at all. Names and commands must be visible text
however they are written (see :func:`_visible`).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any

import yaml

# A workflow description is a page or two. The cap keeps a wrong path (a log,
# an archive) from being parsed as one, and bounds the work a file written to
# be slow can ask of the parser.
MAX_SPEC_BYTES = 131_072
# A document, its list of nodes, a node, its list of artifacts, a name: five
# levels is all the schema has. One more is read so that a list or a mapping
# in the wrong place is reported as that; PyYAML's scanner slows down with
# every open bracket, so anything deeper is refused where it starts.
_MAX_YAML_DEPTH = 6
# A carriage return on its own: a terminal goes back to the start of the line
# and draws what follows over what came before.
_LONE_CARRIAGE_RETURN = re.compile("\\r(?!\\n)")
# Line breaks to YAML that an editor may draw as nothing at all, so that what
# follows one reads as part of the line before it (of a comment, say).
_UNSEEN_LINE_BREAK = re.compile("[\\u0085\\u2028\\u2029]")
# The embeddings, overrides and isolates of the bidirectional algorithm
# (U+202A to U+202E, U+2066 to U+2069). Written raw they let a line display
# in another order than it is stored in: a command can be made to read as a
# comment. Spelled out with chr() so that this file holds none of them.
_BIDI_CONTROL = re.compile(
    "[%s]" % "".join(map(chr, (*range(0x202A, 0x202F), *range(0x2066, 0x206A))))
)
# Characters nothing draws and no writing system needs in a file like this:
# a byte order mark after the first character, and the "tag" characters,
# which spell out text that a model reads and a person cannot see.
_NEVER_VISIBLE = re.compile("[%s%s-%s]" % (chr(0xFEFF), chr(0xE0000), chr(0xE007F)))

_SPEC_KEYS = frozenset({"name", "join_policy", "nodes", "edges"})
_NODE_KEYS = frozenset({"id", "kind", "prompt", "command", "role", "spec", "artifacts"})
_EDGE_KEYS = frozenset({"source", "target", "label", "default"})
# What each kind of node reads besides ``id``, ``kind`` and ``artifacts``.
_FIELDS_OF_KIND = {
    "agent": frozenset({"prompt", "role"}),
    "script": frozenset({"command"}),
    "human_gate": frozenset({"prompt"}),
    "sub_loop": frozenset({"spec"}),
}
_KIND_FIELDS = frozenset().union(*_FIELDS_OF_KIND.values())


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
        _reject_unknown_keys(data, _SPEC_KEYS, "the document")
        raw_nodes = data.get("nodes")
        if not isinstance(raw_nodes, (list, tuple)) or not raw_nodes:
            raise SpecError(["'nodes' must be a non-empty list"])
        nodes = tuple(
            _node_from_dict(item, index) for index, item in enumerate(raw_nodes)
        )
        raw_edges = data.get("edges")
        if raw_edges is None:
            raw_edges = []
        if not isinstance(raw_edges, (list, tuple)):
            raise SpecError(["'edges' must be a list"])
        edges = tuple(
            _edge_from_dict(item, index) for index, item in enumerate(raw_edges)
        )
        raw_policy = data.get("join_policy")
        policy_name = (
            JoinPolicy.ALL_SUCCESS.value
            if raw_policy is None
            else _string(raw_policy, "join_policy")
        )
        try:
            join_policy = JoinPolicy(policy_name)
        except ValueError as exc:
            raise SpecError(
                [
                    f"unknown join_policy: {policy_name!r} "
                    f"(one of: {_choices(JoinPolicy)})"
                ]
            ) from exc
        return cls(
            name=_visible(_text(data, "name", "").strip(), "name") or "loop",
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
                errors.append(f"duplicate node id: {node.id!r}")
                continue
            ids[node.id] = node
            if node.kind == NodeKind.AGENT and not (
                node.prompt.strip() or node.role.strip()
            ):
                errors.append(f"agent node {node.id!r} needs a prompt or role")
            if node.kind == NodeKind.SCRIPT and not node.command.strip():
                errors.append(f"script node {node.id!r} needs a command")
            if node.kind == NodeKind.HUMAN_GATE and not node.prompt.strip():
                errors.append(f"human gate {node.id!r} needs a prompt")
            if node.kind == NodeKind.SUB_LOOP and not node.spec.strip():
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


class _StrictLoader(yaml.SafeLoader):
    """YAML read as what it literally says.

    * A plain value is text. ``id: 1`` names a node ``1`` and a route may be
      labelled ``yes``. Only ``true`` and ``false`` (also ``True``, ``TRUE``,
      ``False``, ``FALSE``) and an empty value, ``~`` or ``null`` (also
      ``Null``, ``NULL``) are read as anything else. A quoted value is always
      text. YAML's other readings of a plain
      value (numbers in five notations, dates, ``yes``/``no``/``on``/``off``
      as booleans) are where a file stops meaning what it shows, and
      converting them is where a short file written to be slow gets its way.
    * A tag (``!!str``, ``!!int``, a bare ``!``) is refused for the same
      reason: it makes the value something other than what it shows.
    * An alias (``*name``) is refused. A workflow file is short enough to
      write out, and a few lines of aliases nested in aliases expand into
      more work than any real workflow needs.
    * A ``<<`` merge key is refused: every key of a node should be readable
      where the node is written.
    * A key that is not text, or the same key twice in one mapping, is
      refused. PyYAML keeps the last of two and says nothing, which would
      hide a whole ``nodes`` block that was pasted in a second time.
    """

    # Filled in below: this class resolves only booleans and null.
    yaml_implicit_resolvers: dict[Any, list[Any]] = {}

    def _refuse(self, what: str, mark: yaml.Mark) -> yaml.MarkedYAMLError:
        return yaml.constructor.ConstructorError(None, None, what, mark)

    _depth = 0

    def compose_node(self, parent: yaml.Node | None, index: Any) -> yaml.Node:
        event = self.peek_event()
        if isinstance(event, yaml.AliasEvent):
            raise self._refuse(
                "aliases (*name) are not supported in a LOOP file", event.start_mark
            )
        if getattr(event, "tag", None) is not None:
            raise self._refuse(
                "tags (such as !!str) are not supported in a LOOP file",
                event.start_mark,
            )
        if self._depth >= _MAX_YAML_DEPTH:
            raise self._refuse(
                "the document is nested more deeply than a LOOP file can be",
                event.start_mark,
            )
        self._depth += 1
        try:
            return super().compose_node(parent, index)
        finally:
            self._depth -= 1

    def construct_mapping(self, node: yaml.Node, deep: bool = False) -> dict:
        if isinstance(node, yaml.MappingNode):
            seen: set[str] = set()
            for key_node, _value_node in node.value:
                if (
                    not isinstance(key_node, yaml.ScalarNode)
                    or key_node.tag != "tag:yaml.org,2002:str"
                ):
                    raise self._refuse("a key must be text", key_node.start_mark)
                key = key_node.value
                if key == "<<" and key_node.style is None:
                    raise self._refuse(
                        "merge keys (<<) are not supported in a LOOP file",
                        key_node.start_mark,
                    )
                if key in seen:
                    raise self._refuse(
                        f"found the key {key!r} twice", key_node.start_mark
                    )
                seen.add(key)
        return super().construct_mapping(node, deep=deep)


_StrictLoader.add_implicit_resolver(
    "tag:yaml.org,2002:bool",
    re.compile(r"\A(?:true|True|TRUE|false|False|FALSE)\Z"),
    list("tTfF"),
)
_StrictLoader.add_implicit_resolver(
    "tag:yaml.org,2002:null",
    re.compile(r"\A(?:~|null|Null|NULL|)\Z"),
    ["~", "n", "N", ""],
)


class _Number:
    """A JSON number, kept as written: no field of the schema is numeric."""

    __slots__ = ("literal",)

    def __init__(self, literal: str) -> None:
        self.literal = literal


def _json_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    found: dict[str, Any] = {}
    for key, value in pairs:
        if key in found:
            raise SpecError([f"invalid JSON: found the key {key!r} twice"])
        found[key] = value
    return found


def _json_constant(name: str) -> Any:
    raise SpecError([f"invalid JSON: {name} is not a JSON value"])


def _not_what_it_shows(text: str, found: re.Match[str], what: str) -> SpecError:
    return SpecError(
        [
            f"the file has {what} (U+{ord(found.group()):04X} on line "
            f"{text.count(chr(10), 0, found.start()) + 1}); write it as an escape "
            f"inside a double-quoted value, or remove it"
        ]
    )


def _parse(text: str, *, as_json: bool) -> Any:
    """The document as plain data, or a :class:`SpecError` saying why not."""
    for pattern, what in (
        (_BIDI_CONTROL, "a character that changes the order text is shown in"),
        (_NEVER_VISIBLE, "a character that cannot be seen"),
        (_LONE_CARRIAGE_RETURN, "a carriage return without a line feed"),
    ):
        found = pattern.search(text)
        if found is not None:
            raise _not_what_it_shows(text, found, what)
    if as_json:
        try:
            return json.loads(
                text,
                object_pairs_hook=_json_object,
                parse_constant=_json_constant,
                parse_int=_Number,
                parse_float=_Number,
            )
        except json.JSONDecodeError as exc:
            raise SpecError([f"invalid JSON: {exc}"]) from exc
        except RecursionError as exc:
            raise SpecError(
                ["invalid JSON: the document is nested too deeply"]
            ) from exc
    unseen = _UNSEEN_LINE_BREAK.search(text)
    if unseen is not None:
        raise _not_what_it_shows(text, unseen, "a line break that is easy not to see")
    try:
        # A SafeLoader subclass: tags that build arbitrary objects stay refused.
        return yaml.load(text, Loader=_StrictLoader)
    except yaml.YAMLError as exc:
        raise SpecError([f"invalid YAML: {exc}"]) from exc
    except RecursionError as exc:
        raise SpecError(["invalid YAML: the document is nested too deeply"]) from exc
    except (ArithmeticError, AttributeError, LookupError, TypeError, ValueError) as exc:
        # PyYAML reports most problems with its own errors, but not all: an
        # escape past the end of Unicode (``"\U00110000"``) or a directive
        # with an absurd version number leaves it as whatever the conversion
        # raised. A reader of untrusted files has to answer those too.
        raise SpecError(
            [f"invalid YAML: PyYAML could not read it ({type(exc).__name__}: {exc})"]
        ) from exc


def _refuse_text_that_is_not_unicode(data: Any) -> None:
    """Refuse an unpaired surrogate, which an escape can write and nothing can print."""
    pending = [data]
    while pending:
        item = pending.pop()
        if isinstance(item, str):
            try:
                item.encode("utf-8")
            except UnicodeEncodeError as exc:
                raise SpecError(
                    [
                        "the document has text that is not valid Unicode: an escape "
                        "for half of a surrogate pair"
                    ]
                ) from exc
        elif isinstance(item, dict):
            pending.extend(item)
            pending.extend(item.values())
        elif isinstance(item, list):
            pending.extend(item)


def load_spec(path: str | Path) -> LoopSpec:
    """Read a LOOP document and validate it.

    A file whose name ends in ``.json`` is read as JSON, any other as YAML.

    ``OSError`` is the caller's to report (the file is missing, is a folder,
    cannot be read); everything wrong with what the file says is a
    :class:`SpecError`.
    """

    source = Path(path)
    with source.open("rb") as handle:
        raw = handle.read(MAX_SPEC_BYTES + 1)
    if len(raw) > MAX_SPEC_BYTES:
        raise SpecError([f"the file is larger than {MAX_SPEC_BYTES:,} bytes"])
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise SpecError(
            [f"the file is not UTF-8 text ({exc.reason} at byte {exc.start})"]
        ) from exc
    data = _parse(text, as_json=source.name.lower().endswith(".json"))
    _refuse_text_that_is_not_unicode(data)
    if not isinstance(data, dict):
        raise SpecError(["the document must be a mapping"])
    spec = LoopSpec.from_dict(data)
    errors = spec.validate()
    if errors:
        raise SpecError(errors)
    return spec


def _kind_of(value: Any) -> str:
    """What a value is, in the words of someone writing the file."""
    if isinstance(value, bool):
        return "a boolean"
    if isinstance(value, (_Number, int, float)):
        return "a number"
    if isinstance(value, (list, tuple)):
        return "a list"
    if isinstance(value, dict):
        return "a mapping"
    if isinstance(value, str):
        return "a string"
    if value is None:
        return "empty"
    return f"a {type(value).__name__}"


def _string(value: Any, where: str) -> str:
    if not isinstance(value, str):
        hint = " (quote it to use it as text)" if isinstance(value, bool) else ""
        raise SpecError([f"{where} must be a string, not {_kind_of(value)}{hint}"])
    return value


def _text(raw: dict[Any, Any], key: str, where: str) -> str:
    """An optional string field: ``""`` when absent or left empty."""
    value = raw.get(key)
    return "" if value is None else _string(value, f"{where}.{key}" if where else key)


def _visible(value: str, where: str, *, lines: bool = False) -> str:
    """Refuse text that holds what a reader cannot see.

    Names and commands are compared, routed on and (one day) run exactly as
    stored, so two that draw the same must be the same: no zero-width or
    formatting characters, no space that is not the space, no control
    characters. ``lines`` lets a command span lines and use tabs. This holds
    however the character was written, escapes included. Prompts are prose
    for a model in any language and are not held to it.
    """
    for position, ch in enumerate(value):
        if ch.isprintable() or (lines and ch in "\n\t"):
            continue
        raise SpecError(
            [
                f"{where} holds a character that cannot be seen or is not an "
                f"ordinary space (U+{ord(ch):04X} at position {position + 1})"
            ]
        )
    return value


def _choices(kinds: type[StrEnum]) -> str:
    return ", ".join(kind.value for kind in kinds)


def _shown_key(key: Any) -> str:
    """A key for an error message: bounded, and safe to print as it is."""
    if not isinstance(key, str):
        return f"<{_kind_of(key)}>"
    text = key if len(key) <= 60 else f"{key[:60]}…"
    return text if text.isprintable() else repr(text)


def _reject_unknown_keys(
    raw: dict[Any, Any], known: frozenset[str], where: str
) -> None:
    unknown = sorted(_shown_key(key) for key in raw if key not in known)
    if unknown:
        raise SpecError(
            [
                f"{where} has unknown key(s): {', '.join(unknown)} "
                f"(known: {', '.join(sorted(known))})"
            ]
        )


def _node_from_dict(raw: Any, index: int) -> NodeSpec:
    where = f"nodes[{index}]"
    if not isinstance(raw, dict):
        raise SpecError([f"{where} must be a mapping"])
    _reject_unknown_keys(raw, _NODE_KEYS, where)
    node_id = _visible(_text(raw, "id", where).strip(), f"{where}.id")
    if not node_id:
        raise SpecError([f"{where} needs an id"])
    if raw.get("kind") is None:
        raise SpecError([f"{where} needs a kind (one of: {_choices(NodeKind)})"])
    kind_name = _string(raw["kind"], f"{where}.kind")
    try:
        kind = NodeKind(kind_name)
    except ValueError as exc:
        raise SpecError(
            [f"{where} has unknown kind: {kind_name!r} (one of: {_choices(NodeKind)})"]
        ) from exc
    # A field of another kind that is absent or left empty says nothing, so
    # it is not an error; one that carries a value would read as if it ran.
    misplaced = sorted(
        field
        for field in _KIND_FIELDS - _FIELDS_OF_KIND[kind.value]
        if raw.get(field) not in (None, "")
    )
    if misplaced:
        raise SpecError(
            [
                f"{where} is of kind {kind.value}, which does not use: "
                f"{', '.join(misplaced)}"
            ]
        )
    artifacts = raw.get("artifacts")
    if artifacts is None:
        artifacts = []
    if not isinstance(artifacts, (list, tuple)) or not all(
        isinstance(item, str) and item.strip() for item in artifacts
    ):
        raise SpecError([f"{where}.artifacts must be a list of names"])
    return NodeSpec(
        id=node_id,
        kind=kind,
        prompt=_text(raw, "prompt", where),
        command=_visible(_text(raw, "command", where), f"{where}.command", lines=True),
        role=_visible(_text(raw, "role", where), f"{where}.role"),
        spec=_visible(_text(raw, "spec", where), f"{where}.spec"),
        artifacts=tuple(
            _visible(item, f"{where}.artifacts[{position}]")
            for position, item in enumerate(artifacts)
        ),
    )


def _edge_from_dict(raw: Any, index: int) -> EdgeSpec:
    where = f"edges[{index}]"
    if not isinstance(raw, dict):
        raise SpecError([f"{where} must be a mapping"])
    _reject_unknown_keys(raw, _EDGE_KEYS, where)
    source = _visible(_text(raw, "source", where).strip(), f"{where}.source")
    target = _visible(_text(raw, "target", where).strip(), f"{where}.target")
    if not source or not target:
        raise SpecError([f"{where} needs source and target"])
    label = raw.get("label")
    if (
        label is not None
        and not _visible(_string(label, f"{where}.label"), f"{where}.label").strip()
    ):
        raise SpecError([f"{where}.label must not be empty"])
    default = raw.get("default")
    if default is None:
        default = False
    if not isinstance(default, bool):
        raise SpecError(
            [f"{where}.default must be true or false, not {_kind_of(default)}"]
        )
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
