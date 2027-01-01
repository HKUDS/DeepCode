/** The files attached to a message, as the prompt text carries them. */

import type { Turn } from "../../generated/app-server";

const HEADING = "Attached workspace context:";

export function normalizedPath(path: string): string {
  return path.replaceAll("\\", "/").replace(/\/+$/, "");
}

const UPLOAD = /^deepcode-upload-[0-9a-f]{24}-/;
const lastPart = (path: string) => normalizedPath(path).split("/").at(-1) ?? path;

/** A file's own name; an uploaded copy goes by the name it was sent with. */
export function fileName(path: string): string {
  return lastPart(path).replace(UPLOAD, "");
}

/** A copy made for a message, not a file of the project. */
export function isUpload(path: string): boolean {
  return UPLOAD.test(lastPart(path));
}

/** A picture the model cannot see: it gets the path, and read refuses it. */
export function isPicture(path: string): boolean {
  return /\.(png|jpe?g|gif|webp|avif|bmp|ico|tiff?|hei[cf])$/i.test(path);
}

/** The clipboard calls every picture "image.png"; the time tells them apart. */
export function pastedFile(file: File, at = new Date()): File {
  if (!/^image\.\w+$/i.test(file.name)) return file;
  const local = new Date(at.getTime() - at.getTimezoneOffset() * 60_000);
  const time = local.toISOString().slice(0, 19).replace("T", "-").replaceAll(":", "");
  return new File([file], file.name.replace(/^image/i, `pasted-image-${time}`), {
    type: file.type,
  });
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

/** The message a Turn began with, to be written on. */
export function messageOf({ prompt: text, skillIds }: Turn) {
  const { prompt, paths } = splitContextFiles(text);
  return { prompt, attachments: paths, skillIds: [...(skillIds ?? [])] };
}

/** The reverse: what was written, and the files that went with it. */
export function splitContextFiles(text: string): { prompt: string; paths: string[] } {
  const [prompt, list] = text.split(`\n\n${HEADING}\n`);
  const lines = list?.trim().split("\n") ?? [];
  return lines.length && lines.every((line) => line.startsWith("- "))
    ? { prompt, paths: lines.map((line) => line.slice(2)) }
    : { prompt: text, paths: [] };
}
