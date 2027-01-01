import { createContext, useCallback, useEffect, useRef, useState } from "react";

import {
  EMBEDDED,
  rememberBeside,
  rememberedBeside,
  sessionAddress,
} from "./sessionAddress";

/** Other places a Session can open in; each is left out where it cannot. */
export interface SessionWindows {
  openWindow?(threadId: string): void;
  openBeside?(threadId: string): void;
}

export const SessionWindowsContext = createContext<SessionWindows>({});

/** What a Session dragged out of the list carries. */
export const SESSION_DRAG = "application/x-deepcode-session";

export function openSessionWindow(threadId: string): void {
  window.open(sessionAddress(threadId), "_blank", "noopener");
}

const CLOSE = "deepcode.beside.close";

/** From the page that stands beside: make room again. */
export function closeBeside(): void {
  window.parent.postMessage(CLOSE, location.origin);
}

/**
 * The Session shown beside the main one: a whole second page, so that both
 * can be read, written in and answered at once. It may move on to another
 * Session by itself and says so; the address follows.
 */
export function useBeside() {
  const frame = useRef<HTMLIFrameElement | null>(null);
  const [opened, setOpened] = useState(() => {
    const threadId = rememberedBeside();
    return threadId ? { threadId, source: threadId, turn: 0 } : null;
  });
  const open = useCallback((threadId: string) => {
    rememberBeside(threadId);
    setOpened((current) => ({
      threadId,
      source: threadId,
      turn: (current?.turn ?? 0) + 1,
    }));
  }, []);
  const close = useCallback(() => {
    rememberBeside(null);
    setOpened(null);
  }, []);
  useEffect(() => {
    if (EMBEDDED) return;
    const listen = (event: MessageEvent<unknown>) => {
      if (
        event.origin !== location.origin ||
        event.source !== frame.current?.contentWindow
      ) {
        return;
      }
      if (event.data === CLOSE) {
        close();
        return;
      }
      const threadId = (event.data as { beside?: unknown } | null)?.beside;
      if (typeof threadId !== "string") return;
      rememberBeside(threadId);
      setOpened((current) => current && { ...current, threadId });
    };
    window.addEventListener("message", listen);
    return () => window.removeEventListener("message", listen);
  }, [close]);
  return { frame, opened, open, close };
}
