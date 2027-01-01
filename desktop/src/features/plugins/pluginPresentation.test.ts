import i18n from "i18next";
import { afterEach, beforeEach, expect, it } from "vitest";

import { __setLocaleForTests, initI18n } from "../../app/i18n";
import type { PluginInfo } from "../../generated/app-server";
import {
  pluginSeverityLabel,
  pluginStatusLabel,
  unusedPartLabel,
} from "./pluginPresentation";

type Component = PluginInfo["components"][number];
const STATUSES = Object.keys({ active: 1, disabled: 1, invalid: 1 } satisfies Record<PluginInfo["status"], 1>) as PluginInfo["status"][];
const KINDS = Object.keys({ skills: 1, mcp: 1, commands: 1, agents: 1, hooks: 1, lsp: 1, apps: 1 } satisfies Record<Component["kind"], 1>) as Component["kind"][];
type Severity = PluginInfo["diagnostics"][number]["severity"];
const SEVERITIES = Object.keys({ warning: 1, error: 1 } satisfies Record<Severity, 1>) as Severity[];

beforeEach(() => {
  initI18n();
  __setLocaleForTests("zh-CN");
});
afterEach(() => {
  __setLocaleForTests("en");
});

it("says every plugin state and part in Chinese", () => {
  const t = i18n.t.bind(i18n);
  const labels = [
    ...STATUSES.map((status) => pluginStatusLabel(status, t)),
    ...KINDS.map((kind) => unusedPartLabel({ kind, itemCount: 2 } as Component, t)),
    ...SEVERITIES.map((severity) => pluginSeverityLabel(severity, t)),
  ];
  expect(labels.filter((label) => (label.match(/[A-Za-z]{2,}/g) ?? []).some((w) => !["MCP", "ChatGPT"].includes(w)))).toEqual([]);
});
