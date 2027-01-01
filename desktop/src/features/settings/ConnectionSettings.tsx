import { ExternalLink, Trash2, X } from "lucide-react";
import type { TFunction } from "i18next";
import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import type {
  CatalogModel,
  ConfigScope,
  ConnectionInfo,
  ManualModelEntry,
  ProviderTestResult,
} from "../../generated/app-server";
import { serviceText } from "../../app/serviceText";
import { confirmDiscard, useUnsavedEdits } from "../../app/useUnsavedEdits";
import { Dialog } from "../../components/Dialog";
import { confirmAction } from "../../platform/confirmAction";
import type { ConnectionCatalogController } from "./useConnectionCatalog";
import { ConnectionVerification } from "./ConnectionVerification";
import { ModelListEditor } from "./ModelListEditor";
import {
  type Draft,
  connectionMutation,
  emptyDraft,
  environmentVariable,
  sameDraft,
  savedDraft,
} from "./connectionDraft";
import { ProtocolSettings } from "./ProtocolSettings";
import { ConnectionProbe } from "./ConnectionProbe";
import { ProviderLogin } from "./ProviderLogin";
import styles from "./ConnectionSettings.module.css";

interface ConnectionSettingsProps {
  controller: ConnectionCatalogController;
  busy: boolean;
  /** The dialog's write scope, so this section can say plainly that it
   * does not follow it: connections and credentials are user-scoped by
   * design, and the service refuses to write them into a project. */
  scope: ConfigScope;
  /** Connections the Agent model settings point to: new Sessions stop
   * working when one of them is removed. */
  inUse: readonly string[];
}

interface ModelFetch {
  /** The form it was asked with: other answers do not belong to it. */
  draft: Draft;
  loading: boolean;
  error: string | null;
  models: CatalogModel[] | null;
  picked: ReadonlySet<string>;
}

/** What decides where the model list comes from. */
const FETCHED_WITH = [
  "template",
  "apiBase",
  "apiKey",
  "apiKeyEnv",
  "clearApiKey",
  "auth",
  "adapter",
  "protocol",
] as const;

