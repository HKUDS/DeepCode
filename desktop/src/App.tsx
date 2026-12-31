import {
  ArchiveRestore,
  FolderOpen,
  Menu,
  RotateCw,
  ShieldCheck,
  SquarePen,
} from "lucide-react";
import { lazy, Suspense, useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import { needsYou, useMoods } from "./app/attention";
import { useBackdrop } from "./app/backdropPicture";
import { folderHolder } from "./app/folderQueue";
import { projectCanExecute } from "./app/projectPresentation";
import { latestExecutingTurn } from "./app/interactiveTurnRouter";
import { useAppearance } from "./app/useAppearance";
import { useDesktopUi } from "./app/useDesktopUi";
import { useEscapeLayer } from "./app/escapeLayer";
import { FLOATING_REVIEW, ROOM_BESIDE } from "./app/layout";
import { EMBEDDED, onSessionLink } from "./app/sessionAddress";
import { useSessionNotices } from "./app/sessionNotices";
import { sessionTitle } from "./app/sessionTitle";
import {
  openSessionWindow,
  SESSION_DRAG,
  SessionWindowsContext,
  useBeside,
} from "./app/sessionWindows";
import { useFocusHandoff } from "./app/useFocusHandoff";
import { useHeldEnter } from "./app/useHeldEnter";
import { useMediaQuery } from "./app/useMediaQuery";
import { useNavigationDrawer } from "./app/useNavigationDrawer";
import { useComposerCommands } from "./app/useComposerCommands";
import { useWorkspaceController } from "./app/useWorkspaceController";
import { shownError } from "./app/workspaceState";
import { BrandMark } from "./components/BrandMark";
import { RuntimeNotice } from "./components/RuntimeNotice";
import { needsAccess } from "./components/runtimeNoticeText";
import {
  Composer,
  type ComposerLaunchIntent,
} from "./features/execution/Composer";
import { returnToDraft, takeOutOfDraft } from "./features/execution/usePromptDraft";
import { DesktopSidebar } from "./features/navigation/DesktopSidebar";
import { Companion } from "./features/pet/Companion";
import { Backdrop } from "./features/thread/Backdrop";
import { BesidePane } from "./features/thread/BesidePane";
import { ConversationSplitter } from "./features/thread/ConversationSplitter";
import { RewindDialog } from "./features/thread/RewindDialog";
import { RewindNotice } from "./features/thread/RewindNotice";
import { ThreadHeader } from "./features/thread/ThreadHeader";
import { lastMessageTurn } from "./features/thread/conversationModel";
import { TrustFolderDialog } from "./features/thread/TrustFolderDialog";
import { useTranscriptMode } from "./features/thread/transcriptMode";
import { OpenFileContext, SessionFolderContext } from "./features/thread/sessionFolder";
import type { Thread } from "./generated/app-server";
import type { ClientRuntime } from "./rpc/contracts";
import { initI18n } from "./app/i18n";
import styles from "./App.module.css";

// Idempotent: tests render <App> directly without main.tsx.
initI18n();

const Inspector = lazy(() =>
  import("./features/inspector/Inspector").then((module) => ({
    default: module.Inspector,
  })),
);
const ManagementWorkspace = lazy(() =>
  import("./features/management/ManagementWorkspace").then((module) => ({
    default: module.ManagementWorkspace,
  })),
);
const SettingsDialog = lazy(() =>
  import("./features/settings/SettingsDialog").then((module) => ({
    default: module.SettingsDialog,
  })),
);
const ThreadConversation = lazy(() =>
  import("./features/thread/ThreadConversation").then((module) => ({
    default: module.ThreadConversation,
  })),
);
const WorkflowComposer = lazy(() =>
  import("./features/workflows/WorkflowComposer").then((module) => ({
    default: module.WorkflowComposer,
  })),
);

function LoadingSurface({
  children,
  compact = false,
}: {
  children: string;
  compact?: boolean;
}) {
  return (
    <div
      className={styles.loadingSurface}
      data-compact={compact || undefined}
      role="status"
    >
      {children}
    </div>
  );
}

const NAVIGATION_ID = "app-navigation";
const REVIEW_PANEL_ID = "review-panel";
const REVIEW_TOGGLE_ID = "review-toggle";

export function App({ runtime }: { runtime: ClientRuntime }) {
  const { t } = useTranslation();
  const controller = useWorkspaceController(runtime);
  // Mounted for its effect: paints saved appearance preferences at startup.
  useAppearance();
  useHeldEnter();
  const ui = useDesktopUi();
  const {
    narrow,
    open: navigationOpen,
    buttonRef: navigationButtonRef,
    reveal: revealNavigation,
    close: closeNavigation,
  } = useNavigationDrawer(NAVIGATION_ID);
  const floatingReviewWidth = useMediaQuery(FLOATING_REVIEW);
  const transcript = useTranscriptMode();
  // The Turn whose message to go back to before, while that is being asked.
  const [rewindTo, setRewindTo] = useState<string | null>(null);
  const [composerIntent, setComposerIntent] =
    useState<ComposerLaunchIntent | null>(null);
  const focusComposer = (threadId: string) =>
    setComposerIntent({ threadId, prompt: "", skillIds: [] });
  // The project whose "Trust folder" confirmation is open, if any.
  const [trustPromptFor, setTrustPromptFor] = useState<string | null>(null);
  const { state, selectedProject, selectedThread } = controller;
  // A project taken off the list takes its Sessions with it, from every place
  // that names them.
  const threads = useMemo(
    () =>
      state.threads.filter((thread) =>
        state.projects.some((project) => project.id === thread.projectId),
      ),
    [state.projects, state.threads],
  );
  const trustPrompt = state.projects.find((project) => project.id === trustPromptFor);
  const rewindTurn = state.turns.find((turn) => turn.id === rewindTo);
  // Not asked again when its Session is opened the next time.
  useEffect(() => () => setRewindTo(null), [selectedThread?.id]);
  /** Opens a Session and goes on in its message box, unless the user is in
   * another text field by the time it is there (Composer). */
  const goInto = async (open: () => Promise<Thread | undefined>) => {
    const from = document.activeElement;
    const thread = await open();
    if (!thread) return;
    // The field it was asked from with the keyboard is done with.
    if (from instanceof HTMLElement && from === document.activeElement) from.blur();
    focusComposer(thread.id);
  };
  const newSession = () => goInto(controller.createThread);
  const forkSession = () => goInto(controller.forkThread);
  const runComposerCommand = useComposerCommands(
    controller,
    ui,
    newSession,
    forkSession,
    () => {
      const last = lastMessageTurn(state.turns, state.items);
      setRewindTo(last?.id ?? null);
      return Boolean(last);
    },
  );
  const activeTurn = latestExecutingTurn(state.turns, selectedThread?.id);
  const queuedTurns = state.turns
    .filter(
      (turn) =>
        turn.threadId === selectedThread?.id && turn.status === "queued",
    )
    .sort((left, right) => left.ordinal - right.ordinal);
  const heldBy =
    queuedTurns.length > 0 && !activeTurn && selectedThread
      ? folderHolder(selectedThread, threads)
      : null;
  const hasPendingTurn = state.turns.some(
    (turn) =>
      turn.threadId === selectedThread?.id &&
      ["queued", "running", "waiting_approval"].includes(turn.status),
  );
  const contextProfile = state.turns.find(
    (turn) => turn.id === state.contextUse?.turnId,
  )?.executionProfile;
  const latestWorkflow =
    [...state.workflows].sort((left, right) =>
      right.updatedAt.localeCompare(left.updatedAt),
    )[0] ?? null;
  const activeWorkflow = latestWorkflow
    ? ["queued", "running", "waiting"].includes(latestWorkflow.status)
    : false;
  const workspaceAvailable = projectCanExecute(selectedProject);
  const threadUnreadable =
    selectedThread !== null && state.unreadableThreadId === selectedThread.id;
  // Writing goes on while the connection is away; only sending waits for it.
  const composerEditable =
    workspaceAvailable && selectedThread !== null && !threadUnreadable;
  const connected = state.runtime.phase === "ready";
  const agentExecutionEnabled =
    connected && composerEditable && selectedProject?.trustState === "trusted";
  const disabledReason =
    state.runtime.phase !== "ready"
      ? t("app.disabled.waiting", "Waiting for the local App Server.")
      : !selectedProject
        ? t("app.disabled.noProject", "Open a project to begin.")
        : !workspaceAvailable
          ? t(
              "app.disabled.folderUnavailable",
              "The original folder is unavailable. This Session remains readable.",
            )
        : selectedProject.trustState !== "trusted"
          ? t("app.disabled.untrusted", "Trust this folder before agent execution.")
          : !selectedThread
            ? t("app.disabled.noThread", "Create a Session to begin.")
            : threadUnreadable
              ? t(
                  "app.disabled.unreadable",
                  "This Session's file can't be read right now.",
                )
              : null;
  // That a Session is gone is said first: it may be no Session of this project.
  const needsTrust =
    workspaceAvailable &&
    selectedProject?.trustState === "untrusted" &&
    !state.deletedElsewhere;
  const showingThreads = ui.destination === "threads";
  // Archived elsewhere while a file is being edited here: the editor stays
  // until the edit is saved or dropped.
  const inspectedThread =
    selectedThread ?? (ui.inspectorDirty ? state.archivedThread : null);
  const inspectorVisible = Boolean(
    showingThreads && inspectedThread && ui.inspectorOpen,
  );
  // Nothing said yet: the message box sits in the middle of the page. Only
  // once the history is in, so opening an older Session does not move it.
  const freshSession = Boolean(
    showingThreads &&
      selectedThread &&
      !threadUnreadable &&
      state.historyLoaded &&
      !state.turns.some((turn) => turn.threadId === selectedThread.id),
  );
  // On a narrower window the review panel floats over the page: it holds the
  // keyboard and Escape until it is closed, like a dialog. Its Escape layer
  // exists while the panel is open, so a dialog opened later stays above it
  // even if the window then narrows.
  const roomBeside = useMediaQuery(ROOM_BESIDE);
  // The pages in the desktop app's window cannot hold a second connection.
  const windowed = runtime.host?.kind === "browser";
  const canStandBeside = windowed && roomBeside && !EMBEDDED;
  const beside = useBeside();
  const besideId = canStandBeside ? (beside.opened?.threadId ?? null) : null;
  const reviewFloating =
    inspectorVisible && (floatingReviewWidth || besideId !== null);
  useEscapeLayer(() => {
    if (reviewFloating) void ui.closeInspector();
  }, inspectorVisible);
  // A wider window stops it floating without closing it: focus stays put.
  useFocusHandoff(reviewFloating, REVIEW_PANEL_ID, () =>
    inspectorVisible ? null : document.getElementById(REVIEW_TOGGLE_ID),
  );

  const viewedId = showingThreads ? (selectedThread?.id ?? null) : null;
  const moods = useMoods(
    threads,
    state.loaded,
    [viewedId, besideId].filter((id) => id !== null),
  );
  const openThread = (threadId: string) => {
    closeNavigation();
    void (async () => {
      const here = showingThreads && threadId === state.selectedThreadId;
      if (!here && !(await ui.navigateTo("threads"))) return;
      // Also when it is here: that calls off a move to another one.
      await controller.selectThread(threadId);
    })();
  };
  const tryPrompt = (prompt: string) => {
    void (async () => {
      if (!(await ui.navigateTo("threads"))) return;
      const created = await controller.createThread();
      if (!created) return;
      setComposerIntent({ threadId: created.id, prompt, skillIds: [] });
    })();
  };
  useSessionNotices(threads, moods, openThread);
  useEffect(() => onSessionLink(openThread));
  const waitingCount = threads.filter(needsYou).length;
  const windowTitle = selectedThread && sessionTitle(selectedThread.title, t);
  useEffect(() => {
    document.title = [
      waitingCount ? `(${waitingCount})` : "",
      windowTitle ? `${windowTitle} - DeepCode` : "DeepCode",
    ]
      .join(" ")
      .trim();
  }, [waitingCount, windowTitle]);
  const openBeside = beside.open;
  const windows = useMemo(
    () => ({
      openWindow: windowed ? openSessionWindow : undefined,
      openBeside: canStandBeside ? openBeside : undefined,
    }),
    [canStandBeside, openBeside, windowed],
  );
  const chosenBackdrop = useBackdrop();
  const backdrop = showingThreads ? chosenBackdrop : null;
  // A Session is on its way out of the list: show where it can be put.
  const [carrying, setCarrying] = useState(false);

  const notice = (
    <RuntimeNotice
      browserHost={runtime.host?.kind === "browser"}
      runtime={state.runtime}
      error={shownError(state)}
      busy={state.busy}
      onRestart={() => void controller.restartRuntime()}
      onDismissError={controller.dismissError}
    />
  );
  // Without access the notice covers the page. Everything under it stays, so
  // what was being written is still there once a new link was opened.
  const noAccess = needsAccess(
    state.runtime,
    state.error,
    runtime.host?.kind === "browser",
  );

  const shell = (
    <main
      className={styles.shell}
      inert={noAccess}
      onDragStart={(event) =>
        setCarrying(event.dataTransfer.types.includes(SESSION_DRAG))
      }
      onDragEnd={() => setCarrying(false)}
      data-inspector={inspectorVisible}
      data-beside={besideId !== null || undefined}
      data-layout={narrow ? "narrow" : undefined}
      data-review={reviewFloating ? "floating" : undefined}
    >
      <DesktopSidebar
        id={NAVIGATION_ID}
        drawer={narrow ? (navigationOpen ? "open" : "closed") : undefined}
        inert={reviewFloating || noAccess}
        onRevealDrawer={revealNavigation}
        onCloseDrawer={closeNavigation}
        projects={state.projects}
        threads={threads}
        moods={moods}
        loaded={state.loaded}
        browserHost={runtime.host?.kind === "browser"}
        selectedProjectId={state.selectedProjectId}
        selectedThreadId={state.selectedThreadId}
        query={ui.sessionQuery}
        busy={state.busy}
        runtime={state.runtime}
        destination={ui.destination}
        settingsOpen={ui.settingsOpen}
        onDestination={(destination) => {
          closeNavigation();
          void ui.navigateTo(destination);
        }}
        onOpenSettings={() => {
          closeNavigation();
          ui.openSettings();
        }}
        onQueryChange={ui.setSessionQuery}
        onOpenProject={() => {
          void (async () => {
            if (
              (await ui.confirmDiscardInspectorDraft()) &&
              (await controller.openProject())
            ) {
              closeNavigation();
            }
          })();
        }}
        onSelectProject={(projectId) => {
          if (projectId === state.selectedProjectId) return;
          void (async () => {
            if (await ui.confirmDiscardInspectorDraft()) {
              await controller.selectProject(projectId);
            }
          })();
        }}
        onRenameProject={(projectId, displayName) =>
          controller.updateProject(projectId, { displayName })
        }
        onTrustProject={(projectId, trusted) => {
          // Trusting says first what it allows; taking it back needs no question.
          if (trusted) setTrustPromptFor(projectId);
          else void controller.updateProject(projectId, { trustState: "untrusted" });
        }}
        onRemoveProject={(projectId) => {
          void (async () => {
            if (
              projectId !== state.selectedProjectId ||
              (await ui.confirmDiscardInspectorDraft())
            ) {
              await controller.removeProject(projectId);
            }
          })();
        }}
        onCreateThread={() => {
          closeNavigation();
          void (async () => {
            if (await ui.navigateTo("threads")) await newSession();
          })();
        }}
        onSelectThread={openThread}
        onRenameThread={controller.renameThread}
        onArchiveThread={async (threadId) => {
          if (
            threadId === state.selectedThreadId &&
            !(await ui.confirmDiscardInspectorDraft())
          ) {
            return;
          }
          await controller.archiveThread(threadId);
        }}
        onDeleteThread={async (threadId) => {
          if (
            threadId === state.selectedThreadId &&
            !(await ui.confirmDiscardInspectorDraft())
          ) {
            return;
          }
          if (
            (await controller.deleteThread(threadId)) &&
            threadId === beside.opened?.threadId
          ) {
            beside.close();
          }
        }}
      />

      {navigationOpen ? (
        // A pointer target only: Escape and the menu button close it too.
        <div className={styles.navigationScrim} aria-hidden="true" onClick={closeNavigation} />
      ) : null}

      <section
        className={styles.workspace}
        data-fresh={freshSession || undefined}
        data-backdrop={backdrop ?? undefined}
        data-page={!showingThreads || undefined}
        aria-labelledby="thread-title"
        inert={navigationOpen || reviewFloating}
      >
        {backdrop ? <Backdrop kind={backdrop} /> : null}
        <button
          ref={navigationButtonRef}
          className={styles.navigationButton}
          type="button"
          aria-controls={NAVIGATION_ID}
          aria-expanded={navigationOpen}
          aria-label={t("sidebar.label", "Projects and Sessions")}
          onClick={revealNavigation}
        >
          <Menu size={18} />
        </button>
        {noAccess ? null : notice}
        {showingThreads ? (
          <>
            <ThreadHeader
              project={selectedProject}
              thread={selectedThread}
              busy={state.busy}
              inspectorOpen={inspectorVisible}
              hasActiveWork={hasPendingTurn || activeWorkflow}
              onTrustProject={() => setTrustPromptFor(selectedProject?.id ?? null)}
              onForkThread={() => {
                void (async () => {
                  if (await ui.confirmDiscardInspectorDraft()) {
                    await forkSession();
                  }
                })();
              }}
              onCreatePaperThread={() => {
                void (async () => {
                  if (await ui.confirmDiscardInspectorDraft()) {
                    await controller.createThread("paper");
                  }
                })();
              }}
              onToggleInspector={() => void ui.toggleInspector()}
              onCustomize={() => ui.openSettings("appearance")}
              reviewButtonId={REVIEW_TOGGLE_ID}
              transcriptMode={transcript.mode}
              onTranscriptModeChange={transcript.selectMode}
            />

            <section className={styles.threadViewport}>
              {!state.loaded && !selectedThread && !state.error ? null : !selectedProject ? (
                <div className={styles.startState}>
                  <BrandMark size={46} />
                  <h2>{t("app.start.title", "Open a project folder")}</h2>
                  <p>
                    {t(
                      "app.start.body",
                      "DeepCode reads, edits and tests the code in it. Sessions you started in the CLI appear here too.",
                    )}
                  </p>
                  <div className={styles.startActions}>
                    <button
                      type="button"
                      onClick={() => {
                        void (async () => {
                          if (await ui.confirmDiscardInspectorDraft()) {
                            await controller.openProject();
                          }
                        })();
                      }}
                    >
                      <FolderOpen size={16} />
                      {t("app.start.openFolder", "Open project folder")}
                    </button>
                  </div>
                </div>
              ) : !selectedThread && state.selectedThreadId ? (
                // Chosen, but not among the Sessions in use.
                <div className={styles.startState}>
                  <BrandMark size={46} />
                  <h2>{t("app.archived.title", "This Session is archived")}</h2>
                  <p>
                    {t(
                      "app.archived.body",
                      "It left the list and keeps its whole history, with anything you had typed here. Restore it to go on.",
                    )}
                  </p>
                  <div className={styles.startActions}>
                    <button
                      type="button"
                      disabled={state.busy}
                      onClick={() => void controller.reopenThread()}
                    >
                      <ArchiveRestore size={16} />
                      {t("settings.archived.restore", "Restore")}
                    </button>
                  </div>
                </div>
              ) : !selectedThread ? (
                <div className={styles.startState}>
                  <BrandMark size={46} />
                  <h2>
                    {needsTrust
                      ? t("app.trust.title", "Trust this folder first")
                      : state.deletedElsewhere
                        ? t("app.deleted.title", "This Session was deleted")
                        : t("app.noSessions.title", "No Sessions here yet")}
                  </h2>
                  <p>
                    {needsTrust
                      ? t(
                          "app.trust.body",
                          "DeepCode reads code, edits files and runs commands in {{name}} only after you say you trust it.",
                          { name: selectedProject.displayName },
                        )
                      : state.deletedElsewhere
                        ? t(
                            "app.deleted.body",
                            "It was deleted in another window or in the terminal. Choose another Session from the list, or start a new one.",
                          )
                        : t(
                            "app.noSessions.body",
                            "Say what you want done, and DeepCode works on it in {{name}}.",
                            { name: selectedProject.displayName },
                          )}
                  </p>
                  <div className={styles.startActions}>
                    {needsTrust ? (
                      <button
                        type="button"
                        onClick={() => setTrustPromptFor(selectedProject.id)}
                      >
                        <ShieldCheck size={16} />
                        {t("thread.trustFolder", "Trust folder")}
                      </button>
                    ) : (
                      <button
                        type="button"
                        onClick={() => {
                          void (async () => {
                            if (await ui.confirmDiscardInspectorDraft()) {
                              await newSession();
                            }
                          })();
                        }}
                      >
                        <SquarePen size={16} />
                        {t("app.noSessions.newThread", "New Session")}
                      </button>
                    )}
                  </div>
                </div>
              ) : threadUnreadable ? (
                <div className={styles.startState} role="alert">
                  <h2>
                    {t(
                      "app.unreadable.title",
                      "This Session can't be read right now.",
                    )}
                  </h2>
                  <p>
                    {t(
                      "app.unreadable.body",
                      "Its file is on disk but may be locked, still syncing, or damaged. Nothing was deleted: once the file can be read, the conversation opens as before.",
                    )}
                  </p>
                  <div className={styles.startActions}>
                    <button
                      type="button"
                      disabled={state.busy}
                      onClick={() => void controller.selectThread(selectedThread.id)}
                    >
                      <RotateCw size={16} />
                      {t("app.unreadable.retry", "Try again")}
                    </button>
                  </div>
                </div>
              ) : (
                <Suspense
                  fallback={
                    <LoadingSurface>
                      {t("app.loading.session", "Loading Session…")}
                    </LoadingSurface>
                  }
                >
                  <SessionFolderContext.Provider value={selectedThread.workspacePath}>
                    <ThreadConversation
                      key={selectedThread.id}
                      paper={selectedThread.mode === "paper"}
                      turns={state.turns}
                      items={state.items}
                      approvals={state.approvals}
                      plansByTurnId={state.plansByTurnId}
                      contextChanges={state.contextChanges}
                      goalOutcome={state.goalOutcome}
                      historyLoaded={state.historyLoaded}
                      selectedItemId={state.selectedItemId}
                      transcriptMode={transcript.mode}
                      busy={state.busy}
                      canRetry={agentExecutionEnabled && !hasPendingTurn}
                      noRewind={
                        hasPendingTurn
                          ? t("turn.rewindLater", "You can go back once the work is done")
                          : agentExecutionEnabled
                            ? null
                            : (disabledReason ?? "")
                      }
                      sent={state.sent}
                      heldBy={heldBy}
                      onOpenThread={openThread}
                      onSelectItem={controller.selectItem}
                      onOpenInspector={ui.openInspector}
                      onRespondToApproval={(approvalId, decision) =>
                        void controller.respondToApproval(approvalId, decision)
                      }
                      onRetryTurn={(turnId) => void controller.retryTurn(turnId)}
                      onOpenModelSettings={() => ui.openSettings("models")}
                      onCancelQueuedTurn={(turnId) =>
                        void controller.interruptTurn(turnId)
                      }
                      onRewind={setRewindTo}
                    />
                  </SessionFolderContext.Provider>
                </Suspense>
              )}
            </section>

            {selectedThread?.mode === "paper" ? (
              <Suspense
                fallback={
                  <LoadingSurface compact>
                    {t("app.loading.workflow", "Loading workflow controls…")}
                  </LoadingSurface>
                }
              >
                <WorkflowComposer
                  key={selectedThread.id}
                  threadId={selectedThread.id}
                  editable={composerEditable}
                  enabled={agentExecutionEnabled}
                  busy={state.busy}
                  workflow={latestWorkflow}
                  disabledReason={disabledReason}
                  onPickFile={controller.pickWorkflowFile}
                  onStart={controller.startWorkflow}
                  onRetry={controller.retryWorkflow}
                  onRespond={controller.respondToWorkflow}
                  onInterrupt={() => void controller.interrupt()}
                />
              </Suspense>
            ) : selectedThread ? (
              <SessionFolderContext.Provider value={selectedThread.workspacePath}>
                <Composer
                  key={selectedThread.id}
                  editable={composerEditable}
                  connected={connected}
                  canExecute={agentExecutionEnabled}
                  busy={state.busy}
                  conversationStarted={state.turns.some(
                    (turn) => turn.threadId === selectedThread.id,
                  )}
                  executingTurn={activeTurn}
                  queuedTurns={queuedTurns}
                  runtime={runtime}
                  project={selectedProject}
                  thread={selectedThread}
                  settings={state.settings}
                  goal={state.goal}
                  goalOutcome={state.goalOutcome}
                  goalReviews={state.goalReviews}
                  goalTurns={
                    state.goal
                      ? state.turns.filter(
                          (turn) => turn.goalId === state.goal?.id,
                        )
                      : []
                  }
                  contextUse={
                    state.contextUse && contextProfile
                      ? {
                          tokens: state.contextUse.tokens,
                          window: contextProfile.contextWindow,
                        }
                      : null
                  }
                  disabledReason={disabledReason}
                  onOpenModelSettings={() => ui.openSettings("models")}
                  onModelChange={(
                    connectionId,
                    model,
                    reasoningEffort,
                    contextWindow,
                  ) =>
                    void controller.setThreadExecution(
                      connectionId,
                      model,
                      reasoningEffort,
                      contextWindow,
                    )
                  }
                  onAccessPresetChange={controller.setAccessPreset}
                  onSetGoal={controller.setGoal}
                  onPauseGoal={controller.pauseGoal}
                  onResumeGoal={controller.resumeGoal}
                  onContinueGoal={controller.continueGoal}
                  onClearGoal={controller.clearGoal}
                  onConfirmGoalChecks={controller.confirmGoalChecks}
                  onDismissGoalChecks={controller.dismissGoalChecks}
                  onSelectGoalEvidence={(itemId) => {
                    controller.selectItem(itemId);
                    ui.openInspector("details");
                  }}
                  onCommand={runComposerCommand}
                  onSend={controller.sendTurn}
                  onQueue={controller.queueTurn}
                  onInterrupt={() => void controller.interrupt()}
                  notice={
                    <RewindNotice
                      rewound={controller.rewound}
                      busy={state.busy || !agentExecutionEnabled}
                      onUndo={async () => {
                        const undone = controller.rewound;
                        const kept = await controller.undoRewind();
                        // Its button is gone: on to the message box.
                        if (kept && undone) focusComposer(undone.turn.threadId);
                        return kept;
                      }}
                    />
                  }
                  launchIntent={composerIntent}
                  onLaunchIntentConsumed={() => setComposerIntent(null)}
                />
              </SessionFolderContext.Provider>
            ) : null}
          </>
        ) : (
          <Suspense
            fallback={
              <LoadingSurface>
                {t("app.loading.workspace", "Loading workspace…")}
              </LoadingSurface>
            }
          >
            <ManagementWorkspace
              destination={ui.destination}
              onDestination={(destination) => void ui.navigateTo(destination)}
              runtime={runtime}
              project={selectedProject}
              onThreadCreated={controller.registerThread}
              onOpenThread={openThread}
              onCreateSkill={async (skill) => {
                if (!(await ui.navigateTo("threads"))) return;
                const created = await controller.createThread(
                  "code",
                  t("skills.create", "Create Skill"),
                );
                if (!created) return;
                setComposerIntent({
                  threadId: created.id,
                  prompt: t(
                    "skills.createPrompt",
                    skill.defaultPrompt ??
                      `Use $${skill.name} to create a focused reusable Skill for this project.`,
                  ),
                  skillIds: [skill.id],
                });
              }}
              onTry={tryPrompt}
              onDirtyChange={ui.setInspectorDirty}
            />
          </Suspense>
        )}
        {showingThreads && selectedThread ? <ConversationSplitter /> : null}
        {/* The page beside shares this window's. */}
        {EMBEDDED ? null : (
          <Companion
            runtime={runtime}
            connected={connected}
            projects={state.projects}
            threads={threads}
            moods={moods}
            viewed={[viewedId, besideId]}
            page={`${ui.destination} ${viewedId} ${freshSession}`}
            small={ui.destination !== "threads"}
            onOpenThread={openThread}
            onCustomize={() => ui.openSettings("companion")}
          />
        )}
        {carrying && canStandBeside ? (
          <div
            className={styles.dropBeside}
            onDragOver={(event) => event.preventDefault()}
            onDrop={(event) => {
              event.preventDefault();
              setCarrying(false);
              const threadId = event.dataTransfer.getData(SESSION_DRAG);
              if (threadId) beside.open(threadId);
            }}
          >
            {t("session.dropBeside", "Drop here to open beside")}
          </div>
        ) : null}
      </section>
      {besideId !== null && beside.opened ? (
        <BesidePane
          key={beside.opened.turn}
          threadId={beside.opened.source}
          frame={beside.frame}
        />
      ) : null}

      {reviewFloating ? (
        <div
          className={styles.reviewScrim}
          aria-hidden="true"
          onClick={() => void ui.closeInspector()}
        />
      ) : null}
      {inspectorVisible ? (
        <section
          id={REVIEW_PANEL_ID}
          tabIndex={-1}
          className={styles.reviewPane}
          aria-label={t("app.reviewPanel", "Review panel")}
        >
          <Suspense
            fallback={
              <LoadingSurface>
                {t("app.loading.review", "Loading review…")}
              </LoadingSurface>
            }
          >
            <Inspector
              runtime={runtime}
              thread={inspectedThread}
              trusted={selectedProject?.trustState === "trusted"}
              historyLoaded={state.historyLoaded || threadUnreadable}
              turns={state.turns}
              items={state.items}
              workflows={state.workflows}
              artifacts={state.artifacts}
              selectedItemId={state.selectedItemId}
              tab={ui.inspectorTab}
              requestedFile={ui.requestedFile}
              onFileOpened={ui.fileOpened}
              onSelectItem={controller.selectItem}
              onTabChange={ui.setInspectorTab}
              onDirtyChange={ui.setInspectorDirty}
              onClose={() => void ui.closeInspector()}
            />
          </Suspense>
        </section>
      ) : null}

      {ui.settingsOpen ? (
        <Suspense fallback={null}>
          <SettingsDialog
            initialSection={ui.settingsSection}
            runtime={runtime}
            project={selectedProject}
            settings={state.settings}
            busy={state.busy}
            error={state.error}
            onRefresh={controller.refreshSettings}
            onUpdate={controller.updateSettings}
            onRestoreThread={controller.restoreThread}
            onTry={(prompt) => {
              ui.closeSettings();
              tryPrompt(prompt);
            }}
            onClose={ui.closeSettings}
            // Opened from the drawer, its button is hidden once it closes.
            returnFocus={narrow ? navigationButtonRef : undefined}
          />
        </Suspense>
      ) : null}

      {rewindTurn ? (
        <RewindDialog
          key={rewindTurn.id}
          runtime={runtime}
          turn={rewindTurn}
          onRewound={(rewind) => {
            // One step further back: that message is in the box no more.
            if (controller.rewound) takeOutOfDraft(controller.rewound.turn);
            returnToDraft(rewindTurn);
            controller.showRewind(rewindTurn.threadId, rewind);
            // By now another Session may be asking.
            setRewindTo((asked) => (asked === rewindTurn.id ? null : asked));
            focusComposer(rewindTurn.threadId);
          }}
          onCancel={() => setRewindTo(null)}
        />
      ) : null}

      {trustPrompt?.trustState === "untrusted" ? (
        <TrustFolderDialog
          runtime={runtime}
          project={trustPrompt}
          // Both belong to the open project; for another one the dialog
          // names the default instead.
          thread={trustPrompt === selectedProject ? selectedThread : null}
          settings={trustPrompt === selectedProject ? state.settings : null}
          busy={state.busy}
          onCancel={() => setTrustPromptFor(null)}
          onConfirm={() => {
            setTrustPromptFor(null);
            void (async () => {
              await controller.updateProject(trustPrompt.id, { trustState: "trusted" });
              if (trustPrompt === selectedProject && !selectedThread) {
                await newSession();
              }
            })();
          }}
        />
      ) : null}
    </main>
  );
  return (
    <SessionWindowsContext.Provider value={windows}>
      <OpenFileContext.Provider value={ui.openFile}>{shell}</OpenFileContext.Provider>
      {noAccess ? notice : null}
    </SessionWindowsContext.Provider>
  );
}
