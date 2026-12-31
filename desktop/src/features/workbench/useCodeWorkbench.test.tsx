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
