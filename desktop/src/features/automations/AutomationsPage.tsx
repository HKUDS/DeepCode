import { ChevronLeft, History, Pencil, RefreshCw, Trash2 } from "lucide-react";
import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import i18n, { type TFunction } from "i18next";

import type {
  Automation,
  AutomationRun,
  AutomationRunStatus,
  AutomationScheduleKind,
  Project,
  Thread,
} from "../../generated/app-server";
import { serviceText } from "../../app/serviceText";
import { changedFields, confirmDiscard, useUnsavedEdits } from "../../app/useUnsavedEdits";
import { Switch } from "../../components/Switch";
import { confirmAction } from "../../platform/confirmAction";
import type { ClientRuntime } from "../../rpc/contracts";
import styles from "../management/ManagementWorkspace.module.css";
import {
  automationIntervalInput,
  automationIntervalLabel,
  automationIntervalSeconds,
  type AutomationIntervalUnit,
} from "./automationInterval";
import { useAutomations } from "./useAutomations";

interface AutomationsPageProps {
  runtime: ClientRuntime;
  project: Project | null;
  onThreadCreated(thread: Thread): void;
  onOpenThread(threadId: string): void;
  onDirtyChange(dirty: boolean): void;
}

interface AutomationDraft {
  id: string | null;
  name: string;
  prompt: string;
  scheduleKind: AutomationScheduleKind;
  intervalValue: string;
  intervalUnit: AutomationIntervalUnit;
  enabled: boolean;
}

const emptyDraft: AutomationDraft = {
  id: null,
  name: "",
  prompt: "",
  scheduleKind: "manual",
  intervalValue: "1",
  intervalUnit: "hours",
  enabled: true,
};

// automationIntervalSeconds reports these in English; the page shows them.
const INTERVAL_ERROR_KEYS: Record<string, string> = {
  "Interval value must be a positive whole number.":
    "automations.interval.wholeNumber",
  "Interval is too large.": "automations.interval.tooLarge",
  "Interval must be at least 60 seconds.": "automations.interval.tooShort",
  "Interval must not exceed 366 days.": "automations.interval.tooLong",
};

/** A form as the service saves it. */
function savedFields(form: AutomationDraft) {
  const { intervalSeconds } = automationIntervalSeconds({
    value: form.intervalValue,
    unit: form.intervalUnit,
  });
  return {
    name: form.name.trim(),
    prompt: form.prompt.trim(),
    scheduleKind: form.scheduleKind,
    ...(form.scheduleKind === "interval" && intervalSeconds !== null
      ? { intervalSeconds }
      : {}),
    status:
      form.scheduleKind === "interval" && !form.enabled
        ? ("paused" as const)
        : ("enabled" as const),
  };
}

