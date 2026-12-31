import type { TFunction } from "i18next";

import type { ExecutionAccessPreset } from "../../generated/app-server";

export type ComposerCommand =
  | { type: "new" }
  | { type: "paper" }
  | { type: "review" }
  | { type: "fork" }
  | { type: "rewind" }
  | { type: "clear" }
  | { type: "compact" }
  | { type: "rename"; title: string }
  | { type: "model"; model: string | null }
  | { type: "permission"; accessPreset: ExecutionAccessPreset | null };

/** What `/goal` does to the Goal card above the message box. */
export type GoalCommand =
  | { type: "goal"; action: "write"; objective: string }
  | { type: "goal"; action: "pause" | "resume" };

export interface CommandDefinition {
  name: string;
  usage: string;
  description: string;
}

export const commandDefinitions: CommandDefinition[] = [
  { name: "new", usage: "/new", description: "Create a code Session" },
  { name: "paper", usage: "/paper", description: "Create a Paper2Code Session" },
  { name: "goal", usage: "/goal ", description: "Set a Goal to work until it is met" },
  { name: "review", usage: "/review", description: "Open the Review workbench" },
  { name: "fork", usage: "/fork", description: "Fork into an isolated worktree" },
  {
    name: "compact",
    usage: "/compact",
    description: "Sum up the conversation so far, to make room",
  },
  {
    name: "clear",
    usage: "/clear",
    description: "Let DeepCode forget the conversation so far",
  },
  { name: "rename", usage: "/rename ", description: "Rename this Session" },
  {
    name: "rewind",
    usage: "/rewind",
    description: "Go back to before your last message",
  },
  { name: "model", usage: "/model ", description: "Set a model or use default" },
  {
    name: "permissions",
    usage: "/permissions ",
    description: "Set this Session's tool access",
  },
];

export type CommandParseResult =
  | { ok: true; command: ComposerCommand | GoalCommand }
  | { ok: false; message: string };

function requireNoArgument(
  name: string,
  argument: string,
  t: TFunction,
): CommandParseResult | null {
  return argument
    ? {
        ok: false,
        message: t(
          "composer.command.noArgument",
          "/{{name}} does not accept an argument.",
          { name },
        ),
      }
    : null;
}

export function parseComposerCommand(
  value: string,
  t: TFunction,
): CommandParseResult | null {
  const input = value.trim();
  // A path or a comment starts with a slash too, and is an ordinary message.
  if (!/^\/[a-z-]*(\s|$)/i.test(input)) return null;
  const separator = input.search(/\s/);
  const name = (
    separator === -1 ? input.slice(1) : input.slice(1, separator)
  ).toLocaleLowerCase();
  const argument = separator === -1 ? "" : input.slice(separator).trim();

  switch (name) {
    case "new":
    case "paper":
    case "review":
    case "fork":
    case "rewind":
    case "clear":
    case "compact": {
      const error = requireNoArgument(name, argument, t);
      return error ?? { ok: true, command: { type: name } };
    }
    case "goal":
      return {
        ok: true,
        command:
          argument === "pause" || argument === "resume"
            ? { type: "goal", action: argument }
            : { type: "goal", action: "write", objective: argument },
      };
    case "rename":
      return argument
        ? { ok: true, command: { type: "rename", title: argument } }
        : {
            ok: false,
            message: t(
              "composer.command.usage.rename",
              "Usage: /rename <Session title>",
            ),
          };
    case "model":
      return argument
        ? {
            ok: true,
            command: {
              type: "model",
              model: argument === "default" ? null : argument,
            },
          }
        : {
            ok: false,
            message: t(
              "composer.command.usage.model",
              "Usage: /model <model id | default>",
            ),
          };
    case "permission":
    case "permissions": {
      const aliases: Record<string, ExecutionAccessPreset | null> = {
        ask: "ask",
        approval: "ask",
        "read-only": "read_only",
        read_only: "read_only",
        plan: "read_only",
        "full-access": "full_access",
        full_access: "full_access",
        inherit: null,
        default: null,
      };
      const key = argument.toLocaleLowerCase();
      return Object.hasOwn(aliases, key)
        ? {
            ok: true,
            command: { type: "permission", accessPreset: aliases[key] ?? null },
          }
        : {
            ok: false,
            message: t(
              "composer.command.usage.permissions",
              "Usage: /permissions <ask | read-only | full-access | inherit>",
            ),
          };
    }
    default:
      return {
        ok: false,
        message: t("composer.command.unknown", "Unknown command: /{{name}}", {
          name: name || "…",
        }),
      };
  }
}

export function matchingCommands(value: string): CommandDefinition[] {
  const input = value.trimStart();
  if (!input.startsWith("/") || input.includes("\n")) return [];
  const query = input.slice(1).split(/\s/, 1)[0].toLocaleLowerCase();
  return commandDefinitions.filter((definition) =>
    definition.name.startsWith(query),
  );
}
