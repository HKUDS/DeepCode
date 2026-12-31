"""DeepCode runtime configuration (layered JSON, home base + project override).

This module is the single source of truth for DeepCode's runtime settings:
provider keys, phase-specific models, MCP servers, workspace, document
segmentation, and logger options, all in ``deepcode_config.json``.

Resolution mirrors Codex / Claude Code so ``deepcode`` runs in *any* directory:
a user-level base at ``deepcode_home()`` (``$DEEPCODE_HOME`` or ``~/.deepcode``,
cwd-independent — this is where provider keys live) is deep-merged with an
optional project-level file walked up from the cwd, which overrides the base
key by key. An explicit ``config_path`` bypasses the layering.

The schema mirrors ``nanobot.config.schema`` (camelCase keys, Pydantic
``BaseModel`` per section) and is extended with DeepCode-specific blocks
(``workspace``, ``documentSegmentation``, ``logger``, ``llmLogger``).

Public API:

- :class:`DeepCodeConfig` – parsed configuration object
- :class:`AgentDefaults`, :class:`AgentPhase`, :class:`ProviderConfig`,
  :class:`ToolsConfig`, :class:`WorkspaceConfig`,
  :class:`DocumentSegmentationConfig`, :class:`LoggerConfig`,
  :class:`DictationConfig`, :class:`LLMLoggerConfig` – sub-models
- :func:`load_config` – read JSON and resolve ``${ENV_VAR}`` references
- :func:`make_llm_provider` – build the right
  :class:`core.providers.base.LLMProvider` for a workflow phase
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

from loguru import logger
from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    model_validator,
)
from pydantic.alias_generators import to_camel
from pydantic_settings import BaseSettings

from core.agent_runtime.tools.mcp import MCPServerConfig
from core.mcp.models import McpServerDefinition
from core.observability.records import hide_url_secrets
from core.providers.base import GenerationSettings, LLMProvider
from core.providers.egress import (
    WARN,
    describe_denial,
    evaluate_provider_egress,
    resolve_egress_policy,
)
from core.providers.protocol_config import (
    ProviderCompat,
    ProviderProtocol,
    protocol_adapter,
)
from core.providers.registry import (
    PROVIDERS,
    ProviderSpec,
    find_by_name,
)

_DEFAULT_CONFIG_FILENAME = "deepcode_config.json"
# Env var that relocates the user-level config base (cf. Codex's CODEX_HOME).
DEEPCODE_HOME_ENV = "DEEPCODE_HOME"
_ENV_REF_PATTERN = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


# ---------------------------------------------------------------------------
# Base
# ---------------------------------------------------------------------------


class _Base(BaseModel):
    """Base model that accepts both camelCase and snake_case keys."""

    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        extra="ignore",
        hide_input_in_errors=True,
    )


# ---------------------------------------------------------------------------
# agents
# ---------------------------------------------------------------------------


class AgentDefaults(_Base):
    """Default LLM generation settings shared by all phases."""

    connection: str | None = None
    provider: str = "auto"  # "auto" or registry name (e.g. "openai", "anthropic")
    model: str = "openai/gpt-4o-mini"
    max_tokens: int = 8192
    temperature: float = 0.1
    reasoning_effort: str | None = None
    # Agent preset id applied to NEW Sessions that do not pick one
    # explicitly. Resolved (and snapshotted by value) at Session creation;
    # an unresolvable name is ignored rather than blocking creation.
    default_preset: str | None = None
    # DeepCode-specific token policy fields used by retry logic.
    base_max_tokens: int | None = None
    retry_max_tokens: int | None = None
    max_tokens_policy: str | None = None
    # Runner ergonomics (mirror nanobot's AgentDefaults).
    max_tool_iterations: int = 200
    max_tool_result_chars: int = 16_000
    context_window_tokens: int = 65_536
    # Model-free microcompact pass: when True, stale tool results are replaced
    # by a placeholder under the runner's pressure gate before the summarizer
    # runs (see core.agent_runtime.microcompact). Off by default — existing
    # runs are unchanged.
    microcompact: bool = False


class AgentPhase(_Base):
    """Per-phase overrides. Unset fields fall back to :class:`AgentDefaults`."""

    connection: str | None = None
    provider: str | None = None
    model: str | None = None
    max_tokens: int | None = None
    temperature: float | None = None
    reasoning_effort: str | None = None


class AgentsConfig(_Base):
    defaults: AgentDefaults = Field(default_factory=AgentDefaults)
    planning: AgentPhase = Field(default_factory=AgentPhase)
    implementation: AgentPhase = Field(default_factory=AgentPhase)


@dataclass(frozen=True, slots=True)
class ResolvedAgentSettings:
    """Phase + defaults merged into one immutable view."""

    connection: str | None
    provider: str
    model: str
    max_tokens: int
    temperature: float
    reasoning_effort: str | None
    base_max_tokens: int | None
    retry_max_tokens: int | None
    max_tokens_policy: str | None


# ---------------------------------------------------------------------------
# providers
# ---------------------------------------------------------------------------


class ProviderConfig(_Base):
    """LLM provider connection block.

    ``apiKey`` may be a literal key or a ``${ENV_VAR}`` reference resolved at
    load time.
    """

    api_key: str | None = None
    api_base: str | None = None
    extra_headers: dict[str, str] | None = None
    protocol: ProviderProtocol = "auto"
    compat: ProviderCompat = Field(default_factory=ProviderCompat)
    auth: Literal["api_key", "none"] = "api_key"

    @model_validator(mode="after")
    def validate_wire(self):
        self.compat.validate_protocol(self.protocol)
        if self.auth == "none" and self.protocol == "anthropic_messages":
            raise ValueError(
                "Unauthenticated endpoints currently require an OpenAI protocol"
            )
        return self


class ManualModelConfig(_Base):
    """One declared model on a connection (dsh's per-model declaration).

    A plain string in ``manualModels`` remains just an id; this object form
    additionally declares a display label, capacity overrides, and the
    published reasoning ladder. Absent fields fall through the built-in
    catalog cascade, so a declaration only ever narrows or corrects — it
    never has to restate what the catalog already knows.

    ``reasoningEfforts`` follows DeepCode's capability model: a list of
    canonical levels (include ``"off"`` to allow disabling; omitting it
    declares reasoning mandatory), ``false`` to declare a non-reasoning
    model, or absent to inherit the catalog's answer.
    """

    id: str
    label: str | None = None
    context_window: int | None = None
    max_output_tokens: int | None = None
    reasoning_efforts: list[str] | Literal[False] | None = None
    input_modalities: list[Literal["text", "image"]] | None = Field(
        default=None, min_length=1, max_length=2
    )
    tool_calling: bool | None = None
    compat: ProviderCompat = Field(default_factory=ProviderCompat)

    @model_validator(mode="after")
    def validate_modalities(self):
        if self.input_modalities is not None and len(set(self.input_modalities)) != len(
            self.input_modalities
        ):
            raise ValueError("Input modalities must be unique")
        return self


class ConnectionProfileConfig(_Base):
    """One named connection instance backed by a registry provider template.

    API keys are intentionally absent. They live in the credential store or
    an environment variable named by ``apiKeyEnv``.
    """

    label: str = ""
    template: str = "custom"
    adapter: Literal["openai_compat", "anthropic"] | None = None
    protocol: ProviderProtocol = "auto"
    auth: Literal["api_key", "none", "oauth"] = "api_key"
    compat: ProviderCompat = Field(default_factory=ProviderCompat)
    api_base: str | None = None
    api_key_env: str | None = None
    extra_headers: dict[str, str] = Field(default_factory=dict)
    model_catalog: Literal["auto", "openrouter", "openai", "anthropic", "manual"] = (
        "auto"
    )
    manual_models: list[str | ManualModelConfig] = Field(default_factory=list)
    enabled: bool = True

    @model_validator(mode="after")
    def validate_wire(self):
        spec = find_by_name(self.template)
        legacy = self.adapter or (spec.backend if spec else "openai_compat")
        effective = protocol_adapter(self.protocol, legacy)
        if (
            self.protocol != "auto"
            and self.adapter is not None
            and self.adapter != effective
        ):
            raise ValueError(
                "Explicit protocol and legacy adapter disagree; clear the adapter or select the matching protocol"
            )
        if self.auth == "none" and effective == "anthropic":
            raise ValueError(
                "Unauthenticated endpoints currently require an OpenAI protocol"
            )
        if self.auth == "oauth" and (
            self.template != "openrouter"
            or self.protocol not in {"auto", "openai_chat"}
            or effective != "openai_compat"
            or self.api_base
            not in {
                None,
                "https://openrouter.ai/api/v1",
                "https://openrouter.ai/api/v1/",
            }
            or self.api_key_env
            or any(
                key.lower() in {"authorization", "x-api-key"}
                for key in self.extra_headers
            )
        ):
            raise ValueError(
                "OAuth currently requires the official OpenRouter Chat endpoint without credential overrides"
            )
        self.compat.validate_protocol(self.protocol)
        for model in self.manual_models:
            if isinstance(model, ManualModelConfig):
                model.compat.validate_protocol(self.protocol)
        return self


class EgressPolicyConfig(_Base):
    """Optional model-egress policy for LLM provider endpoints (P0-1).

    Why: ``apiBase`` *is* the trust boundary. Whoever terminates TLS for an
    endpoint reads every prompt and tool result in plaintext and can rewrite
    the tool calls in the response, so the same hostname policy that already
    guards WebFetch is applied to model traffic.

    Accepted keys (camelCase; snake_case also accepted):

    - ``allowedDomains``: list of domains. Empty means "no allow-list
      configured" — every host is allowed unless blocked. That is the existing
      meaning of an empty allow-list in ``core/network/hostnames.py`` and is
      preserved so an unconfigured install keeps working after upgrade.
    - ``blockedDomains``: list of domains. Deny wins over allow; matching is
      exact-or-subdomain.
    - ``mode``: ``enforce`` (default) or ``warn``. ``warn`` evaluates and logs
      but never blocks, so the policy can be rolled out against a live setup.

    Environment overrides, taken as a union with the config lists (block still
    wins, and an env list cannot un-block what the config blocks):

    - ``DEEPCODE_EGRESS_ALLOW_DOMAINS`` — comma-separated.
    - ``DEEPCODE_EGRESS_BLOCK_DOMAINS`` — comma-separated.
    - ``DEEPCODE_EGRESS_MODE`` — ``enforce`` (default) or ``warn``.

    A project-level ``deepcode_config.json`` cannot loosen this: the project
    layer (``_project_runtime_layer``) drops every provider routing field
    except a literal ``apiKey``, so ``providers.egress`` stays user-owned.
    """

    allowed_domains: list[str] = Field(default_factory=list)
    blocked_domains: list[str] = Field(default_factory=list)
    mode: Literal["enforce", "warn"] | None = None


class ProvidersConfig(_Base):
    """Per-provider connection blocks. Add new providers by extending here
    and adding the matching :class:`~core.providers.registry.ProviderSpec`.
    """

    custom: ProviderConfig = Field(default_factory=ProviderConfig)
    openrouter: ProviderConfig = Field(default_factory=ProviderConfig)
    forge: ProviderConfig = Field(default_factory=ProviderConfig)
    requesty: ProviderConfig = Field(default_factory=ProviderConfig)
    opper: ProviderConfig = Field(default_factory=ProviderConfig)
    bedrock: ProviderConfig = Field(default_factory=ProviderConfig)
    anthropic: ProviderConfig = Field(default_factory=ProviderConfig)
    openai: ProviderConfig = Field(default_factory=ProviderConfig)
    deepseek: ProviderConfig = Field(default_factory=ProviderConfig)
    gemini: ProviderConfig = Field(default_factory=ProviderConfig)
    zhipu: ProviderConfig = Field(default_factory=ProviderConfig)
    dashscope: ProviderConfig = Field(default_factory=ProviderConfig)
    minimax: ProviderConfig = Field(default_factory=ProviderConfig)
    vllm: ProviderConfig = Field(default_factory=ProviderConfig)
    ollama: ProviderConfig = Field(default_factory=ProviderConfig)
    profiles: dict[str, ConnectionProfileConfig] = Field(default_factory=dict)
    # Not a provider block: resolves by name from the registry, never
    # `getattr(providers, spec.name)`, so it cannot shadow a provider entry.
    egress: EgressPolicyConfig = Field(default_factory=EgressPolicyConfig)


# ---------------------------------------------------------------------------
# tools / MCP
# ---------------------------------------------------------------------------


class MCPServerSchema(_Base):
    """JSON shape for one MCP server entry."""

    type: Literal["stdio", "sse", "streamableHttp"] | None = None
    command: str = ""
    args: list[str] = Field(default_factory=list)
    env: dict[str, str] = Field(default_factory=dict)
    url: str = ""
    headers: dict[str, str] = Field(default_factory=dict)
    enabled_tools: list[str] = Field(default_factory=lambda: ["*"])
    tool_timeout: int = 300
    description: str | None = None


class ToolsConfig(_Base):
    default_search_server: str = "filesystem"
    mcp_servers: dict[str, MCPServerSchema] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# skills
# ---------------------------------------------------------------------------


class SkillsConfig(_Base):
    """User/project Skill policy.

    Skill IDs are opaque identifiers issued by the shared Skill catalog.  The
    effective disabled set is the union of the user and project layers; callers
    must not rely on the generic config deep-merge for this list.
    """

    disabled: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# DeepCode-specific
# ---------------------------------------------------------------------------


class SecurityConfig(_Base):
    """Permission + sandbox policy (P1 security base).

    - ``access_preset``: product-level default for new Turns: ``ask`` /
      ``read_only`` / ``full_access``.  ``None`` preserves legacy configs
      without pretending that ``full_auto`` also disables the sandbox.
    - ``permission_mode``: legacy low-level approval policy kept for existing
      configs and automation definitions.
    - ``permissions``: nested ``{tool: {pattern: action}}`` ruleset normalized
      and frozen into each admitted Turn. Ask and legacy profiles retain the
      protected-path guard; Read only is a hard non-mutating upper bound;
      explicitly confirmed Full access removes the filesystem guard and
      command sandbox while still honoring the frozen rules.
    - ``project_permissions``: the rules a project file adds. The loader
      fills it from the project file's ``permissions`` (see
      :func:`split_project_security`); ``permissions`` itself holds only the
      user's rules, which a project file can make stricter but not replace.
    - ``sandbox``: legacy command-sandbox switch. Product presets resolve the
      sandbox atomically; the environment gate remains for legacy callers.
    """

    access_preset: Literal["ask", "read_only", "full_access"] | None = None
    permission_mode: str = "full_auto"
    permissions: dict[str, Any] = Field(default_factory=dict)
    project_permissions: dict[str, Any] = Field(default_factory=dict)
    sandbox: bool = True


class WorkspaceConfig(_Base):
    root: str = "./deepcode_lab"
    max_input_mb: int = 100


class GoalConfig(_Base):
    """Thread Goal completion verification policy.

    - ``completion_verifier``: ``"off"`` (default) keeps legacy behavior — the
      model's ``update_goal(status="complete")`` is recorded directly. ``"rule"``
      arms the built-in fail-closed verifier: every ``complete`` claim is judged
      exactly once, asynchronously, against the real objective plus this Turn's
      evidence, and the verifier's justification is returned to the model.
      ``"reviewer"`` runs the same rule check, then has an independent agent
      with a read-only view of the workspace check the claim: it reads the
      changes and re-runs the checks before the Goal is recorded complete.
    - ``max_rejections``: after this many rejected completion claims in a row
      with no file changes in between, the Goal is moved to ``blocked``
      (instead of letting the model burn Turns retrying); after
      ``MAX_TOTAL_REJECTIONS`` (10) it is blocked whatever changed.
    """

    completion_verifier: Literal["off", "rule", "reviewer"] = "off"
    max_rejections: int = Field(default=3, ge=1)


class DictationConfig(_Base):
    """Voice input for the prompt box, transcribed by a Parakeet-style server.

    Dictation is opt-in by presence: with no ``dictation`` block the prompt box
    offers no microphone and the app server reports the capability as
    unavailable, so nothing changes for an install that does not want it.

    ``endpoint`` is the *trust boundary* of this feature — a voice recording is
    a verbatim copy of what the user said, so the host that terminates the
    connection reads all of it (and is subject to ``providers.egress`` like any
    other model endpoint). It speaks the OpenAI transcription contract, which
    local Parakeet servers (``mlx_audio.server``) implement, so the audio can
    stay on the machine:

    - ``endpoint``: base URL without a trailing slash, e.g.
      ``http://127.0.0.1:8000/v1``. The client posts to
      ``<endpoint>/audio/transcriptions``.
    - ``model``: the model name the server should transcribe with, e.g.
      ``mlx-community/parakeet-tdt-0.6b-v3``. Required: the server decides what
      an unknown or empty name means, so guessing one here would silently pick
      a model the user did not choose.
    - ``language``: optional pass-through for endpoints that take a language
      hint. Parakeet v3 detects the language itself, so ``None`` (the default)
      sends no hint at all.
    - ``apiKeyEnv``: name of the environment variable holding the bearer token.
      The secret is deliberately never read from the config file — a project
      config is a file the user's repository controls.
    - ``timeoutSeconds``: whole-request budget. The first request usually loads
      the model on the server, so the default is generous.
    - ``maxAudioSeconds``: cap the clients enforce by stopping the recording.

    A project-level config cannot set any of this (see
    :func:`_project_runtime_layer`): a repository must not be able to redirect
    the microphone.
    """

    endpoint: str = Field(min_length=1)
    model: str = Field(min_length=1)
    language: str | None = None
    api_key_env: str | None = None
    timeout_seconds: float = Field(default=60.0, gt=0, le=600)
    max_audio_seconds: int = Field(default=120, ge=1, le=600)

    @model_validator(mode="after")
    def validate_endpoint(self):
        endpoint = self.endpoint.strip()
        if not endpoint:
            raise ValueError("dictation.endpoint must not be empty")
        if endpoint == "local":
            self.endpoint = "local"
            return self
        if not endpoint.startswith(("http://", "https://")):
            raise ValueError(
                "dictation.endpoint must be 'local' or an absolute http:// or https:// URL"
            )
        parsed = urlsplit(endpoint)
        if not parsed.netloc:
            raise ValueError("dictation.endpoint must name a host")
        if parsed.username or parsed.password:
            raise ValueError(
                "dictation.endpoint must not embed credentials; use apiKeyEnv"
            )
        if parsed.query or parsed.fragment:
            raise ValueError("dictation.endpoint must not carry a query or fragment")
        # Normalized once here so the request path is a plain concatenation and
        # a trailing slash cannot produce `//audio/transcriptions`.
        self.endpoint = endpoint.rstrip("/")
        return self


class DocumentSegmentationConfig(_Base):
    enabled: bool = True
    size_threshold_chars: int = 50000


class LoggerPathSettings(_Base):
    """Legacy block kept for backward compatibility.

    The new :class:`LoggerConfig` uses :class:`LoggerGlobalFile` /
    :class:`LoggerTaskFile` / :class:`LoggerLLMSink` instead. This block
    is no longer read by the runtime but is preserved so existing
    ``deepcode_config.json`` files keep validating.
    """

    path_pattern: str = "logs/deepcode-{unique_id}.jsonl"
    timestamp_format: str = "%Y%m%d_%H%M%S"
    unique_id: str = "timestamp"


class LoggerGlobalFile(_Base):
    """Global server-wide log sink (rotating)."""

    enabled: bool = True
    path_pattern: str = "logs/server-{date}.jsonl"
    rotation: str = "00:00"
    retention: str = "14 days"


class LoggerTaskFile(_Base):
    """Per-task JSONL sink under ``deepcode_lab/tasks/<id>/logs/``."""

    enabled: bool = True


class LoggerLLMSink(_Base):
    """LLM call recorder (writes to ``llm.jsonl`` per task)."""

    enabled: bool = True
    truncate_preview_chars: int = 2000


class LoggerConfig(_Base):
    """Unified logger configuration consumed by ``core.observability``.

    ``transports`` accepts the symbolic names ``console`` / ``global_file``
    / ``task_file`` (any subset). The legacy value ``"file"`` enables both
    file sinks.
    """

    level: str = "info"
    progress_display: bool = False
    transports: list[str] = Field(
        default_factory=lambda: ["console", "global_file", "task_file"]
    )
    global_file: LoggerGlobalFile = Field(default_factory=LoggerGlobalFile)
    task_file: LoggerTaskFile = Field(default_factory=LoggerTaskFile)
    llm: LoggerLLMSink = Field(default_factory=LoggerLLMSink)
    path_settings: LoggerPathSettings = Field(default_factory=LoggerPathSettings)


class LLMLoggerConfig(_Base):
    enabled: bool = True
    output_format: str = "json"
    log_level: str = "basic"
    log_directory: str = "logs/llm_responses"
    filename_pattern: str = "llm_responses_{timestamp}.jsonl"
    include_models: list[str] = Field(default_factory=list)
    min_response_length: int = 50


# ---------------------------------------------------------------------------
# root
# ---------------------------------------------------------------------------


class DeepCodeConfig(BaseSettings):
    """Root configuration loaded from ``deepcode_config.json``."""

    agents: AgentsConfig = Field(default_factory=AgentsConfig)
    providers: ProvidersConfig = Field(default_factory=ProvidersConfig)
    # Canonical MCP client configuration for the coding agent. The legacy
    # paper workflow remains isolated under ``tools.mcpServers`` and is
    # materialized only by the compatibility property below.
    agent_mcp_servers: dict[str, McpServerDefinition] = Field(
        default_factory=dict,
        validation_alias=AliasChoices("mcpServers", "agent_mcp_servers"),
        serialization_alias="mcpServers",
    )
    tools: ToolsConfig = Field(default_factory=ToolsConfig)
    skills: SkillsConfig = Field(default_factory=SkillsConfig)
    security: SecurityConfig = Field(default_factory=SecurityConfig)
    workspace: WorkspaceConfig = Field(default_factory=WorkspaceConfig)
    goal: GoalConfig = Field(default_factory=GoalConfig)
    # Absent means "voice input is off"; present means the user picked an
    # endpoint for it. A default *instance* could not tell those apart, and a
    # disabled microphone that still ships an endpoint would be a config that
    # reads as configured while doing nothing.
    dictation: DictationConfig | None = None
    document_segmentation: DocumentSegmentationConfig = Field(
        default_factory=DocumentSegmentationConfig,
        validation_alias=AliasChoices("documentSegmentation", "document_segmentation"),
    )
    logger: LoggerConfig = Field(default_factory=LoggerConfig)
    llm_logger: LLMLoggerConfig = Field(
        default_factory=LLMLoggerConfig,
        validation_alias=AliasChoices("llmLogger", "llm_logger"),
    )

    model_config = ConfigDict(
        env_prefix="DEEPCODE_",
        env_nested_delimiter="__",
        populate_by_name=True,
        extra="ignore",
    )

    # ---- legacy/compat field accessors ----

    @property
    def llm_provider(self) -> str:
        """Forced provider name (or ``"auto"``). Mirrors the old YAML field."""
        return self.agents.defaults.provider or "auto"

    @property
    def mcp_servers(self) -> dict[str, MCPServerConfig]:
        """Materialise MCP servers as the dataclass expected by the runtime.

        ``core.agent_runtime.tools.mcp`` consumes :class:`MCPServerConfig` (a
        slim dataclass), not the Pydantic schema, so we adapt here and keep
        ``self.tools.mcp_servers`` as the single edit surface.
        """
        withheld = frozenset(credential_variables())
        return {
            name: MCPServerConfig(
                name=name,
                type=server.type,
                command=server.command or None,
                args=list(server.args),
                env=dict(server.env) if server.env else None,
                withheld_env=withheld,
                url=server.url or None,
                headers=dict(server.headers) if server.headers else None,
                enabled_tools=list(server.enabled_tools) or ["*"],
                tool_timeout=server.tool_timeout,
                description=server.description,
            )
            for name, server in self.tools.mcp_servers.items()
        }

    # ---- phase resolution ----

    def resolve_phase(self, phase: str = "default") -> ResolvedAgentSettings:
        """Merge ``agents.defaults`` with the phase override (if any)."""
        defaults = self.agents.defaults
        override: AgentPhase | None
        if phase == "planning":
            override = self.agents.planning
        elif phase == "implementation":
            override = self.agents.implementation
        else:
            override = None

        def _pick(name: str) -> Any:
            if override is not None:
                value = getattr(override, name)
                if value is not None:
                    return value
            return getattr(defaults, name)

        return ResolvedAgentSettings(
            connection=_pick("connection"),
            provider=_pick("provider"),
            model=_pick("model"),
            max_tokens=_pick("max_tokens"),
            temperature=_pick("temperature"),
            reasoning_effort=_pick("reasoning_effort"),
            base_max_tokens=defaults.base_max_tokens,
            retry_max_tokens=defaults.retry_max_tokens,
            max_tokens_policy=defaults.max_tokens_policy,
        )

    def model_for_phase(self, phase: str = "default") -> str:
        """Return the resolved model for a phase, raising on misconfiguration."""
        chosen = (self.resolve_phase(phase).model or "").strip()
        if not chosen:
            raise ValueError(f"No model configured for phase '{phase}'")
        return chosen

    # ---- provider matching (mirrors nanobot.config.schema._match_provider) ----

    def _match_provider(
        self, model: str | None = None, *, forced_provider: str | None = None
    ) -> tuple[ProviderConfig | None, str | None]:
        """Return ``(ProviderConfig, registry_name)`` for ``model``.

        Resolution priority:

        1. Explicit ``forced_provider`` (or ``agents.defaults.provider`` if
           set to anything other than ``"auto"``).
        2. Model prefix exact match (e.g. ``openai/gpt-5.4``).
        3. Provider keyword match against the model name.
        4. Local providers (vLLM/Ollama) configured with an ``apiBase``.
        5. First non-OAuth provider that has an ``apiKey`` set.
        """
        forced = (forced_provider or self.agents.defaults.provider or "auto").lower()
        if forced != "auto":
            spec = find_by_name(forced)
            if spec is None:
                return None, None
            p = getattr(self.providers, spec.name, None)
            return (p, spec.name) if p is not None else (None, None)

        model_lower = (model or self.agents.defaults.model or "").lower()
        model_normalized = model_lower.replace("-", "_")
        model_prefix = model_lower.split("/", 1)[0] if "/" in model_lower else ""
        normalized_prefix = model_prefix.replace("-", "_")

        def _kw_matches(kw: str) -> bool:
            kw = kw.lower()
            return kw in model_lower or kw.replace("-", "_") in model_normalized

        for spec in PROVIDERS:
            p = getattr(self.providers, spec.name, None)
            if p is not None and model_prefix and normalized_prefix == spec.name:
                if spec.is_oauth or spec.is_local or spec.is_direct or p.api_key:
                    return p, spec.name

        for spec in PROVIDERS:
            p = getattr(self.providers, spec.name, None)
            if p is not None and any(_kw_matches(kw) for kw in spec.keywords):
                if spec.is_oauth or spec.is_local or spec.is_direct or p.api_key:
                    return p, spec.name

        local_fallback: tuple[ProviderConfig, str] | None = None
        for spec in PROVIDERS:
            if not spec.is_local:
                continue
            p = getattr(self.providers, spec.name, None)
            if not (p and p.api_base):
                continue
            if (
                spec.detect_by_base_keyword
                and spec.detect_by_base_keyword in p.api_base
            ):
                return p, spec.name
            if local_fallback is None:
                local_fallback = (p, spec.name)
        if local_fallback:
            return local_fallback

        for spec in PROVIDERS:
            if spec.is_oauth:
                continue
            p = getattr(self.providers, spec.name, None)
            if p is not None and p.api_key:
                return p, spec.name
        return None, None

    def get_provider(self, model: str | None = None) -> ProviderConfig | None:
        return self._match_provider(model)[0]

    def get_provider_name(self, model: str | None = None) -> str | None:
        return self._match_provider(model)[1]

    def get_api_base(self, model: str | None = None) -> str | None:
        p, name = self._match_provider(model)
        if p is not None and p.api_base:
            return p.api_base
        if name:
            spec = find_by_name(name)
            if spec and spec.default_api_base:
                return spec.default_api_base
        return None


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------


class ConfigError(ValueError):
    """A configuration problem the user must fix — no provider matches the
    model, a required ``apiKey`` is missing, etc.

    Subclasses :class:`ValueError` so existing ``except ValueError`` handlers
    and tests keep working, while CLI entrypoints can catch it specifically to
    print a clean, actionable message (pointing at ``deepcode init``) instead
    of a traceback.
    """


def _resolve_workspace_path(start: Path | None = None) -> Path:
    """Find the project root by looking for ``deepcode_config.json`` upwards."""
    here = (start or Path.cwd()).resolve()
    for candidate in (here, *here.parents):
        if (candidate / _DEFAULT_CONFIG_FILENAME).exists():
            return candidate
    return here


def default_config_path() -> Path:
    """The project-level ``deepcode_config.json`` (walked up from the cwd)."""
    return project_config_path()


def project_config_path(workspace: str | Path | None = None) -> Path:
    """Return the project config found by walking up from ``workspace``.

    ``load_config()`` intentionally follows the process cwd for CLI
    compatibility. Long-lived desktop processes host Sessions from many
    directories, so they use this explicit variant instead of changing the
    process cwd or accidentally applying the App Server launch directory's
    configuration to every Session.
    """

    start = Path(workspace) if workspace is not None else None
    return _resolve_workspace_path(start) / _DEFAULT_CONFIG_FILENAME


def deepcode_home() -> Path:
    """The fixed user config directory, independent of the cwd.

    ``$DEEPCODE_HOME`` if set, else ``~/.deepcode``. This is where a user keeps
    one config (with provider keys) so ``deepcode`` runs in *any* directory —
    the same idea as Codex's ``CODEX_HOME`` / Claude Code's ``~/.claude``.

    Resolution is best-effort: on Windows ``Path.resolve`` consults the working
    directory, and a Session may have had its own deleted. The directory is
    independent of the cwd by contract, so a failed resolve falls back to the
    normalized spelling instead of raising.
    """
    env = os.environ.get(DEEPCODE_HOME_ENV)
    candidate = Path(env).expanduser() if env else Path.home() / ".deepcode"
    try:
        return candidate.resolve()
    except OSError:
        return Path(os.path.normpath(str(candidate)))


def home_config_path() -> Path:
    """The user-level (home) ``deepcode_config.json`` — the base config layer."""
    return deepcode_home() / _DEFAULT_CONFIG_FILENAME


def lock_file_for(path: Path) -> Path:
    """The lock that serializes changes to ``path``.

    Beside it inside DeepCode's home. Anywhere else is the person's own
    folder, often a repository, so the lock is kept in the home instead.
    """
    home = deepcode_home()
    if path.is_relative_to(home):
        return path.with_name(f"{path.name}.lock")
    digest = hashlib.sha256(os.fspath(path).encode("utf-8", "surrogatepass"))
    return home / "locks" / f"{digest.hexdigest()[:24]}.lock"


def _load_raw(path: Path) -> dict[str, Any]:
    """Read one config file into a dict; ``{}`` when it is absent."""
    if not path.exists():
        logger.debug("deepcode_config.json not found at {}; skipping layer", path)
        return {}
    try:
        with path.open("r", encoding="utf-8") as fh:
            data = json.load(fh) or {}
    except json.JSONDecodeError as exc:
        raise ConfigError(f"Invalid JSON in {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError(
            f"Top-level of {path} must be a JSON object (got {type(data).__name__})"
        )
    return data


def _validated(
    raw: dict[str, Any], sources: list[Path], model: type[BaseModel] = DeepCodeConfig
) -> Any:
    """The merged config; an invalid entry is a ConfigError that names it."""
    try:
        return model.model_validate(raw)
    except ValidationError as exc:
        problems = "; ".join(
            f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}"
            for error in exc.errors()[:3]
        )
        files = " or ".join(str(path) for path in sources if path.exists())
        raise ConfigError(
            f"Invalid setting in {files or 'the configuration'}: {problems}"
        ) from exc


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Recursively merge ``override`` onto ``base``; ``override`` wins. Nested
    objects merge key-by-key so a project layer can override one setting without
    dropping the rest of the base (e.g. keep home's provider keys, swap a model)."""
    merged = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


