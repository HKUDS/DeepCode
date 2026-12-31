import { ChevronLeft, ExternalLink, RefreshCw } from "lucide-react";
import {
  useEffect,
  useRef,
  useState,
  type Dispatch,
  type ReactNode,
  type SetStateAction,
} from "react";
import { useTranslation } from "react-i18next";
import type { TFunction } from "i18next";

import type {
  ConfigScope,
  JsonObject,
  McpServerInfo,
  Project,
} from "../../generated/app-server";
import { configScopeLabel } from "../../app/configScope";
import { changedFields, confirmDiscard, useUnsavedEdits } from "../../app/useUnsavedEdits";
import type { ClientRuntime } from "../../rpc/contracts";
import styles from "../management/ManagementWorkspace.module.css";
import { mcpApprovalLabel, mcpTransportLabel } from "./mcpPresentation";
import { McpNotices, McpServerRow } from "./McpServers";
import { useMcpActions } from "./useMcpActions";
import { useMcpCatalog } from "./useMcpCatalog";

// What the service sends in place of a secret value; it is never saved.
const HIDDEN = "••••••";

type Transport = "stdio" | "sse" | "streamableHttp";

interface Draft {
  /** False for a server opened with Edit: its name and scope then stay. */
  isNew: boolean;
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

const EMPTY_DRAFT: Draft = {
  isNew: true,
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
  onDirtyChange,
}: {
  runtime: ClientRuntime;
  project: Project | null;
  onDirtyChange(dirty: boolean): void;
}) {
  const { t } = useTranslation();
  const catalog = useMcpCatalog(runtime, project);
  const [draft, setDraft] = useState<Draft | null>(null);
  // The form as it was opened: what differs from it is not saved.
  const [opened, setOpened] = useState<Draft | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const dirty =
    draft !== null && JSON.stringify(draft) !== JSON.stringify(opened);
  useUnsavedEdits(dirty, onDirtyChange);
  const actions = useMcpActions(catalog);
  const { busy, feedback, setFeedback, perform } = actions;
  // What was done may be far from where its answer is: go there.
  const answerRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (feedback?.tone === "error")
      answerRef.current?.scrollIntoView({ block: "nearest" });
  }, [feedback]);
  const [arrived, setArrived] = useState<McpServerInfo | null>(null);
  const servers = catalog.inventory?.servers ?? [];
  const presets = catalog.presets?.presets ?? [];
  const canUseProjectScope = project?.trustState === "trusted";

  const openForm = (form: Draft) => {
    setFeedback(null);
    setProblem(null);
    setArrived(null);
    setOpened(form);
    setDraft(form);
  };

  const save = async () => {
    const name = draft?.name.trim();
    if (!draft || !name) return;
    const wrong = draftProblem(draft, servers, t);
    setProblem(wrong);
    setFeedback(null);
    if (wrong) return;
    const editing = draft.isNew
      ? undefined
      : servers.find(
          (server) => server.name === name && server.source === draft.scope,
        );
    const whole = savedServer(draft);
    const server: JsonObject =
      // One that cannot be read shows defaults here: it is written anew.
      editing && opened && editing.startupTimeoutSeconds
        ? (changedFields(savedServer(opened), whole) as JsonObject)
        : { ...whole, enabled: editing?.enabled ?? false };
    await perform(`save:${name}`, async () => {
      const after = Object.keys(server).length
        ? await catalog.upsert(name, draft.scope, server)
        : { servers };
      setDraft(null);
      const saved = after.servers.find(
        (item) => item.name === name && item.source === draft.scope,
      );
      if (!saved) return;
      setArrived(saved);
      // An old server stays off if it was off.
      await actions.connect(saved, draft.isNew);
    });
  };

  const edit = (server: McpServerInfo) => {
    openForm({
      ...EMPTY_DRAFT,
      isNew: false,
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
      // An entry that cannot be read is listed with zeros.
      startupTimeout: String(server.startupTimeoutSeconds || EMPTY_DRAFT.startupTimeout),
      toolTimeout: String(server.toolTimeoutSeconds || EMPTY_DRAFT.toolTimeout),
      required: server.required,
    });
  };

  const notices = (
    <div ref={answerRef}>
      {catalog.error ? <p className={styles.errorBanner}>{catalog.error}</p> : null}
      <McpNotices actions={actions} />
    </div>
  );

  if (draft) {
    const close = () => {
      setDraft(null);
      setFeedback(null);
    };
    const leave = async () => {
      if (!dirty || (await confirmDiscard(t))) close();
    };
    return (
      <section className={styles.page} aria-labelledby="mcp-title">
        <button type="button" className={styles.back} onClick={() => void leave()}>
          <ChevronLeft size={15} aria-hidden="true" />
          {t("mcp.title", "MCP Servers")}
        </button>
        <header className={styles.pageHeader}>
          <div>
            <h1 id="mcp-title">
              {draft.isNew ? t("mcp.form.title", "Connect an MCP server") : draft.name}
            </h1>
            <p>
              {t(
                "mcp.form.note",
                "Saving connects once to test the server. A new one is turned on if that works.",
              )}
            </p>
            {draft.isNew ? null : (
              <p id="mcp-form-fixed">
                {t(
                  "mcp.form.fixed",
                  "Its name and scope cannot be changed here, because saved keys and sign-ins belong to them. To use others, add a new server and remove this one.",
                )}
              </p>
            )}
          </div>
        </header>
        <div className={styles.formGrid}>
          <Field label={t("mcp.form.name", "Name")}><input autoFocus={draft.isNew} disabled={!draft.isNew} aria-describedby={draft.isNew ? undefined : "mcp-form-fixed"} value={draft.name} onChange={(event) => update(setDraft, "name", event.target.value)} /></Field>
          <Field label={t("mcp.form.transport", "Transport")}><select value={draft.transport} onChange={(event) => update(setDraft, "transport", event.target.value as Transport)}><option value="stdio">{mcpTransportLabel("stdio", t)}</option><option value="streamableHttp">{mcpTransportLabel("streamableHttp", t)}</option><option value="sse">{mcpTransportLabel("sse", t)}</option></select></Field>
          {draft.transport === "stdio" ? (
            <>
              <Field label={t("mcp.form.command", "Command")} wide><input value={draft.command} onChange={(event) => update(setDraft, "command", event.target.value)} placeholder={t("mcp.form.commandPlaceholder", "Executable or absolute path")} /></Field>
              <Field label={t("mcp.form.arguments", "Arguments")} wide><textarea rows={3} value={draft.args} onChange={(event) => update(setDraft, "args", event.target.value)} placeholder={t("mcp.form.argumentsPlaceholder", "One argument per line")} />{draft.args.includes(HIDDEN) ? <small>{t("mcp.form.hiddenKept", "A value shown as {{hidden}} is saved already and stays as it is. Type over it to change it.", { hidden: HIDDEN })}</small> : null}</Field>
            </>
          ) : (
            <>
              <Field label="URL" wide><input value={draft.url} onChange={(event) => update(setDraft, "url", event.target.value)} placeholder="https://example.com/mcp" /></Field>
              <Field label={t("mcp.form.authentication", "Authentication")}><select value={draft.auth} onChange={(event) => update(setDraft, "auth", event.target.value as Draft["auth"])}><option value="none">{t("mcp.form.authNone", "None / configured headers")}</option><option value="oauth">OAuth</option></select></Field>
            </>
          )}
          <Field label={t("mcp.form.scope", "Scope")}><select disabled={!draft.isNew} aria-describedby={draft.isNew ? undefined : "mcp-form-fixed"} value={draft.scope} onChange={(event) => update(setDraft, "scope", event.target.value as ConfigScope)}><option value="user">{configScopeLabel("user", t)}</option><option value="project" disabled={!canUseProjectScope}>{configScopeLabel("project", t)}</option></select></Field>
        </div>
        <details className={styles.advancedSettings} open={!draft.isNew}>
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
        {problem ? <p className={styles.errorBanner} role="alert">{problem}</p> : null}
        {notices}
        <div className={styles.formActions}>
          <button type="button" onClick={close}>{t("mcp.form.cancel", "Cancel")}</button>
          <button className={styles.primaryButton} type="button" disabled={busy !== null || !draft.name.trim()} onClick={() => void save()}>{draft.isNew ? t("mcp.form.add", "Add custom server") : t("mcp.form.saveChanges", "Save changes")}</button>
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
              "Connect outside tools. DeepCode tests a server when you add it, and uses the ones that are on when a task needs them.",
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
            onClick={() => openForm(EMPTY_DRAFT)}
          >
            {t("mcp.form.new", "New server")}
          </button>
        </div>
      </header>

      {notices}
      <section className={styles.rows}>
        <h2>{t("mcp.configured.title", "Configured servers")}</h2>
        {servers.length ? servers.map((server) => (
          <McpServerRow
            key={`${server.source}:${server.id}`}
            ref={
              server.id === arrived?.id && server.source === arrived.source
                ? bringIntoView
                : undefined
            }
            server={server}
            catalog={catalog}
            actions={actions}
            project={project}
            onEdit={edit}
          />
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
                  const after = await catalog.addPreset(preset.id);
                  const added = after.servers.find(
                    (server) => server.name === preset.id && server.source === "user",
                  );
                  if (!added) return;
                  setArrived(added);
                  await actions.connect(added, true);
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
            "Adding one connects to it at once and turns it on if that works. A local command downloads its package and runs on this computer. If a key or a sign-in is needed, its row asks for it.",
          )}
        </p>
      </section>
    </section>
  );
}

/** For the row of a server just saved or added: runs once it is in the list. */
function bringIntoView(row: HTMLElement | null) {
  row?.scrollIntoView({ block: "center" });
}

function Field({ label, wide = false, children }: { label: string; wide?: boolean; children: ReactNode }) {
  return <label className={wide ? styles.wideField : undefined}>{label}{children}</label>;
}

/** A form as the service saves it. */
function savedServer(form: Draft): JsonObject {
  // Maps are sent whole, and the service replaces them: a line removed
  // here is removed from the saved server.
  return {
    type: form.transport,
    required: form.required,
    startupTimeoutSeconds: Number(form.startupTimeout),
    toolTimeoutSeconds: Number(form.toolTimeout),
    approvalMode: form.approvalMode,
    disabledTools: csv(form.disabledTools),
    // The form shows these when editing, so a blank one clears the saved
    // value: the service merges the patch, and a missing key keeps it.
    enabledTools: form.enabledTools.trim() ? csv(form.enabledTools) : null,
    ...(form.transport === "stdio"
      ? {
          command: form.command.trim(),
          args: lines(form.args),
          cwd: form.cwd.trim() || null,
          envVars: csv(form.envVars),
          requiredEnvVars: csv(form.requiredEnvVars),
          credentialEnv: Object.fromEntries(
            pairs(form.credentialEnv).map(([variable, connection]) => [
              variable,
              { credentialRef: `provider:${connection}` },
            ]),
          ),
        }
      : {
          url: form.url.trim(),
          auth: form.auth === "oauth" ? "oauth" : null,
          envHttpHeaders: Object.fromEntries(pairs(form.headerEnv)),
          envUrlParams: Object.fromEntries(pairs(form.urlParamEnv)),
        }),
  };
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

function mapLines(value: Record<string, string>): string {
  return Object.entries(value)
    .map(([name, source]) => `${name}=${source}`)
    .join("\n");
}

const PAIR = /^([^=]+?)\s*=\s*(.+)$/;

/** The NAME=value lines of a field. */
function pairs(value: string): Array<[string, string]> {
  return lines(value).flatMap((line): Array<[string, string]> => {
    const match = PAIR.exec(line);
    return match ? [[match[1], match[2]]] : [];
  });
}

/** The first thing that keeps a form from being saved, in words. */
function draftProblem(
  draft: Draft,
  servers: McpServerInfo[],
  t: TFunction,
): string | null {
  const name = draft.name.trim();
  if (
    draft.isNew &&
    servers.some(
      (server) =>
        server.name === name &&
        // A project's server hides the user's one of the same name.
        (server.source === draft.scope || server.source === "project"),
    )
  ) {
    return t(
      "mcp.form.nameTaken",
      "This name is already used. Choose another one, or edit that server.",
    );
  }
  const stdio = draft.transport === "stdio";
  if (stdio && !draft.command.trim()) {
    return t("mcp.form.needsCommand", "Enter the command that starts the server.");
  }
  if (!stdio && !draft.url.trim()) {
    return t("mcp.form.needsUrl", "Enter the server's URL.");
  }
  const maps: Array<[string, string]> = stdio
    ? [[t("mcp.form.credentialBindings", "Credential bindings"), draft.credentialEnv]]
    : [
        [t("mcp.form.headerEnv", "Headers from environment"), draft.headerEnv],
        [t("mcp.form.urlParamEnv", "URL parameters from environment"), draft.urlParamEnv],
      ];
  for (const [field, value] of maps) {
    const line = lines(value).find((item) => !PAIR.test(item));
    if (line) {
      return t(
        "mcp.form.needsPair",
        "{{field}}: write each line as NAME=value. This one is not: {{line}}",
        { field, line },
      );
    }
  }
  // The same limits as the service (core/mcp/models.py).
  const times: Array<[string, string, number]> = [
    [t("mcp.form.startupTimeout", "Startup timeout (seconds)"), draft.startupTimeout, 300],
    [t("mcp.form.toolTimeout", "Tool timeout (seconds)"), draft.toolTimeout, 86_400],
  ];
  for (const [field, value, max] of times) {
    const seconds = Number(value);
    if (!(seconds >= 1 && seconds <= max)) {
      return t(
        "mcp.form.needsSeconds",
        "{{field}}: enter a number from 1 to {{max}}.",
        { field, max },
      );
    }
  }
  return null;
}
