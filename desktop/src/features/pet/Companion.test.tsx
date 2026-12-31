import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeAll, beforeEach, expect, it, vi } from "vitest";

import { __setLocaleForTests, initI18n } from "../../app/i18n";
import type { Approval, Thread } from "../../generated/app-server";
import type { ClientRuntime } from "../../rpc/contracts";
import { Companion } from "./Companion";
import { lookingFrame } from "./petLibrary";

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

it("sits on what stands above the message box, not over it", () => {
  const at = (top: number, bottom: number) =>
    ({ left: 0, right: 390, width: 390, height: bottom - top, top, bottom }) as DOMRect;
  vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function (
    this: Element,
  ) {
    return this.id === "goal" ? at(600, 640) : this.id === "box" ? at(650, 780) : at(0, 800);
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
  expect(top + 70).toBeCloseTo(605, 0);
  vi.restoreAllMocks();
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
