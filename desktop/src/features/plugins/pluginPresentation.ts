import type { TFunction } from "i18next";

import type { PluginInfo } from "../../generated/app-server";

type Component = PluginInfo["components"][number];

/** A plugin's status, in words. */
export function pluginStatusLabel(status: PluginInfo["status"], t: TFunction): string {
  switch (status) {
    case "active":
      return t("plugins.status.active", "Active");
    case "disabled":
      return t("plugins.status.disabled", "Disabled");
    case "invalid":
      return t("plugins.status.invalid", "Invalid");
  }
}

/** A part of a plugin that DeepCode does not use, in words: what and how many. */
export function unusedPartLabel(component: Component, t: TFunction): string {
  const kind = componentKindLabel(component.kind, t);
  return component.itemCount === null
    ? kind
    : t("plugins.unused.part", "{{kind}} ({{total}})", {
        kind,
        total: component.itemCount,
      });
}

function componentKindLabel(kind: Component["kind"], t: TFunction): string {
  switch (kind) {
    case "skills":
      return t("plugins.component.skills", "Skills");
    case "mcp":
      return t("plugins.component.mcp", "MCP servers");
    case "commands":
      return t("plugins.component.commands", "Commands");
    case "agents":
      return t("plugins.component.agents", "Agents");
    case "hooks":
      return t("plugins.component.hooks", "Hooks");
    case "lsp":
      return t("plugins.component.lsp", "Language servers");
    case "apps":
      return t("plugins.component.apps", "ChatGPT apps");
  }
}

/** The kind of work a catalog files a plugin under; a new kind as it comes. */
export function pluginCategoryLabel(category: string, t: TFunction): string {
  return t(`plugins.category.${category}`, category[0].toUpperCase() + category.slice(1));
}

/** How serious a plugin's diagnostic is, in words. */
export function pluginSeverityLabel(
  severity: PluginInfo["diagnostics"][number]["severity"],
  t: TFunction,
): string {
  switch (severity) {
    case "warning":
      return t("plugins.severity.warning", "Warning");
    case "error":
      return t("plugins.severity.error", "Error");
  }
}
