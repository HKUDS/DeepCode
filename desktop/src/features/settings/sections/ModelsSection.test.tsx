/** Settings > Models against a small service that keeps what it is told. */

import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { useState } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { initI18n } from "../../../app/i18n";
import type {
  ConnectionInfo,
  JsonObject,
  ProviderTestResult,
  ProviderUpsertParams,
  SettingsSnapshot,
} from "../../../generated/app-server";
import { setConfirmHandler } from "../../../platform/confirmAction";
import type { AnyRpcNotification, ClientRuntime } from "../../../rpc/contracts";
import { SettingsDialog } from "../SettingsDialog";

initI18n();

function connection(id: string, more: Partial<ConnectionInfo> = {}): ConnectionInfo {
  return {
    id,
    label: id,
    providerName: "custom",
    adapter: "openai_compat",
    protocol: "openai_chat",
    auth: "api_key",
    compat: {},
    apiBase: `https://${id}.example/v1`,
    apiKeyEnv: null,
    modelCatalog: "manual",
    manualModels: [`${id}-model`],
    manualModelEntries: [{ id: `${id}-model` }],
    configured: true,
    credentialSource: "credential_store",
    local: false,
    enabled: true,
    explicit: true,
    ...more,
  };
}

const custom = {
  name: "custom",
  label: "Custom",
  adapter: "openai_compat",
  defaultApiBase: null,
  apiKeyEnv: null,
  requiresApiBase: true,
  local: false,
};

class Service {
  revision = 1;
  listError: string | null = null;
  requests: { method: string; params: Record<string, unknown> }[] = [];
  answers: Record<string, () => unknown> = {};
  private listeners = new Set<(note: AnyRpcNotification) => void>();

  constructor(public connections: ConnectionInfo[]) {}

  private list = () => ({
    connections: [...this.connections],
    templates: [custom],
    configPath: "/tmp/config.json",
    configRevision: `rev-${this.revision}`,
    credentialPath: "/tmp/credentials.json",
  });

  /** Another window or an editor changes the config file. */
  changeElsewhere(change: () => void, announce = true) {
    change();
    this.revision += 1;
    if (!announce) return Promise.resolve();
    return act(async () => {
      for (const receive of this.listeners)
        receive({
          jsonrpc: "2.0",
          method: "settings.changed",
          params: { configRevision: `rev-${this.revision}` },
        } as AnyRpcNotification);
    });
  }

  sent = (method: string) =>
    this.requests
      .filter((request) => request.method === method)
      .map((request) => request.params);

  runtime = {
    request: async (method: string, params: Record<string, unknown>) => {
      this.requests.push({ method, params });
      if (this.answers[method]) return this.answers[method]();
      if (method === "provider/list") {
        if (this.listError) throw new Error(this.listError);
        return this.list();
      }
      if (method === "provider/upsert") {
        const { connection: value, expectedRevision } =
          params as unknown as ProviderUpsertParams;
        if (expectedRevision !== `rev-${this.revision}`) throw new Error("conflict");
        const entries = (value.manualModels ?? []).map((entry) =>
          typeof entry === "string" ? { id: entry } : entry,
        );
        const saved = connection(value.id, {
          ...this.connections.find(({ id }) => id === value.id),
          label: value.label,
          apiBase: value.apiBase,
          manualModels: entries.map(({ id }) => id),
          manualModelEntries: entries,
          enabled: value.enabled,
        });
        this.connections = [
          ...this.connections.filter(({ id }) => id !== value.id),
          saved,
        ];
        this.revision += 1;
        return this.list();
      }
      if (method === "provider/remove") {
        this.connections = this.connections.filter(
          ({ id }) => id !== params.connectionId,
        );
        this.revision += 1;
        return { removed: true, ...this.list() };
      }
      if (method === "provider/test")
        return testResult(String(params.connectionId ?? "automatic"));
      if (method === "model/list") {
        const found = this.connections.find(({ id }) => id === params.connectionId);
        return {
          connectionId: params.connectionId,
          models: (found?.manualModels ?? []).map((id) => ({ id, name: id })),
        };
      }
      throw new Error(`Unexpected ${method}`);
    },
    onNotification: async (receive: (note: AnyRpcNotification) => void) => {
      this.listeners.add(receive);
      return () => this.listeners.delete(receive);
    },
  } as unknown as ClientRuntime;
}

