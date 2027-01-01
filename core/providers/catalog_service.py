"""Dynamic model discovery with a durable last-known-good cache."""

from __future__ import annotations

import hashlib
import json
import os
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from core.config import ManualModelConfig, deepcode_home
from core.file_lock import exclusive_file_lock
from core.observability.records import hide_url_secrets
from core.private_storage import ensure_private_directory, open_private_file
from core.providers.catalog import known_model_ids, resolve_model_info
from core.providers.profiles import ConnectionResolver, ResolvedConnection
from core.providers.revisions import credential_digest
from core.providers.reasoning import (
    ModelReasoningCapabilities,
    infer_reasoning_capabilities,
    declared_reasoning_capabilities,
)


@dataclass(frozen=True, slots=True)
class CatalogModel:
    id: str
    name: str
    context_window: int
    max_output_tokens: int
    supported_parameters: tuple[str, ...] = ()
    reasoning: ModelReasoningCapabilities | None = None
    input_modalities: tuple[str, ...] | None = None
    tool_calling: bool | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "contextWindow": self.context_window,
            "maxOutputTokens": self.max_output_tokens,
            "supportedParameters": list(self.supported_parameters),
            "reasoning": self.reasoning.to_dict() if self.reasoning else None,
            **(
                {"inputModalities": list(self.input_modalities)}
                if self.input_modalities is not None
                else {}
            ),
            **(
                {"toolCalling": self.tool_calling}
                if self.tool_calling is not None
                else {}
            ),
        }

    @classmethod
    def from_dict(cls, value: Any) -> CatalogModel | None:
        if not isinstance(value, dict) or not value.get("id"):
            return None
        model_id = str(value["id"])
        fallback = resolve_model_info(model_id)
        try:
            return cls(
                id=model_id,
                name=str(value.get("name") or model_id),
                context_window=int(
                    value.get("contextWindow") or fallback.context_window
                ),
                max_output_tokens=int(
                    value.get("maxOutputTokens") or fallback.max_output_tokens
                ),
                supported_parameters=tuple(
                    str(item)
                    for item in value.get("supportedParameters", [])
                    if isinstance(item, str)
                ),
                input_modalities=tuple(value["inputModalities"])
                if value.get("inputModalities") is not None
                else None,
                tool_calling=value.get("toolCalling"),
                reasoning=(
                    ModelReasoningCapabilities.from_dict(value.get("reasoning"))
                    or infer_reasoning_capabilities(
                        model_id,
                        supported_parameters=value.get("supportedParameters", ()),
                    )
                ),
            )
        except (TypeError, ValueError):
            return None


@dataclass(frozen=True, slots=True)
class ModelCatalog:
    connection_id: str
    models: tuple[CatalogModel, ...]
    source: str
    stale: bool = False
    error: str | None = None
    refreshed_at: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "connectionId": self.connection_id,
            "models": [model.to_dict() for model in self.models],
            "source": self.source,
            "stale": self.stale,
            "error": self.error,
            "refreshedAt": self.refreshed_at,
        }


