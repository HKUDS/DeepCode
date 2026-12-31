import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type {
  AnyRpcNotification,
  ClientRuntime,
  SidecarStatus,
} from "../../rpc/contracts";
import { __setLocaleForTests, initI18n } from "../../app/i18n";
import { TerminalPanel } from "./TerminalPanel";
import styles from "./TerminalPanel.module.css";

initI18n();

const state = vi.hoisted(() => ({
  instances: [] as Array<{
    text: string;
    input: (data: string) => void;
    disposed: boolean;
    sizes: string[];
  }>,
}));
vi.mock("@xterm/xterm", () => ({
  Terminal: class {
    text = "";
    cols = 80;
    rows = 24;
    disposed = false;
    sizes: string[] = [];
    input = (data: string) => {
      void data;
    };
    constructor() {
      state.instances.push(this);
    }
    loadAddon(addon: { activate(terminal: unknown): void }) {
      addon.activate(this);
    }
    open() {}
    focus() {}
    resize(cols: number, rows: number) {
      this.cols = cols;
      this.rows = rows;
      this.sizes.push(`${cols}x${rows} after ${this.text.length}`);
    }
    clear() {
      this.text = "";
    }
    reset() {
      this.text = "";
    }
    write(data: string, done?: () => void) {
      this.text += data;
      done?.();
    }
    onData(callback: (data: string) => void) {
      this.input = callback;
      return { dispose() {} };
    }
    dispose() {
      this.disposed = true;
    }
  },
}));
vi.mock("@xterm/addon-fit", () => ({
  FitAddon: class {
    terminal?: { resize(cols: number, rows: number): void };
    activate(terminal: { resize(cols: number, rows: number): void }) {
      this.terminal = terminal;
    }
    fit() {
      this.terminal?.resize(40, 12);
    }
  },
}));

function harness(initial = true) {
  const info = {
    terminalId: "term_test",
    threadId: "thread-1",
    pid: 42,
    columns: 80,
    rows: 24,
    workspacePath: "/tmp",
  };
  const backend = {
    exists: initial,
    text: "startup\r\n",
    exited: false,
    /** A second shell, from before a Session had only one. */
    other: false,
    phase: "ready" as SidecarStatus["phase"],
  };
  const second = { ...info, terminalId: "term_other", pid: 43 };
  const notifications = new Set<(value: AnyRpcNotification) => void>();
  const statuses = new Set<(value: SidecarStatus) => void>();
  const status = () =>
    ({
      phase: backend.phase,
      serverInfo: {
        capabilities: { methods: ["terminal/list", "terminal/read"] },
      },
    }) as SidecarStatus;
  const request = vi.fn(
    async (
      method: string,
      params: { offset?: number; data?: string; terminalId?: string },
    ) => {
      const isSecond = params.terminalId === second.terminalId;
      if (method === "terminal/list")
        return {
          terminals: [
            ...(backend.other
              ? [{ terminal: second, exited: false, exitCode: null }]
              : []),
            ...(backend.exists
              ? [
                  {
                    terminal: info,
                    exited: backend.exited,
                    exitCode: backend.exited ? 0 : null,
                  },
                ]
              : []),
          ],
        };
      if (method === "terminal/resize") return { terminal: info };
      if (method === "terminal/create") {
        backend.exists = true;
        return { terminal: info };
      }
      if (method === "terminal/close") {
        backend.exited = true;
        return { accepted: true };
      }
      if (method === "terminal/write")
        return { written: params.data?.length ?? 0 };
      if (method === "terminal/read") {
        const offset = params.offset ?? 0;
        return {
          terminalId: isSecond ? second.terminalId : info.terminalId,
          threadId: info.threadId,
          data: backend.text.slice(offset),
          offset,
          nextOffset: backend.text.length,
          availableFrom: 0,
          headOffset: backend.text.length,
          hasMore: false,
          truncated: false,
          exited: !isSecond && backend.exited,
          exitCode: !isSecond && backend.exited ? 0 : null,
        };
      }
      throw new Error(method);
    },
  );
  const runtime = {
    request,
    status: async () => status(),
    onNotification: async (listener: (value: AnyRpcNotification) => void) => {
      notifications.add(listener);
      return () => notifications.delete(listener);
    },
    onStatus: async (listener: (value: SidecarStatus) => void) => {
      statuses.add(listener);
      return () => statuses.delete(listener);
    },
  } as unknown as ClientRuntime;
  const props = {
    runtime,
    threadId: info.threadId,
    enabled: true,
    active: true,
  };
  return { props, request, backend, statuses, notifications, status };
}