export function ConnectionSettings({
  controller,
  busy,
  scope,
  inUse,
}: ConnectionSettingsProps) {
  const { t } = useTranslation();
  const [editing, setEditing] = useState<Draft | null>(null);
  const [opened, setOpened] = useState<{ draft: Draft; revision?: string } | null>(
    null,
  );
  const edited =
    editing !== null && opened !== null && !sameDraft(editing, opened.draft);
  useUnsavedEdits(edited);
  const [saving, setSaving] = useState(false);
  const [problem, setProblem] = useState<{
    message: string;
    /** Someone else saved this connection while the editor was open. */
    changedElsewhere?: boolean;
  } | null>(null);
  // One entry per connection checked after a save; no result while it runs.
  const [checks, setChecks] = useState<
    Record<string, { result: ProviderTestResult | null }>
  >({});
  // The live model listing fetched for the connection being edited, plus
  // the ids picked for adoption. Fetched results are offered, never
  // auto-written (the dsh rule): only "Add selected" touches the draft.
  const [modelFetchState, setModelFetchState] = useState<ModelFetch | null>(null);
  const connections = useMemo(
    () =>
      [...(controller.catalog?.connections ?? [])].sort(
        (left, right) =>
          Number(right.configured) - Number(left.configured) ||
          left.label.localeCompare(right.label),
      ),
    [controller.catalog?.connections],
  );
  const selectedTemplate = controller.catalog?.templates.find(
    (template) => template.name === editing?.template,
  );
  const taken =
    editing && !editing.existing
      ? connections.find(
          (connection) =>
            connection.id === editing.id.trim().toLowerCase() && isTaken(connection),
        )
      : undefined;
  const blocker = taken
    ? t(
        "settings.connections.idTaken",
        "The Connection ID “{{id}}” already belongs to “{{label}}”. Enter another one under Advanced.",
        { id: taken.id, label: taken.label },
      )
    : editing?.manualModels.some(
          (entry) =>
            Number.isNaN(entry.contextWindow) || Number.isNaN(entry.maxOutputTokens),
        )
      ? t(
          "settings.connections.badCapacity",
          "A model has a capacity that is not a number. Correct it or leave it empty.",
        )
      : null;
  const endpointRequired = Boolean(selectedTemplate?.requiresApiBase);
  const showXinduKeyLink =
    editing?.template === "xindu" &&
    (!editing.apiBase.trim() ||
      editing.apiBase.trim() === selectedTemplate?.defaultApiBase);
  const saved = editing?.existing
    ? connections.find(({ id }) => id === editing.id)
    : undefined;

  const openEditor = (
    draft: Draft,
    revision = controller.catalog?.configRevision,
  ) => {
    setEditing(draft);
    setOpened({ draft, revision });
    setModelFetchState(null);
    setProblem(null);
  };
  const closeEditor = () => {
    setEditing(null);
    setOpened(null);
    setModelFetchState(null);
    setProblem(null);
  };
  const leaveEditor = async () => {
    if (!edited || (await confirmDiscard(t))) closeEditor();
  };

  const beginEdit = (connection: ConnectionInfo) =>
    openEditor(savedDraft(connection, controller.catalog?.templates ?? []));

  const chooseTemplate = (templateName: string) => {
    const template = controller.catalog?.templates.find(
      (candidate) => candidate.name === templateName,
    );
    if (!template) return;
    const builtin = connections.find(
      (connection) => connection.id === template.name && !isTaken(connection),
    );
    const id = builtin?.id ?? nextConnectionId(template.name, connections);
    openEditor({
      ...emptyDraft,
      id,
      label: template.label,
      template: template.name,
      adapter: template.adapter === "anthropic" ? "anthropic" : "openai_compat",
      apiBase: template.defaultApiBase ?? "",
      protocol: template.name === "xindu" ? "openai_responses" : emptyDraft.protocol,
      auth: template.local ? "none" : "api_key",
    });
  };

  const check = async (connectionId: string) => {
    const run = { result: null };
    setChecks((current) => ({ ...current, [connectionId]: run }));
    const result = await controller.test(connectionId).catch(() => null);
    // A later save or a removal has replaced this run: its answer is old.
    setChecks((current) =>
      current[connectionId] === run
        ? result
          ? { ...current, [connectionId]: { result } }
          : without(current, connectionId)
        : current,
    );
  };

  const save = async () => {
    if (!editing || !opened) return;
    const connection = connectionMutation(editing);
    setSaving(true);
    setProblem(null);
    try {
      // Saving writes the whole connection, so look first: what another
      // window saved since the editor opened must not be lost.
      const latest = await controller.reload();
      const now = latest?.connections.find(({ id }) => id === connection.id);
      if (latest && editing.existing) {
        if (!now || !sameDraft(savedDraft(now, latest.templates), opened.draft)) {
          setProblem({
            changedElsewhere: true,
            message: t(
              "settings.connections.changedElsewhere",
              "This provider was changed or removed somewhere else after you opened it. Load it again to go on; your changes here are dropped.",
            ),
          });
          return;
        }
      }
      if (now && !editing.existing && isTaken(now)) return;
      await controller.upsert(
        connection,
        latest?.configRevision ?? opened.revision,
      );
    } catch (cause) {
      setProblem({
        message: cause instanceof Error ? cause.message : String(cause),
      });
      return;
    } finally {
      setSaving(false);
    }
    closeEditor();
    if (editing.enabled) await check(connection.id);
    else setChecks((current) => without(current, connection.id));
  };

  const loadAgain = async () => {
    const latest = await controller.reload();
    if (!latest || !editing) return;
    const now = latest.connections.find(({ id }) => id === editing.id);
    if (now && isTaken(now)) {
      openEditor(savedDraft(now, latest.templates), latest.configRevision);
    } else closeEditor();
  };

  const modelFetch =
    modelFetchState &&
    editing &&
    FETCHED_WITH.every((key) => modelFetchState.draft[key] === editing[key])
      ? modelFetchState
      : null;
  const pickedModels: ReadonlySet<string> = modelFetch?.picked ?? new Set();
  const setPickedModels = (picked: ReadonlySet<string>) =>
    setModelFetchState((current) => current && { ...current, picked });
  const templates = controller.catalog?.templates ?? [];
  const shadowed =
    editing !== null &&
    editing.shadowingEnvName !== "" &&
    environmentVariable(editing, templates) === editing.shadowingEnvName;

  const manualModelIds = useMemo(
    () =>
      new Set(
        (editing?.manualModels ?? [])
          .map((entry) => entry.id.trim())
          .filter(Boolean),
      ),
    [editing?.manualModels],
  );

  const fetchModels = async () => {
    if (!editing) return;
    const run: ModelFetch = {
      draft: editing,
      loading: true,
      error: null,
      models: null,
      picked: new Set(),
    };
    const finish = (error: string | null, models: CatalogModel[] | null) =>
      setModelFetchState((current) =>
        current === run ? { ...run, loading: false, error, models } : current,
      );
    setModelFetchState(run);
    try {
      // Probe THE FORM AS SHOWN (dsh's rule): an unsaved base URL or a key
      // typed but not yet stored takes part; nothing is written.
      const result = await controller.discover({ connection: connectionMutation(editing) });
      finish(
        result.models.length === 0
          ? result.error
            ? serviceText(result.error)
            : t(
                "settings.connections.noModelsListed",
                "The provider listed no models. Add them by hand.",
              )
          : null,
        result.models,
      );
    } catch (cause) {
      finish(cause instanceof Error ? cause.message : String(cause), null);
    }
  };

  const adoptPickedModels = () => {
    if (!editing || pickedModels.size === 0) return;
    const discovered = new Map(
      (modelFetch?.models ?? []).map((model) => [model.id, model]),
    );
    const added = [...pickedModels]
      .filter((id) => !manualModelIds.has(id))
      .map((id): ManualModelEntry => {
        const model = discovered.get(id);
        // Candidates adopt WITH what discovery learned (display name and
        // capacities), so the declaration is born accurate; already-listed
        // rows are untouched so a hand-corrected capacity never regresses.
        return {
          id,
          ...(model && model.name && model.name !== id
            ? { label: model.name }
            : {}),
          ...(model?.contextWindow ? { contextWindow: model.contextWindow } : {}),
          ...(model?.maxOutputTokens
            ? { maxOutputTokens: model.maxOutputTokens }
            : {}),
        };
      });
    setEditing({
      ...editing,
      // A hand-picked list REPLACES the provider catalog for this
      // connection (the dsh rule), so adoption switches to manual mode.
      modelCatalog: "manual",
      manualModels: [...editing.manualModels, ...added],
    });
    setPickedModels(new Set());
  };

  const remove = async (connection: ConnectionInfo) => {
    const question = t(
      "settings.connections.removeConfirm",
      "Remove “{{label}}”? Its saved API key will also be deleted. Existing Session history is kept.",
      { label: connection.label },
    );
    if (
      !(await confirmAction(
        inUse.includes(connection.id)
          ? `${question}\n\n${t(
              "settings.connections.removeInUse",
              "New Sessions use this provider. They will not run until you choose another one under Agent model.",
            )}`
          : question,
        {
          title: t("settings.connections.removeTitle", "Remove LLM connection"),
          confirmLabel: t(
            "settings.connections.removeConnection",
            "Remove connection",
          ),
          kind: "warning",
        },
      ))
    ) {
      return;
    }
    try {
      await controller.remove(connection.id);
      setChecks((current) => without(current, connection.id));
    } catch {
      // The shared controller owns the sanitized user-facing error.
    }
  };

  return (
    <section className={styles.section} aria-labelledby="connections-title">
      <header className={styles.heading}>
        <div>
          <h2 id="connections-title">
            {t("settings.connections.title", "AI providers")}
          </h2>
          <span>
            {t(
              "settings.connections.description",
              "Connect the services that give you models. Keys stay on the computer that runs DeepCode, and the CLI uses the same ones.",
            )}
          </span>
          {scope === "project" ? (
            <span className={styles.scopeNote} role="note">
              {t(
                "settings.connections.userScoped",
                "Connections and credentials are always user-scoped: they are shared with the CLI and every project, so this section ignores the “Selected project” write scope.",
              )}
            </span>
          ) : null}
        </div>
        <div className={styles.addActions}>
          <label className={styles.addSelect}>
            <select
              aria-label={t("settings.connections.addProvider", "Add provider")}
              value=""
              disabled={busy || saving}
              onChange={(event) => {
                if (!event.target.value) return;
                chooseTemplate(event.target.value);
                event.target.value = "";
              }}
            >
              <option value="">
                {t("settings.connections.addProviderOption", "Add provider…")}
              </option>
              {controller.catalog?.templates
                .filter((template) => template.name !== "custom")
                .map((template) => (
                  <option key={template.name} value={template.name}>
                    {template.label} ·{" "}
                    {template.local
                      ? t("settings.connections.local", "local")
                      : t("settings.connections.cloud", "cloud")}
                  </option>
                ))}
            </select>
          </label>
          <button
            type="button"
            className={styles.addButton}
            onClick={() => chooseTemplate("custom")}
            disabled={busy || saving}
            title={t(
              "settings.connections.customTooltip",
              "Declare an OpenAI-compatible or Anthropic endpoint DeepCode does not ship",
            )}
          >
            {t("settings.connections.addCustom", "Add a custom provider")}
          </button>
        </div>
      </header>

      {controller.error ? (
        <p className={styles.error}>{controller.error}</p>
      ) : null}

      <div className={styles.connectionRail}>
        {connections.filter(isManagedConnection).map((connection) => {
          const run = checks[connection.id];
          const result = run?.result ?? undefined;
          return (
            <article key={connection.id} className={styles.connection}>
              <div className={styles.connectionBody}>
                <header>
                  <div>
                    <strong>{connection.label}</strong>
                  </div>
                  <span
                    data-status={
                      !connection.enabled
                        ? "disabled"
                        : (result?.status ??
                          (connection.configured ? "configured" : "error"))
                    }
                  >
                    {connectionStatus(connection, result, t)}
                  </span>
                </header>
                <p>
                  <small>
                    {credentialLabel(connection, t)} ·{" "}
                    {modelFaceLabel(connection, result, t)}
                  </small>
                </p>
                {connection.auth === "oauth" ? <ProviderLogin connection={connection} controller={controller} /> : null}
                {result ? (
                  <ConnectionVerification result={result} compact />
                ) : run ? (
                  <p className={styles.loading}>
                    {t("settings.connections.checking", "Checking…")}
                  </p>
                ) : null}
              </div>
              <div className={styles.actions}>
                <button
                  type="button"
                  onClick={() => beginEdit(connection)}
                  disabled={busy}
                >
                  {t("settings.connections.edit", "Edit")}
                </button>
                {connection.explicit ? (
                  <button
                    type="button"
                    className={styles.removeButton}
                    onClick={() => void remove(connection)}
                    disabled={busy}
                    title={t(
                      "settings.connections.removeConnection",
                      "Remove connection",
                    )}
                  >
                    <Trash2 size={14} />
                  </button>
                ) : null}
              </div>
            </article>
          );
        })}
        {controller.catalog && !connections.some(isManagedConnection) ? (
          <div className={styles.emptyState}>
            <strong>
              {t("settings.connections.emptyTitle", "No provider connected")}
            </strong>
            <span>
              {t(
                "settings.connections.emptyBody",
                "Pick a provider from “Add provider…” above, or declare a custom endpoint, to begin.",
              )}
            </span>
          </div>
        ) : null}
        {controller.loading ? (
          <p className={styles.loading}>
            {t("settings.connections.loading", "Loading connections…")}
          </p>
        ) : null}
      </div>

      {editing ? (
        // While the provider editor is open it owns Escape — closing the
        // form, not the settings dialog behind it. The draft can hold an API
        // key, so the backdrop never dismisses it.
        <Dialog
          as="section"
          className={styles.editor}
          backdropClassName={styles.editorBackdrop}
          labelledBy="connection-editor-title"
          busy={saving}
          onClose={() => void leaveEditor()}
        >
          <header>
            <strong id="connection-editor-title">
              {editing.existing
                ? t("settings.connections.editProvider", "Edit provider")
                : t("settings.connections.connectProvider", "Connect a provider")}
              {selectedTemplate && editing.template !== "custom"
                ? ` · ${selectedTemplate.label}`
                : ""}
            </strong>
            <button
              type="button"
              onClick={() => void leaveEditor()}
              disabled={saving}
              aria-label={t(
                "settings.connections.closeEditor",
                "Close connection editor",
              )}
            >
              <X size={16} />
            </button>
          </header>
          {editing.template ? (
            <div className={styles.form}>
              <label className={styles.wide}>
                {t("settings.connections.displayName", "Display name")}
                <input
                  value={editing.label}
                  onChange={(event) =>
                    setEditing({ ...editing, label: event.target.value })
                  }
                  placeholder={
                    selectedTemplate?.label ??
                    t("settings.connections.myProvider", "My provider")
                  }
                />
              </label>
              {endpointRequired ? (
                <label className={styles.wide}>
                  {t("settings.connections.endpoint", "API endpoint")}
                  <input
                    value={editing.apiBase}
                    onChange={(event) =>
                      setEditing({
                        ...editing,
                        apiBase: event.target.value,
                      })
                    }
                    placeholder="https://llm.example.com/v1"
                    aria-required="true"
                  />
                  <small>
                    {t(
                      "settings.connections.endpointNote",
                      "This provider has no universal endpoint. Enter the base URL of your server.",
                    )}
                  </small>
                </label>
              ) : null}
              {editing.auth === "api_key" ? (
                <fieldset className={`${styles.credentials} ${styles.wide}`}>
                  <legend>
                    {t("settings.connections.credential", "Credential")}
                    {showXinduKeyLink ? (
                      <a
                        className={styles.keyLink}
                        href="https://xindu.xyz"
                        target="_blank"
                        rel="noreferrer"
                      >
                        {t("settings.connections.getApiKey", "Get API Key")}
                        <ExternalLink size={12} aria-hidden="true" />
                      </a>
                    ) : null}
                  </legend>
                  {shadowed ? (
                    <p className={styles.credentialShadowNote} role="note">
                      {t(
                        "settings.connections.shadowedBy",
                        "The launch environment variable {{name}} currently provides this key and takes precedence. ",
                        { name: editing.shadowingEnvName },
                      )}
                      {environmentVariable({ ...editing, apiKeyEnv: "" }, templates) ===
                      editing.shadowingEnvName
                        ? t(
                            "settings.connections.unsetToManage",
                            "Unset it in the launching shell to manage the key here.",
                          )
                        : t(
                            "settings.connections.clearToManage",
                            "To manage the key here, clear the variable under Advanced.",
                          )}
                    </p>
                  ) : null}
                  <input
                    type="password"
                    value={editing.apiKey}
                    onChange={(event) =>
                      setEditing({
                        ...editing,
                        apiKey: event.target.value,
                        clearApiKey: false,
                      })
                    }
                    placeholder={
                      shadowed
                        ? t(
                            "settings.connections.keyFromEnvironment",
                            "Provided by the launch environment (read-only)",
                          )
                        : saved?.credentialSource === "credential_store" ||
                            saved?.credentialSource === "legacy_config"
                          ? t(
                              "settings.connections.keepSavedKey",
                              "Leave blank to keep the saved key",
                            )
                          : t("settings.connections.pasteKey", "Paste API key")
                    }
                    autoComplete="new-password"
                    disabled={editing.clearApiKey || shadowed}
                    aria-label={t("settings.connections.apiKey", "API key")}
                  />
                  <small>
                    {t(
                      "settings.connections.writeOnly",
                      "Write-only: stored keys are private and never returned to the app UI. Referencing an environment variable instead is available under Advanced.",
                    )}
                  </small>
                </fieldset>
              ) : null}
              <details className={`${styles.advanced} ${styles.wide}`}>
                <summary>
                  {t("settings.connections.advanced", "Advanced connection settings")}
                </summary>
                <div>
                  <ProtocolSettings draft={editing} onChange={setEditing} />
                  {editing.template ? (
                    <fieldset className={`${styles.modelsField} ${styles.wide}`}>
                      <legend>{t("settings.connections.models", "Models")}</legend>
                      <div className={styles.modelFetchRow}>
                        <button
                          type="button"
                          onClick={() => void fetchModels()}
                          disabled={modelFetch?.loading || busy}
                        >
                          {modelFetch?.loading
                            ? t("settings.connections.fetching", "Fetching…")
                            : t(
                                "settings.connections.fetchModels",
                                "Fetch models from provider",
                              )}
                        </button>
                        <small>
                          {t(
                            "settings.connections.fetchNote",
                            "Probes the endpoint as filled in above — an unsaved URL or key works; picks become the manual model list.",
                          )}
                        </small>
                      </div>
                      {modelFetch?.error ? (
                        <p className={styles.modelFetchError} role="alert">
                          {modelFetch.error}
                        </p>
                      ) : null}
                      {modelFetch?.models && modelFetch.models.length > 0 ? (
                        <>
                          <ul
                            className={styles.modelPicker}
                            aria-label={t(
                              "settings.connections.discovered",
                              "Discovered models",
                            )}
                          >
                            {modelFetch.models.map((model) => {
                              const listed = manualModelIds.has(model.id);
                              const picked = pickedModels.has(model.id);
                              return (
                                <li key={model.id}>
                                  <label data-listed={listed || undefined}>
                                    <input
                                      type="checkbox"
                                      checked={listed || picked}
                                      disabled={listed}
                                      onChange={() => {
                                        const next = new Set(pickedModels);
                                        if (picked) next.delete(model.id);
                                        else next.add(model.id);
                                        setPickedModels(next);
                                      }}
                                    />
                                    <span>
                                      <strong>{model.name || model.id}</strong>
                                      <small>
                                        {model.id}
                                        {model.contextWindow
                                          ? t(
                                              "settings.connections.contextWindow",
                                              " · {{size}}K context",
                                              {
                                                size: Math.round(
                                                  model.contextWindow / 1000,
                                                ),
                                              },
                                            )
                                          : ""}
                                        {listed
                                          ? t(
                                              "settings.connections.alreadyListed",
                                              " · already listed",
                                            )
                                          : ""}
                                      </small>
                                    </span>
                                  </label>
                                </li>
                              );
                            })}
                          </ul>
                          <button
                            type="button"
                            className={styles.adoptButton}
                            onClick={adoptPickedModels}
                            disabled={pickedModels.size === 0}
                          >
                            {pickedModels.size === 0
                              ? t(
                                  "settings.connections.addSelected",
                                  "Add selected models to this connection",
                                )
                              : pickedModels.size === 1
                                ? t(
                                    "settings.connections.addOne",
                                    "Add 1 model to this connection",
                                  )
                                : t(
                                    "settings.connections.addMany",
                                    "Add {{total}} models to this connection",
                                    { total: pickedModels.size },
                                  )}
                          </button>
                        </>
                      ) : null}
                      <ModelListEditor
                        protocol={editing.protocol}
                        entries={editing.manualModels}
                        onChange={(manualModels) =>
                          setEditing({ ...editing, manualModels })
                        }
                      />
                      <small>
                        {t(
                          "settings.connections.reasoningNote",
                          "Per-model reasoning declarations (`reasoningEfforts`) live in the configuration file — Open configuration file edits them directly.",
                        )}
                      </small>
                    </fieldset>
                  ) : null}
                  <ConnectionProbe key={editing.id} connection={connectionMutation(editing)} controller={controller} />
                  <label>
                    {t("settings.connections.connectionId", "Connection ID")}
                    <input
                      value={editing.id}
                      onChange={(event) =>
                        setEditing({ ...editing, id: event.target.value })
                      }
                      placeholder="provider-personal"
                      disabled={editing.existing}
                      aria-invalid={Boolean(taken)}
                    />
                  </label>
                  {!selectedTemplate?.local ? (
                    <label>
                      {t(
                        "settings.connections.apiKeyEnv",
                        "API key environment variable",
                      )}
                      <input
                        value={editing.apiKeyEnv}
                        onChange={(event) =>
                          setEditing({
                            ...editing,
                            apiKeyEnv: event.target.value,
                          })
                        }
                        placeholder={
                          selectedTemplate?.apiKeyEnv ?? "PROVIDER_API_KEY"
                        }
                      />
                      <small>
                        {t(
                          "settings.connections.apiKeyEnvNote",
                          "Reference a launch-environment variable instead of a stored key. Leave blank to use the pasted key.",
                        )}
                      </small>
                    </label>
                  ) : null}
                  {!endpointRequired ? (
                    <label>
                      {t("settings.connections.apiBase", "API base")}
                      <input
                        value={editing.apiBase}
                        onChange={(event) =>
                          setEditing({
                            ...editing,
                            apiBase: event.target.value,
                          })
                        }
                        placeholder={t(
                          "settings.connections.providerDefault",
                          "Use provider default",
                        )}
                      />
                    </label>
                  ) : null}
                  <label>
                    {t("settings.connections.adapter", "Adapter")}
                    <select
                      value={editing.adapter}
                      // An explicit protocol already decides the adapter.
                      disabled={editing.protocol !== "auto"}
                      onChange={(event) => {
                        const adapter = event.target.value as Draft["adapter"];
                        setEditing({
                          ...editing,
                          adapter,
                          auth: adapter === "anthropic" ? "api_key" : editing.auth,
                        });
                      }}
                    >
                      <option value="openai_compat">
                        {t("settings.connections.openaiCompatible", "OpenAI compatible")}
                      </option>
                      <option value="anthropic">
                        {t("settings.connections.anthropicNative", "Anthropic native")}
                      </option>
                    </select>
                  </label>
                  <label>
                    {t("settings.connections.modelCatalog", "Model catalog")}
                    <select
                      value={editing.modelCatalog}
                      onChange={(event) =>
                        setEditing({
                          ...editing,
                          modelCatalog: event.target
                            .value as Draft["modelCatalog"],
                        })
                      }
                    >
                      <option value="auto">
                        {t("settings.connections.catalogAuto", "Automatic")}
                      </option>
                      <option value="openrouter">OpenRouter</option>
                      <option value="openai">
                        {t("settings.connections.openaiCompatible", "OpenAI compatible")}
                      </option>
                      <option value="anthropic">Anthropic</option>
                      <option value="manual">
                        {t("settings.connections.catalogManual", "Manual list")}
                      </option>
                    </select>
                  </label>

                  <label className={`${styles.credentialAction} ${styles.wide}`}>
                    <input
                      type="checkbox"
                      checked={editing.enabled}
                      aria-label={t("settings.connections.enabled", "Use this provider")}
                      onChange={(event) =>
                        setEditing({ ...editing, enabled: event.target.checked })
                      }
                    />
                    <span>
                      <strong>
                        {t("settings.connections.enabled", "Use this provider")}
                      </strong>
                      <small>
                        {t(
                          "settings.connections.enabledNote",
                          "Turned off, it keeps its settings and key, but no Session can use it.",
                        )}
                      </small>
                    </span>
                  </label>
                  {editing.existing && !(saved && hasNoKey(saved)) ? (
                    <label
                      className={`${styles.credentialAction} ${styles.wide}`}
                    >
                      <input
                        type="checkbox"
                        checked={editing.clearApiKey}
                        aria-label={t(
                          "settings.connections.removeSavedKey",
                          "Remove saved API key",
                        )}
                        onChange={(event) =>
                          setEditing({
                            ...editing,
                            apiKey: event.target.checked
                              ? ""
                              : editing.apiKey,
                            clearApiKey: event.target.checked,
                          })
                        }
                      />
                      <span>
                        <strong>
                          {t(
                            "settings.connections.removeSavedKeyTitle",
                            "Remove the saved API key",
                          )}
                        </strong>
                        <small>
                          {t(
                            "settings.connections.removeSavedKeyNote",
                            "Environment and legacy credentials are unchanged.",
                          )}
                        </small>
                      </span>
                    </label>
                  ) : null}
                </div>
              </details>
            </div>
          ) : null}
          <footer>
            {blocker || problem ? (
              <span className={styles.problem} role="alert">
                {blocker ?? problem?.message}
              </span>
            ) : (
              <span>
                {t(
                  "settings.connections.saveNote",
                  "Saving checks credentials and model discovery. It does not send project content.",
                )}
              </span>
            )}
            {!blocker && problem?.changedElsewhere ? (
              <button type="button" onClick={() => void loadAgain()}>
                {t("settings.connections.loadAgain", "Load it again")}
              </button>
            ) : null}
            <button
              type="button"
              onClick={() => void leaveEditor()}
              disabled={saving}
            >
              {t("settings.connections.cancel", "Cancel")}
            </button>
            <button
              type="button"
              className={styles.saveButton}
              onClick={() => void save()}
              disabled={
                saving ||
                !editing.id.trim() ||
                !editing.template ||
                blocker !== null ||
                (endpointRequired && !editing.apiBase.trim())
              }
            >
              {saving
                ? t("settings.connections.saving", "Saving…")
                : t("settings.connections.saveCheck", "Save and check")}
            </button>
          </footer>
        </Dialog>
      ) : null}
    </section>
  );
}


