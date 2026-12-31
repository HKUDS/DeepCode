import { act, renderHook, waitFor } from "@testing-library/react";
import { expect, it } from "vitest";

import type {
  FileContent,
  FileDiff,
  FileEntry,
  Item,
  MethodParams,
  MethodResults,
  Thread,
} from "../../generated/app-server";
import type {
  AnyRpcNotification,
  ClientRuntime,
  RpcMethod,
  SidecarStatus,
} from "../../rpc/contracts";
import { useCodeWorkbench } from "./useCodeWorkbench";

const ready: SidecarStatus = {
  phase: "ready",
  message: null,
  launchSource: "test",
  serverInfo: null,
};

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((complete) => {
    resolve = complete;
  });
  return { promise, resolve };
}

function file(path: string): FileEntry {
  return {
    path,
    name: path,
    kind: "file",
    size: 1,
    modifiedAt: null,
    hidden: false,
  };
}

function fileContent(content: string, sha256: string): FileContent {
  return {
    path: "src/main.ts",
    content,
    byteSize: new TextEncoder().encode(content).byteLength,
    sha256,
    lineCount: content.split("\n").length,
    truncated: false,
  };
}

const changedFile: FileDiff = {
  path: "src/main.ts",
  originalPath: null,
  status: "modified",
  binary: false,
  additions: 1,
  deletions: 1,
  revision: "diff-revision",
  hunks: [],
};

function thread(id: string): Thread {
  return {
    id,
    projectId: "project-1",
    parentThreadId: null,
    title: id,
    mode: "code",
    status: "idle",
    model: null,
    connectionId: null,
    reasoningEffort: null,
    contextWindow: null,
    accessPresetOverride: null,
    workspacePath: `/workspace/${id}`,
    worktreePath: null,
    createdAt: "2026-07-16T00:00:00Z",
    updatedAt: "2026-07-16T00:00:00Z",
    archivedAt: null,
  };
}

const testItem: Item = {
  id: "item-test",
  threadId: "thread-b",
  turnId: "turn-completed",
  ordinal: 2,
  kind: "test_result",
  status: "completed",
  summary: "Node tests passed",
  payload: {},
  createdAt: "2026-07-16T00:00:00Z",
  updatedAt: "2026-07-16T00:00:00Z",
};

class WorkbenchRuntime implements ClientRuntime {
  readonly firstFiles = deferred<MethodResults["file/list"]>();

  async request<M extends RpcMethod>(
    method: M,
    params: MethodParams[M],
  ): Promise<MethodResults[M]> {
    const identity = params as { threadId?: string };
    switch (method) {
      case "file/list":
        if (identity.threadId === "thread-a") {
          return this.firstFiles.promise as Promise<MethodResults[M]>;
        }
        return { entries: [file("b.txt")], truncated: false } as MethodResults[M];
      case "git/status":
        return {
          status: {
            repositoryRoot: "/workspace",
            branch: "main",
            upstream: null,
            ahead: 0,
            behind: 0,
            detached: false,
            entries: [],
          },
        } as unknown as MethodResults[M];
      case "git/diff":
        return { files: [] } as unknown as MethodResults[M];
      case "test/discover":
        return { commands: [] } as unknown as MethodResults[M];
      default:
        throw new Error(`Unexpected workbench request: ${method}`);
    }
  }

  async status() {
    return ready;
  }

  async restart() {
    return ready;
  }

  async pickDirectory() {
    return null;
  }

  async pickFile() {
    return null;
  }

  async pickContextFiles() {
    return [];
  }

  async openPath() {}

  async exportDiagnostics() {
    return null;
  }

  async checkForUpdate() {
    return null;
  }

  async installUpdate() {
    return undefined;
  }

  async onNotification(listener: (notification: AnyRpcNotification) => void) {
    void listener;
    return () => undefined;
  }

  async onStatus(listener: (status: SidecarStatus) => void) {
    void listener;
    return () => undefined;
  }

  async onLog(listener: (message: string) => void) {
    void listener;
    return () => undefined;
  }
}

