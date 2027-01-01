import i18n, { type TFunction } from "i18next";

import { serviceText } from "../../app/serviceText";
import type { Approval, Item } from "../../generated/app-server";

interface ItemPresentation {
  stage: string;
  label: string;
  body: string | null;
}

function stringValue(value: unknown): string | null {
  return typeof value === "string" && value.length > 0 ? value : null;
}

/** An error item for a problem the Turn survived, not for its failure. */
export function isWarning(item: Item): boolean {
  return item.kind === "error" && item.payload.severity === "warning";
}

/** An item's one line; a test run's and a warning's is a sentence of the service. */
export function itemSummary(item: Item): string {
  return item.kind === "test_result" || isWarning(item)
    ? serviceText(item.summary)
    : item.summary;
}

/** How an item reads to the user: its stage, its label and its text. */
export function presentItem(item: Item, t: TFunction): ItemPresentation {
  const text = stringValue(item.payload.text);
  const result = stringValue(item.payload.resultPreview);
  switch (item.kind) {
    case "user_message":
      return {
        stage: t("item.stage.intent", "Intent"),
        label: t("item.kind.request", "Request"),
        body: text ?? item.summary,
      };
    case "assistant_message":
      return {
        stage: t("item.stage.response", "Response"),
        label: t("item.kind.agent", "Agent"),
        body: text ?? item.summary,
      };
    case "reasoning_summary":
      return {
        stage: t("item.stage.reasoning", "Reasoning"),
        label: t("item.kind.thinking", "Thinking"),
        body:
          stringValue(item.payload.summaryText) ??
          stringValue(item.payload.traceText) ??
          text ??
          result ??
          item.summary,
      };
    case "plan":
      if (item.payload.interactionId)
        return {
          stage: t("item.stage.plan", "Plan"),
          label: t("workflow.interaction.title", "Review the plan"),
          body: null,
        };
      return {
        stage: t("item.stage.plan", "Plan"),
        label: t("item.kind.plan", "Execution plan"),
        body: text ?? result ?? item.summary,
      };
    case "approval_request":
      return {
        stage: t("item.stage.approval", "Approval"),
        label: t("item.kind.approval", "Permission review"),
        body: item.summary,
      };
    case "command_execution":
      return {
        stage: t("item.stage.tool", "Tool"),
        label: t("item.kind.command", "Command"),
        body: result ?? item.summary,
      };
    case "tool_call":
      return {
        stage: t("item.stage.tool", "Tool"),
        label: t("item.kind.toolCall", "Tool call"),
        body: result ?? item.summary,
      };
    case "file_change":
      return {
        stage: t("item.stage.change", "Change"),
        label: t("item.kind.fileChange", "File change"),
        body: result ?? item.summary,
      };
    case "diff":
      return {
        stage: t("item.stage.change", "Change"),
        label: t("item.kind.diff", "Diff"),
        body: text ?? item.summary,
      };
    case "test_result":
      return {
        stage: t("item.stage.verify", "Verify"),
        label: t("item.kind.testResult", "Test result"),
        body:
          [item.payload.stdout, item.payload.stderr].filter(stringValue).join("\n") ||
          item.summary,
      };
    case "artifact":
      return {
        stage: t("item.stage.artifact", "Artifact"),
        label: t("item.kind.artifact", "Artifact"),
        body: item.summary,
      };
    case "workflow_stage":
      return {
        stage: t("item.stage.workflow", "Workflow"),
        label:
          workflowFiles(item.summary, t) ??
          workflowStageText(item.payload.stage, t) ??
          t("item.kind.workflowStage", "Workflow stage"),
        body: null,
      };
    case "error":
      if (isWarning(item))
        return {
          stage: t("item.stage.warning", "Warning"),
          label: t("item.kind.warning", "Warning"),
          body: text ?? item.summary,
        };
      return {
        stage: t("item.stage.error", "Error"),
        label: t("item.kind.error", "Execution error"),
        body: text ?? item.summary,
      };
    case "completion":
      return {
        stage: t("item.stage.complete", "Complete"),
        label: t("item.kind.completion", "Turn complete"),
        body: item.summary,
      };
  }
}

/** Why the agent ended a Turn itself, in words; null for any other end. */
export function agentStopText(
  stopReason: string | null | undefined,
  t: TFunction,
): string | null {
  switch (stopReason) {
    case "error":
      return t("turn.failed.error", "The agent stopped because of an error.");
    case "empty_final_response":
      return t("turn.failed.empty", "The model returned an empty answer.");
    case "busy":
      return t("turn.failed.busy", "The Session was busy with another Turn.");
    case "invalid_skill":
      return t("turn.failed.invalidSkill", "A selected skill could not be loaded.");
    case "no_progress":
      return t(
        "turn.failed.noProgress",
        "The agent stopped: its recent tool calls kept bringing nothing new.",
      );
    default:
      return null;
  }
}

/**
 * What a tool step did, in words. Built-in tools are named by their kind of
 * activity or, for DeepCode's own tools, by name; any other tool keeps the
 * name the service gives it.
 */
