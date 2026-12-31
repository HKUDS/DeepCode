import { createContext, useContext } from "react";

/** The folder the open Session works in, so its steps can read short. */
export const SessionFolderContext = createContext<string | null>(null);

export function useSessionFolder(): string | null {
  return useContext(SessionFolderContext);
}

/** Shows a file of the open Session's folder in the review panel. */
export const OpenFileContext = createContext<((path: string) => void) | null>(null);

export function useOpenFile(): ((path: string) => void) | null {
  return useContext(OpenFileContext);
}

// `cd <folder> &&` or `cd <folder>;` at the start, the folder bare or quoted.
const LEADING_CD = /^\s*cd\s+(?:"([^"]+)"|'([^']+)'|([^\s;&|]+))\s*(?:&&|;)\s*/;

function withoutTrailingSlash(path: string): string {
  return path.length > 1 ? path.replace(/[\\/]+$/, "") : path;
}

/**
 * A command as people read it. Agents often start every command with
 * `cd <the Session's folder> &&`: on a list of steps that prefix repeats what
 * the reader knows and pushes the command itself out of view, so it is left
 * out. A `cd` into any other folder stays, since it says where the command
 * ran. Only the display changes; the step's detail keeps the full command.
 */
export function readableCommand(command: string, folder: string | null): string {
  if (!folder) return command;
  const match = LEADING_CD.exec(command);
  if (!match) return command;
  const target = match[1] ?? match[2] ?? match[3] ?? "";
  if (withoutTrailingSlash(target) !== withoutTrailingSlash(folder)) return command;
  const rest = command.slice(match[0].length);
  return rest.trim() ? rest : command;
}

/** A path as people read it: inside the Session's folder, from there on. */
export function pathInFolder(path: string, folder: string | null): string {
  const root = folder ? `${withoutTrailingSlash(folder)}/` : null;
  return root && path.startsWith(root) ? path.slice(root.length) : path;
}

/**
 * The file a link in an answer points at, as a path from the Session's folder;
 * null for one outside it, or for anything that is no file. The line a link
 * names (`app.py:3`, `app.py#L3`) is left out: the panel opens whole files.
 */
export function linkedFile(href: string, folder: string | null): string | null {
  if (!folder) return null;
  let path: string;
  try {
    path = decodeURIComponent(href.replace(/^file:\/\/(localhost)?/i, "").replace(/#.*$/, ""));
  } catch {
    return null;
  }
  const slashes = (value: string) => value.replaceAll("\\", "/");
  path = slashes(path).replace(/:\d+(?:[:-]\d+)*$/, "");
  // `/C:/work` is how a file link writes a Windows path.
  if (/^\/[a-z]:/i.test(path)) path = path.slice(1);
  path = pathInFolder(path, slashes(folder));
  // Still from the root of a disk, or an address of another kind.
  if (/^(\/|[a-z][a-z\d+.-]*:)/i.test(path)) return null;
  const parts: string[] = [];
  for (const part of path.split("/")) {
    if (part === "..") {
      if (!parts.pop()) return null;
    } else if (part && part !== ".") {
      parts.push(part);
    }
  }
  return parts.join("/") || null;
}