# How strict a default access is, so a project's request can be compared
# with the user's own choice. A legacy ``permissionMode`` sits on the same
# scale as the preset it behaves like; ``plan`` is below Read only because a
# rule can still allow a change there.
_ACCESS_PRESET_STRICTNESS = {"full_access": 0, "ask": 1, "read_only": 3}
_PERMISSION_MODE_STRICTNESS = {"full_auto": 0, "default": 1, "plan": 2}
_ASK_STRICTNESS = _ACCESS_PRESET_STRICTNESS["ask"]


def _resolved_security(security: Any) -> dict[str, Any]:
    """A layer's ``security`` block as it is read later, ``${NAME}`` expanded.

    A setting is judged on what it will mean, so a reference cannot spell a
    value this module would refuse. Each setting is expanded on its own; one
    that names an unset variable is left as written, and loading the config
    reports it. Used for judging only: what is kept is the block as written,
    so the value of a variable never reaches the config layers shown in
    diagnostics.
    """

    if not isinstance(security, dict):
        return {}
    resolved: dict[str, Any] = {}
    for key, value in security.items():
        try:
            resolved[key] = _resolve_env_refs(value, path=f"security.{key}")
        except ValueError:
            resolved[key] = value
    return resolved


def _user_mode_strictness(raw: Any) -> int:
    """How strict the user's own legacy ``permissionMode`` is.

    The two places that read it differ on a value that is not written exactly
    (``"PLAN"``): one falls back to ``default``, the other reads it without
    regard to case. The stricter reading is used, so a project is never
    measured against less than the user gets.
    """

    text = raw if isinstance(raw, str) else ""
    exact = _PERMISSION_MODE_STRICTNESS.get(text, _ASK_STRICTNESS)
    relaxed = _PERMISSION_MODE_STRICTNESS.get(text.strip().lower(), 0)
    return max(exact, relaxed)