export function activityLabel(
  activity: { kind: string; label: string },
  t: TFunction,
  toolName?: string,
): string {
  switch (toolName) {
    case "get_goal":
      return t("tool.getGoal", "Check Goal");
    case "update_goal":
      return t("tool.updateGoal", "Update Goal");
    case "spawn_agent":
      return t("tool.spawnAgent", "Start agent");
    case "wait_agent":
      return t("tool.waitAgent", "Wait for agent");
    case "list_agents":
      return t("tool.listAgents", "List agents");
    case "interrupt_agent":
      return t("tool.interruptAgent", "Interrupt agent");
    case "send_message":
      return t("tool.sendMessage", "Message agent");
    case "request_user_input":
      return t("tool.requestUserInput", "Ask you");
    case "web_fetch":
      return t("tool.webFetch", "Fetch web page");
    case "propose_goal_checks":
      return t("tool.proposeGoalChecks", "Propose checks");
    case "web_search":
      return t("tool.webSearch", "Search the web");
    case "skill":
      return t("tool.skill", "Use Skill");
    case "memory":
      return t("tool.memory", "Memory");
    case "notebook_edit":
      return t("tool.notebookEdit", "Edit notebook");
    case "bash_output":
      return t("tool.bashOutput", "Read command output");
    case "bash_kill":
      return t("tool.bashKill", "Stop command");
    case "code":
      return t("tool.code", "Run code");
    case "run_steps":
      return t("tool.runSteps", "Run steps");
  }
  switch (activity.kind) {
    case "read":
      return t("activity.read", "Read");
    case "search":
      return t("activity.search", "Search");
    case "list":
      return t("activity.list", "List");
    case "run":
      return t("activity.run", "Run");
    case "edit":
      return t("activity.edit", "Edit");
    case "plan":
      return t("activity.plan", "Update plan");
    default:
      return activity.label;
  }
}

/** How many of its files a Paper2Code run has written, if it says so. */
function workflowFiles(message: string, t: TFunction): string | null {
  const [, done, total] = /(\d+)\/(\d+) (?:planned )?files completed/.exec(message) ?? [];
  return total
    ? t("workflow.files", "{{done}} of {{total}} files", { done, total })
    : null;
}

/** What a Paper2Code run does at a stage; null for one it does not name. */
export function workflowStageText(stage: unknown, t: TFunction): string | null {
  switch (stage) {
    case "preparing":
      return t("workflow.stage.preparing", "Get ready");
    case "acquiring_input":
      return t("workflow.stage.acquiring", "Fetch the paper");
    case "extracting_document":
      return t("workflow.stage.extracting", "Read the paper");
    case "segmenting_document":
      return t("workflow.stage.segmenting", "Split it into parts");
    case "planning":
      return t("workflow.stage.planning", "Make the plan");
    case "collecting_references":
      return t("workflow.stage.references", "Look up the code it cites");
    case "indexing":
      return t("workflow.stage.indexing", "Study the code it cites");
    case "implementing":
      return t("workflow.stage.implementing", "Write the code and test it");
    case "finalizing":
      return t("workflow.stage.finalizing", "Finish up");
    default:
      return null;
  }
}

/** Whether the user's stop ended this step, rather than a failure of its own. */
export function wasStopped(item: Item): boolean {
  return item.status === "failed" && item.payload.interrupted === true;
}

/** An item's status, in words. */
export function itemStatusText(status: Item["status"], t: TFunction): string {
  switch (status) {
    case "pending":
      return t("turn.itemStatus.pending", "pending");
    case "in_progress":
      return t("turn.itemStatus.inProgress", "in progress");
    case "completed":
      return t("turn.itemStatus.completed", "completed");
    case "failed":
      return t("turn.itemStatus.failed", "failed");
    case "declined":
      return t("turn.itemStatus.declined", "declined");
  }
}

/** What happened to an approval, in words. */
export function approvalOutcome(status: Approval["status"], t: TFunction): string {
  switch (status) {
    case "pending":
      return t("turn.approval.pending", "Waiting for approval");
    case "approved_once":
      return t("turn.approval.allowedOnce", "Allowed once");
    case "approved_session":
      return t("turn.approval.allowedSession", "Allowed for this Session");
    case "denied":
      return t("turn.approval.denied", "Denied");
    case "cancelled":
      return t("turn.approval.cancelled", "Cancelled");
    case "expired":
      return t("turn.approval.expired", "Expired");
  }
}

/** The kind of operation an approval guards, in words. */
export function approvalCategoryLabel(
  category: Approval["category"],
  t: TFunction,
): string {
  switch (category) {
    case "command":
      return t("approval.category.command", "Command");
    case "file_write":
      return t("approval.category.fileWrite", "File change");
    case "network":
      return t("approval.category.network", "Network access");
    case "external_tool":
      return t("approval.category.externalTool", "External tool");
    case "destructive":
      return t("approval.category.destructive", "Destructive operation");
  }
}

export function formatTimestamp(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.valueOf())) return value;
  return new Intl.DateTimeFormat(i18n.language, {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  }).format(date);
}
