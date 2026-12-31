/**
 * Default agent model + advanced phase routing — the config-file half of the
 * Models section. Writes the edited fields of
 * `agents.defaults/planning/implementation` through `settings/update` and
 * verifies through `provider/test`.
 */

import { useEffect, useId, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import type {
  ConfigScope,
  JsonObject,
  ModelCatalogResult,
  ProviderTestResult,
  SettingsSnapshot,
} from "../../../generated/app-server";
import { useUnsavedEdits } from "../../../app/useUnsavedEdits";
import { ConnectionVerification } from "../ConnectionVerification";
import {
  connectionForModel,
  type ConnectionCatalogController,
} from "../useConnectionCatalog";
import { type AgentDraft, agentDraft, agentPatch } from "./agentDraft";
import styles from "../../management/ManagementWorkspace.module.css";

interface AgentModelCardProps {
  settings: SettingsSnapshot | null;
  busy: boolean;
  scope: ConfigScope;
  connections: ConnectionCatalogController;
  onUpdate(patch: JsonObject, scope: ConfigScope): Promise<boolean>;
  /** Tells the dialog whether closing it would drop typed settings. */
  onUnsaved(unsaved: boolean): void;
}

export function AgentModelCard({
  settings,
  busy,
  scope,
  connections,
  onUpdate,
  onUnsaved,
}: AgentModelCardProps) {
  const { t } = useTranslation();
  const [agentOverrides, setAgentOverrides] = useState<Partial<AgentDraft>>({});
  const [verifyingModel, setVerifyingModel] = useState(false);
  const [saved, setSaved] = useState(false);
  // What was checked, and the routes that were set then.
  const [verified, setVerified] = useState<{
    routes: string;
    results: { title: string | null; result: ProviderTestResult }[];
  } | null>(null);

  // A project shows what applies in it; the user's settings show their own
  // values, not the ones the open project puts over them.
  const stored = agentDraft(
    scope === "project" ? settings?.agents : settings?.userAgents,
  );
  const agents = { ...stored, ...agentOverrides };
  const edits = Object.fromEntries(
    Object.entries(agentOverrides).filter(
      ([name, value]) => value !== stored[name as keyof AgentDraft],
    ),
  ) as Partial<AgentDraft>;
  const unsaved = Object.keys(edits).length > 0;
  useUnsavedEdits(unsaved, onUnsaved);
  const maxTokens = Number(agents.maxTokens);
  const maxTokensValid =
    /^\d+$/.test(agents.maxTokens.trim()) &&
    Number.isSafeInteger(maxTokens) &&
    maxTokens > 0;
  const savable = Boolean(agents.defaultModel.trim()) && maxTokensValid;

  const models = settings?.models ?? [];
  const connectionOptions = connections.catalog?.connections ?? [];
  const selectableConnections = connectionOptions.filter(
    (connection) =>
      connection.enabled &&
      connection.configured &&
      (connection.id === agents.defaultConnection ||
        !connection.local ||
        connection.explicit),
  );
  const defaultConnection = connectionForModel(
    connectionOptions,
    agents.defaultConnection,
    agents.defaultModel,
  );

  // A stored connection that cannot be picked any more stays visible, so the
  // row shows what is saved instead of the first option.
  const connectionChoices = (chosenId: string) => {
    const known = connectionOptions.find(({ id }) => id === chosenId);
    return (
      <>
        {chosenId && !selectableConnections.some(({ id }) => id === chosenId) ? (
          <option value={chosenId}>
            {known
              ? known.enabled
                ? // Also a removed one that is named like a template.
                  known.label + t("composer.model.credentialNeeded", " · credential needed")
                : t("settings.agentModel.connectionOff", "{{name}} · turned off", {
                    name: known.label,
                  })
              : connections.catalog
                ? t("settings.agentModel.connectionRemoved", "{{name}} · removed", {
                    name: chosenId,
                  })
                : chosenId}
          </option>
        ) : null}
        {selectableConnections.map((connection) => (
          <option value={connection.id} key={connection.id}>
            {connection.label}
          </option>
        ))}
      </>
    );
  };

  const updateAgents = (patch: Partial<AgentDraft>) => {
    setAgentOverrides((current) => ({ ...current, ...patch }));
    setVerified(null);
    setSaved(false);
  };

  const saveAgents = async (): Promise<boolean> => {
    if (!savable) return false;
    if (!unsaved) return true;
    const done = await onUpdate(agentPatch(edits), scope);
    if (done) {
      // What was typed while it was being saved is still to be saved.
      setAgentOverrides((current) =>
        Object.fromEntries(
          Object.entries(current).filter(
            ([name, value]) => value !== agents[name as keyof AgentDraft],
          ),
        ),
      );
    }
    setSaved(done);
    return done;
  };

  // Every route a Session or a workflow can take, as the service fills it in.
  const routes = [
    {
      route: t("settings.agentModel.routeDefault", "Agent model"),
      connection: agents.defaultConnection,
      model: agents.defaultModel.trim(),
    },
    {
      route: t("settings.agentModel.routePlanning", "Planning"),
      connection: agents.planningConnection || agents.defaultConnection,
      model: agents.planningModel.trim() || agents.defaultModel.trim(),
    },
    {
      route: t("settings.agentModel.routeImplementation", "Coding & implementation"),
      connection: agents.implementationConnection || agents.defaultConnection,
      model: agents.implementationModel.trim() || agents.defaultModel.trim(),
    },
  ].filter(
    (route, index, all) =>
      all.findIndex(
        (other) =>
          other.connection === route.connection && other.model === route.model,
      ) === index,
  );
  const reachable = routes.every(({ connection }) =>
    connection
      ? connectionOptions.some(
          ({ id, enabled, configured }) => id === connection && enabled && configured,
        )
      : defaultConnection !== null,
  );

  // A check says something about the values it was made with, and no others.
  const shownRoutes = JSON.stringify(routes);
  const shownRoutesRef = useRef(shownRoutes);
  useEffect(() => {
    shownRoutesRef.current = shownRoutes;
  });

  const verifications =
    verified && reachable && !unsaved && verified.routes === shownRoutes
      ? verified.results
      : [];

  const verifyModels = async () => {
    setVerifyingModel(true);
    setVerified(null);
    try {
      if (!(await saveAgents())) return;
      const results: { title: string | null; result: ProviderTestResult }[] = [];
      for (const { route, connection, model } of routes) {
        if (shownRoutesRef.current !== shownRoutes) return;
        const result = await connections.test(connection || null, model);
        results.push({ title: routes.length > 1 ? route : null, result });
        setVerified({ routes: shownRoutes, results: [...results] });
      }
    } catch {
      // The shared connection controller exposes the sanitized product error.
    } finally {
      setVerifyingModel(false);
    }
  };

  return (
    <section className={styles.settingGroup}>
      <h2>{t("settings.agentModel.title", "Agent model")}</h2>
      <p className={styles.note}>
        {t(
          "settings.agentModel.description",
          "New Sessions inherit this model. A Session can switch models later without losing its conversation history.",
        )}
      </p>
      {connections.catalog && !selectableConnections.length ? (
        <p className={styles.warningBlock}>
          {t(
            "settings.agentModel.connectFirst",
            "Connect a provider above before choosing an Agent model.",
          )}
        </p>
      ) : null}
      <div className={styles.formGrid}>
        <label>
          {t("settings.agentModel.connection", "Provider connection")}
          <select
            value={agents.defaultConnection}
            onChange={(event) =>
              updateAgents({
                defaultConnection: event.target.value,
                defaultModel: "",
              })
            }
          >
            <option value="">
              {t("settings.agentModel.chooseAutomatically", "Choose automatically")}
            </option>
            {connectionChoices(agents.defaultConnection)}
          </select>
        </label>
        <ModelField
          label={t("settings.agentModel.model", "Model")}
          connectionId={defaultConnection?.id ?? ""}
          value={agents.defaultModel}
          fallbackModels={models.map((model) => model.id)}
          connections={connections}
          onChange={(defaultModel) =>
            updateAgents({ defaultModel, defaultReasoningEffort: "" })
          }
        />
        <EffortField
          connectionId={defaultConnection?.id ?? ""}
          modelId={agents.defaultModel}
          value={agents.defaultReasoningEffort}
          connections={connections}
          onChange={(defaultReasoningEffort) =>
            updateAgents({ defaultReasoningEffort })
          }
        />
        <label>
          {t("settings.agentModel.maxTokens", "Max output tokens")}
          <input
            inputMode="numeric"
            value={agents.maxTokens}
            onChange={(event) => updateAgents({ maxTokens: event.target.value })}
            aria-invalid={!maxTokensValid}
          />
          {maxTokensValid ? null : (
            <small role="alert">
              {t(
                "settings.agentModel.maxTokensInvalid",
                "Enter a whole number above 0.",
              )}
            </small>
          )}
        </label>
      </div>
      <details className={styles.advancedSettings}>
        <summary>
          {t("settings.agentModel.advanced", "Different models for planning and coding")}
        </summary>
        <p>
          {t(
            "settings.agentModel.advancedNote",
            "Optional phase models inherit the Agent model when left empty. Paper2Code uses Planning first, then Coding & implementation. Ordinary Code Sessions without a Session override use Coding & implementation.",
          )}
        </p>
        <div className={styles.formGrid}>
          <label>
            {t("settings.agentModel.planningConnection", "Planning connection")}
            <select
              value={agents.planningConnection}
              onChange={(event) =>
                updateAgents({
                  planningConnection: event.target.value,
                  planningModel: "",
                })
              }
            >
              <option value="">
                {t("settings.agentModel.useAgentDefault", "Use Agent default")}
              </option>
              {connectionChoices(agents.planningConnection)}
            </select>
          </label>
          <ModelField
            label={t("settings.agentModel.planningModel", "Planning model")}
            connectionId={
              agents.planningConnection || defaultConnection?.id || ""
            }
            value={agents.planningModel}
            fallbackModels={models.map((model) => model.id)}
            connections={connections}
            inherited={agents.defaultModel.trim()}
            onChange={(planningModel) => updateAgents({ planningModel })}
          />
          <label>
            {t(
              "settings.agentModel.implementationConnection",
              "Coding & implementation connection",
            )}
            <select
              value={agents.implementationConnection}
              onChange={(event) =>
                updateAgents({
                  implementationConnection: event.target.value,
                  implementationModel: "",
                })
              }
            >
              <option value="">
                {t("settings.agentModel.useAgentDefault", "Use Agent default")}
              </option>
              {connectionChoices(agents.implementationConnection)}
            </select>
          </label>
          <ModelField
            label={t(
              "settings.agentModel.implementationModel",
              "Coding & implementation model",
            )}
            connectionId={
              agents.implementationConnection ||
              defaultConnection?.id ||
              ""
            }
            value={agents.implementationModel}
            fallbackModels={models.map((model) => model.id)}
            connections={connections}
            inherited={agents.defaultModel.trim()}
            onChange={(implementationModel) =>
              updateAgents({ implementationModel })
            }
          />
        </div>
      </details>
      {verifications.map(({ title, result }, index) => (
        <div className={styles.verificationBlock} key={index}>
          {title ? <h3>{title}</h3> : null}
          <ConnectionVerification result={result} />
        </div>
      ))}
      <footer className={styles.formActions}>
        <span>
          {t(
            "settings.agentModel.verificationNote",
            "Verification sends only a tiny “reply OK” request. No repository or Session content is included.",
          )}
        </span>
        <strong role="status">
          {unsaved
            ? t("settings.agentModel.unsaved", "Not saved yet")
            : saved
              ? t("settings.agentModel.saved", "Saved")
              : null}
        </strong>
        <button
          className={styles.secondaryButton}
          type="button"
          disabled={busy || !unsaved || !savable}
          onClick={() => void saveAgents()}
        >
          {t("settings.agentModel.save", "Save defaults")}
        </button>
        <button
          className={styles.primaryButton}
          type="button"
          disabled={busy || verifyingModel || !reachable || !savable}
          onClick={() => void verifyModels()}
        >
          {verifyingModel
            ? t("settings.agentModel.verifying", "Verifying…")
            : t("settings.agentModel.saveVerify", "Save and verify model")}
        </button>
      </footer>
    </section>
  );
}

interface ModelCatalogState {
  catalog: ModelCatalogResult | null;
  loading: boolean;
  failed: boolean;
}

/** Load one connection's model catalog, keyed so a late response for a
 * previously selected connection can never bleed into the current one. */
function useModelCatalog(
  connectionId: string,
  { catalog, models: listModels }: ConnectionCatalogController,
): ModelCatalogState {
  // An edit to the same connection may change its models.
  const saved = JSON.stringify(
    catalog?.connections.find(({ id }) => id === connectionId),
  );
  const [state, setState] = useState<{
    connectionId: string;
    catalog: ModelCatalogResult | null;
    failed: boolean;
  } | null>(null);

  useEffect(() => {
    if (!connectionId) return;
    let cancelled = false;
    void listModels(connectionId)
      .then((result) => {
        if (!cancelled) {
          setState({ connectionId, catalog: result, failed: false });
        }
      })
      .catch(() => {
        if (!cancelled) {
          setState({ connectionId, catalog: null, failed: true });
        }
      });
    return () => {
      cancelled = true;
    };
  }, [connectionId, listModels, saved]);

  return {
    catalog: state?.connectionId === connectionId ? state.catalog : null,
    loading: Boolean(connectionId && state?.connectionId !== connectionId),
    failed: state?.connectionId === connectionId ? state.failed : false,
  };
}

/**
 * Reasoning effort for the default route — the dsh pairing: effort belongs
 * to the MODEL, so the options are that model's published levels plus the
 * universal auto/off, and a model without published controls offers no
 * invented ladder.
 */
function EffortField({
  connectionId,
  modelId,
  value,
  connections,
  onChange,
}: {
  connectionId: string;
  modelId: string;
  value: string;
  connections: ConnectionCatalogController;
  onChange(value: string): void;
}) {
  const { t } = useTranslation();
  const { catalog } = useModelCatalog(connectionId, connections);
  const model = catalog?.models.find(
    (candidate) => candidate.id === modelId.trim(),
  );
  const reasoning = model?.reasoning ?? null;
  const efforts = reasoning?.supportedEfforts ?? [];
  const options = [
    {
      value: "",
      label: t("settings.effort.inherit", "Inherit provider default"),
    },
    { value: "auto", label: t("settings.effort.auto", "auto · model decides") },
    ...(reasoning?.mandatory
      ? []
      : [{ value: "none", label: t("settings.effort.none", "none · off") }]),
    ...efforts.map((effort) => ({ value: effort, label: effort })),
  ];
  // A stored value the catalog no longer advertises stays selectable so the
  // row shows the truth instead of silently blanking (advisory catalogs).
  if (value && !options.some((option) => option.value === value)) {
    options.push({
      value,
      label: t("settings.effort.notAdvertised", "{{value}} · not advertised", {
        value,
      }),
    });
  }
  return (
    <label>
      {t("settings.effort.label", "Reasoning effort")}
      <select
        aria-label={t("settings.effort.label", "Reasoning effort")}
        value={value}
        onChange={(event) => onChange(event.target.value)}
      >
        {options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
      <small>
        {model
          ? efforts.length
            ? t("settings.effort.published", "Published levels: {{levels}}", {
                levels: efforts.join(", "),
              })
            : t(
                "settings.effort.noLevels",
                "This model publishes no named effort levels.",
              )
          : t(
              "settings.effort.pickModel",
              "Pick a cataloged model to see its published levels.",
            )}
      </small>
    </label>
  );
}

function ModelField({
  label,
  connectionId,
  value,
  fallbackModels,
  connections,
  inherited,
  onChange,
}: {
  label: string;
  connectionId: string;
  value: string;
  fallbackModels: string[];
  connections: ConnectionCatalogController;
  /** The model an empty field stands for; without one it must be filled. */
  inherited?: string;
  onChange(value: string): void;
}) {
  const { t } = useTranslation();
  const listId = useId();
  const { catalog, loading, failed } = useModelCatalog(
    connectionId,
    connections,
  );
  const models =
    catalog?.connectionId === connectionId
      ? catalog.models.map((model) => model.id)
      : fallbackModels;
  return (
    <label>
      {label}
      <input
        list={listId}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        placeholder={
          inherited !== undefined
            ? inherited
              ? t("settings.modelField.useDefaultModel", "Use default · {{model}}", {
                  model: inherited,
                })
              : t("settings.modelField.useDefault", "Use default")
            : t("settings.modelField.modelId", "Provider model ID")
        }
      />
      <datalist id={listId}>
        {models.map((model) => (
          <option value={model} key={model} />
        ))}
      </datalist>
      <small>
        {loading
          ? t("settings.modelField.loading", "Loading models…")
          : failed
            ? t(
                "settings.modelField.unavailable",
                "Catalog unavailable · enter an exact model ID",
              )
            : catalog?.stale
              ? t(
                  "settings.modelField.stale",
                  "Using the last available model list",
                )
              : connectionId
                ? t("settings.modelField.available", {
                    count: models.length,
                    total: models.length,
                    defaultValue_one: "{{count}} model available · exact IDs are also accepted",
                    defaultValue_other: "{{count}} models available · exact IDs are also accepted",
                  })
                : t(
                    "settings.modelField.chooseConnection",
                    "Choose a connection to load its models",
                  )}
      </small>
    </label>
  );
}
