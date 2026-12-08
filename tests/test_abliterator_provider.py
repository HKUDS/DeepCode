"""Pin the Abliterator provider as a generic OpenAI-compatible gateway.

Abliterator serves abliterated open-weight models (for example
``deepseek-v4.1-flash-abliterated`` and ``kimi-k3.1-pro-abliterated``) over
OpenAI Chat Completions. It is wired on the same generic ``openai_compat`` path
as Requesty and Opper. These tests assert that shared gateway wiring, pin the
Abliterator-specific base URL and env var, and lock the places it differs:
bare model ids (no prefix to strip), no Anthropic cache-control markers, and
no provider-level thinking switch, since the endpoint takes the standard
``reasoning_effort`` field.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
BACKEND = ROOT / "new_ui" / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from core.config import ProvidersConfig  # noqa: E402
from core.providers.registry import find_by_name  # noqa: E402

ABLITERATOR = find_by_name("abliterator")
REQUESTY = find_by_name("requesty")


# ---- registry --------------------------------------------------------------


def test_abliterator_is_registered() -> None:
    assert ABLITERATOR is not None
    assert ABLITERATOR.name == "abliterator"
    assert ABLITERATOR.display_name == "Abliterator"


def test_abliterator_mirrors_the_generic_gateway_wiring() -> None:
    assert ABLITERATOR is not None and REQUESTY is not None
    assert ABLITERATOR.backend == REQUESTY.backend == "openai_compat"
    assert ABLITERATOR.is_gateway is True
    assert ABLITERATOR.endpoint_class == "gateway"
    assert ABLITERATOR.is_local is False
    assert ABLITERATOR.is_oauth is False


def test_abliterator_provider_specific_endpoint() -> None:
    assert ABLITERATOR is not None
    assert ABLITERATOR.default_api_base == "https://abliterator.ai/v1"
    assert ABLITERATOR.env_key == "ABLITERATOR_API_KEY"
    assert ABLITERATOR.detect_by_base_keyword == "abliterator.ai"
    assert ABLITERATOR.resolve_endpoint_class("https://abliterator.ai/v1") == "gateway"


def test_abliterator_has_no_key_prefix_heuristic() -> None:
    # Abliterator keys carry no prefix another gateway uses, so key-prefix
    # detection must stay off.
    assert ABLITERATOR is not None
    assert ABLITERATOR.detect_by_key_prefix == ""


def test_abliterator_keeps_bare_model_ids() -> None:
    assert ABLITERATOR is not None
    assert ABLITERATOR.strip_model_prefix is False


def test_abliterator_sends_no_anthropic_cache_control() -> None:
    # The endpoint caches repeated prompt prefixes itself and serves no
    # Anthropic models, so the cache-control markers are not sent.
    assert ABLITERATOR is not None
    assert ABLITERATOR.supports_prompt_caching is False


def test_abliterator_uses_reasoning_effort_not_a_thinking_switch() -> None:
    assert ABLITERATOR is not None
    assert ABLITERATOR.thinking_style == ""
    assert ABLITERATOR.thinking_default_on is False


def test_abliterator_has_a_provider_config_slot() -> None:
    assert "abliterator" in ProvidersConfig.model_fields
