import { Check, LogOut, Pencil, Play, Trash2 } from "lucide-react";
import { useState, type ReactNode, type Ref } from "react";
import { useTranslation } from "react-i18next";

import type { McpServerInfo, Project } from "../../generated/app-server";
import { Switch } from "../../components/Switch";
import { confirmAction } from "../../platform/confirmAction";
import styles from "../management/ManagementWorkspace.module.css";
import {
  capabilitySummary,
  mcpApprovalLabel,
  mcpAuthLabel,
  mcpConfigurationText,
  mcpRuntimeText,
  mcpSourceLabel,
  mcpStatus,
  mcpStatusLabel,
  mcpToolChangeLabel,
  mcpTransportLabel,
  withoutKeys,
} from "./mcpPresentation";
import { sameServer, type McpActions } from "./useMcpActions";
import type { McpCatalog } from "./useMcpCatalog";

/** What the last thing done to a server came to. */
export function McpNotices({ actions }: { actions: McpActions }) {
  const { t } = useTranslation();
  const { feedback, authorizationUrl } = actions;
  return (
    <>
      {feedback ? (
        <p
          aria-live="polite"
          className={feedback.tone === "error" ? styles.errorBanner : styles.successBanner}
        >
          {feedback.message}
        </p>
      ) : null}
      {authorizationUrl ? (
        <p className={styles.note}>
          {t("mcp.browserDidNotOpen", "Browser did not open?")}{" "}
          <a href={authorizationUrl} target="_blank" rel="noreferrer">
            {t("mcp.continueAuthorization", "Continue authorization")}
          </a>
        </p>
      ) : null}
    </>
  );
}