function testResult(connectionId: string): ProviderTestResult {
  return {
    connectionId,
    status: "ready",
    ok: true,
    latencyMs: 1,
    modelCount: 1,
    error: null,
    stages: [],
  } as unknown as ProviderTestResult;
}

function show(
  service: Service,
  {
    user = { defaults: { connection: "lab", model: "lab-model", maxTokens: 8192 } },
    project,
    onUpdate = vi.fn(async () => true),
    onClose = vi.fn(),
  }: {
    user?: JsonObject;
    project?: JsonObject;
    onUpdate?: (patch: JsonObject) => Promise<boolean>;
    onClose?: () => void;
  } = {},
) {
  const read = { revision: service.revision };
  function Page() {
    const [agents, setAgents] = useState(user);
    return (
      <SettingsDialog
        initialSection="models"
        runtime={service.runtime}
        project={null}
        settings={
          {
            agents: project ?? agents,
            userAgents: agents,
            models: [],
          } as unknown as SettingsSnapshot
        }
        busy={false}
        error={null}
        onRefresh={async () => {
          read.revision = service.revision;
        }}
        onUpdate={async (patch) => {
          if (!(await onUpdate(patch))) return false;
          setAgents((current) => deepMerge(current, patch.agents as JsonObject));
          return true;
        }}
        onRestoreThread={async () => undefined}
        onTry={() => undefined}
        onClose={onClose}
      />
    );
  }
  render(<Page />);
  return { onUpdate, onClose, read };
}

function deepMerge(base: JsonObject, patch: JsonObject): JsonObject {
  return Object.fromEntries(
    Object.entries({ ...base, ...patch }).map(([key, value]) => [
      key,
      key in patch && typeof base[key] === "object"
        ? deepMerge(base[key] as JsonObject, value as JsonObject)
        : value,
    ]),
  );
}

const row = async (name: string) =>
  within(
    (await screen.findByText(name, { selector: "article strong" })).closest(
      "article",
    ) as HTMLElement,
  );
const edit = async (name: string) =>
  fireEvent.click((await row(name)).getByRole("button", { name: "Edit" }));
const type = (label: string | RegExp, value: string) =>
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
const rename = (value: string) =>
  fireEvent.change(screen.getAllByLabelText("Display name")[0], {
    target: { value },
  });
const press = (name: string | RegExp) =>
  fireEvent.click(screen.getByRole("button", { name }));
const button = (name: string) =>
  screen.getByRole("button", { name }) as HTMLButtonElement;
const field = (label: string | RegExp) =>
  screen.getByLabelText(label) as HTMLInputElement;
const editor = () => screen.queryByRole("dialog", { name: /provider/ });

const asked: string[] = [];
let answer = false;
let restore: ReturnType<typeof setConfirmHandler>;
beforeEach(() => {
  asked.length = 0;
  answer = false;
  restore = setConfirmHandler(async (message) => {
    asked.push(message);
    return answer;
  });
});
afterEach(() => {
  setConfirmHandler(restore);
  cleanup();
});

test("a new provider cannot take the ID of one that exists", async () => {
  const service = new Service([connection("gw")]);
  show(service);
  await row("gw");
  press("Add a custom provider");
  type(/^API endpoint/, "https://other.example/v1");
  type("Connection ID", " GW");
  expect(screen.getByRole("alert").textContent).toContain("already belongs to “gw”");
  expect(button("Save and check").disabled).toBe(true);
  expect(screen.getByRole("dialog", { name: /Connect a provider/ })).toBeTruthy();

  type("Connection ID", "gw-2");
  press("Save and check");
  await row("gw");
  await waitFor(() => expect(service.connections).toHaveLength(2));
  expect(service.connections[0].apiBase).toBe("https://gw.example/v1");
});

