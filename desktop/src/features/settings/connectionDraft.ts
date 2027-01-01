import type {
  ConnectionInfo,
  ConnectionTemplate,
  ManualModelEntry,
  ProviderCompat,
  ProviderProtocol,
  ProviderUpsertParams,
} from "../../generated/app-server";

export interface Draft {
  id: string;
  /** Opened from a saved connection, rather than typed for a new one. */
  existing: boolean;
  label: string;
  template: string;
  adapter: "openai_compat" | "anthropic";
  protocol: ProviderProtocol;
  auth: "api_key" | "none" | "oauth";
  compat: ProviderCompat;
  apiBase: string;
  /** Environment-variable reference — the advanced alternative to a
   * stored key (the write-only input is the primary path, dsh style). */
  apiKeyEnv: string;
  apiKey: string;
  clearApiKey: boolean;
  modelCatalog: "auto" | "openrouter" | "openai" | "anthropic" | "manual";
  manualModels: ManualModelEntry[];
  enabled: boolean;
  /** The launch-environment variable that provides this key right now. It
   * outranks a pasted key, so the form must say so instead of letting a
   * paste silently lose. */
  shadowingEnvName: string;
}

export const emptyDraft: Draft = {
  id: "",
  existing: false,
  label: "",
  template: "",
  adapter: "openai_compat",
  protocol: "auto",
  auth: "api_key",
  compat: {},
  apiBase: "",
  apiKeyEnv: "",
  apiKey: "",
  clearApiKey: false,
  modelCatalog: "auto",
  manualModels: [],
  enabled: true,
  shadowingEnvName: "",
};

/** A saved connection as the editor shows it. */
export function savedDraft(
  connection: ConnectionInfo,
  templates: ConnectionTemplate[],
): Draft {
  const draft: Draft = {
    id: connection.id,
    existing: true,
    label: connection.label,
    template: connection.providerName,
    adapter: connection.adapter,
    protocol: connection.protocol ?? "auto",
    auth: connection.auth ?? "api_key",
    compat: connection.compat ?? {},
    apiBase: connection.apiBase ?? "",
    apiKeyEnv: connection.apiKeyEnv ?? "",
    apiKey: "",
    clearApiKey: false,
    modelCatalog: connection.modelCatalog,
    manualModels: (connection.manualModelEntries ?? []).map((entry) => ({
      ...entry,
    })),
    enabled: connection.enabled,
    shadowingEnvName: "",
  };
  if (connection.credentialSource === "environment") {
    draft.shadowingEnvName = environmentVariable(draft, templates);
  }
  return draft;
}

/** The variable this draft reads its key from. A provider's own connection
 * falls back to the provider's variable, so clearing the field keeps it. */
export function environmentVariable(
  draft: Draft,
  templates: ConnectionTemplate[],
): string {
  const own = templates.find(
    (template) => template.name === draft.template && draft.id === draft.template,
  );
  return draft.apiKeyEnv.trim() || own?.apiKeyEnv || "";
}

export function sameDraft(left: Draft, right: Draft): boolean {
  return JSON.stringify(left) === JSON.stringify(right);
}

export function connectionMutation(
  draft: Draft,
): ProviderUpsertParams["connection"] {
  const connection: ProviderUpsertParams["connection"] = {
    id: draft.id.trim().toLowerCase(),
    label: draft.label.trim() || draft.id.trim(),
    template: draft.template,
    adapter: draft.adapter,
    protocol: draft.protocol,
    auth: draft.auth,
    compat: draft.compat,
    apiBase: draft.apiBase.trim() || null,
    apiKeyEnv: draft.apiKeyEnv.trim() || null,
    modelCatalog: draft.modelCatalog,
    manualModels: draft.manualModels
      .map((entry) => ({ ...entry, id: entry.id.trim() }))
      .filter((entry) => entry.id)
      .map((entry) => (hasDeclarations(entry) ? entry : entry.id)),
    enabled: draft.enabled,
  };
  if (draft.apiKey.trim()) {
    connection.apiKey = draft.apiKey.trim();
  }
  if (draft.clearApiKey) connection.clearApiKey = true;

  return connection;
}

export function hasDeclarations(entry: ManualModelEntry): boolean {
  return (
    entry.label != null ||
    entry.contextWindow != null ||
    entry.maxOutputTokens != null ||
    entry.reasoningEfforts != null ||
    entry.inputModalities != null ||
    entry.toolCalling != null ||
    Object.keys(entry.compat ?? {}).length > 0
  );
}