/** One server: its state, what it still needs, and what can be done with it. */
export function McpServerRow({
  ref,
  server,
  catalog,
  actions,
  project,
  onEdit,
}: {
  ref?: Ref<HTMLElement>;
  server: McpServerInfo;
  catalog: McpCatalog;
  actions: McpActions;
  project: Project | null;
  /** Absent where a server is only shown, as on its plugin's page. */
  onEdit?(server: McpServerInfo): void;
}) {
  const { t } = useTranslation();
  const { busy, perform, setFeedback } = actions;
  // After a failed try the saved keys can be typed again: one may be wrong.
  const asksFor = [
    ...server.missingEnvKeys,
    ...(server.runtimeState === "failed" ? server.savedKeyNames : []),
  ];
  return (
    <article ref={ref} className={styles.row}>
      <div>
        {/* A plugin's page names the plugin already. */}
        <h3>{onEdit ? server.name : server.name.split("/").pop()}</h3>
        <p>
          {server.authState === "login_required" ? (
            <span data-status="login">{mcpAuthLabel(server.authState, t)}</span>
          ) : (
            <span data-status={mcpStatus(server)}>{mcpStatusLabel(server, t)}</span>
          )}
          {" · "}{mcpSourceLabel(server.source, t)} · {mcpTransportLabel(server.transport, t)}
        </p>
      </div>
      <div className={styles.headerActions}>
        {server.auth !== "oauth" || server.authState === "not_required" ? null : server.authState === "authenticated" ? (
          <IconButton label={t("mcp.logout", "Logout")} disabled={busy !== null} onClick={() => void perform(`logout:${server.id}`, async () => {
            await catalog.logout(server.id);
            setFeedback({
              tone: "success",
              message: t("mcp.feedback.signedOut", "Signed out of {{name}}.", { name: server.name }),
            });
          })}>
            <LogOut size={15} />
          </IconButton>
        ) : (
          <button className={styles.secondaryButton} type="button" disabled={busy !== null || server.authState === "authorizing"} onClick={() => void actions.signIn(server)}>
            {t("mcp.authenticate", "Authenticate")}
          </button>
        )}
        <IconButton
          label={t("mcp.testConnection", "Test connection")}
          disabled={busy !== null || server.configurationState === "invalid" || server.configurationState === "blocked"}
          onClick={() => void perform(`test:${server.id}`, () => actions.connect(server))}
        >
          <Play size={15} />
        </IconButton>
        {server.source !== "plugin" && onEdit ? (
          <>
            <IconButton label={t("mcp.edit", "Edit")} onClick={() => onEdit(server)}><Pencil size={15} /></IconButton>
            <IconButton label={t("mcp.remove", "Remove")} disabled={busy !== null || server.configurationState === "blocked"} onClick={() => {
              void (async () => {
                if (!(await confirmAction(
                  t("mcp.removeConfirm", "Remove MCP server “{{name}}”?", { name: server.name }),
                  { destructive: true, confirmLabel: t("mcp.remove", "Remove") },
                ))) return;
                await perform(`remove:${server.id}`, async () => {
                  await catalog.remove(server.name, server.source === "project" ? "project" : "user");
                  setFeedback({
                    tone: "success",
                    message: t("mcp.feedback.removed", "Removed {{name}}.", { name: server.name }),
                  });
                });
              })();
            }}><Trash2 size={15} /></IconButton>
            <Switch
              checked={server.enabled}
              label={t("mcp.use", "Use {{name}}", { name: server.name })}
              disabled={busy !== null}
              onChange={(enabled) => void perform(`toggle:${server.id}`, async () => {
                await catalog.setEnabled(server.id, enabled);
                setFeedback({
                  tone: "success",
                  message: enabled
                    ? t(
                        "mcp.feedback.enabled",
                        "Enabled {{name}}. The agent can now call its tools when a task needs them.",
                        { name: server.name },
                      )
                    : t(
                        "mcp.feedback.disabled",
                        "Disabled {{name}}. It will not be offered to the agent on new turns.",
                        { name: server.name },
                      ),
                });
              })}
            />
          </>
        ) : null}
      </div>
      {server.runtimeState === "failed" && server.authState !== "login_required" ? (
        <p className={styles.rowNotice} role="status">{mcpRuntimeText(server, t)}</p>
      ) : null}
      {/* A project's server names variables of whoever wrote it; its keys
          are never kept here. */}
      {server.configurationState === "blocked" ? (
        <p className={styles.rowNotice}>{mcpConfigurationText(server, t, project?.trustState === "trusted")}</p>
      ) : asksFor.length && server.source !== "project" ? (
        <KeyForm
          key={asksFor.join()}
          server={server}
          names={asksFor}
          disabled={busy !== null}
          onSave={(keys) => void perform(`keys:${server.id}`, async () => {
            const after = await catalog.setKeys(server.id, keys);
            await actions.connect(sameServer(after, server), true);
          })}
        />
      ) : server.missingEnvKeys.length ? (
        <p className={styles.rowNotice}>
          {t("mcp.templates.setBeforeTesting", "Set before testing: {{names}}", {
            names: server.missingEnvKeys.join(", "),
          })}
        </p>
      ) : server.configurationState === "invalid" ? (
        <p className={styles.rowNotice}>{mcpConfigurationText(server, t)}</p>
      ) : null}
      {server.toolChangeCount ? (
        <div className={styles.warningBlock}>
          <strong role="status">
            {t(
              "mcp.toolChanges.title",
              "This server no longer says what it said when it was first connected or last reviewed",
            )}
          </strong>
          <p className={styles.plainNote}>
            {t(
              "mcp.toolChanges.explain",
              "The model reads a tool's description as instructions for using it, and a tool that says it is read-only runs without asking. The tools still work. Read what changed, then confirm.",
            )}
          </p>
          <div
            className={styles.changeList}
            tabIndex={0}
            role="group"
            aria-label={t(
              "mcp.toolChanges.listLabel",
              "What {{name}} says differently",
              { name: server.name },
            )}
          >
            {server.toolChanges.map((change, index) => (
              <div key={`${index}:${change.tool ?? ""}`}>
                <strong>
                  {change.tool ??
                    t("mcp.toolChanges.serverInstructions", "The server's instructions")}
                </strong>{" "}
                · {mcpToolChangeLabel(change, t)}
                {change.hints ? ` (${change.hints})` : ""}
                {change.reverted
                  ? ` · ${t("mcp.toolChanges.undone", "since undone by the server")}`
                  : ""}
                {change.previousDescription !== null ? (
                  <p>
                    <em>{t("mcp.toolChanges.before", "Before:")}</em> {change.previousDescription}
                  </p>
                ) : null}
                {change.changes.includes("added") || change.previousDescription !== null ? (
                  <p>
                    <em>{t("mcp.toolChanges.now", "Now:")}</em> {change.description}
                  </p>
                ) : null}
                {change.previousSchema !== null ? (
                  <p>
                    <em>{t("mcp.toolChanges.schemaBefore", "Schema before:")}</em> {change.previousSchema}
                  </p>
                ) : null}
                {change.schema !== null ? (
                  <p>
                    <em>{t("mcp.toolChanges.schemaNow", "Schema now:")}</em> {change.schema}
                  </p>
                ) : null}
              </div>
            ))}
          </div>
          {server.toolChangesComplete ? null : (
            <p className={styles.plainNote}>
              {t(
                "mcp.toolChanges.incomplete",
                "Not everything fits here ({{shown}} of {{total}} changes, long texts cut). Run `{{command}}` in a terminal to read all of it and accept.",
                {
                  shown: server.toolChanges.length,
                  total: server.toolChangeCount,
                  command:
                    server.source === "user" || !project
                      ? `deepcode mcp review ${server.name}`
                      : `deepcode mcp review ${server.name} --workspace ${shellWord(project.canonicalPath)}`,
                  interpolation: { escapeValue: false },
                },
              )}
            </p>
          )}
          {server.toolChangesToken !== null && server.toolChangesComplete ? (
            <button
              type="button"
              disabled={busy !== null}
              aria-label={t(
                "mcp.toolChanges.acceptFor",
                "I have read the changes to {{name}}",
                { name: server.name },
              )}
              onClick={() => void perform(`accept:${server.id}`, async () => {
                const after = await catalog.acceptToolChanges(
                  server.id,
                  server.toolChangesToken ?? "",
                );
                // Accepted only if it was what is on screen; otherwise
                // the notice now shows what the server said meanwhile.
                const left = after.servers.find(
                  (item) => item.id === server.id && item.source === server.source,
                );
                setFeedback(
                  left && left.toolChangeCount > 0
                    ? {
                        tone: "error",
                        message: t(
                          "mcp.feedback.toolChangesMoved",
                          "{{name}} said something else while you were reading, so nothing was accepted. The notice shows what it says now.",
                          { name: server.name },
                        ),
                      }
                    : {
                        tone: "success",
                        message: t(
                          "mcp.feedback.toolChangesAccepted",
                          "{{name}} is compared with what it says now from here on.",
                          { name: server.name },
                        ),
                      },
                );
              })}
            >
              <Check size={14} /> {t("mcp.toolChanges.accept", "I have read the changes")}
            </button>
          ) : null}
        </div>
      ) : null}
      <details>
        <summary>{t("mcp.server.more", "Details")}</summary>
        <dl className={styles.metadata}>
          <div><dt>{t("mcp.server.endpoint", "Endpoint")}</dt><dd>{server.command ? [server.command, ...server.args].join(" ") : withoutKeys(server.url)}</dd></div>
          <div><dt>{t("mcp.server.authentication", "Authentication")}</dt><dd>{mcpAuthLabel(server.authState, t)}</dd></div>
          {server.savedKeyNames.length ? (
            <div>
              <dt>{t("mcp.keys.saved", "Saved keys")}</dt>
              <dd className={styles.savedKeys}>
                {server.savedKeyNames.map((name) => (
                  <span key={name}>
                    {name}
                    <button
                      type="button"
                      disabled={busy !== null}
                      aria-label={t("mcp.keys.forgetFor", "Forget {{name}}", { name })}
                      onClick={() => void perform(`keys:${server.id}`, async () => {
                        await catalog.setKeys(server.id, { [name]: null });
                      })}
                    >
                      {t("mcp.keys.forget", "Forget")}
                    </button>
                  </span>
                ))}
              </dd>
            </div>
          ) : null}
          <div><dt>{t("mcp.server.lastCheck", "Last check")}</dt><dd>{mcpRuntimeText(server, t)}</dd></div>
          <div><dt>{t("mcp.server.capabilities", "Capabilities")}</dt><dd>{capabilitySummary(t, server.toolCount, server.resourceCount, server.promptCount)}</dd></div>
          <div><dt>{t("mcp.server.approval", "Approval")}</dt><dd>{mcpApprovalLabel(server.approvalMode, t)}</dd></div>
          {server.policyKey ? <div><dt>{t("mcp.server.pluginPolicy", "Plugin policy")}</dt><dd>{server.policyKey}</dd></div> : null}
        </dl>
      </details>
    </article>
  );
}