test("a save never writes over what another window saved meanwhile", async () => {
  const service = new Service([connection("lab")]);
  show(service);
  await edit("lab");
  rename("Lab renamed");
  await service.changeElsewhere(() => {
    service.connections = [
      connection("lab", { manualModelEntries: [{ id: "a" }, { id: "lab-extra" }] }),
    ];
  }, false);
  press("Save and check");
  expect((await screen.findByRole("alert")).textContent).toContain("somewhere else");
  expect(service.sent("provider/upsert")).toEqual([]);

  press("Load it again");
  await waitFor(() =>
    expect(
      (screen.getAllByLabelText("Model ID") as HTMLInputElement[]).map(
        (input) => input.value,
      ),
    ).toEqual(["a", "lab-extra"]),
  );
  rename("Lab renamed");
  // A change to something else in the file is no reason to refuse.
  await service.changeElsewhere(() => undefined, false);
  press("Save and check");
  await row("Lab renamed");
  expect(service.connections[0].manualModels).toEqual(["a", "lab-extra"]);
});

test("the list follows changes made elsewhere and says only why it is missing", async () => {
  const service = new Service([]);
  service.listError = "invalid JSON";
  show(service);
  expect(await screen.findByText("invalid JSON")).toBeTruthy();
  expect(screen.queryByText("No provider connected")).toBeNull();

  await service.changeElsewhere(() => {
    service.listError = null;
    service.connections = [connection("lab", { enabled: false })];
  });
  expect((await row("lab")).getByText("Turned off")).toBeTruthy();
  expect(screen.queryByText("invalid JSON")).toBeNull();

  // Renaming it is not a request to turn it on; ticking the box is.
  await edit("lab");
  rename("Lab renamed");
  press("Save and check");
  await row("Lab renamed");
  expect(service.connections[0].enabled).toBe(false);
  expect(service.sent("provider/test")).toEqual([]);

  await edit("Lab renamed");
  fireEvent.click(screen.getByRole("checkbox", { name: "Use this provider" }));
  press("Save and check");
  await waitFor(() => expect(service.sent("provider/test")).toHaveLength(1));
  expect(service.connections[0].enabled).toBe(true);
});

test("the next save builds on the file as the provider left it", async () => {
  const service = new Service([connection("lab"), connection("old")]);
  const { read } = show(service);
  await edit("lab");
  press("Save and check");
  await waitFor(() => expect(editor()).toBeNull());
  expect([service.revision, read.revision]).toEqual([2, 2]);

  answer = true;
  (await row("old")).getByTitle("Remove connection").click();
  await waitFor(() => expect(screen.queryByText("old", { selector: "strong" })).toBeNull());
  expect([service.revision, read.revision]).toEqual([3, 3]);
});

test("what is typed during a save stays, and is not called saved", async () => {
  const service = new Service([connection("lab")]);
  let finish: (saved: boolean) => void = () => undefined;
  show(service, {
    onUpdate: () => new Promise((resolve) => (finish = resolve)),
  });
  await row("lab");
  type("Max output tokens", "2000");
  press("Save defaults");
  type("Max output tokens", "3000");
  await act(async () => finish(true));
  expect(field("Max output tokens").value).toBe("3000");
  expect(screen.getByText("Not saved yet")).toBeTruthy();

  press("Save defaults");
  await act(async () => finish(true));
  expect(field("Max output tokens").value).toBe("3000");
  expect(screen.getByText("Saved", { selector: "[role=status]" })).toBeTruthy();
});

