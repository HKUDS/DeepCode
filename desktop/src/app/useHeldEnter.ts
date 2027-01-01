import { useEffect } from "react";

/**
 * An Enter still held when the focus moves on belongs to what it was pressed
 * on. It neither presses the button that has the focus by then, such as that of
 * the next Session after one was deleted, nor sends what a message box holds.
 */
export function useHeldEnter(): void {
  useEffect(() => {
    let moved = false;
    const onFocus = () => {
      moved = true;
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== "Enter") return;
      if (!event.repeat) moved = false;
      else if (moved) {
        event.preventDefault();
        event.stopPropagation();
      }
    };
    window.addEventListener("focusin", onFocus);
    // Before any control sees it.
    window.addEventListener("keydown", onKeyDown, true);
    return () => {
      window.removeEventListener("focusin", onFocus);
      window.removeEventListener("keydown", onKeyDown, true);
    };
  }, []);
}
