import { useState } from "react";

/**
 * What is typed but not sent yet. Each window keeps its own, so that two of
 * them never write over each other; a new window starts from what was written
 * last in any of them. The page beside another one is part of its window.
 */

export function readDraft(key: string): string {
  try {
    const own = sessionStorage.getItem(key);
    if (own !== null) return own;
    const last = localStorage.getItem(key) ?? "";
    // From here on it is this window's, whatever the others write.
    if (last) sessionStorage.setItem(key, last);
    return last;
  } catch {
    return "";
  }
}

export function writeDraft(key: string, value: string): void {
  try {
    const before = readDraft(key);
    sessionStorage.setItem(key, value);
    if (value) localStorage.setItem(key, value);
    // Another window's draft may stand there by now; it is not cleared here.
    else if (localStorage.getItem(key) === before) localStorage.removeItem(key);
  } catch {
    // Storage is optional; input must remain usable when it is unavailable.
  }
}

/** One text field that outlives its page. */
export function useDraftText(key: string): [string, (value: string) => void] {
  const [value, setValue] = useState(() => readDraft(key));
  return [
    value,
    (next) => {
      setValue(next);
      writeDraft(key, next);
    },
  ];
}