test("a check never speaks for values typed after it began", async () => {
  const service = new Service([connection("lab"), connection("work")]);
  const finish: ((result: ProviderTestResult) => void)[] = [];
  service.answers["provider/test"] = () =>
    new Promise((resolve) => finish.push(resolve));
  show(service);
  await row("work");
  await waitFor(() => expect(button("Save and verify model").disabled).toBe(false));
  type("Coding & implementation connection", "work");
  press("Save and verify model");
  await waitFor(() => expect(finish).toHaveLength(1));
  type(/^Model/, "other-model");
  await act(async () => finish[0](testResult("lab")));
  expect(screen.queryByText("Model request verified")).toBeNull();
  // The rest of the old values are not asked about any more.
  expect(finish).toHaveLength(1);

  press("Save and verify model");
  await waitFor(() => expect(finish).toHaveLength(2));
  await act(async () => finish[1](testResult("lab")));
  expect(screen.getByText("Model request verified")).toBeTruthy();
});

test("closing the window asks while something typed here is not saved", async () => {
  const service = new Service([connection("lab")]);
  show(service);
  const asks = () => {
    const leaving = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(leaving);
    return leaving.defaultPrevented;
  };
  await edit("lab");
  expect(asks()).toBe(false);
  type("API key", "typed");
  expect(asks()).toBe(true);
  answer = true;
  press("Cancel");
  await waitFor(() => expect(editor()).toBeNull());
  expect(asks()).toBe(false);
  type("Max output tokens", "4000");
  expect(asks()).toBe(true);
});

test("typed settings are dropped only after a yes", async () => {
  const service = new Service([connection("lab")]);
  const { onClose } = show(service);
  await edit("lab");
  press("Close connection editor");
  await waitFor(() => expect(editor()).toBeNull());
  expect(asked).toEqual([]);

  await edit("lab");
  type("API key", "typed");
  fireEvent.keyDown(document, { key: "Escape" });
  await waitFor(() => expect(asked).toHaveLength(1));
  expect(field("API key").value).toBe("typed");
  answer = true;
  press("Cancel");
  await waitFor(() => expect(editor()).toBeNull());

  answer = false;
  type("Max output tokens", "4000");
  expect(screen.getByText("Not saved yet")).toBeTruthy();
  press("General");
  press("Close settings");
  await waitFor(() => expect(asked).toHaveLength(4));
  expect(field("Max output tokens").value).toBe("4000");
  expect(onClose).not.toHaveBeenCalled();
  answer = true;
  press("Close settings");
  await waitFor(() => expect(onClose).toHaveBeenCalled());
});

test("fetched models belong to the address and key they were fetched with", async () => {
  const service = new Service([]);
  service.answers["provider/discover"] = () => ({
    models: [{ id: "a-1", name: "a-1" }],
    error: null,
  });
  show(service);
  await screen.findByText("No provider connected");
  press("Add a custom provider");
  type(/^API endpoint/, "https://a.example/v1");
  press("Fetch models from provider");
  fireEvent.click(await screen.findByRole("checkbox", { name: /a-1/ }));
  expect(button("Add 1 model to this connection")).toBeTruthy();
  type(/^API endpoint/, "https://b.example/v1");
  expect(screen.queryByRole("checkbox", { name: /a-1/ })).toBeNull();

  answer = true;
  press("Cancel");
  await waitFor(() => expect(editor()).toBeNull());
  press("Add a custom provider");
  type(/^API endpoint/, "https://a.example/v1");
  expect(screen.queryByRole("checkbox", { name: /a-1/ })).toBeNull();
});

test("a slow check keeps only its own row busy", async () => {
  const service = new Service([connection("lab"), connection("slow")]);
  const finish: ((result: ProviderTestResult) => void)[] = [];
  service.answers["provider/test"] = () =>
    new Promise((resolve) => finish.push(resolve));
  show(service);
  await edit("slow");
  press("Save and check");
  expect(await (await row("slow")).findByText("Checking…")).toBeTruthy();
  await edit("lab");
  expect(button("Save and check").disabled).toBe(false);
  press("Cancel");

  // Saved again before the first check ends: only the last answer counts.
  await waitFor(() => expect(editor()).toBeNull());
  await edit("slow");
  press("Save and check");
  await waitFor(() => expect(finish).toHaveLength(2));
  await act(async () => finish[0]({ ...testResult("slow"), status: "error" }));
  expect((await row("slow")).getByText("Checking…")).toBeTruthy();
  await act(async () => finish[1](testResult("slow")));
  expect((await row("slow")).getByText("Model verified")).toBeTruthy();
});

