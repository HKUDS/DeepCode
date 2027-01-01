/**
 * What each Session is doing, in the one word every surface shows: the
 * sidebar, the companion, the window title, notifications.
 */

import { useEffect, useSyncExternalStore } from "react";

import type { Thread } from "../generated/app-server";
import { isQueued } from "./folderQueue";
import { EMBEDDED } from "./sessionAddress";
import { storedState } from "./storedState";

export type Mood =
  | "waiting" // stopped until someone acts
  | "failed" // stopped on an error nobody has looked at
  | "done" // finished, and nobody has looked at it
  | "working"
  | "queued" // has work that waits to start
  | "idle";

/** The most pressing first. */
export const MOODS: readonly Mood[] = [
  "waiting",
  "failed",
  "done",
  "working",
  "queued",
  "idle",
];

interface Seen {
  /** Sessions last known to be at work, so that their end is noticed even if
   * it came while no window was open. */
  working: string[];
  /** Sessions that ended their work while nobody looked. */
  unseen: string[];
}

const strings = (value: unknown): string[] =>
  Array.isArray(value) ? value.filter((entry) => typeof entry === "string") : [];

const seen = storedState<Seen>("deepcode.desktop.seen.v1", (value) => {
  const raw = (value ?? {}) as Partial<Record<keyof Seen, unknown>>;
  return { working: strings(raw.working), unseen: strings(raw.unseen) };
});

/** Whether it stands still until someone acts: answers its question, or sees
 * to the Automation run that is blocked. */
export const needsYou = (thread: Thread) =>
  thread.status === "waiting" ||
  (thread.blocked === true && thread.status !== "running");

const atWork = (thread: Thread) =>
  thread.status === "running" || thread.status === "waiting";

export function settleSeen(
  previous: Seen,
  threads: readonly Thread[],
  viewed: readonly string[],
): Seen {
  const working = threads.filter(atWork).map((thread) => thread.id);
  const unseen = threads
    .filter(
      (thread) =>
        !atWork(thread) &&
        !viewed.includes(thread.id) &&
        (previous.unseen.includes(thread.id) ||
          previous.working.includes(thread.id)),
    )
    .map((thread) => thread.id);
  const same = (left: string[], right: string[]) =>
    left.length === right.length && left.every((id) => right.includes(id));
  return same(previous.working, working) && same(previous.unseen, unseen)
    ? previous
    : { working, unseen };
}

export function sessionMood(
  thread: Thread,
  unseen: readonly string[],
): Mood {
  if (needsYou(thread)) return "waiting";
  if (thread.status === "running") {
    return isQueued(thread) ? "queued" : "working";
  }
  if (!unseen.includes(thread.id)) return "idle";
  return thread.status === "failed" ? "failed" : "done";
}

function watchWindow(listener: () => void): () => void {
  document.addEventListener("visibilitychange", listener);
  const pages = EMBEDDED ? [window, window.parent] : [window];
  for (const page of pages) {
    page.addEventListener("focus", listener);
    page.addEventListener("blur", listener);
  }
  return () => {
    document.removeEventListener("visibilitychange", listener);
    for (const page of pages) {
      page.removeEventListener("focus", listener);
      page.removeEventListener("blur", listener);
    }
  };
}

/** Whether someone is looking at this window, or at the one it is part of. */
export function useWindowActive(): boolean {
  return useSyncExternalStore(
    watchWindow,
    () =>
      document.visibilityState === "visible" &&
      (EMBEDDED ? window.parent.document : document).hasFocus(),
    () => true,
  );
}

/** Every Session's mood. `viewed` are the ones on screen in this window. */
export function useMoods(
  threads: readonly Thread[],
  loaded: boolean,
  viewed: readonly string[],
): ReadonlyMap<string, Mood> {
  const { unseen } = seen.use();
  const active = useWindowActive();
  const watched = active ? viewed.join() : "";
  useEffect(() => {
    if (!loaded) return;
    // Another window may have written since: start from what is stored.
    const previous = seen.stored();
    const next = settleSeen(previous, threads, watched.split(","));
    if (next !== previous) seen.set(next);
  }, [loaded, threads, unseen, watched]);
  return new Map(
    threads.map((thread) => [thread.id, sessionMood(thread, unseen)]),
  );
}