it("does not let a slow previous Thread overwrite the active workbench", async () => {
  const runtime = new WorkbenchRuntime();
  const { result, rerender } = renderHook(
    ({ selected }) => useCodeWorkbench(runtime, selected),
    { initialProps: { selected: thread("thread-a") } },
  );

  rerender({ selected: thread("thread-b") });
  await waitFor(() => expect(result.current.entries[0]?.path).toBe("b.txt"));

  await act(async () => {
    runtime.firstFiles.resolve({ entries: [file("a.txt")], truncated: false });
    await runtime.firstFiles.promise;
  });
  expect(result.current.entries[0]?.path).toBe("b.txt");
});

class MutationRuntime implements ClientRuntime {
  readonly calls: Array<{ method: RpcMethod; params: unknown }> = [];
  readonly writeResult = deferred<MethodResults["file/write"]>();
  fileListCount = 0;

  async openPath() {}

  async request<M extends RpcMethod>(
    method: M,
    params: MethodParams[M],
  ): Promise<MethodResults[M]> {
    this.calls.push({ method, params });
    switch (method) {
      case "file/list":
        this.fileListCount += 1;
        return {
          entries: [file("src/main.ts")],
          truncated: true,
        } as MethodResults[M];
      case "file/read":
        return {
          file: fileContent("const value = 1;\n", "sha-before"),
        } as MethodResults[M];
      case "file/write":
        return this.writeResult.promise as Promise<MethodResults[M]>;
      case "git/status":
        return {
          status: {
            repositoryRoot: "/workspace/thread-b",
            branch: "main",
            upstream: null,
            ahead: 0,
            behind: 0,
            detached: false,
            entries: [],
          },
        } as unknown as MethodResults[M];
      case "git/diff":
        return { files: [changedFile] } as MethodResults[M];
      case "git/discard":
        return {
          discarded: true,
          path: changedFile.path,
        } as MethodResults[M];
      case "git/worktree/create":
      case "git/worktree/remove":
        return {
          thread: {
            ...thread("thread-b"),
            workspacePath: "/workspace/worktree",
            worktreePath: "/workspace/worktree",
          },
          path: "/workspace/worktree",
          branch: "deepcode/thread-b",
          disposition:
            method === "git/worktree/create" ? "created" : "cleaned",
          dirty: false,
        } as MethodResults[M];
      case "test/discover":
        return {
          commands: [
            {
              id: "npm-test",
              label: "Node tests",
              argv: ["npm", "test"],
            },
          ],
        } as MethodResults[M];
      case "test/run":
        return {
          item: testItem,
          command: {
            id: "npm-test",
            label: "Node tests",
            argv: ["npm", "test"],
          },
          exitCode: 0,
          timedOut: false,
          durationMs: 42,
          stdout: "passed\n",
          stderr: "",
          outputTruncated: false,
        } as MethodResults[M];
      default:
        throw new Error(`Unexpected workbench request: ${method}`);
    }
  }

  async status() {
    return ready;
  }

  async restart() {
    return ready;
  }

  async pickDirectory() {
    return null;
  }

  async pickFile() {
    return null;
  }

  async pickContextFiles() {
    return [];
  }

  async exportDiagnostics() {
    return null;
  }

  async checkForUpdate() {
    return null;
  }

  async installUpdate() {
    return undefined;
  }

  async onNotification(listener: (notification: AnyRpcNotification) => void) {
    void listener;
    return () => undefined;
  }

  async onStatus(listener: (status: SidecarStatus) => void) {
    void listener;
    return () => undefined;
  }

  async onLog(listener: (message: string) => void) {
    void listener;
    return () => undefined;
  }
}