function modelFaceLabel(
  connection: ConnectionInfo,
  result: ProviderTestResult | undefined,
  t: TFunction,
): string {
  if (connection.manualModels.length > 0) {
    return connection.manualModels.length === 1
      ? t("settings.connections.manualOne", "1 model you entered")
      : t("settings.connections.manualMany", "{{total}} models you entered", {
          total: connection.manualModels.length,
        });
  }
  if (result?.modelCount) {
    return t("settings.connections.catalogCount", "{{total}} models", {
      total: result.modelCount,
    });
  }
  return connection.modelCatalog === "auto"
    ? t("settings.connections.providerCatalog", "models listed by the provider")
    : t("settings.connections.namedCatalog", "models listed by {{name}}", {
        name: connection.modelCatalog,
      });
}

/** The service calls a key "not_required" also where it only tries without. */
function hasNoKey({ auth, credentialSource }: ConnectionInfo): boolean {
  return (
    auth !== "oauth" &&
    (credentialSource === "missing" ||
      (credentialSource === "not_required" && auth !== "none"))
  );
}

function credentialLabel(connection: ConnectionInfo, t: TFunction): string {
  if (hasNoKey(connection)) return t("settings.credential.none", "No key");
  switch (connection.credentialSource) {
    case "environment":
      return connection.apiKeyEnv
        ? t("settings.credential.environmentNamed", "Key from {{name}}", {
            name: connection.apiKeyEnv,
          })
        : t("settings.credential.environment", "Key from the environment");
    case "credential_store":
      return t("settings.credential.store", "Key saved");
    case "legacy_config":
      return t("settings.credential.legacy", "Key in an old config file");
    case "not_required":
      return t("settings.credential.notRequired", "No key needed");
    case "oauth":
      return t("settings.credential.oauth", "Signed-in account");
    default:
      return t("settings.credential.none", "No key");
  }
}

