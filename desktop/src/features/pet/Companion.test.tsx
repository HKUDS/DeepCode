import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeAll, beforeEach, expect, it, vi } from "vitest";

import { __setLocaleForTests, initI18n } from "../../app/i18n";
import type {
  Approval,
  PetInfo,
  SettingsSnapshot,
  Thread,
} from "../../generated/app-server";
import type { ClientRuntime } from "../../rpc/contracts";
import { SettingsDialog } from "../settings/SettingsDialog";
import { Companion } from "./Companion";
import { lookingFrame } from "./petLibrary";
import { changePet, LANTERNFISH } from "./petState";

const thread = { id: "thread-1", projectId: "proj-1", title: "Fix stock" } as Thread;
const approval = {
  id: "apr-1",
  threadId: thread.id,
  category: "command",
  status: "pending",
  request: { toolName: "bash", arguments: { command: "npm test" } },
} as unknown as Approval;

beforeAll(() => {
  initI18n();
  __setLocaleForTests("en");
  vi.stubGlobal("matchMedia", () => ({
    matches: false,
    addEventListener() {},
    removeEventListener() {},
  }));
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      disconnect() {}
    },
  );
  HTMLElement.prototype.setPointerCapture = () => undefined;
});
beforeEach(() => localStorage.clear());
afterEach(cleanup);

function show(request: (method: string, params: unknown) => Promise<unknown>) {
  const onOpenThread = vi.fn();
  render(
    <Companion
      runtime={{ request } as unknown as ClientRuntime}
      connected
      projects={[]}
      threads={[thread]}
      moods={new Map([[thread.id, "waiting" as const]])}
      viewed={[null]}
      page=""
      onOpenThread={onOpenThread}
      onCustomize={vi.fn()}
    />,
  );
  return { pet: screen.getByRole("button", { name: /Lanternfish: 1 waiting/ }), onOpenThread };
}

it("answers another Session's approval from the page one is on", async () => {
  const pending = [approval];
  const request = vi.fn(async (method: string) => {
    if (method === "approval/respond") pending.pop();
    return { approvals: [...pending] };
  });
  const { pet, onOpenThread } = show(request);
  fireEvent.click(pet);
  fireEvent.click(await screen.findByRole("button", { name: "Allow once" }));
  await vi.waitFor(() =>
    expect(screen.queryByRole("button", { name: "Allow once" })).toBeNull(),
  );
  expect(request).toHaveBeenCalledWith("approval/respond", {
    approvalId: "apr-1",
    decision: "approved_once",
  });
  fireEvent.click(screen.getByRole("button", { name: /Fix stock/ }));
  expect(onOpenThread).toHaveBeenCalledWith(thread.id);
});

it.each([
  ["sits on what stands above the message box, not over it", 600, 605],
  ["leaves a narrow empty page's greeting free, below the box", 300, 786],
])("%s", (_, goal, feet) => {
  const at = (top: number, bottom: number) =>
    ({ left: 0, right: 390, width: 390, height: bottom - top, top, bottom }) as DOMRect;
  vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function (
    this: Element,
  ) {
    return this.id === "goal"
      ? at(goal, goal + 40)
      : this.id === "box"
        ? at(goal + 50, goal + 180)
        : at(0, 800);
  });
  for (const [name, value] of [["clientWidth", 390], ["clientHeight", 800], ["offsetWidth", 70], ["offsetHeight", 70]] as const)
    vi.spyOn(HTMLElement.prototype, name, "get").mockReturnValue(value);
  const { container } = render(
    <section>
      <footer>
        <div id="goal" />
        <div id="box" data-composer="" />
      </footer>
      <Companion
        runtime={{ request: async () => ({ approvals: [] }) } as unknown as ClientRuntime}
        connected
        projects={[]}
        threads={[]}
        moods={new Map()}
        viewed={[null]}
        page=""
        onOpenThread={vi.fn()}
        onCustomize={vi.fn()}
      />
    </section>,
  );
  const pet = container.querySelector<HTMLElement>("section > div")!;
  const top = Number(/, (.+)px\)/.exec(pet.style.transform)?.[1]);
  expect(top + 70).toBeCloseTo(feet, 0);
  vi.restoreAllMocks();
});

it("asks for the user's own pet once the connection stands", async () => {
  act(() => changePet({ pet: "mine" }));
  let ready = false;
  const runtime = {
    request: async (method: string) => {
      if (!ready || method !== "pets/list") throw new Error("not connected");
      return { pets: [{ id: "mine", name: "Biscuit", problem: null }] };
    },
  } as unknown as ClientRuntime;
  const companion = (connected: boolean) => (
    <Companion
      runtime={runtime}
      connected={connected}
      projects={[]}
      threads={[]}
      moods={new Map()}
      viewed={[null]}
      page=""
      onOpenThread={vi.fn()}
      onCustomize={vi.fn()}
    />
  );
  const { rerender } = render(companion(false));
  ready = true;
  rerender(companion(true));
  expect(await screen.findByRole("button", { name: /Biscuit/ })).toBeTruthy();
  act(() => changePet({ pet: LANTERNFISH }));
});

