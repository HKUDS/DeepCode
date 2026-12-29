import type { TFunction } from "i18next";

/** The title a Session is stored with until its first message names it. */
export const UNTITLED_SESSION = "New task";

/** A Session's title as shown: the stand-in in the interface's language. */
export function sessionTitle(title: string, t: TFunction): string {
  return title === UNTITLED_SESSION ? t("session.untitled", "New task") : title;
}