export function AutomationsPage({
  runtime,
  project,
  onThreadCreated,
  onOpenThread,
  onDirtyChange,
}: AutomationsPageProps) {
  const { t } = useTranslation();
  const [draft, setDraft] = useState<AutomationDraft | null>(null);
  // The form as it was opened: what differs from it is not saved.
  const [opened, setOpened] = useState<AutomationDraft | null>(null);
  const dirty =
    draft !== null && JSON.stringify(draft) !== JSON.stringify(opened);
  useUnsavedEdits(dirty, onDirtyChange);
  const [expandedRuns, setExpandedRuns] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const automations = useAutomations(
    runtime,
    project?.id ?? null,
    expandedRuns,
  );
  const canExecute = project?.trustState === "trusted";
  const latestRuns = useMemo(
    () =>
      new Map(
        (automations.inventory?.latestRuns ?? []).map((run) => [
          run.automationId,
          run,
        ]),
      ),
    [automations.inventory?.latestRuns],
  );

  const openForm = (form: AutomationDraft) => {
    setFormError(null);
    setOpened(form);
    setDraft(form);
  };

  const edit = (automation: Automation) => {
    const interval = automationIntervalInput(automation.intervalSeconds);
    openForm({
      id: automation.id,
      name: automation.name,
      prompt: automation.prompt,
      scheduleKind: automation.scheduleKind,
      intervalValue: interval.value,
      intervalUnit: interval.unit,
      enabled: automation.status === "enabled",
    });
  };

  const save = async () => {
    if (!draft || !project) return;
    setFormError(null);
    let intervalSeconds: number | undefined;
    if (draft.scheduleKind === "interval") {
      const interval = automationIntervalSeconds({
        value: draft.intervalValue,
        unit: draft.intervalUnit,
      });
      if (interval.error !== null) {
        const key = INTERVAL_ERROR_KEYS[interval.error];
        setFormError(key ? t(key, interval.error) : interval.error);
        return;
      }
      intervalSeconds = interval.intervalSeconds;
    }
    if (draft.id && opened) {
      const changes = changedFields(savedFields(opened), savedFields(draft));
      if (
        !Object.keys(changes).length ||
        (await automations.update({ automationId: draft.id, ...changes }))
      ) {
        setDraft(null);
      }
      return;
    }
    const created = await automations.create({
      name: draft.name.trim(),
      prompt: draft.prompt.trim(),
      scheduleKind: draft.scheduleKind,
      ...(intervalSeconds !== undefined ? { intervalSeconds } : {}),
      enabled: draft.scheduleKind !== "interval" || draft.enabled,
    });
    if (created) {
      onThreadCreated(created.thread);
      setDraft(null);
    }
  };

  const toggleRuns = async (automationId: string) => {
    if (expandedRuns === automationId) {
      setExpandedRuns(null);
      return;
    }
    setExpandedRuns(automationId);
    await automations.loadRuns(automationId);
  };

  const remove = async (automation: Automation) => {
    if (
      !(await confirmAction(
        latestRuns.get(automation.id)?.status === "blocked"
          ? t(
              "automations.removeBlockedConfirm",
              "Remove the automation “{{name}}”? Its last run is not finished and ends here. Its Goal Session and its history will be kept.",
              { name: automation.name },
            )
          : t(
              "automations.removeConfirm",
              "Remove the automation “{{name}}”? Its Goal Session and its history will be kept.",
              { name: automation.name },
            ),
        {
          confirmLabel: t("automations.removeAutomation", "Remove automation"),
        },
      ))
    ) {
      return;
    }
    if (await automations.remove(automation.id)) {
      if (draft?.id === automation.id) setDraft(null);
      if (expandedRuns === automation.id) setExpandedRuns(null);
    }
  };

  if (draft) {
    const leave = async () => {
      if (!dirty || (await confirmDiscard(t))) setDraft(null);
    };
    return (
      <section className={styles.page} aria-labelledby="automations-title">
        <button type="button" className={styles.back} onClick={() => void leave()}>
          <ChevronLeft size={15} aria-hidden="true" />
          {t("automations.title", "Automations")}
        </button>
        <header className={styles.pageHeader}>
          <div>
            <h1 id="automations-title">
              {draft.id
                ? t("automations.form.edit", "Edit automation")
                : t("automations.newAutomation", "New automation")}
            </h1>
            <p>
              {t(
                "automations.form.note",
                "Scheduled runs are coalesced after downtime and never queue behind an already active Goal Turn.",
              )}
            </p>
          </div>
        </header>
        <div className={styles.formGrid}>
          <label className={styles.wideField}>
            {t("automations.form.name", "Name")}
            <input
              autoFocus
              value={draft.name}
              onChange={(event) => setDraft({ ...draft, name: event.target.value })}
            />
          </label>
          <label className={styles.wideField}>
            {t("automations.form.prompt", "Goal prompt")}
            <textarea
              rows={6}
              value={draft.prompt}
              onChange={(event) => setDraft({ ...draft, prompt: event.target.value })}
              placeholder={t(
                "automations.form.promptPlaceholder",
                "Describe the recurring repository task and its verification criteria.",
              )}
            />
          </label>
          <label>
            {t("automations.form.schedule", "Schedule")}
            <select
              value={draft.scheduleKind}
              onChange={(event) =>
                setDraft({
                  ...draft,
                  scheduleKind: event.target.value as AutomationScheduleKind,
                })
              }
            >
              <option value="manual">
                {t("automations.manualOnly", "Manual only")}
              </option>
              <option value="interval">
                {t("automations.form.interval", "Recurring interval")}
              </option>
            </select>
          </label>
          {draft.scheduleKind === "interval" ? (
            <div className={styles.intervalFields}>
              <label>
                {t("automations.form.repeatEvery", "Repeat every")}
                <input
                  inputMode="numeric"
                  value={draft.intervalValue}
                  onChange={(event) =>
                    setDraft({ ...draft, intervalValue: event.target.value })
                  }
                />
              </label>
              <label>
                {t("automations.form.unit", "Unit")}
                <select
                  value={draft.intervalUnit}
                  onChange={(event) =>
                    setDraft({
                      ...draft,
                      intervalUnit: event.target.value as AutomationIntervalUnit,
                    })
                  }
                >
                  <option value="seconds">
                    {t("automations.form.seconds", "Seconds")}
                  </option>
                  <option value="minutes">
                    {t("automations.form.minutes", "Minutes")}
                  </option>
                  <option value="hours">
                    {t("automations.form.hours", "Hours")}
                  </option>
                </select>
              </label>
            </div>
          ) : null}
        </div>
        {(formError ?? automations.error) ? (
          <p className={styles.errorBanner}>{formError ?? automations.error}</p>
        ) : null}
        <footer className={styles.formActions}>
          <button type="button" onClick={() => setDraft(null)}>
            {t("automations.form.cancel", "Cancel")}
          </button>
          <button
            className={styles.primaryButton}
            type="button"
            disabled={
              automations.loading ||
              !canExecute ||
              !draft.name.trim() ||
              !draft.prompt.trim()
            }
            onClick={() => void save()}
          >
            {t("automations.form.save", "Save automation")}
          </button>
        </footer>
      </section>
    );
  }

  const list = automations.inventory?.automations ?? [];
  return (
    <section className={styles.page} aria-labelledby="automations-title">
      <header className={styles.pageHeader}>
        <div>
          <h1 id="automations-title">{t("automations.title", "Automations")}</h1>
          <p>
            {t(
              "automations.description",
              "Each automation owns one Goal Session and submits ordinary agent Turns through the same permissions, approvals, Hooks and Session lifecycle as interactive work.",
            )}{" "}
            {automations.inventory?.schedulerActive
              ? t(
                  "automations.schedulerActive",
                  "Scheduler active · scheduled work runs while a compatible DeepCode runtime is active",
                )
              : null}
          </p>
        </div>
        <div className={styles.headerActions}>
          <button
            className={styles.iconButton}
            type="button"
            disabled={!project || automations.loading}
            onClick={() => void automations.refresh()}
            aria-label={t("automations.refresh", "Refresh")}
            title={t("automations.refresh", "Refresh")}
          >
            <RefreshCw size={15} />
          </button>
          <button
            className={styles.primaryButton}
            type="button"
            disabled={!project || !canExecute}
            onClick={() => openForm(emptyDraft)}
          >
            {t("automations.newAutomation", "New automation")}
          </button>
        </div>
      </header>

      {!project ? (
        <div className={styles.emptyState}>
          <h2>
            {t(
              "automations.noProject",
              "Open a project to create an automation.",
            )}
          </h2>
          <p>
            {t(
              "automations.noProjectHint",
              "Automations are always fenced to one trusted local project.",
            )}
          </p>
        </div>
      ) : (
        <>
          {automations.inventory && !automations.inventory.schedulerActive ? (
            <p className={styles.warningBlock}>
              {t(
                "automations.schedulerUnavailable",
                "Scheduler unavailable · start a scheduler-enabled DeepCode runtime to run scheduled work",
              )}
            </p>
          ) : null}
          {!canExecute ? (
            <p className={styles.warningBlock}>
              {t(
                "automations.trustRequired",
                "Trust this project before creating or running unattended work.",
              )}
            </p>
          ) : null}
          {automations.error ? (
            <p className={styles.errorBanner}>{automations.error}</p>
          ) : null}

          <div className={styles.rows}>
            {list.map((automation) => {
              const latest = latestRuns.get(automation.id);
              const runPage = automations.runs[automation.id];
              const runHistory = runPage?.runs ?? [];
              const expanded = expandedRuns === automation.id;
              const unfinished = atWork(latest) || latest?.status === "blocked";
              return (
                <article className={styles.row} key={automation.id}>
                  <div>
                    <h3>
                      <button
                        type="button"
                        title={t("automations.openThread", "Open Session")}
                        onClick={() => onOpenThread(automation.threadId)}
                      >
                        {automation.name}
                      </button>
                    </h3>
                    <p>{automation.prompt}</p>
                    <p className={styles.facts}>
                      <span>{scheduleLabel(automation, t)}</span>
                      {automation.status === "paused" ? (
                        <span>{t("automations.paused", "Paused")}</span>
                      ) : automation.nextRunAt ? (
                        <span>
                          {t("automations.next", "Next {{time}}", {
                            time: dateLabel(automation.nextRunAt),
                          })}
                        </span>
                      ) : null}
                      <span data-status={latest?.status}>
                        {latest
                          ? t("automations.latest", "Last run {{status}}, {{time}}", {
                              status: runStatusLabel(latest.status, t),
                              time: dateLabel(latest.scheduledFor),
                            })
                          : t("automations.notRunYet", "Not run yet")}
                      </span>
                      {latest?.status === "blocked" || latest?.status === "waiting" ? (
                        <span>
                          <button
                            type="button"
                            onClick={() => onOpenThread(latest.threadId)}
                          >
                            {t("automations.needsYou", "It needs you, go to its Session")}
                          </button>
                        </span>
                      ) : null}
                    </p>
                  </div>
                  <div className={styles.headerActions}>
                    <button
                      className={styles.secondaryButton}
                      type="button"
                      title={
                        unfinished
                          ? t(
                              "automations.run.beforeOpen",
                              "The run before it is not finished",
                            )
                          : undefined
                      }
                      disabled={automations.loading || !canExecute || unfinished}
                      onClick={() => void automations.runNow(automation.id)}
                    >
                      {t("automations.runNow", "Run now")}
                    </button>
                    <button
                      className={styles.iconButton}
                      type="button"
                      aria-expanded={expanded}
                      aria-label={t("automations.runs", "Runs")}
                      title={t("automations.runs", "Runs")}
                      disabled={automations.loadingRunsFor === automation.id}
                      onClick={() => void toggleRuns(automation.id)}
                    >
                      <History size={15} />
                    </button>
                    <button
                      className={styles.iconButton}
                      type="button"
                      aria-label={t("automations.edit", "Edit")}
                      title={t("automations.edit", "Edit")}
                      onClick={() => edit(automation)}
                    >
                      <Pencil size={15} />
                    </button>
                    <button
                      className={styles.iconButton}
                      type="button"
                      aria-label={t("automations.remove", "Remove")}
                      title={
                        atWork(latest)
                          ? t(
                              "automations.removeAtWork",
                              "It is at work. Stop it first, or wait until it is done.",
                            )
                          : t("automations.remove", "Remove")
                      }
                      disabled={atWork(latest)}
                      onClick={() => void remove(automation)}
                    >
                      <Trash2 size={15} />
                    </button>
                    {automation.scheduleKind === "interval" ? (
                      <Switch
                        checked={automation.status === "enabled"}
                        label={t("automations.onSchedule", "Run {{name}} on schedule", {
                          name: automation.name,
                        })}
                        disabled={automations.loading}
                        onChange={(enabled) =>
                          void automations.update({
                            automationId: automation.id,
                            status: enabled ? "enabled" : "paused",
                          })
                        }
                      />
                    ) : null}
                  </div>
                  {expanded ? (
                    <ol className={styles.runList}>
                      {runHistory.map((run) => (
                        <li key={run.id}>
                          <span data-status={run.status}>
                            {runStatusLabel(run.status, t)}
                          </span>
                          <time>{dateLabel(run.scheduledFor)}</time>
                          <span>{runDetail(run, t)}</span>
                        </li>
                      ))}
                      {runHistory.length ? null : (
                        <li>{t("automations.noRuns", "No runs recorded yet.")}</li>
                      )}
                      {runPage?.hasMore ? (
                        <li>
                          <button
                            className={styles.secondaryButton}
                            type="button"
                            disabled={automations.loadingRunsFor === automation.id}
                            onClick={() =>
                              void automations.loadMoreRuns(automation.id)
                            }
                          >
                            {t("automations.loadMoreRuns", "Load more runs")}
                          </button>
                        </li>
                      ) : null}
                    </ol>
                  ) : null}
                </article>
              );
            })}
          </div>
          {!automations.loading && !list.length ? (
            <div className={styles.emptyState}>
              <p>
                {t("automations.empty", "No automations exist for this project.")}
              </p>
            </div>
          ) : null}
          {automations.inventory?.hasMore ? (
            <footer className={styles.formActions}>
              <span>
                {t(
                  "automations.showing",
                  "Showing {{shown}} automations. More are available.",
                  { shown: list.length },
                )}
              </span>
              <button
                type="button"
                disabled={automations.loadingMoreAutomations}
                onClick={() => void automations.loadMoreAutomations()}
              >
                {t("automations.loadMore", "Load more automations")}
              </button>
            </footer>
          ) : null}
        </>
      )}
    </section>
  );
}

