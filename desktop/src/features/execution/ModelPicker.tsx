import {
  Check,
  ChevronDown,
  Cpu,
  RefreshCw,
  Search,
} from "lucide-react";
import { useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { useTranslation } from "react-i18next";

import type {
  CatalogModel,
  ModelCatalogResult,
  Project,
  SettingsSnapshot,
  Thread,
} from "../../generated/app-server";
import { isComposing } from "../../app/composing";
import { serviceText } from "../../app/serviceText";
import { Dialog } from "../../components/Dialog";
import type { ClientRuntime } from "../../rpc/contracts";
import {
  connectionForModel,
  useConnectionCatalog,
} from "../settings/useConnectionCatalog";
import { effortLabel } from "./effortLabel";
import styles from "./ModelPicker.module.css";

interface ModelPickerProps {
  runtime: ClientRuntime;
  project: Project | null;
  thread: Thread | null;
  settings: SettingsSnapshot | null;
  disabled: boolean;
  onOpenModelSettings(): void;
  onChange(
    connectionId: string | null,
    model: string | null,
    reasoningEffort: string | null,
    contextWindow: number | null,
  ): void;
}

export function ModelPicker({
  runtime,
  project,
  thread,
  settings,
  disabled,
  onOpenModelSettings,
  onChange,
}: ModelPickerProps) {
  const { t } = useTranslation();
  const rootRef = useRef<HTMLDivElement | null>(null);
  const searchRef = useRef<HTMLInputElement | null>(null);
  const listRef = useRef<HTMLDivElement | null>(null);
  const {
    catalog: connectionCatalog,
    models: listModels,
    reload: reloadConnections,
  } = useConnectionCatalog(runtime, project?.id ?? null);
  const [open, setOpen] = useState(false);
  const [connectionId, setConnectionId] = useState("");
  const [modelId, setModelId] = useState("");
  const [reasoningEffort, setReasoningEffort] = useState("auto");
  const [contextWindow, setContextWindow] = useState<number | null>(null);
  const [catalog, setCatalog] = useState<ModelCatalogResult | null>(null);
  const [refreshingModels, setRefreshingModels] = useState(false);
  const [modelFailure, setModelFailure] = useState<{
    connectionId: string;
    message: string;
  } | null>(null);
  const [query, setQuery] = useState("");
  const defaults = agentDefaults(settings);
  const effectiveModel = thread?.model ?? defaults.model;
  const chosenConnection = thread?.connectionId ?? defaults.connection ?? "";
  const effectiveConnection = connectionForModel(
    connectionCatalog?.connections ?? [],
    chosenConnection,
    effectiveModel ?? "",
  );
  const known = (id: string) =>
    connectionCatalog?.connections.some((connection) => connection.id === id);
  const selectedConnectionId =
    (known(connectionId) ? connectionId : effectiveConnection?.id) ?? "";
  const selectedModel = useMemo(
    () =>
      catalog?.connectionId === selectedConnectionId
        ? catalog.models.find((model) => model.id === modelId) ?? null
        : null,
    [catalog, modelId, selectedConnectionId],
  );
  const effortOptions = useMemo(
    () => reasoningOptions(selectedModel),
    [selectedModel],
  );
  const validReasoningEffort = effortOptions.includes(reasoningEffort)
    ? reasoningEffort
    : "auto";
  const effectiveEffort =
    thread?.reasoningEffort ?? defaults.reasoningEffort ?? "auto";
  const effectiveContextWindow = thread?.contextWindow ?? null;
  const contextOptions = useMemo(
    () =>
      contextWindowOptions(
        selectedModel?.contextWindow ?? null,
        contextWindow,
      ),
    [contextWindow, selectedModel?.contextWindow],
  );

  useEffect(() => {
    // A key saved on its own leaves the config file as it was, so nothing
    // announces it.
    if (open) void reloadConnections();
  }, [open, reloadConnections]);

  useEffect(() => {
    if (!open || !selectedConnectionId) return;
    let cancelled = false;
    void listModels(selectedConnectionId)
      .then((result) => {
        if (!cancelled) {
          setCatalog(result);
          setModelFailure(null);
        }
      })
      .catch((cause) => {
        if (!cancelled) {
          setModelFailure({
            connectionId: selectedConnectionId,
            message: cause instanceof Error ? cause.message : String(cause),
          });
        }
      });
    return () => {
      cancelled = true;
    };
  }, [listModels, open, selectedConnectionId]);

  const models = useMemo(() => {
    const normalized = query.trim().toLocaleLowerCase();
    return (
      catalog?.connectionId === selectedConnectionId ? catalog.models : []
    )
      .filter(
        (model) =>
          !normalized ||
          model.id.toLocaleLowerCase().includes(normalized) ||
          model.name.toLocaleLowerCase().includes(normalized),
      )
      .slice(0, 120);
  }, [catalog, query, selectedConnectionId]);
  const modelError =
    modelFailure?.connectionId === selectedConnectionId
      ? modelFailure.message
      : null;
  const loadingModels =
    refreshingModels ||
    Boolean(
      open &&
        selectedConnectionId &&
        catalog?.connectionId !== selectedConnectionId &&
        !modelError,
    );

  const effortText = (value: string) => effortLabel(value, t);

  // Each choice takes effect at once. A new model starts from its own
  // automatic thinking and context.
  const choose = (
    model: string,
    effort = "auto",
    context: number | null = null,
  ) => {
    if (!selectedConnectionId || !model) return;
    setModelId(model);
    setReasoningEffort(effort);
    setContextWindow(context);
    onChange(selectedConnectionId, model, effort, context);
  };
  const close = () => {
    setOpen(false);
    setQuery("");
  };
  const typedModel = query.trim();
  const pick = (model: CatalogModel) => {
    choose(model.id);
    // Stay for the thinking level where the model has any.
    if (reasoningOptions(model).length < 2) close();
  };
  const onListKeyDown = (event: KeyboardEvent<HTMLElement>) => {
    if (isComposing(event.nativeEvent)) return;
    const search = searchRef.current;
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      const stops = [
        search,
        ...(listRef.current?.querySelectorAll<HTMLElement>("button:enabled") ?? []),
      ];
      const step = event.key === "ArrowDown" ? 1 : stops.length - 1;
      const at = stops.findIndex((stop) => stop === document.activeElement);
      stops[(at + step) % stops.length]?.focus();
    } else if (event.key === "Enter" && event.target === search && typedModel) {
      event.preventDefault();
      const match = models.find((model) => model.id === typedModel) ?? models[0];
      if (match) {
        pick(match);
      } else if (selectedConnectionId && !loadingModels) {
        choose(typedModel);
        close();
      }
    }
  };

  const refresh = async () => {
    if (!selectedConnectionId) return;
    setRefreshingModels(true);
    setModelFailure(null);
    try {
      setCatalog(await listModels(selectedConnectionId, true));
    } catch (cause) {
      setModelFailure({
        connectionId: selectedConnectionId,
        message: cause instanceof Error ? cause.message : String(cause),
      });
    } finally {
      setRefreshingModels(false);
    }
  };

  return (
    <div className={styles.picker} ref={rootRef}>
      <button
        type="button"
        className={styles.trigger}
        onClick={() => {
          if (!open) {
            setConnectionId(effectiveConnection?.id ?? "");
            setModelId(effectiveModel ?? "");
            setReasoningEffort(effectiveEffort);
            setContextWindow(effectiveContextWindow);
          }
          setOpen((current) => !current);
        }}
        disabled={disabled}
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-label={t("composer.model.label", "Session model")}
        title={[
          t("composer.model.title", "Connection and model for this Session"),
          [
            effectiveConnection?.label ??
              (connectionCatalog && chosenConnection
                ? t("composer.model.removed", "{{name}} · removed", {
                    name: chosenConnection,
                  })
                : t("composer.model.automatic", "Automatic")),
            effortText(effectiveEffort),
            effectiveContextWindow
              ? t("composer.model.contextCap", "{{tokens}} context cap", {
                  tokens: formatTokens(effectiveContextWindow),
                })
              : t("composer.model.autoContext", "Auto context"),
          ].join(" · "),
        ].join("\n")}
      >
        <Cpu size={13} />
        <strong>
          {effectiveModel || t("composer.model.configured", "Configured model")}
        </strong>
        <em>{effortText(effectiveEffort)}</em>
        <ChevronDown size={12} />
      </button>

      {open ? (
        <Dialog
          as="section"
          className={styles.menu}
          data-popover=""
          label={t("composer.model.choose", "Choose connection and model")}
          dismissOnPressOutside={rootRef}
          onClose={close}
        >
          <header>
            <div>
              <strong>{t("composer.model.heading", "Run future Turns with")}</strong>
              <span>
                {t(
                  "composer.model.historyNote",
                  "History stays in this Session when the model changes.",
                )}
              </span>
            </div>
            <button
              type="button"
              onClick={() => void refresh()}
              disabled={!selectedConnectionId || loadingModels}
              aria-label={t("composer.model.refresh", "Refresh model catalog")}
            >
              <RefreshCw size={14} />
            </button>
          </header>

          <label className={styles.connectionField}>
            {t("composer.model.connection", "Connection")}
            <select
              value={selectedConnectionId}
              onChange={(event) => {
                setConnectionId(event.target.value);
                setModelId("");
                setReasoningEffort("auto");
                setContextWindow(null);
                setModelFailure(null);
                setQuery("");
              }}
            >
              <option value="">
                {t("composer.model.chooseConnection", "Choose a connection")}
              </option>
              {connectionCatalog?.connections.map((connection) => (
                <option
                  key={connection.id}
                  value={connection.id}
                  disabled={!connection.enabled}
                >
                  {connection.label}
                  {connection.configured
                    ? ""
                    : t("composer.model.credentialNeeded", " · credential needed")}
                </option>
              ))}
            </select>
          </label>

          <label className={styles.search} onKeyDown={onListKeyDown}>
            <Search size={14} />
            <span>{t("composer.model.search", "Search models")}</span>
            <input
              ref={searchRef}
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder={t("composer.model.searchPlaceholder", "Search model IDs")}
              autoFocus
            />
          </label>

          <div
            className={styles.models}
            role="listbox"
            ref={listRef}
            onKeyDown={onListKeyDown}
          >
            {models.map((model) => {
              const selected = model.id === modelId;
              return (
                <button
                  type="button"
                  role="option"
                  aria-selected={selected}
                  key={model.id}
                  onClick={() => pick(model)}
                >
                  <span>
                    <strong>{model.name}</strong>
                    {model.name === model.id ? null : <code>{model.id}</code>}
                  </span>
                  <small>
                    {t("composer.model.contextSize", "{{tokens}} context", {
                      tokens: formatTokens(model.contextWindow),
                    })}
                    {model.reasoning
                      ? t("composer.model.thinkingTag", " · Thinking")
                      : ""}
                    {model.inputModalities?.some((kind) => kind === "image")
                      ? t("composer.model.picturesTag", " · Images")
                      : ""}
                    {selected ? <Check size={12} /> : null}
                  </small>
                </button>
              );
            })}
            {typedModel && !models.some((model) => model.id === typedModel) ? (
              <button
                type="button"
                role="option"
                aria-selected={false}
                disabled={!selectedConnectionId}
                onClick={() => {
                  choose(typedModel);
                  close();
                }}
              >
                <span>
                  <strong>
                    {t("composer.model.useTyped", "Use “{{model}}”", { model: typedModel })}
                  </strong>
                </span>
              </button>
            ) : null}
            {loadingModels ? (
              <p>{t("composer.model.loading", "Loading model catalog…")}</p>
            ) : null}
            {!loadingModels && !models.length && (modelError || catalog?.error || !typedModel) ? (
              <p>
                {modelError ??
                  (catalog?.error
                    ? serviceText(catalog.error)
                    : t(
                        "composer.model.noMatches",
                        "This connection lists no models. Type an exact model ID above.",
                      ))}
              </p>
            ) : null}
          </div>

          {effortOptions.length > 1 ? (
            <section
              className={styles.effort}
              aria-label={t("composer.model.effort", "Thinking effort")}
            >
              <div>
                <strong>{t("composer.model.thinking", "Thinking")}</strong>
                <span>
                  {t(
                    "composer.model.effortApplies",
                    "Applied to future Turns in this Session.",
                  )}
                </span>
              </div>
              <div
                role="radiogroup"
                aria-label={t("composer.model.effortLevel", "Thinking effort level")}
              >
                {effortOptions.map((effort) => (
                  <button
                    type="button"
                    role="radio"
                    aria-checked={validReasoningEffort === effort}
                    key={effort}
                    onClick={() => choose(modelId, effort, contextWindow)}
                  >
                    {effortText(effort)}
                  </button>
                ))}
              </div>
            </section>
          ) : null}

          {selectedModel ? (
            <section
              className={styles.context}
              aria-label={t("composer.model.contextWindow", "Context window")}
            >
              <div>
                <strong>{t("composer.model.context", "Context")}</strong>
                <span>
                  {t(
                    "composer.model.contextNote",
                    "Cap future Turns below the model's published window. Lower caps compact history sooner.",
                  )}
                </span>
              </div>
              <select
                aria-label={t("composer.model.contextWindowCap", "Context window cap")}
                value={contextWindow ?? ""}
                onChange={(event) =>
                  choose(
                    modelId,
                    validReasoningEffort,
                    event.target.value ? Number(event.target.value) : null,
                  )
                }
              >
                <option value="">
                  {t("composer.model.automatic", "Automatic")}
                  {` · ${formatTokens(selectedModel.contextWindow)}`}
                </option>
                {contextOptions.map((value) => (
                  <option key={value} value={value}>
                    {formatTokens(value)}
                  </option>
                ))}
              </select>
            </section>
          ) : null}

          <footer>
            <button
              type="button"
              onClick={() => {
                onChange(null, null, null, null);
                close();
              }}
            >
              {t("composer.model.useDefaults", "Use defaults")}
            </button>
          </footer>
          <button
            type="button"
            className={styles.settings}
            onClick={() => {
              close();
              onOpenModelSettings();
            }}
          >
            {t("composer.model.settings", "Manage providers…")}
          </button>
        </Dialog>
      ) : null}
    </div>
  );
}

