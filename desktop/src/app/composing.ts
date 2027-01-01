/**
 * Whether a key belongs to an input method that is still composing. WebKit,
 * which the macOS app runs in, ends the composition before it sends the Enter
 * that confirmed it; only the key code 229 still tells that Enter apart.
 */
export function isComposing(
  event: Pick<KeyboardEvent, "isComposing" | "keyCode">,
): boolean {
  return event.isComposing || event.keyCode === 229;
}
