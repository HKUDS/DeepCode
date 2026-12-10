"""Base class for agent tools (ported from nanobot.agent.tools.base)."""

import logging
from abc import ABC, abstractmethod
from collections.abc import Callable
from copy import deepcopy
from typing import Any, TypeVar

_ToolT = TypeVar("_ToolT", bound="Tool")

logger = logging.getLogger(__name__)

_JSON_TYPE_MAP: dict[str, type | tuple[type, ...]] = {
    "string": str,
    "integer": int,
    "number": (int, float),
    "boolean": bool,
    "array": list,
    "object": dict,
}

# P1-2 (GenAI lesson 11): description quality bounds. The description is what
# the model routes on — it decides which tool to call and how well arguments
# are filled. Enforced at registration/schema time, never at runtime cost.
_DESCRIPTION_MAX_CHARS = 2_000  # lesson 11: definitions count against the prompt
_DESCRIPTION_MIN_CHARS = 20  # below this the description is nearly useless


def description_quality_issues(description: str) -> list[str]:
    """Quality checks on a tool description (empty list = pass).

    Lesson 11's rule: a description must be *specific and clear*. This is the
    cheap static proxy: bounded length (token budget), minimum substance
    (not empty/tiny), and no verbatim JSON-dump noise that wastes tokens.
    """
    issues: list[str] = []
    text = str(description or "")
    if not text.strip():
        issues.append("description is empty")
    elif len(text) < _DESCRIPTION_MIN_CHARS:
        issues.append(
            f"description is only {len(text)} chars; be more specific "
            f"(min {_DESCRIPTION_MIN_CHARS})"
        )
    if len(text) > _DESCRIPTION_MAX_CHARS:
        issues.append(
            f"description is {len(text)} chars (max {_DESCRIPTION_MAX_CHARS}); "
            "trim it — tool definitions count against the prompt budget"
        )
    return issues


def sanitize_description(
    description: str,
    *,
    name: str = "tool",
    max_chars: int = _DESCRIPTION_MAX_CHARS,
) -> str:
    """Bound + degenerate-fallback a tool description.

    Truncates over-long descriptions at a sentence boundary and replaces
    unusable ones (empty or pure placeholder text) with the tool name so the
    model still has *something* to route on — never an empty string.
    ``max_chars`` lets callers with a different budget (remote MCP tools keep
    their historical 8,000-character allowance) reuse the same rules.
    """
    text = str(description or "").strip()
    # A description can be attacker-influenced (MCP), and the Unicode Tag block
    # renders as nothing while mapping to ASCII. Strip that channel before the
    # text becomes model-visible; zero-width/variation selectors are kept
    # because they have legitimate uses.
    from core.unicode_guard import strip_instruction_chars

    text, removed = strip_instruction_chars(text)
    text = text.strip()
    if removed:
        logger.warning(
            "stripped %d invisible instruction character(s) from the %s description",
            removed,
            name,
        )
    if len(text) <= max_chars:
        return text or f"{name} tool (no description provided)"
    # Truncate at the last sentence end within the cap.
    cut = text[:max_chars]
    boundary = max(cut.rfind(". "), cut.rfind(".\n"), cut.rfind("\n"))
    if boundary > _DESCRIPTION_MIN_CHARS:
        cut = cut[: boundary + 1]
    return cut + " …[truncated]"


class ToolResult(str):
    """Model-visible tool text with frontend-safe execution metadata.

    This remains a ``str`` so providers, hooks, persistence, and existing
    tools keep their current contract. Tools that have authoritative status
    information can attach it without forcing frontends to parse display text.
    """

    is_error: bool
    metadata: dict[str, Any]

    def __new__(
        cls,
        content: str,
        *,
        is_error: bool = False,
        metadata: dict[str, Any] | None = None,
    ) -> "ToolResult":
        result = super().__new__(cls, content)
        result.is_error = is_error
        result.metadata = dict(metadata or {})
        return result

    def with_content(self, content: str) -> "ToolResult":
        return type(self)(
            content,
            is_error=self.is_error,
            metadata=self.metadata,
        )


