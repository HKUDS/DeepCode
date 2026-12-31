import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useReducer,
  useRef,
} from "react";
import { useTranslation } from "react-i18next";

import type {
  ApprovalDecision,
  ConfigScope,
  Event,
  ExecutionAccessPreset,
  GoalCheck,
  GoalChecksConfirmParams,
  GoalSetParams,
  JsonObject,
  Project,
  Rewind,
  SettingsSnapshot,
  Thread,
  ThreadMode,
  Turn,
  TurnStartParams,
  WorkflowStartParams,
} from "../generated/app-server";
import { confirmAction } from "../platform/confirmAction";
import type {
  AnyRpcNotification,
  BridgeError,
  ClientRuntime,
  SidecarStatus,
} from "../rpc/contracts";
import {
  latestExecutingTurn,
  sendInteractiveTurn,
  type InteractiveDelivery,
} from "./interactiveTurnRouter";
import { ThreadEventStream } from "./threadEventStream";
import {
  initialWorkspaceState,
  rewoundTurns,
  workspaceReducer,
  type WorkspaceState,
} from "./workspaceState";
import { fileName } from "../features/execution/contextFiles";
import {
  forgetPromptDraft,
  returnToDraft,
  takeOutOfDraft,
} from "../features/execution/usePromptDraft";
import { goalPrompt } from "../features/thread/conversationModel";
import {
  hasAddress,
  rememberedProject,
  rememberedSession,
  rememberSession,
} from "./sessionAddress";
import { isBlankSession, UNTITLED_PAPER, UNTITLED_SESSION } from "./sessionTitle";

function normalizeError(error: unknown): BridgeError {
  if (typeof error === "object" && error !== null && "message" in error) {
    const candidate = error as Partial<BridgeError>;
    return {
      code: candidate.code ?? "DESKTOP_ERROR",
      message: String(candidate.message),
      retryable: candidate.retryable === true,
      data: candidate.data,
    };
  }
  return {
    code: "DESKTOP_ERROR",
    message: error instanceof Error ? error.message : String(error),
    retryable: false,
  };
}

function isEvent(value: unknown): value is Event {
  return (
    typeof value === "object" &&
    value !== null &&
    "sequence" in value &&
    Number.isSafeInteger((value as { sequence?: unknown }).sequence) &&
    (value as { sequence: number }).sequence > 0
  );
}

function titleFromPrompt(prompt: string): string {
  const line = (prompt.trim().split(/\r?\n/, 1)[0] ?? "").trim();
  return line.length > 60 ? `${line.slice(0, 59).trimEnd()}…` : line;
}

export interface GoalDefinitionInput {
  objective: string;
  tokenBudget: number | null;
  /** Active time the Goal may use; left out to keep the current limit. */
  timeBudgetSeconds?: number | null;
  skillIds: string[];
  resume?: boolean;
}

type ProjectChange = Partial<Pick<Project, "displayName" | "trustState">>;

export interface Rewound {
  rewind: Rewind;
  /** The message it went back to before. */
  turn: Turn;
}

export interface WorkspaceController {
  state: WorkspaceState;
  selectedProject: Project | null;
  selectedThread: Thread | null;
  /** False when no folder was chosen, or it could not be opened. */
  openProject(): Promise<boolean>;
  selectProject(projectId: string): Promise<void>;
  updateProject(projectId: string, change: ProjectChange): Promise<void>;
  removeProject(projectId: string): Promise<void>;
  createThread(mode?: ThreadMode, title?: string): Promise<Thread | undefined>;
  /** The fork, unless the window was sent elsewhere meanwhile. */
  forkThread(): Promise<Thread | undefined>;
  selectThread(threadId: string): Promise<void>;
  renameThread(threadId: string, title: string): Promise<void>;
  archiveThread(threadId: string): Promise<void>;
  /** Bring an archived Session back into the list. */
  restoreThread(threadId: string): Promise<void>;
  /** The same for the Session on the page; a failure is shown there. */
  reopenThread(): Promise<void>;
  /** False when it was not deleted (the error is already shown). */
  deleteThread(threadId: string): Promise<boolean>;
  registerThread(thread: Thread): void;
  setThreadModel(model: string | null): Promise<void>;
  setThreadExecution(
    connectionId: string | null,
    model: string | null,
    reasoningEffort: string | null,
    contextWindow: number | null,
  ): Promise<void>;
  setAccessPreset(preset: ExecutionAccessPreset | null): Promise<boolean>;
  refreshSettings(): Promise<void>;
  /** False when the write failed (the error is already shown). */
  updateSettings(
    patch: JsonObject,
    scope?: ConfigScope,
    riskAcknowledged?: boolean,
  ): Promise<boolean>;
  /** False when the Goal was not set (the error is already shown). */
  setGoal(input: GoalDefinitionInput): Promise<boolean>;
  pauseGoal(): Promise<void>;
  resumeGoal(): Promise<void>;
  continueGoal(): Promise<void>;
  clearGoal(): Promise<void>;
  /** Use these checks for the Goal; an empty list removes them. */
  confirmGoalChecks(checks: GoalCheck[]): Promise<void>;
  dismissGoalChecks(): Promise<void>;
  sendTurn(
    prompt: string,
    skillIds?: string[],
  ): Promise<InteractiveDelivery | null>;
  queueTurn(prompt: string, skillIds?: string[]): Promise<boolean>;
  retryTurn(turnId: string): Promise<void>;
  /** What the model sees of the Session. False when it stayed as it was (the
   * error is already shown). */
  changeContext(change: "clear" | "compact"): Promise<boolean>;
  /** The conversation was taken back, and nothing was said since. */
  rewound: Rewound | null;
  /** The service took it back, as asked from this window. */
  showRewind(threadId: string, rewind: Rewind): void;
  /** The files that did not come back, because they changed since; null when
   * it failed (the error is already shown). */
  undoRewind(): Promise<string[] | null>;
  interruptTurn(turnId: string): Promise<void>;
  pickWorkflowFile(): Promise<string | null>;
  startWorkflow(
    sourceType: WorkflowStartParams["sourceType"],
    source: string,
    options: NonNullable<WorkflowStartParams["options"]>,
  ): Promise<void>;
  retryWorkflow(workflowRunId: string): Promise<void>;
  respondToWorkflow(
    workflowRunId: string,
    interactionId: string,
    action: "approve" | "modify" | "cancel",
    feedback?: string,
  ): Promise<void>;
  interrupt(): Promise<void>;
  respondToApproval(approvalId: string, decision: ApprovalDecision): Promise<void>;
  selectItem(itemId: string | null): void;
  restartRuntime(): Promise<void>;
  dismissError(): void;
}

