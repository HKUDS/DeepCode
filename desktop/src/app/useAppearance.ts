import { useSyncExternalStore } from "react";

import {
  APPEARANCE_DEFAULTS,
  appearanceStore,
  applyAppearance,
  applyAppearanceSetting,
  type AppearanceState,
} from "./appearance";

/**
 * One module-level store, read through `useSyncExternalStore`.
 *
 * The shell mounts this to apply saved preferences at startup and the settings
 * page mounts it to edit them. Per-component `useState` would give those two
 * separate copies that silently disagree, and threading a controller down
 * through the workspace would be prop drilling for a value that is neither
 * server state nor scoped to a subtree. `useMediaQuery` uses the same
 * pattern for the same reason.
 */

let applied = false;

function paint(): void {
  applyAppearance(appearanceStore.get(), document.documentElement);
}

/**
 * Paint a width that is not stored yet — a drag in progress — or put the stored
 * one back with `null`.
 *
 * Storage is untouched either way and only the width property moves, so this
 * stays one apply path rather than a second one: the next change repaints
 * everything from the store, which also means a change made during a drag wins
 * until the next pointermove previews again.
 */
function previewConversationWidth(value: number | null): void {
  applyAppearanceSetting(
    "conversationWidth",
    value ?? appearanceStore.get().conversationWidth,
    document.documentElement,
  );
}

function subscribe(listener: () => void): () => void {
  // The first subscriber marks the app as mounted; paint the saved
  // preferences now rather than waiting for the first edit.
  if (!applied) {
    applied = true;
    appearanceStore.subscribe(paint);
    paint();
  }
  return appearanceStore.subscribe(listener);
}

function update(patch: Partial<AppearanceState>): void {
  appearanceStore.change((current) => ({ ...current, ...patch }));
}

function set<K extends keyof AppearanceState>(
  key: K,
  value: AppearanceState[K],
): void {
  update({ [key]: value });
}

function reset(): void {
  appearanceStore.set({ ...APPEARANCE_DEFAULTS });
}

export interface AppearanceController {
  appearance: AppearanceState;
  /** Update one preference; the others are untouched. */
  set<K extends keyof AppearanceState>(key: K, value: AppearanceState[K]): void;
  /** Update related preferences atomically (used when importing a palette). */
  update(patch: Partial<AppearanceState>): void;
  reset(): void;
  /** Show an in-progress width without storing it; `null` restores the stored one. */
  previewConversationWidth(value: number | null): void;
}

export function useAppearance(): AppearanceController {
  const appearance = useSyncExternalStore(
    subscribe,
    appearanceStore.get,
    appearanceStore.get,
  );
  return { appearance, set, update, reset, previewConversationWidth };
}

/** Reset module state between tests. */
export function __resetAppearanceStoreForTests(): void {
  appearanceStore.reload();
}
