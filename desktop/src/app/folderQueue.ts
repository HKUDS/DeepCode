import type { Thread, Turn } from "../generated/app-server";

/** The executing Turn of each Session known to have one, by Session id. */
export type WorkingTurns = Readonly<Record<string, string>>;

export function trackWork(working: WorkingTurns, turn: Turn): WorkingTurns {
  const executing =
    turn.status === "running" || turn.status === "waiting_approval";
  if (executing === (working[turn.threadId] === turn.id)) return working;
  return executing
    ? { ...working, [turn.threadId]: turn.id }
    : Object.fromEntries(
        Object.entries(working).filter(([id]) => id !== turn.threadId),
      );
}

/**
 * The Session that a queued one stands behind. One Session at a time works in
 * a Project's own folder, and it keeps the folder while it waits for an
 * answer; a Session with its own worktree needs no turn. The service calls a
 * queued Session "running" too, so what executes is told by its Turns.
 */
export function folderHolder(
  thread: Thread,
  threads: readonly Thread[],
  working: WorkingTurns,
): Thread | null {
  if (thread.status !== "running" || thread.worktreePath || working[thread.id]) {
    return null;
  }
  return (
    threads.find(
      (other) =>
        other.projectId === thread.projectId &&
        other.id !== thread.id &&
        !other.worktreePath &&
        (other.status === "waiting" ||
          (other.status === "running" && Boolean(working[other.id]))),
    ) ?? null
  );
}
