"""Pin the Hopscotch provider registration.

Hopscotch is an OpenAI-compatible gateway wired on the generic
``openai_compat`` path. These tests assert the gateway wiring, pin the
Hopscotch base URL and env var, and lock model id handling: ids name the
serving provider (``google-aistudio/gemini-4-neon``) and a bare id is
rejected, so the prefix must not be stripped.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.config import ProvidersConfig  # noqa: E402
from core.providers.registry import find_by_name  # noqa: E402

HOPSCOTCH = find_by_name("hopscotch")


# ---- registry --------------------------------------------------------------


def test_hopscotch_is_registered() -> None:
    assert HOPSCOTCH is not None
    assert HOPSCOTCH.name == "hopscotch"
    assert HOPSCOTCH.display_name == "Hopscotch"


def test_hopscotch_uses_the_generic_gateway_wiring() -> None:
    assert HOPSCOTCH is not None
    assert HOPSCOTCH.backend == "openai_compat"
    assert HOPSCOTCH.is_gateway is True
    assert HOPSCOTCH.endpoint_class == "gateway"
    assert HOPSCOTCH.is_local is False
    assert HOPSCOTCH.is_oauth is False


def test_hopscotch_provider_specific_endpoint() -> None:
    assert HOPSCOTCH is not None
    assert HOPSCOTCH.default_api_base == "https://api.hopscotchlabs.ai/v1"
    assert HOPSCOTCH.env_key == "HOPSCOTCH_API_KEY"
    assert HOPSCOTCH.detect_by_base_keyword == "hopscotchlabs.ai"


def test_hopscotch_is_detected_by_base_url_not_key_prefix() -> None:
    # Hopscotch is detected by its base URL, so the key prefix heuristic
    # stays empty.
    assert HOPSCOTCH is not None
    assert HOPSCOTCH.detect_by_key_prefix == ""


def test_hopscotch_keeps_the_provider_prefix() -> None:
    """The ``provider/`` part of a Hopscotch id is required.

    ``google-aistudio/gemini-4-neon`` names the provider that serves the
    model, and a bare ``gemini-4-neon`` is rejected, so stripping the prefix
    would break every request.
    """
    assert HOPSCOTCH is not None
    assert HOPSCOTCH.strip_model_prefix is False


def test_hopscotch_has_a_config_block() -> None:
    assert "hopscotch" in ProvidersConfig.model_fields
