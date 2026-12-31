import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import type {
  FileContent,
  FileDiff,
  FileEntry,
  GitStatus,
  MethodResults,
  TestCommand,
  Thread,
} from "../../generated/app-server";
import type { BridgeError, ClientRuntime } from "../../rpc/contracts";

function errorMessage(error: unknown): string {
  if (typeof error === "object" && error !== null && "message" in error) {
    return String((error as BridgeError).message);
  }
  return error instanceof Error ? error.message : String(error);
}

function errorCode(error: unknown): string | undefined {
  return (error as Partial<BridgeError> | null)?.code;
}

const READ_LIMIT = 128 * 1024;

interface CodeWorkbenchState {
  /** The top level of the workspace. */
  entries: FileEntry[];
  /** What stands in each folder that is open. */
  folders: Record<string, FileEntry[]>;
  entriesTruncated: boolean;
  git: GitStatus | null;
  diffs: FileDiff[];
  tests: TestCommand[];
  lastTestRun: MethodResults["test/run"] | null;
  /** The command that runs now; it may take minutes, and nothing waits for it. */
  runningTest: string | null;
  file: FileContent | null;
  draft: string;
  /** The open file changed on disk after it was read, so a save was refused. */
  conflict: boolean;
  loading: boolean;
  error: string | null;
  gitError: string | null;
  testError: string | null;
}

export interface CodeWorkbenchController extends CodeWorkbenchState {
  refresh(): Promise<void>;
  toggleFolder(path: string): Promise<void>;
  openFile(path: string): Promise<void>;
  setDraft(value: string): void;
  /** With `overwrite`, whatever is on disk by now is replaced. */
  saveFile(overwrite?: boolean): Promise<void>;
  runTest(turnId: string, commandId: string): Promise<void>;
  discardChange(file: FileDiff): Promise<void>;
  createWorktree(): Promise<void>;
  removeWorktree(force?: boolean): Promise<void>;
  dismissError(): void;
}

const initialState: CodeWorkbenchState = {
  entries: [],
  folders: {},
  entriesTruncated: false,
  git: null,
  diffs: [],
  tests: [],
  lastTestRun: null,
  runningTest: null,
  file: null,
  draft: "",
  conflict: false,
  loading: false,
  error: null,
  gitError: null,
  testError: null,
};

