from __future__ import annotations

import stat
from dataclasses import replace
from pathlib import Path

import httpx
import pytest

from core.config import DeepCodeConfig
from core.providers.catalog_service import CatalogModel, ModelCatalogService
from core.providers.credentials import CredentialStore
from core.providers.profiles import ConnectionResolver
from core.providers.reasoning import ModelReasoningCapabilities


def _connection(
    tmp_path: Path,
    *,
    connection_id: str = "router-test",
    catalog: str = "openrouter",
    manual_models: list[str] | None = None,
):
    credentials = CredentialStore(tmp_path / "credentials.json")
    credentials.set(connection_id, "catalog-test-secret")
    config = DeepCodeConfig.model_validate(
        {
            "providers": {
                "profiles": {
                    connection_id: {
                        "template": "openrouter",
                        "modelCatalog": catalog,
                        "manualModels": manual_models or [],
                    }
                }
            }
        }
    )
    return ConnectionResolver(config, credentials).resolve_connection(connection_id)


def test_remote_catalog_is_cached_and_refresh_falls_back_to_last_known_good(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cache_path = tmp_path / "model_catalog_cache.json"
    connection = _connection(tmp_path)
    service = ModelCatalogService(cache_path, ttl_seconds=3600)
    discovered = (
        CatalogModel(
            id="moonshotai/kimi-k2.6",
            name="Kimi K2.6",
            context_window=262_144,
            max_output_tokens=65_536,
            supported_parameters=("tools",),
            # Stated explicitly so the round-trip below compares like with
            # like: rehydration infers capabilities only when the payload
            # carries none, and this test is about caching, not inference.
            reasoning=ModelReasoningCapabilities(default_enabled=True),
        ),
    )
    monkeypatch.setattr(service, "_fetch", lambda _connection: discovered)

    remote = service.list_models(connection)

    assert remote.models == discovered
    assert service.cached_model(connection, "moonshotai/kimi-k2.6") == discovered[0]
    assert remote.source == "remote"
    assert remote.stale is False
    assert stat.S_IMODE(cache_path.stat().st_mode) == 0o600
    assert "catalog-test-secret" not in cache_path.read_text(encoding="utf-8")

    cached_service = ModelCatalogService(cache_path, ttl_seconds=3600)

    def offline(_connection):
        raise OSError("network unavailable")

    monkeypatch.setattr(cached_service, "_fetch", offline)
    cached = cached_service.list_models(connection)
    stale = cached_service.list_models(connection, refresh=True)

    assert cached.models == discovered
    assert cached.stale is False
    assert stale.models == discovered
    assert stale.source == "remote"
    assert stale.stale is True
    assert stale.error == "OSError: network unavailable"


def test_manual_catalog_is_offline_and_preserves_declared_order(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    connection = _connection(
        tmp_path,
        connection_id="manual-router",
        catalog="manual",
        manual_models=[
            "moonshotai/kimi-k2.6",
            "openai/gpt-5-mini",
            "moonshotai/kimi-k2.6",
        ],
    )
    service = ModelCatalogService(tmp_path / "cache.json")

    def unexpected_network(_connection):
        raise AssertionError("manual catalogs must not use the network")

    monkeypatch.setattr(service, "_fetch", unexpected_network)
    result = service.list_models(connection, refresh=True)

    assert [model.id for model in result.models] == [
        "moonshotai/kimi-k2.6",
        "openai/gpt-5-mini",
    ]
    assert result.source == "manual"
    assert result.stale is False
    assert result.error is None


def test_cache_is_invalidated_when_connection_routing_changes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    connection = _connection(tmp_path)
    service = ModelCatalogService(tmp_path / "cache.json", ttl_seconds=3600)
    calls: list[str | None] = []

    def fetch(candidate):
        calls.append(candidate.api_base)
        return (
            CatalogModel(
                id=f"model-{len(calls)}",
                name="Model",
                context_window=8192,
                max_output_tokens=1024,
            ),
        )

    monkeypatch.setattr(service, "_fetch", fetch)
    first = service.list_models(connection)
    changed = replace(connection, api_base="https://different.example/v1")
    second = service.list_models(changed)

    assert [model.id for model in first.models] == ["model-1"]
    assert [model.id for model in second.models] == ["model-2"]
    assert calls == [
        connection.api_base,
        "https://different.example/v1",
    ]


def test_catalog_fetch_follows_redirects_only_on_the_same_origin(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Anthropic sends its key as x-api-key, which httpx (unlike Authorization)
    # keeps on a cross-origin redirect; extra headers may carry credentials too.
    connection = replace(
        _connection(tmp_path, catalog="anthropic"),
        api_base="https://api.example.com",
        extra_headers={"X-Custom-Auth": "header-secret"},
    )
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path == "/v1/models":
            return httpx.Response(307, headers={"Location": "/v1/models/"})
        if request.url.host == "api.example.com":
            return httpx.Response(
                302, headers={"Location": "https://elsewhere.example/v1/models"}
            )
        return httpx.Response(200, json={"data": [{"id": "model-a"}]})

    real_client = httpx.Client
    monkeypatch.setattr(
        "core.providers.catalog_service.httpx.Client",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )

    with pytest.raises(ValueError, match="another host"):
        ModelCatalogService(tmp_path / "cache.json").probe(connection)

    assert [str(request.url) for request in requests] == [
        "https://api.example.com/v1/models",
        "https://api.example.com/v1/models/",
    ]


@pytest.mark.parametrize("bare", [False, True], ids=["in data", "bare list"])
def test_catalog_reads_the_served_window_from_vllm_max_model_len(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    bare: bool,
) -> None:
    # vLLM's /v1/models reports the window it was started with only as
    # max_model_len; ignoring it falls back to a generic 128k+ guess.
    config = DeepCodeConfig.model_validate(
        {
            "providers": {
                "profiles": {
                    "local-vllm": {
                        "template": "vllm",
                        "apiBase": "http://127.0.0.1:8000/v1",
                        "auth": "none",
                    }
                }
            }
        }
    )
    connection = ConnectionResolver(
        config, CredentialStore(tmp_path / "credentials.json")
    ).resolve_connection("local-vllm")

    def handler(request: httpx.Request) -> httpx.Response:
        rows = [
            {
                "id": "Qwen/Qwen2.5-7B-Instruct",
                "object": "model",
                "owned_by": "vllm",
                "max_model_len": 16384,
            }
        ]
        return httpx.Response(
            200, json=rows if bare else {"object": "list", "data": rows}
        )

    real_client = httpx.Client
    monkeypatch.setattr(
        "core.providers.catalog_service.httpx.Client",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )

    (model,) = ModelCatalogService(tmp_path / "cache.json").probe(connection)

    assert model.id == "Qwen/Qwen2.5-7B-Instruct"
    assert model.context_window == 16384


def test_catalog_error_envelope_does_not_replace_last_good_models(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    connection = _connection(tmp_path)
    service = ModelCatalogService(tmp_path / "cache.json")
    payload = {"data": [{"id": "working", "max_model_len": 16384}], "error": None}

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload)

    real_client = httpx.Client
    monkeypatch.setattr(
        "core.providers.catalog_service.httpx.Client",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )
    assert service.test_connection(connection)["ok"]
    payload.update(
        error={"message": "invalid key: catalog-test-secret"},
        data=[{"id": "partial"}],
    )
    result = service.test_connection(connection)
    assert not result["ok"]
    assert "catalog-test-secret" not in result["error"]
    (cached,) = service.list_models(connection).models
    assert cached.id == "working"
    assert cached.context_window == 16384

    rotated = replace(connection, api_key="new-key")
    assert service.list_models(rotated).source == "fallback"
    assert service.cached_model(rotated, "working") is None

    payload["data"] = []
    with pytest.raises(ValueError, match="model catalog"):
        service.probe(connection)


def test_rotating_a_key_invalidates_catalog_but_not_turn_revision(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    connection = _connection(tmp_path)
    rotated = replace(connection, api_key="rotated-test-secret")
    service = ModelCatalogService(tmp_path / "cache.json")

    def fetch(candidate):
        model_id = "first" if candidate.api_key == connection.api_key else "second"
        return (CatalogModel(model_id, model_id, 8192, 1024),)

    monkeypatch.setattr(service, "_fetch", fetch)
    service.list_models(connection)
    assert ConnectionResolver.connection_revision(
        connection
    ) == ConnectionResolver.connection_revision(rotated)
    assert service.cached_model(rotated, "first") is None
    assert [model.id for model in service.list_models(rotated).models] == ["second"]
    assert rotated.api_key not in service.path.read_text(encoding="utf-8")