class ModelCatalogService:
    """Discover provider models without putting network I/O on the Turn path."""

    def __init__(
        self,
        path: Path | str | None = None,
        *,
        ttl_seconds: int = 3600,
        timeout_seconds: float = 10.0,
    ) -> None:
        self.path = (
            Path(path).expanduser().resolve()
            if path is not None
            else deepcode_home() / "model_catalog_cache.json"
        )
        self.lock_path = self.path.with_suffix(self.path.suffix + ".lock")
        self.ttl_seconds = ttl_seconds
        self.timeout_seconds = timeout_seconds

    @staticmethod
    def catalog_revision(connection: ResolvedConnection) -> str:
        """Cache key for a connection's model catalog.

        ``connection_revision`` deliberately fingerprints only executable
        settings: it gates admitted Turns, so editing a model list must not
        abort work in flight. But the catalog's CONTENT also depends on the
        catalog mode and the declared entries — keying the cache on the
        executable fingerprint alone served a stale listing (up to the TTL)
        after switching a connection to a manual list or editing a
        declaration. Model access can also change on key rotation, even
        when the endpoint and all executable settings stay the same.
        """
        payload = json.dumps(
            {
                "connection": ConnectionResolver.connection_revision(connection),
                "credentialDigest": credential_digest(connection.api_key),
                "modelCatalog": connection.model_catalog_setting,
                "entries": [
                    entry.model_dump(by_alias=True, exclude_none=True)
                    for entry in connection.manual_model_entries
                ],
            },
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode()
        return hashlib.sha256(payload).hexdigest()[:16]

    def list_models(
        self,
        connection: ResolvedConnection,
        *,
        refresh: bool = False,
    ) -> ModelCatalog:
        catalog_revision = self.catalog_revision(connection)
        cached = self._cached(connection.id, catalog_revision)
        now = time.time()
        if (
            cached is not None
            and not refresh
            and cached.refreshed_at is not None
            and now - cached.refreshed_at <= self.ttl_seconds
        ):
            return cached

        if connection.model_catalog == "manual":
            models = self._fallback_models(connection)
            return ModelCatalog(connection.id, models, "manual", refreshed_at=now)

        try:
            models = self._fetch(connection)
            if not models:
                raise ValueError("provider returned an empty model catalog")
            result = ModelCatalog(
                connection.id,
                tuple(
                    sorted(
                        self._apply_declarations(connection, models),
                        key=lambda item: item.id.lower(),
                    )
                ),
                "remote",
                refreshed_at=now,
            )
            self._store(result, catalog_revision)
            return result
        except Exception as exc:  # noqa: BLE001 - stale cache is deliberate UX
            detail = catalog_error(exc)
            if cached is not None:
                return ModelCatalog(
                    connection.id,
                    cached.models,
                    cached.source,
                    stale=True,
                    error=detail,
                    refreshed_at=cached.refreshed_at,
                )
            return ModelCatalog(
                connection.id,
                self._fallback_models(connection),
                "fallback",
                stale=True,
                error=detail,
                refreshed_at=None,
            )

    def test_connection(self, connection: ResolvedConnection) -> dict[str, Any]:
        started = time.monotonic()
        catalog = self.list_models(connection, refresh=True)
        ok = catalog.source == "remote" and not catalog.stale
        return {
            "connectionId": connection.id,
            "ok": ok,
            "latencyMs": round((time.monotonic() - started) * 1000),
            "modelCount": len(catalog.models),
            "error": None if ok else catalog.error,
        }

    def cached_model(
        self,
        connection: ResolvedConnection,
        model_id: str,
    ) -> CatalogModel | None:
        """Read last-known-good metadata without network I/O.

        A manual declaration that actually declares something (label,
        capacities, efforts) outranks any remote snapshot: the user wrote it
        down explicitly, and execution profiles must honor it offline.
        """

        declared = next(
            (
                entry
                for entry in connection.manual_model_entries
                if entry.id == model_id and _has_declarations(entry)
            ),
            None,
        )
        if declared is not None:
            return _declared_model(declared)
        cached = self._cached(connection.id, self.catalog_revision(connection))
        if cached is None:
            return None
        return next((model for model in cached.models if model.id == model_id), None)

    def probe(self, connection: ResolvedConnection) -> tuple[CatalogModel, ...]:
        """One-shot discovery against exactly this connection value.

        Nothing is cached and nothing is stored — discovery returns
        candidates the caller may adopt (the dsh rule), and the connection
        may be an unsaved editor form rather than a configured one.
        """
        return tuple(sorted(self._fetch(connection), key=lambda item: item.id.lower()))

    def _fetch(self, connection: ResolvedConnection) -> tuple[CatalogModel, ...]:
        if connection.spec.requires_api_key and not connection.is_configured:
            raise ValueError(f"{connection.spec.label} requires an API key")
        url, headers = _catalog_request(connection)
        origin = httpx.URL(url)

        def same_origin_only(request: httpx.Request) -> None:
            # On a cross-origin redirect httpx drops Authorization but keeps
            # x-api-key and extra headers, which carry credentials too.
            if (request.url.scheme, request.url.host, request.url.port) != (
                origin.scheme,
                origin.host,
                origin.port,
            ):
                raise ValueError(
                    f"model catalog redirected to another host ({request.url.host})"
                )

        with httpx.Client(
            timeout=self.timeout_seconds,
            follow_redirects=True,
            event_hooks={"request": [same_origin_only]},
        ) as client:
            response = client.get(url, headers=headers)
            response.raise_for_status()
            payload = response.json()
        if isinstance(payload, dict) and payload.get("error"):
            # A gateway can return HTTP 200 with a partial list and an error.
            # Do not cache it or echo a provider message that may contain a key.
            raise ValueError("provider returned an error in the model catalog")
        # Some servers answer with the bare list.
        rows = (
            payload.get("data", payload.get("models"))
            if isinstance(payload, dict)
            else payload
        )
        if not isinstance(rows, list):
            raise TypeError("provider model response has no data array")
        parsed = tuple(
            model
            for row in rows
            if isinstance(row, dict)
            for model in [_parse_model(row)]
            if model is not None
        )
        return parsed

    @staticmethod
    def _apply_declarations(
        connection: ResolvedConnection,
        models: tuple[CatalogModel, ...],
    ) -> tuple[CatalogModel, ...]:
        """Overlay per-model declarations onto a discovered catalog.

        A declaration is what the user wrote down about a model, so it wins
        wherever it speaks — and it must win in the LISTING too, not only in
        ``cached_model``. Otherwise the picker advertises a remote context
        window while the Turn runs with the declared one, and the number the
        user set to avoid overflow never appears anywhere they can see it.
        """
        declared = {
            entry.id: entry
            for entry in connection.manual_model_entries
            if _has_declarations(entry)
        }
        if not declared:
            return models
        return tuple(
            _declared_model(declared[model.id], base=model)
            if model.id in declared
            else model
            for model in models
        )

    def _fallback_models(
        self, connection: ResolvedConnection
    ) -> tuple[CatalogModel, ...]:
        if connection.manual_model_entries:
            return tuple(
                _declared_model(entry) for entry in connection.manual_model_entries
            )
        prefix = f"{connection.provider_name}/"
        requested = [
            model_id
            for model_id in known_model_ids()
            if connection.provider_name == "openrouter"
            or model_id.startswith(prefix)
            or _looks_native(model_id, connection.provider_name)
        ]
        return tuple(_offline_model(model_id) for model_id in dict.fromkeys(requested))

    def _cached(
        self,
        connection_id: str,
        connection_revision: str,
    ) -> ModelCatalog | None:
        data = self._read_cache().get("connections", {}).get(connection_id)
        if (
            not isinstance(data, dict)
            or data.get("connectionRevision") != connection_revision
        ):
            return None
        models = tuple(
            parsed
            for value in data.get("models", [])
            for parsed in [CatalogModel.from_dict(value)]
            if parsed is not None
        )
        if not models:
            return None
        refreshed = data.get("refreshedAt")
        return ModelCatalog(
            connection_id,
            models,
            str(data.get("source") or "cache"),
            refreshed_at=float(refreshed) if refreshed is not None else None,
        )

    def _store(self, catalog: ModelCatalog, connection_revision: str) -> None:
        with exclusive_file_lock(self.lock_path):
            data = self._read_cache()
            connections = data.get("connections", {})
            if not isinstance(connections, dict):
                connections = {}
            connections[catalog.connection_id] = {
                "connectionRevision": connection_revision,
                "source": catalog.source,
                "refreshedAt": catalog.refreshed_at,
                "models": [model.to_dict() for model in catalog.models],
            }
            self._replace({"version": 1, "connections": connections})

    def _read_cache(self) -> dict[str, Any]:
        if not self.path.is_file():
            return {"version": 1, "connections": {}}
        try:
            value = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {"version": 1, "connections": {}}
        return value if isinstance(value, dict) else {"version": 1, "connections": {}}

    def _replace(self, value: dict[str, Any]) -> None:
        ensure_private_directory(self.path.parent)
        temporary = self.path.with_name(f".{self.path.name}.{uuid.uuid4().hex}.tmp")
        descriptor = open_private_file(
            temporary,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL,
        )
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                json.dump(value, handle, indent=2, ensure_ascii=False)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, self.path)
            try:
                os.chmod(self.path, 0o600)
            except OSError:
                pass
        finally:
            try:
                temporary.unlink()
            except FileNotFoundError:
                pass


