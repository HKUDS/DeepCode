import {
  AppWindow,
  Archive,
  Columns2,
  MoreHorizontal,
  Pencil,
  Trash2,
} from "lucide-react";
import { useContext, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import type { Mood } from "../../app/attention";
import { SESSION_DRAG, SessionWindowsContext } from "../../app/sessionWindows";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { Menu } from "../../components/Menu";
import type { Thread } from "../../generated/app-server";
import { sessionTitle } from "../../app/sessionTitle";
import { RenameForm } from "./RenameForm";
import styles from "./SessionRow.module.css";

/** Archives or deletes a Session. ``places`` can have the focus afterwards, the
 * first one still there. */
export type RemoveSession = (
  threadId: string,
  places: Array<HTMLElement | undefined>,
) => Promise<void>;

interface SessionRowProps {
  thread: Thread;
  /** A quiet word after the title, such as the project it belongs to. */
  note?: string;
  active: boolean;
  mood: Mood;
  busy: boolean;
  /** The new name typed so far, or null. Held by the list, because the row is
   * built anew when its Session moves to another part of it. */
  renaming: string | null;
  onRenaming(name: string | null): void;
  onSelect(threadId: string): void;
  onRename(threadId: string, title: string): Promise<void>;
  onArchive: RemoveSession;
  onDelete: RemoveSession;
}

type RowMode = "closed" | "menu" | "archive" | "delete";

export function SessionRow({
  thread,
  note,
  active,
  mood,
  busy,
  renaming,
  onRenaming,
  onSelect,
  onRename,
  onArchive,
  onDelete,
}: SessionRowProps) {
  const { t } = useTranslation();
  const title = sessionTitle(thread.title, t);
  const rootRef = useRef<HTMLDivElement | null>(null);
  const moreRef = useRef<HTMLButtonElement | null>(null);
  const { openWindow, openBeside } = useContext(SessionWindowsContext);
  const [mode, setMode] = useState<RowMode>("closed");
  const status = mood === "waiting" ? mood : thread.status;
  const archiveDisabled =
    thread.status === "running" || thread.status === "waiting";
  // The next row's menu button, or that of the one before or of the project.
  // Its own comes first: the row stays when it could not be removed.
  const removeWith = (remove: RemoveSession) => {
    setMode("closed");
    const buttons = Array.from(
      rootRef.current
        ?.closest("section")
        ?.querySelectorAll<HTMLElement>("[aria-haspopup='menu']") ?? [],
    );
    const at = buttons.findIndex((button) => button === moreRef.current);
    void remove(thread.id, [buttons[at], buttons[at + 1], buttons[at - 1]]);
  };

  return (
    <div className={styles.row} data-active={active} ref={rootRef}>
      {renaming !== null ? (
        <RenameForm
          icon={
            <span
              className={styles.beacon}
              data-status={thread.status}
              aria-hidden="true"
            />
          }
          name={title}
          draft={renaming}
          label={t("session.rename", "Rename Session")}
          saveLabel={t("session.saveName", "Save Session name")}
          cancelLabel={t("session.cancelRename", "Cancel Session rename")}
          busy={busy}
          returnFocus={moreRef}
          onDraft={onRenaming}
          onRename={(name) => onRename(thread.id, name)}
          onClose={() => onRenaming(null)}
        />
      ) : (
        <>
          <button
            type="button"
            className={styles.sessionButton}
            draggable={openBeside !== undefined && !busy}
            onDragStart={(event) =>
              event.dataTransfer.setData(SESSION_DRAG, thread.id)
            }
            onClick={(event) => {
              setMode("closed");
              // The same keys that open a link elsewhere.
              if ((event.metaKey || event.ctrlKey) && openWindow) {
                openWindow(thread.id);
              } else if (event.altKey && openBeside) {
                openBeside(thread.id);
              } else {
                onSelect(thread.id);
              }
            }}
            onAuxClick={(event) => {
              if (event.button === 1) openWindow?.(thread.id);
            }}
            disabled={busy}
            aria-label={t("session.open", "Open Session {{title}}", {
              title,
            })}
            title={`${title}\n${thread.workspacePath}`}
          >
            <span
              className={styles.beacon}
              data-status={
                mood === "queued" || mood === "done" ? mood : status
              }
              aria-label={
                mood === "queued"
                  ? t("turn.run.queued", "Queued")
                  : mood === "done"
                    ? t("mood.done", "Finished")
                    : t(`session.status.${status}`, status)
              }
            />
            <span className={styles.copy}>
              <strong>{title}</strong>
              {note ? <small>{note}</small> : null}
            </span>
          </button>
          <button
            ref={moreRef}
            className={styles.moreButton}
            type="button"
            onClick={() => setMode((current) => (current === "closed" ? "menu" : "closed"))}
            disabled={busy}
            aria-label={t("session.actionsFor", "Session actions for {{title}}", {
              title,
            })}
            aria-expanded={mode !== "closed"}
            aria-haspopup="menu"
          >
            <MoreHorizontal size={16} />
          </button>
        </>
      )}

      {mode === "menu" ? (
        <Menu
          label={t("session.actions", "Actions for {{title}}", {
            title,
          })}
          button={moreRef}
          within={rootRef}
          onClose={() => setMode("closed")}
        >
          {openBeside && !active ? (
            <button
              type="button"
              role="menuitem"
              onClick={() => {
                setMode("closed");
                openBeside(thread.id);
              }}
            >
              <Columns2 size={14} />
              {t("session.openBeside", "Open beside")}
            </button>
          ) : null}
          {openWindow ? (
            <button
              type="button"
              role="menuitem"
              onClick={() => {
                setMode("closed");
                openWindow(thread.id);
              }}
            >
              <AppWindow size={14} />
              {t("session.openWindow", "Open in a new window")}
            </button>
          ) : null}
          <button
            type="button"
            role="menuitem"
            onClick={() => {
              setMode("closed");
              onRenaming(title);
            }}
          >
            <Pencil size={14} />
            {t("session.renameAction", "Rename")}
          </button>
          <button
            type="button"
            role="menuitem"
            onClick={() => setMode("archive")}
            disabled={archiveDisabled}
            title={
              archiveDisabled
                ? t(
                    "session.archiveBlocked",
                    "Stop active work before archiving this Session.",
                  )
                : undefined
            }
          >
            <Archive size={14} />
            {t("session.archive", "Archive")}
          </button>
          <button
            type="button"
            role="menuitem"
            data-tone="danger"
            onClick={() => setMode("delete")}
            disabled={archiveDisabled}
            title={
              archiveDisabled
                ? t(
                    "session.deleteBlocked",
                    "Stop active work before deleting this Session.",
                  )
                : undefined
            }
          >
            <Trash2 size={14} />
            {t("session.delete", "Delete permanently")}
          </button>
        </Menu>
      ) : null}

      {mode === "archive" ? (
        <ConfirmDialog
          title={t("session.archiveTitle", "Archive “{{title}}”?", { title })}
          confirmLabel={t("session.archive", "Archive")}
          cancelLabel={t("session.cancel", "Cancel")}
          busy={busy}
          returnFocus={moreRef}
          onCancel={() => setMode("closed")}
          onConfirm={() => removeWith(onArchive)}
        >
          {t(
            "session.archiveNote",
            "It leaves the list and keeps its whole history. Restore it any time in Settings.",
          )}
        </ConfirmDialog>
      ) : null}

      {mode === "delete" ? (
        <ConfirmDialog
          title={t("session.deleteTitle", "Delete “{{title}}” permanently?", { title })}
          confirmLabel={t("session.delete", "Delete permanently")}
          cancelLabel={t("session.cancel", "Cancel")}
          tone="danger"
          busy={busy}
          returnFocus={moreRef}
          onCancel={() => setMode("closed")}
          onConfirm={() => removeWith(onDelete)}
        >
          {thread.worktreePath
            ? t(
                "session.deleteForkNote",
                "Conversation and Goal history will be removed, and so will this Session's own copy of the folder, with every change in it that was not committed. Commits stay on its Git branch, and the project folder stays untouched.",
              )
            : t(
                "session.deleteNote",
                "Conversation and Goal history will be removed. Workspace files stay untouched.",
              )}
        </ConfirmDialog>
      ) : null}
    </div>
  );
}
