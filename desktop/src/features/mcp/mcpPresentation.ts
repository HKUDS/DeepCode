import type { TFunction } from "i18next";

import { configScopeLabel } from "../../app/configScope";
import type { McpServerInfo } from "../../generated/app-server";

/** Where a server is configured, in words. */
export function mcpSourceLabel(source: McpServerInfo["source"], t: TFunction): string {
  return source === "plugin" ? t("mcp.source.plugin", "Plugin") : configScopeLabel(source, t);
}

/**
 * How DeepCode talks to a server, in words. An invalid configuration can
 * name a transport that does not exist; it is shown as written.
 */
export function mcpTransportLabel(transport: string, t: TFunction): string {
  switch (transport) {
    case "stdio":
      return t("mcp.transport.stdio", "Local command");
    case "sse":
      return t("mcp.transport.sse", "HTTP (SSE)");
    case "streamableHttp":
      return t("mcp.transport.http", "HTTP");
    default:
      return transport;
  }
}

/** An address as it can be shown: a key in it is named, not spelled out. */
export function withoutKeys(url: string | null): string | null {
  return url?.replace(/([?&][^=&#]*=)[^&#]*/g, "$1••••••").replace(/\/\/[^/?#@]*@/, "//••••••@") ?? null;
}

/**
 * Text of a project with the characters that hide, reorder or look like nothing
 * spelled out: the same as `_INVISIBLE` in core/mcp/tool_baseline.py.
 */
function visible(text: string): string {
  return text.replace(/(?! )[\p{C}\p{Z}\p{Default_Ignorable_Code_Point}\u2800\ufffc\u{1d159}]|\u{16fe4}/gu, (c) => `\\u{${c.codePointAt(0)!.toString(16)}}`);
}

/** What a project's server would run, and what it is given: names, not values. */
function mcpTarget(server: McpServerInfo, t: TFunction): string {
  const given = [
    ...server.forwardedEnvKeys,
    ...server.requiredEnvKeys,
    ...Object.values(server.envHttpHeaders),
    ...Object.values(server.envUrlParams),
  ];
  return visible([
    [server.command, ...server.args].filter(Boolean).join(" ") || withoutKeys(server.url) || "-",
    ...[
      [t("mcp.form.cwd", "Working directory"), server.cwd],
      [t("mcp.configuration.ownVariables", "Variables it sets"), server.envKeys.join(", ")],
      [t("mcp.configuration.yourVariables", "Variables of yours it is given"), given.join(", ")],
    ].flatMap(([label, value]) => (value ? [`${label}: ${value}`] : [])),
  ].join(" · "));
}

/**
 * What a server's configuration means for the user. The states with a fixed
 * meaning are said here; an invalid one keeps the service's explanation,
 * which names the specific problem.
 */
export function mcpConfigurationText(server: McpServerInfo, t: TFunction, trusted = false): string {
  switch (server.configurationState) {
    case "configured":
      return t("mcp.configuration.configuredHelp", "Ready to use; the connection is checked when a task needs it.");
    case "disabled":
      return t("mcp.configuration.disabledHelp", "Turned off. Enable it to use its tools.");
    case "blocked":
      // Only a project's servers are blocked: all of them before the project
      // is trusted, and later the ones that are not as the user allowed them.
      return trusted ? t(
        "mcp.configuration.changedHelp",
        "New, or changed since you allowed it, so it is off. Turning it on lets it use: {{target}}",
        { target: mcpTarget(server, t) },
      ) : t("mcp.configuration.blockedHelp", "This project's MCP servers are off until you trust the project.");
    case "missing_credentials":
      // The variables are listed under "Missing environment".
      return t("mcp.configuration.missingHelp", "Set the missing environment variables first.");
    default:
      return server.configurationMessage;
  }
}

/** A server's sign-in state, in words. */
export function mcpAuthLabel(state: McpServerInfo["authState"], t: TFunction): string {
  switch (state) {
    case "not_required":
      return t("mcp.auth.notRequired", "Not required");
    case "login_required":
      return t("mcp.auth.loginRequired", "Sign-in required");
    case "authorizing":
      return t("mcp.auth.authorizing", "Signing in…");
    case "authenticated":
      return t("mcp.auth.authenticated", "Signed in");
  }
}

/**
 * When a server's tool calls ask for approval, in words. The mode only adds
 * checks over the Session's access (core/harness/permissions.py): "auto" and
 * "approve" add none.
 */
export function mcpApprovalLabel(
  mode: McpServerInfo["approvalMode"],
  t: TFunction,
): string {
  switch (mode) {
    case "auto":
    case "approve":
      return t("mcp.approval.session", "Follows the Session's access");
    case "prompt":
      return t("mcp.approval.prompt", "Ask before every call");
    case "writes":
      return t("mcp.approval.writes", "Ask before calls that change things");
  }
}

/**
 * The state shown on a server's badge: its runtime state, or disabled. One
 * that is off can still be connecting, while it is tested.
 */
export function mcpStatus(server: McpServerInfo): string {
  return server.enabled || server.runtimeState === "connecting"
    ? server.runtimeState
    : "disabled";
}

/**
 * A server's badge, in words. The service passes runtime states through
 * unchecked (McpService.publish_runtime_status), so an unknown one is shown
 * as it comes rather than as nothing.
 */
export function mcpStatusLabel(server: McpServerInfo, t: TFunction): string {
  switch (mcpStatus(server)) {
    case "disabled":
      return t("mcp.status.disabled", "Disabled");
    case "stopped":
      return t("mcp.status.stopped", "Not connected");
    case "connecting":
      return t("mcp.status.connecting", "Connecting");
    case "deferred":
      return t("mcp.status.deferred", "On demand");
    case "tested":
      return t("mcp.status.tested", "Test passed");
    case "connected":
      return t("mcp.status.connected", "Connected");
    case "failed":
      return t("mcp.status.failed", "Failed");
    default:
      return server.runtimeState;
  }
}

/**
 * The last connection check, in words. A failure keeps the service's error,
 * which says what went wrong; the other states have fixed meanings.
 */
export function mcpRuntimeText(server: McpServerInfo, t: TFunction): string {
  switch (server.runtimeState) {
    case "stopped":
      return t("mcp.runtime.stopped", "Not connected");
    case "connecting":
      return t("mcp.runtime.connecting", "Connecting…");
    case "deferred":
      return t("mcp.runtime.deferred", "Starts when a task first needs it");
    case "tested":
      return t("mcp.runtime.tested", "Connection test passed");
    case "connected":
      return t("mcp.runtime.connected", "Connected");
    case "failed":
      return server.runtimeMessage;
    default:
      // A state the protocol does not know: the service's words for it.
      return server.runtimeMessage;
  }
}

/** What changed about a tool or the server's instructions, in words. */
export function mcpToolChangeLabel(
  change: McpServerInfo["toolChanges"][number],
  t: TFunction,
): string {
  if (change.tool === null) {
    return t("mcp.toolChanges.instructions", "instructions changed");
  }
  if (change.changes.includes("added")) {
    return t("mcp.toolChanges.added", "new tool");
  }
  const parts = change.changes.flatMap((kind) => {
    switch (kind) {
      case "description":
        return [t("mcp.toolChanges.description", "description")];
      case "schema":
        return [t("mcp.toolChanges.schema", "input schema")];
      case "hints":
        return [t("mcp.toolChanges.hints", "hints")];
      default:
        return [];
    }
  });
  return t("mcp.toolChanges.changed", "{{parts}} changed", {
    parts: parts.join(t("mcp.toolChanges.and", " and ")),
  });
}

/** How much a server offers, in words. */
export function capabilitySummary(
  t: TFunction,
  toolCount: number,
  resourceCount: number,
  promptCount: number,
): string {
  return t(
    "mcp.capabilitySummary",
    "{{tools}} tools · {{resources}} resources · {{prompts}} prompts",
    { tools: toolCount, resources: resourceCount, prompts: promptCount },
  );
}
