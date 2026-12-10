"""Native coding tools (P2, L2).

Until now every file/shell operation went through MCP servers. P2 adds a
small set of *native* tools built on the kernel's ``Tool`` base class, so a
general coding agent can read / write / edit files directly with the
reliability that makes Codex/Claude Code pleasant to use. The centerpiece is
:mod:`core.harness.tools.replace` — a fuzzy edit engine (nine matching
strategies) that makes exact-string edits succeed even when whitespace or
indentation drift, instead of failing on the first mismatch.

These are pure mechanism: file I/O + the permission/sandbox seams from P1.
``default_coding_tools`` assembles them into a :class:`ToolRegistry` any
:class:`~core.events.session.AgentSession` can consume.
"""

from collections.abc import Callable, Collection
from typing import Any

from core.domain.execution_security import (
    ExecutionAccessPreset,
    ExecutionSecurityProfile,
    FilesystemScope,
)
from core.harness.tools.background import (
    BashKillTool,
    BashOutputTool,
    BackgroundShells,
)
from core.harness.tools.files import EditTool, ReadTool, WriteTool
from core.harness.tools.notebook import NotebookEditTool
from core.harness.tools.patch import ApplyPatchTool, PatchError, parse_patch
from core.harness.tools.plan_mode import EnterPlanModeTool, ExitPlanModeTool
from core.harness.tools.replace import (
    DisproportionateMatchError,
    MultipleMatchesError,
    NotFoundError,
    replace,
)
from core.harness.tools.run_steps import RunStepsTool
from core.harness.tools.search import GlobTool, GrepTool
from core.harness.tools.shell import BashTool
from core.harness.tools.web import WebFetchTool
from core.harness.tools.web_search import WebSearchTool


__all__ = [
    "ApplyPatchTool",
    "BashKillTool",
    "BashOutputTool",
    "BashTool",
    "DisproportionateMatchError",
    "EditTool",
    "EnterPlanModeTool",
    "ExitPlanModeTool",
    "GlobTool",
    "GrepTool",
    "MultipleMatchesError",
    "NotebookEditTool",
    "NotFoundError",
    "PatchError",
    "ReadTool",
    "RunStepsTool",
    "WriteTool",
    "WebFetchTool",
    "WebSearchTool",
    "default_coding_tools",
    "parse_patch",
    "replace",
]


