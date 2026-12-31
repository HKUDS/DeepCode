import { useId, useRef, type ReactNode, type RefObject } from "react";

import { Dialog } from "./Dialog";
import styles from "./ConfirmDialog.module.css";

export interface ConfirmDialogProps {
  title: string;
  /** The question, in plain words. Strings keep their line breaks. */
  children: ReactNode;
  confirmLabel: string;
  cancelLabel: string;
  /** ``danger`` colours the confirm button for destructive actions. */
  tone?: "default" | "danger";
  busy?: boolean;
  /** There is nothing to confirm yet, or it is not possible. */
  confirmDisabled?: boolean;
  /** Where focus goes when the control that asked is gone by then. */
  returnFocus?: RefObject<HTMLElement | null>;
  onConfirm(): void;
  onCancel(): void;
}

/**
 * A yes/no question over the page. Cancel has focus when it opens, so
 * Enter or a stray Space never confirms by accident; Escape and a press on
 * the backdrop cancel.
 */
export function ConfirmDialog({
  title,
  children,
  confirmLabel,
  cancelLabel,
  tone = "default",
  busy = false,
  confirmDisabled = false,
  returnFocus,
  onConfirm,
  onCancel,
}: ConfirmDialogProps) {
  const titleId = useId();
  const bodyId = useId();
  const cancelRef = useRef<HTMLButtonElement | null>(null);
  return (
    <Dialog
      role="alertdialog"
      className={styles.dialog}
      backdropClassName={styles.backdrop}
      closeOnBackdrop
      labelledBy={titleId}
      aria-describedby={bodyId}
      initialFocus={cancelRef}
      returnFocus={returnFocus}
      busy={busy}
      onClose={onCancel}
    >
      <h2 id={titleId}>{title}</h2>
      <div id={bodyId} className={styles.body}>
        {children}
      </div>
      <footer>
        <button ref={cancelRef} type="button" onClick={onCancel} disabled={busy}>
          {cancelLabel}
        </button>
        <button
          type="button"
          className={styles.confirm}
          data-tone={tone}
          onClick={onConfirm}
          disabled={busy || confirmDisabled}
        >
          {confirmLabel}
        </button>
      </footer>
    </Dialog>
  );
}