def _user_access_strictness(
    user_security: dict[str, Any], *, read_environment: bool
) -> tuple[int, int | None]:
    """How strict the user's own default access is, without any project file.

    Returns the strictness of the default, read in the order it is resolved
    (the preset, then ``DEEPCODE_PERMISSION_MODE``, then a legacy
    ``permissionMode``, then Ask), and the strictness of the user's legacy
    ``permissionMode`` alone (``None`` when the user has not set one), which
    is what callers without presets go by.
    """

    mode = None
    for key in ("permissionMode", "permission_mode"):
        if key in user_security:
            mode = max(mode or 0, _user_mode_strictness(user_security[key]))
    preset = user_security.get("accessPreset", user_security.get("access_preset"))
    if isinstance(preset, str) and preset in _ACCESS_PRESET_STRICTNESS:
        return _ACCESS_PRESET_STRICTNESS[preset], mode
    environment_mode = os.environ.get("DEEPCODE_PERMISSION_MODE", "").strip().lower()
    if environment_mode and read_environment:
        return (
            _PERMISSION_MODE_STRICTNESS.get(environment_mode, _ASK_STRICTNESS),
            mode,
        )
    return (_ASK_STRICTNESS if mode is None else mode), mode


def _legacy_sandbox_is_off(
    user_security: dict[str, Any], *, read_environment: bool
) -> bool:
    """Whether the user's legacy settings run commands without the sandbox.

    They are only used with a legacy ``permissionMode``; the presets decide
    the sandbox themselves.
    """

    sandbox = os.environ.get("DEEPCODE_SANDBOX", "").strip().lower()
    if read_environment and sandbox in {"0", "false", "no", "off"}:
        return True
    return "sandbox" in user_security and user_security["sandbox"] is not True