def default_coding_tools(
    workspace,
    *,
    skills=None,
    skill_runtime=None,
    ask_user=None,
    agent_control=None,
    parent_tool_names: Callable[[], Collection[str]] | None = None,
    goal_runtime=None,
    execution_security_profile: ExecutionSecurityProfile | None = None,
    read_only_workspace: bool = False,
    plan_mode_controller: Any | None = None,
):
    """Build a :class:`ToolRegistry` with the native coding tool set.

    read / write / edit / apply_patch / notebook_edit / bash / grep / glob /
    web_fetch / web_search / memory / update_plan over ``workspace``;
    ``bash_output`` and ``bash_kill`` manage shells started with
    ``bash run_in_background``. ``workspace`` is the root the tools resolve relative
    paths against and, unless an explicit Full Access profile is supplied, the
    boundary write / edit / apply_patch / bash are fenced to. ``memory``
    persists notes under ``.deepcode/memory/``;
    ``update_plan`` is the agent's self-driven TODO plan.

    ``skill_runtime`` is the preferred shared, live catalog. ``skills`` remains
    as a compatibility input for callers with a static ``SkillRegistry``.

    ``ask_user``: an optional callback that prompts a human. When provided (an
    interactive frontend), the ``request_user_input`` tool is registered so the
    agent can ask when blocked; headless runs pass none and the tool is absent.

    ``agent_control``: an :class:`~core.harness.agents.control.AgentControl`.
    When provided (a top-level session), the ``spawn_agent`` + ``wait_agent``
    delegation tools are registered; a spawned sub-agent gets no control, so
    delegation cannot recurse.

    ``read_only_workspace``: only read / grep / glob, plus a bash whose
    commands cannot write the workspace or reach the network where the
    sandbox can fence writes (none otherwise). Every other argument is
    ignored.

    ``plan_mode_controller``: when given, the ``enter_plan_mode`` and
    ``exit_plan_mode`` tools are registered so the model can ask for the
    read-only planning posture and leave it again. The permission engine
    enforces the posture; the tools only flip the session controller. The session registers optional composed tools after applying its policy.
    """
    from core.agent_runtime.tools.registry import ToolRegistry
    from core.harness.memory import MemoryTool
    from core.harness.skills import SkillTool, discover_skills
    from core.harness.tools.goal import (
        GetGoalTool,
        ProposeGoalChecksTool,
        UpdateGoalTool,
    )
    from core.harness.tools.plan import UpdatePlanTool
    from core.harness.tools.spawn_agent import (
        InterruptAgentTool,
        ListAgentsTool,
        SendMessageTool,
        SpawnAgentTool,
        WaitAgentTool,
    )
    from core.harness.tools.user_input import RequestUserInputTool

    registry = ToolRegistry()
    if read_only_workspace:
        from core.harness.sandbox import fences_writes

        read_only_tools = [
            ReadTool(workspace),
            GrepTool(workspace),
            GlobTool(workspace),
        ]
        if fences_writes():
            read_only_tools.append(BashTool(workspace, read_only_workspace=True))
        for tool in read_only_tools:
            registry.register(tool)
        return registry
    allow_outside_workspace = bool(
        execution_security_profile is not None
        and execution_security_profile.filesystem_scope is FilesystemScope.UNRESTRICTED
    )
    command_sandbox = (
        execution_security_profile.command_sandbox
        if execution_security_profile is not None
        else None
    )
    # The same switch as the permission engine's protected-path guard.
    protect_sensitive_paths = (
        execution_security_profile is None
        or execution_security_profile.access_preset
        is not ExecutionAccessPreset.FULL_ACCESS
    )
    background_shells = BackgroundShells()
    registry.on_close(background_shells.aclose)
    tools = [
        ReadTool(workspace),
        WriteTool(
            workspace,
            allow_outside_workspace=allow_outside_workspace,
        ),
        EditTool(
            workspace,
            allow_outside_workspace=allow_outside_workspace,
        ),
        ApplyPatchTool(
            workspace,
            allow_outside_workspace=allow_outside_workspace,
        ),
        NotebookEditTool(
            workspace,
            allow_outside_workspace=allow_outside_workspace,
        ),
        BashTool(
            workspace,
            sandbox_enabled=command_sandbox,
            background_shells=background_shells,
        ),
        GrepTool(workspace, protect_sensitive_paths=protect_sensitive_paths),
        GlobTool(workspace, protect_sensitive_paths=protect_sensitive_paths),
        MemoryTool(workspace),
        UpdatePlanTool(),  # the agent's self-driven TODO plan
        WebFetchTool(),
        WebSearchTool(),
        BashOutputTool(background_shells),
        BashKillTool(background_shells),
    ]
    # Standalone fallback is workspace-hermetic (no ambient ~/.claude scan);
    # build_agent_session passes the full project+user set via `skills`.
    if plan_mode_controller is not None:
        tools.extend(
            (
                EnterPlanModeTool(plan_mode_controller),
                ExitPlanModeTool(plan_mode_controller),
            )
        )
    if skill_runtime is not None:
        # Always register the dynamic tool: a Skill added after Session startup
        # must become available on the next Turn without rebuilding the Agent.
        tools.append(SkillTool(skill_runtime))
    else:
        skill_registry = (
            discover_skills(workspace, include_user=False) if skills is None else skills
        )
        if skill_registry:
            tools.append(SkillTool(skill_registry))
    # These tools are installed only on the owning session. Native children
    # build their own registry and have no user-input, delegation or goal host.
    session_tools = []
    if ask_user is not None:
        session_tools.append(RequestUserInputTool(ask_user))
    if agent_control is not None:

        def delegatable_tool_names() -> set[str]:
            names = set(registry.tool_names)
            if parent_tool_names is not None:
                names.intersection_update(parent_tool_names())
            return names.difference(tool.name for tool in session_tools)

        session_tools.extend(
            (
                SpawnAgentTool(agent_control, known_tools=delegatable_tool_names),
                WaitAgentTool(agent_control),
                ListAgentsTool(agent_control),
                InterruptAgentTool(agent_control),
                SendMessageTool(agent_control),
            )
        )
    if goal_runtime is not None:
        session_tools.append(GetGoalTool(goal_runtime))
        session_tools.append(UpdateGoalTool(goal_runtime))
        session_tools.append(ProposeGoalChecksTool(goal_runtime))
    for tool in (*tools, *session_tools):
        registry.register(tool)
    return registry
