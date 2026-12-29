/** The files attached to a message, as the prompt text carries them. */

const HEADING = "Attached workspace context:";

export function normalizedPath(path: string): string {
  return path.replaceAll("\\", "/").replace(/\/+$/, "");
}

/** A file's own name; an uploaded copy goes by the name it was sent with. */
export function fileName(path: string): string {
  const name = normalizedPath(path).split("/").at(-1) ?? path;
  return name.replace(/^deepcode-upload-[0-9a-f]{24}-/, "");
}

export function withContextFiles(
  prompt: string,
  paths: string[],
  workspace: string | undefined,
): string {
  if (!paths.length) return prompt;
  const root = workspace ? normalizedPath(workspace) : "";
  const references = paths.map((path) => {
    const normalized = normalizedPath(path);
    return normalized.startsWith(`${root}/`)
      ? normalized.slice(root.length + 1)
      : normalized;
  });
  return [prompt, "", HEADING, ...references.map((path) => `- ${path}`)].join("\n");
}

/** The reverse: what was written, and the files that went with it. */
export function splitContextFiles(text: string): { prompt: string; paths: string[] } {
  const [prompt, list] = text.split(`\n\n${HEADING}\n`);
  const lines = list?.trim().split("\n") ?? [];
  return lines.length && lines.every((line) => line.startsWith("- "))
    ? { prompt, paths: lines.map((line) => line.slice(2)) }
    : { prompt: text, paths: [] };
}