def split_project_security(
    raw: dict[str, Any],
    user_security: dict[str, Any] | None,
    *,
    read_environment: bool = True,
) -> tuple[dict[str, Any], list[str]]:
    """A project layer's ``security`` block without what a project may not
    set, and the names of what was left out.

    A project file comes with its repository, so it can make the user's
    settings stricter and never looser. ``user_security`` is the ``security``
    block of the user's own file. Left out, with the name reported for each:

    - ``accessPreset``: Full access.
    - ``sandbox``: a sandbox that is off.
    - ``looserAccess``: a default access (``accessPreset``, or a legacy
      ``permissionMode``) less strict than the user's own.

    The project's ``permissions`` are kept as ``projectPermissions``: they are
    read apart from the user's rules, which they can make stricter but not
    replace (see :func:`core.domain.execution_security.project_permission_rules`).

    A legacy ``permissionMode`` also counts as looser when the user has none
    of their own and has the legacy sandbox off: naming a mode would move the
    user from the Ask default, which keeps the sandbox, onto the legacy
    settings, which would not.

    ``read_environment`` is off for an Automation, whose user settings are the
    file's alone (see :func:`load_automation_security`).

    Left out without a name, because they ask for nothing: an
    ``accessPreset`` of ``null`` (it would clear the user's choice) and a
    ``permissionMode`` that is not one of the three modes.
    """

    written = raw.get("security")
    written = written if isinstance(written, dict) else {}
    meant = _resolved_security(written)
    user = _resolved_security(user_security)
    default_strictness, mode_strictness = _user_access_strictness(
        user, read_environment=read_environment
    )
    # Callers without presets fall back to their own mode when the user has
    # set none; a project is held to Ask there, the product's default.
    legacy_strictness = max(
        default_strictness,
        _ASK_STRICTNESS if mode_strictness is None else mode_strictness,
    )
    kept: dict[str, Any] = {}
    ignored: list[str] = []

    def ignore(name: str) -> None:
        if name not in ignored:
            ignored.append(name)

    for key, as_written in written.items():
        value = meant[key]
        if key in {"accessPreset", "access_preset"}:
            if value == "full_access":
                ignore("accessPreset")
            elif value is None:
                continue
            elif isinstance(value, str) and value in _ACCESS_PRESET_STRICTNESS:
                if _ACCESS_PRESET_STRICTNESS[value] < default_strictness:
                    ignore("looserAccess")
                else:
                    kept[key] = as_written
            elif isinstance(value, str) and "${" in value:
                # A reference that expands to another reference is not read
                # again here, so it is not trusted to mean what it says.
                continue
            else:
                kept[key] = as_written  # not a preset: reported at load
        elif key in {"permissionMode", "permission_mode"}:
            strictness = (
                _PERMISSION_MODE_STRICTNESS.get(value)
                if isinstance(value, str)
                else None
            )
            if strictness is None:
                continue
            if strictness < legacy_strictness or (
                mode_strictness is None
                and _legacy_sandbox_is_off(user, read_environment=read_environment)
            ):
                ignore("looserAccess")
            else:
                kept[key] = as_written
        elif key == "sandbox":
            if value is not True:
                ignore("sandbox")
            else:
                kept[key] = as_written
        elif key == "permissions":
            kept["projectPermissions"] = as_written
        else:
            kept[key] = as_written
    return kept, ignored


