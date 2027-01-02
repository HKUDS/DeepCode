import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import type {
  MethodParams,
  MethodResults,
  PluginCatalogResult,
  PluginInfo,
  PluginMarketResult,
  PluginPreviewResult,
} from "../../generated/app-server";
import type {
  AnyRpcNotification,
  ClientRuntime,
  RpcMethod,
} from "../../rpc/contracts";
import { PluginsPage } from "./PluginsPage";

const plugin: PluginInfo = {
  id: "plg_0123456789abcdef01234567",
  name: "review-tools",
  version: "1.0.0",
  description: "Review code changes",
  status: "active",
  enabled: true,
  source: "linked-directory",
  path: "/plugins/review-tools",
  schema: "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json",
  manifestPath: "/plugins/review-tools/plugin.json",
  manifestRevision: `sha256:${"a".repeat(64)}`,
  components: [
    {
      kind: "skills",
      status: "ready",
      resource: "skills",
      itemCount: 1,
      diagnostics: [],
    },
  ],
  diagnostics: [],
  error: null,
  displayName: "Review tools",
  homepage: null,
  prompts: [],
  skills: [
    { name: "review", description: "Reviews a change" },
    { name: "docs:ask", description: "Asks the docs" },
  ],
  servers: [],
  origin: null,
};

// What the catalog offers: a Skill, a command to run, and hooks.
const offered: PluginInfo = {
  ...plugin,
  id: "plg_preview",
  name: "docs",
  displayName: "Docs",
  description: "Looks things up",
  source: "downloaded",
  prompts: ["Find the newest release notes"],
  components: [
    ...plugin.components,
    { kind: "hooks", status: "unsupported", resource: null, itemCount: 2, diagnostics: [] },
  ],
  servers: [
    {
      id: "docs--lookup",
      name: "lookup",
      transport: "stdio",
      target: "npx -y docs-mcp@1.2.3",
      neededKeys: ["DOCS_KEY"],
    },
  ],
  origin: {
    url: "https://github.com/example/docs",
    path: "",
    commit: "c".repeat(40),
    catalogId: "claude",
  },
};

class PluginRuntime {
  catalog: PluginCatalogResult = {
    plugins: [],
    diagnostics: [],
    revision: `sha256:${"0".repeat(64)}`,
  };
  market: PluginMarketResult = {
    catalogs: [
      {
        id: "claude",
        name: "Claude Code",
        url: "https://github.com/example/catalog",
        fetchedAt: 1,
        removable: false,
        error: null,
      },
    ],
    entries: ["docs", "mail"].map((name) => ({
      catalogId: "claude",
      name,
      displayName: name === "docs" ? "Docs" : "Mail",
      description: `About ${name}`,
      category: "productivity",
      homepage: null,
      pluginId: null,
    })),
  };
  found: PluginPreviewResult = {
    preview: { id: "preview-1", change: "new", plugin: offered },
    catalogId: null,
  };
  requests: Array<{ method: string; params: unknown }> = [];
  readonly listeners = new Set<(notification: AnyRpcNotification) => void>();

  async request<M extends RpcMethod>(
    method: M,
    params: MethodParams[M],
  ): Promise<MethodResults[M]> {
    this.requests.push({ method, params });
    if (method === "plugins/add") this.catalog = { ...this.catalog, plugins: [plugin] };
    if (method === "plugins/catalog") return this.market as MethodResults[M];
    if (method === "plugins/preview") return this.found as MethodResults[M];
    if (method === "plugins/install") {
      this.catalog = { ...this.catalog, plugins: [{ ...offered, id: "plg_docs" }] };
    }
    if (method === "mcp/list") {
      const servers = this.catalog.plugins.flatMap((one) =>
        one.enabled
          ? one.servers.map(({ id, name }) => ({
              id,
              name: `${one.name}/${name}`,
              pluginId: one.id,
              source: "plugin",
              args: [],
              missingEnvKeys: [],
              savedKeyNames: [],
            }))
          : [],
      );
      return { servers, userConfigPath: "", projectConfigPath: null } as unknown as MethodResults[M];
    }
    if (method === "mcp/presets") return { presets: [] } as unknown as MethodResults[M];
    if (method === "mcp/probe") return { ok: true, toolCount: 4 } as MethodResults[M];
    if (method === "plugins/set-enabled") {
      const request = params as MethodParams["plugins/set-enabled"];
      this.catalog = {
        ...this.catalog,
        plugins: this.catalog.plugins.map((current) =>
          current.id === request.pluginId
            ? {
                ...current,
                enabled: request.enabled,
                status: request.enabled ? "active" : "disabled",
              }
            : current,
        ),
      };
    }
    if (method === "plugins/remove") {
      const removed = this.catalog.plugins[0] ?? plugin;
      this.catalog = { ...this.catalog, plugins: [] };
      return { removed: true, plugin: removed } as MethodResults[M];
    }
    return this.catalog as MethodResults[M];
  }

  countOf(method: string) {
    return this.requests.filter((request) => request.method === method).length;
  }

  async pickDirectory() {
    return "/plugins/review-tools";
  }

  async onNotification(listener: (notification: AnyRpcNotification) => void) {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }

  emitChanged() {
    for (const listener of this.listeners)
      listener({ jsonrpc: "2.0", method: "plugins.changed", params: {} });
  }
}

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