export function useCodeWorkbench(
  runtime: ClientRuntime,
  thread: Thread | null,
): CodeWorkbenchController {
  const [state, setState] = useState(initialState);
  const threadId = thread?.id ?? null;
  const workspacePath = thread?.workspacePath ?? null;
  const activeThreadId = useRef<string | null>(threadId);
  const refreshGeneration = useRef(0);
  const fileGeneration = useRef(0);
  activeThreadId.current = threadId;
  const openFolders = useRef<string[]>([]);
  openFolders.current = Object.keys(state.folders);
  const latest = useRef(state);
  latest.current = state;

  const refresh = useCallback(async () => {
    const generation = ++refreshGeneration.current;
    if (!threadId) {
      setState(initialState);
      return;
    }
    setState((current) => ({
      ...current,
      loading: true,
      error: null,
      gitError: null,
      testError: null,
    }));
    const { file: open, draft } = latest.current;
    const fileVersion = fileGeneration.current;
    const list = (path: string) =>
      runtime.request("file/list", { threadId, path, depth: 1 });
    const [files, folders, git, diffs, tests, read] = await Promise.allSettled([
      list(""),
      Promise.all(
        openFolders.current.map((path) =>
          list(path).then(
            (result): [string, FileEntry[]][] => [[path, result.entries]],
            // It is gone.
            () => [],
          ),
        ),
      ),
      runtime.request("git/status", { threadId }),
      runtime.request("git/diff", { threadId, scope: "all" }),
      runtime.request("test/discover", { threadId }),
      open && draft === open.content
        ? runtime.request("file/read", {
            threadId,
            path: open.path,
            maxBytes: READ_LIMIT,
          })
        : null,
    ]);
    if (
      generation !== refreshGeneration.current ||
      activeThreadId.current !== threadId
    ) {
      return;
    }
    // The open file as it is now, or none if it is gone. A draft stays.
    let shown: Partial<CodeWorkbenchState> = {};
    if (read.status === "fulfilled" && read.value) {
      const { file } = read.value;
      shown = { file, draft: file.content, conflict: false };
    } else if (
      read.status === "rejected" &&
      errorCode(read.reason) === "FILE_NOT_FOUND"
    ) {
      shown = { file: null, draft: "", conflict: false };
    }
    if (fileVersion !== fileGeneration.current) shown = {};
    setState((current) => ({
      ...current,
      ...(current.draft === draft ? shown : {}),
      entries: files.status === "fulfilled" ? files.value.entries : [],
      folders:
        folders.status === "fulfilled"
          ? Object.fromEntries(folders.value.flat())
          : {},
      entriesTruncated:
        files.status === "fulfilled" ? files.value.truncated : false,
      git: git.status === "fulfilled" ? git.value.status : null,
      diffs: diffs.status === "fulfilled" ? diffs.value.files : [],
      tests: tests.status === "fulfilled" ? tests.value.commands : [],
      loading: false,
      // Or what went wrong meanwhile, such as opening a file that is gone.
      error: files.status === "rejected" ? errorMessage(files.reason) : current.error,
      gitError:
        git.status === "rejected"
            ? errorMessage(git.reason)
          : diffs.status === "rejected"
            ? errorMessage(diffs.reason)
            : null,
      testError:
        tests.status === "rejected" ? errorMessage(tests.reason) : null,
    }));
  }, [runtime, threadId]);

  const shownThreadId = useRef(threadId);
  useEffect(() => {
    // The same Session in another folder keeps its draft: a save there still
    // checks what it replaces.
    const { file, draft } = latest.current;
    const keep =
      shownThreadId.current === threadId &&
      file !== null &&
      draft !== file.content;
    shownThreadId.current = threadId;
    latest.current = keep ? { ...initialState, file, draft } : initialState;
    setState(latest.current);
    fileGeneration.current += 1;
    void refresh();
  }, [refresh, threadId, workspacePath]);

  const toggleFolder = useCallback(
    async (path: string) => {
      if (!threadId) return;
      if (openFolders.current.includes(path)) {
        setState((current) => {
          const folders = { ...current.folders };
          delete folders[path];
          return { ...current, folders };
        });
        return;
      }
      try {
        const result = await runtime.request("file/list", { threadId, path, depth: 1 });
        if (activeThreadId.current !== threadId) return;
        setState((current) => ({
          ...current,
          folders: { ...current.folders, [path]: result.entries },
        }));
      } catch (error) {
        if (activeThreadId.current !== threadId) return;
        setState((current) => ({ ...current, error: errorMessage(error) }));
      }
    },
    [runtime, threadId],
  );

  const openFile = useCallback(
    async (path: string) => {
      if (!threadId) return;
      const generation = ++fileGeneration.current;
      setState((current) => ({ ...current, loading: true, error: null }));
      try {
        const result = await runtime.request("file/read", {
          threadId,
          path,
          maxBytes: READ_LIMIT,
        });
        if (
          generation !== fileGeneration.current ||
          activeThreadId.current !== threadId
        ) {
          return;
        }
        setState((current) => ({
          ...current,
          file: result.file,
          draft: result.file.content,
          conflict: false,
          loading: false,
        }));
      } catch (error) {
        if (
          generation !== fileGeneration.current ||
          activeThreadId.current !== threadId
        ) {
          return;
        }
        setState((current) => ({
          ...current,
          loading: false,
          error: errorMessage(error),
        }));
      }
    },
    [runtime, threadId],
  );

  const saveFile = useCallback(async (overwrite = false) => {
    if (!threadId || !state.file || state.file.truncated) return;
    const generation = ++fileGeneration.current;
    const filePath = state.file.path;
    const savedDraft = state.draft;
    setState((current) => ({
      ...current,
      loading: true,
      conflict: false,
      error: null,
    }));
    try {
      const result = await runtime.request("file/write", {
        threadId,
        path: filePath,
        content: savedDraft,
        // Read again, so a change after this one is still refused.
        expectedSha256: overwrite
          ? await runtime
              .request("file/read", { threadId, path: filePath, maxBytes: READ_LIMIT })
              .then((current) => current.file.sha256)
              .catch((error: unknown) => {
                if (errorCode(error) === "FILE_NOT_FOUND") return null;
                throw error;
              })
          : state.file.sha256,
      });
      if (
        generation !== fileGeneration.current ||
        activeThreadId.current !== threadId
      ) {
        return;
      }
      setState((current) => ({
        ...current,
        file: result.file,
        draft:
          current.draft === savedDraft ? result.file.content : current.draft,
        loading: false,
      }));
      await refresh();
    } catch (error) {
      if (
        generation !== fileGeneration.current ||
        activeThreadId.current !== threadId
      ) {
        return;
      }
      const conflict = errorCode(error) === "FILE_CHANGED";
      setState((current) => ({
        ...current,
        loading: false,
        conflict,
        error: conflict ? null : errorMessage(error),
      }));
    }
  }, [refresh, runtime, state.draft, state.file, threadId]);

  const runTest = useCallback(
    async (turnId: string, commandId: string) => {
      if (!threadId) return;
      setState((current) => ({
        ...current,
        runningTest: commandId,
        testError: null,
      }));
      try {
        const result = await runtime.request("test/run", {
          threadId,
          turnId,
          commandId,
          timeoutSeconds: 600,
        });
        if (activeThreadId.current !== threadId) return;
        setState((current) => ({
          ...current,
          lastTestRun: result,
          runningTest: null,
          testError: null,
        }));
        await refresh();
      } catch (error) {
        if (activeThreadId.current !== threadId) return;
        setState((current) => ({
          ...current,
          runningTest: null,
          testError: errorMessage(error),
        }));
      }
    },
    [refresh, runtime, threadId],
  );

  const discardChange = useCallback(
    async (file: FileDiff) => {
      if (!threadId) return;
      setState((current) => ({ ...current, loading: true, error: null }));
      try {
        await runtime.request("git/discard", {
          threadId,
          path: file.path,
          expectedRevision: file.revision,
        });
        if (activeThreadId.current !== threadId) return;
        setState((current) => ({ ...current, loading: false }));
        await refresh();
      } catch (error) {
        // Refused because the file changed meanwhile: show what it is now.
        await refresh();
        if (activeThreadId.current !== threadId) return;
        setState((current) => ({
          ...current,
          loading: false,
          error: errorMessage(error),
        }));
      }
    },
    [refresh, runtime, threadId],
  );

  const createWorktree = useCallback(async () => {
    if (!threadId) return;
    setState((current) => ({ ...current, loading: true, error: null }));
    try {
      await runtime.request("git/worktree/create", { threadId });
      if (activeThreadId.current !== threadId) return;
      setState((current) => ({ ...current, loading: false }));
      await refresh();
    } catch (error) {
      if (activeThreadId.current !== threadId) return;
      setState((current) => ({
        ...current,
        loading: false,
        error: errorMessage(error),
      }));
    }
  }, [refresh, runtime, threadId]);

  const removeWorktree = useCallback(
    async (force = false) => {
      if (!threadId) return;
      setState((current) => ({ ...current, loading: true, error: null }));
      try {
        await runtime.request("git/worktree/remove", {
          threadId,
          disposition: "clean",
          force,
          deleteBranch: false,
        });
        if (activeThreadId.current !== threadId) return;
        setState((current) => ({ ...current, loading: false }));
        await refresh();
      } catch (error) {
        if (activeThreadId.current !== threadId) return;
        setState((current) => ({
          ...current,
          loading: false,
          error: errorMessage(error),
        }));
      }
    },
    [refresh, runtime, threadId],
  );

  return useMemo(
    () => ({
      ...state,
      refresh,
      toggleFolder,
      openFile,
      setDraft: (draft: string) => setState((current) => ({ ...current, draft })),
      saveFile,
      runTest,
      discardChange,
      createWorktree,
      removeWorktree,
      dismissError: () => setState((current) => ({ ...current, error: null })),
    }),
    [
      createWorktree,
      discardChange,
      openFile,
      refresh,
      removeWorktree,
      runTest,
      saveFile,
      state,
      toggleFolder,
    ],
  );
}
