"""Explicit domain-to-wire projections.

Keeping projections here prevents dataclass internals and enum objects from
leaking into JSON-RPC or CLI consumers.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from core.domain.approval import Approval
from core.domain.artifact import Artifact
from core.domain.automation import Automation, AutomationRun
from core.domain.event import DomainEvent
from core.domain.item import Item
from core.domain.project import Project
from core.domain.thread import Thread
from core.domain.thread_goal import GoalCheck, GoalOutcome, ThreadGoal
from core.domain.turn import Turn
from core.domain.workflow import WorkflowRun
from core.mcp.tool_baseline import visible_text

if TYPE_CHECKING:
    from core.application.project_service import DirectoryListing


def file_entry_view(entry) -> dict[str, Any]:
    return {
        "path": entry.path,
        "name": entry.name,
        "kind": entry.kind,
        "size": entry.size,
        "modifiedAt": entry.modified_at,
        "hidden": entry.hidden,
    }


def file_content_view(content) -> dict[str, Any]:
    return {
        "path": content.path,
        "content": content.content,
        "byteSize": content.byte_size,
        "sha256": content.sha256,
        "lineCount": content.line_count,
        "truncated": content.truncated,
    }


def git_status_view(status) -> dict[str, Any]:
    return {
        "repositoryRoot": status.repository_root,
        "branch": status.branch,
        "upstream": status.upstream,
        "ahead": status.ahead,
        "behind": status.behind,
        "detached": status.detached,
        "entries": [
            {
                "path": entry.path,
                "originalPath": entry.original_path,
                "indexStatus": entry.index_status,
                "worktreeStatus": entry.worktree_status,
                "kind": entry.kind,
            }
            for entry in status.entries
        ],
    }


def file_diff_view(file_diff) -> dict[str, Any]:
    return {
        "path": file_diff.path,
        "originalPath": file_diff.original_path,
        "status": file_diff.status,
        "binary": file_diff.binary,
        "additions": file_diff.additions,
        "deletions": file_diff.deletions,
        "revision": file_diff.revision,
        "hunks": [
            {
                "oldStart": hunk.old_start,
                "oldLines": hunk.old_lines,
                "newStart": hunk.new_start,
                "newLines": hunk.new_lines,
                "heading": hunk.heading,
                "lines": [
                    {
                        "kind": line.kind,
                        "text": line.text,
                        "oldLine": line.old_line,
                        "newLine": line.new_line,
                    }
                    for line in hunk.lines
                ],
            }
            for hunk in file_diff.hunks
        ],
    }


def worktree_result_view(result) -> dict[str, Any]:
    return {
        "thread": thread_view(result.thread),
        "path": result.path,
        "branch": result.branch,
        "disposition": result.disposition,
        "dirty": result.dirty,
    }


def terminal_info_view(info) -> dict[str, Any]:
    return {
        "terminalId": info.id,
        "threadId": info.thread_id,
        "pid": info.pid,
        "columns": info.columns,
        "rows": info.rows,
        "workspacePath": info.workspace_path,
    }


def test_command_view(command) -> dict[str, Any]:
    return {"id": command.id, "label": command.label, "argv": list(command.argv)}


def skill_info_view(skill) -> dict[str, Any]:
    return {
        "id": skill.id,
        "name": skill.name,
        "description": skill.description,
        "allowedTools": list(skill.allowed_tools),
        "scope": skill.scope,
        "sourceRoot": skill.source_root,
        "source": skill.source,
        "location": skill.location,
        "originKind": skill.origin_kind,
        "originLabel": skill.origin_label,
        "providerKind": skill.provider_kind,
        "providerId": skill.provider_id,
        "packageId": skill.package_id,
        "status": skill.status,
        "enabled": skill.enabled,
        "selectable": skill.selectable,
        "revision": skill.revision,
        "byteSize": skill.byte_size,
        "shadowedBy": skill.shadowed_by,
        "error": skill.error,
        "displayName": skill.display_name,
        "shortDescription": skill.short_description,
        "iconSmall": skill.icon_small,
        "iconLarge": skill.icon_large,
        "brandColor": skill.brand_color,
        "defaultPrompt": skill.default_prompt,
        "allowImplicitInvocation": skill.allow_implicit_invocation,
        "configurableScopes": list(skill.configurable_scopes),
        "deletable": skill.deletable,
    }


def skill_detail_view(skill) -> dict[str, Any]:
    return {
        **skill_info_view(skill.info),
        "instructions": skill.instructions,
        "truncated": skill.truncated,
    }


def plugin_info_view(plugin) -> dict[str, Any]:
    return {
        "id": plugin.id,
        "name": plugin.name,
        "version": plugin.version,
        "description": plugin.description,
        "status": plugin.status,
        "enabled": plugin.enabled,
        "source": plugin.source,
        "path": plugin.path,
        "schema": plugin.schema,
        "manifestPath": plugin.manifest_path,
        "manifestRevision": plugin.manifest_revision,
        "components": [
            {
                "kind": component.kind,
                "status": component.status,
                "resource": component.resource,
                "itemCount": component.item_count,
                "diagnostics": [
                    plugin_diagnostic_view(item) for item in component.diagnostics
                ],
            }
            for component in plugin.components
        ],
        "diagnostics": [plugin_diagnostic_view(item) for item in plugin.diagnostics],
        "error": plugin.error,
        "displayName": plugin.display_name,
        "homepage": plugin.homepage,
        "prompts": list(plugin.prompts),
        "skills": [
            {"name": skill.name, "description": skill.description}
            for skill in plugin.skills
        ],
        "servers": [
            {
                "id": server.id,
                "name": server.name,
                "transport": server.transport,
                "target": server.target,
                "neededKeys": list(server.needed_keys),
            }
            for server in plugin.servers
        ],
        "origin": (
            {
                "url": plugin.origin.url,
                "path": plugin.origin.path,
                "commit": plugin.origin.commit,
                "catalogId": plugin.origin.catalog,
            }
            if plugin.origin is not None
            else None
        ),
    }


def plugin_preview_view(found) -> dict[str, Any]:
    """A plugin to look at, the catalog found instead, or no newer version."""

    if found is None:
        return {"preview": None, "catalogId": None}
    if not hasattr(found, "plugin"):
        return {"preview": None, "catalogId": found.id}
    return {
        "preview": {
            "id": found.id,
            "change": found.change,
            "plugin": plugin_info_view(found.plugin),
        },
        "catalogId": None,
    }


def pet_view(pet) -> dict[str, Any]:
    return {
        "id": pet.id,
        "name": pet.name,
        "description": pet.description,
        "source": pet.source,
        "mediaType": pet.media_type,
        "size": pet.size,
        "version": pet.version,
        "frame": pet.frame,
        "animations": pet.animations,
        "problem": pet.problem,
    }


def plugin_market_view(market) -> dict[str, Any]:
    return {
        "catalogs": [
            {
                "id": catalog.id,
                "name": catalog.name,
                "url": catalog.url,
                "fetchedAt": catalog.fetched_at,
                "removable": catalog.removable,
                "error": catalog.error,
            }
            for catalog in market.catalogs
        ],
        "entries": [
            {
                "catalogId": entry.catalog_id,
                "name": entry.name,
                "displayName": entry.display_name,
                "description": entry.description,
                "category": entry.category,
                "homepage": entry.homepage,
                "pluginId": entry.installed_id,
            }
            for entry in market.entries
        ],
    }


def plugin_diagnostic_view(diagnostic) -> dict[str, Any]:
    return {
        "code": diagnostic.code,
        "severity": diagnostic.severity,
        "message": diagnostic.message,
        "component": diagnostic.component,
        "resource": diagnostic.resource,
    }


def hook_info_view(hook) -> dict[str, Any]:
    return {
        "eventName": hook.event_name,
        "matcher": hook.matcher,
        "command": hook.command,
        "timeoutSeconds": hook.timeout_seconds,
        "source": hook.source,
        "sourcePath": hook.source_path,
        "displayOrder": hook.display_order,
        "statusMessage": hook.status_message,
    }


def hook_discovery_view(discovery) -> dict[str, Any]:
    approval = discovery.project_hooks
    return {
        "hooks": [hook_info_view(hook) for hook in discovery.hooks],
        "warnings": list(discovery.warnings),
        "truncated": discovery.truncated,
        "projectHooks": {
            "digest": approval.digest,
            "approvedDigest": approval.approved_digest,
            "status": approval.status,
        },
    }


def mcp_server_view(server, *, text_budget: list[int] | None = None) -> dict[str, Any]:
    return {
        "id": server.id,
        "name": server.name,
        "pluginId": server.plugin_id,
        "policyKey": server.policy_key,
        "transport": server.transport,
        "command": server.command,
        "args": list(server.args),
        "cwd": server.cwd,
        "url": server.url,
        "auth": server.auth,
        "enabled": server.enabled,
        "required": server.required,
        "enabledTools": (
            list(server.enabled_tools) if server.enabled_tools is not None else None
        ),
        "disabledTools": list(server.disabled_tools),
        "startupTimeoutSeconds": server.startup_timeout_seconds,
        "toolTimeoutSeconds": server.tool_timeout_seconds,
        "approvalMode": server.approval_mode,
        "description": server.description,
        "envKeys": list(server.env_keys),
        "forwardedEnvKeys": list(server.forwarded_env_keys),
        "requiredEnvKeys": list(server.required_env_keys),
        "missingEnvKeys": list(server.missing_env_keys),
        "savedKeyNames": list(server.saved_key_names),
        "credentialEnvKeys": list(server.credential_env_keys),
        "credentialEnv": dict(server.credential_env),
        "headerKeys": list(server.header_keys),
        "envHttpHeaders": dict(server.env_http_headers),
        "envUrlParams": dict(server.env_url_params),
        "source": server.source,
        "configurationState": server.configuration_state,
        "configurationMessage": server.configuration_message,
        "authState": server.auth_state,
        "runtimeState": server.runtime_state,
        "runtimeMessage": server.runtime_message,
        "toolCount": server.tool_count,
        "resourceCount": server.resource_count,
        "promptCount": server.prompt_count,
        **_tool_changes_view(server, text_budget),
    }


# A server decides how many tools it changes and how long their texts are, so
# what is sent to a client is bounded: a response must fit the RPC limit
# whatever a server does. What does not fit is left out and said to be left
# out; ``deepcode mcp review`` prints everything.
_TOOL_CHANGES_SHOWN = 20
_TOOL_CHANGE_TEXT_SHOWN = 4_000
_TOOL_CHANGE_TEXT_BUDGET = 60_000


def _tool_changes_view(server, text_budget: list[int] | None) -> dict[str, Any]:
    """A server's unaccepted changes as far as they fit.

    ``text_budget`` is the characters still available, shared by the servers
    of one response. ``toolChangesComplete`` is false when a change or part
    of a text was left out: a client then cannot show everything, so it does
    not offer to accept.
    """
    budget = text_budget if text_budget is not None else [_TOOL_CHANGE_TEXT_BUDGET]
    shown: list[dict[str, Any]] = []
    complete = True
    for change in server.tool_changes:
        texts = {
            "tool": change.tool,
            "description": change.description,
            "previousDescription": change.previous_description,
            "schema": change.schema,
            "previousSchema": change.previous_schema,
        }
        item: dict[str, Any] = {
            "changes": list(change.changes),
            "hints": change.hints,
            "reverted": change.reverted,
        }
        size = 0
        for key, text in texts.items():
            visible = None if text is None else visible_text(text)
            limit = 200 if key == "tool" else _TOOL_CHANGE_TEXT_SHOWN
            if visible is not None and len(visible) > limit:
                visible = f"{visible[:limit]} …"
                complete = False
            item[key] = visible
            size += len(visible or "")
        if len(shown) >= _TOOL_CHANGES_SHOWN or size > budget[0]:
            complete = False
            break
        budget[0] -= size
        shown.append(item)
    return {
        "toolChanges": shown,
        "toolChangeCount": server.tool_change_count,
        "toolChangesComplete": complete and server.tool_changes_complete,
        "toolChangesToken": server.tool_changes_token,
    }


def mcp_inventory_view(inventory) -> dict[str, Any]:
    text_budget = [_TOOL_CHANGE_TEXT_BUDGET]
    return {
        "servers": [
            mcp_server_view(server, text_budget=text_budget)
            for server in inventory.servers
        ],
        "userConfigPath": inventory.user_config_path,
        "projectConfigPath": inventory.project_config_path,
    }


def agent_preset_view(preset) -> dict[str, Any]:
    """One agent-preset roster row for the wire (AgentPresetEntry)."""
    return {
        "id": preset.id,
        "trust": preset.trust,
        "name": preset.display_name or preset.id,
        "description": preset.description,
        "tools": list(preset.tools) if preset.tools is not None else None,
        "disallowedTools": (
            list(preset.disallowed_tools)
            if preset.disallowed_tools is not None
            else None
        ),
        "broken": preset.broken,
    }


def mcp_preset_inventory_view(inventory) -> dict[str, Any]:
    return {
        "presets": [
            {
                "id": preset.id,
                "displayName": preset.display_name,
                "category": preset.category,
                "description": preset.description,
                "docsUrl": preset.docs_url,
                "transport": preset.transport,
                "auth": preset.auth,
                "requires": preset.requires,
                "note": preset.note,
                "requiredEnvironment": list(preset.required_environment),
                "missingEnvironment": list(preset.missing_environment),
                "configured": preset.configured,
            }
            for preset in inventory.presets
        ],
        "source": inventory.source,
        "sourceRevision": inventory.source_revision,
    }


def mcp_probe_view(result) -> dict[str, Any]:
    return {
        "serverId": result.server_id,
        "name": result.name,
        "ok": result.ok,
        "transport": result.transport,
        "toolCount": result.tool_count,
        "resourceCount": result.resource_count,
        "promptCount": result.prompt_count,
        "elapsedSeconds": result.elapsed_seconds,
        "error": result.error,
        "needsLogin": result.needs_login,
    }


def mcp_probe_all_view(results) -> dict[str, Any]:
    probed = [mcp_probe_view(result) for result in results]
    return {
        "ok": all(item["ok"] for item in probed),
        "total": len(probed),
        "failed": sum(1 for item in probed if not item["ok"]),
        "servers": probed,
    }


def mcp_oauth_flow_view(flow) -> dict[str, Any]:
    return {
        "flowId": flow.flow_id,
        "serverId": flow.server_id,
        "name": flow.name,
        "status": flow.status,
        "authorizationUrl": flow.authorization_url,
        "expiresInSeconds": flow.expires_in_seconds,
        "error": flow.error,
    }


def automation_view(automation: Automation) -> dict[str, Any]:
    return {
        "id": automation.id,
        "projectId": automation.project_id,
        "threadId": automation.thread_id,
        "name": automation.name,
        "currentRevisionId": automation.current_revision_id,
        "prompt": automation.prompt,
        "status": automation.status.value,
        "scheduleKind": automation.schedule_kind.value,
        "intervalSeconds": automation.interval_seconds,
        "nextRunAt": timestamp(automation.next_run_at),
        "lastRunAt": timestamp(automation.last_run_at),
        "createdAt": timestamp(automation.created_at),
        "updatedAt": timestamp(automation.updated_at),
    }


def automation_run_view(run: AutomationRun) -> dict[str, Any]:
    return {
        "id": run.id,
        "automationId": run.automation_id,
        "revisionId": run.revision_id,
        "occurrenceId": run.occurrence_id,
        "threadId": run.thread_id,
        "goalId": run.goal_id,
        "turnId": run.turn_id,
        "trigger": run.trigger.value,
        "status": run.status.value,
        "scheduledFor": timestamp(run.scheduled_for),
        "detail": run.detail,
        "createdAt": timestamp(run.created_at),
        "updatedAt": timestamp(run.updated_at),
        "startedAt": timestamp(run.started_at),
        "completedAt": timestamp(run.completed_at),
    }


def thread_goal_view(goal: ThreadGoal) -> dict[str, Any]:
    """Project the minimal Goal without legacy Attempt aggregates."""

    return {
        "id": goal.id,
        "threadId": goal.thread_id,
        "objective": goal.objective,
        "status": goal.status.value,
        "tokenBudget": goal.token_budget,
        "timeBudgetSeconds": goal.time_budget_seconds,
        "tokensUsed": goal.tokens_used,
        "timeUsedSeconds": goal.time_used_seconds,
        "skillIds": list(goal.skill_ids),
        "checks": [goal_check_view(check) for check in goal.checks],
        "proposedChecks": [goal_check_view(check) for check in goal.proposed_checks],
        "createdAt": timestamp(goal.created_at),
        "updatedAt": timestamp(goal.updated_at),
    }


def goal_check_view(check: GoalCheck) -> dict[str, Any]:
    return {"requirement": check.requirement, "command": list(check.command)}


def goal_outcome_view(outcome: GoalOutcome) -> dict[str, Any]:
    return {
        "status": outcome.status.value,
        "reason": outcome.reason,
        "reasonCode": outcome.reason_code,
        "source": outcome.source.value,
        "decidedByTurnId": outcome.decided_by_turn_id,
        "decidedAt": timestamp(outcome.decided_at),
        "evidenceRefs": [
            {
                "itemId": evidence.item_id,
                "turnId": evidence.turn_id,
                "kind": evidence.kind,
                "status": evidence.status,
                "summary": evidence.summary,
            }
            for evidence in outcome.evidence_refs
        ],
    }


def timestamp(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def project_view(project: Project) -> dict[str, Any]:
    return {
        "id": project.id,
        "canonicalPath": project.canonical_path,
        "folderExists": os.path.isdir(project.canonical_path),
        "displayName": project.display_name,
        "trustState": project.trust_state.value,
        "settings": project.settings,
        "createdAt": timestamp(project.created_at),
        "updatedAt": timestamp(project.updated_at),
        "lastOpenedAt": timestamp(project.last_opened_at),
    }


def directory_listing_view(listing: DirectoryListing) -> dict[str, Any]:
    return {
        "path": listing.path,
        "parent": listing.parent,
        "home": listing.home,
        "folders": [
            {"name": name, "path": os.path.join(listing.path, name)}
            for name in listing.folders
        ],
        "truncated": listing.truncated,
    }


def thread_view(thread: Thread) -> dict[str, Any]:
    return {
        "id": thread.id,
        "projectId": thread.project_id,
        "parentThreadId": thread.parent_thread_id,
        "title": thread.title,
        "mode": thread.mode.value,
        "status": thread.status.value,
        "queued": thread.queued,
        "blocked": thread.blocked,
        "model": thread.model,
        "connectionId": thread.connection_id,
        "reasoningEffort": thread.reasoning_effort,
        "contextWindow": thread.context_window,
        "accessPresetOverride": (
            thread.access_preset_override.value
            if thread.access_preset_override is not None
            else None
        ),
        "workspacePath": thread.workspace_path,
        "worktreePath": thread.worktree_path,
        "agentPreset": thread.agent_preset,
        "createdAt": timestamp(thread.created_at),
        "updatedAt": timestamp(thread.updated_at),
        "archivedAt": timestamp(thread.archived_at),
    }


def turn_view(turn: Turn) -> dict[str, Any]:
    return {
        "id": turn.id,
        "threadId": turn.thread_id,
        "ordinal": turn.ordinal,
        "prompt": turn.prompt,
        "skillIds": list(turn.skill_ids),
        "executionProfile": (
            turn.execution_profile.to_dict()
            if turn.execution_profile is not None
            else None
        ),
        "executionPermissionMode": (
            turn.execution_permission_mode.value
            if turn.execution_permission_mode is not None
            else None
        ),
        "executionSecurityProfile": (
            turn.execution_security_profile.to_dict()
            if turn.execution_security_profile is not None
            else None
        ),
        "goalId": turn.goal_id,
        "status": turn.status.value,
        "stopReason": turn.stop_reason,
        "errorCode": turn.error_code,
        "errorMessage": turn.error_message,
        "startedAt": timestamp(turn.started_at),
        "completedAt": timestamp(turn.completed_at),
    }


def item_view(item: Item) -> dict[str, Any]:
    return {
        "id": item.id,
        "threadId": item.thread_id,
        "turnId": item.turn_id,
        "ordinal": item.ordinal,
        "kind": item.kind.value,
        "status": item.status.value,
        "summary": item.summary,
        "payload": item.payload,
        "createdAt": timestamp(item.created_at),
        "updatedAt": timestamp(item.updated_at),
    }


def approval_view(approval: Approval) -> dict[str, Any]:
    return {
        "id": approval.id,
        "threadId": approval.thread_id,
        "turnId": approval.turn_id,
        "itemId": approval.item_id,
        "category": approval.category.value,
        "status": approval.status.value,
        "request": approval.request,
        "decision": approval.decision,
        "requestedAt": timestamp(approval.requested_at),
        "resolvedAt": timestamp(approval.resolved_at),
    }


def workflow_view(run: WorkflowRun) -> dict[str, Any]:
    return {
        "id": run.id,
        "threadId": run.thread_id,
        "turnId": run.turn_id,
        "kind": run.kind,
        "status": run.status.value,
        "input": run.input,
        "result": run.result,
        "attempt": run.attempt,
        "retryOf": run.retry_of,
        "currentStage": run.current_stage,
        "progressCurrent": run.progress_current,
        "progressTotal": run.progress_total,
        "checkpoint": run.checkpoint,
        "createdAt": timestamp(run.created_at),
        "updatedAt": timestamp(run.updated_at),
        "startedAt": timestamp(run.started_at),
        "completedAt": timestamp(run.completed_at),
        "errorCode": run.error_code,
        "errorMessage": run.error_message,
    }


def artifact_view(artifact: Artifact) -> dict[str, Any]:
    return {
        "id": artifact.id,
        "threadId": artifact.thread_id,
        "turnId": artifact.turn_id,
        "workflowRunId": artifact.workflow_run_id,
        "kind": artifact.kind,
        "name": artifact.name,
        "mediaType": artifact.media_type,
        "storagePath": artifact.storage_path,
        "byteSize": artifact.byte_size,
        "metadata": artifact.metadata,
        "createdAt": timestamp(artifact.created_at),
    }


def event_view(event: DomainEvent) -> dict[str, Any]:
    return {
        "eventId": event.id,
        "sequence": event.sequence,
        "type": event.type,
        "threadId": event.thread_id,
        "turnId": event.turn_id,
        "itemId": event.item_id,
        "timestamp": timestamp(event.timestamp),
        "payload": event.payload,
    }