// The service says these in English; the page shows them.
const RUN_DETAIL_KEYS: Record<string, string> = {
  "The run before it is not finished": "automations.run.beforeOpen",
  "Project is not trusted": "automations.run.untrusted",
  "The automation was removed": "automations.run.removed",
};

function runDetail({ detail }: AutomationRun, t: TFunction): string {
  const key = RUN_DETAIL_KEYS[detail];
  return key ? t(key, detail) : serviceText(detail);
}

/** A run's state in words. */
function runStatusLabel(status: AutomationRunStatus, t: TFunction): string {
  return t(`automations.run.${status}`, status);
}

function scheduleLabel(automation: Automation, t: TFunction): string {
  if (automation.scheduleKind === "manual") {
    return t("automations.manualGoal", "Manual Goal");
  }
  const { value, unit } = automationIntervalInput(automation.intervalSeconds);
  return t(
    `automations.every.${unit}`,
    `Every ${automationIntervalLabel(automation.intervalSeconds)}`,
    { value },
  );
}

function dateLabel(value: string): string {
  return new Date(value).toLocaleString(i18n.language, {
    month: "numeric",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

/** A blocked run is open too, but nothing of it runs until someone goes on. */
function atWork(run: AutomationRun | undefined): boolean {
  return run !== undefined && ["queued", "running", "waiting"].includes(run.status);
}
