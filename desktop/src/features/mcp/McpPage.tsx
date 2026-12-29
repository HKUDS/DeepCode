import {
  Check,
  ChevronLeft,
  ExternalLink,
  LogOut,
  Pencil,
  Play,
  RefreshCw,
  Trash2,
} from "lucide-react";
import {
  useState,
  type Dispatch,
  type ReactNode,
  type SetStateAction,
} from "react";
import type { TFunction } from "i18next";
import { useTranslation } from "react-i18next";

import type {
  ConfigScope,
  JsonObject,
  McpServerInfo,
  Project,
} from "../../generated/app-server";
import { configScopeLabel } from "../../app/configScope";
import { Switch } from "../../components/Switch";
import { confirmAction } from "../../platform/confirmAction";
import type { ClientRuntime } from "../../rpc/contracts";
import styles from "../management/ManagementWorkspace.module.css";
import {
  mcpApprovalLabel,
  mcpAuthLabel,
  mcpConfigurationText,
  mcpRuntimeText,
  mcpSourceLabel,
  mcpStatus,
  mcpStatusLabel,
  mcpToolChangeLabel,
  mcpTransportLabel,
} from "./mcpPresentation";
import { useMcpCatalog } from "./useMcpCatalog";

type Transport = "stdio" | "sse" | "streamableHttp";

interface Draft {
  name: string;
  scope: ConfigScope;
  transport: Transport;
  auth: "none" | "oauth";
  command: string;
  args: string;
  cwd: string;
  url: string;
  envVars: string;
  requiredEnvVars: string;
  credentialEnv: string;
  headerEnv: string;
  urlParamEnv: string;
  enabledTools: string;
  disabledTools: string;
  // "approve" is loaded as "auto"; the editor never writes it.
  approvalMode: "auto" | "prompt" | "writes";
  startupTimeout: string;
  toolTimeout: string;
  required: boolean;
}

interface Feedback {
  tone: "success" | "error";
  message: string;
}

const EMPTY_DRAFT: Draft = {
  name: "",
  scope: "user",
  transport: "stdio",
  auth: "none",
  command: "",
  args: "",
  cwd: "",
  url: "",
  envVars: "",
  requiredEnvVars: "",
  credentialEnv: "",
  headerEnv: "",
  urlParamEnv: "",
  enabledTools: "",
  disabledTools: "",
  approvalMode: "writes",
  startupTimeout: "10",
  toolTimeout: "60",
  required: false,
};

