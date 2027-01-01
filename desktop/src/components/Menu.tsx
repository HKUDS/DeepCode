import type { KeyboardEvent, ReactNode, RefObject } from "react";

import { Dialog } from "./Dialog";
import styles from "./Menu.module.css";

export interface MenuProps {
  label: string;
  /** The button that opens it. */
  button: RefObject<HTMLElement | null>;
  /** Holds the button and the menu; a press outside it closes the menu. */
  within: RefObject<HTMLElement | null>;
  onClose(): void;
  /** Buttons with the role ``menuitem``. */
  children: ReactNode;
}

function moveFocus(event: KeyboardEvent<HTMLElement>) {
  const items = Array.from(
    event.currentTarget.querySelectorAll<HTMLElement>(
      "[role='menuitem']:not(:disabled)",
    ),
  );
  const at = items.indexOf(document.activeElement as HTMLElement);
  const next = {
    ArrowDown: (at + 1) % items.length,
    ArrowUp: at > 0 ? at - 1 : items.length - 1,
    Home: 0,
    End: items.length - 1,
  }[event.key];
  if (next === undefined) return;
  event.preventDefault();
  items[next]?.focus();
}

/** The list of actions behind a row's "..." button. */
export function Menu({ label, button, within, onClose, children }: MenuProps) {
  return (
    <Dialog
      role="menu"
      className={styles.menu}
      label={label}
      anchor={button}
      align="end"
      dismissOnPressOutside={within}
      returnFocus={button}
      onClose={onClose}
      onKeyDown={moveFocus}
    >
      {children}
    </Dialog>
  );
}