def _catalog_request(connection: ResolvedConnection) -> tuple[str, dict[str, str]]:
    headers = dict(connection.extra_headers)
    if connection.model_catalog == "anthropic":
        base = (connection.api_base or "https://api.anthropic.com").rstrip("/")
        url = f"{base}/v1/models" if not base.endswith("/v1") else f"{base}/models"
        if connection.api_key:
            headers["x-api-key"] = connection.api_key
        headers.setdefault("anthropic-version", "2023-06-01")
        return url, headers

    if connection.model_catalog == "openrouter":
        base = (connection.api_base or "https://openrouter.ai/api/v1").rstrip("/")
    elif connection.provider_name == "openai":
        base = (connection.api_base or "https://api.openai.com/v1").rstrip("/")
    else:
        if not connection.api_base:
            raise ValueError(
                f"connection '{connection.id}' needs apiBase for model discovery"
            )
        base = connection.api_base.rstrip("/")
    if connection.api_key:
        headers["Authorization"] = f"Bearer {connection.api_key}"
    return f"{base}/models", headers


def _parse_model(value: dict[str, Any]) -> CatalogModel | None:
    raw_id = value.get("id")
    if not isinstance(raw_id, str) or not raw_id.strip():
        return None
    model_id = raw_id.strip()
    fallback = resolve_model_info(model_id)
    top_provider = (
        value.get("top_provider") if isinstance(value.get("top_provider"), dict) else {}
    )
    context = (
        value.get("context_length")
        or value.get("context_window")
        # vLLM's /v1/models publishes the served window only as max_model_len.
        or value.get("max_model_len")
        or value.get("max_input_tokens")
        or fallback.context_window
    )
    output = (
        value.get("max_output_tokens")
        or top_provider.get("max_completion_tokens")
        or fallback.max_output_tokens
    )
    supported = value.get("supported_parameters", [])
    supported_parameters = (
        tuple(str(item) for item in supported if isinstance(item, str))
        if isinstance(supported, list)
        else ()
    )
    reasoning = ModelReasoningCapabilities.from_dict(value.get("reasoning"))
    if reasoning is None:
        reasoning = infer_reasoning_capabilities(
            model_id,
            supported_parameters=supported_parameters,
        )
    return CatalogModel(
        id=model_id,
        name=str(value.get("name") or value.get("display_name") or model_id),
        context_window=max(1, int(context)),
        max_output_tokens=max(1, int(output)),
        supported_parameters=supported_parameters,
        reasoning=reasoning,
    )


