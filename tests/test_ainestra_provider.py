"""Pin the Ainestra Cloud provider as a mirror of the Opper/Requesty gateways.

Ainestra Cloud is an OpenAI-compatible multi-model gateway wired on the generic
``openai_compat`` path (``https://api.ainestracloud.com/v1``). These tests pin
its registry metadata, egress classification, multi-group ``<route_slug>/<model>``
prefix preservation, no-ambient-credential invariant, and optional explicit
Anthropic Messages protocol wiring.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.config import (  # noqa: E402
    AgentDefaults,
    AgentsConfig,
    DeepCodeConfig,
    ProviderConfig,
    ProvidersConfig,
    make_llm_provider,
)
from core.providers.anthropic import AnthropicProvider  # noqa: E402
from core.providers.model_compat import resolve_model_compat  # noqa: E402
from core.providers.openai_compat import OpenAICompatProvider  # noqa: E402
from core.providers.registry import find_by_name  # noqa: E402

AINESTRA = find_by_name("ainestra")
REQUESTY = find_by_name("requesty")
FORGE = find_by_name("forge")


# ---- registry --------------------------------------------------------------


def test_ainestra_is_registered() -> None:
    assert AINESTRA is not None
    assert AINESTRA.name == "ainestra"
    assert AINESTRA.display_name == "Ainestra Cloud"
    assert hasattr(ProvidersConfig(), "ainestra")


def test_ainestra_mirrors_the_generic_gateway_wiring() -> None:
    assert AINESTRA is not None and REQUESTY is not None
    assert AINESTRA.backend == REQUESTY.backend == "openai_compat"
    assert AINESTRA.is_gateway is True
    assert AINESTRA.endpoint_class == "gateway"
    assert AINESTRA.is_local is False
    assert AINESTRA.is_oauth is False


def test_ainestra_provider_specific_endpoint() -> None:
    assert AINESTRA is not None
    assert AINESTRA.default_api_base == "https://api.ainestracloud.com/v1"
    assert AINESTRA.env_key == "AINESTRA_API_KEY"
    assert AINESTRA.detect_by_base_keyword == "ainestracloud.com"


def test_ainestra_does_not_borrow_another_gateways_key_prefix() -> None:
    assert AINESTRA is not None
    assert AINESTRA.detect_by_key_prefix == ""


def test_ainestra_keeps_multi_group_route_prefix() -> None:
    """Unlike Forge, a ``<route_slug>/`` prefix selects a specific route group."""
    assert AINESTRA is not None and FORGE is not None
    assert FORGE.strip_model_prefix is True
    assert AINESTRA.strip_model_prefix is False
    compat = resolve_model_compat(
        model_name="glm/glm-5.2", spec=AINESTRA, reasoning_effort=None
    )
    assert compat.model_name == "glm/glm-5.2"


def test_ainestra_egress_classification_handles_default_and_overrides() -> None:
    assert AINESTRA is not None
    assert (
        AINESTRA.resolve_endpoint_class("https://api.ainestracloud.com/v1") == "gateway"
    )
    assert AINESTRA.resolve_endpoint_class("https://relay.example.com/v1") == "unknown"
    assert AINESTRA.resolve_endpoint_class("http://127.0.0.1:8080/v1") == "local"


def test_make_llm_provider_builds_ainestra_without_mutating_environ(
    monkeypatch,
) -> None:
    assert AINESTRA is not None
    monkeypatch.delenv(AINESTRA.env_key, raising=False)
    before = dict(os.environ)

    config = DeepCodeConfig(
        agents=AgentsConfig(
            defaults=AgentDefaults(provider="ainestra", model="deepseek-v4-pro")
        ),
        providers=ProvidersConfig(ainestra=ProviderConfig(api_key="test-ainestra-key")),
    )
    provider = make_llm_provider(config)

    assert isinstance(provider, OpenAICompatProvider)
    assert provider.api_base == "https://api.ainestracloud.com/v1"
    assert provider.default_model == "deepseek-v4-pro"
    assert dict(os.environ) == before
    assert AINESTRA.env_key not in os.environ


def test_ainestra_supports_explicit_anthropic_messages_protocol() -> None:
    config = DeepCodeConfig(
        agents=AgentsConfig(
            defaults=AgentDefaults(provider="ainestra", model="claude-fable-5")
        ),
        providers=ProvidersConfig(
            ainestra=ProviderConfig(
                api_key="test-ainestra-key",
                api_base="https://api.ainestracloud.com",
                protocol="anthropic_messages",
            )
        ),
    )
    provider = make_llm_provider(config)

    assert isinstance(provider, AnthropicProvider)
    assert provider.api_base == "https://api.ainestracloud.com"
    assert provider.default_model == "claude-fable-5"
