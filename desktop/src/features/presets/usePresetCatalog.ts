import { useCallback, useEffect, useState } from "react";

import type { AgentPresetEntry } from "../../generated/app-server";
import type { ClientRuntime } from "../../rpc/contracts";

export interface PresetCatalogState {
  entries: AgentPresetEntry[];
  busy: boolean;
  error: string | null;
}

function errorMessage(error: unknown): string {
  if (error instanceof Error) return error.message;
  return String(error);
}

/** Roster for the agent-preset picker, and the way to choose from it.
 *
 * The roster is workspace-scoped (project roots override user and shipped
 * ones), so it reloads per project; what is chosen comes with the Session
 * itself (`agentPreset`), whichever window chose it. Selection errors — most
 * notably the server's "locked once the conversation has started" refusal —
 * surface on `error` for the control's tooltip rather than a dialog.
 *
 * Loaded state is keyed by its owner (projectId / threadId) and derived at
 * render time, so switching owners never needs a synchronous reset inside
 * an effect and a late-landing response for a previous owner is ignored.
 */
export function usePresetCatalog(
  runtime: ClientRuntime,
  projectId: string | null,
  threadId: string | null,
): PresetCatalogState & { select(presetId: string | null): Promise<void> } {
  const [roster, setRoster] = useState<{
    projectId: string;
    entries: AgentPresetEntry[];
  } | null>(null);
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<{
    threadId: string;
    message: string;
  } | null>(null);

  useEffect(() => {
    if (!projectId) return;
    let stale = false;
    runtime
      .request("preset/list", { projectId })
      .then((result) => {
        if (!stale) setRoster({ projectId, entries: result.presets });
      })
      .catch(() => {
        // A deployment without presets simply renders no picker.
        if (!stale) setRoster({ projectId, entries: [] });
      });
    return () => {
      stale = true;
    };
  }, [projectId, runtime]);

  const select = useCallback(
    async (presetId: string | null) => {
      if (!threadId) return;
      setBusy(true);
      setFailure(null);
      try {
        await runtime.request("preset/select", {
          threadId,
          agentPreset: presetId,
        });
      } catch (cause) {
        setFailure({ threadId, message: errorMessage(cause) });
      } finally {
        setBusy(false);
      }
    },
    [runtime, threadId],
  );

  return {
    entries: roster?.projectId === projectId ? roster.entries : [],
    busy,
    error: failure?.threadId === threadId ? failure.message : null,
    select,
  };
}
