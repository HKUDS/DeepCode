import { useEffect, useRef } from "react";
import { useTranslation } from "react-i18next";

import type { Thread } from "../generated/app-server";
import { useWindowActive, type Mood } from "./attention";
import { sessionTitle } from "./sessionTitle";
import { storedState } from "./storedState";

/** Tell me when a Session needs me or ends, while I am elsewhere. */
export const sessionNotices = storedState(
  "deepcode.desktop.notices.v1",
  (value) => value === true,
);

/** Browsers offer this only on this computer or over HTTPS. */
export const NOTICES_POSSIBLE =
  typeof Notification !== "undefined" &&
  window.isSecureContext &&
  "locks" in navigator;

const LOOKING = "deepcode.looking";
const TELLING = "deepcode.telling";

/** Hold a lock shared by every DeepCode window until the returned call. */
function hold(name: string, mode: LockMode, onHeld?: () => void): () => void {
  let release = () => {};
  const held = new Promise<void>((resolve) => {
    release = resolve;
  });
  void navigator.locks.request(name, { mode }, () => {
    onHeld?.();
    return held;
  });
  return release;
}

/**
 * System notices for all Sessions. With several windows open one of them
 * tells, and none does while any of them is being looked at.
 */
export function useSessionNotices(
  threads: readonly Thread[],
  moods: ReadonlyMap<string, Mood>,
  onOpenThread: (threadId: string) => void,
): void {
  const { t } = useTranslation();
  const wanted = sessionNotices.use() && NOTICES_POSSIBLE;
  const active = useWindowActive();
  const telling = useRef(false);
  const known = useRef<ReadonlyMap<string, Mood> | null>(null);
  const open = useRef(onOpenThread);
  useEffect(() => {
    open.current = onOpenThread;
  });

  useEffect(() => {
    if (wanted && active) return hold(LOOKING, "shared");
  }, [active, wanted]);
  useEffect(() => {
    if (!wanted) return;
    const release = hold(TELLING, "exclusive", () => {
      telling.current = true;
    });
    return () => {
      telling.current = false;
      release();
    };
  }, [wanted]);

  useEffect(() => {
    const before = known.current;
    known.current = moods;
    if (!wanted || !telling.current || !before) return;
    const news = threads.filter((thread) => {
      const mood = moods.get(thread.id);
      return (
        before.has(thread.id) &&
        before.get(thread.id) !== mood &&
        (mood === "waiting" || mood === "done" || mood === "failed")
      );
    });
    if (news.length === 0) return;
    void navigator.locks.query().then(({ held }) => {
      if (held?.some((lock) => lock.name === LOOKING)) return;
      for (const thread of news) {
        const mood = moods.get(thread.id);
        const notice = new Notification(sessionTitle(thread.title, t), {
          body:
            mood === "waiting"
              ? t("notice.waiting", "It needs your answer to go on.")
              : mood === "failed"
                ? t("notice.failed", "It stopped on an error.")
                : t("notice.done", "It has finished."),
          tag: thread.id,
        });
        notice.onclick = () => {
          window.focus();
          open.current(thread.id);
          notice.close();
        };
      }
    });
  }, [moods, t, threads, wanted]);
}
