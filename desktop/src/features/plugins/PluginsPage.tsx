import { ChevronLeft, RefreshCw } from "lucide-react";
import { useTranslation } from "react-i18next";

import { Switch } from "../../components/Switch";
import type { PluginInfo } from "../../generated/app-server";
import { confirmAction } from "../../platform/confirmAction";
import type { ClientRuntime } from "../../rpc/contracts";
import styles from "../management/ManagementWorkspace.module.css";
import {
  pluginComponentLabel,
  pluginSeverityLabel,
  pluginStatusLabel,
} from "./pluginPresentation";
import { usePluginCatalog } from "./usePluginCatalog";

export function PluginsPage({ runtime }: { runtime: ClientRuntime }) {
  const { t } = useTranslation();
  const catalog = usePluginCatalog(runtime);

  const addPlugin = async () => {
    const path = await runtime.pickDirectory();
    if (path) await catalog.add(path);
  };

  const removePlugin = async (plugin: PluginInfo) => {
    if (
      await confirmAction(
        t(
          "plugins.unregisterConfirm",
          "Unregister “{{name}}”? Its source files will not be deleted.",
          { name: plugin.name },
        ),
        {
          destructive: true,
          confirmLabel: t("plugins.unregister", "Unregister"),
        },
      )
    ) {
      await catalog.remove(plugin.id);
    }
  };

  const enableSwitch = (plugin: PluginInfo) => (
    <Switch
      checked={plugin.enabled}
      label={t("plugins.use", "Use {{name}}", { name: plugin.name })}
      disabled={catalog.loading || plugin.status === "invalid"}
      onChange={(enabled) => void catalog.setEnabled(plugin.id, enabled)}
    />
  );
  const error = catalog.error ? (
    <p className={styles.errorBanner}>{catalog.error}</p>
  ) : null;

  const selected = catalog.selected;
  if (selected) {
    return (
      <section className={styles.page} aria-labelledby="plugins-title">
        <button
          type="button"
          className={styles.back}
          onClick={() => catalog.select(null)}
        >
          <ChevronLeft size={15} aria-hidden="true" />
          {t("plugins.title", "Plugins")}
        </button>
        <header className={styles.pageHeader}>
          <div>
            <h1 id="plugins-title">{selected.name}</h1>
            <p>
              {selected.description ||
                t("plugins.detail.unresolved", "Manifest could not be resolved.")}
            </p>
          </div>
          <div className={styles.headerActions}>
            {enableSwitch(selected)}
            <button
              type="button"
              className={styles.dangerButton}
              disabled={catalog.loading}
              onClick={() => void removePlugin(selected)}
            >
              {t("plugins.unregister", "Unregister")}
            </button>
          </div>
        </header>
        {error}
        {selected.error ? (
          <p className={styles.errorBanner}>{selected.error}</p>
        ) : null}
        <Diagnostics
          summary={t("plugins.detail.packageDiagnostics", "Package diagnostics")}
          entries={selected.diagnostics}
        />
        <dl className={styles.metadata}>
          <div>
            <dt>{t("plugins.detail.components", "Components")}</dt>
            <dd>
              {selected.components
                .map(
                  (component) =>
                    `${pluginComponentLabel(component, t)}${
                      component.itemCount === null ? "" : ` (${component.itemCount})`
                    }`,
                )
                .join(", ") ||
                t("plugins.detail.noComponents", "No components discovered")}
            </dd>
          </div>
          <div>
            <dt>{t("plugins.detail.version", "Version")}</dt>
            <dd>
              {selected.version ??
                t("plugins.detail.versionUnavailable", "Unavailable")}
            </dd>
          </div>
          <div>
            <dt>{t("plugins.detail.source", "Source")}</dt>
            <dd title={selected.schema ?? undefined}>{selected.path}</dd>
          </div>
        </dl>
      </section>
    );
  }

  return (
    <section className={styles.page} aria-labelledby="plugins-title">
      <header className={styles.pageHeader}>
        <div>
          <h1 id="plugins-title">{t("plugins.title", "Plugins")}</h1>
          <p>
            {t(
              "plugins.description",
              "Register trusted local Plugin folders. Their Skills join the shared catalog and their MCP servers join the shared tool runtime.",
            )}
          </p>
        </div>
        <div className={styles.headerActions}>
          <button
            className={styles.iconButton}
            type="button"
            disabled={catalog.loading}
            onClick={() => void catalog.refresh()}
            aria-label={t("plugins.reload", "Reload")}
            title={t("plugins.reload", "Reload")}
          >
            <RefreshCw size={15} />
          </button>
          <button
            className={styles.primaryButton}
            type="button"
            disabled={catalog.loading}
            onClick={() => void addPlugin()}
          >
            {t("plugins.add", "Add local Plugin")}
          </button>
        </div>
      </header>

      {error}
      <Diagnostics
        summary={t("plugins.diagnosticsSummary", "{{total}} Plugin diagnostic(s)", {
          total: catalog.diagnostics.length,
        })}
        entries={catalog.diagnostics}
      />

      {catalog.plugins.length ? (
        <div className={styles.rows}>
          {catalog.plugins.map((plugin) => (
            <article
              className={styles.row}
              key={plugin.id}
              data-status={plugin.status}
            >
              <div>
                <h3>
                  <button type="button" onClick={() => catalog.select(plugin.id)}>
                    {plugin.name}
                  </button>
                </h3>
                <p>{plugin.description || plugin.error}</p>
              </div>
              {plugin.status === "invalid" ? (
                <span className={styles.badge} data-status={plugin.status}>
                  {pluginStatusLabel(plugin.status, t)}
                </span>
              ) : (
                enableSwitch(plugin)
              )}
            </article>
          ))}
        </div>
      ) : catalog.loading ? null : (
        <div className={styles.emptyState}>
          <p>
            {t(
              "plugins.empty",
              "No Plugins registered. Add a trusted folder containing plugin.json and an optional fixed skills directory.",
            )}
          </p>
        </div>
      )}
    </section>
  );
}

function Diagnostics({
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
