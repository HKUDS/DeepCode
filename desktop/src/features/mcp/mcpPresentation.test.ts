import i18n from "i18next";
import { afterEach, beforeEach, expect, it } from "vitest";

import { __setLocaleForTests, initI18n } from "../../app/i18n";
import type { McpServerInfo } from "../../generated/app-server";
import {
  mcpApprovalLabel,
  mcpAuthLabel,
  mcpConfigurationText,
  mcpRuntimeText,
  mcpSourceLabel,
  mcpStatus,
  mcpStatusLabel,
  mcpTransportLabel,
  withoutKeys,
} from "./mcpPresentation";

type Server = McpServerInfo;
// Every value of each type: a new one without a label fails the typecheck.
const SOURCES = Object.keys({ user: 1, project: 1, plugin: 1 } satisfies Record<Server["source"], 1>) as Server["source"][];
const TRANSPORTS = Object.keys({ stdio: 1, sse: 1, streamableHttp: 1 } satisfies Record<Server["transport"], 1>) as Server["transport"][];
const CONFIGURATIONS = Object.keys({
  configured: 1, invalid: 1, disabled: 1, blocked: 1, missing_credentials: 1,
} satisfies Record<Server["configurationState"], 1>) as Server["configurationState"][];
const AUTH = Object.keys({
  not_required: 1, login_required: 1, authorizing: 1, authenticated: 1,
} satisfies Record<Server["authState"], 1>) as Server["authState"][];
const APPROVALS = Object.keys({ auto: 1, prompt: 1, writes: 1, approve: 1 } satisfies Record<Server["approvalMode"], 1>) as Server["approvalMode"][];
const RUNTIME = Object.keys({
  stopped: 1, connecting: 1, deferred: 1, tested: 1, connected: 1, failed: 1,
} satisfies Record<Server["runtimeState"], 1>) as Server["runtimeState"][];

function server(overrides: Partial<Server>): Server {
  return {
    enabled: true,
    configurationState: "configured",
    configurationMessage: "Configured command is not on PATH",
    runtimeState: "stopped",
    runtimeMessage: "spawn npx ENOENT",
    missingEnvKeys: [],
    ...overrides,
  } as Server;
}

// Names and protocols stay as they are.
const KEPT = new Set(["HTTP", "SSE", "API", "MCP", "DeepCode"]);
const english = (text: string) => (text.match(/[A-Za-z]{2,}/g) ?? []).filter((w) => !KEPT.has(w));

beforeEach(() => {
  initI18n();
  __setLocaleForTests("zh-CN");
});
afterEach(() => {
  __setLocaleForTests("en");
});

it("says every MCP state in Chinese, not as its raw value", () => {
  const t = i18n.t.bind(i18n);
  const labels = [
    ...SOURCES.map((value) => mcpSourceLabel(value, t)),
    ...TRANSPORTS.map((value) => mcpTransportLabel(value, t)),
    ...AUTH.map((value) => mcpAuthLabel(value, t)),
    ...APPROVALS.map((value) => mcpApprovalLabel(value, t)),
    ...RUNTIME.map((value) => mcpStatusLabel(server({ runtimeState: value }), t)),
    ...RUNTIME.filter((value) => value !== "failed").map((value) =>
      mcpRuntimeText(server({ runtimeState: value }), t),
    ),
    ...CONFIGURATIONS.filter((value) => value !== "invalid").map((value) =>
      mcpConfigurationText(server({ configurationState: value }), t),
    ),
  ];
  expect(labels.filter((label) => english(label).length)).toEqual([]);
});

it("shows what a project's changed server would run before it is turned on", () => {
  const changed = server({
    configurationState: "blocked", command: "npx", args: ["some-tool\u202e", "\u3000\u2800x y"], cwd: "sub", envKeys: ["PATH"],
    forwardedEnvKeys: ["MY_KEY"], requiredEnvKeys: [], envHttpHeaders: {}, envUrlParams: {},
  });
  const text = mcpConfigurationText(changed, i18n.t.bind(i18n), true);
  for (const part of ["npx some-tool\\u{202e}", "\\u{3000}\\u{2800}x y", "sub", "PATH", "MY_KEY"]) expect(text).toContain(part);
});

it("keeps the service's words where they name the problem", () => {
  const t = i18n.t.bind(i18n);
  expect(mcpRuntimeText(server({ runtimeState: "failed" }), t)).toBe("spawn npx ENOENT");
  expect(mcpConfigurationText(server({ configurationState: "invalid" }), t)).toBe(
    "Configured command is not on PATH",
  );
  // An invalid configuration can name a transport that does not exist.
  expect(mcpTransportLabel("http", t)).toBe("http");
});

it("shows a runtime state the protocol does not know instead of nothing", () => {
  const t = i18n.t.bind(i18n);
  const unknown = server({ runtimeState: "warming" as Server["runtimeState"], runtimeMessage: "Warming" });
  expect(mcpStatusLabel(unknown, t)).toBe("warming");
  expect(mcpRuntimeText(unknown, t)).toBe("Warming");
});

it("says that auto and approve add no checks over the Session's access", () => {
  const t = i18n.t.bind(i18n);
  expect(mcpApprovalLabel("approve", t)).toBe(mcpApprovalLabel("auto", t));
});

it("names a key in an address without showing it", () => {
  expect(withoutKeys("https://u:pw@mcp.example/mcp?exaApiKey=SECRET&mode=fast")).toBe(
    "https://••••••@mcp.example/mcp?exaApiKey=••••••&mode=••••••",
  );
  expect(withoutKeys("https://mcp.example/mcp")).toBe("https://mcp.example/mcp");
});

it("shows a server that is off as connecting while it is tested", () => {
  const t = i18n.t.bind(i18n);
  const tested = server({ enabled: false, runtimeState: "connecting" });
  expect(mcpStatus(tested)).toBe("connecting");
  expect(mcpStatusLabel(tested, t)).toBe("连接中");
  expect(mcpStatus(server({ enabled: false, runtimeState: "tested" }))).toBe("disabled");
});
