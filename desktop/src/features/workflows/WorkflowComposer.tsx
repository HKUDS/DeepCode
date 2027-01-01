import type { TFunction } from "i18next";
import { FileText } from "lucide-react";
import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import { useDraftText } from "../../app/draftStorage";
import { serviceText } from "../../app/serviceText";
import type {
  JsonObject,
  WorkflowRun,
  WorkflowStartParams,
} from "../../generated/app-server";
import { attachmentErrorText } from "../execution/attachmentErrorText";
import { fileName } from "../execution/contextFiles";
import { workflowStageText } from "../execution/itemPresentation";
import styles from "./WorkflowComposer.module.css";

type SourceType = WorkflowStartParams["sourceType"];

interface WorkflowComposerProps {
  threadId: string;
  /** The source can be written; starting also needs `enabled`. */
  editable: boolean;
  enabled: boolean;
  busy: boolean;
  workflow: WorkflowRun | null;
  disabledReason: string | null;
  onPickFile(): Promise<string | null>;
  onStart(
    sourceType: SourceType,
    source: string,
    options: NonNullable<WorkflowStartParams["options"]>,
  ): Promise<void>;
  onRetry(workflowRunId: string): Promise<void>;
  onRespond(
    workflowRunId: string,
    interactionId: string,
    action: "approve" | "modify" | "cancel",
    feedback?: string,
  ): Promise<void>;
  onInterrupt(): void;
}

const sourceLabels: Array<[SourceType, string]> = [
  ["local", "File"],
  ["url", "Link"],
  ["repository", "Repository"],
  ["requirement", "In your words"],
];

export function WorkflowComposer({
  threadId,
  editable,
  enabled,
  busy,
  workflow,
  disabledReason,
  onPickFile,
  onStart,
  onRetry,
  onRespond,
  onInterrupt,
}: WorkflowComposerProps) {
  const { t } = useTranslation();
  const draftKey = `deepcode.desktop.paper.${threadId}`;
  const [storedType, setSourceType] = useDraftText(`${draftKey}.type`);
  const sourceType =
    sourceLabels.find(([value]) => value === storedType)?.[0] ?? "local";
  // Each kind of source keeps its own text; ".source" once held them all.
  const [source, setSource] = {
    local: useDraftText(`${draftKey}.source.local`),
    url: useDraftText(`${draftKey}.source.url`),
    repository: useDraftText(`${draftKey}.source.repository`),
    requirement: useDraftText(`${draftKey}.source`),
  }[sourceType];
  const [enableIndexing, setEnableIndexing] = useState(false);
  const [planReview, setPlanReview] = useState(true);
  const [feedback, setFeedback] = useDraftText(`${draftKey}.feedback`);
  const [fileError, setFileError] = useState<string | null>(null);
  const active =
    workflow && ["queued", "running", "waiting"].includes(workflow.status);
  const interaction = useMemo(
    () => workflowInteraction(workflow, t),
    [t, workflow],
  );
  const progress = workflow?.progressTotal
    ? Math.round((workflow.progressCurrent / workflow.progressTotal) * 100)
    : 0;

  const sourceLabel = t(
    `workflow.source.${sourceType}`,
    sourceLabels.find(([value]) => value === sourceType)?.[1] ?? "",
  );
  const note = active ? null : (disabledReason ?? terminalSummary(workflow, t));

  const chooseFile = async () => {
    setFileError(null);
    try {
      const path = await onPickFile();
      if (path) setSource(path);
    } catch (error) {
      setFileError(attachmentErrorText(error, t));
    }
  };

  const start = async () => {
    const value = source.trim();
    if (!value || !enabled || busy || active) return;
    setFileError(null);
    await onStart(sourceType, value, { enableIndexing, planReview });
  };

  const respond = async (action: "approve" | "modify" | "cancel") => {
    if (!workflow || !interaction) return;
    await onRespond(workflow.id, interaction.id, action, feedback);
    if (action !== "modify") setFeedback("");
  };

  return (
    <footer className={styles.region} data-composer="">
      {fileError ? (
        <p className={styles.note} role="alert">
          {fileError}
        </p>
      ) : null}
      {active ? (
        <section className={styles.console} aria-live="polite">
          <div className={styles.consoleHead}>
            <strong>
              {interaction
                ? interaction.title
                : (workflowStageText(workflow.currentStage, t) ??
                  t("workflow.stage.preparing", "Get ready"))}
            </strong>
            {workflow.attempt > 1 ? (
              <span>
                {t("workflow.attempt", "Attempt {{attempt}}", {
                  attempt: workflow.attempt,
                })}
              </span>
            ) : null}
            <span className={styles.percent}>{progress}%</span>
          </div>
          <div
            className={styles.progress}
            aria-label={t("workflow.progress", "{{progress}}% complete", {
              progress,
            })}
          >
            <span style={{ width: `${progress}%` }} />
          </div>
          {interaction ? (
            <div className={styles.review}>
              <p>{interaction.description}</p>
              {interaction.planPreview ? (
                <pre>{interaction.planPreview}</pre>
              ) : null}
              <textarea
                value={feedback}
                onChange={(event) => setFeedback(event.target.value)}
                placeholder={t(
                  "workflow.feedbackPlaceholder",
                  "What should change? Leave empty to go ahead.",
                )}
                aria-label={t("workflow.feedback", "Changes to the plan")}
                rows={2}
              />
              <div className={styles.reviewActions}>
                <button type="button" onClick={() => void respond("cancel")}>
                  {t("workflow.cancelRun", "Cancel run")}
                </button>
                <button
                  type="button"
                  disabled={!feedback.trim() || busy}
                  onClick={() => void respond("modify")}
                >
                  {t("workflow.requestChanges", "Request changes")}
                </button>
                <button
                  className={styles.primary}
                  type="button"
                  disabled={busy}
                  onClick={() => void respond("approve")}
                >
                  {t("workflow.approve", "Approve & continue")}
                </button>
              </div>
            </div>
          ) : (
            <div className={styles.runningRow}>
              <span>
                {t(
                  "workflow.durable",
                  "Quitting DeepCode stops the run; you can retry it here.",
                )}
              </span>
              <button
                className={styles.danger}
                type="button"
                onClick={onInterrupt}
              >
                {t("workflow.stop", "Stop")}
              </button>
            </div>
          )}
        </section>
      ) : (
        <form
          className={styles.composer}
          onSubmit={(event) => {
            event.preventDefault();
            void start();
          }}
        >
          <div
            className={styles.sourceTabs}
            role="tablist"
            aria-label={t("workflow.inputSource", "Input source")}
          >
            {sourceLabels.map(([value, label]) => (
              <button
                key={value}
                type="button"
                role="tab"
                aria-selected={sourceType === value}
                onClick={() => {
                  setSourceType(value);
                  setFileError(null);
                }}
              >
                {t(`workflow.source.${value}`, label)}
              </button>
            ))}
          </div>
          <div className={styles.inputRow}>
            {sourceType === "requirement" ? (
              <textarea
                value={source}
                onChange={(event) => setSource(event.target.value)}
                placeholder={t(
                  "workflow.requirementPlaceholder",
                  "What should it do, and how will you know it works?",
                )}
                rows={1}
                aria-label={sourceLabel}
                disabled={!editable}
              />
            ) : sourceType === "local" ? (
              <button
                type="button"
                className={styles.file}
                title={source || undefined}
                data-chosen={Boolean(source)}
                onClick={() => void chooseFile()}
                disabled={!enabled}
              >
                <FileText size={16} aria-hidden="true" />
                <span>
                  {source
                    ? fileName(source)
                    : t(
                        "workflow.documentPlaceholder",
                        "Choose a PDF, Markdown, DOCX, HTML or text file",
                      )}
                </span>
              </button>
            ) : (
              <input
                value={source}
                onChange={(event) => setSource(event.target.value)}
                placeholder={
                  sourceType === "url"
                    ? "https://arxiv.org/abs/…"
                    : "https://github.com/owner/repository"
                }
                aria-label={sourceLabel}
                disabled={!editable}
              />
            )}
          </div>
          <div className={styles.toolbar}>
            <div className={styles.options}>
              <label>
                <input
                  type="checkbox"
                  checked={planReview}
                  onChange={(event) => setPlanReview(event.target.checked)}
                />
                {t("workflow.reviewPlan", "Show me the plan first")}
              </label>
              <label>
                <input
                  type="checkbox"
                  checked={enableIndexing}
                  onChange={(event) => setEnableIndexing(event.target.checked)}
                />
                {t("workflow.referenceIndexing", "Study the code it cites (slower)")}
              </label>
            </div>
            <div className={styles.submit}>
              {workflow?.status === "failed" ||
              workflow?.status === "cancelled" ? (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void onRetry(workflow.id)}
                >
                  {t("workflow.retry", "Retry the last run")}
                </button>
              ) : null}
              <button
                className={styles.primary}
                type="submit"
                disabled={!enabled || busy || !source.trim()}
              >
                {t("workflow.start", "Start")}
              </button>
            </div>
          </div>
        </form>
      )}
      {note ? <p className={styles.note}>{note}</p> : null}
      {active ? null : (
        <p className={styles.note}>
          {t(
            "workflow.noAsking",
            "A run writes files and runs commands in this project without asking each time.",
          )}
        </p>
      )}
    </footer>
  );
}