/** The state with the conversation as it counts now: without the Turns that
 * were taken back. */
function useConversation(whole: WorkspaceState): WorkspaceState {
  const { turns, items, approvals, workflows, artifacts, contextChanges } = whole;
  const gone = useMemo(() => rewoundTurns(whole.rewinds), [whole.rewinds]);
  const left = useMemo(() => {
    const stays = ({ turnId }: { turnId?: string | null }) =>
      !turnId || !gone.has(turnId);
    return {
      turns: turns.filter((turn) => !gone.has(turn.id)),
      items: items.filter(stays),
      approvals: approvals.filter(stays),
      workflows: workflows.filter(stays),
      artifacts: artifacts.filter(stays),
      contextChanges: contextChanges.filter(stays),
    };
  }, [approvals, artifacts, contextChanges, gone, items, turns, workflows]);
  return useMemo(
    () =>
      gone.size
        ? {
            ...whole,
            ...left,
            contextUse:
              whole.contextUse && gone.has(whole.contextUse.turnId)
                ? null
                : whole.contextUse,
            // What finished it was taken back, so there is work left again.
            ...(whole.goal && gone.has(whole.goalOutcome?.decidedByTurnId ?? "")
              ? {
                  goal: { ...whole.goal, status: "paused" as const },
                  goalOutcome: null,
                  goalReviews: [],
                }
              : null),
          }
        : whole,
    [gone, left, whole],
  );
}