it("uses the file revision and preserves edits typed while a save is in flight", async () => {
  const runtime = new MutationRuntime();
  const { result } = renderHook(() =>
    useCodeWorkbench(runtime, thread("thread-b")),
  );

  await waitFor(() => expect(result.current.entries).toHaveLength(1));
  await act(async () => {
    await result.current.openFile("src/main.ts");
  });
  act(() => result.current.setDraft("const value = 2;\n"));

  let save: Promise<void>;
  act(() => {
    save = result.current.saveFile();
  });
  await waitFor(() =>
    expect(runtime.calls.some((call) => call.method === "file/write")).toBe(true),
  );
  act(() => result.current.setDraft("const value = 3;\n"));
  runtime.writeResult.resolve({
    file: fileContent("const value = 2;\n", "sha-after"),
  });
  await act(async () => {
    await save;
  });

  const write = runtime.calls.find((call) => call.method === "file/write");
  expect(write?.params).toEqual({
    threadId: "thread-b",
    path: "src/main.ts",
    content: "const value = 2;\n",
    expectedSha256: "sha-before",
  });
  expect(result.current.file?.content).toBe("const value = 2;\n");
  expect(result.current.draft).toBe("const value = 3;\n");
  expect(result.current.entriesTruncated).toBe(true);
  expect(runtime.fileListCount).toBeGreaterThanOrEqual(2);
});

it("passes exact mutation identities and retains the latest verification result", async () => {
  const runtime = new MutationRuntime();
  const { result } = renderHook(() =>
    useCodeWorkbench(runtime, thread("thread-b")),
  );

  await waitFor(() => expect(result.current.diffs).toHaveLength(1));
  await act(async () => {
    await result.current.discardChange(changedFile);
    await result.current.createWorktree();
    await result.current.removeWorktree(true);
  });
  let running!: Promise<void>;
  act(() => {
    running = result.current.runTest("turn-completed", "npm-test");
  });
  // Shown on its own button; files can be opened and saved meanwhile.
  expect(result.current.runningTest).toBe("npm-test");
  expect(result.current.loading).toBe(false);
  await act(async () => {
    await running;
  });
  expect(result.current.runningTest).toBeNull();

  expect(
    runtime.calls.find((call) => call.method === "git/discard")?.params,
  ).toEqual({
    threadId: "thread-b",
    path: "src/main.ts",
    expectedRevision: "diff-revision",
  });
  expect(
    runtime.calls.find((call) => call.method === "git/worktree/remove")?.params,
  ).toEqual({
    threadId: "thread-b",
    disposition: "clean",
    force: true,
    deleteBranch: false,
  });
  expect(runtime.calls.find((call) => call.method === "test/run")?.params).toEqual({
    threadId: "thread-b",
    turnId: "turn-completed",
    commandId: "npm-test",
    timeoutSeconds: 600,
  });
  expect(result.current.lastTestRun?.item.id).toBe("item-test");
  expect(result.current.lastTestRun?.stdout).toBe("passed\n");
});

/** A folder with one file, which others may change. */
function diskRuntime() {
  const disk = { content: "one" as string | null, refuseDiscard: false };
  const runtime = new MutationRuntime();
  const answer = runtime.request.bind(runtime);
  const refuse = (code: string, message: string) =>
    Object.assign(new Error(message), { code });
  runtime.request = (async (method: RpcMethod, params: never) => {
    if (method === "file/read") {
      if (disk.content === null) throw refuse("FILE_NOT_FOUND", "file not found");
      return { file: fileContent(disk.content, `sha-${disk.content}`) };
    }
    if (method === "file/write") {
      const { content, expectedSha256 } = params as MethodParams["file/write"];
      const now = disk.content === null ? null : `sha-${disk.content}`;
      if (expectedSha256 !== now) {
        throw refuse("FILE_CHANGED", "file changed since it was read");
      }
      disk.content = content;
      return { file: fileContent(content, `sha-${content}`) };
    }
    if (method === "git/discard" && disk.refuseDiscard) {
      throw refuse("CONFLICT", "the change is not what you saw");
    }
    return answer(method, params);
  }) as typeof runtime.request;
  return { disk, runtime };
}

async function openDiskFile() {
  const { disk, runtime } = diskRuntime();
  const { result } = renderHook(() =>
    useCodeWorkbench(runtime, thread("thread-b")),
  );
  await waitFor(() => expect(result.current.entries).toHaveLength(1));
  await act(() => result.current.openFile("src/main.ts"));
  return { disk, runtime, result };
}

