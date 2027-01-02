/**
 * Text of a project or a model with the characters that hide, reorder or look
 * like nothing spelled out: the same as `_INVISIBLE` in core/mcp/tool_baseline.py.
 * With `lines`, line breaks and tabs stay.
 */
export function visible(text: string, lines = false): string {
  return text.replace(
    /(?! )[\p{C}\p{Z}\p{Default_Ignorable_Code_Point}\u2800\ufffc\u{1d159}]|\u{16fe4}/gu,
    (character) =>
      lines && /[\n\t]/.test(character)
        ? character
        : `\\u{${character.codePointAt(0)!.toString(16)}}`,
  );
}

/** A line of a file: joiners of emoji and scripts and the spaces of prose stay. */
export function visibleLine(line: string): string {
  return line
    .split(/(\u200c|\u200d|\ufe0e|\ufe0f|\u3000|\u00a0)/)
    .map((part, index) => (index % 2 ? part : visible(part, true)))
    .join("");
}
