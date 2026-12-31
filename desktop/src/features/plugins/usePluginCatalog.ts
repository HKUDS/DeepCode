import { useCallback, useEffect, useRef, useState } from "react";

import type {
  PluginCatalogResult,
  PluginInfo,
  PluginMarketResult,
} from "../../generated/app-server";
import type { ClientRuntime } from "../../rpc/contracts";

interface PluginCatalogState extends PluginCatalogResult {
  loading: boolean;
  error: string | null;
}

const emptyState: PluginCatalogState = {
  plugins: [],
  diagnostics: [],
  revision: "",
  loading: true,
  error: null,
};

function message(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

export function usePluginCatalog(runtime: ClientRuntime) {
  const [state, setState] = useState<PluginCatalogState>(emptyState);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const generation = useRef(0);

  const replace = useCallback((catalog: PluginCatalogResult) => {
    setState({ ...catalog, loading: false, error: null });
    setSelectedId((current) =>
      current && catalog.plugins.some((plugin) => plugin.id === current)
        ? current
        : null,
    );
  }, []);

  const load = useCallback(async () => {
    const requestGeneration = ++generation.current;
    setState((current) => ({ ...current, loading: true, error: null }));
    try {
      const result = await runtime.request("plugins/list", {});
      if (generation.current === requestGeneration) replace(result);
    } catch (error: unknown) {
      if (generation.current !== requestGeneration) return;
      setState((current) => ({
        ...current,
        loading: false,
        error: message(error),
      }));
    }
  }, [replace, runtime]);

  useEffect(() => {
    void load();
    let active = true;
    let unsubscribe: (() => void) | null = null;
    void runtime
      .onNotification((notification) => {
        if (notification.method === "plugins.changed") void load();
      })
      .then((stop) => {
        if (active) unsubscribe = stop;
        else stop();
      })
      .catch(() => undefined);
    return () => {
      active = false;
      generation.current += 1;
      unsubscribe?.();
    };
  }, [load, runtime]);

  const mutate = useCallback(
    async (operation: () => Promise<PluginCatalogResult>) => {
      const requestGeneration = ++generation.current;
      setState((current) => ({ ...current, loading: true, error: null }));
      try {
        const result = await operation();
        if (generation.current === requestGeneration) replace(result);
        return result;
      } catch (error: unknown) {
        if (generation.current !== requestGeneration) return null;
        setState((current) => ({
          ...current,
          loading: false,
          error: message(error),
        }));
        return null;
      }
    },
    [replace],
  );

  const add = useCallback(
    (path: string) =>
      mutate(() => runtime.request("plugins/add", { path })),
    [mutate, runtime],
  );
  /** Installs what a preview showed; the new list, or null if it failed. */
  const install = useCallback(
    (previewId: string) =>
      mutate(() => runtime.request("plugins/install", { previewId })),
    [mutate, runtime],
  );
  const setEnabled = useCallback(
    (pluginId: string, enabled: boolean) =>
      mutate(() =>
        runtime.request("plugins/set-enabled", { pluginId, enabled }),
      ),
    [mutate, runtime],
  );
  const remove = useCallback(
    async (pluginId: string) => {
      const requestGeneration = ++generation.current;
      setState((current) => ({ ...current, loading: true, error: null }));
      try {
        await runtime.request("plugins/remove", { pluginId });
        if (generation.current !== requestGeneration) return;
        const result = await runtime.request("plugins/list", {});
        if (generation.current === requestGeneration) replace(result);
      } catch (error: unknown) {
        if (generation.current !== requestGeneration) return;
        setState((current) => ({
          ...current,
          loading: false,
          error: message(error),
        }));
      }
    },
    [replace, runtime],
  );

  /** Opens a plugin's page, or the list with null: what failed on the page
   * before stays there. */
  const select = useCallback((pluginId: string | null) => {
    setSelectedId(pluginId);
    setState((current) => ({ ...current, error: null }));
  }, []);

  const selected: PluginInfo | null =
    state.plugins.find((plugin) => plugin.id === selectedId) ?? null;
  return {
    ...state,
    selected,
    select,
    refresh: load,
    add,
    install,
    setEnabled,
    remove,
  };
}

/**
 * What the catalogs offer. `installed` changes when a plugin comes or goes, so
 * the list says again which are installed; null while that is not known yet.
 */
export function usePluginMarket(runtime: ClientRuntime, installed: string | null) {
  const [state, setState] = useState<
    PluginMarketResult & { loading: boolean; error: string | null }
  >({ catalogs: [], entries: [], loading: true, error: null });
  const generation = useRef(0);

  const run = useCallback(async (operation: () => Promise<PluginMarketResult>) => {
    const requestGeneration = ++generation.current;
    setState((current) => ({ ...current, loading: true, error: null }));
    try {
      const market = await operation();
      if (generation.current !== requestGeneration) return;
      setState({ ...market, loading: false, error: null });
    } catch (error: unknown) {
      if (generation.current !== requestGeneration) return;
      setState((current) => ({ ...current, loading: false, error: message(error) }));
    }
  }, []);

  const load = useCallback(
    (refresh = false) => run(() => runtime.request("plugins/catalog", { refresh })),
    [run, runtime],
  );
  const removeCatalog = useCallback(
    (catalogId: string) =>
      run(() => runtime.request("plugins/catalog/remove", { catalogId })),
    [run, runtime],
  );

  useEffect(() => {
    if (installed !== null) void load();
    return () => {
      generation.current += 1;
    };
  }, [installed, load]);

  return { ...state, load, removeCatalog };
}