it.each(["two", null])(
  "can replace a file that became %s while it was edited",
  async (meanwhile) => {
    const { disk, result } = await openDiskFile();
    act(() => result.current.setDraft("mine"));
    disk.content = meanwhile;

    await act(() => result.current.saveFile());
    expect(result.current).toMatchObject({ conflict: true, error: null, draft: "mine" });
    expect(disk.content).toBe(meanwhile);

    await act(() => result.current.saveFile(true));
    expect(disk.content).toBe("mine");
    expect(result.current).toMatchObject({ conflict: false, draft: "mine" });
  },
);

it("shows the open file as a discard left it, and keeps a draft", async () => {
  const { disk, result } = await openDiskFile();
  disk.content = "restored";
  await act(() => result.current.discardChange(changedFile));
  expect(result.current.draft).toBe("restored");

  act(() => result.current.setDraft("mine"));
  disk.content = "restored again";
  await act(() => result.current.discardChange(changedFile));
  expect(result.current.draft).toBe("mine");

  act(() => result.current.setDraft("restored"));
  disk.content = null;
  await act(() => result.current.discardChange(changedFile));
  expect(result.current.file).toBeNull();
});

it("reads the changes again when a discard is refused", async () => {
  const { disk, runtime, result } = await openDiskFile();
  disk.refuseDiscard = true;
  const reads = runtime.fileListCount;
  await act(() => result.current.discardChange(changedFile));
  expect(runtime.fileListCount).toBe(reads + 1);
  expect(result.current.error).toBe("the change is not what you saw");
  act(() => result.current.dismissError());
  expect(result.current.error).toBeNull();
});

it("tells of a folder that is listed in part, also after a refresh", async () => {
  const runtime = new MutationRuntime();
  const { result } = renderHook(() =>
    useCodeWorkbench(runtime, thread("thread-b")),
  );
  await waitFor(() => expect(result.current.entries).toHaveLength(1));
  await act(() => result.current.toggleFolder("src"));
  expect(result.current.folders.src).toMatchObject({ truncated: true });
  await act(() => result.current.refresh());
  expect(result.current.folders.src).toMatchObject({ truncated: true });
});

it("keeps a draft when the Session moves to another folder", async () => {
  const { runtime } = diskRuntime();
  const { result, rerender } = renderHook(
    ({ shown }) => useCodeWorkbench(runtime, shown),
    { initialProps: { shown: thread("thread-b") } },
  );
  await waitFor(() => expect(result.current.entries).toHaveLength(1));
  await act(() => result.current.openFile("src/main.ts"));
  act(() => result.current.setDraft("mine"));

  rerender({ shown: { ...thread("thread-b"), workspacePath: "/worktree" } });
  await waitFor(() => expect(result.current.loading).toBe(false));
  expect(result.current).toMatchObject({ file: { content: "one" }, draft: "mine" });

  rerender({ shown: thread("thread-c") });
  await waitFor(() => expect(result.current.loading).toBe(false));
  expect(result.current).toMatchObject({ file: null, draft: "" });
});

/** Two files that read the same; the answers to the held methods wait. */
async function openTwin() {
  const { disk, runtime } = diskRuntime();
  const held = new Map<RpcMethod, Promise<unknown>>();
  const answer = runtime.request.bind(runtime);
  runtime.request = (async (method: RpcMethod, params: never) => {
    const { path } = params as { path?: string };
    const result = await answer(method, params);
    await held.get(method);
    return method === "file/read" || method === "file/write"
      ? { file: { ...(result as MethodResults["file/read"]).file, path } }
      : result;
  }) as typeof runtime.request;
  const { result, rerender } = renderHook(
    ({ shown }) => useCodeWorkbench(runtime, shown),
    { initialProps: { shown: thread("thread-b") } },
  );
  await waitFor(() => expect(result.current.entries).toHaveLength(1));
  await act(() => result.current.openFile("a.txt"));
  const hold = (method: RpcMethod) => {
    const { promise, resolve } = deferred<void>();
    held.set(method, promise);
    return resolve;
  };
  return { disk, runtime, result, rerender, hold };
}