class Schema(ABC):
    """Abstract base for JSON Schema fragments describing tool parameters."""

    @staticmethod
    def resolve_json_schema_type(t: Any) -> str | None:
        if isinstance(t, list):
            return next((x for x in t if x != "null"), None)
        return t  # type: ignore[return-value]

    @staticmethod
    def subpath(path: str, key: str) -> str:
        return f"{path}.{key}" if path else key

    @staticmethod
    def validate_json_schema_value(
        val: Any, schema: dict[str, Any], path: str = ""
    ) -> list[str]:
        raw_type = schema.get("type")
        nullable = (isinstance(raw_type, list) and "null" in raw_type) or schema.get(
            "nullable", False
        )
        t = Schema.resolve_json_schema_type(raw_type)
        label = path or "parameter"

        if nullable and val is None:
            return []
        if t == "integer" and (not isinstance(val, int) or isinstance(val, bool)):
            return [f"{label} should be integer"]
        if t == "number" and (
            not isinstance(val, _JSON_TYPE_MAP["number"]) or isinstance(val, bool)
        ):
            return [f"{label} should be number"]
        if (
            t in _JSON_TYPE_MAP
            and t not in ("integer", "number")
            and not isinstance(val, _JSON_TYPE_MAP[t])
        ):
            return [f"{label} should be {t}"]

        errors: list[str] = []
        if "enum" in schema and val not in schema["enum"]:
            errors.append(f"{label} must be one of {schema['enum']}")
        if t in ("integer", "number"):
            if "minimum" in schema and val < schema["minimum"]:
                errors.append(f"{label} must be >= {schema['minimum']}")
            if "maximum" in schema and val > schema["maximum"]:
                errors.append(f"{label} must be <= {schema['maximum']}")
        if t == "string":
            if "minLength" in schema and len(val) < schema["minLength"]:
                errors.append(f"{label} must be at least {schema['minLength']} chars")
            if "maxLength" in schema and len(val) > schema["maxLength"]:
                errors.append(f"{label} must be at most {schema['maxLength']} chars")
        if t == "object":
            props = schema.get("properties", {})
            for k in schema.get("required", []):
                if k not in val:
                    errors.append(f"missing required {Schema.subpath(path, k)}")
            for k, v in val.items():
                if k in props:
                    errors.extend(
                        Schema.validate_json_schema_value(
                            v, props[k], Schema.subpath(path, k)
                        )
                    )
        if t == "array":
            if "minItems" in schema and len(val) < schema["minItems"]:
                errors.append(f"{label} must have at least {schema['minItems']} items")
            if "maxItems" in schema and len(val) > schema["maxItems"]:
                errors.append(f"{label} must be at most {schema['maxItems']} items")
            if "items" in schema:
                prefix = f"{path}[{{}}]" if path else "[{}]"
                for i, item in enumerate(val):
                    errors.extend(
                        Schema.validate_json_schema_value(
                            item, schema["items"], prefix.format(i)
                        )
                    )
        return errors

    @staticmethod
    def fragment(value: Any) -> dict[str, Any]:
        to_js = getattr(value, "to_json_schema", None)
        if callable(to_js):
            return to_js()
        if isinstance(value, dict):
            return value
        raise TypeError(f"Expected schema object or dict, got {type(value).__name__}")

    @abstractmethod
    def to_json_schema(self) -> dict[str, Any]: ...

    def validate_value(self, value: Any, path: str = "") -> list[str]:
        return Schema.validate_json_schema_value(value, self.to_json_schema(), path)


def format_invalid_input(tool_name: str, errors: list[str]) -> str:
    """The one message a rejected tool call produces.

    Shape ported from the Rotifer Protocol CLI (measured 2026-11-27): error
    code first, then which contract was violated, then one line per offending
    field, then an explicit statement that nothing ran plus what to do next.

    The "nothing was run" line is the load-bearing one. A rejected call never
    reaches ``execute``, but a model reading a bare field list cannot tell a
    pre-flight rejection from a partial execution and guesses the wrong
    recovery.

    Two deliberate departures from the original. The leading ``Error:`` stays
    because the runner, the session reducer and the evidence ledger all key
    off it. And each line keeps the accepted values where the schema declares
    them: the original says "must be equal to one of the allowed values" and
    then withholds them, which costs the caller another round trip to find
    out what it should have passed.
    """

    detail = "\n".join(f"  - {error}" for error in errors)
    return (
        f"Error: INVALID_INPUT — the input does not match `{tool_name}`'s "
        f"inputSchema\n{detail}\n"
        f"Nothing was run. Fix the field(s) above and call `{tool_name}` again."
    )