function show(runtime: PluginRuntime, onTry = vi.fn()) {
  render(
    <PluginsPage
      runtime={runtime as unknown as ClientRuntime}
      project={null}
      onTry={onTry}
    />,
  );
  return onTry;
}

test("adds, disables, and removes a plugin folder", async () => {
  const runtime = new PluginRuntime();
  vi.spyOn(window, "confirm").mockReturnValue(true);
  show(runtime);

  await screen.findByRole("button", { name: /Docs/ });
  fireEvent.click(screen.getByRole("button", { name: "Add a folder" }));
  await screen.findByRole("heading", { name: "Review tools" });

  fireEvent.click(screen.getByRole("switch"));
  await waitFor(() =>
    expect(screen.getByRole("switch")).toHaveProperty("checked", false),
  );
  fireEvent.click(screen.getByRole("button", { name: "Review tools" }));
  // A folder of the person's own is not something to update from here.
  expect(screen.queryByRole("button", { name: "Check for updates" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Remove" }));
  await waitFor(() =>
    expect(screen.queryByRole("heading", { name: "Review tools" })).toBeNull(),
  );
  expect(runtime.countOf("plugins/remove")).toBe(1);
});

test("shows what a plugin adds and runs before installing it", async () => {
  const runtime = new PluginRuntime();
  const onTry = show(runtime);

  fireEvent.change(await screen.findByRole("searchbox"), { target: { value: "docs" } });
  expect(screen.queryByRole("button", { name: /Mail/ })).toBeNull();
  fireEvent.click(await screen.findByRole("button", { name: /Docs/ }));

  await screen.findByText("npx -y docs-mcp@1.2.3");
  expect(screen.getByText(/Runs this command on your computer/)).toBeTruthy();
  expect(screen.getByRole("heading", { name: "review" })).toBeTruthy();
  expect(screen.getByText("Not used by DeepCode")).toBeTruthy();
  expect(runtime.countOf("plugins/install")).toBe(0);

  fireEvent.click(screen.getByRole("button", { name: "Install" }));
  fireEvent.click(
    await screen.findByRole("button", { name: "Find the newest release notes" }),
  );
  expect(onTry).toHaveBeenCalledWith("Find the newest release notes");
  fireEvent.click(screen.getAllByRole("button", { name: /in a chat/ })[1]);
  expect(onTry).toHaveBeenCalledWith("/docs:ask ");
  expect(runtime.requests).toContainEqual({
    method: "plugins/install",
    params: { previewId: "preview-1" },
  });

  runtime.found = { preview: null, catalogId: null };
  fireEvent.click(screen.getByRole("button", { name: "Check for updates" }));
  await screen.findByText("This is the newest version.");
});

test("looks inside a pasted address, and refuses what it cannot use", async () => {
  const runtime = new PluginRuntime();
  runtime.found = {
    preview: {
      id: "preview-2",
      change: "new",
      plugin: { ...offered, skills: [], servers: [] },
    },
    catalogId: null,
  };
  show(runtime);

  fireEvent.change(await screen.findByRole("searchbox"), {
    target: { value: "example/docs" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Look inside" }));
  await screen.findByText(/DeepCode cannot use anything in this plugin/);
  expect(runtime.requests).toContainEqual({
    method: "plugins/preview",
    params: { source: "example/docs" },
  });
  expect(screen.queryByRole("button", { name: "Install" })).toBeNull();
});

test("reloads the registry after plugins.changed", async () => {
  const runtime = new PluginRuntime();
  show(runtime);
  await screen.findByRole("button", { name: /Docs/ });
  runtime.catalog = { ...runtime.catalog, plugins: [plugin] };

  runtime.emitChanged();

  await screen.findByRole("heading", { name: "Review tools" });
  await waitFor(() => expect(runtime.countOf("plugins/list")).toBe(2));
});

test("shows no test of a server whose plugin was turned off", async () => {
  const runtime = new PluginRuntime();
  runtime.catalog = { ...runtime.catalog, plugins: [offered] };
  show(runtime);
  fireEvent.click(await screen.findByRole("button", { name: "Docs" }));
  fireEvent.click(await screen.findByRole("button", { name: "Test connection" }));
  await screen.findByText(/ works: /);

  fireEvent.click(screen.getByRole("switch"));
  await waitFor(() => expect(runtime.countOf("plugins/set-enabled")).toBe(1));
  runtime.emitChanged();
  await waitFor(() =>
    expect(screen.queryByRole("button", { name: "Test connection" })).toBeNull(),
  );
  expect(screen.queryByText(/ works: /)).toBeNull();
  expect(screen.getByText("npx -y docs-mcp@1.2.3")).toBeTruthy();
});

test("leaves the error of one page behind when another is opened", async () => {
  const runtime = new PluginRuntime();
  runtime.catalog = { ...runtime.catalog, plugins: [plugin] };
  const answer = runtime.request.bind(runtime);
  vi.spyOn(runtime, "request").mockImplementation((method, params) =>
    method === "plugins/add"
      ? Promise.reject(new Error("This folder has no plugin.json"))
      : answer(method, params),
  );
  show(runtime);
  for (const name of ["Review tools", /About docs/]) {
    fireEvent.click(await screen.findByRole("button", { name: "Add a folder" }));
    await screen.findByRole("alert");
    fireEvent.click(screen.getByRole("button", { name }));
    await screen.findByRole("heading", { level: 1, name: /Review tools|Docs/ });
    expect(screen.queryByRole("alert")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Plugins" }));
  }
});
