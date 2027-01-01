"""Frontend-neutral boundary around the legacy Paper2Code execution kernel."""

from __future__ import annotations

import asyncio
import json
import logging
import sys
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, Protocol

from core.domain.common import JsonObject
from core.platform_compat import script_command

if TYPE_CHECKING:
    from core.config import DeepCodeConfig


WorkflowOutcomeStatus = Literal["completed", "incomplete", "cancelled"]
ProgressCallback = Callable[[str, int, int, str, JsonObject], Awaitable[None]]
InteractionCallback = Callable[[JsonObject], Awaitable[JsonObject]]

# The MCP servers of a Paper2Code run that ship with DeepCode, by the file in
# ``tools`` that each one is.
BUNDLED_SERVERS = {
    "code-implementation": "code_implementation_server.py",
    "command-executor": "command_executor.py",
    "code-reference-indexer": "code_reference_indexer.py",
    "github-downloader": "git_command.py",
}


@dataclass(frozen=True, slots=True)
class WorkflowExecutionRequest:
    run_id: str
    kind: str
    source_type: str
    source: str
    options: JsonObject
    workspace: Path
    checkpoint: JsonObject = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ArtifactSpec:
    kind: str
    name: str
    media_type: str
    path: Path
    metadata: JsonObject = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class WorkflowOutcome:
    status: WorkflowOutcomeStatus
    summary: str
    result: JsonObject = field(default_factory=dict)
    artifacts: tuple[ArtifactSpec, ...] = ()


@dataclass(frozen=True, slots=True)
class WorkflowCallbacks:
    progress: ProgressCallback
    interact: InteractionCallback


class WorkflowRunner(Protocol):
    """Runs a workflow. A runner may also define ``preflight(config, *,
    source_type, options, workspace)``, which ``workflow/start`` calls to
    refuse a request before a run is created."""

    async def run(
        self,
        request: WorkflowExecutionRequest,
        callbacks: WorkflowCallbacks,
    ) -> WorkflowOutcome: ...


class DefaultWorkflowRunner:
    """Lazy adapter; importing workflow/Docling code never slows App Server startup."""

    def preflight(
        self,
        config: DeepCodeConfig,
        *,
        source_type: str,
        options: JsonObject,
        workspace: Path,
    ) -> None:
        """Refuse a request at ``workflow/start``, before a run exists."""
        _require_mcp_servers(config, source_type, options, workspace)

    async def run(
        self,
        request: WorkflowExecutionRequest,
        callbacks: WorkflowCallbacks,
    ) -> WorkflowOutcome:
        from workflows.agent_orchestration_engine import (
            execute_chat_based_planning_pipeline,
            execute_multi_agent_research_pipeline,
        )
        from core.compat.runtime import get_runtime
        from workflows.plan_review_runtime import PlanReviewCancelled

        # Checked again: the configuration may have changed since the start.
        _require_mcp_servers(
            get_runtime().config,
            request.source_type,
            request.options,
            request.workspace,
        )
        workflow_root = request.workspace / ".deepcode" / "workflows"
        task_id = str(request.checkpoint.get("taskId") or request.run_id)
        await callbacks.progress(
            "preparing",
            1,
            100,
            "Preparing isolated workflow workspace",
            {
                "taskId": task_id,
                "workflowRoot": str(workflow_root),
            },
        )

        progress_tail: asyncio.Task[None] | None = None

        def report(percent: int, message: str, *_extra: Any) -> None:
            nonlocal progress_tail
            stage = _stage_for_progress(percent)
            previous = progress_tail

            async def persist() -> None:
                if previous is not None:
                    await previous
                await callbacks.progress(
                    stage,
                    max(0, min(int(percent), 100)),
                    100,
                    str(message),
                    {"taskId": task_id, "workflowRoot": str(workflow_root)},
                )

            progress_tail = asyncio.create_task(persist())

        logger = logging.getLogger(f"deepcode.workflow.{request.run_id}")
        source = _resume_source(request, workflow_root, task_id)
        try:
            if request.source_type in {"local", "url"}:
                raw_result = await execute_multi_agent_research_pipeline(
                    source,
                    logger,
                    progress_callback=report,
                    enable_indexing=bool(request.options.get("enableIndexing", False)),
                    task_id=task_id,
                    plan_review_callback=(
                        callbacks.interact
                        if bool(request.options.get("planReview", True))
                        else None
                    ),
                    workflow_root=workflow_root,
                    strict_outcomes=True,
                )
            else:
                requirement = request.source
                if request.source_type == "repository":
                    requirement = (
                        "Analyze and improve or reproduce the following repository. "
                        f"Use it as the authoritative source: {request.source}"
                    )
                raw_result = await execute_chat_based_planning_pipeline(
                    requirement,
                    logger,
                    progress_callback=report,
                    enable_indexing=bool(request.options.get("enableIndexing", False)),
                    task_id=task_id,
                    plan_review_callback=(
                        callbacks.interact
                        if bool(request.options.get("planReview", True))
                        else None
                    ),
                    workflow_root=workflow_root,
                    return_details=True,
                    strict_outcomes=True,
                )
        except PlanReviewCancelled as exc:
            return WorkflowOutcome(status="cancelled", summary=str(exc))
        finally:
            if progress_tail is not None:
                await progress_tail

        normalized = _normalize_result(raw_result, workflow_root, task_id)
        status = str(normalized.get("status") or "error")
        completed = status == "completed"
        summary = str(
            normalized.get("summary") or normalized.get("message") or raw_result
        )
        artifacts = _artifact_specs(normalized, workflow_root, task_id)
        return WorkflowOutcome(
            status="completed" if completed else "incomplete",
            summary=summary[:4_000],
            result=_json_result(normalized),
            artifacts=artifacts,
        )


