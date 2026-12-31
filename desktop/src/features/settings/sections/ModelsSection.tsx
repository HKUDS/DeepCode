/**
 * Models — provider connections (the directory + editor) above, the default
 * agent model below. Both halves share one connection-catalog controller so
 * a provider edit is immediately visible to the model picker.
 */

import { ConnectionSettings } from "../ConnectionSettings";
import { useConnectionCatalog } from "../useConnectionCatalog";
import type { SettingsSectionProps } from "../settingsSections";
import { AgentModelCard } from "./AgentModelCard";
import { agentDraft } from "./agentDraft";

export function ModelsSection({
  runtime,
  project,
  settings,
  busy,
  scope,
  onRefresh,
  onUpdate,
  onUnsaved,
}: SettingsSectionProps) {
  // The next save must build on the file as the provider left it.
  const connections = useConnectionCatalog(
    runtime,
    project?.id ?? null,
    onRefresh,
  );
  const inUse = [settings?.agents, settings?.userAgents]
    .map(agentDraft)
    .flatMap((agents) => [
      agents.defaultConnection,
      agents.planningConnection,
      agents.implementationConnection,
    ]);
  return (
    <>
      <ConnectionSettings
        controller={connections}
        busy={busy}
        scope={scope}
        inUse={inUse}
      />
      <AgentModelCard
        settings={settings}
        busy={busy}
        scope={scope}
        connections={connections}
        onUpdate={onUpdate}
        onUnsaved={onUnsaved}
      />
    </>
  );
}