test("clearing the environment variable lets a key be typed at once", async () => {
  const service = new Service([
    connection("lab", { apiKeyEnv: "LAB_KEY", credentialSource: "environment" }),
  ]);
  show(service);
  await edit("lab");
  expect(field("API key").disabled).toBe(true);
  type(/API key environment variable/, "");
  expect(field("API key").disabled).toBe(false);
  expect(field("API key").placeholder).toBe("Paste API key");
});

test("a key is called saved, or not needed, only where that is so", async () => {
  const service = new Service([
    connection("kept"),
    connection("tries", { credentialSource: "not_required" }),
    connection("lacks", { credentialSource: "missing", configured: false }),
    connection("open", { auth: "none", credentialSource: "not_required" }),
  ]);
  show(service);
  expect((await row("kept")).getByText(/^Key saved/)).toBeTruthy();
  expect((await row("tries")).getByText(/^No key ·/)).toBeTruthy();
  expect((await row("lacks")).getByText(/^No key ·/)).toBeTruthy();
  expect((await row("open")).getByText(/^No key needed/)).toBeTruthy();

  for (const [name, saved] of [["kept", true], ["tries", false]] as const) {
    await edit(name);
    expect(field("API key").placeholder).toBe(
      saved ? "Leave blank to keep the saved key" : "Paste API key",
    );
    expect(screen.queryByLabelText("Remove saved API key") !== null).toBe(saved);
    press("Cancel");
    await waitFor(() => expect(editor()).toBeNull());
  }
});

test("a token limit that is no whole number says what is wrong", async () => {
  show(new Service([connection("lab")]));
  await row("lab");
  expect(screen.queryByRole("alert")).toBeNull();
  type(/^Max output tokens/, "12.5");
  expect(screen.getByRole("alert").textContent).toBe("Enter a whole number above 0.");
  expect(button("Save defaults").disabled).toBe(true);
  type(/^Max output tokens/, "4096");
  expect(screen.queryByRole("alert")).toBeNull();
});

test("a refused save says so beside the button, in its own editor only", async () => {
  const service = new Service([connection("lab"), connection("other")]);
  service.answers["provider/upsert"] = () => {
    throw new Error("OAuth needs the official endpoint");
  };
  show(service);
  await edit("lab");
  expect(field("Adapter").disabled).toBe(true);
  press("Save and check");
  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toBe("OAuth needs the official endpoint");
  expect(alert.closest("footer")).toBeTruthy();
  press("Cancel");
  await waitFor(() => expect(editor()).toBeNull());
  await edit("other");
  expect(screen.queryByRole("alert")).toBeNull();
});

test("another protocol drops the overrides it cannot carry", async () => {
  const compat = { temperature: false, systemRole: "user" as const };
  const service = new Service([
    connection("lab", { compat, manualModelEntries: [{ id: "m", compat }] }),
  ]);
  show(service);
  await edit("lab");
  type("API protocol", "openai_responses");
  press("Save and check");
  await waitFor(() => expect(service.sent("provider/upsert")).toHaveLength(1));
  expect(service.sent("provider/upsert")[0].connection).toMatchObject({
    compat: { temperature: false },
    manualModels: [{ id: "m", compat: { temperature: false } }],
  });
  expect(JSON.stringify(service.sent("provider/upsert")[0])).not.toContain("systemRole");
});