def with_bundled_servers(config: DeepCodeConfig) -> DeepCodeConfig:
    """``config`` for one Paper2Code run, with the servers that ship with it.

    They run commands and write files, so only the run's own copy holds them,
    never the configuration that Sessions and automations read. An entry of
    the user's own with the same name wins.
    """
    from core.config import MCPServerSchema

    servers = {
        name: MCPServerSchema(**entry) for name, entry in _bundled_entries().items()
    }
    tools = config.tools.model_copy(
        update={"mcp_servers": servers | config.tools.mcp_servers}
    )
    return config.model_copy(update={"tools": tools})


def _require_mcp_servers(
    config: DeepCodeConfig, source_type: str, options: JsonObject, workspace: Path
) -> None:
    """Refuse a run whose MCP servers (``tools.mcpServers``) are missing.

    The kernel only logs a missing server, deep in the run, and its agent then
    works with no tools: no file tree is created and no code is written. The
    servers that do not ship with DeepCode are the user's to add, so say how.
    """
    from core.config import ConfigError, home_config_path

    required = ["code-implementation", "command-executor"]
    if options.get("enableIndexing"):
        required.append("code-reference-indexer")
        if source_type in {"local", "url"}:
            # Reference analysis and repository download.
            required += ["fetch", "filesystem", "github-downloader"]
    configured = config.mcp_servers
    missing = [name for name in required if name not in configured]
    if not missing:
        return
    examples = _mcp_server_examples(workspace)
    raise ConfigError(
        f"Paper2Code needs MCP servers that are not configured: {', '.join(missing)}. "
        f"Add them under tools > mcpServers in {home_config_path()}, for example:\n"
        + ",\n".join(
            f"  {json.dumps(name)}: {json.dumps(examples[name])}" for name in missing
        )
    )


def _bundled_entries() -> dict[str, JsonObject]:
    """The ``tools.mcpServers`` entries of the servers that ship with DeepCode."""

    root = Path(__file__).resolve().parents[2]
    # By path, not ``-m``: that looks first in the folder DeepCode was started
    # in, which may have a ``tools`` of its own. The frozen build needs no
    # PYTHONPATH, and its files there would break the Python of a run command.
    env = {} if getattr(sys, "frozen", False) else {"PYTHONPATH": str(root)}
    entries: dict[str, JsonObject] = {}
    for name, script in BUNDLED_SERVERS.items():
        command, *args = script_command(str(root / "tools" / script))
        entries[name] = {"command": command, "args": args, "env": env}
    return entries