beforeEach(() => {
  __setLocaleForTests("en");
  state.instances.length = 0;
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      disconnect() {}
    },
  );
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("TerminalPanel recovery", () => {
  it("reattaches an existing terminal and detaches without terminating it", async () => {
    const test = harness();
    const view = render(<TerminalPanel {...test.props} />);
    await screen.findByText("PID 42");
    await waitFor(() => expect(state.instances[0].text).toBe("startup\r\n"));
    view.unmount();
    expect(state.instances[0].disposed).toBe(true);
    render(<TerminalPanel {...test.props} />);
    await waitFor(() => expect(state.instances[1]?.text).toBe("startup\r\n"));
    expect(
      test.request.mock.calls.some(
        ([method]) =>
          method === "terminal/create" || method === "terminal/close",
      ),
    ).toBe(false);
  });

  it("recovers startup and reconnect output without resending terminal input", async () => {
    const test = harness(false);
    const view = render(<TerminalPanel {...test.props} />);
    await waitFor(() =>
      expect(
        (screen.getByText("Start terminal") as HTMLButtonElement).disabled,
      ).toBe(false),
    );
    fireEvent.click(screen.getByText("Start terminal"));
    await waitFor(() => expect(state.instances[0].text).toBe("startup\r\n"));
    act(() => state.instances[0].input("echo test\r"));
    test.backend.phase = "stopped";
    act(() => test.statuses.forEach((receive) => receive(test.status())));
    act(() => state.instances[0].input("must not send\r"));
    test.backend.text += "after reconnect\r\n";
    test.backend.phase = "ready";
    act(() => test.statuses.forEach((receive) => receive(test.status())));
    await waitFor(() =>
      expect(state.instances[0].text).toBe(test.backend.text),
    );
    expect(
      test.request.mock.calls.filter(([method]) => method === "terminal/write"),
    ).toHaveLength(1);
    expect(
      test.request.mock.calls.filter(
        ([method]) => method === "terminal/create",
      ),
    ).toHaveLength(1);
    fireEvent.click(screen.getByText("Close"));
    await screen.findByText("Exited");
    view.unmount();
    expect(
      test.request.mock.calls.filter(([method]) => method === "terminal/close"),
    ).toHaveLength(1);
  });

  it("recovers a dropped final output and exit on overflow warning", async () => {
    const test = harness();
    render(<TerminalPanel {...test.props} />);
    await waitFor(() =>
      expect(state.instances[0]?.text).toBe(test.backend.text),
    );
    test.backend.text += "final output\r\n";
    test.backend.exited = true;
    const warning: AnyRpcNotification = {
      jsonrpc: "2.0",
      method: "server.warning",
      params: {
        replayRequired: true,
        code: "NOTIFICATION_QUEUE_OVERFLOW",
        dropped: 1,
      },
    };
    act(() => test.notifications.forEach((receive) => receive(warning)));
    await screen.findByText("Exited");
    expect(state.instances[0].text).toBe(
      test.backend.text + "\r\n[process exited 0]\r\n",
    );
    act(() => test.notifications.forEach((receive) => receive(warning)));
    await act(async () => {});
    expect(state.instances[0].text.match(/process exited/g)).toHaveLength(1);
  });

  it("labels the terminal and its own notes in the interface language", async () => {
    __setLocaleForTests("zh-CN");
    const fresh = harness(false);
    const view = render(<TerminalPanel {...fresh.props} />);
    expect(await screen.findByText("启动终端")).toBeTruthy();
    expect(screen.getByText("在这个会话的文件夹里开一个终端。")).toBeTruthy();
    view.unmount();

    const test = harness();
    render(<TerminalPanel {...test.props} />);
    await waitFor(() =>
      expect(state.instances.at(-1)?.text).toBe(test.backend.text),
    );
    test.backend.exited = true;
    const warning: AnyRpcNotification = {
      jsonrpc: "2.0",
      method: "server.warning",
      params: {
        replayRequired: true,
        code: "NOTIFICATION_QUEUE_OVERFLOW",
        dropped: 1,
      },
    };
    act(() => test.notifications.forEach((receive) => receive(warning)));
    expect(await screen.findByText("已退出")).toBeTruthy();
    expect(state.instances.at(-1)?.text).toBe(
      test.backend.text + "\r\n[进程已退出 0]\r\n",
    );
  });

  it("replays at the shell's size, then fits the panel", async () => {
    const test = harness();
    render(<TerminalPanel {...test.props} />);
    await waitFor(() =>
      expect(state.instances[0]?.sizes).toEqual([
        "80x24 after 0",
        `40x12 after ${test.backend.text.length}`,
      ]),
    );
    expect(test.request).toHaveBeenCalledWith("terminal/resize", {
      threadId: "thread-1",
      terminalId: "term_test",
      columns: 40,
      rows: 12,
    });
  });

  it("shows a terminal once another window starts it, and the next one after Close", async () => {
    const test = harness(false);
    const { container } = render(<TerminalPanel {...test.props} />);
    const start = screen.getByRole("button", { name: "Start terminal" });
    await waitFor(() => expect(start).toHaveProperty("disabled", false));
    test.backend.exists = true;
    test.backend.other = true;
    const output = (threadId: string): AnyRpcNotification => ({
      jsonrpc: "2.0",
      method: "terminal.output",
      params: { threadId, terminalId: "term_test", data: "$ ", nextOffset: 2 },
    });
    const lists = () =>
      test.request.mock.calls.filter(([method]) => method === "terminal/list").length;
    const before = lists();
    act(() => test.notifications.forEach((receive) => receive(output("another"))));
    expect(lists()).toBe(before);
    act(() =>
      test.notifications.forEach((receive) => {
        receive(output("thread-1"));
        receive(output("thread-1"));
      }),
    );
    await screen.findByText("PID 42");
    expect(lists()).toBe(before + 1);
    // It keeps the size the other window gave it, until this one is used.
    await waitFor(() => expect(state.instances[0].text).toBe(test.backend.text));
    const resized = () =>
      test.request.mock.calls.filter(([method]) => method === "terminal/resize").length;
    expect(resized()).toBe(0);
    fireEvent.focusIn(container.querySelector(`.${styles.host}`)!);
    expect(resized()).toBe(1);

    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    await screen.findByText("PID 43");
    expect(test.request).not.toHaveBeenCalledWith("terminal/create", expect.anything());
  });

  it("says in the start view why no terminal could be started", async () => {
    const test = harness(false);
    const answer = test.request.getMockImplementation()!;
    test.request.mockImplementation(async (method, params) => {
      if (method === "terminal/create") throw new Error("too many terminals");
      return answer(method, params);
    });
    render(<TerminalPanel {...test.props} />);
    const start = screen.getByRole("button", { name: "Start terminal" });
    await waitFor(() => expect(start).toHaveProperty("disabled", false));
    fireEvent.click(start);
    const problem = await screen.findByText("too many terminals");
    expect(start.parentElement!.contains(problem)).toBe(true);
  });

  it("joins the terminal that another window started", async () => {
    const test = harness();
    test.backend.exists = false;
    render(<TerminalPanel {...test.props} />);
    const start = screen.getByRole("button", { name: "Start terminal" });
    await waitFor(() => expect(start).toHaveProperty("disabled", false));
    test.backend.exists = true;
    fireEvent.click(start);
    await screen.findByText("PID 42");
    expect(test.request).not.toHaveBeenCalledWith(
      "terminal/create",
      expect.anything(),
    );
  });
});
