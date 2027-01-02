import type { Approval } from "../../generated/app-server";

export interface ChangeLine {
  kind: "addition" | "deletion" | "context" | "heading";
  text: string;
}

type Shown =
  | { kind: "command"; command: string; folder: string | null }
  | { kind: "edit"; path: string; lines: ChangeLine[]; everyMatch: boolean; joinsNext: boolean }
  | { kind: "write"; path: string; lines: ChangeLine[] }
  | { kind: "patch"; paths: string[]; lines: ChangeLine[] }
  | { kind: "page"; url: string }
  | { kind: "other" };

/** What a request would do, and the arguments that does not already show. */
export type ApprovalView = Shown & { rest: Record<string, unknown> };

const COMMAND_KEYS = ["command", "cmd", "commands", "script"];
const FOLDER_KEYS = ["cwd", "workdir", "working_directory", "directory"];
const PATH_KEYS = ["file_path", "notebook_path", "path", "filename", "target"];
const PATCHED_FILE = /^\*\*\* (?:Add|Update|Delete) File: (.+)$/gm;
const CONTEXT_LINES = 2;

function split(text: string): string[] {
  return text ? text.replace(/\n$/, "").split("\n") : [];
}

function lines(kind: ChangeLine["kind"], texts: string[]): ChangeLine[] {
  return texts.map((text) => ({ kind, text }));
}

/** The lines an edit replaces, with a little of what it leaves around them. */
function changedLines(before: string, after: string): ChangeLine[] {
  const old = split(before);
  const next = split(after);
  const shorter = Math.min(old.length, next.length);
  let head = 0;
  while (head < shorter && old[head] === next[head]) head += 1;
  let tail = 0;
  while (
    tail < shorter - head &&
    old[old.length - 1 - tail] === next[next.length - 1 - tail]
  ) {
    tail += 1;
  }
  const end = old.length - tail;
  return [
    ...lines("context", old.slice(Math.max(0, head - CONTEXT_LINES), head)),
    ...lines("deletion", old.slice(head, end)),
    ...lines("addition", next.slice(head, next.length - tail)),
    ...lines("context", old.slice(end, end + CONTEXT_LINES)),
  ];
}

function patchLine(text: string): ChangeLine {
  if (text.startsWith("*** ") || text.startsWith("@@")) {
    return { kind: "heading", text: text.replace(/^\*\*\* /, "") };
  }
  if (text.startsWith("+")) return { kind: "addition", text: text.slice(1) };
  if (text.startsWith("-")) return { kind: "deletion", text: text.slice(1) };
  return { kind: "context", text: text.replace(/^ /, "") };
}

/**
 * Read a request the way a person decides on it: the command, or the change
 * itself. It goes by the arguments' shape, as the terminal's approval card
 * does, so a tool this client does not know still shows what it was given.
 */
export function approvalView(request: Approval["request"]): ApprovalView {
  const given = request.arguments;
  const args: Record<string, unknown> =
    typeof given === "object" && given !== null && !Array.isArray(given)
      ? given
      : {};
  const without = (...shown: (string | undefined)[]) =>
    Object.fromEntries(
      Object.entries(args).filter(([key]) => !shown.includes(key)),
    );
  const named = (keys: string[]) =>
    keys.find((key) => typeof args[key] === "string" && args[key]);

  // Whatever it is called, a server decides what its tool does, and where.
  if (String(request.toolName).startsWith("mcp__")) return { kind: "other", rest: args };

  if (request.toolName === "web_fetch" && typeof args.url === "string") {
    return { kind: "page", url: args.url, rest: without("url") };
  }

  const pathKey = named(PATH_KEYS);
  if (pathKey) {
    const path = args[pathKey] as string;
    const { old_string: before, new_string: after, content } = args;
    if (typeof before === "string" && typeof after === "string") {
      return {
        kind: "edit",
        path,
        lines: changedLines(before, after),
        everyMatch: /^(true|1|yes)$/i.test(String(args.replace_all)),
        joinsNext: before.endsWith("\n") && after !== "" && !after.endsWith("\n"),
        rest: without(pathKey, "old_string", "new_string", "replace_all"),
      };
    }
    if (typeof content === "string") {
      return {
        kind: "write",
        path,
        lines: lines("addition", split(content)),
        rest: without(pathKey, "content"),
      };
    }
  }

  const patchKey = named(["patch", "input"]);
  const patch = patchKey ? (args[patchKey] as string) : "";
  const paths = [...patch.matchAll(PATCHED_FILE)].map((match) => match[1].trim());
  if (paths.length) {
    return {
      kind: "patch",
      paths,
      lines: split(patch)
        .filter((line) => !/^\*\*\* (?:Begin|End) Patch\s*$/.test(line))
        .map(patchLine),
      rest: without(patchKey),
    };
  }

  const commandKey = COMMAND_KEYS.find(
    (key) => args[key] && (typeof args[key] === "string" || Array.isArray(args[key])),
  );
  if (commandKey) {
    const value = args[commandKey];
    const folderKey = named(FOLDER_KEYS);
    return {
      kind: "command",
      command: Array.isArray(value) ? value.join("\n") : String(value),
      folder: folderKey ? (args[folderKey] as string) : null,
      rest: without(commandKey, folderKey),
    };
  }
  return { kind: "other", rest: args };
}
