import { ChevronRight, GitBranch, RefreshCw, SquarePen, Undo2 } from "lucide-react";
import { useTranslation } from "react-i18next";

import type { FileDiff, Thread } from "../../generated/app-server";
import { confirmAction } from "../../platform/confirmAction";
import { fileName } from "../execution/contextFiles";
import type { CodeWorkbenchController } from "../workbench/useCodeWorkbench";
import { InspectorEmpty } from "./InspectorEmpty";
import styles from "./Inspector.module.css";

interface ChangesPanelProps {
  thread: Thread | null;
  trusted: boolean;
  hasActiveTurn: boolean;
  workbench: CodeWorkbenchController;
  onOpenFile(path: string): void;
}

export function ChangesPanel({
  thread,
  trusted,
  hasActiveTurn,
  workbench,
  onOpenFile,
}: ChangesPanelProps) {
  const { t } = useTranslation();
  const cleanWorktree = async () => {
    const dirty = Boolean(workbench.git?.entries.length);
    if (
      dirty &&
      !(await confirmAction(
        t(
          "inspector.changes.cleanConfirm",
          "This worktree has uncommitted changes. Permanently remove it and discard them?",
        ),
        {
          confirmLabel: t("inspector.changes.removeWorktree", "Remove worktree"),
        },
      ))
    ) {
      return;
    }
    await workbench.removeWorktree(dirty);
  };

  const discardFile = async (path: string, revision: string) => {
    const file = workbench.diffs.find(
      (candidate) => candidate.path === path && candidate.revision === revision,
    );
    if (
      !file ||
      !(await confirmAction(
        t(
          "inspector.changes.discardConfirm",
          "Discard every staged and unstaged change to {{path}}? This cannot be undone.",
          { path },
        ),
        {
          confirmLabel: t("inspector.changes.discardChanges", "Discard changes"),
        },
      ))
    ) {
      return;
    }
    await workbench.discardChange(file);
  };

  const total = (kind: "additions" | "deletions") =>
    workbench.diffs.reduce((sum, file) => sum + file[kind], 0);

  return (
    <div className={styles.content}>
      <div className={styles.heading}>
        <GitBranch size={14} aria-hidden="true" />
        <strong title={workbench.git?.branch ?? undefined}>
          {workbench.git?.branch ??
            (workbench.loading
              ? t("inspector.changes.loading", "Reading the changes…")
              : t("inspector.changes.noBranch", "No Git branch"))}
        </strong>
        {workbench.diffs.length ? (
          <span className={styles.lines}>
            <b>+{total("additions")}</b> <i>−{total("deletions")}</i>
          </span>
        ) : null}
        <button
          type="button"
          onClick={() => void workbench.refresh()}
          disabled={workbench.loading}
          aria-label={t("inspector.changes.refresh", "Refresh")}
          title={t("inspector.changes.refresh", "Refresh")}
        >
          <RefreshCw size={14} />
        </button>
      </div>

      {hasActiveTurn ? (
        <p className={styles.note}>
          {t(
            "inspector.changes.locked",
            "File changes and worktree operations are locked while a Turn is active.",
          )}
        </p>
      ) : null}

      {workbench.gitError ? (
        <InspectorEmpty label={workbench.gitError} />
      ) : workbench.diffs.length ? (
        <div className={styles.diffList}>
          {workbench.diffs.map((file) => (
            <div key={file.path} className={styles.fileDiff}>
              <details open={opensAtOnce(file, workbench.diffs.length)}>
                <summary title={file.path}>
                  <ChevronRight size={14} aria-hidden="true" />
                  <strong data-status={file.status}>{fileName(file.path)}</strong>
                  <small>{file.path.split("/").slice(0, -1).join("/")}</small>
                  <span className={styles.lines}>
                    {file.binary ? null : (
                      <>
                        <b>+{file.additions}</b> <i>−{file.deletions}</i>
                      </>
                    )}
                  </span>
                </summary>
                {file.binary ? (
                  <p className={styles.binaryNotice}>
                    {t("inspector.changes.binary", "Binary file changed")}
                  </p>
                ) : (
                  <div className={styles.diffLines}>
                    {file.hunks.map((hunk, hunkIndex) => (
                      <div key={`${file.path}-${hunkIndex}`}>
                        {hunkIndex > 0 ? (
                          <div className={styles.hunkGap} aria-hidden="true">
                            ⋯
                          </div>
                        ) : null}
                        {hunk.lines.map((line, lineIndex) => (
                          <div
                            className={styles.diffLine}
                            data-kind={line.kind}
                            key={`${line.kind}-${lineIndex}`}
                          >
                            <span>{line.newLine ?? line.oldLine ?? ""}</span>
                            <code>
                              {line.kind === "addition"
                                ? "+"
                                : line.kind === "deletion"
                                  ? "−"
                                  : " "}
                              {line.text}
                            </code>
                          </div>
                        ))}
                      </div>
                    ))}
                  </div>
                )}
              </details>
              <div className={styles.fileActions}>
                <button
                  type="button"
                  disabled={file.binary || file.status === "deleted"}
                  onClick={() => onOpenFile(file.path)}
                  aria-label={t("inspector.changes.openInEditor", "Open in editor")}
                  title={t("inspector.changes.openInEditor", "Open in editor")}
                >
                  <SquarePen size={14} />
                </button>
                <button
                  type="button"
                  disabled={!trusted || hasActiveTurn || workbench.loading}
                  onClick={() => void discardFile(file.path, file.revision)}
                  aria-label={t("inspector.changes.discardFile", "Discard file")}
                  title={t("inspector.changes.discardFile", "Discard file")}
                >
                  <Undo2 size={14} />
                </button>
              </div>
            </div>
          ))}
        </div>
      ) : workbench.loading ? null : (
        <InspectorEmpty
          label={t("inspector.changes.clean", "Working tree is clean.")}
        />
      )}

      {thread?.worktreePath ? (
        <div className={styles.worktree}>
          <p>
            <strong>{t("inspector.changes.isolated", "Isolated worktree")}</strong>
            <span title={thread.worktreePath}>{thread.worktreePath}</span>
          </p>
          <button
            type="button"
            disabled={!trusted || hasActiveTurn || workbench.loading}
            onClick={() => void cleanWorktree()}
          >
            {t("inspector.changes.cleanWorktree", "Clean worktree")}
          </button>
        </div>
      ) : workbench.git ? (
        <div className={styles.worktree}>
          <p>
            {t(
              "inspector.changes.isolateHint",
              "Give this Session its own copy of the folder, apart from yours.",
            )}
          </p>
          <button
            type="button"
            onClick={() => void workbench.createWorktree()}
            disabled={!trusted || hasActiveTurn || workbench.loading}
          >
            {t("inspector.changes.isolate", "Isolate this Session in a worktree")}
          </button>
        </div>
      ) : null}
    </div>
  );
}

/** A handful of small changes is read at once; more is a list to pick from. */
function opensAtOnce(file: FileDiff, files: number): boolean {
  return !file.binary && files <= 8 && file.additions + file.deletions <= 200;
}