function connectionStatus(
  connection: ConnectionInfo,
  result: ProviderTestResult | undefined,
  t: TFunction,
): string {
  if (!connection.enabled)
    return t("settings.connectionStatus.disabled", "Turned off");
  if (result?.status === "ready")
    return t("settings.connectionStatus.ready", "Model verified");
  if (result?.status === "connected")
    return t("settings.connectionStatus.connected", "Catalog connected");
  if (result?.status === "limited")
    return t("settings.connectionStatus.limited", "Model check needed");
  if (result?.status === "error")
    return t("settings.connectionStatus.error", "Needs attention");
  if (connection.auth === "none")
    return t("settings.connectionStatus.noAuth", "No authentication required");
  if (connection.auth === "oauth")
    return connection.configured
      ? t("settings.connectionStatus.signedIn", "Signed in")
      : t("settings.connectionStatus.signInRequired", "Sign-in required");
  return connection.configured
    ? t("settings.connectionStatus.saved", "Saved")
    : t("settings.connectionStatus.needsCredential", "Needs credential");
}

/** A new connection must not get the ID of one of these. */
function isTaken(connection: ConnectionInfo): boolean {
  return connection.configured || connection.explicit;
}

function without<T>(entries: Record<string, T>, id: string): Record<string, T> {
  const rest = { ...entries };
  delete rest[id];
  return rest;
}

function isManagedConnection(connection: ConnectionInfo): boolean {
  return connection.explicit || (connection.configured && !connection.local);
}

function nextConnectionId(
  template: string,
  connections: ConnectionInfo[],
): string {
  const existing = new Set(connections.map((connection) => connection.id));
  if (!existing.has(template)) return template;
  let suffix = 2;
  while (existing.has(`${template}-${suffix}`)) suffix += 1;
  return `${template}-${suffix}`;
}
