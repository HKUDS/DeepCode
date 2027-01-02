import type { TFunction } from "i18next";
import type { ReactNode } from "react";
import { Trans, useTranslation } from "react-i18next";

import { visible, visibleLine } from "../../app/visibleText";
import type { Approval, ApprovalDecision } from "../../generated/app-server";
import { pathInFolder, useSessionFolder } from "../thread/sessionFolder";
import { approvalView, type ApprovalView, type ChangeLine } from "./approvalView";
import { approvalCategoryLabel } from "./itemPresentation";
import styles from "./ApprovalCard.module.css";

interface ApprovalCardProps {
  /** A pending approval: once answered, its row says the outcome. */
  approval: Approval;
  busy: boolean;
  onRespond(approvalId: string, decision: ApprovalDecision): void;
}

// A longer change is cut here, and the card says by how much.
const LINES_MAX = 1000;
const ARGUMENTS_MAX = 4000;

// The service's standing sentences ("Changing files needs your approval.").
// The card's own question already says that; any other reason is shown.
const STANDING_REASON = /needs your approval\.$/;

// What "always allow" covers ("`git status …`", "edits in this workspace"),
// computed by the service so every client names the same scope. Its commands
// and paths, in backticks, are set as code; its few words are translated.
const SCOPE_PART =
  /(`[^`]*`|edits in this workspace|edits to |this exact change|exactly |, | and )/;

function sessionScope(target: string, t: TFunction): ReactNode[] {
  const words: Record<string, string> = {
    "edits in this workspace": t("approval.workspaceEdits", "edits in this workspace"),
    "edits to ": t("approval.scope.editsTo", "edits to "),
    "this exact change": t("approval.scope.exactChange", "this exact change"),
    "exactly ": t("approval.scope.exactly", "exactly "),
    ", ": t("approval.scope.comma", ", "),
    " and ": t("approval.scope.and", " and "),
  };
  return visible(target).split(SCOPE_PART).map((part, index) =>
    part.startsWith("`") && part.length > 1 ? (
      <code key={index}>{readableTool(part.slice(1, -1))}</code>
    ) : (
      (words[part] ?? part)
    ),
  );
}

function SessionLabel({ approval }: { approval: Approval }) {
  const { t } = useTranslation();
  const scope = approval.request.sessionScope;
  const target =
    typeof scope === "object" && scope !== null && !Array.isArray(scope) ? scope.target : undefined;
  if (typeof target !== "string" || !target) {
    return t("approval.allowSession", "Allow for Session");
  }
  return (
    <Trans
      t={t}
      i18nKey="approval.allowSessionScope"
      defaults="Always allow <scope/> this Session"
      components={{ scope: <span>{sessionScope(target, t)}</span> }}
    />
  );
}

/** An MCP tool as "server: tool"; every other name as it is. */
function readableTool(name: string): string {
  const [, server, tool] = /^mcp__(.+?)__(.+)$/.exec(name) ?? [];
  return tool ? `${server}: ${tool}` : name;
}

function question(
  view: ApprovalView,
  tool: string,
  folder: string | null,
  t: TFunction,
): string {
  switch (view.kind) {
    case "command":
      return t("approval.ask.command", "Run this command?");
    case "edit":
      return t("approval.ask.edit", "Change {{path}}?", {
        path: pathInFolder(view.path, folder),
      });
    case "write":
      return t("approval.ask.write", "Write {{path}}?", {
        path: pathInFolder(view.path, folder),
      });
    case "patch":
      return view.paths.length === 1
        ? t("approval.ask.edit", "Change {{path}}?", {
            path: pathInFolder(view.paths[0], folder),
          })
        : t("approval.ask.patch", "Change {{count}} files?", {
            count: view.paths.length,
          });
    case "page":
      return t("approval.ask.page", "Open this web page?");
    default:
      return t("approval.ask.tool", "Use {{tool}}?", { tool: readableTool(tool) });
  }
}

const PATCHED_FILE = /^(Add|Update|Delete) File: (.+)$/;

/** A line of a change; a patch's file marker as the file's name. */
function lineText({ kind, text }: ChangeLine, t: TFunction): string {
  const [, action, path] = (kind === "heading" && PATCHED_FILE.exec(text)) || [];
  if (action === "Add") return t("approval.file.added", "{{path}} (new file)", { path });
  if (action === "Delete") return t("approval.file.deleted", "{{path}} (deleted)", { path });
  return path ?? text;
}

