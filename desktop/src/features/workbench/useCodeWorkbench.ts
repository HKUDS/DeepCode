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
  folders: Record<string, MethodResults["file/list"]>;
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
  opening: boolean;
  /** The save, discard or worktree change under way. Opening another file or
   * Session takes it away, and its answer then leaves the panel as it is. */
  changing: symbol | null;
  error: string | null;
  /** The file that `error` says is not text; it can still be downloaded. */
  notText: { path: string; error: string } | null;
  gitError: string | null;
  testError: string | null;
}

export interface CodeWorkbenchController extends CodeWorkbenchState {
  /** The folder is being read, or `busy`. */
  loading: boolean;
  /** Another file is being opened; or the open one is being saved, a change
   * discarded, a worktree made or removed. Reading the folder is not in it:
   * that may take seconds, and the open file can be saved meanwhile. */
  busy: "opening" | "changing" | null;
  refresh(): Promise<void>;
  toggleFolder(path: string): Promise<void>;
  /** Whether the file is the one shown now. */
  openFile(path: string): Promise<boolean>;
  /** Null where files cannot be downloaded. */
  downloadFile: ((path: string) => Promise<void>) | null;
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
  opening: false,
  changing: null,
  error: null,
  notText: null,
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
  const reading = useRef(false);
  const readAgain = useRef(false);
  const fileGeneration = useRef(0);
  activeThreadId.current = threadId;
  const openFolders = useRef<string[]>([]);
  openFolders.current = Object.keys(state.folders);
  const latest = useRef(state);
  latest.current = state;

