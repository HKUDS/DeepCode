import { useSyncExternalStore } from "react";

/**
 * A preference this browser keeps, one copy for every component that uses it
 * and for every window: a change made in one window reaches the others.
 */
export function storedState<T>(key: string, sanitize: (value: unknown) => T) {
  const stored = (): T => {
    let value: unknown = null;
    try {
      value = localStorage.getItem(key);
      value = JSON.parse(String(value));
    } catch {
      // A preference must never block startup. Text that is not JSON is how
      // some choices were once written.
    }
    return sanitize(value);
  };
  let state = stored();
  let kept = true;
  const listeners = new Set<() => void>();
  const adopt = (next: T) => {
    state = next;
    for (const listener of listeners) listener();
  };
  window.addEventListener("storage", (event) => {
    if (event.key === key || event.key === null) adopt(stored());
  });
  const subscribe = (listener: () => void) => {
    listeners.add(listener);
    return () => listeners.delete(listener);
  };
  const get = () => state;
  const set = (next: T) => {
    try {
      localStorage.setItem(key, JSON.stringify(next));
      kept = true;
    } catch {
      // Quota or a private window: this window still honours the choice.
      kept = false;
    }
    adopt(next);
  };
  return {
    get,
    /** What is stored now, which another window may have just changed. */
    stored,
    set,
    /** Change a part of it and keep what another window just changed. */
    change(next: (current: T) => T) {
      set(next(kept ? stored() : state));
    },
    subscribe,
    use: () => useSyncExternalStore(subscribe, get, get),
    /** Tests: read the storage again. */
    reload: () => adopt(stored()),
  };
}
