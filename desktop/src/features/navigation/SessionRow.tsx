import {
  Archive,
  Check,
  MoreHorizontal,
  Pencil,
  Trash2,
  X,
} from "lucide-react";
import {
  useEffect,
  useRef,
  useState,
  type FormEvent,
} from "react";
import { useTranslation } from "react-i18next";

import { useEscapeLayer } from "../../app/escapeLayer";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import type { Thread } from "../../generated/app-server";
import { sessionTitle } from "../../app/sessionTitle";
import styles from "./SessionRow.module.css";

interface SessionRowProps {
  thread: Thread;
  /** A quiet word after the title, such as the project it belongs to. */
  note?: string;
  active: boolean;
  /** Its work has not begun: another Session holds the folder. */
  queued?: boolean;
  busy: boolean;
  onSelect(threadId: string): void;
  onRename(threadId: string, title: string): Promise<void>;
  onArchive(threadId: string): Promise<void>;
  onDelete(threadId: string): Promise<void>;
}

type RowMode = "closed" | "menu" | "rename" | "archive" | "delete";

export function SessionRow({
  thread,
  note,
  active,
  queued = false,
  busy,
  onSelect,
  onRename,
  onArchive,
  onDelete,
}: SessionRowProps) {
  const { t } = useTranslation();
  const title = sessionTitle(thread.title, t);
  const rootRef = useRef<HTMLDivElement | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const moreRef = useRef<HTMLButtonElement | null>(null);
  const [mode, setMode] = useState<RowMode>("closed");
  const [draft, setDraft] = useState(thread.title);
  const archiveDisabled =
    thread.status === "running" || thread.status === "waiting";

  useEffect(() => {
    if (mode !== "rename") return;
    requestAnimationFrame(() => {
      inputRef.current?.focus();
      inputRef.current?.select();
    });
  }, [mode]);

  // The confirmations are dialogs, which see to their own closing.
  useEffect(() => {
    if (mode !== "menu") return;
    const closeOnOutsidePress = (event: PointerEvent) => {
      if (!rootRef.current?.contains(event.target as Node)) {
        setMode("closed");
      }
    };
    document.addEventListener("pointerdown", closeOnOutsidePress);
    return () => document.removeEventListener("pointerdown", closeOnOutsidePress);
  }, [mode]);

  // On the shared Escape stack, so Escape closes this menu and not also the
  // drawer or dialog around it.
  useEscapeLayer(() => setMode("closed"), mode === "menu" || mode === "rename");

  const submitRename = async (event: FormEvent) => {
    event.preventDefault();
    const title = draft.trim();
    if (!title) return;
    if (title !== thread.title) {
      await onRename(thread.id, title);
    }
    setMode("closed");
  };

  return (
    <div className={styles.row} data-active={active} ref={rootRef}>
      {mode === "rename" ? (
        <form className={styles.renameForm} onSubmit={(event) => void submitRename(event)}>
          <span
            className={styles.beacon}
            data-status={thread.status}
            aria-hidden="true"
          />
          <label>
            <span className={styles.srOnly}>
              {t("session.rename", "Rename Session")}
            </span>
            <input
              ref={inputRef}
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              disabled={busy}
              maxLength={160}
            />
          </label>
          <button
            type="submit"
            disabled={busy || !draft.trim()}
            aria-label={t("session.saveName", "Save Session name")}
          >
            <Check size={14} />
          </button>
          <button
            type="button"
            onClick={() => setMode("closed")}
            aria-label={t("session.cancelRename", "Cancel Session rename")}
          >
            <X size={14} />
          </button>
        </form>
      ) : (
        <>
          <button
            type="button"
            className={styles.sessionButton}
            onClick={() => {
              setMode("closed");
              onSelect(thread.id);
            }}
            disabled={busy}
            aria-label={t("session.open", "Open Session {{title}}", {
              title,
            })}
            title={`${title}\n${thread.workspacePath}`}
          >
            <span
              className={styles.beacon}
              data-status={queued ? "queued" : thread.status}
              aria-label={
                queued
                  ? t("turn.run.queued", "Queued")
                  : t(`session.status.${thread.status}`, thread.status)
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
        <div
          className={styles.menu}
          role="menu"
          aria-label={t("session.actions", "Actions for {{title}}", {
            title,
          })}
        >
          <button
            type="button"
            role="menuitem"
            onClick={() => {
              setDraft(thread.title);
              setMode("rename");
            }}
          >
            <Pencil size={14} />
            {t("session.renameAction", "Rename")}
          </button>
          <button
            type="button"
            role="menuitem"
            className={styles.archiveAction}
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
            className={styles.deleteAction}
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
        </div>
      ) : null}

      {mode === "archive" ? (
        <ConfirmDialog
          title={t("session.archiveTitle", "Archive “{{title}}”?", { title })}
          confirmLabel={t("session.archive", "Archive")}
          cancelLabel={t("session.cancel", "Cancel")}
          busy={busy}
          returnFocus={moreRef}
          onCancel={() => setMode("closed")}
          onConfirm={() => {
            setMode("closed");
            void onArchive(thread.id);
          }}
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
          onConfirm={() => {
            setMode("closed");
            void onDelete(thread.id);
          }}
        >
          {t(
            "session.deleteNote",
            "Conversation and Goal history will be removed. Workspace files stay untouched.",
          )}
        </ConfirmDialog>
      ) : null}
    </div>
  );
}