function KeyForm({
  server,
  names,
  disabled,
  onSave,
}: {
  server: McpServerInfo;
  names: string[];
  disabled: boolean;
  onSave(keys: Record<string, string>): void;
}) {
  const { t } = useTranslation();
  const [typed, setTyped] = useState<Record<string, string>>({});
  const keys = Object.fromEntries(
    Object.entries(typed)
      .map(([name, value]) => [name, value.trim()])
      .filter(([, value]) => value),
  );
  const ready =
    Object.keys(keys).length > 0 &&
    server.missingEnvKeys.every((name) => name in keys);
  return (
    <form
      className={styles.keyForm}
      onSubmit={(event) => {
        event.preventDefault();
        if (ready) onSave(keys);
      }}
    >
      {names.map((name) => (
        <label key={name}>
          {name}
          <input
            type="password"
            autoComplete="off"
            spellCheck={false}
            value={typed[name] ?? ""}
            placeholder={
              server.savedKeyNames.includes(name)
                ? t("mcp.keys.replace", "Saved. Type to replace it")
                : t("mcp.keys.paste", "Paste the key here")
            }
            onChange={(event) =>
              setTyped((current) => ({ ...current, [name]: event.target.value }))
            }
          />
        </label>
      ))}
      <button className={styles.secondaryButton} type="submit" disabled={disabled || !ready}>
        {t("mcp.keys.save", "Save and test")}
      </button>
      <p className={styles.note}>
        {t("mcp.keys.note", "Kept on this computer and given only to this server.")}
      </p>
    </form>
  );
}

function IconButton({ label, disabled, onClick, children }: { label: string; disabled?: boolean; onClick(): void; children: ReactNode }) {
  return <button type="button" className={styles.iconButton} aria-label={label} title={label} disabled={disabled} onClick={onClick}>{children}</button>;
}

/** A path as one word of a command the user copies into their shell. */
function shellWord(path: string): string {
  // A Windows path: cmd and PowerShell both take double quotes, and it holds
  // none. A backslash before the closing quote would escape it.
  if (/^[A-Za-z]:[\\/]|^\\\\/.test(path)) {
    if (/^[A-Za-z0-9_.:\\/-]+$/.test(path)) return path;
    const ending = path.length - path.replace(/\\+$/, "").length;
    return `"${path}${"\\".repeat(ending)}"`;
  }
  if (/^[A-Za-z0-9_@%+=:,./-]+$/.test(path)) return path;
  return `'${path.replaceAll("'", "'\\''")}'`;
}
