import { Check, X } from "lucide-react";
import {
  useEffect,
  useRef,
  useState,
  type FormEvent,
  type ReactNode,
  type RefObject,
} from "react";

import { useEscapeLayer } from "../../app/escapeLayer";
import { restoreFocus } from "../../components/dialogStack";
import styles from "./SessionRow.module.css";

interface RenameFormProps {
  /** What the row shows before its name. */
  icon: ReactNode;
  name: string;
  draft: string;
  label: string;
  saveLabel: string;
  cancelLabel: string;
  busy: boolean;
  /** Takes the focus once the form is gone. */
  returnFocus: RefObject<HTMLElement | null>;
  onDraft(draft: string): void;
  onRename(name: string): Promise<void>;
  onClose(): void;
}

/** A row's name being edited in place. */
export function RenameForm({
  icon,
  name,
  draft,
  label,
  saveLabel,
  cancelLabel,
  busy,
  returnFocus,
  onDraft,
  onRename,
  onClose,
}: RenameFormProps) {
  const inputRef = useRef<HTMLInputElement | null>(null);
  // Its row can move to another part of the list half way through a word:
  // then the typing goes on at the end instead of replacing the text.
  const [begun] = useState(draft !== name);
  // On the shared Escape stack, so Escape closes this and not also the
  // drawer around it.
  useEscapeLayer(onClose);

  useEffect(() => {
    const input = inputRef.current;
    input?.focus();
    if (begun) input?.setSelectionRange(input.value.length, input.value.length);
    else input?.select();
    return () => {
      // Unless the user has put it somewhere else meanwhile.
      if (document.activeElement === document.body) {
        // Read at close: the button is there again only now.
        // eslint-disable-next-line react-hooks/exhaustive-deps
        restoreFocus(returnFocus.current);
      }
    };
  }, [begun, returnFocus]);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const next = draft.trim();
    if (!next) return;
    if (next !== name) await onRename(next);
    onClose();
  };

  return (
    <form className={styles.renameForm} onSubmit={(event) => void submit(event)}>
      {icon}
      <label>
        <span className={styles.srOnly}>{label}</span>
        <input
          ref={inputRef}
          value={draft}
          onChange={(event) => onDraft(event.target.value)}
          disabled={busy}
          maxLength={160}
        />
      </label>
      <button type="submit" disabled={busy || !draft.trim()} aria-label={saveLabel}>
        <Check size={14} />
      </button>
      <button type="button" onClick={onClose} aria-label={cancelLabel}>
        <X size={14} />
      </button>
    </form>
  );
}
