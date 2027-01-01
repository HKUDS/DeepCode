/**
 * Composer behavior preferences — per-machine, like appearance.
 *
 * One knob so far: what plain Enter does while a Turn is running. dsh ships
 * the same choice (`busyEnter: queue | steer`); DeepCode defaults to steer
 * because that has always been the desktop's behavior, so existing users
 * feel nothing. Cmd/Ctrl+Enter always performs the other behavior, which is
 * why this is a preference and not a mode: both verbs stay one keystroke
 * away.
 */

import { useCallback } from "react";

import { storedState } from "./storedState";

export type BusyEnterBehavior = "steer" | "queue";

export const BUSY_ENTER_BEHAVIORS: readonly BusyEnterBehavior[] = [
  "steer",
  "queue",
];

export const BUSY_ENTER_DEFAULT: BusyEnterBehavior = "steer";

const STORAGE_KEY = "deepcode.desktop.composer.v1";

interface ComposerBehaviorState {
  busyEnter: BusyEnterBehavior;
}

function sanitize(value: unknown): ComposerBehaviorState {
  const raw =
    typeof value === "object" && value !== null
      ? (value as Record<string, unknown>)
      : {};
  return {
    busyEnter: BUSY_ENTER_BEHAVIORS.includes(raw.busyEnter as BusyEnterBehavior)
      ? (raw.busyEnter as BusyEnterBehavior)
      : BUSY_ENTER_DEFAULT,
  };
}

const store = storedState(STORAGE_KEY, sanitize);

export interface ComposerBehaviorController {
  busyEnter: BusyEnterBehavior;
  setBusyEnter(value: BusyEnterBehavior): void;
}

export function useComposerBehavior(): ComposerBehaviorController {
  const { busyEnter } = store.use();
  const setBusyEnter = useCallback((value: BusyEnterBehavior) => {
    store.set({ busyEnter: value });
  }, []);
  return { busyEnter, setBusyEnter };
}

/** Reset module state between tests. */
export function __resetComposerBehaviorForTests(): void {
  store.reload();
}