export function McpPage({
  runtime,
  project,
}: {
  runtime: ClientRuntime;
  project: Project | null;
}) {
  const { t } = useTranslation();
  const catalog = useMcpCatalog(runtime, project);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<Feedback | null>(null);
  const [authorizationUrl, setAuthorizationUrl] = useState<string | null>(null);
  const servers = catalog.inventory?.servers ?? [];
  const presets = catalog.presets?.presets ?? [];
  const canUseProjectScope = project?.trustState === "trusted";
  const editing =
    draft &&
    servers.find(
      (server) => server.name === draft.name && server.source === draft.scope,
    );

  const perform = async (key: string, operation: () => Promise<void>) => {
    setBusy(key);
    setFeedback(null);
    setAuthorizationUrl(null);
    try {
      await operation();
    } catch (cause) {
      setFeedback({
        tone: "error",
        message: cause instanceof Error ? cause.message : String(cause),
      });
    } finally {
      setBusy(null);
    }
  };

  const save = async () => {
    const name = draft?.name.trim();
    if (!draft || !name) return;
    // Maps are sent whole, and the service replaces them: a line removed
    // here is removed from the saved server.
    const server: JsonObject = {
      type: draft.transport,
      enabled: editing?.enabled ?? false,
      required: draft.required,
      startupTimeoutSeconds: numberValue(draft.startupTimeout, 10),
      toolTimeoutSeconds: numberValue(draft.toolTimeout, 60),
      approvalMode: draft.approvalMode,
      disabledTools: csv(draft.disabledTools),
      // The form shows these when editing, so a blank one clears the saved
      // value: the service merges the patch, and a missing key keeps it.
      enabledTools: draft.enabledTools.trim() ? csv(draft.enabledTools) : null,
      ...(draft.transport === "stdio"
        ? {
            command: draft.command.trim(),
            args: lines(draft.args),
            cwd: draft.cwd.trim() || null,
            envVars: csv(draft.envVars),
            requiredEnvVars: csv(draft.requiredEnvVars),
            credentialEnv: credentialMap(draft.credentialEnv),
          }
        : {
            url: draft.url.trim(),
            auth: draft.auth === "oauth" ? "oauth" : null,
            envHttpHeaders: stringMap(draft.headerEnv),
            envUrlParams: stringMap(draft.urlParamEnv),
          }),
    };
    await perform(`save:${name}`, async () => {
      await catalog.upsert(name, draft.scope, server);
      setDraft(null);
      setFeedback({
        tone: "success",
        message: t(
          "mcp.feedback.saved",
          "Saved {{name}}. No server process was started. Test it before enabling.",
          { name },
        ),
      });
    });
  };

  const edit = (server: McpServerInfo) => {
    setDraft({
      ...EMPTY_DRAFT,
      name: server.name,
      scope: server.source === "project" ? "project" : "user",
      transport: server.transport,
      auth: server.auth === "oauth" ? "oauth" : "none",
      command: server.command ?? "",
      args: server.args.join("\n"),
      cwd: server.cwd ?? "",
      url: server.url ?? "",
      envVars: server.forwardedEnvKeys.join(", "),
      requiredEnvVars: server.requiredEnvKeys.join(", "),
      credentialEnv: Object.entries(server.credentialEnv)
        .map(([name, reference]) => `${name}=${reference.replace(/^provider:/, "")}`)
        .join("\n"),
      headerEnv: mapLines(server.envHttpHeaders),
      urlParamEnv: mapLines(server.envUrlParams),
      enabledTools: server.enabledTools?.join(", ") ?? "",
      disabledTools: server.disabledTools.join(", "),
      // "approve" adds no checks, exactly like "auto" (core/harness/permissions.py);
      // the editor offers the one name for both.
      approvalMode: server.approvalMode === "approve" ? "auto" : server.approvalMode,
      startupTimeout: String(server.startupTimeoutSeconds),
      toolTimeout: String(server.toolTimeoutSeconds),
      required: server.required,
    });
  };

  const notices = (
    <>
      {catalog.error ? <p className={styles.errorBanner}>{catalog.error}</p> : null}
      {feedback ? (
        <p
          aria-live="polite"
          className={feedback.tone === "error" ? styles.errorBanner : styles.successBanner}
        >
          {feedback.message}
        </p>
      ) : null}
    </>
  );

  if (draft) {
    const close = () => {
      setDraft(null);
      setFeedback(null);
    };
    return (
      <section className={styles.page} aria-labelledby="mcp-title">
        <button type="button" className={styles.back} onClick={close}>
          <ChevronLeft size={15} aria-hidden="true" />
          {t("mcp.title", "MCP Servers")}
        </button>
        <header className={styles.pageHeader}>
          <div>
            <h1 id="mcp-title">
              {editing?.name ?? t("mcp.form.title", "Connect an MCP server")}
            </h1>
            <p>
              {t(
                "mcp.form.note",
                "New servers stay disabled. Saving never starts a process.",
              )}
            </p>
          </div>
        </header>
        {notices}
        <div className={styles.formGrid}>
          <Field label={t("mcp.form.name", "Name")}><input autoFocus={!editing} value={draft.name} onChange={(event) => update(setDraft, "name", event.target.value)} /></Field>
          <Field label={t("mcp.form.transport", "Transport")}><select value={draft.transport} onChange={(event) => update(setDraft, "transport", event.target.value as Transport)}><option value="stdio">{mcpTransportLabel("stdio", t)}</option><option value="streamableHttp">{mcpTransportLabel("streamableHttp", t)}</option><option value="sse">{mcpTransportLabel("sse", t)}</option></select></Field>
          {draft.transport === "stdio" ? (
            <>
              <Field label={t("mcp.form.command", "Command")} wide><input value={draft.command} onChange={(event) => update(setDraft, "command", event.target.value)} placeholder={t("mcp.form.commandPlaceholder", "Executable or absolute path")} /></Field>
              <Field label={t("mcp.form.arguments", "Arguments")} wide><textarea rows={3} value={draft.args} onChange={(event) => update(setDraft, "args", event.target.value)} placeholder={t("mcp.form.argumentsPlaceholder", "One argument per line")} /></Field>
            </>
          ) : (
            <>
              <Field label="URL" wide><input value={draft.url} onChange={(event) => update(setDraft, "url", event.target.value)} placeholder="https://example.com/mcp" /></Field>
              <Field label={t("mcp.form.authentication", "Authentication")}><select value={draft.auth} onChange={(event) => update(setDraft, "auth", event.target.value as Draft["auth"])}><option value="none">{t("mcp.form.authNone", "None / configured headers")}</option><option value="oauth">OAuth</option></select></Field>
            </>
          )}
          <Field label={t("mcp.form.scope", "Scope")}><select value={draft.scope} onChange={(event) => update(setDraft, "scope", event.target.value as ConfigScope)}><option value="user">{configScopeLabel("user", t)}</option><option value="project" disabled={!canUseProjectScope}>{configScopeLabel("project", t)}</option></select></Field>
        </div>
        <details className={styles.advancedSettings} open={Boolean(editing)}>
          <summary>{t("mcp.form.more", "More options")}</summary>
          <div className={styles.formGrid}>
            {draft.transport === "stdio" ? (
              <>
                <Field label={t("mcp.form.cwd", "Working directory")}><input value={draft.cwd} onChange={(event) => update(setDraft, "cwd", event.target.value)} /></Field>
                <Field label={t("mcp.form.forwardEnvironment", "Forward environment")}><input value={draft.envVars} onChange={(event) => update(setDraft, "envVars", event.target.value)} placeholder="OPTIONAL_NAME" /></Field>
                <Field label={t("mcp.form.requiredEnvironment", "Required environment")}><input value={draft.requiredEnvVars} onChange={(event) => update(setDraft, "requiredEnvVars", event.target.value)} placeholder="REQUIRED_API_KEY" /></Field>
                <Field label={t("mcp.form.credentialBindings", "Credential bindings")} wide><textarea rows={2} value={draft.credentialEnv} onChange={(event) => update(setDraft, "credentialEnv", event.target.value)} placeholder="API_KEY=openrouter" /></Field>
              </>
            ) : (
              <>
                <Field label={t("mcp.form.headerEnv", "Headers from environment")} wide><textarea rows={2} value={draft.headerEnv} onChange={(event) => update(setDraft, "headerEnv", event.target.value)} placeholder="Authorization=MY_HEADER_ENV" /></Field>
                <Field label={t("mcp.form.urlParamEnv", "URL parameters from environment")} wide><textarea rows={2} value={draft.urlParamEnv} onChange={(event) => update(setDraft, "urlParamEnv", event.target.value)} placeholder="apiKey=MY_API_KEY" /></Field>
              </>
            )}
            <Field label={t("mcp.form.approval", "Approval")}><select value={draft.approvalMode} onChange={(event) => update(setDraft, "approvalMode", event.target.value as Draft["approvalMode"])}><option value="writes">{mcpApprovalLabel("writes", t)}</option><option value="prompt">{mcpApprovalLabel("prompt", t)}</option><option value="auto">{mcpApprovalLabel("auto", t)}</option></select></Field>
            <Field label={t("mcp.form.enabledTools", "Enabled tools")}><input value={draft.enabledTools} onChange={(event) => update(setDraft, "enabledTools", event.target.value)} placeholder={t("mcp.form.enabledToolsPlaceholder", "Blank means all")} /></Field>
            <Field label={t("mcp.form.disabledTools", "Disabled tools")}><input value={draft.disabledTools} onChange={(event) => update(setDraft, "disabledTools", event.target.value)} /></Field>
            <Field label={t("mcp.form.startupTimeout", "Startup timeout (seconds)")}><input type="number" min="1" value={draft.startupTimeout} onChange={(event) => update(setDraft, "startupTimeout", event.target.value)} /></Field>
            <Field label={t("mcp.form.toolTimeout", "Tool timeout (seconds)")}><input type="number" min="1" value={draft.toolTimeout} onChange={(event) => update(setDraft, "toolTimeout", event.target.value)} /></Field>
            <label className={styles.checkboxField}><input type="checkbox" checked={draft.required} onChange={(event) => update(setDraft, "required", event.target.checked)} /> {t("mcp.form.required", "Required for agent startup")}</label>
          </div>
        </details>
        <div className={styles.formActions}>
          <button type="button" onClick={close}>{t("mcp.form.cancel", "Cancel")}</button>
          <button className={styles.primaryButton} type="button" disabled={busy !== null || !draft.name.trim()} onClick={() => void save()}>{editing ? t("mcp.form.saveChanges", "Save changes") : t("mcp.form.add", "Add custom server")}</button>
        </div>
      </section>
    );
  }

  return (
    <section className={styles.page} aria-labelledby="mcp-title">
      <header className={styles.pageHeader}>
        <div>
          <h1 id="mcp-title">{t("mcp.title", "MCP Servers")}</h1>
          <p>
            {t(
              "mcp.description",
              "Add an MCP server, test the connection, then enable it. Enabled tools become available to the coding agent automatically when a task needs them.",
            )}
          </p>
        </div>
        <div className={styles.headerActions}>
          <button
            className={styles.iconButton}
            type="button"
            disabled={catalog.loading}
            onClick={() => void catalog.refresh()}
            aria-label={t("mcp.refresh", "Refresh")}
            title={t("mcp.refresh", "Refresh")}
          >
            <RefreshCw size={15} />
          </button>
          <button
            className={styles.primaryButton}
            type="button"
            onClick={() => {
              setFeedback(null);
              setDraft(EMPTY_DRAFT);
            }}
          >
            {t("mcp.form.new", "New server")}
          </button>
        </div>
      </header>

      {notices}
      {authorizationUrl ? (
        <p>
          {t("mcp.browserDidNotOpen", "Browser did not open?")}{" "}
          <a href={authorizationUrl} target="_blank" rel="noreferrer">
            {t("mcp.continueAuthorization", "Continue authorization")}{" "}
            <ExternalLink size={12} />
          </a>
        </p>
      ) : null}

      <section className={styles.rows}>
        <h2>{t("mcp.configured.title", "Configured servers")}</h2>
        {servers.length ? servers.map((server) => (
          <article className={styles.row} key={`${server.source}:${server.id}`}>
            <div>
              <h3>{server.name}</h3>
              <p>
                <span data-status={mcpStatus(server)}>{mcpStatusLabel(server, t)}</span>
                {" · "}{mcpSourceLabel(server.source, t)} · {mcpTransportLabel(server.transport, t)}
              </p>
            </div>
            <div className={styles.headerActions}>
              {server.auth !== "oauth" ? null : server.authState === "authenticated" ? (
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
                <button className={styles.secondaryButton} type="button" disabled={busy !== null || server.authState === "authorizing"} onClick={() => void perform(`login:${server.id}`, async () => {
                  const flow = await catalog.startOAuth(server.id);
                  setAuthorizationUrl(flow.authorizationUrl);
                  setFeedback({
                    tone: "success",
                    message: t(
                      "mcp.feedback.authorizationStarted",
                      "Authorization started for {{name}}. Return here after approving access.",
                      { name: server.name },
                    ),
                  });
                })}>
                  {t("mcp.authenticate", "Authenticate")}
                </button>
              )}
              <IconButton
                label={t("mcp.testConnection", "Test connection")}
                disabled={busy !== null || server.configurationState === "invalid" || server.configurationState === "blocked"}
                onClick={() => void perform(`test:${server.id}`, async () => {
                  const result = await catalog.probe(server.id);
                  setFeedback({
                    tone: result.ok ? "success" : "error",
                    message: result.ok
                      ? t(
                          "mcp.feedback.testPassed",
                          "{{name}} passed its connection test: {{summary}}. The test connection is now closed.",
                          {
                            name: server.name,
                            summary: capabilitySummary(t, result.toolCount, result.resourceCount, result.promptCount),
                          },
                        )
                      : t(
                          "mcp.feedback.testFailed",
                          "{{name}} failed its connection test: {{error}}",
                          { name: server.name, error: result.error },
                        ),
                  });
                })}
              >
                <Play size={15} />
              </IconButton>
              {server.source !== "plugin" ? (
                <>
                  <IconButton label={t("mcp.edit", "Edit")} onClick={() => edit(server)}><Pencil size={15} /></IconButton>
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
            {server.missingEnvKeys.length ? (
              <p className={styles.rowNotice}>
                {t("mcp.templates.setBeforeTesting", "Set before testing: {{names}}", {
                  names: server.missingEnvKeys.join(", "),
                })}
              </p>
            ) : server.configurationState === "invalid" || server.configurationState === "blocked" ? (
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
                <div><dt>{t("mcp.server.endpoint", "Endpoint")}</dt><dd>{server.command ? [server.command, ...server.args].join(" ") : server.url}</dd></div>
                <div><dt>{t("mcp.server.authentication", "Authentication")}</dt><dd>{mcpAuthLabel(server.authState, t)}</dd></div>
                <div><dt>{t("mcp.server.lastCheck", "Last check")}</dt><dd>{mcpRuntimeText(server, t)}</dd></div>
                <div><dt>{t("mcp.server.capabilities", "Capabilities")}</dt><dd>{capabilitySummary(t, server.toolCount, server.resourceCount, server.promptCount)}</dd></div>
                <div><dt>{t("mcp.server.approval", "Approval")}</dt><dd>{mcpApprovalLabel(server.approvalMode, t)}</dd></div>
                {server.policyKey ? <div><dt>{t("mcp.server.pluginPolicy", "Plugin policy")}</dt><dd>{server.policyKey}</dd></div> : null}
              </dl>
            </details>
          </article>
        )) : catalog.loading ? null : (
          <p className={styles.emptyCopy}>
            {t("mcp.empty.title", "No MCP servers configured")}
          </p>
        )}
      </section>

      <section className={styles.rows}>
        <h2>{t("mcp.templates.title", "Reviewed MCP templates")}</h2>
        {presets.map((preset) => (
          <article className={styles.row} key={preset.id}>
            <div>
              <h3>{preset.displayName}</h3>
              <p>
                {t(
                  `mcp.template.${preset.id}`,
                  [preset.description, `Needs ${preset.requires}.`, preset.note]
                    .filter(Boolean)
                    .join(" "),
                )}
              </p>
            </div>
            <a
              className={styles.iconButton}
              href={preset.docsUrl}
              target="_blank"
              rel="noreferrer"
              aria-label={t("mcp.templates.docsFor", "{{name}} docs", { name: preset.displayName })}
              title={t("mcp.templates.docs", "Docs")}
            >
              <ExternalLink size={15} />
            </a>
            {preset.configured ? (
              <span className={styles.badge}>{t("mcp.templates.configured", "configured")}</span>
            ) : (
              <button
                className={styles.secondaryButton}
                type="button"
                disabled={busy !== null}
                onClick={() => void perform(`preset:${preset.id}`, async () => {
                  await catalog.addPreset(preset.id);
                  setFeedback({
                    tone: "success",
                    message: t(
                      "mcp.feedback.presetAdded",
                      "Added {{name}} in disabled state. No package was downloaded and no process was started. Test it before enabling.",
                      { name: preset.displayName },
                    ),
                  });
                })}
              >
                {t("mcp.templates.add", "Add server")}
              </button>
            )}
          </article>
        ))}
        <p className={styles.note}>
          {t(
            "mcp.templates.description",
            "Adding a template saves configuration only. It does not download a package, start a process, or enable tools.",
          )}
        </p>
      </section>
    </section>
  );
}

function IconButton({ label, disabled, onClick, children }: { label: string; disabled?: boolean; onClick(): void; children: ReactNode }) {
  return <button type="button" className={styles.iconButton} aria-label={label} title={label} disabled={disabled} onClick={onClick}>{children}</button>;
}

function Field({ label, wide = false, children }: { label: string; wide?: boolean; children: ReactNode }) {
  return <label className={wide ? styles.wideField : undefined}>{label}{children}</label>;
}

function update<K extends keyof Draft>(setDraft: Dispatch<SetStateAction<Draft | null>>, key: K, value: Draft[K]) {
  setDraft((current) => current && { ...current, [key]: value });
}

function csv(value: string): string[] {
  return value.split(",").map((item) => item.trim()).filter(Boolean);
}

function lines(value: string): string[] {
  return value.split("\n").map((item) => item.trim()).filter(Boolean);
}

function credentialMap(value: string): JsonObject {
  const result: JsonObject = {};
  for (const line of lines(value)) {
    const [name, connection] = line.split("=", 2).map((item) => item.trim());
    if (name && connection) result[name] = { credentialRef: `provider:${connection}` };
  }
  return result;
}

function mapLines(value: Record<string, string>): string {
  return Object.entries(value)
    .map(([name, source]) => `${name}=${source}`)
    .join("\n");
}

function stringMap(value: string): JsonObject {
  const result: JsonObject = {};
  for (const line of lines(value)) {
    const [name, source] = line.split("=", 2).map((item) => item.trim());
    if (name && source) result[name] = source;
  }
  return result;
}

function numberValue(value: string, fallback: number): number {
  const parsed = Number(value);
  return Number.isFinite(parsed) && parsed > 0 ? parsed : fallback;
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

function capabilitySummary(
  t: TFunction,
  toolCount: number,
  resourceCount: number,
  promptCount: number,
): string {
  return t(
    "mcp.capabilitySummary",
    "{{tools}} tools · {{resources}} resources · {{prompts}} prompts",
    { tools: toolCount, resources: resourceCount, prompts: promptCount },
  );
}