  /** The next reading does not wait for the `first` of a Session: it is asked
   * for a moment later, when the history is in. */
  const readFolder = useCallback(async (first = false) => {
    if (!threadId || activeThreadId.current !== threadId) return;
    // One after another: in a large project each takes the service seconds,
    // and a few at once hold up every other request, of other windows too.
    if (reading.current) {
      readAgain.current = true;
      return;
    }
    const generation = ++refreshGeneration.current;
    reading.current = !first;
    readAgain.current = false;
    setState((current) => ({ ...current, loading: true }));
    const { file: open, draft, folders: unfolded } = latest.current;
    const list = (path: string) =>
      runtime.request("file/list", { threadId, path, depth: 1 });
    const [files, folders, git, diffs, tests, read] = await Promise.allSettled([
      list(""),
      Promise.all(
        openFolders.current.map((path) =>
          list(path).then(
            (result): [string, MethodResults["file/list"]][] => [[path, result]],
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
    reading.current = false;
    // If another follows, a failure is told only when that one fails as well.
    const again = readAgain.current;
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
    setState((current) => ({
      ...current,
      ...(current.file === open &&
      current.draft === draft &&
      !current.opening &&
      !current.changing
        ? shown
        : {}),
      entries: files.status === "fulfilled" ? files.value.entries : [],
      // One opened or closed meanwhile stays so.
      folders:
        current.folders !== unfolded
          ? current.folders
          : folders.status === "fulfilled"
            ? Object.fromEntries(folders.value.flat())
            : {},
      entriesTruncated:
        files.status === "fulfilled" ? files.value.truncated : false,
      git: git.status === "fulfilled" ? git.value.status : null,
      diffs: diffs.status === "fulfilled" ? diffs.value.files : [],
      tests: tests.status === "fulfilled" ? tests.value.commands : [],
      loading: again,
      // Or what went wrong meanwhile, such as opening a file that is gone.
      error:
        files.status === "rejected" && !again
          ? errorMessage(files.reason)
          : current.error,
      gitError:
        git.status === "rejected"
            ? errorMessage(git.reason)
          : diffs.status === "rejected"
            ? errorMessage(diffs.reason)
            : null,
      testError:
        tests.status === "rejected" && !again
          ? errorMessage(tests.reason)
          : current.testError,
    }));
  }, [runtime, threadId]);

  const refresh = useCallback(async () => {
    setState((current) => ({
      ...current,
      error: null,
      gitError: null,
      testError: null,
    }));
    await readFolder();
  }, [readFolder]);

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
    reading.current = false;
    void readFolder(true);
  }, [readFolder, threadId, workspacePath]);

  // After a render, so it starts from the file and folders just read.
  useEffect(() => {
    if (readAgain.current && !reading.current) void readFolder();
  });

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
          folders: { ...current.folders, [path]: result },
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
      // The question before it may be answered after the Session has changed.
      if (!threadId || activeThreadId.current !== threadId) return false;
      const generation = ++fileGeneration.current;
      setState((current) => ({ ...current, opening: true, error: null }));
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
          return false;
        }
        setState((current) => ({
          ...current,
          file: result.file,
          draft: result.file.content,
          conflict: false,
          opening: false,
          changing: null,
        }));
        return true;
      } catch (error) {
        if (
          generation !== fileGeneration.current ||
          activeThreadId.current !== threadId
        ) {
          return false;
        }
        const message = errorMessage(error);
        setState((current) => ({
          ...current,
          opening: false,
          error: message,
          notText:
            errorCode(error) === "BINARY_FILE" ? { path, error: message } : null,
        }));
        return false;
      }
    },
    [runtime, threadId],
  );

  const downloadFile = useMemo(() => {
    if (!runtime.downloadFile || !threadId) return null;
    return async (path: string) => {
      setState((current) => ({ ...current, error: null }));
      try {
        await runtime.downloadFile!(threadId, path);
      } catch (error) {
        if (activeThreadId.current !== threadId) return;
        setState((current) => ({ ...current, error: errorMessage(error) }));
      }
    };
  }, [runtime, threadId]);

  const saveFile = useCallback(async (overwrite = false) => {
    if (!threadId || !state.file || state.file.truncated) return;
    const change = Symbol();
    const filePath = state.file.path;
    const savedDraft = state.draft;
    setState((current) => ({
      ...current,
      changing: change,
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
      setState((current) =>
        current.changing === change
          ? {
              ...current,
              file: result.file,
              draft:
                current.draft === savedDraft
                  ? result.file.content
                  : current.draft,
              changing: null,
            }
          : current,
      );
      await readFolder();
    } catch (error) {
      const conflict = errorCode(error) === "FILE_CHANGED";
      setState((current) =>
        current.changing === change
          ? {
              ...current,
              changing: null,
              conflict,
              error: conflict ? null : errorMessage(error),
            }
          : current,
      );
    }
  }, [readFolder, runtime, state.draft, state.file, threadId]);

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

  const changeFolder = useCallback(
    async (request: (threadId: string) => Promise<unknown>) => {
      if (!threadId || activeThreadId.current !== threadId) return;
      const change = Symbol();
      setState((current) => ({ ...current, changing: change, error: null }));
      const refused = await request(threadId).then(() => null, errorMessage);
      if (activeThreadId.current !== threadId) return;
      setState((current) => ({
        ...current,
        changing: current.changing === change ? null : current.changing,
        error: refused ?? current.error,
      }));
      // Also when refused: something changed meanwhile, so show what it is now.
      await readFolder();
    },
    [readFolder, threadId],
  );

  const discardChange = useCallback(
    (file: FileDiff) =>
      changeFolder((threadId) =>
        runtime.request("git/discard", {
          threadId,
          path: file.path,
          expectedRevision: file.revision,
        }),
      ),
    [changeFolder, runtime],
  );

  const createWorktree = useCallback(
    () =>
      changeFolder((threadId) =>
        runtime.request("git/worktree/create", { threadId }),
      ),
    [changeFolder, runtime],
  );

  const removeWorktree = useCallback(
    (force = false) =>
      changeFolder((threadId) =>
        runtime.request("git/worktree/remove", {
          threadId,
          disposition: "clean",
          force,
          deleteBranch: false,
        }),
      ),
    [changeFolder, runtime],
  );

  return useMemo(
    () => ({
      ...state,
      loading: state.loading || state.opening || state.changing !== null,
      busy: state.opening ? "opening" : state.changing ? "changing" : null,
      refresh,
      toggleFolder,
      openFile,
      downloadFile,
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
      downloadFile,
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
