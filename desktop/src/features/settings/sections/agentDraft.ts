/** The Agent model form: what the config's `agents` block says, and back. */

import type { JsonObject } from "../../../generated/app-server";

export interface AgentDraft {
  defaultConnection: string;
  defaultModel: string;
  defaultReasoningEffort: string;
  planningConnection: string;
  planningModel: string;
  implementationConnection: string;
  implementationModel: string;
  maxTokens: string;
}

const FIELDS: Record<keyof AgentDraft, readonly [string, string]> = {
  defaultConnection: ["defaults", "connection"],
  defaultModel: ["defaults", "model"],
  defaultReasoningEffort: ["defaults", "reasoningEffort"],
  planningConnection: ["planning", "connection"],
  planningModel: ["planning", "model"],
  implementationConnection: ["implementation", "connection"],
  implementationModel: ["implementation", "model"],
  maxTokens: ["defaults", "maxTokens"],
};

export function agentDraft(agents: JsonObject | undefined): AgentDraft {
  const defaults = record(agents?.defaults);
  const planning = record(agents?.planning);
  const implementation = record(agents?.implementation);
  return {
    defaultConnection: text(
      defaults.connection,
      text(defaults.provider) === "auto" ? "" : text(defaults.provider),
    ),
    defaultModel: text(defaults.model),
    defaultReasoningEffort: text(defaults.reasoningEffort),
    planningConnection: text(planning.connection),
    planningModel: text(planning.model),
    implementationConnection: text(implementation.connection),
    implementationModel: text(implementation.model),
    maxTokens: numberText(defaults.maxTokens, 8192),
  };
}

/** The settings patch for these edits only: every other field stays unset
 * in the file, so it keeps following the layer below. */
export function agentPatch(edits: Partial<AgentDraft>): JsonObject {
  const agents: Record<string, JsonObject> = {};
  for (const [name, value] of Object.entries(edits)) {
    const [section, key] = FIELDS[name as keyof AgentDraft];
    agents[section] = {
      ...agents[section],
      [key]: name === "maxTokens" ? Number(value) : value || null,
      // An older file may name the provider here instead.
      ...(name === "defaultConnection" ? { provider: "auto" } : {}),
    };
  }
  return { agents };
}

function record(value: unknown): Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {};
}

function text(value: unknown, fallback = ""): string {
  return typeof value === "string" ? value : fallback;
}

function numberText(value: unknown, fallback: number): string {
  return typeof value === "number" && Number.isFinite(value)
    ? String(value)
    : String(fallback);
}