interface InteractionView {
  id: string;
  title: string;
  description: string;
  planPreview: string | null;
}

function workflowInteraction(
  workflow: WorkflowRun | null,
  t: TFunction,
): InteractionView | null {
  if (!workflow || workflow.status !== "waiting") return null;
  const interaction = recordValue(workflow.checkpoint.interaction);
  if (!interaction || typeof interaction.id !== "string") return null;
  const request = recordValue(interaction.request) ?? ({} as JsonObject);
  const data = recordValue(request.data);
  const lastError = stringValue(data?.last_error);
  // The plan review speaks the interface's language; anything else, its own.
  const review = request.interaction_type === "plan_review";
  return {
    id: interaction.id,
    title:
      (review ? null : stringValue(request.title)) ??
      t("workflow.interaction.title", "Review the plan"),
    description: [
      (review ? null : stringValue(request.description)) ??
        t(
          "workflow.interaction.description",
          "No code is written until you approve it.",
        ),
      review && lastError ? serviceText(lastError) : null,
    ]
      .filter(Boolean)
      .join(" "),
    planPreview: stringValue(data?.plan_preview),
  };
}

function recordValue(value: unknown): JsonObject | null {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? (value as JsonObject)
    : null;
}

function stringValue(value: unknown): string | null {
  return typeof value === "string" && value.trim() ? value : null;
}

function terminalSummary(
  workflow: WorkflowRun | null,
  t: TFunction,
): string | null {
  if (!workflow) return null;
  if (workflow.status === "completed")
    return t("workflow.summary.completed", "The last run finished and its tests passed.");
  return (
    (workflow.errorMessage && serviceText(workflow.errorMessage)) ||
    t("workflow.summary.retryable", "The last run can be picked up where it stopped.")
  );
}
