import { ChevronLeft } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";

import type { PluginInfo, PluginPreview, Project } from "../../generated/app-server";
import type { ClientRuntime } from "../../rpc/contracts";
import styles from "../management/ManagementWorkspace.module.css";
import { McpNotices, McpServerRow } from "../mcp/McpServers";
import { useMcpActions } from "../mcp/useMcpActions";
import { useMcpCatalog } from "../mcp/useMcpCatalog";
import { pluginSeverityLabel, unusedPartLabel } from "./pluginPresentation";

/** A plugin being looked at before it is installed. */
export interface Look {
  title: string;
  description: string;
  /** Null while it downloads. */
  preview: PluginPreview | null;
  error: string | null;
}

/** What a plugin would add and run, before it is installed. */
export function PluginPreviewPage({
  look,
  installed,
  busy,
  error,
  onBack,
  onInstall,
  onOpen,
}: {
  look: Look;
  /** The installed plugin of the same name, if there is one. */
  installed: PluginInfo | undefined;
  busy: boolean;
  error: string | null;
  onBack(): void;
  onInstall(preview: PluginPreview): void;
  onOpen(plugin: PluginInfo): void;
}) {
  const { t } = useTranslation();
  const { preview } = look;
  const plugin = preview?.plugin;
  const usable = Boolean(plugin && (plugin.skills.length || plugin.servers.length));
  const elsewhere =
    installed?.origin &&
    plugin?.origin &&
    (installed.origin.url !== plugin.origin.url ||
      installed.origin.path !== plugin.origin.path);
  return (
    <DetailPage
      title={plugin?.displayName ?? look.title}
      description={plugin?.description || look.description}
      onBack={onBack}
      actions={
        !preview || !usable ? null : preview.change === "same" && installed ? (
          <button
            type="button"
            className={styles.secondaryButton}
            onClick={() => onOpen(installed)}
          >
            {t("plugins.preview.open", "Installed. Open it")}
          </button>
        ) : (
          <button
            type="button"
            className={styles.primaryButton}
            disabled={busy}
            onClick={() => onInstall(preview)}
          >
            {busy
              ? t("plugins.preview.installing", "Installing…")
              : elsewhere
                ? t("plugins.preview.replace", "Replace")
                : preview.change === "update"
                  ? t("plugins.preview.update", "Update")
                  : t("plugins.preview.install", "Install")}
          </button>
        )
      }
    >
      {(look.error ?? error) ? (
        <p className={styles.errorBanner} role="alert">
          {look.error ?? error}
        </p>
      ) : null}
      {preview && plugin ? (
        <>
          {usable ? null : (
            <p className={styles.errorBanner}>
              {t(
                "plugins.preview.nothingUsable",
                "DeepCode cannot use anything in this plugin. It uses Skills, commands and MCP servers.",
              )}
            </p>
          )}
          {elsewhere ? (
            <p className={styles.errorBanner}>
              {t(
                "plugins.preview.replaces",
                "This replaces the installed plugin of the same name, which came from {{url}}.",
                { url: installed.origin?.url, interpolation: { escapeValue: false } },
              )}
            </p>
          ) : null}
          <PluginContents
            plugin={plugin}
            before={preview.change === "update" ? installed : undefined}
          />
        </>
      ) : look.error ? null : (
        <p className={styles.emptyCopy} role="status">
          {t("plugins.preview.loading", "Downloading it to show what is inside…")}
        </p>
      )}
    </DetailPage>
  );
}

