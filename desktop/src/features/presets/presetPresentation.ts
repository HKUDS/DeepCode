import type { TFunction } from "i18next";

import { configScopeLabel } from "../../app/configScope";
import type { AgentPresetEntry } from "../../generated/app-server";

/** Where an agent preset is defined, in words. */
export function presetTrustLabel(trust: AgentPresetEntry["trust"], t: TFunction): string {
  return trust === "system" ? t("presets.trust.system", "Built in") : configScopeLabel(trust, t);
}

/** A built-in agent speaks the interface language; anyone else's its own. */
export function presetText(
  entry: AgentPresetEntry,
  field: "name" | "description",
  t: TFunction,
): string {
  return entry.trust === "system"
    ? t(`presets.builtin.${entry.id}.${field}`, entry[field])
    : entry[field];
}