def _offline_model(model_id: str) -> CatalogModel:
    info = resolve_model_info(model_id)
    return CatalogModel(
        id=model_id,
        name=model_id,
        context_window=info.context_window,
        max_output_tokens=info.max_output_tokens,
        reasoning=infer_reasoning_capabilities(model_id),
    )


def _has_declarations(entry: ManualModelConfig) -> bool:
    """True when the entry declares more than its id."""
    return (
        entry.label is not None
        or entry.context_window is not None
        or entry.max_output_tokens is not None
        or entry.reasoning_efforts is not None
        or entry.input_modalities is not None
        or entry.tool_calling is not None
        or bool(entry.compat.model_dump(exclude_none=True))
    )


def _declared_model(
    entry: "ManualModelConfig",
    *,
    base: CatalogModel | None = None,
) -> CatalogModel:
    """A manually declared model: the declaration wins field by field, and
    anything it leaves unsaid falls through — to the discovered row when
    overlaying a remote catalog, otherwise to the built-in cascade."""
    base = base if base is not None else _offline_model(entry.id)
    reasoning = declared_reasoning_capabilities(
        entry.reasoning_efforts, base.reasoning or ModelReasoningCapabilities()
    )
    return CatalogModel(
        id=entry.id,
        name=entry.label or base.name,
        context_window=entry.context_window or base.context_window,
        max_output_tokens=entry.max_output_tokens or base.max_output_tokens,
        reasoning=reasoning,
        supported_parameters=base.supported_parameters,
        input_modalities=tuple(entry.input_modalities)
        if entry.input_modalities is not None
        else base.input_modalities,
        tool_calling=entry.tool_calling
        if entry.tool_calling is not None
        else base.tool_calling,
    )


def _looks_native(model_id: str, provider_name: str) -> bool:
    lower = model_id.lower()
    markers = {
        "openai": ("gpt-", "o1", "o3", "o4"),
        "anthropic": ("claude-",),
        "bedrock": (
            "anthropic.",
            "us.anthropic.",
            "eu.anthropic.",
            "au.anthropic.",
            "jp.anthropic.",
            "global.anthropic.",
        ),
        "gemini": ("gemini-",),
        "deepseek": ("deepseek-",),
        "dashscope": ("qwen",),
    }
    return lower.startswith(markers.get(provider_name, ()))


def catalog_error(exc: Exception) -> str:
    """Why a model list could not be read, in words for the person who asked."""
    if isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code
        if status in {401, 403}:
            return f"The server did not accept the key, or needs one (HTTP {status})"
        return f"HTTP {status} from model catalog"
    if isinstance(exc, httpx.TimeoutException):
        return "The server did not answer in time"
    if isinstance(exc, httpx.UnsupportedProtocol):
        return "The address must start with http:// or https://"
    if isinstance(exc, httpx.LocalProtocolError):
        # Its text quotes the header, and with it the key.
        return "The key or a header holds a character that cannot be sent"
    if isinstance(exc, httpx.TransportError):
        reason = hide_url_secrets(str(exc) or type(exc).__name__)
        return f"Could not connect to the server ({reason[:250]})"
    if isinstance(exc, json.JSONDecodeError):
        return "The server answered with something other than a model list"
    if isinstance(exc, ValueError):
        return str(exc)[:300]
    return f"{type(exc).__name__}: {exc}"[:300]


__all__ = ["CatalogModel", "ModelCatalog", "ModelCatalogService", "catalog_error"]