function Change({ lines }: { lines: ChangeLine[] }) {
  const { t } = useTranslation();
  const hidden = lines.length - LINES_MAX;
  return (
    <div className={styles.change}>
      {lines.slice(0, LINES_MAX).map((line, index) => (
        <code
          data-kind={line.kind}
          data-file={(line.kind === "heading" && PATCHED_FILE.test(line.text)) || undefined}
          key={index}
        >
          <i>{line.kind === "addition" ? "+" : line.kind === "deletion" ? "−" : ""}</i>
          <span>
            {line.kind === "heading" ? visible(lineText(line, t)) : visibleLine(line.text)}
          </span>
        </code>
      ))}
      {hidden > 0 ? (
        <p>{t("approval.moreLines", "{{count}} more lines", { count: hidden })}</p>
      ) : null}
    </div>
  );
}

function Arguments({ value }: { value: Record<string, unknown> }) {
  const { t } = useTranslation();
  return (
    <dl className={styles.values}>
      {Object.entries(value).map(([name, given]) => {
        const text =
          typeof given === "string"
            ? given
            : Array.isArray(given) && given.every((entry) => typeof entry !== "object")
              ? given.join(", ")
              : JSON.stringify(given, null, 2);
        return (
          <div key={name}>
            <dt>{visible(name)}</dt>
            <dd>
              {visible(text.slice(0, ARGUMENTS_MAX), true)}
              {text.length > ARGUMENTS_MAX
                ? `\n${t("approval.moreCharacters", "{{count}} more characters", {
                    count: text.length - ARGUMENTS_MAX,
                  })}`
                : null}
            </dd>
          </div>
        );
      })}
    </dl>
  );
}

export function ApprovalCard({ approval, busy, onRespond }: ApprovalCardProps) {
  const { t } = useTranslation();
  const folder = useSessionFolder();
  const { toolName, reason } = approval.request;
  const tool =
    typeof toolName === "string" && toolName.trim()
      ? toolName
      : t("approval.sensitiveOperation", "Sensitive operation");
  const view = approvalView(approval.request);
  const hasRest = Object.keys(view.rest).length > 0;
  const note =
    view.kind === "write"
      ? t("approval.replacesFile", "If the file already exists, all of it is replaced.")
      : view.kind === "edit" && view.everyMatch
        ? t("approval.everyMatch", "Changes every match in the file.")
        : view.kind === "command" && view.folder && view.folder !== folder
          ? t("approval.inFolder", "Runs in {{folder}}", { folder: visible(view.folder) })
          : null;
  return (
    <section
      className={styles.card}
      aria-label={t("approval.label", "Approval required")}
    >
      <header>
        <strong>{visible(question(view, tool, folder, t))}</strong>
        {approval.category === "destructive" ? (
          <em>{approvalCategoryLabel(approval.category, t)}</em>
        ) : null}
        {view.kind === "other" ? null : <small>{tool}</small>}
      </header>
      {typeof reason === "string" && reason && !STANDING_REASON.test(reason) ? (
        <p className={styles.note}>{visible(reason, true)}</p>
      ) : null}
      {view.kind === "command" ? (
        <pre className={styles.code}>{visible(view.command, true)}</pre>
      ) : view.kind === "page" ? (
        <pre className={styles.code}>{visible(view.url)}</pre>
      ) : view.kind === "other" ? (
        hasRest ? <Arguments value={view.rest} /> : null
      ) : (
        <Change lines={view.lines} />
      )}
      {note ? <p className={styles.note}>{note}</p> : null}
      {view.kind === "edit" && view.joinsNext ? (
        <p className={styles.note}>
          {t("approval.joinsNext", "The next line of the file joins the end of this text.")}
        </p>
      ) : null}
      {view.kind !== "other" && hasRest ? (
        <details className={styles.arguments}>
          <summary>{t("approval.reviewArguments", "Review arguments")}</summary>
          <Arguments value={view.rest} />
        </details>
      ) : null}
      <div className={styles.actions}>
        <button
          className={styles.primary}
          type="button"
          onClick={() => onRespond(approval.id, "approved_once")}
          disabled={busy}
        >
          {t("approval.allowOnce", "Allow once")}
        </button>
        <button
          type="button"
          onClick={() => onRespond(approval.id, "approved_session")}
          disabled={busy}
        >
          <SessionLabel approval={approval} />
        </button>
        <button
          className={styles.deny}
          type="button"
          onClick={() => onRespond(approval.id, "denied")}
          disabled={busy}
        >
          {t("approval.deny", "Deny")}
        </button>
      </div>
    </section>
  );
}