def _mcp_server_examples(workspace: Path) -> dict[str, JsonObject]:
    """A working ``tools.mcpServers`` entry for each server the kernel uses."""

    return {
        **_bundled_entries(),
        "fetch": {"command": "uvx", "args": ["mcp-server-fetch"]},
        "filesystem": {
            "command": "npx",
            "args": ["-y", "@modelcontextprotocol/server-filesystem", str(workspace)],
        },
    }


def _stage_for_progress(percent: int) -> str:
    if percent < 25:
        return "preparing"
    if percent < 40:
        return "acquiring_input"
    if percent < 50:
        return "extracting_document"
    if percent < 65:
        return "segmenting_document"
    if percent < 70:
        return "planning"
    if percent < 80:
        return "collecting_references"
    if percent < 85:
        return "indexing"
    if percent < 100:
        return "implementing"
    return "finalizing"


def _resume_source(
    request: WorkflowExecutionRequest, workflow_root: Path, task_id: str
) -> str:
    if not request.checkpoint:
        return request.source
    prefix = "paper" if request.source_type in {"local", "url"} else "chat"
    task_dir = workflow_root / "tasks" / f"{prefix}_{task_id}"
    for name in ("paper.md", "paper.pdf", "paper.docx", "paper.txt", "paper.html"):
        candidate = task_dir / name
        if candidate.is_file():
            return str(candidate)
    return request.source


def _normalize_result(
    raw_result: Any, workflow_root: Path, task_id: str
) -> dict[str, Any]:
    if isinstance(raw_result, dict):
        return dict(raw_result)
    task_dirs = [
        workflow_root / "tasks" / f"paper_{task_id}",
        workflow_root / "tasks" / f"chat_{task_id}",
    ]
    task_dir = next((path for path in task_dirs if path.is_dir()), task_dirs[0])
    return {
        # Legacy string results carry no machine-verifiable completion signal.  Treat
        # them as incomplete instead of inferring success from human-facing prose.
        "status": "incomplete",
        "summary": str(raw_result),
        "paper_dir": str(task_dir),
        "code_directory": str(task_dir / "generate_code"),
    }


def _artifact_specs(
    result: dict[str, Any], workflow_root: Path, task_id: str
) -> tuple[ArtifactSpec, ...]:
    candidates: list[ArtifactSpec] = []
    task_value = result.get("paper_dir") or result.get("taskDirectory")
    task_dir = (
        Path(str(task_value))
        if task_value
        else workflow_root / "tasks" / f"paper_{task_id}"
    )
    known = (
        ("source", "paper.md", "text/markdown"),
        ("source", "paper.markdown", "text/markdown"),
        ("source", "paper.pdf", "application/pdf"),
        (
            "source",
            "paper.docx",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ),
        ("source", "paper.txt", "text/plain"),
        ("source", "paper.html", "text/html"),
        ("source", "paper.htm", "text/html"),
        ("plan", "initial_plan.txt", "text/plain"),
        ("report", "code_implementation_report.txt", "text/plain"),
        ("report", "codebase_index_report.txt", "text/plain"),
    )
    for kind, name, media_type in known:
        path = task_dir / name
        if path.is_file():
            candidates.append(ArtifactSpec(kind, name, media_type, path))
    code_value = result.get("code_directory")
    if not code_value and isinstance(result.get("implementation"), dict):
        code_value = result["implementation"].get("code_directory")
    code_dir = Path(str(code_value)) if code_value else task_dir / "generate_code"
    if code_dir.is_dir():
        candidates.append(
            ArtifactSpec(
                "codebase",
                "Generated code",
                "inode/directory",
                code_dir,
            )
        )
    return tuple(candidates)


def _json_result(result: dict[str, Any]) -> JsonObject:
    return {
        str(key): clean_value
        for key, value in result.items()
        if (clean_value := _json_value(value)) is not _UNSUPPORTED
    }


_UNSUPPORTED = object()


def _json_value(value: Any) -> Any:
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, dict):
        return _json_result(value)
    if isinstance(value, (list, tuple)):
        return [
            clean
            for item in value[:200]
            if (clean := _json_value(item)) is not _UNSUPPORTED
        ]
    return _UNSUPPORTED
