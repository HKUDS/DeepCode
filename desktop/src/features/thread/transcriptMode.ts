import { useEffect } from "react";

import { storedState } from "../../app/storedState";

export type TranscriptMode = "normal" | "verbose" | "summary";

export const transcriptModes: readonly TranscriptMode[] = [
  "normal",
  "verbose",
  "summary",
];

const store = storedState<TranscriptMode>(
  "deepcode.desktop.transcriptMode",
  (value) => transcriptModes.find((mode) => mode === value) ?? "normal",
);

export function nextTranscriptMode(mode: TranscriptMode): TranscriptMode {
  const index = transcriptModes.indexOf(mode);
  return transcriptModes[(index + 1) % transcriptModes.length];
}

export function useTranscriptMode() {
  const mode = store.use();

  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (
        event.ctrlKey &&
        !event.altKey &&
        !event.metaKey &&
        !event.shiftKey &&
        event.key.toLowerCase() === "o"
      ) {
        event.preventDefault();
        store.set(nextTranscriptMode(store.get()));
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, []);

  return { mode, selectMode: store.set };
}