function agentDefaults(
  settings: SettingsSnapshot | null,
): {
  connection: string | null;
  model: string | null;
  reasoningEffort: string | null;
} {
  // A Session's Turns run on the coding settings, each of them standing in
  // for the default of the same name (DeepCodeConfig.resolve_phase).
  const first = (...names: string[]): string | null => {
    for (const phase of ["implementation", "defaults"]) {
      const section = settings?.agents[phase];
      if (typeof section !== "object" || section === null || Array.isArray(section))
        continue;
      for (const name of names) {
        const value = section[name];
        if (typeof value === "string" && value) return value;
      }
    }
    return null;
  };
  const provider = first("provider");
  return {
    connection: first("connection") ?? (provider === "auto" ? null : provider),
    model: first("model"),
    reasoningEffort: first("reasoningEffort", "reasoning_effort"),
  };
}

/** The efforts a model offers: always "auto", then "none" when it may skip. */
function reasoningOptions(model: CatalogModel | null): string[] {
  const capabilities = model?.reasoning;
  if (!capabilities) return ["auto"];
  return [
    "auto",
    ...(capabilities.mandatory ? [] : ["none"]),
    ...capabilities.supportedEfforts,
  ];
}

function formatTokens(value: number): string {
  if (value >= 1_000_000) return `${(value / 1_000_000).toFixed(1)}M`;
  if (value >= 1_000) return `${Math.round(value / 1_000)}K`;
  return String(value);
}

function contextWindowOptions(
  published: number | null,
  current: number | null,
): number[] {
  if (!published) return [];
  const options = [32_000, 64_000, 128_000, 256_000, 512_000, 1_000_000].filter(
    (value) => value < published,
  );
  if (current && current <= published) options.push(current);
  return [...new Set(options)].sort((left, right) => left - right);
}