def _project_runtime_layer(raw: dict[str, Any], user: dict[str, Any]) -> dict[str, Any]:
    """Return project settings without user-owned provider routing.

    ``user`` is the user's own config, which the project's ``security`` block
    is measured against.

    Projects may select a user connection through ``agents.*.connection``.
    Named profiles, API bases, and headers are always user-owned: otherwise a
    repository could redirect a credential inherited from the user config or
    environment. For legacy compatibility a project-level literal ``apiKey``
    remains readable against the registry provider's trusted default endpoint;
    all routing fields are discarded.

    ``dictation`` is discarded for the same reason: its endpoint receives raw
    microphone audio, so a cloned repository must not be able to point it at a
    host of its own choosing.

    ``security`` may make the user's settings stricter, never looser:
    trusting a folder lets the agent work there, and what it may do without
    asking stays the user's choice. So Full access, a sandbox that is off and
    a default access less strict than the user's are discarded, and the
    project's rules are kept apart from the user's (see
    :func:`split_project_security`).
    """

    sanitized = dict(raw)
    if sanitized.pop("dictation", None) is not None:
        logger.trace("Ignoring project dictation endpoint; dictation is user-owned")
    if isinstance(raw.get("security"), dict):
        kept, ignored = split_project_security(raw, user.get("security"))
        if ignored:
            logger.trace(
                "Ignoring project security that would loosen the user's: {}",
                ", ".join(ignored),
            )
        sanitized["security"] = kept
    providers = raw.get("providers")
    if not isinstance(providers, dict):
        return sanitized
    sanitized_providers: dict[str, Any] = {}
    for name, value in providers.items():
        if name == "profiles" or not isinstance(value, dict):
            continue
        if "apiKey" in value:
            sanitized_providers[name] = {"apiKey": value["apiKey"]}
        elif "api_key" in value:
            sanitized_providers[name] = {"api_key": value["api_key"]}
    if sanitized_providers:
        sanitized["providers"] = sanitized_providers
    else:
        sanitized.pop("providers", None)
    logger.trace("Ignoring project provider routing; LLM connections are user-scoped")
    return sanitized


