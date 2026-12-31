import type { Mood } from "../../app/attention";

export const MOOD_LABELS: Record<Mood, string> = {
  waiting: "Waiting for you",
  failed: "Stopped on an error",
  done: "Finished",
  working: "Working",
  queued: "Queued",
  idle: "At rest",
};
