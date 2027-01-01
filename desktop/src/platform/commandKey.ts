const MAC = /Mac|iPhone|iPad/.test(navigator.platform);

/** The command key as this computer's keyboard names it. */
export const COMMAND_KEY = MAC ? "⌘" : "Ctrl ";

/** Whether that key is held. On a Mac, Ctrl and a letter edit text instead. */
export function commandHeld(event: Pick<KeyboardEvent, "metaKey" | "ctrlKey">): boolean {
  return MAC ? event.metaKey && !event.ctrlKey : event.ctrlKey && !event.metaKey;
}