/** An installed plugin, with its MCP servers as they are now. */
export function InstalledPluginPage({
  runtime,
  project,
  plugin,
  justInstalled,
  notices,
  actions,
  onBack,
  onTry,
}: {
  runtime: ClientRuntime;
  project: Project | null;
  plugin: PluginInfo;
  /** Its servers are then tried at once. */
  justInstalled: boolean;
  notices: ReactNode;
  actions: ReactNode;
  onBack(): void;
  onTry(prompt: string): void;
}) {
  const { t } = useTranslation();
  const mcp = useMcpCatalog(runtime, project);
  const mcpActions = useMcpActions(mcp);
  const servers =
    mcp.inventory?.servers.filter((server) => server.pluginId === plugin.id) ?? [];
  const tried = useRef(false);
  useEffect(() => {
    if (!justInstalled || tried.current || !servers.length) return;
    tried.current = true;
    void mcpActions.perform("test", async () => {
      await Promise.all(servers.map((server) => mcpActions.connect(server)));
    });
  });
  return (
    <DetailPage
      title={plugin.displayName}
      description={
        plugin.description ||
        plugin.error ||
        t("plugins.detail.unresolved", "Manifest could not be resolved.")
      }
      onBack={onBack}
      actions={actions}
    >
      {notices}
      {/* Turned off, it has none: what the last test said is old. */}
      {servers.length ? <McpNotices actions={mcpActions} /> : null}
      {plugin.enabled && plugin.prompts.length ? (
        <div className={styles.prompts}>
          <span>{t("plugins.try", "Try it")}</span>
          {plugin.prompts.slice(0, 3).map((prompt) => (
            <button type="button" key={prompt} onClick={() => onTry(prompt)}>
              {prompt}
            </button>
          ))}
        </div>
      ) : null}
      <PluginContents
        plugin={plugin}
        onTry={plugin.enabled ? onTry : undefined}
        servers={
          servers.length
            ? servers.map((server) => (
                <McpServerRow
                  key={server.id}
                  server={server}
                  catalog={mcp}
                  actions={mcpActions}
                  project={project}
                />
              ))
            : undefined
        }
      />
    </DetailPage>
  );
}

function DetailPage({
  title,
  description,
  actions,
  onBack,
  children,
}: {
  title: string;
  description: string;
  actions: ReactNode;
  onBack(): void;
  children: ReactNode;
}) {
  const { t } = useTranslation();
  return (
    <section className={styles.page} aria-labelledby="plugins-title">
      <button type="button" className={styles.back} onClick={onBack}>
        <ChevronLeft size={15} aria-hidden="true" />
        {t("plugins.title", "Plugins")}
      </button>
      <header className={styles.pageHeader}>
        <div className={styles.identity}>
          <Monogram name={title} />
          <div>
            <h1 id="plugins-title">{title}</h1>
            <p>{description}</p>
          </div>
        </div>
        <div className={styles.headerActions}>{actions}</div>
      </header>
      {children}
    </section>
  );
}

/** Stands for a plugin where its picture would be. */
export function Monogram({ name }: { name: string }) {
  return (
    <span className={styles.monogram} aria-hidden="true">
      {(name.match(/[\p{L}\p{N}]/u)?.[0] ?? "·").toUpperCase()}
    </span>
  );
}

const FIRST_SKILLS = 8;

/** A plugin's command: only its name has a colon. */
const isCommand = ({ name }: { name: string }) => name.includes(":");