test("a removed default connection is named, not replaced by another", async () => {
  const service = new Service([connection("lab"), connection("work")]);
  answer = true;
  show(service);
  (await row("lab")).getByTitle("Remove connection").click();
  const select = (await screen.findByLabelText("Provider connection")) as HTMLSelectElement;
  await waitFor(() =>
    expect(select.selectedOptions[0].textContent).toBe("lab · removed"),
  );
  expect(asked[0]).toContain("New Sessions use this provider.");
  expect(button("Save and verify model").disabled).toBe(true);
  (await row("work")).getByTitle("Remove connection").click();
  await waitFor(() => expect(asked).toHaveLength(2));
  expect(asked[1]).not.toContain("New Sessions");
});

test("a removed default named like a template is not shown as working", async () => {
  const service = new Service([connection("custom")]);
  answer = true;
  // The service goes on listing the template of that name.
  service.answers["provider/remove"] = () => {
    service.connections = [
      connection("custom", { configured: false, explicit: false, credentialSource: "missing" }),
    ];
    delete service.answers["provider/remove"];
    return service.runtime.request("provider/list", {});
  };
  show(service, { user: { defaults: { connection: "custom", model: "m", maxTokens: 8192 } } });
  await row("custom");
  await waitFor(() => expect(button("Save and verify model").disabled).toBe(false));
  press("Save and verify model");
  await screen.findByText(/^Model request verified/);
  (await row("custom")).getByTitle("Remove connection").click();
  const select = (await screen.findByLabelText("Provider connection")) as HTMLSelectElement;
  await waitFor(() =>
    expect(select.selectedOptions[0].textContent).toBe("custom · credential needed"),
  );
  expect(button("Save and verify model").disabled).toBe(true);
  expect(screen.queryByText(/^Model request verified/)).toBeNull();
});

test("user settings show and save their own values, not the project's", async () => {
  const service = new Service([connection("lab")]);
  const { onUpdate } = show(service, {
    project: { defaults: { connection: "lab", model: "project-model" } },
  });
  await row("lab");
  expect(field(/^Model/).value).toBe("lab-model");
  expect(button("Save defaults").disabled).toBe(true);
  type("Max output tokens", "4000");
  press("Save defaults");
  expect(
    await screen.findByText("Saved", { selector: "[role=status]" }),
  ).toBeTruthy();
  expect(onUpdate).toHaveBeenCalledWith({
    agents: { defaults: { maxTokens: 4000 } },
  });
});

test("another provider for coding names the model it gets, and is verified too", async () => {
  const service = new Service([connection("lab"), connection("work")]);
  show(service);
  await row("work");
  await waitFor(() => expect(button("Save and verify model").disabled).toBe(false));
  type("Coding & implementation connection", "work");
  expect(
    screen
      .getByLabelText(/Coding & implementation model/)
      .getAttribute("placeholder"),
  ).toBe("Use default · lab-model");
  press("Save and verify model");
  await screen.findByRole("heading", { name: "Coding & implementation" });
  expect(service.sent("provider/test")).toEqual([
    { connectionId: "lab", model: "lab-model" },
    { connectionId: "work", model: "lab-model" },
  ]);
});

test("an automatic choice is verified by the service's own rule", async () => {
  const service = new Service([connection("lab")]);
  show(service, { user: { defaults: { provider: "auto", model: "gpt-lab" } } });
  await row("lab");
  await waitFor(() => expect(button("Save and verify model").disabled).toBe(false));
  press("Save and verify model");
  await waitFor(() => expect(service.sent("provider/test")).toHaveLength(1));
  expect(service.sent("provider/test")[0]).toEqual({ model: "gpt-lab" });
});

test("the model list follows an edit to its connection", async () => {
  const service = new Service([connection("lab")]);
  show(service);
  const counts = async (text: RegExp) =>
    expect((await screen.findAllByText(text)).length).toBe(3);
  await counts(/^1 model available/);
  await service.changeElsewhere(() => {
    service.connections = [
      connection("lab", { manualModels: ["lab-model", "lab-extra"] }),
    ];
  });
  await counts(/^2 models available/);
});