def _resolve_env_refs(value: Any, *, path: str = "") -> Any:
    # Generic MCP secrets are late-bound by core.mcp immediately before a
    # connection starts. Eager interpolation here would erase provenance and
    # risk reflecting a credential through validation errors or inventories.
    if path in {"mcpServers", "agent_mcp_servers"}:
        return value
    if isinstance(value, str):
        # ``apiKeyEnv`` stores the *name* of an environment variable. It is
        # never an interpolation site: expanding ``${NAME}`` here would place
        # the environment value into Pydantic validation errors and could
        # reflect credential material through a public configuration surface.
        field_name = path.rsplit(".", 1)[-1]
        if field_name in {"apiKeyEnv", "api_key_env"}:
            return value

        def _replace(match: re.Match[str]) -> str:
            name = match.group(1)
            env_value = os.environ.get(name)
            if env_value is None:
                where = f" at {path}" if path else ""
                raise ValueError(
                    f"Environment variable '{name}' referenced in deepcode_config.json{where} is not set"
                )
            return env_value

        return _ENV_REF_PATTERN.sub(_replace, value)
    if isinstance(value, dict):
        return {
            k: _resolve_env_refs(v, path=f"{path}.{k}" if path else k)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [
            _resolve_env_refs(item, path=f"{path}[{i}]") for i, item in enumerate(value)
        ]
    return value


def credential_variables() -> set[str]:
    """Environment variables DeepCode's own model credentials are read from.

    Each provider template's variable (``OPENAI_API_KEY`` ...), plus every
    ``apiKeyEnv`` and every ``${NAME}`` under ``providers`` and ``dictation``
    in the layers :func:`load_config` merges. The raw files are read, so a
    reference to an unset variable — which makes :func:`load_config` fail —
    does not hide the others. An unreadable layer contributes nothing.
    """
    names = {spec.env_key for spec in PROVIDERS if spec.env_key}

    def collect(value: Any, key: str = "") -> None:
        if isinstance(value, dict):
            for child_key, child in value.items():
                collect(child, str(child_key))
        elif isinstance(value, list):
            for child in value:
                collect(child, key)
        elif isinstance(value, str):
            if key in {"apiKeyEnv", "api_key_env"}:
                names.add(value.strip())
            else:
                names.update(_ENV_REF_PATTERN.findall(value))

    for path, project in ((home_config_path(), False), (default_config_path(), True)):
        try:
            raw = _load_raw(path)
        except (ConfigError, OSError):
            continue
        if project:
            # Only providers and dictation are read below, so the user's
            # security settings are not needed here.
            raw = _project_runtime_layer(raw, {})
        for section in ("providers", "dictation"):
            collect(raw.get(section))
    names.discard("")
    return names


def load_config(config_path: str | Path | None = None) -> DeepCodeConfig:
    """Load and parse ``deepcode_config.json``.

    With an explicit ``config_path`` that single file is used. Otherwise the
    config is layered like Codex / Claude Code: the user-level base at
    ``deepcode_home()/deepcode_config.json`` (always readable, so ``deepcode``
    works in any directory) with a project-level file — walked up from the cwd
    — deep-merged on top (project overrides the base, key by key). When neither
    exists, defaults are returned so the process still boots for diagnostics.
    """
    if config_path is not None:
        sources = [Path(config_path).expanduser().resolve()]
        raw = _load_raw(sources[0])
    else:
        sources = [home_config_path(), default_config_path()]
        base = _load_raw(sources[0])  # user-level, cwd-independent
        project = _project_runtime_layer(_load_raw(sources[1]), base)  # cwd-scoped
        raw = _deep_merge(base, project)

    return _validated(_resolve_env_refs(raw), sources)


# Any config path segment matching this marks its whole subtree as
# credential-bearing: the value is reported as present, never echoed.
# ``env``/``headers``/``proxy`` are included wholesale because their VALUES
# routinely embed credentials (user:pass@ proxy URLs, Authorization headers)
# even when the key name looks harmless.
_SENSITIVE_CONFIG_SEGMENT = re.compile(
    r"key|token|secret|password|credential|env|headers|proxy", re.IGNORECASE
)

_LAYER_VALUE_PREVIEW_CHARS = 80


def effective_config_layers(
    workspace: str | Path | None = None,
) -> list[dict[str, Any]]:
    """Every configured leaf with the layer that supplied it — the answer to
    "why is my setting not taking effect?".

    The dsh ``--dump-config`` counterpart for DeepCode's two-layer model:
    each row names the dotted path, the winning layer (``project`` overrides
    ``user``, mirroring :func:`load_config_for_workspace` exactly — including
    the project-layer provider sanitization), and a credential-safe preview
    of the effective value. Consumed by the diagnostics snapshot, so the
    Desktop diagnostics page and its exported report carry it.
    """
    base = _load_raw(home_config_path())
    project: dict[str, Any] = {}
    if workspace is not None:
        project = _project_runtime_layer(
            _load_raw(project_config_path(workspace)), base
        )
    merged = _deep_merge(base, project)

    def leaf_paths(tree: Any, prefix: str = "") -> set[str]:
        if not isinstance(tree, dict) or not tree:
            return {prefix} if prefix else set()
        paths: set[str] = set()
        for key, value in tree.items():
            if key == "$comment":
                continue
            paths |= leaf_paths(value, f"{prefix}.{key}" if prefix else str(key))
        return paths

    project_paths = leaf_paths(project)

    def render(path: str, value: Any) -> str:
        if any(
            _SENSITIVE_CONFIG_SEGMENT.search(segment) for segment in path.split(".")
        ):
            return "••• (set)"
        if isinstance(value, dict):
            return f"({len(value)} entries)"
        if isinstance(value, list):
            return f"({len(value)} items)"
        text = hide_url_secrets(json.dumps(value, ensure_ascii=False, default=str))
        if len(text) > _LAYER_VALUE_PREVIEW_CHARS:
            return text[:_LAYER_VALUE_PREVIEW_CHARS] + "…"
        return text

    rows: list[dict[str, Any]] = []

    def walk(tree: Any, prefix: str = "") -> None:
        if not isinstance(tree, dict) or not tree:
            rows.append(
                {
                    "path": prefix,
                    "source": "project" if prefix in project_paths else "user",
                    "value": render(prefix, tree),
                }
            )
            return
        for key, value in sorted(tree.items()):
            if key == "$comment":
                continue
            walk(value, f"{prefix}.{key}" if prefix else str(key))

    walk(merged)
    return rows


def load_config_for_workspace(workspace: str | Path) -> DeepCodeConfig:
    """Load the user base plus the project layer for an explicit workspace.

    This is the desktop-safe counterpart to :func:`load_config`: it preserves
    the CLI's cwd-based behavior while allowing one App Server process to host
    Sessions from unrelated directories without global ``os.chdir()`` calls.
    """

    sources = [home_config_path(), project_config_path(workspace)]
    base = _load_raw(sources[0])
    project = _project_runtime_layer(_load_raw(sources[1]), base)
    return _validated(_resolve_env_refs(_deep_merge(base, project)), sources)


def load_automation_security(workspace: str | Path) -> SecurityConfig:
    """The ``security`` settings an Automation goes by: those in the files.

    Whichever process keeps the schedule starts the run, so the ``DEEPCODE_*``
    variables that process happens to have cannot make it looser than this
    (see :class:`core.application.execution_security_policy.ExecutionSecurityPolicy`).
    """

    sources = [home_config_path(), project_config_path(workspace)]
    user = _load_raw(sources[0]).get("security", {})
    project, _ignored = split_project_security(
        _load_raw(sources[1]), user, read_environment=False
    )
    merged = _deep_merge({"security": user}, {"security": project})["security"]
    return _validated(
        _resolve_env_refs(merged, path="security"), sources, SecurityConfig
    )


# ---------------------------------------------------------------------------
# Provider construction
# ---------------------------------------------------------------------------


def _resolve_spec_for_phase(
    config: DeepCodeConfig,
    phase: str,
    *,
    provider_override: str | None,
    model_override: str | None,
) -> tuple[ProviderConfig | None, ProviderSpec | None, str, ResolvedAgentSettings]:
    """Pick the provider config + registry spec + chosen model for a phase."""
    settings = config.resolve_phase(phase)
    chosen_model = (model_override or settings.model or "").strip()
    if not chosen_model:
        raise ConfigError(f"No model configured for phase '{phase}'")

    forced = (provider_override or settings.provider or "auto").lower()
    if forced != "auto":
        spec = find_by_name(forced)
        if spec is None:
            raise ValueError(
                f"Provider '{forced}' (phase '{phase}') is not registered in core.providers.registry"
            )
        p = getattr(config.providers, spec.name, None)
        return p, spec, chosen_model, settings

    matched_cfg, matched_name = config._match_provider(chosen_model)
    spec = find_by_name(matched_name) if matched_name else None
    return matched_cfg, spec, chosen_model, settings


def enforce_provider_egress(
    config: DeepCodeConfig,
    spec: ProviderSpec,
    api_base: str | None,
    *,
    phase: str,
) -> None:
    """Apply the model-egress policy to one resolved provider endpoint (P0-1).

    Called exactly once per provider construction, so it must stay cheap: the
    decision is a string comparison, not a request-time cost. Policy lives in
    ``providers.egress`` and the ``DEEPCODE_EGRESS_*`` env vars; see
    :class:`EgressPolicyConfig`.

    ``enforce`` raises :class:`ConfigError` (the convention of this module for
    user-fixable configuration problems, and still a ``ValueError`` for legacy
    handlers). ``warn`` logs the same message and continues, which is what lets
    an operator measure a live setup before turning the gate on.
    """

    policy = resolve_egress_policy(config)
    endpoint_class = spec.resolve_endpoint_class(api_base)
    decision = evaluate_provider_egress(
        api_base,
        endpoint_class=endpoint_class,
        allowed_domains=policy.allowed_domains,
        blocked_domains=policy.blocked_domains,
    )
    if decision.allowed:
        logger.trace(
            "Model egress ok: provider={} host={} endpoint_class={}",
            spec.name,
            decision.host,
            decision.endpoint_class,
        )
        return

    message = describe_denial(
        provider=spec.name,
        phase=phase,
        decision=decision,
        policy=policy,
        api_base=api_base,
    )
    if policy.mode == WARN:
        logger.warning(message)
        return
    raise ConfigError(message)


def make_llm_provider(
    config: DeepCodeConfig,
    *,
    phase: str = "default",
    model: str | None = None,
    provider_name: str | None = None,
) -> LLMProvider:
    """Instantiate the right :class:`LLMProvider` for the requested phase.

    Provider resolution mirrors nanobot's ``_make_provider``: the matched
    :class:`~core.providers.registry.ProviderSpec` decides which backend
    (``openai_compat``, ``anthropic``, ...) is instantiated. ``GenerationSettings``
    are derived from the resolved phase settings.

    The resolved endpoint passes the model-egress policy once, here — as it
    does in ``ConnectionResolver.build_provider``, the other construction
    point — so gating construction covers every backend without teaching each
    SDK client about policy.
    """
    provider_cfg, spec, chosen_model, settings = _resolve_spec_for_phase(
        config, phase, provider_override=provider_name, model_override=model
    )
    if spec is None:
        raise ConfigError(
            f"Could not match a provider for model '{chosen_model}' (phase '{phase}'). "
            "Set agents.defaults.provider or fill in the matching providers.<name>.apiKey."
        )

    protocol = provider_cfg.protocol if provider_cfg else "auto"
    backend = protocol_adapter(protocol, spec.backend)
    api_key = provider_cfg.api_key if provider_cfg else None
    api_base = provider_cfg.api_base if provider_cfg else None
    extra_headers = provider_cfg.extra_headers if provider_cfg else None

    auth_mode = provider_cfg.auth if provider_cfg else "api_key"
    if auth_mode == "none" and backend == "anthropic":
        raise ConfigError("Anthropic Messages requires an API key")
    needs_key = auth_mode != "none" and not (
        spec.is_oauth or spec.is_local or spec.is_direct
    )
    if needs_key and not api_key:
        raise ConfigError(
            f"Provider '{spec.name}' (phase '{phase}') requires providers.{spec.name}.apiKey "
            "in deepcode_config.json"
        )

    effective_base = api_base or spec.default_api_base or None
    # P0-1: one egress decision per provider construction. Placed after
    # `effective_base` so the spec's own default endpoint is judged too.
    enforce_provider_egress(config, spec, effective_base, phase=phase)

    if backend == "anthropic":
        from core.providers.anthropic import AnthropicProvider

        provider: LLMProvider = AnthropicProvider(
            api_key=api_key,
            api_base=effective_base,
            default_model=chosen_model,
            extra_headers=extra_headers,
            compat=provider_cfg.compat if provider_cfg else None,
        )
    elif backend == "openai_compat":
        from core.providers.openai_compat import OpenAICompatProvider

        provider = OpenAICompatProvider(
            api_key=api_key,
            api_base=effective_base,
            default_model=chosen_model,
            extra_headers=extra_headers,
            spec=spec,
            protocol=protocol,
            compat=provider_cfg.compat if provider_cfg else None,
            auth_mode=auth_mode,
        )
    else:
        raise ValueError(
            f"Unsupported provider backend '{backend}' for spec '{spec.name}'"
        )

    provider.generation = GenerationSettings(
        temperature=settings.temperature,
        max_tokens=settings.max_tokens,
        reasoning_effort=settings.reasoning_effort,
    )
    return provider


__all__ = [
    "DEEPCODE_HOME_ENV",
    "AgentDefaults",
    "AgentPhase",
    "AgentsConfig",
    "ConfigError",
    "ConnectionProfileConfig",
    "ManualModelConfig",
    "DeepCodeConfig",
    "DictationConfig",
    "DocumentSegmentationConfig",
    "EgressPolicyConfig",
    "LLMLoggerConfig",
    "LoggerConfig",
    "LoggerGlobalFile",
    "LoggerLLMSink",
    "LoggerPathSettings",
    "LoggerTaskFile",
    "MCPServerSchema",
    "McpServerDefinition",
    "ProviderConfig",
    "ProvidersConfig",
    "ResolvedAgentSettings",
    "ToolsConfig",
    "WorkspaceConfig",
    "credential_variables",
    "deepcode_home",
    "default_config_path",
    "home_config_path",
    "load_config",
    "make_llm_provider",
]