/** What a plugin adds, what that starts, and what DeepCode does not use. */
function PluginContents({
  plugin,
  before,
  servers,
  onTry,
}: {
  plugin: PluginInfo;
  /** The version an update replaces: what differs from it is marked. */
  before?: PluginInfo;
  /** Its servers as they run now, in place of what they would run. */
  servers?: ReactNode;
  onTry?(prompt: string): void;
}) {
  const { t } = useTranslation();
  const [allSkills, setAllSkills] = useState(false);
  const skills = allSkills ? plugin.skills : plugin.skills.slice(0, FIRST_SKILLS);
  const unused = plugin.components.filter((part) => part.status === "unsupported");
  const changed = <span className={styles.badge}>{t("plugins.preview.changed", "New")}</span>;
  return (
    <>
      {plugin.servers.length ? (
        <section className={styles.rows}>
          <h2>{t("plugins.component.mcp", "MCP servers")}</h2>
          {servers ??
            plugin.servers.map((server) => (
              <article className={styles.row} key={server.id}>
                <div>
                  <h3>{server.name}</h3>
                  <p>
                    {server.transport === "stdio"
                      ? t("plugins.server.runs", "Runs this command on your computer")
                      : t("plugins.server.connects", "Connects to this address")}
                    {server.neededKeys.length
                      ? ` · ${t("plugins.server.needs", "Needs {{names}}", {
                          names: server.neededKeys.join(", "),
                        })}`
                      : ""}
                  </p>
                </div>
                {before && !before.servers.some(
                  (old) => old.name === server.name && old.target === server.target,
                )
                  ? changed
                  : null}
                <code className={styles.target}>{server.target}</code>
              </article>
            ))}
        </section>
      ) : null}

      {plugin.skills.length ? (
        <section className={styles.rows}>
          <h2>
            {plugin.skills.every(isCommand)
              ? t("plugins.component.commands", "Commands")
              : plugin.skills.some(isCommand)
                ? t("plugins.skillsAndCommands", "Skills and commands")
                : t("plugins.component.skills", "Skills")}{" "}
            {plugin.skills.length}
          </h2>
          {skills.map((skill) => (
            <article className={styles.row} key={skill.name}>
              <div>
                <h3>{isCommand(skill) ? `/${skill.name}` : skill.name}</h3>
                <p title={skill.description}>{skill.description}</p>
              </div>
              {before && !before.skills.some((old) => old.name === skill.name)
                ? changed
                : null}
              {onTry ? (
                <button
                  type="button"
                  className={styles.secondaryButton}
                  aria-label={t("plugins.skill.useFor", "Use {{name}} in a chat", {
                    name: skill.name,
                  })}
                  onClick={() => onTry(`${isCommand(skill) ? "/" : "$"}${skill.name} `)}
                >
                  {t("plugins.skill.use", "Use")}
                </button>
              ) : null}
            </article>
          ))}
          {plugin.skills.length > skills.length ? (
            <button
              type="button"
              className={styles.more}
              onClick={() => setAllSkills(true)}
            >
              {t("plugins.showAll", "Show all {{total}}", { total: plugin.skills.length })}
            </button>
          ) : null}
        </section>
      ) : null}

      {unused.length ? (
        <section className={styles.rows}>
          <h2>{t("plugins.unused.title", "Not used by DeepCode")}</h2>
          <article className={styles.row}>
            <div>
              <h3>{unused.map((part) => unusedPartLabel(part, t)).join(", ")}</h3>
              <p>
                {t(
                  "plugins.unused.note",
                  "The plugin has these too. DeepCode leaves them alone and never runs them.",
                )}
              </p>
            </div>
          </article>
        </section>
      ) : null}

      <Diagnostics
        summary={t("plugins.detail.packageDiagnostics", "Package diagnostics")}
        entries={plugin.diagnostics}
      />

      <dl className={styles.metadata}>
        {plugin.version ? (
          <div>
            <dt>{t("plugins.detail.version", "Version")}</dt>
            <dd>{plugin.version}</dd>
          </div>
        ) : null}
        <div>
          <dt>{t("plugins.detail.source", "Source")}</dt>
          <dd>
            {plugin.origin ? (
              <>
                <a href={plugin.origin.url} target="_blank" rel="noreferrer">
                  {plugin.origin.url}
                </a>{" "}
                {plugin.origin.path} @ {plugin.origin.commit.slice(0, 10)}
              </>
            ) : (
              plugin.path
            )}
          </dd>
        </div>
        {plugin.homepage && plugin.homepage !== plugin.origin?.url ? (
          <div>
            <dt>{t("plugins.detail.homepage", "Website")}</dt>
            <dd>
              <a href={plugin.homepage} target="_blank" rel="noreferrer">
                {plugin.homepage}
              </a>
            </dd>
          </div>
        ) : null}
      </dl>
    </>
  );
}

export function Diagnostics({
  summary,
  entries,
}: {
  summary: string;
  entries: PluginInfo["diagnostics"];
}) {
  const { t } = useTranslation();
  if (!entries.length) return null;
  return (
    <details className={styles.warningBlock}>
      <summary>{summary}</summary>
      {entries.map((diagnostic, index) => (
        <p key={`${diagnostic.code}-${index}`}>
          {pluginSeverityLabel(diagnostic.severity, t)}: {diagnostic.message}
        </p>
      ))}
    </details>
  );
}
