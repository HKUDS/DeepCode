import type { TFunction } from "i18next";
import { useEffect } from "react";

import { confirmAction } from "../platform/confirmAction";

/** Ask before edits that are not saved are thrown away. */
export function confirmDiscard(t: TFunction): Promise<boolean> {
  return confirmAction(
    t(
      "confirm.discardDraft.continue",
      "Discard what you have not saved and continue? It cannot be recovered.",
    ),
    {
      title: t("confirm.discardDraft.title", "Changes not saved"),
      confirmLabel: t("confirm.discardDraft.confirm", "Discard draft"),
      cancelLabel: t("confirm.discardDraft.keep", "Keep editing"),
      kind: "warning",
      destructive: true,
    },
  );
}

/** What a form changed: the rest stays as someone else may have set it since. */
export function changedFields<T extends object>(opened: T, now: T): Partial<T> {
  return Object.fromEntries(
    Object.entries(now).filter(
      ([field, value]) =>
        JSON.stringify(value) !== JSON.stringify(opened[field as keyof T]),
    ),
  ) as Partial<T>;
}

/** While `dirty`, leaving asks first: when the window closes, and in the app
 * if `onDirtyChange` tells it. */
export function useUnsavedEdits(
  dirty: boolean,
  onDirtyChange?: (dirty: boolean) => void,
): void {
  useEffect(() => {
    if (!dirty) return;
    const warnBeforeUnload = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", warnBeforeUnload);
    return () => window.removeEventListener("beforeunload", warnBeforeUnload);
  }, [dirty]);

  useEffect(() => {
    onDirtyChange?.(dirty);
    return () => onDirtyChange?.(false);
  }, [dirty, onDirtyChange]);
}
