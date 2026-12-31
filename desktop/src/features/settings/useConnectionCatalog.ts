import { useCallback, useEffect, useRef, useState } from "react";

import type {
  ConnectionInfo,
  ProviderDiscoverParams,
  ProviderDiscoverResult,
  ConnectionCatalogResult,
  ModelCatalogResult,
  ProviderTestResult,
  ProviderTestParams,
  ProviderLoginFlow,
  ProviderLogoutResult,
  ProviderUpsertParams,
} from "../../generated/app-server";
import type { ClientRuntime } from "../../rpc/contracts";

export interface ConnectionCatalogController {
  catalog: ConnectionCatalogResult | null;
  loading: boolean;
  error: string | null;
  /** Reads the list again and gives it back, or null when that failed. */
  reload(): Promise<ConnectionCatalogResult | null>;
  login(connectionId: string): Promise<ProviderLoginFlow>;
  pollLogin(flowId: string): Promise<ProviderLoginFlow>;
  cancelLogin(flowId: string): Promise<ProviderLoginFlow>;
  logout(connectionId: string): Promise<ProviderLogoutResult>;
  /** Throws when refused: the editor shows why, beside its Save button. */
  upsert(
    connection: ProviderUpsertParams["connection"],
    expectedRevision?: string,
  ): Promise<void>;
  remove(connectionId: string): Promise<void>;
  /** Without a connection, checks the one a Session would get by itself. */
  test(
    connectionId: string | null,
    model?: string,
    options?: Pick<ProviderTestParams, "mode" | "connection">,
  ): Promise<ProviderTestResult>;
  models(connectionId: string, refresh?: boolean): Promise<ModelCatalogResult>;
  /** Probe an endpoint AS SHOWN in an editor form; nothing is stored. */
  discover(
    params: Omit<ProviderDiscoverParams, "projectId">,
  ): Promise<ProviderDiscoverResult>;
}

export function useConnectionCatalog(
  runtime: ClientRuntime,
  projectId: string | null,
  /** Runs after a provider was saved or removed: that changed the settings. */
  onSaved?: () => Promise<void>,
): ConnectionCatalogController {
  const [state, setState] = useState<{
    projectId: string | null;
    catalog: ConnectionCatalogResult | null;
    loading: boolean;
    /** Why the list could not be read; the next good read clears it. */
    loadError: string | null;
    /** Why an action failed; a refresh in between must not hide it. */
    error: string | null;
  }>({
    projectId,
    catalog: null,
    loading: true,
    loadError: null,
    error: null,
  });
  // Counts reads and writes, so an answer that was overtaken is dropped.
  const latest = useRef(0);

  const reload = useCallback(async () => {
    const turn = ++latest.current;
    try {
      const catalog = await runtime.request("provider/list", {
        ...(projectId ? { projectId } : {}),
      });
      if (turn === latest.current) {
        setState((current) => ({
          projectId,
          catalog,
          loading: false,
          loadError: null,
          error: current.projectId === projectId ? current.error : null,
        }));
      }
      return catalog;
    } catch (cause) {
      if (turn === latest.current) {
        setState((current) => ({
          projectId,
          catalog: current.projectId === projectId ? current.catalog : null,
          loading: false,
          loadError: errorMessage(cause),
          error: null,
        }));
      }
      return null;
    }
  }, [projectId, runtime]);

  useEffect(() => {
    void reload();
    // Another window, the CLI or an editor may change the config file.
    let disposed = false;
    let unsubscribe: (() => void) | null = null;
    void runtime
      .onNotification((note) => {
        if (note.method === "settings.changed") void reload();
      })
      .then((dispose) => {
        if (disposed) dispose();
        else unsubscribe = dispose;
      });
    return () => {
      disposed = true;
      unsubscribe?.();
    };
  }, [reload, runtime]);

  const upsert = useCallback(
    async (
      connection: ProviderUpsertParams["connection"],
      expectedRevision?: string,
    ) => {
      const catalog = await runtime.request("provider/upsert", {
        connection,
        ...(expectedRevision ? { expectedRevision } : {}),
      });
      latest.current += 1;
      setState({
        projectId,
        catalog,
        loading: false,
        loadError: null,
        error: null,
      });
      await onSaved?.();
    },
    [onSaved, projectId, runtime],
  );

  const remove = useCallback(
    async (connectionId: string) => {
      try {
        const result = await runtime.request("provider/remove", {
          connectionId,
        });
        latest.current += 1;
        setState({
          projectId,
          catalog: result,
          loading: false,
          loadError: null,
          error: null,
        });
        await onSaved?.();
      } catch (cause) {
        setState((current) => ({ ...current, error: errorMessage(cause) }));
        throw cause;
      }
    },
    [onSaved, projectId, runtime],
  );

  const test = useCallback(
    async (
      connectionId: string | null,
      model?: string,
      options?: Pick<ProviderTestParams, "mode" | "connection">,
    ) => {
      try {
        const result = await runtime.request("provider/test", {
          ...(connectionId ? { connectionId } : {}),
          ...options,
          ...(projectId ? { projectId } : {}),
          ...(model ? { model } : {}),
        });
        setState((current) => ({ ...current, error: null }));
        return result;
      } catch (cause) {
        setState((current) => ({ ...current, error: errorMessage(cause) }));
        throw cause;
      }
    },
    [projectId, runtime],
  );

  const models = useCallback(
    (connectionId: string, refresh = false) =>
      runtime.request("model/list", {
        connectionId,
        ...(projectId ? { projectId } : {}),
        refresh,
      }),
    [projectId, runtime],
  );

  const discover = useCallback(
    (params: Omit<ProviderDiscoverParams, "projectId">) =>
      runtime.request("provider/discover", {
        ...params,
        ...(projectId ? { projectId } : {}),
      }),
    [projectId, runtime],
  );

  const login = useCallback(
    (connectionId: string) =>
      runtime.request("provider/login/start", {
        connectionId,
        openBrowser: true,
      }),
    [runtime],
  );
  const pollLogin = useCallback(
    (flowId: string) => runtime.request("provider/login/poll", { flowId }),
    [runtime],
  );
  const cancelLogin = useCallback(
    (flowId: string) => runtime.request("provider/login/cancel", { flowId }),
    [runtime],
  );
  const logout = useCallback(
    (connectionId: string) =>
      runtime.request("provider/logout", { connectionId }),
    [runtime],
  );
  const currentProject = state.projectId === projectId;
  return {
    login,
    pollLogin,
    cancelLogin,
    logout,
    catalog: currentProject ? state.catalog : null,
    loading: currentProject ? state.loading : true,
    error: currentProject ? (state.loadError ?? state.error) : null,
    reload,
    upsert,
    remove,
    test,
    models,
    discover,
  };
}

/**
 * The connection a Session gets: the chosen one, or null when it is gone.
 * With none chosen, the one named like the model, else the first set up.
 */
export function connectionForModel(
  connections: ConnectionInfo[],
  chosenId: string,
  model: string,
): ConnectionInfo | null {
  if (chosenId) {
    return connections.find((connection) => connection.id === chosenId) ?? null;
  }
  const usable = connections.filter(
    (connection) => connection.enabled && connection.configured,
  );
  const prefix = model.split("/", 1)[0].toLocaleLowerCase();
  return (
    usable.find(
      (connection) =>
        connection.id === prefix || connection.providerName === prefix,
    ) ??
    usable[0] ??
    null
  );
}

function errorMessage(cause: unknown): string {
  return cause instanceof Error ? cause.message : String(cause);
}
