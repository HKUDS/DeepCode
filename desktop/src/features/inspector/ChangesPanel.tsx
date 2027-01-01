import { ChevronRight, GitBranch, RefreshCw, SquarePen, Undo2 } from "lucide-react";
import { useTranslation } from "react-i18next";

import type { FileDiff, Thread } from "../../generated/app-server";
import { confirmAction } from "../../platform/confirmAction";
import { fileName, normalizedPath } from "../execution/contextFiles";
import type { CodeWorkbenchController } from "../workbench/useCodeWorkbench";
import { InspectorEmpty } from "./InspectorEmpty";
import styles from "./Inspector.module.css";

/** As many changed files as the service lists. */
const LISTED = 500;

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
    if (!thread) return;
    // What could not be read may hold changes as well.
    const dirty = !workbench.git || workbench.git.entries.length > 0;
    const branch = `deepcode/${thread.id}`;
    if (
      !(await confirmAction(
        dirty
          ? t(
              "inspector.changes.cleanConfirm",
              "Remove this worktree and permanently discard its uncommitted changes? Commits made in it stay on the branch {{branch}} and are not in the project until you merge them. Everything else in its folder is deleted, also files that Git ignores.",
              { branch },
            )
          : t(
              "inspector.changes.removeConfirm",
              "Remove this worktree? Commits made in it stay on the branch {{branch}} and are not in the project until you merge them. Everything else in its folder is deleted, also files that Git ignores.",
              { branch },
            ),
        {
          confirmLabel: t("inspector.changes.removeWorktree", "Remove worktree"),
          destructive: true,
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
          { path: renamed(file.originalPath, path) },
        ),
        {
          confirmLabel: t("inspector.changes.discardChanges", "Discard changes"),
          destructive: true,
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
          {workbench.git
            ? (workbench.git.branch ??
              t("inspector.changes.noBranch", "No Git branch"))
            : workbench.loading
              ? t("inspector.changes.loading", "Reading the changes…")
              : t("inspector.changes.unreadable", "Changes cannot be shown")}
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
            // A file taken out of Git but kept is listed twice: deleted, and new.
            <div key={`${file.status} ${file.path}`} className={styles.fileDiff}>
              <details open={opensAtOnce(file, workbench.diffs.length)}>
                <summary title={renamed(file.originalPath, file.path)}>
                  <ChevronRight size={14} aria-hidden="true" />
                  <strong data-status={file.status}>
                    {renamed(
                      file.originalPath && fileName(file.originalPath),
                      fileName(file.path),
                    )}
                  </strong>
                  <small>
                    {renamed(
                      file.originalPath && folderOf(file.originalPath),
                      folderOf(file.path),
                    )}
                  </small>
                  <span className={styles.lines}>
                    {file.additions + file.deletions ? (
                      <>
                        <b>+{file.additions}</b> <i>−{file.deletions}</i>
                      </>
                    ) : null}
                  </span>
                </summary>
                {!file.hunks.length ? (
                  <p className={styles.binaryNotice}>
                    {isRepository(file)
                      ? t(
                          "inspector.changes.repository",
                          "A Git repository of its own. What changed in it is not shown here.",
                        )
                      : file.binary
                        ? t(
                            "inspector.changes.binary",
                            "Binary or very large file, its content is not shown",
                          )
                        : file.additions + file.deletions
                          ? t("inspector.changes.tooLong", "Too much to show here.")
                          : t("inspector.changes.sameLines", "No line changed.")}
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
                  disabled={
                    file.binary || file.status === "deleted" || isRepository(file)
                  }
                  onClick={() => onOpenFile(file.path)}
                  aria-label={t("inspector.changes.openInEditor", "Open in editor")}
                  title={t("inspector.changes.openInEditor", "Open in editor")}
                >
                  <SquarePen size={14} />
                </button>
                {isRepository(file) ? null : (
                  <button
                    type="button"
                    disabled={!trusted || hasActiveTurn || workbench.loading}
                    onClick={() => void discardFile(file.path, file.revision)}
                    aria-label={t("inspector.changes.discardFile", "Discard file")}
                    title={t("inspector.changes.discardFile", "Discard file")}
                  >
                    <Undo2 size={14} />
                  </button>
                )}
              </div>
            </div>
          ))}
          {workbench.diffs.length >= LISTED ? (
            <p className={styles.note}>
              {t(
                "inspector.changes.truncated",
                "Only the first {{count}} changed files are listed.",
                { count: LISTED },
              )}
            </p>
          ) : null}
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

function folderOf(path: string): string {
  return normalizedPath(path).split("/").slice(0, -1).join("/");
}

/** "old → new", or the one name there is. */
function renamed(from: string | null, to: string): string {
  return from === null || from === to ? to : `${from || "."} → ${to || "."}`;
}

/** Git lists a new folder only where it is a repository, and does not look into it. */
function isRepository(file: FileDiff): boolean {
  return file.path.endsWith("/");
}

/** A handful of small changes is read at once; more is a list to pick from. */
function opensAtOnce(file: FileDiff, files: number): boolean {
  return !file.binary && files <= 8 && file.additions + file.deletions <= 200;
}
