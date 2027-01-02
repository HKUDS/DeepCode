import { Check, Plus, RefreshCw, Search } from "lucide-react";
import { useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { serviceText } from "../../app/serviceText";
import { Switch } from "../../components/Switch";
import type {
  PluginInfo,
  PluginMarketEntry,
  PluginPreview,
  PluginPreviewParams,
  Project,
} from "../../generated/app-server";
import { confirmAction } from "../../platform/confirmAction";
import type { ClientRuntime } from "../../rpc/contracts";
import styles from "../management/ManagementWorkspace.module.css";
import {
  Diagnostics,
  InstalledPluginPage,
  Monogram,
  PluginPreviewPage,
  type Look,
} from "./PluginDetails";
import { pluginCategoryLabel, pluginStatusLabel } from "./pluginPresentation";
import { usePluginCatalog, usePluginMarket } from "./usePluginCatalog";

// Shown first while nothing is searched: well known, and usable here.
const FIRST = [
  "claude:superpowers",
  "claude:frontend-design",
  "claude:context7",
  "claude:playwright",
  "codex:figma",
  "codex:linear",
  "claude:notion",
  "claude:huggingface-skills",
];
const PAGE = 24;

// owner/repo, a web address, or another Git address (the service says why it
// takes only https). Words to search for have no slash.
const ADDRESS = /^(https?:\/\/\S+|\S+@\S+:\S+|[\w.-]+\/[\w./#-]+)$/;

export function PluginsPage({
  runtime,
  project,
  onTry,
}: {
  runtime: ClientRuntime;
  project: Project | null;
  /** Puts words into the message box of a new chat. */
  onTry(prompt: string): void;
}) {
  const { t } = useTranslation();
  const catalog = usePluginCatalog(runtime);
  const market = usePluginMarket(
    runtime,
    catalog.revision ? catalog.plugins.map((plugin) => plugin.id).join() : null,
  );
  const [query, setQuery] = useState("");
  const [source, setSource] = useState("");
  const [category, setCategory] = useState("");
  const [shown, setShown] = useState(PAGE);
  const [look, setLook] = useState<Look | null>(null);
  const [justInstalled, setJustInstalled] = useState<string | null>(null);
  const [checking, setChecking] = useState(false);
  const [checked, setChecked] = useState<{ error?: string } | null>(null);
  const looking = useRef(0);

  const address = ADDRESS.test(query.trim()) ? query.trim() : null;
  const words = address ? [] : query.toLowerCase().split(/\s+/).filter(Boolean);
  const matches = (...texts: string[]) => {
    const text = texts.join(" ").toLowerCase();
    return words.every((word) => text.includes(word));
  };

  const openList = () => {
    looking.current += 1;
    setLook(null);
    setChecked(null);
    setChecking(false);
    catalog.select(null);
  };

  /** Download a plugin and show it; an address may turn out to be a catalog. */
  const lookAt = async (
    params: PluginPreviewParams,
    title: string,
    description = "",
  ) => {
    const current = ++looking.current;
    catalog.select(null);
    setLook({ title, description, preview: null, error: null });
    try {
      const { preview, catalogId } = await runtime.request("plugins/preview", params);
      if (looking.current !== current) return;
      if (preview) {
        setLook({ title, description, preview, error: null });
      } else if (catalogId) {
        setLook(null);
        setQuery("");
        setCategory("");
        setSource(catalogId);
        await market.load();
      }
    } catch (cause) {
      if (looking.current !== current) return;
      setLook({ title, description, preview: null, error: errorText(cause) });
    }
  };

  const checkForUpdate = async (plugin: PluginInfo) => {
    const current = ++looking.current;
    setChecking(true);
    setChecked(null);
    try {
      const { preview } = await runtime.request("plugins/preview", {
        pluginId: plugin.id,
      });
      if (looking.current !== current) return;
      if (preview) {
        setLook({
          title: plugin.displayName,
          description: plugin.description,
          preview,
          error: null,
        });
      } else {
        setChecked({});
      }
    } catch (cause) {
      if (looking.current === current) setChecked({ error: errorText(cause) });
    } finally {
      if (looking.current === current) setChecking(false);
    }
  };

  const install = async (preview: PluginPreview) => {
    const after = await catalog.install(preview.id);
    const installed = after?.plugins.find(
      (plugin) => plugin.name === preview.plugin.name,
    );
    if (!installed) return;
    setLook(null);
    setJustInstalled(installed.id);
    catalog.select(installed.id);
  };

  const addFolder = async () => {
    const path = await runtime.pickDirectory();
    if (path) await catalog.add(path);
  };

  const removePlugin = async (plugin: PluginInfo) => {
    if (
      await confirmAction(
        plugin.origin
          ? t(
              "plugins.removeConfirm",
              "Remove “{{name}}”? Its Skills, MCP servers and the keys saved for them go too.",
              { name: plugin.displayName },
            )
          : t(
              "plugins.unregisterConfirm",
              "Unregister “{{name}}”? Its source files will not be deleted.",
              { name: plugin.displayName },
            ),
        {
          destructive: true,
          confirmLabel: t("plugins.unregister", "Remove"),
        },
      )
    ) {
      await catalog.remove(plugin.id);
    }
  };

  const enableSwitch = (plugin: PluginInfo) => (
    <Switch
      checked={plugin.enabled}
      label={t("plugins.use", "Use {{name}}", { name: plugin.displayName })}
      disabled={catalog.loading || plugin.status === "invalid"}
      onChange={(enabled) => void catalog.setEnabled(plugin.id, enabled)}
    />
  );
  const error = catalog.error ? (
    <p className={styles.errorBanner} role="alert">
      {catalog.error}
    </p>
  ) : null;

  if (look) {
    return (
      <PluginPreviewPage
        look={look}
        installed={catalog.plugins.find(
          (plugin) => plugin.name === look.preview?.plugin.name,
        )}
        busy={catalog.loading}
        error={catalog.error}
        onBack={openList}
        onInstall={(preview) => void install(preview)}
        onOpen={(plugin) => {
          setLook(null);
          catalog.select(plugin.id);
        }}
      />
    );
  }

  const selected = catalog.selected;
  if (selected) {
    return (
      <InstalledPluginPage
        // A new version is a new page: its servers are tried again.
        key={`${selected.id}:${selected.manifestRevision}`}
        runtime={runtime}
        project={project}
        plugin={selected}
        justInstalled={justInstalled === selected.id}
        onBack={openList}
        onTry={onTry}
        notices={
          <>
            {error}
            {checked ? (
              <p
                className={checked.error ? styles.errorBanner : styles.successBanner}
                role="status"
              >
                {checked.error ?? t("plugins.upToDate", "This is the newest version.")}
              </p>
            ) : null}
          </>
        }
        actions={
          <>
            {enableSwitch(selected)}
            {selected.origin ? (
              <button
                type="button"
                className={styles.secondaryButton}
                disabled={checking || catalog.loading}
                onClick={() => void checkForUpdate(selected)}
              >
                {checking
                  ? t("plugins.checking", "Checking…")
                  : t("plugins.checkUpdate", "Check for updates")}
              </button>
            ) : null}
            <button
              type="button"
              className={styles.dangerButton}
              disabled={catalog.loading}
              onClick={() => void removePlugin(selected)}
            >
              {t("plugins.unregister", "Remove")}
            </button>
          </>
        }
      />
    );
  }

  const installed = catalog.plugins.filter((plugin) =>
    matches(plugin.name, plugin.displayName, plugin.description),
  );
  const offered = market.entries.filter(
    (entry) =>
      (!source || entry.catalogId === source) &&
      (!category || categoryOf(entry) === category) &&
      matches(entry.name, entry.displayName, entry.description, entry.category ?? ""),
  );
  if (!words.length) {
    offered.sort((left, right) => rank(left) - rank(right));
  }
  const categories = new Map<string, number>();
  for (const entry of market.entries) {
    const kind = categoryOf(entry);
    if (kind && (!source || entry.catalogId === source)) {
      categories.set(kind, (categories.get(kind) ?? 0) + 1);
    }
  }
  const chosen = market.catalogs.find((item) => item.id === source);
  const catalogName = (id: string) =>
    market.catalogs.find((item) => item.id === id)?.name ?? id;

  return (
    <section className={styles.page} aria-labelledby="plugins-title">
      <header className={styles.pageHeader}>
        <div>
          <h1 id="plugins-title">{t("plugins.title", "Plugins")}</h1>
          <p>
            {t(
              "plugins.description",
              "A plugin brings Skills, commands and MCP servers. Plugins made for Claude Code and Codex work here too. Install only what you trust.",
            )}
          </p>
        </div>
        <div className={styles.headerActions}>
          <button
            className={styles.secondaryButton}
            type="button"
            disabled={catalog.loading}
            onClick={() => void addFolder()}
          >
            {t("plugins.add", "Add a folder")}
          </button>
        </div>
      </header>

      <form
        role="search"
        className={styles.finder}
        onSubmit={(event) => {
          event.preventDefault();
          if (address) void lookAt({ source: address }, address);
        }}
      >
        <Search size={15} aria-hidden="true" />
        <input
          type="search"
          value={query}
          aria-label={t("plugins.search", "Search plugins, or paste a GitHub address")}
          placeholder={t("plugins.search", "Search plugins, or paste a GitHub address")}
          onChange={(event) => {
            setQuery(event.target.value);
            setShown(PAGE);
          }}
        />
        {address ? (
          <button type="submit" className={styles.primaryButton}>
            {t("plugins.look", "Look inside")}
          </button>
        ) : null}
      </form>

      {error}
      <Diagnostics
        summary={t("plugins.diagnosticsSummary", "{{total}} Plugin diagnostic(s)", {
          total: catalog.diagnostics.length,
        })}
        entries={catalog.diagnostics}
      />

      {installed.length ? (
        <section className={styles.rows}>
          <h2>{t("plugins.installed", "Installed")}</h2>
          {installed.map((plugin) => (
            <article
              className={styles.row}
              key={plugin.id}
              data-status={plugin.status}
            >
              <div className={styles.identity}>
                <Monogram name={plugin.displayName} />
                <div>
                  <h3>
                    <button type="button" onClick={() => catalog.select(plugin.id)}>
                      {plugin.displayName}
                    </button>
                  </h3>
                  <p>{plugin.description || plugin.error}</p>
                </div>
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
        </section>
      ) : null}

      <section className={styles.market} aria-busy={market.loading}>
        <header>
          <div role="group" aria-label={t("plugins.market.source", "Catalog")}>
            {[{ id: "", name: t("plugins.market.all", "All") }, ...market.catalogs].map(
              (item) => (
                <button
                  type="button"
                  key={item.id}
                  aria-pressed={source === item.id}
                  onClick={() => {
                    setSource(item.id);
                    setCategory("");
                    setShown(PAGE);
                  }}
                >
                  {item.name}
                </button>
              ),
            )}
          </div>
          <label className={styles.compactSelect}>
            <select
              value={category}
              aria-label={t("plugins.market.category", "Kind")}
              onChange={(event) => {
                setCategory(event.target.value);
                setShown(PAGE);
              }}
            >
              <option value="">{t("plugins.market.anyCategory", "Every kind")}</option>
              {[...categories]
                .sort((left, right) => right[1] - left[1])
                .map(([kind]) => (
                  <option key={kind} value={kind}>
                    {pluginCategoryLabel(kind, t)}
                  </option>
                ))}
            </select>
          </label>
          <button
            className={styles.iconButton}
            type="button"
            disabled={market.loading}
            onClick={() => void market.load(true)}
            aria-label={t("plugins.reload", "Update the list")}
            title={t("plugins.reload", "Update the list")}
          >
            <RefreshCw size={15} />
          </button>
        </header>

        {market.error ? <p className={styles.errorBanner}>{market.error}</p> : null}
        {market.catalogs
          .filter((item) => item.error)
          .map((item) => (
            <p className={styles.errorBanner} key={item.id}>
              {item.name}: {serviceText(item.error ?? "")}
            </p>
          ))}
        {chosen?.removable ? (
          <p className={styles.note}>
            {chosen.url}{" "}
            <button
              type="button"
              onClick={() => {
                setSource("");
                void market.removeCatalog(chosen.id);
              }}
            >
              {t("plugins.market.removeCatalog", "Remove this catalog")}
            </button>
          </p>
        ) : null}

        {offered.length ? (
          <ul className={styles.tiles}>
            {offered.slice(0, shown).map((entry) => (
              <li key={keyOf(entry)}>
                <button
                  type="button"
                  onClick={() =>
                    entry.pluginId
                      ? catalog.select(entry.pluginId)
                      : void lookAt(
                          { catalogId: entry.catalogId, name: entry.name },
                          entry.displayName,
                          entry.description,
                        )
                  }
                >
                  <Monogram name={entry.displayName} />
                  <span>
                    <strong>{entry.displayName}</strong>
                    <small title={entry.description}>
                      {entry.description || catalogName(entry.catalogId)}
                    </small>
                  </span>
                  {entry.pluginId ? (
                    <Check
                      size={15}
                      role="img"
                      aria-label={t("plugins.installed", "Installed")}
                    />
                  ) : (
                    <Plus size={15} aria-hidden="true" />
                  )}
                </button>
              </li>
            ))}
          </ul>
        ) : (
          <p className={styles.emptyCopy} role="status">
            {market.loading
              ? t("plugins.market.loading", "Getting the list from GitHub…")
              : address
                ? t("plugins.market.address", "Press Enter to see what is at this address.")
                : t("plugins.market.none", "No plugin matches.")}
          </p>
        )}
        {offered.length > shown ? (
          <button
            type="button"
            className={styles.more}
            onClick={() => setShown(offered.length)}
          >
            {t("plugins.showAll", "Show all {{total}}", { total: offered.length })}
          </button>
        ) : null}
      </section>
    </section>
  );
}

function keyOf(entry: PluginMarketEntry): string {
  return `${entry.catalogId}:${entry.name}`;
}

function rank(entry: PluginMarketEntry): number {
  const place = FIRST.indexOf(keyOf(entry));
  return place < 0 ? FIRST.length : place;
}

/** The two catalogs name the largest kind differently. */
function categoryOf(entry: PluginMarketEntry): string | undefined {
  const category = entry.category?.toLowerCase();
  return category === "developer tools" ? "development" : category;
}

function errorText(cause: unknown): string {
  return cause instanceof Error ? cause.message : String(cause);
}
