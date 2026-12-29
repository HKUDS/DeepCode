import type { TFunction } from "i18next";

import type { Thread } from "../generated/app-server";

/** The title a Session is stored with until its first message names it. */
export const UNTITLED_SESSION = "New task";
export const UNTITLED_PAPER = "New Paper2Code run";

/** A Session's title as shown: the stand-in in the interface's language. */
export function sessionTitle(title: string, t: TFunction): string {
  switch (title) {
    case UNTITLED_SESSION:
      return t("session.untitled", "New Session");
    case UNTITLED_PAPER:
      return t("session.untitledPaper", "Paper to code");
    default:
      // The service names a fork after the Session it came from.
      return title.startsWith("Fork of ")
        ? t("session.fork", "Fork of {{title}}", {
            title: sessionTitle(title.slice("Fork of ".length), t),
          })
        : title;
  }
}

/** A Session nothing has been said or changed in since it was made. */
export function isBlankSession(thread: Thread): boolean {
  return (
    thread.title ===
      (thread.mode === "paper" ? UNTITLED_PAPER : UNTITLED_SESSION) &&
    thread.status === "idle" &&
    thread.parentThreadId === null &&
    thread.updatedAt === thread.createdAt
  );
}
