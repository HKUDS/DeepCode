import { useEffect, useMemo, useRef, useState } from "react";
import { Download, X } from "lucide-react";
import { useTranslation } from "react-i18next";

import type {
  Artifact,
  Item,
  Thread,
  Turn,
  WorkflowRun,
} from "../../generated/app-server";
import type { ClientRuntime } from "../../rpc/contracts";
import type { DesktopInspectorTab } from "../../app/useDesktopUi";
import { useUnsavedEdits } from "../../app/useUnsavedEdits";
import { confirmAction } from "../../platform/confirmAction";
import { TerminalPanel } from "../workbench/TerminalPanel";
import { useCodeWorkbench } from "../workbench/useCodeWorkbench";
import { ArtifactsPanel } from "./ArtifactsPanel";
import { ChangesPanel } from "./ChangesPanel";
import { DetailsPanel } from "./DetailsPanel";
import { FilesPanel } from "./FilesPanel";
import { TestsPanel } from "./TestsPanel";
import styles from "./Inspector.module.css";

interface InspectorProps {
  runtime: ClientRuntime;
  thread: Thread | null;
  trusted: boolean;
  historyLoaded: boolean;
  turns: Turn[];
  items: Item[];
  workflows: WorkflowRun[];
  artifacts: Artifact[];
  selectedItemId: string | null;
  tab: DesktopInspectorTab;
  /** A file asked for from the conversation. */
  requestedFile: string | null;
  onFileOpened(): void;
  onSelectItem(itemId: string): void;
  onTabChange(tab: DesktopInspectorTab): void;
  onDirtyChange(dirty: boolean): void;
  onClose(): void;
}

const tabs: DesktopInspectorTab[] = [
  "changes",
  "files",
  "artifacts",
  "tests",
  "terminal",
  "details",
];