it("keeps what the user did while the folder was read", async () => {
  const { disk, result, hold } = await openTwin();
  // Another file with the same text, and a folder.
  let release = hold("git/diff");
  let read!: Promise<void>;
  await act(async () => {
    const opened = result.current.openFile("b.txt");
    read = result.current.refresh();
    await opened;
    await result.current.toggleFolder("src");
  });
  expect(result.current).toMatchObject({ loading: true, busy: null });
  await act(async () => {
    release();
    await read;
  });
  expect(result.current.file?.path).toBe("b.txt");
  expect(Object.keys(result.current.folders)).toEqual(["src"]);

  // A save, and the text typed back while it is under way.
  act(() => result.current.setDraft("two"));
  release = hold("file/write");
  let save!: Promise<void>;
  act(() => {
    save = result.current.saveFile();
  });
  act(() => result.current.setDraft("one"));
  await act(() => result.current.refresh());
  expect(result.current).toMatchObject({ draft: "one", busy: "changing" });
  await act(async () => {
    release();
    await save;
  });
  expect(disk.content).toBe("two");
  expect(result.current).toMatchObject({
    file: { content: "two" },
    draft: "one",
    busy: null,
  });
});

it("reads the folder once more after a reading, not beside it", async () => {
  const { disk, runtime, result, hold } = await openTwin();
  const readings = () =>
    runtime.calls.filter(({ method }) => method === "git/diff").length;
  const before = readings();
  const release = hold("git/diff");
  act(() => void result.current.refresh());
  for (const text of ["two", "three"]) {
    act(() => result.current.setDraft(text));
    act(() => void result.current.saveFile());
    await waitFor(() => expect(result.current.file?.content).toBe(text));
  }
  disk.content = null;
  await act(async () => void (await result.current.openFile("gone.txt")));
  disk.content = "by others";
  expect(readings()).toBe(before + 1);

  await act(async () => release());
  await waitFor(() => expect(result.current.loading).toBe(false));
  expect(readings()).toBe(before + 2);
  expect(result.current).toMatchObject({
    file: { path: "a.txt" },
    draft: "by others",
    error: "file not found",
  });
});

it("takes the answer of a save after another file could not be opened", async () => {
  const { disk, result, hold } = await openTwin();
  act(() => result.current.setDraft("two"));
  const release = hold("file/write");
  let save!: Promise<void>;
  await act(async () => {
    save = result.current.saveFile();
  });
  disk.content = null;
  await act(async () => void (await result.current.openFile("gone.txt")));
  disk.content = "two";
  // Not to be saved a second time over the text it replaces.
  expect(result.current).toMatchObject({ draft: "two", busy: "changing" });
  await act(async () => {
    release();
    await save;
  });
  expect(result.current).toMatchObject({
    file: { path: "a.txt", content: "two" },
    busy: null,
    error: "file not found",
  });
  act(() => result.current.setDraft("three"));
  await act(() => result.current.saveFile());
  expect(result.current.conflict).toBe(false);
  expect(disk.content).toBe("three");
});

it.each(["discardChange", "removeWorktree"] as const)(
  "leaves the next Session alone when %s is refused late",
  async (method) => {
    const runtime = new MutationRuntime();
    const answer = runtime.request.bind(runtime);
    const late = deferred<void>();
    runtime.request = (async (name: RpcMethod, params: never) => {
      if (name !== "git/discard" && name !== "git/worktree/remove") {
        return answer(name, params);
      }
      await late.promise;
      throw new Error("refused");
    }) as typeof runtime.request;
    const { result, rerender } = renderHook(
      ({ shown }) => useCodeWorkbench(runtime, shown),
      { initialProps: { shown: thread("thread-a") } },
    );
    await waitFor(() => expect(result.current.loading).toBe(false));
    const before = result.current;
    let refused!: Promise<void>;
    act(() => {
      refused =
        method === "discardChange"
          ? before.discardChange(changedFile)
          : before.removeWorktree();
    });
    rerender({ shown: thread("thread-b") });
    await waitFor(() => expect(result.current.loading).toBe(false));
    await act(async () => {
      late.resolve();
      await refused;
      // Its question was answered only now.
      await before.openFile("src/main.ts");
    });
    expect(result.current).toMatchObject({ loading: false, error: null, file: null });
  },
);
