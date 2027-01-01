import type { Thread } from "../generated/app-server";

/** The service calls a Session running as soon as it has a Turn, also while
 * that Turn still waits to start. */
export const isQueued = (thread: Thread): boolean =>
  thread.status === "running" && thread.queued === true;

/**
 * The Session that a queued one stands behind. One Session at a time works in
 * a Project's own folder, and it keeps the folder while it waits for an
 * answer; a Session with its own worktree needs no turn. Without such a
 * Session the queued one waits for something else: its own work, or a place
 * among all that run at once.
 */
export function folderHolder(
  thread: Thread,
  threads: readonly Thread[],
): Thread | null {
  if (!isQueued(thread) || thread.worktreePath) return null;
  return (
    threads.find(
      (other) =>
        other.projectId === thread.projectId &&
        other.id !== thread.id &&
        !other.worktreePath &&
        (other.status === "waiting" ||
          (other.status === "running" && !isQueued(other))),
    ) ?? null
  );
}