export function useWorkspaceController(runtime: ClientRuntime): WorkspaceController {
  const { t } = useTranslation();
  const [whole, dispatch] = useReducer(workspaceReducer, initialWorkspaceState);
  const state = useConversation(whole);
  const selectedThreadRef = useRef<string | null>(null);
  const loadedRuntimeRef = useRef(false);
  const eventStreamRef = useRef<ThreadEventStream | null>(null);
  // What this window shows, for work that outlives the render it began in.
  const shownRef = useRef(state);
  useEffect(() => {
    shownRef.current = state;
  });
  // Every move to another Session or Project counts one up: the last click
  // wins, and a move that is still loading then stops where it is.
  const moveRef = useRef(0);
  /** Tells whether the window was sent somewhere since this call. */
  const watchMoves = useCallback(() => {
    const move = moveRef.current;
    return () => move !== moveRef.current;
  }, []);
  const beginMove = useCallback(() => {
    moveRef.current += 1;
    return watchMoves();
  }, [watchMoves]);
  // Blank Sessions made in this window, and the Session it landed on without
  // anyone choosing it: that one may be blank and in use in another window.
  const madeHereRef = useRef(new Set<string>());
  const landedOnRef = useRef<string | null>(null);

  const reportError = useCallback((error: unknown, sentTo?: string) => {
    dispatch({ type: "error", error: normalizeError(error), sentTo });
  }, []);

  const replayThread = useCallback(
    async (threadId: string) => {
      if (selectedThreadRef.current !== threadId) return;
      eventStreamRef.current?.stop();
      dispatch({ type: "trace-reset" });
      const stream = new ThreadEventStream(
        runtime,
        threadId,
        (event) => {
          if (selectedThreadRef.current === threadId) {
            dispatch({ type: "event", event });
          }
        },
        reportError,
        () => {
          if (selectedThreadRef.current === threadId) {
            dispatch({ type: "history-loaded" });
            dispatch({ type: "live-stale" });
          }
        },
      );
      eventStreamRef.current = stream;
      await stream.recover();
    },
    [reportError, runtime],
  );

  // The config file as last read, known before the page has drawn it.
  const configRevisionRef = useRef<string | undefined>(undefined);
  const showSettings = useCallback(
    (settings: SettingsSnapshot, projectId: string | null) => {
      configRevisionRef.current = settings.configRevision;
      dispatch({ type: "settings", settings, projectId });
    },
    [],
  );

  const loadSettings = useCallback(
    async (projectId: string | null) => {
      const result = await runtime.request("settings/read", {
        ...(projectId ? { projectId } : {}),
      });
      showSettings(result.settings, projectId);
    },
    [runtime, showSettings],
  );

  const loadGoal = useCallback(
    async (threadId: string) => {
      const result = await runtime.request("thread/goal/get", { threadId });
      dispatch({
        type: "goal",
        threadId,
        goal: result.goal,
        outcome: result.outcome,
        reviews: result.reviews ?? [],
      });
    },
    [runtime],
  );

  /** thread/resume; a Session whose file can't be read is shown as such. */
  const resumeThread = useCallback(
    async (
      threadId: string,
      overtaken: () => boolean,
    ): Promise<Thread | null> => {
      try {
        const { thread } = await runtime.request("thread/resume", {
          sessionId: threadId,
        });
        if (!overtaken()) dispatch({ type: "thread-unreadable", threadId: null });
        return thread;
      } catch (error) {
        if (normalizeError(error).code !== "THREAD_UNREADABLE") throw error;
        if (overtaken()) return null;
        eventStreamRef.current?.stop();
        dispatch({ type: "trace-reset" });
        dispatch({ type: "thread-unreadable", threadId });
        return null;
      }
    },
    [runtime],
  );

  /** A Session was deleted, but not from here: nothing of it stays. The address
   * does, so that a reload says it again instead of opening another Session. */
  const dropDeleted = useCallback((threadId: string) => {
    forgetPromptDraft(threadId);
    if (threadId === selectedThreadRef.current) {
      selectedThreadRef.current = null;
      eventStreamRef.current?.stop();
    }
    dispatch({ type: "thread-remove", threadId, elsewhere: true });
  }, []);

  const loadThreads = useCallback(
    async (
      projectId: string,
      preferredThreadId?: string | null,
      /** Given when the window opens what its address names, in any of them. */
      projects: readonly Project[] | null = null,
      overtaken = beginMove(),
    ) => {
      const result = await runtime.request("thread/list", {
        includeArchived: false,
        limit: 500,
      });
      const listed = result.threads.find(
        (thread) =>
          thread.id === preferredThreadId &&
          (projects !== null || thread.projectId === projectId),
      );
      // The Session in this window's address may have been archived. It is read
      // before the page changes, so that what is being edited beside it stays.
      let unlisted: Thread | null = null;
      if (
        !listed &&
        preferredThreadId &&
        projects &&
        hasAddress() &&
        !overtaken()
      ) {
        try {
          unlisted = await resumeThread(preferredThreadId, overtaken);
          // Taken off the list with its project.
          if (!projects.some(({ id }) => id === unlisted?.projectId)) unlisted = null;
        } catch (error) {
          const { code, retryable } = normalizeError(error);
          const deleted = code === "THREAD_NOT_FOUND";
          const onPage = preferredThreadId === selectedThreadRef.current;
          // The page keeps what it shows; an address of something else that
          // cannot be shown does not keep the window from opening a Session.
          if (retryable || (onPage && !deleted)) throw error;
          if (deleted && (onPage || !overtaken())) {
            // The page says so, and opens no other one.
            selectedThreadRef.current = preferredThreadId;
            dispatch({ type: "select-thread", threadId: preferredThreadId });
            dropDeleted(preferredThreadId);
            dispatch({
              type: "threads",
              threads: result.threads,
              selectedThreadId: null,
            });
            return;
          }
        }
      }
      if (overtaken()) {
        dispatch({ type: "threads", threads: result.threads });
        return;
      }
      const preferred = listed ?? unlisted;
      const selectedThread =
        preferred ?? result.threads.find((thread) => thread.projectId === projectId) ?? null;
      const selected = selectedThread?.id ?? null;
      dispatch({ type: "threads", threads: result.threads, selectedThreadId: selected });
      if (selectedThread && selectedThread.projectId !== projectId) {
        dispatch({ type: "select-project", projectId: selectedThread.projectId });
        dispatch({ type: "select-thread", threadId: selectedThread.id });
      }
      selectedThreadRef.current = selected;
      if (!preferred || !hasAddress()) landedOnRef.current = selected;
      const shownProject = selectedThread?.projectId ?? projectId;
      rememberSession(selected, shownProject);
      if (!selected) {
        eventStreamRef.current?.stop();
        return;
      }
      // It is on the page by now: a click that stays on it, or on a Session
      // that has not arrived, does not stop it from being read.
      const left = () => selectedThreadRef.current !== selected;
      const resumed = unlisted ?? (await resumeThread(selected, left));
      if (left() || !resumed) return;
      dispatch({ type: "thread-upsert", thread: resumed });
      await replayThread(selected);
      await loadGoal(selected);
    },
    [beginMove, dropDeleted, loadGoal, replayThread, resumeThread, runtime],
  );

  const loadProjects = useCallback(async () => {
    if (loadedRuntimeRef.current) {
      return;
    }
    loadedRuntimeRef.current = true;
    try {
      const result = await runtime.request("project/list", { limit: 500 });
      // After a lost connection the window stays where it was.
      const preferredProject =
        shownRef.current.selectedProjectId ?? rememberedProject();
      const selected =
        result.projects.find((project) => project.id === preferredProject)?.id ??
        result.projects[0]?.id ??
        null;
      dispatch({ type: "projects", projects: result.projects, selectedProjectId: selected });
      if (selected) await loadThreads(selected, rememberedSession(), result.projects);
    } catch (error) {
      loadedRuntimeRef.current = false;
      reportError(error);
    }
  }, [loadThreads, reportError, runtime]);

  // The settings of the Project on the page, however the window got to it.
  // They are read again with each Session: a project's own file can change
  // without news of it.
  const connected = state.runtime.phase === "ready";
  const { loaded, selectedProjectId, selectedThreadId } = state;
  useEffect(() => {
    if (!connected || !loaded) return;
    let left = false;
    loadSettings(selectedProjectId).catch((error: unknown) => {
      if (!left) reportError(error);
    });
    return () => {
      left = true;
    };
  }, [
    connected,
    loadSettings,
    loaded,
    reportError,
    selectedProjectId,
    selectedThreadId,
  ]);

  /** Settings as they are now. It runs by itself, so it neither holds up the
   * page nor touches the error shown; a failure leaves the settings as read,
   * and is told only when there are none yet. */
  const refreshSettings = useCallback(
    () =>
      loadSettings(shownRef.current.selectedProjectId).catch((error: unknown) => {
        if (!shownRef.current.settings) reportError(error);
      }),
    [loadSettings, reportError],
  );

  const refreshProjects = useCallback(async () => {
    const { projects } = await runtime.request("project/list", { limit: 500 });
    const shown = shownRef.current.selectedProjectId;
    if (shown && !projects.some((project) => project.id === shown)) {
      // It was taken off the list elsewhere.
      beginMove();
      selectedThreadRef.current = null;
      eventStreamRef.current?.stop();
      dispatch({ type: "select-project", projectId: null });
      dispatch({ type: "projects", projects, selectedProjectId: null });
      return;
    }
    dispatch({ type: "projects-refreshed", projects });
  }, [beginMove, runtime]);

  /** The Sessions as they are now, after news of some was missed. */
  const refreshThreads = useCallback(async () => {
    const { threads } = await runtime.request("thread/list", {
      includeArchived: true,
      limit: 500,
    });
    for (const thread of threads) dispatch({ type: "thread-upsert", thread });
  }, [runtime]);

  // A missed live delta leaves a gap in streamed text; the Turn's current
  // items have the text so far. One read per Turn at a time.
  const fillingRef = useRef(new Set<string>());
  useEffect(() => {
    for (const turnId of state.liveGaps) {
      if (fillingRef.current.has(turnId)) continue;
      fillingRef.current.add(turnId);
      void runtime
        .request("turn/read", { turnId })
        .then(
          (result) => dispatch({ type: "live-text", turnId, items: result.items }),
          // Best effort: the item's completion carries its whole text, and
          // the next missed delta tries again.
          () => dispatch({ type: "live-text", turnId, items: [] }),
        )
        .finally(() => fillingRef.current.delete(turnId));
    }
  }, [runtime, state.liveGaps]);

  useEffect(() => {
    let disposed = false;
    const cleanups: Array<() => void> = [];

    const acceptStatus = (status: SidecarStatus) => {
      if (disposed) return;
      dispatch({ type: "runtime", status });
      if (status.phase === "ready") {
        void loadProjects();
      } else {
        loadedRuntimeRef.current = false;
        eventStreamRef.current?.stop();
      }
    };

    const acceptNotification = (notification: AnyRpcNotification) => {
      if (disposed) return;
      if (notification.method === "item.delta") {
        if (notification.params.threadId === selectedThreadRef.current) {
          dispatch({ type: "live-delta", delta: notification.params });
        }
        return;
      }
      if (notification.method === "server.warning") {
        if (notification.params.replayRequired === true) {
          void eventStreamRef.current?.recover().catch(reportError);
          // This code means only live output was dropped, such as a noisy
          // terminal's, which says nothing about the list.
          if (notification.params.code !== "NOTIFICATION_QUEUE_OVERFLOW") {
            void refreshThreads().catch(reportError);
          }
        }
        return;
      }
      if (notification.method === "settings.changed") {
        void refreshSettings();
        return;
      }
      if (notification.method === "projects.changed") {
        // Best effort, like the settings: the next change reads them again.
        void refreshProjects().catch(() => {});
        return;
      }
      if (notification.method === "thread.deleted") {
        dropDeleted(notification.params.threadId);
        return;
      }
      if (isEvent(notification.params)) {
        const { thread } = notification.params.payload as { thread?: Thread };
        if (
          thread &&
          !shownRef.current.projects.some(
            (project) => project.id === thread.projectId,
          )
        ) {
          void refreshProjects().catch(() => {});
        }
        const threadId = selectedThreadRef.current;
        if (threadId === notification.params.threadId) {
          if (eventStreamRef.current?.threadId === threadId) {
            eventStreamRef.current.receive(notification.params);
          }
        } else if (notification.method === "thread.updated") {
          dispatch({ type: "event", event: notification.params });
        }
      }
    };

    void (async () => {
      const register = async (subscription: Promise<() => void>) => {
        const cleanup = await subscription;
        if (disposed) cleanup();
        else cleanups.push(cleanup);
      };
      try {
        // Install live delivery before status can trigger the first replay.
        await register(runtime.onNotification(acceptNotification));
        if (disposed) return;
        await register(runtime.onStatus(acceptStatus));
        if (disposed) return;
        await register(
          runtime.onLog((message) => {
            if (!disposed) dispatch({ type: "log", message });
          }),
        );
        if (disposed) return;
        acceptStatus(await runtime.status());
      } catch (error) {
        if (!disposed) reportError(error);
      }
    })();

    return () => {
      disposed = true;
      eventStreamRef.current?.stop();
      loadedRuntimeRef.current = false;
      for (const cleanup of cleanups) cleanup();
    };
  }, [
    dropDeleted,
    loadProjects,
    refreshProjects,
    refreshSettings,
    refreshThreads,
    reportError,
    runtime,
  ]);

  /** Going to another Session or Project: the page stays usable meanwhile, and
   * the next click calls the move off with all it would still show. */
  const navigate = useCallback(
    async (move: (overtaken: () => boolean) => Promise<void>) => {
      const overtaken = beginMove();
      dispatch({ type: "error", error: null });
      try {
        await move(overtaken);
      } catch (error) {
        if (!overtaken()) reportError(error);
      }
    },
    [beginMove, reportError],
  );

  const withBusy = useCallback(
    async <Result,>(
      operation: () => Promise<Result>,
      /** The Session, when it is a message that is sent. */
      sentTo?: string,
    ): Promise<Result | undefined> => {
      dispatch({ type: "busy", busy: true });
      dispatch({ type: "error", error: null });
      try {
        return await operation();
      } catch (error) {
        reportError(error, sentTo);
        return undefined;
      } finally {
        dispatch({ type: "busy", busy: false });
      }
    },
    [reportError],
  );

  const openProject = useCallback(
    async () =>
      (await withBusy(async () => {
        const path = await runtime.pickDirectory();
        if (!path) return false;
        const overtaken = watchMoves();
        const result = await runtime.request("project/add", {
          path,
          trustState: "untrusted",
        });
        dispatch({ type: "project-upsert", project: result.project });
        if (overtaken()) return true;
        dispatch({ type: "select-project", projectId: result.project.id });
        selectedThreadRef.current = null;
        eventStreamRef.current?.stop();
        await loadThreads(result.project.id);
        return true;
      })) === true,
    [loadThreads, runtime, watchMoves, withBusy],
  );

  const selectProject = useCallback(
    (projectId: string) =>
      navigate(async (overtaken) => {
        dispatch({ type: "select-project", projectId });
        selectedThreadRef.current = null;
        eventStreamRef.current?.stop();
        // Its folder may have been moved since the list was read.
        const { project } = await runtime.request("project/read", { projectId });
        dispatch({ type: "project-upsert", project });
        if (overtaken()) return;
        await loadThreads(projectId, rememberedSession(), null, overtaken);
      }),
    [loadThreads, navigate, runtime],
  );

  const selectedProject =
    state.projects.find((project) => project.id === state.selectedProjectId) ?? null;
  const selectedThread =
    state.threads.find((thread) => thread.id === state.selectedThreadId) ?? null;

  const updateProject = useCallback(
    (projectId: string, change: ProjectChange) =>
      withBusy(async () => {
        const result = await runtime.request("project/update", {
          projectId,
          ...change,
        });
        dispatch({ type: "project-upsert", project: result.project });
      }),
    [runtime, withBusy],
  );

  const removeProject = useCallback(
    (projectId: string) =>
      withBusy(async () => {
        await runtime.request("project/remove", { projectId });
        dispatch({ type: "project-remove", projectId });
        const shown = shownRef.current.selectedProjectId;
        if (projectId !== state.selectedProjectId || (shown && shown !== projectId)) {
          return;
        }
        // The open Session went with it: open what a new start would open.
        dispatch({ type: "select-project", projectId: null });
        selectedThreadRef.current = null;
        eventStreamRef.current?.stop();
        rememberSession(null, null);
        loadedRuntimeRef.current = false;
        await loadProjects();
      }),
    [loadProjects, runtime, state.selectedProjectId, withBusy],
  );

  /** Open one Session. One that is not in the list, because it is archived or
   * the list is long, opens too. */
  const activateThread = useCallback(
    async (threadId: string, overtaken = beginMove()) => {
      const resumed = await resumeThread(threadId, overtaken);
      const target =
        resumed ??
        shownRef.current.threads.find((thread) => thread.id === threadId);
      if (overtaken() || !target) return;
      if (target.projectId !== shownRef.current.selectedProjectId) {
        dispatch({ type: "select-project", projectId: target.projectId });
      }
      if (resumed) dispatch({ type: "thread-upsert", thread: resumed });
      dispatch({ type: "select-thread", threadId });
      selectedThreadRef.current = threadId;
      rememberSession(threadId, target.projectId);
      if (resumed) {
        await replayThread(threadId);
        await loadGoal(threadId);
      }
    },
    [beginMove, loadGoal, replayThread, resumeThread],
  );

  const createThread = useCallback(
    (mode: ThreadMode = "code", title?: string) =>
      withBusy(async () => {
        if (!selectedProject) return;
        // A plain new Session is the one still waiting for its first message,
        // unless someone may be writing that message in another window.
        const blank =
          !title
            ? state.threads.find(
                (thread) =>
                  thread.projectId === selectedProject.id &&
                  thread.mode === mode &&
                  (madeHereRef.current.has(thread.id) ||
                    (thread.id === selectedThread?.id &&
                      thread.id !== landedOnRef.current)) &&
                  (isBlankSession(thread) ||
                    // Its model or access may have been chosen already.
                    (thread.id === selectedThread?.id &&
                      thread.title === UNTITLED_SESSION &&
                      state.historyLoaded &&
                      state.turns.length === 0)),
              )
            : undefined;
        if (blank) {
          if (blank.id === selectedThreadRef.current) beginMove();
          else await activateThread(blank.id);
          return blank;
        }
        const overtaken = watchMoves();
        const result = await runtime.request("thread/start", {
          projectId: selectedProject.id,
          title: title ?? (mode === "paper" ? UNTITLED_PAPER : UNTITLED_SESSION),
          mode,
        });
        madeHereRef.current.add(result.thread.id);
        dispatch({ type: "thread-upsert", thread: result.thread });
        if (overtaken()) return result.thread;
        beginMove();
        dispatch({ type: "select-thread", threadId: result.thread.id });
        selectedThreadRef.current = result.thread.id;
        rememberSession(result.thread.id, result.thread.projectId);
        await replayThread(result.thread.id);
        return result.thread;
      }),
    [
      activateThread,
      beginMove,
      replayThread,
      runtime,
      selectedProject,
      selectedThread,
      state.historyLoaded,
      state.threads,
      state.turns.length,
      watchMoves,
      withBusy,
    ],
  );

  const forkThread = useCallback(
    () =>
      withBusy(async () => {
        if (!selectedThread) return;
        const overtaken = watchMoves();
        let { thread } = await runtime.request("thread/fork", {
          threadId: selectedThread.id,
          title: `Fork of ${selectedThread.title}`,
        });
        let failure: BridgeError | null = null;
        try {
          ({ thread } = await runtime.request("git/worktree/create", {
            threadId: thread.id,
          }));
        } catch (error) {
          failure = normalizeError(error);
          // Refused, so the fork stays in the folder it came from. A lost
          // answer says nothing about the folder and keeps its own words.
          if (!failure.retryable && failure.code !== "RESULT_UNKNOWN") {
            failure = { ...failure, code: "FORK_SHARES_FOLDER" };
          }
        }
        dispatch({ type: "thread-upsert", thread });
        if (failure) reportError(failure);
        if (overtaken()) return;
        beginMove();
        dispatch({ type: "select-thread", threadId: thread.id });
        selectedThreadRef.current = thread.id;
        rememberSession(thread.id, thread.projectId);
        await replayThread(thread.id);
        return thread;
      }),
    [
      beginMove,
      replayThread,
      reportError,
      runtime,
      selectedThread,
      watchMoves,
      withBusy,
    ],
  );

  const selectThread = useCallback(
    (threadId: string) =>
      navigate(async (overtaken) => {
        if (
          threadId === selectedThreadRef.current &&
          threadId !== shownRef.current.unreadableThreadId
        ) {
          // It is still here: only a move that has not arrived is called off.
          return;
        }
        try {
          await activateThread(threadId, overtaken);
        } catch (error) {
          if (normalizeError(error).code === "THREAD_NOT_FOUND") {
            dispatch({ type: "thread-remove", threadId });
            if (threadId === selectedThreadRef.current) {
              selectedThreadRef.current = null;
            }
            // A link to it may have put it in this window's address.
            rememberSession(
              selectedThreadRef.current,
              shownRef.current.selectedProjectId,
            );
          }
          throw error;
        }
      }),
    [activateThread, navigate],
  );

  const renameThread = useCallback(
    (threadId: string, title: string) =>
      withBusy(async () => {
        const cleanTitle = title.trim();
        if (!cleanTitle) return;
        const result = await runtime.request("thread/rename", {
          threadId,
          title: cleanTitle,
        });
        dispatch({ type: "thread-upsert", thread: result.thread });
      }),
    [runtime, withBusy],
  );

  const removeThreadLocally = useCallback(
    async (target: Thread, wasShown: boolean, overtaken: () => boolean) => {
      const remaining = state.threads.filter((thread) => thread.id !== target.id);
      dispatch({ type: "thread-remove", threadId: target.id });
      // The service's own notice may have taken it off the page already.
      const shown = selectedThreadRef.current;
      if (shown !== target.id && !(wasShown && shown === null)) return;

      selectedThreadRef.current = null;
      eventStreamRef.current?.stop();
      rememberSession(null, target.projectId);
      const replacement =
        remaining
          .filter((thread) => thread.projectId === target.projectId)
          .sort((left, right) => right.updatedAt.localeCompare(left.updatedAt))[0] ??
        null;
      if (replacement && !overtaken()) await activateThread(replacement.id);
    },
    [activateThread, state.threads],
  );

  const archiveThread = useCallback(
    (threadId: string) =>
      withBusy(async () => {
        const target = state.threads.find((thread) => thread.id === threadId);
        if (!target) return;
        const wasShown = selectedThreadRef.current === threadId;
        const overtaken = watchMoves();
        await runtime.request("thread/archive", { threadId });
        await removeThreadLocally(target, wasShown, overtaken);
      }),
    [removeThreadLocally, runtime, state.threads, watchMoves, withBusy],
  );

  const restoreThread = useCallback(
    async (threadId: string) => {
      const result = await runtime.request("thread/archive", {
        threadId,
        archived: false,
      });
      dispatch({ type: "thread-upsert", thread: result.thread });
    },
    [runtime],
  );

  const reopenThread = useCallback(
    () =>
      withBusy(async () => {
        const threadId = selectedThreadRef.current;
        if (threadId) await restoreThread(threadId);
      }),
    [restoreThread, withBusy],
  );

  const deleteThread = useCallback(
    async (threadId: string) =>
      (await withBusy(async () => {
        const target = state.threads.find((thread) => thread.id === threadId);
        if (!target) return false;
        const wasShown = selectedThreadRef.current === threadId;
        const overtaken = watchMoves();
        await runtime.request("thread/delete", {
          threadId,
          // The question said that its own folder goes too.
          ...(target.worktreePath ? { removeWorktree: true } : {}),
        });
        forgetPromptDraft(threadId);
        await removeThreadLocally(target, wasShown, overtaken);
        return true;
      })) === true,
    [removeThreadLocally, runtime, state.threads, watchMoves, withBusy],
  );

  const registerThread = useCallback((thread: Thread) => {
    dispatch({ type: "thread-upsert", thread });
  }, []);

  const setThreadModel = useCallback(
    (model: string | null) =>
      withBusy(async () => {
        if (!selectedThread) return;
        const result = await runtime.request("thread/model", {
          threadId: selectedThread.id,
          model,
        });
        dispatch({ type: "thread-upsert", thread: result.thread });
      }),
    [runtime, selectedThread, withBusy],
  );

  const setThreadExecution = useCallback(
    (
      connectionId: string | null,
      model: string | null,
      reasoningEffort: string | null,
      contextWindow: number | null,
    ) =>
      withBusy(async () => {
        if (!selectedThread) return;
        const result = await runtime.request("thread/execution/update", {
          threadId: selectedThread.id,
          connectionId,
          model,
          reasoningEffort,
          contextWindow,
        });
        dispatch({ type: "thread-upsert", thread: result.thread });
      }),
    [runtime, selectedThread, withBusy],
  );

  const applySettings = useCallback(
    async (
      patch: JsonObject,
      scope: ConfigScope = "user",
      riskAcknowledged = false,
    ) => {
      // User-scoped writes carry the revision this UI last read, so a
      // config changed elsewhere (another window, an external editor)
      // surfaces as a conflict instead of being silently clobbered.
      const expectedRevision =
        scope === "user" ? configRevisionRef.current : undefined;
      const result = await runtime.request("settings/update", {
        patch,
        scope,
        ...(selectedProject ? { projectId: selectedProject.id } : {}),
        ...(riskAcknowledged ? { riskAcknowledged: true } : {}),
        ...(expectedRevision ? { expectedRevision } : {}),
      });
      showSettings(result.settings, selectedProject?.id ?? null);
    },
    [runtime, selectedProject, showSettings],
  );

  const setAccessPreset = useCallback(
    async (preset: ExecutionAccessPreset | null): Promise<boolean> => {
      if (!selectedThread) return false;
      if (selectedThread.accessPresetOverride === preset) return true;
      if (
        preset === "full_access" &&
        !(await confirmAction(
          t(
            "confirm.fullAccess.message",
            "Full access lets tools run without approval and outside the workspace " +
              "sandbox for this Session. DeepCode may read, modify, or execute " +
              "files anywhere your account can access.",
          ),
          {
            title: t("confirm.fullAccess.title", "Enable Full access?"),
            kind: "warning",
            confirmLabel: t("confirm.fullAccess.confirm", "Enable Full access"),
            cancelLabel: t("confirm.fullAccess.cancel", "Keep current access"),
          },
        ))
      ) {
        return false;
      }
      const applied = await withBusy(async () => {
        const result = await runtime.request("thread/permission/update", {
          threadId: selectedThread.id,
          accessPreset: preset,
          ...(preset === "full_access" ? { riskAcknowledged: true } : {}),
        });
        dispatch({ type: "thread-upsert", thread: result.thread });
        return true;
      });
      return applied === true;
    },
    [runtime, selectedThread, t, withBusy],
  );

  // One save after another: each builds on what the one before it wrote.
  const lastSaveRef = useRef<Promise<unknown>>(Promise.resolve());
  const updateSettings = useCallback(
    async (
      patch: JsonObject,
      scope: ConfigScope = "user",
      riskAcknowledged = false,
    ) => {
      const applied = await withBusy(async () => {
        const save = lastSaveRef.current.then(() =>
          applySettings(patch, scope, riskAcknowledged),
        );
        lastSaveRef.current = save.catch(() => {});
        await save;
        return true;
      });
      return applied === true;
    },
    [applySettings, withBusy],
  );

  /** What a new Session is first asked to do becomes its name. */
  const nameSession = useCallback(
    async (thread: Thread, text: string) => {
      const title = titleFromPrompt(text);
      const unnamed = [UNTITLED_SESSION, UNTITLED_PAPER].includes(thread.title);
      if (!unnamed || !title) return;
      try {
        const renamed = await runtime.request("thread/rename", {
          threadId: thread.id,
          title,
        });
        dispatch({ type: "thread-upsert", thread: renamed.thread });
      } catch (error) {
        reportError(error);
      }
    },
    [reportError, runtime],
  );

  const setGoal = useCallback(
    async (input: GoalDefinitionInput) => {
      const applied = await withBusy(async () => {
        if (!selectedThread) return false;
        const current = state.goal;
        let result = await runtime.request("thread/goal/set", {
          threadId: selectedThread.id,
          objective: input.objective,
          tokenBudget: input.tokenBudget,
          ...(input.timeBudgetSeconds !== undefined
            ? { timeBudgetSeconds: input.timeBudgetSeconds }
            : {}),
          skills: input.skillIds as GoalSetParams["skills"],
          ...(current ? { expectedGoalId: current.id } : {}),
          start: true,
        });
        if (input.resume && result.goal && result.goal.status !== "active") {
          result = await runtime.request("thread/goal/resume", {
            threadId: selectedThread.id,
            expectedGoalId: result.goal.id,
          });
        }
        dispatch({
          type: "goal",
          threadId: selectedThread.id,
          goal: result.goal,
          outcome: result.outcome,
          reviews: result.reviews,
        });
        await nameSession(selectedThread, input.objective);
        return true;
      });
      return applied === true;
    },
    [nameSession, runtime, selectedThread, state.goal, withBusy],
  );

  const pauseGoal = useCallback(
    () =>
      withBusy(async () => {
        if (!selectedThread || !state.goal) return;
        const result = await runtime.request("thread/goal/pause", {
          threadId: selectedThread.id,
          expectedGoalId: state.goal.id,
        });
        dispatch({
          type: "goal",
          threadId: selectedThread.id,
          goal: result.goal,
          outcome: result.outcome,
          reviews: result.reviews,
        });
      }),
    [runtime, selectedThread, state.goal, withBusy],
  );

  const resumeGoal = useCallback(
    () =>
      withBusy(async () => {
        if (!selectedThread || !state.goal) return;
        const result = await runtime.request("thread/goal/resume", {
          threadId: selectedThread.id,
          expectedGoalId: state.goal.id,
        });
        dispatch({
          type: "goal",
          threadId: selectedThread.id,
          goal: result.goal,
          outcome: result.outcome,
          reviews: result.reviews,
        });
      }),
    [runtime, selectedThread, state.goal, withBusy],
  );

  const continueGoal = useCallback(
    () =>
      withBusy(async () => {
        if (!selectedThread || !state.goal) return;
        const result = await runtime.request("thread/goal/continue", {
          threadId: selectedThread.id,
          expectedGoalId: state.goal.id,
        });
        dispatch({
          type: "goal",
          threadId: selectedThread.id,
          goal: result.goal,
          outcome: result.outcome,
          reviews: result.reviews,
        });
      }),
    [runtime, selectedThread, state.goal, withBusy],
  );

  const clearGoal = useCallback(
    () =>
      withBusy(async () => {
        if (!selectedThread || !state.goal) return;
        const result = await runtime.request("thread/goal/clear", {
          threadId: selectedThread.id,
          expectedGoalId: state.goal.id,
        });
        dispatch({
          type: "goal",
          threadId: selectedThread.id,
          goal: result.goal,
          outcome: result.outcome,
          reviews: result.reviews,
        });
      }),
    [runtime, selectedThread, state.goal, withBusy],
  );

  const confirmGoalChecks = useCallback(
    (checks: GoalCheck[]) =>
      withBusy(async () => {
        if (!selectedThread || !state.goal) return;
        const result = await runtime.request("thread/goal/checks/confirm", {
          threadId: selectedThread.id,
          expectedGoalId: state.goal.id,
          checks: checks.map((check) => ({
            requirement: check.requirement,
            command: [...check.command],
          })) as GoalChecksConfirmParams["checks"],
        });
        dispatch({
          type: "goal",
          threadId: selectedThread.id,
          goal: result.goal,
          outcome: result.outcome,
          reviews: result.reviews,
        });
      }),
    [runtime, selectedThread, state.goal, withBusy],
  );

  const dismissGoalChecks = useCallback(
    () =>
      withBusy(async () => {
        if (!selectedThread || !state.goal) return;
        const result = await runtime.request("thread/goal/checks/dismiss", {
          threadId: selectedThread.id,
          expectedGoalId: state.goal.id,
        });
        dispatch({
          type: "goal",
          threadId: selectedThread.id,
          goal: result.goal,
          outcome: result.outcome,
          reviews: result.reviews,
        });
      }),
    [runtime, selectedThread, state.goal, withBusy],
  );

  const sendTurn = useCallback(
    async (
      prompt: string,
      skillIds: string[] = [],
    ): Promise<InteractiveDelivery | null> => {
      if (!selectedThread) return null;
      const firstMessage = state.turns.length === 0;
      const active = latestExecutingTurn(state.turns, selectedThread.id);
      const result = await withBusy(
        () =>
          sendInteractiveTurn(runtime, {
            threadId: selectedThread.id,
            prompt,
            cachedActiveTurnId: active?.id ?? null,
            skillIds,
          }),
        selectedThread.id,
      );
      if (!result) return null;
      if (result.delivery === "started" || result.delivery === "queued") {
        dispatch({ type: "snapshot", snapshot: result.snapshot, sent: true });
      } else {
        dispatch({
          type: "snapshot",
          snapshot: { turn: result.turn, items: [], approvals: [] },
          sent: true,
        });
      }
      if (
        (result.delivery === "started" || result.delivery === "queued") &&
        firstMessage
      ) {
        void nameSession(selectedThread, prompt);
      }
      return result.delivery;
    },
    [
      nameSession,
      runtime,
      selectedThread,
      state.turns,
      withBusy,
    ],
  );

  const retryTurn = useCallback(
    (turnId: string) => {
      const turn = state.turns.find((candidate) => candidate.id === turnId);
      // The Goal this Turn worked for stopped with it. A plain retry would run
      // outside the Goal; resuming sends the same instruction and counts.
      const goalStopped =
        turn?.goalId &&
        turn.goalId === state.goal?.id &&
        (state.goal.status === "blocked" || state.goal.status === "paused") &&
        state.items.some((item) => item.turnId === turnId && goalPrompt(item));
      if (goalStopped) return resumeGoal();
      return withBusy(async () => {
        if (!turn || turn.threadId !== selectedThread?.id) return;
        const snapshot = await runtime.request("turn/retry", {
          turnId,
          // The model and settings as they are now: they may be what was fixed.
          useCurrentSelection: true,
        });
        dispatch({ type: "snapshot", snapshot, sent: true });
      }, turn?.threadId);
    },
    [
      resumeGoal,
      runtime,
      selectedThread?.id,
      state.goal,
      state.items,
      state.turns,
      withBusy,
    ],
  );

  const queueTurn = useCallback(
    async (prompt: string, skillIds: string[] = []): Promise<boolean> => {
      const accepted = await withBusy(async () => {
        if (!selectedThread) return;
        const snapshot = await runtime.request("turn/enqueue", {
          threadId: selectedThread.id,
          prompt,
          messageId: `desktop-${crypto.randomUUID()}`,
          ...(skillIds.length
            ? { skills: skillIds as TurnStartParams["skills"] }
            : {}),
        });
        dispatch({ type: "snapshot", snapshot, sent: true });
        return true;
      }, selectedThread?.id);
      return accepted === true;
    },
    [runtime, selectedThread, withBusy],
  );

  // Not `withBusy`: a summary takes a while, and the page stays usable.
  const changeContext = useCallback(
    async (change: "clear" | "compact"): Promise<boolean> => {
      if (!selectedThread) return false;
      dispatch({ type: "error", error: null });
      try {
        await runtime.request(`thread/context/${change}`, {
          threadId: selectedThread.id,
        });
        return true;
      } catch (error) {
        reportError(error);
        return false;
      }
    },
    [reportError, runtime, selectedThread],
  );

  // Undone only while nothing was said since.
  const lastRewind = whole.rewinds.at(-1) ?? null;
  const rewound = useMemo((): Rewound | null => {
    if (!lastRewind || lastRewind.settled) return null;
    const [turn] = whole.turns
      .filter((candidate) => lastRewind.turnIds.includes(candidate.id))
      .sort((left, right) => left.ordinal - right.ordinal);
    return turn && state.turns.every((left) => left.ordinal < turn.ordinal)
      ? { rewind: lastRewind, turn }
      : null;
  }, [lastRewind, state.turns, whole.turns]);

  // Undone, here or in another window, its message is in the conversation again
  // and leaves the box. With an earlier step still standing, the message of that
  // one is the one to change and send again. Before the page is drawn, so that
  // it is never in both places.
  const stoodRef = useRef(new Map<string, Rewound | null>());
  useLayoutEffect(() => {
    if (!whole.historyLoaded || !whole.selectedThreadId) return;
    const stood = stoodRef.current.get(whole.selectedThreadId);
    stoodRef.current.set(whole.selectedThreadId, rewound);
    if (
      !stood ||
      whole.rewinds.some(({ rewindId }) => rewindId === stood.rewind.rewindId)
    ) {
      return;
    }
    if (takeOutOfDraft(stood.turn) && rewound) returnToDraft(rewound.turn);
  }, [rewound, whole.historyLoaded, whole.rewinds, whole.selectedThreadId]);

  const showRewind = useCallback(
    (threadId: string, rewind: Rewind) =>
      dispatch({ type: "rewound", threadId, rewind }),
    [],
  );

  const undoRewind = useCallback(
    async () =>
      (await withBusy(async () => {
        if (!selectedThread || !lastRewind) return null;
        const { files } = await runtime.request("thread/rewind/undo", {
          threadId: selectedThread.id,
          rewindId: lastRewind.rewindId,
        });
        dispatch({ type: "rewind-undone", rewindId: lastRewind.rewindId });
        return lastRewind.files.filter((file) => !files.includes(file));
      })) ?? null,
    [lastRewind, runtime, selectedThread, withBusy],
  );

  const pickWorkflowFile = useCallback(() => runtime.pickFile(selectedThreadRef.current ?? undefined), [runtime]);

  const startWorkflow = useCallback(
    (
      sourceType: WorkflowStartParams["sourceType"],
      source: string,
      options: NonNullable<WorkflowStartParams["options"]>,
    ) =>
      withBusy(async () => {
        if (!selectedThread) return;
        const snapshot = await runtime.request("workflow/start", {
          threadId: selectedThread.id,
          kind: "paper2code",
          sourceType,
          source,
          options,
        });
        dispatch({ type: "workflow-snapshot", snapshot });
        await nameSession(
          selectedThread,
          sourceType === "local"
            ? fileName(source)
            : source.replace(/^https?:\/\//, ""),
        );
      }),
    [nameSession, runtime, selectedThread, withBusy],
  );

  const retryWorkflow = useCallback(
    (workflowRunId: string) =>
      withBusy(async () => {
        const snapshot = await runtime.request("workflow/retry", { workflowRunId });
        dispatch({ type: "workflow-snapshot", snapshot });
      }),
    [runtime, withBusy],
  );

  const respondToWorkflow = useCallback(
    (
      workflowRunId: string,
      interactionId: string,
      action: "approve" | "modify" | "cancel",
      feedback?: string,
    ) =>
      withBusy(async () => {
        await runtime.request("workflow/respond", {
          workflowRunId,
          interactionId,
          response: {
            action,
            ...(feedback?.trim() ? { feedback: feedback.trim() } : {}),
          },
        });
      }),
    [runtime, withBusy],
  );

  const interrupt = useCallback(
    () =>
      withBusy(async () => {
        const activeWorkflow = [...state.workflows]
          .sort((left, right) => right.updatedAt.localeCompare(left.updatedAt))
          .find((workflow) =>
            ["queued", "running", "waiting"].includes(workflow.status),
          );
        if (activeWorkflow) {
          await runtime.request("workflow/interrupt", {
            workflowRunId: activeWorkflow.id,
          });
          return;
        }
        const orderedTurns = [...state.turns].sort(
          (left, right) => right.ordinal - left.ordinal,
        );
        const active =
          orderedTurns.find((turn) =>
            ["running", "waiting_approval"].includes(turn.status),
          ) ??
          orderedTurns.find((turn) => turn.status === "queued");
        if (!active) return;
        const result = await runtime.request("turn/interrupt", {
          threadId: active.threadId,
          turnId: active.id,
        });
        dispatch({
          type: "snapshot",
          snapshot: { turn: result.turn, items: [], approvals: [] },
        });
      }),
    [runtime, state.turns, state.workflows, withBusy],
  );

  const interruptTurn = useCallback(
    (turnId: string) =>
      withBusy(async () => {
        const turn = state.turns.find((candidate) => candidate.id === turnId);
        if (!turn || !["queued", "running", "waiting_approval"].includes(turn.status)) {
          return;
        }
        const result = await runtime.request("turn/interrupt", {
          threadId: turn.threadId,
          turnId,
        });
        dispatch({
          type: "snapshot",
          snapshot: { turn: result.turn, items: [], approvals: [] },
        });
      }),
    [runtime, state.turns, withBusy],
  );

  const respondToApproval = useCallback(
    (approvalId: string, decision: ApprovalDecision) =>
      withBusy(async () => {
        const result = await runtime.request("approval/respond", {
          approvalId,
          decision,
        });
        dispatch({ type: "approval-upsert", approval: result.approval });
      }),
    [runtime, withBusy],
  );

  const restartRuntime = useCallback(
    () =>
      withBusy(async () => {
        loadedRuntimeRef.current = false;
        const status = await runtime.restart();
        dispatch({ type: "runtime", status });
        if (status.phase === "ready") await loadProjects();
      }),
    [loadProjects, runtime, withBusy],
  );

  return useMemo(
    () => ({
      state,
      selectedProject,
      selectedThread,
      openProject,
      selectProject,
      updateProject,
      removeProject,
      createThread,
      forkThread,
      selectThread,
      renameThread,
      archiveThread,
      restoreThread,
      reopenThread,
      deleteThread,
      registerThread,
      setThreadModel,
      setThreadExecution,
      setAccessPreset,
      refreshSettings,
      updateSettings,
      setGoal,
      pauseGoal,
      resumeGoal,
      continueGoal,
      clearGoal,
      confirmGoalChecks,
      dismissGoalChecks,
      sendTurn,
      queueTurn,
      retryTurn,
      changeContext,
      rewound,
      showRewind,
      undoRewind,
      interruptTurn,
      pickWorkflowFile,
      startWorkflow,
      retryWorkflow,
      respondToWorkflow,
      interrupt,
      respondToApproval,
      selectItem: (itemId: string | null) => dispatch({ type: "select-item", itemId }),
      restartRuntime,
      dismissError: () => dispatch({ type: "error-dismiss" }),
    }),
    [
      createThread,
      archiveThread,
      restoreThread,
      reopenThread,
      deleteThread,
      forkThread,
      interrupt,
      interruptTurn,
      openProject,
      pickWorkflowFile,
      respondToApproval,
      respondToWorkflow,
      restartRuntime,
      retryWorkflow,
      renameThread,
      registerThread,
      refreshSettings,
      clearGoal,
      confirmGoalChecks,
      dismissGoalChecks,
      pauseGoal,
      resumeGoal,
      continueGoal,
      setGoal,
      setAccessPreset,
      setThreadExecution,
      setThreadModel,
      updateSettings,
      selectProject,
      selectThread,
      selectedProject,
      selectedThread,
      retryTurn,
      changeContext,
      rewound,
      showRewind,
      undoRewind,
      queueTurn,
      sendTurn,
      startWorkflow,
      state,
      updateProject,
      removeProject,
    ],
  );
}