export function Inspector({
  runtime,
  thread,
  trusted,
  historyLoaded,
  turns,
  items,
  workflows,
  artifacts,
  selectedItemId,
  tab,
  requestedFile,
  onFileOpened,
  onSelectItem,
  onTabChange,
  onDirtyChange,
  onClose,
}: InspectorProps) {
  const { t } = useTranslation();
  const workbench = useCodeWorkbench(runtime, thread);
  const selected = items.find((item) => item.id === selectedItemId) ?? null;
  const dirty = Boolean(
    workbench.file && workbench.draft !== workbench.file.content,
  );
  const latestTurn = useMemo(
    () =>
      [...turns]
        .sort((left, right) => right.ordinal - left.ordinal)
        .find((turn) =>
          ["completed", "failed", "interrupted"].includes(turn.status),
        ) ?? null,
    [turns],
  );
  const latestWorkflow = useMemo(
    () =>
      [...workflows].sort((left, right) =>
        right.updatedAt.localeCompare(left.updatedAt),
      )[0] ?? null,
    [workflows],
  );
  const hasActiveTurn = turns.some((turn) =>
    ["queued", "running", "waiting_approval"].includes(turn.status),
  );

  // The panel shows the folder as the work leaves it: read it again after
  // each file change, when a Turn ends, and when some are taken back. What the
  // user did meanwhile, as in the terminal, shows when a tab is opened. The
  // history of a Session arrives bit by bit, and is waited for.
  const progress = `${thread?.id}:${tab}:${hasActiveTurn}:${turns.length}:${
    items.filter(
      (item) => item.kind === "file_change" && item.status === "completed",
    ).length
  }`;
  const seenProgress = useRef<string | null>(progress);
  useEffect(() => {
    // It arrives anew after a lost connection, and the folder is read with it.
    if (!historyLoaded) seenProgress.current = null;
    if (!historyLoaded || seenProgress.current === progress) return;
    seenProgress.current = progress;
    void workbench.refresh();
  }, [historyLoaded, progress, workbench]);

  useUnsavedEdits(dirty, onDirtyChange);

  // Every way of opening a file goes through here: another file replaces
  // the editor draft, so ask first.
  const openFile = async (path: string): Promise<boolean> => {
    // The file being edited is shown with its draft as it stands.
    if (dirty && workbench.file?.path === path) return true;
    if (
      dirty &&
      !(await confirmAction(
        t(
          "confirm.discardDraft.openFile",
          "Discard the unsaved editor draft and open another file? Your edits cannot be recovered.",
        ),
        {
          confirmLabel: t("confirm.discardDraft.confirm", "Discard draft"),
        },
      ))
    ) {
      return false;
    }
    return workbench.openFile(path);
  };

  const openChangedFile = (path: string) => {
    onTabChange("files");
    void openFile(path);
  };

  const [linked, setLinked] = useState(0);
  useEffect(() => {
    if (requestedFile === null) return;
    onFileOpened();
    void openFile(requestedFile).then((shown) => {
      if (shown) setLinked((count) => count + 1);
    });
  });

  const notText =
    workbench.notText?.error === workbench.error ? workbench.notText : null;

  const badge = (candidate: DesktopInspectorTab): number | null => {
    if (candidate === "changes") return workbench.diffs.length || null;
    if (candidate === "artifacts") return artifacts.length || null;
    return null;
  };

  const TAB_LABELS: Record<string, string> = {
    changes: t("inspector.tab.changes", "changes"),
    files: t("inspector.tab.files", "files"),
    artifacts: t("inspector.tab.artifacts", "artifacts"),
    tests: t("inspector.tab.tests", "tests"),
    terminal: t("inspector.tab.terminal", "terminal"),
    details: t("inspector.tab.details", "details"),
  };

  // These two have something to say only at times.
  const shown = tabs.filter(
    (candidate) =>
      candidate === tab ||
      (candidate === "artifacts"
        ? artifacts.length > 0 || latestWorkflow !== null
        : candidate === "details"
          ? selected !== null
          : true),
  );

  return (
    <aside className={styles.inspector} aria-label={t("inspector.label", "Inspector")}>
      <div className={styles.tabs} role="tablist" aria-label={t("inspector.views", "Inspector views")}>
        {shown.map((candidate) => (
          <button
            key={candidate}
            type="button"
            role="tab"
            aria-selected={tab === candidate}
            onClick={() => onTabChange(candidate)}
          >
            {TAB_LABELS[candidate] ?? candidate}
            {badge(candidate) ? <small>{badge(candidate)}</small> : null}
          </button>
        ))}
      </div>
      <button
        className={styles.close}
        type="button"
        onClick={onClose}
        aria-label={t("inspector.closeReview", "Close review panel")}
      >
        <X size={16} />
      </button>

      <div className={styles.panel}>
        {workbench.error ? (
          <div className={styles.error} role="alert">
            <span>{workbench.error}</span>
            {notText && workbench.downloadFile ? (
              <button
                type="button"
                onClick={() => void workbench.downloadFile?.(notText.path)}
                aria-label={t("inspector.files.download", "Download")}
                title={t("inspector.files.download", "Download")}
              >
                <Download size={14} />
              </button>
            ) : null}
            <button
              type="button"
              onClick={workbench.dismissError}
              aria-label={t("runtime.dismissError", "Dismiss error")}
              title={t("runtime.dismissError", "Dismiss error")}
            >
              <X size={14} />
            </button>
          </div>
        ) : null}
        {tab === "changes" ? (
          <ChangesPanel
            thread={thread}
            trusted={trusted}
            hasActiveTurn={hasActiveTurn}
            workbench={workbench}
            onOpenFile={openChangedFile}
          />
        ) : null}
        {tab === "files" ? (
          <FilesPanel
            key={thread?.id}
            runtime={runtime}
            threadId={thread?.id ?? null}
            trusted={trusted}
            hasActiveTurn={hasActiveTurn}
            workbench={workbench}
            linked={linked}
            onOpenFile={openFile}
          />
        ) : null}
        {tab === "artifacts" ? (
          <ArtifactsPanel
            key={`artifacts:${thread?.id ?? "no-thread"}`}
            runtime={runtime}
            workflow={latestWorkflow}
            artifacts={artifacts}
          />
        ) : null}
        {tab === "tests" ? (
          <TestsPanel
            trusted={trusted}
            hasActiveTurn={hasActiveTurn}
            latestTurn={latestTurn}
            workbench={workbench}
          />
        ) : null}
        {/* Sibling keys must differ: with one shared key React keeps the
            Artifacts panel mounted beside every other tab. */}
        <TerminalPanel
          key={`terminal:${thread?.id ?? "no-thread"}`}
          runtime={runtime}
          threadId={thread?.id ?? null}
          enabled={trusted}
          active={tab === "terminal"}
        />
        {tab === "details" ? (
          <DetailsPanel
            selected={selected}
            items={items}
            folder={thread?.workspacePath ?? null}
            onSelectItem={onSelectItem}
          />
        ) : null}
      </div>
    </aside>
  );
}