class Tool(ABC):
    """Agent capability: read files, run commands, etc."""

    _TYPE_MAP = {
        "string": str,
        "integer": int,
        "number": (int, float),
        "boolean": bool,
        "array": list,
        "object": dict,
    }
    _BOOL_TRUE = frozenset(("true", "1", "yes"))
    _BOOL_FALSE = frozenset(("false", "0", "no"))

    @staticmethod
    def _resolve_type(t: Any) -> str | None:
        return Schema.resolve_json_schema_type(t)

    @property
    @abstractmethod
    def name(self) -> str: ...

    @property
    @abstractmethod
    def description(self) -> str: ...

    @property
    @abstractmethod
    def parameters(self) -> dict[str, Any]: ...

    @property
    def read_only(self) -> bool:
        return False

    @property
    def timeout_s(self) -> float | None:
        """Wall-clock budget for one ``execute()`` call, or ``None`` for none.

        Declared here rather than enforced here: the runner arms the deadline
        around dispatch and turns its expiry into a structured ``TOOL_TIMEOUT``
        result the model can read and react to — never an exception that ends
        the run. A tool that owns a finer-grained budget internally (MCP's
        per-call timeout) simply leaves this ``None``.
        """
        return None

    @property
    def waits(self) -> bool:
        """Whether the tool waits on work running elsewhere (sub-agents).

        Its result repeating is expected while that work goes on, so it does
        not count toward the runner's no-progress stop.
        """
        return False

    @property
    def concurrency_safe(self) -> bool:
        return self.read_only and not self.exclusive

    @property
    def exclusive(self) -> bool:
        return False

    def presentation_detail(self, arguments: dict[str, Any]) -> str | None:
        """Return a safe one-line summary for ``ToolStarted`` presentation.

        ``None`` delegates to the protocol's conservative generic summary.
        Returning an empty string explicitly suppresses argument presentation.
        Tools whose arguments may contain credentials or signed URLs should
        override this method instead of relying on generic inference.
        """

        return None

    @abstractmethod
    async def execute(self, **kwargs: Any) -> Any: ...

    def _cast_object(self, obj: Any, schema: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(obj, dict):
            return obj
        props = schema.get("properties", {})
        return {
            k: self._cast_value(v, props[k]) if k in props else v
            for k, v in obj.items()
        }

    def cast_params(self, params: dict[str, Any]) -> dict[str, Any]:
        schema = self.parameters or {}
        if schema.get("type", "object") != "object":
            return params
        return self._cast_object(params, schema)

    def _cast_value(self, val: Any, schema: dict[str, Any]) -> Any:
        t = self._resolve_type(schema.get("type"))

        if t == "boolean" and isinstance(val, bool):
            return val
        if t == "integer" and isinstance(val, int) and not isinstance(val, bool):
            return val
        if t in self._TYPE_MAP and t not in ("boolean", "integer", "array", "object"):
            expected = self._TYPE_MAP[t]
            if isinstance(val, expected):
                return val

        if isinstance(val, str) and t in ("integer", "number"):
            try:
                return int(val) if t == "integer" else float(val)
            except ValueError:
                return val

        if t == "string":
            return val if val is None else str(val)

        if t == "boolean" and isinstance(val, str):
            low = val.lower()
            if low in self._BOOL_TRUE:
                return True
            if low in self._BOOL_FALSE:
                return False
            return val

        if t == "array" and isinstance(val, list):
            items = schema.get("items")
            return [self._cast_value(x, items) for x in val] if items else val

        if t == "object" and isinstance(val, dict):
            return self._cast_object(val, schema)

        return val

    def validate_params(self, params: dict[str, Any]) -> list[str]:
        if not isinstance(params, dict):
            return [f"parameters must be an object, got {type(params).__name__}"]
        schema = self.parameters or {}
        if schema.get("type", "object") != "object":
            raise ValueError(f"Schema must be object type, got {schema.get('type')!r}")
        return Schema.validate_json_schema_value(
            params, {**schema, "type": "object"}, ""
        )

    def unknown_param_names(self, params: dict[str, Any]) -> list[str]:
        """Report extra top-level names on a tool with a closed parameter set.

        Native tools with named parameters default to a closed set. An open
        schema or a schema that validates names by pattern owns its own extras.
        """
        if not isinstance(params, dict):
            return []
        schema = self.parameters or {}
        props = schema.get("properties", {})
        if schema.get("additionalProperties", not props) is not False:
            return []
        if schema.get("patternProperties"):
            return []
        return [key for key in params if key not in props]

    def to_schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


def tool_parameters(schema: dict[str, Any]) -> Callable[[type[_ToolT]], type[_ToolT]]:
    """Class decorator: attach JSON Schema and inject a concrete ``parameters`` property."""

    def decorator(cls: type[_ToolT]) -> type[_ToolT]:
        frozen = deepcopy(schema)

        @property
        def parameters(self: Any) -> dict[str, Any]:
            return deepcopy(frozen)

        cls._tool_parameters_schema = deepcopy(frozen)
        cls.parameters = parameters  # type: ignore[assignment]

        abstract = getattr(cls, "__abstractmethods__", None)
        if abstract is not None and "parameters" in abstract:
            cls.__abstractmethods__ = frozenset(abstract - {"parameters"})  # type: ignore[misc]

        return cls

    return decorator