it("speaks in a conversation, not on a page full of controls", () => {
  const moods = new Map([[thread.id, "waiting" as const]]);
  const companion = (small: boolean, threads: Thread[]) => (
    <Companion
      runtime={{ request: async () => ({ approvals: [] }) } as unknown as ClientRuntime}
      connected
      projects={[]}
      threads={threads}
      moods={moods}
      viewed={[null]}
      page=""
      small={small}
      onOpenThread={vi.fn()}
      onCustomize={vi.fn()}
    />
  );
  // It starts to wait while the page is open.
  const { rerender } = render(companion(true, []));
  rerender(companion(true, [thread]));
  expect(screen.queryByText("Fix stock")).toBeNull();
  rerender(companion(false, [thread]));
  expect(screen.getByText("Fix stock")).toBeTruthy();
});

it("does not open its card when it was carried", () => {
  const { pet } = show(async () => ({ approvals: [] }));
  fireEvent.pointerDown(pet, { button: 0, clientX: 10, clientY: 10 });
  fireEvent.pointerMove(pet, { clientX: 60, clientY: 40 });
  fireEvent.pointerUp(pet, { clientX: 60, clientY: 40 });
  fireEvent.click(pet);
  expect(screen.queryByRole("dialog")).toBeNull();
  fireEvent.click(pet);
  expect(screen.getByRole("dialog")).toBeTruthy();
});

it("picks the frame of an 11-row sheet that looks at the pointer", () => {
  const sheet = { columns: 8, rows: 11 };
  expect(lookingFrame(sheet, -Math.PI / 2)).toBe(72); // straight up
  expect(lookingFrame(sheet, 0)).toBe(76); // right
  expect(lookingFrame(sheet, Math.PI)).toBe(84); // left
  expect(lookingFrame({ columns: 8, rows: 9 }, 0)).toBeNull();
});

function showSettings(request: (method: string, params: unknown) => Promise<unknown>) {
  render(
    <SettingsDialog
      initialSection="companion"
      runtime={{ request } as unknown as ClientRuntime}
      project={null}
      settings={{} as SettingsSnapshot}
      busy={false}
      error={null}
      onRefresh={vi.fn()}
      onUpdate={vi.fn()}
      onRestoreThread={vi.fn()}
      onTry={vi.fn()}
      onClose={cleanup}
    />,
  );
}

it("keeps a new name when Settings is closed with Escape", async () => {
  const pet = { id: "own/red", name: "red", source: "own", problem: "gone" } as PetInfo;
  const request = vi.fn(async (method: string) => {
    if (method === "pets/read") throw new Error("no picture");
    return { pets: [pet] };
  });
  changePet({ pet: pet.id });
  showSettings(request);
  const field = await screen.findByLabelText("Name");
  field.focus();
  fireEvent.change(field, { target: { value: "Ruby" } });
  fireEvent.keyDown(field, { key: "Escape" });
  await vi.waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(request).toHaveBeenCalledWith("pets/save", { petId: pet.id, name: "Ruby" });
});

it("goes by its new name on the page at once", async () => {
  let pet = { id: "own/red", name: "red", source: "own", problem: null } as PetInfo;
  const request = async (method: string, params: unknown) => {
    if (method === "pets/read") throw new Error("no picture");
    if (method === "pets/save") pet = { ...pet, ...(params as { name: string }) };
    return { pets: [pet], approvals: [] };
  };
  changePet({ pet: pet.id });
  render(
    <Companion
      runtime={{ request } as unknown as ClientRuntime}
      connected
      projects={[]}
      threads={[]}
      moods={new Map()}
      viewed={[null]}
      page=""
      onOpenThread={vi.fn()}
      onCustomize={vi.fn()}
    />,
  );
  expect(await screen.findByRole("button", { name: "red, your companion" })).toBeTruthy();
  showSettings(request);
  const field = await screen.findByLabelText("Name");
  field.focus();
  fireEvent.change(field, { target: { value: "Ruby" } });
  fireEvent.keyDown(field, { key: "Enter" });
  expect(await screen.findByRole("button", { name: "Ruby, your companion" })).toBeTruthy();
  act(() => changePet({ pet: LANTERNFISH }));
});

it("says in its own words that a picture cannot be read", async () => {
  vi.stubGlobal("createImageBitmap", async () => {
    throw new DOMException("The source image could not be decoded.", "InvalidStateError");
  });
  showSettings(async () => ({ pets: [] }));
  fireEvent.change(screen.getByLabelText(/Bring a picture or pack/), {
    target: { files: [new File([""], "photo.heic", { type: "image/heic" })] },
  });
  expect((await screen.findByRole("alert")).textContent).toBe(
    "That file can't be read as a picture.",
  );
});
