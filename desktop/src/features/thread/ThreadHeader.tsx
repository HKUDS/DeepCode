import {
  ChevronDown,
  FolderX,
  AppWindow,
  GitFork,
  Palette,
  PanelRight,
  ScrollText,
  ShieldCheck,
  ShieldAlert,
  X,
} from "lucide-react";
import { useContext, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { isRecoveredHistoryProject } from "../../app/projectPresentation";
import type { Project, Thread } from "../../generated/app-server";
import { EMBEDDED } from "../../app/sessionAddress";
import { sessionTitle } from "../../app/sessionTitle";
import { closeBeside, SessionWindowsContext } from "../../app/sessionWindows";
import { Dialog } from "../../components/Dialog";
import { TranscriptModePicker } from "../execution/TranscriptModePicker";
import type { TranscriptMode } from "./transcriptMode";
import styles from "./ThreadHeader.module.css";

interface ThreadHeaderProps {
  project: Project | null;
  thread: Thread | null;
  busy: boolean;
  inspectorOpen: boolean;
  hasActiveWork: boolean;
  onTrustProject(): void;
  onForkThread(): void;
  onCreatePaperThread(): void;
  onToggleInspector(): void;
  onCustomize(): void;
  transcriptMode: TranscriptMode;
  onTranscriptModeChange(mode: TranscriptMode): void;
  /** Focus returns here when the floating review panel closes. */
  reviewButtonId?: string;
}

function workspaceLabel(thread: Thread | null, project: Project | null, t: (key: string, defaultValue: string) => string): string {
  if (isRecoveredHistoryProject(project)) return t("thread.folderUnavailable", "Folder unavailable");
  const path = thread?.workspacePath ?? project?.canonicalPath;
  if (!path) return t("thread.noLocalFolder", "No local folder");
  const parts = path.split("/").filter(Boolean);
  return parts.at(-1) ?? path;
}

export function ThreadHeader({
  project,
  thread,
  busy,
  inspectorOpen,
  hasActiveWork,
  onTrustProject,
  onForkThread,
  onCreatePaperThread,
  onToggleInspector,
  onCustomize,
  transcriptMode,
  onTranscriptModeChange,
  reviewButtonId,
}: ThreadHeaderProps) {
  const { t } = useTranslation();
  const { openWindow } = useContext(SessionWindowsContext);
  const menuRef = useRef<HTMLDivElement | null>(null);
  const menuButtonRef = useRef<HTMLButtonElement | null>(null);
  const [menuOpen, setMenuOpen] = useState(false);
  const recoveredHistory = isRecoveredHistoryProject(project);
  const title = thread
    ? sessionTitle(thread.title, t)
    : t("thread.startThread", "Start a local coding Session");
  const root = recoveredHistory
    ? t("thread.previousSessions", "Previous Sessions")
    : (project?.displayName ?? "DeepCode");
  const workspace = thread ? workspaceLabel(thread, project, t) : null;
  const trusted = project?.trustState === "trusted" && !recoveredHistory;
  const run = (action: () => void) => () => {
    setMenuOpen(false);
    action();
  };
  return (
    <header className={styles.header} data-empty={!thread || undefined}>
      <div className={styles.identity}>
        <div className={styles.breadcrumb}>
          <span>{root}</span>
          {/* A Session usually opens at the project root, and then both
              segments are the same folder name — "Test_workbench /
              Test_workbench" reads as a bug. The trail only earns its second
              step when the Session actually sits somewhere else. */}
          {workspace && workspace !== root ? (
            <>
              <i aria-hidden="true">/</i>
              <span>{workspace}</span>
            </>
          ) : null}
          <i aria-hidden="true">/</i>
        </div>
        <h1 id="thread-title" title={title}>
          {title}
        </h1>
        {thread ? (
          <div className={styles.menuRoot} ref={menuRef}>
            <button
              ref={menuButtonRef}
              type="button"
              className={styles.menuButton}
              aria-label={t("thread.options", "Session options")}
              title={t("thread.options", "Session options")}
              aria-haspopup="dialog"
              aria-expanded={menuOpen}
              onClick={() => setMenuOpen((open) => !open)}
            >
              <ChevronDown size={14} />
            </button>
            {menuOpen ? (
              <Dialog
                className={styles.menu}
                label={t("thread.options", "Session options")}
                anchor={menuButtonRef}
                dismissOnPressOutside={menuRef}
                onClose={() => setMenuOpen(false)}
              >
                {trusted ? (
                  <>
                    <button
                      type="button"
                      onClick={run(onForkThread)}
                      disabled={busy || hasActiveWork}
                      title={t("thread.forkTooltip", "Fork into an isolated worktree")}
                    >
                      <GitFork size={16} />
                      {t("thread.fork", "Fork")}
                    </button>
                    {thread.mode !== "paper" ? (
                      <button
                        type="button"
                        onClick={run(onCreatePaperThread)}
                        disabled={busy || hasActiveWork}
                        title={t("thread.paperTooltip", "Create a Paper2Code Session")}
                      >
                        <ScrollText size={16} />
                        {t("thread.paper", "New Paper2Code Session")}
                      </button>
                    ) : null}
                  </>
                ) : null}
                {openWindow ? (
                  <button type="button" onClick={run(() => openWindow(thread.id))}>
                    <AppWindow size={16} />
                    {t("session.openWindow", "Open in a new window")}
                  </button>
                ) : null}
                <button type="button" onClick={run(onCustomize)}>
                  <Palette size={16} />
                  {t("thread.customize", "Customize this page")}
                </button>
                <TranscriptModePicker
                  mode={transcriptMode}
                  onChange={onTranscriptModeChange}
                />
                {trusted ? (
                  <p title={t("thread.trustedTooltip", "Execution is allowed in this folder")}>
                    <ShieldCheck size={16} />
                    {t("thread.trusted", "Trusted")}
                  </p>
                ) : null}
              </Dialog>
            ) : null}
          </div>
        ) : null}
      </div>

      <div className={styles.actions}>
        {recoveredHistory ? (
          <span
            className={styles.unavailableState}
            title={t("thread.folderUnavailableTooltip", "The original Session folder is no longer available")}
          >
            <FolderX size={14} />
            {t("thread.folderUnavailable", "Folder unavailable")}
          </span>
        ) : thread && project?.trustState === "untrusted" ? (
          <button
            className={styles.attentionAction}
            type="button"
            onClick={onTrustProject}
            disabled={busy}
          >
            <ShieldAlert size={16} />
            {t("thread.trustFolder", "Trust folder")}
          </button>
        ) : null}

        {thread ? (
          <button
            className={styles.reviewAction}
            type="button"
            id={reviewButtonId}
            data-active={inspectorOpen}
            onClick={onToggleInspector}
            aria-pressed={inspectorOpen}
            aria-label={t("thread.review", "Review")}
            title={inspectorOpen ? t("thread.closeReview", "Close review panel") : t("thread.openReview", "Open review panel")}
          >
            <PanelRight size={17} strokeWidth={1.7} />
          </button>
        ) : null}
        {EMBEDDED ? (
          <button
            className={styles.reviewAction}
            type="button"
            onClick={closeBeside}
            aria-label={t("session.closeBeside", "Close this side")}
            title={t("session.closeBeside", "Close this side")}
          >
            <X size={17} strokeWidth={1.7} />
          </button>
        ) : null}
      </div>
    </header>
  );
}
