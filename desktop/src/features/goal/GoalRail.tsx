import {
  Check,
  ChevronDown,
  ChevronUp,
  Pause,
  Play,
  Sparkles,
  Target,
  Trash2,
  X,
} from "lucide-react";
import {
  useId,
  useImperativeHandle,
  useMemo,
  useState,
  type Ref,
  type RefObject,
} from "react";
import { createPortal } from "react-dom";
import i18n from "i18next";
import { useTranslation } from "react-i18next";

import { Dialog } from "../../components/Dialog";
import { confirmAction } from "../../platform/confirmAction";
import type {
  Goal,
  GoalCheck,
  GoalOutcome,
  GoalReview,
  SkillInfo,
  Turn,
} from "../../generated/app-server";
import type { GoalDefinitionInput } from "../../app/useWorkspaceController";
import {
  deriveGoalPresentation,
  goalStatusLabel,
  outcomeReason,
  reviewResultLabel,
} from "./goalPresentation";
import { skillOriginLabel } from "../extensions/skillPresentation";
import { GoalOutcomeView } from "./GoalOutcomeView";
import {
  GoalCheckProposal,
  GoalConfirmedChecks,
  GoalReviewView,
} from "./GoalChecksView";
import styles from "./GoalRail.module.css";

/** Lets the message box's menu open the editor for a new Goal. */
export interface GoalRailHandle {
  /** Open the form, with `objective` written in it if there is one. */
  openEditor(objective?: string): void;
}

interface GoalRailProps {
  ref?: Ref<GoalRailHandle>;
  /** Where focus goes when the editor opened from there closes. */
  openerRef?: RefObject<HTMLButtonElement | null>;
  goal: Goal | null;
  outcome: GoalOutcome | null;
  /** Completion checks of this Goal, oldest first. */
  reviews?: readonly GoalReview[];
  turns: readonly Turn[];
  enabled: boolean;
  busy: boolean;
  skills: SkillInfo[];
  onSet(input: GoalDefinitionInput): Promise<boolean>;
  onPause(): Promise<void>;
  onResume(): Promise<void>;
  onContinue(): Promise<void>;
  onClear(): Promise<void>;
  onConfirmChecks?(checks: GoalCheck[]): Promise<void>;
  onDismissChecks?(): Promise<void>;
  onSelectEvidence(itemId: string): void;
}

const MAX_GOAL_SKILLS = 8;
// GOAL_OBJECTIVE_INPUT_MAX_CHARS in core/domain/thread_goal.py.
const MAX_OBJECTIVE_LENGTH = 4000;

/** The limits as the form shows them. */
const budgetText = (goal: Goal) => (goal.tokenBudget ? String(goal.tokenBudget) : "");
const minutesText = (goal: Goal) =>
  goal.timeBudgetSeconds ? String(Math.ceil(goal.timeBudgetSeconds / 60)) : "";

export function GoalRail({
  ref,
  openerRef,
  goal,
  outcome,
  reviews = [],
  turns,
  enabled,
  busy,
  skills,
  onSet,
  onPause,
  onResume,
  onContinue,
  onClear,
  onConfirmChecks,
  onDismissChecks,
  onSelectEvidence,
}: GoalRailProps) {
  const [editorOpen, setEditorOpen] = useState(false);
  const editorTitleId = useId();
  const [resumeAfterSave, setResumeAfterSave] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [objective, setObjective] = useState("");
  const [tokenBudget, setTokenBudget] = useState("");
  const [timeLimitMinutes, setTimeLimitMinutes] = useState("");
  const [skillIds, setSkillIds] = useState<string[]>([]);
  const { t } = useTranslation();
  const selectableSkills = useMemo(
    () => skills.filter((skill) => skill.selectable && skill.enabled),
    [skills],
  );
  const presentation = useMemo(
    () => (goal ? deriveGoalPresentation(goal, turns, outcome) : null),
    [goal, outcome, turns],
  );

  const latestReview = reviews.length ? reviews[reviews.length - 1] : null;
  // A service from before checklists sends Goals without them.
  const proposedChecks = goal?.proposedChecks ?? [];
  const confirmedChecks = goal?.checks ?? [];

  const openEditor = (resume = false, written = "") => {
    setResumeAfterSave(resume);
    if (goal) {
      setObjective(goal.objective);
      setTokenBudget(budgetText(goal));
      setTimeLimitMinutes(minutesText(goal));
      setSkillIds([...goal.skillIds]);
    }
    // A new Goal's form still holds what was typed and not started.
    if (written) setObjective(written);
    setEditorOpen(true);
  };
  /** After a save or Cancel: the next form starts empty. */
  const finishEditing = () => {
    setEditorOpen(false);
    setObjective("");
    setTokenBudget("");
    setTimeLimitMinutes("");
    setSkillIds([]);
  };
  /** Escape and X never lose what was typed without a question. */
  const dismissEditor = async () => {
    if (!goal) {
      setEditorOpen(false);
      return;
    }
    if (
      (objective === goal.objective &&
        tokenBudget === budgetText(goal) &&
        timeLimitMinutes === minutesText(goal) &&
        skillIds.join() === goal.skillIds.join()) ||
      (await confirmAction(
        t("goal.discardConfirm", "Discard what you changed in this Goal?"),
        {
          confirmLabel: t("goal.discard", "Discard"),
          cancelLabel: t("goal.cancel", "Cancel"),
        },
      ))
    ) {
      finishEditing();
    }
  };
  useImperativeHandle(ref, () => ({
    openEditor: (objective) => openEditor(false, objective),
  }));

  const submit = async () => {
    const cleanObjective = objective.trim();
    if (!cleanObjective || busy || !enabled) return;
    const parsedBudget = tokenBudget.trim()
      ? Number.parseInt(tokenBudget.trim(), 10)
      : null;
    if (parsedBudget !== null && (!Number.isSafeInteger(parsedBudget) || parsedBudget < 1)) {
      return;
    }
    const parsedMinutes = timeLimitMinutes.trim()
      ? Number.parseInt(timeLimitMinutes.trim(), 10)
      : null;
    if (
      parsedMinutes !== null &&
      (!Number.isSafeInteger(parsedMinutes) || parsedMinutes < 1)
    ) {
      return;
    }
    const timeBudgetSeconds = parsedMinutes === null ? null : parsedMinutes * 60;
    const shownMinutes = goal?.timeBudgetSeconds
      ? Math.ceil(goal.timeBudgetSeconds / 60)
      : null;
    const saved = await onSet({
      objective: cleanObjective,
      tokenBudget: parsedBudget,
      // Sent only when changed: a limit the user left alone stays exact, and
      // a service from before time limits is never sent the field.
      ...(parsedMinutes !== shownMinutes ? { timeBudgetSeconds } : {}),
      skillIds,
      resume: resumeAfterSave,
    });
    if (!saved) return;
    finishEditing();
    setExpanded(false);
  };

  return (
    <>
      {goal ? (
        <section
          className={styles.rail}
          data-status={presentation?.status}
          aria-label={t("goal.sessionGoal", "Session Goal")}
        >
          <button
            className={styles.summary}
            type="button"
            onClick={() => setExpanded((value) => !value)}
            aria-expanded={expanded}
          >
            <span className={styles.statusMark}>
              <Target size={12} />
            </span>
            <span className={styles.summaryText}>
              <strong>{goal.objective}</strong>
              <small>
                <span>{presentation ? goalStatusLabel(presentation.status, t) : null}</span>
                <i>·</i>
                {t("goal.turnCount", {
                  count: presentation?.linkedTurnCount ?? 0,
                  defaultValue_one: "{{count}} Turn",
                  defaultValue_other: "{{count}} Turns",
                })}
                {goal.tokensUsed > 0 ? (
                  <>
                    <i>·</i>
                    {compactNumber(goal.tokensUsed)} {t("goal.tokens", "tokens")}
                  </>
                ) : null}
                {latestReview ? (
                  <>
                    <i>·</i>
                    <span data-review={latestReview.result}>
                      {reviewResultLabel(latestReview, t)}
                    </span>
                  </>
                ) : null}
              </small>
              {outcome && presentation?.status === "stopped" && !expanded ? (
                <small className={styles.stopReason} title={outcomeReason(outcome, t)}>
                  {outcomeReason(outcome, t)}
                </small>
              ) : null}
            </span>
            {goal.tokenBudget ? (
              <progress
                max={goal.tokenBudget}
                value={Math.min(goal.tokensUsed, goal.tokenBudget)}
                aria-label={t("goal.tokenProgress", "{{used}} of {{budget}} Goal tokens", {
                  used: goal.tokensUsed,
                  budget: goal.tokenBudget,
                })}
              />
            ) : (
              <span />
            )}
            {expanded ? <ChevronDown size={14} /> : <ChevronUp size={14} />}
          </button>
          <div className={styles.actions}>
            {goal.status === "active" ? (
              <>
                {presentation?.status === "readyToContinue" ? (
                  <button
                    type="button"
                    onClick={() => void onContinue()}
                    disabled={!enabled || busy}
                  >
                    <Play size={12} />
                    {t("goal.continue", "Continue")}
                  </button>
                ) : null}
                <button
                  type="button"
                  onClick={() => openEditor()}
                  disabled={!enabled || busy}
                >
                  {t("goal.editGoal", "Edit Goal")}
                </button>
                <button
                  type="button"
                  onClick={() => void onPause()}
                  disabled={busy}
                  title={t("goal.pauseTooltip", "Pause automatic continuation; the current Turn is not interrupted")}
                >
                  <Pause size={12} />
                  {t("goal.pause", "Pause")}
                </button>
              </>
            ) : goal.status === "complete" || goal.status === "budget_limited" ? (
              <button
                type="button"
                onClick={() => openEditor(true)}
                disabled={!enabled || busy}
              >
                {goal.status === "complete"
                  ? t("goal.editReopen", "Edit & reopen")
                  : t("goal.raiseLimit", "Raise the limit")}
              </button>
            ) : (
              <>
                <button
                  type="button"
                  onClick={() => void onResume()}
                  disabled={!enabled || busy}
                >
                  <Play size={12} />
                  {t("goal.resume", "Resume")}
                </button>
                <button
                  type="button"
                  onClick={() => openEditor()}
                  disabled={!enabled || busy}
                >
                  {t("goal.edit", "Edit")}
                </button>
              </>
            )}
          </div>
          {/* A complete Goal runs no checks; reopened, it offers them again. */}
          {goal.status !== "complete" &&
          proposedChecks.length &&
          onConfirmChecks &&
          onDismissChecks ? (
            <GoalCheckProposal
              checks={proposedChecks}
              busy={busy}
              onConfirm={() => void onConfirmChecks([...proposedChecks])}
              onDismiss={() => void onDismissChecks()}
            />
          ) : null}
          {expanded ? (
            <div className={styles.details}>
              <p>
                {goal.timeUsedSeconds > 0
                  ? t("goal.activeTime", "{{duration}} active time", { duration: formatDuration(goal.timeUsedSeconds) })
                  : t("goal.noUsage", "No completed Goal Turn usage yet")}
                {goal.tokenBudget
                  ? ` · ${t("goal.tokenBudgetLabel", "{{budget}} token budget", { budget: compactNumber(goal.tokenBudget) })}`
                  : ""}
                {goal.timeBudgetSeconds
                  ? ` · ${t("goal.timeLimitLabel", "{{duration}} time limit", { duration: formatDuration(goal.timeBudgetSeconds) })}`
                  : ""}
              </p>
              {/* First what the check found: the outcome's own Turn says it too. */}
              <GoalReviewView reviews={reviews} />
              {outcome ? (
                <section className={styles.outcome} aria-label={t("goal.outcome", "Goal outcome")}>
                  <GoalOutcomeView outcome={outcome} onSelectEvidence={onSelectEvidence} />
                </section>
              ) : null}
              {confirmedChecks.length && onConfirmChecks ? (
                <GoalConfirmedChecks
                  checks={confirmedChecks}
                  busy={busy}
                  onRemove={() => {
                    void (async () => {
                      if (
                        await confirmAction(
                          t(
                            "goal.checks.removeConfirm",
                            "Remove this Goal's checks? DeepCode stops running them when the Goal is claimed complete.",
                          ),
                          {
                            confirmLabel: t("goal.checks.remove", "Remove checks"),
                            cancelLabel: t("goal.cancel", "Cancel"),
                          },
                        )
                      ) {
                        await onConfirmChecks([]);
                      }
                    })();
                  }}
                />
              ) : null}
              {goal.skillIds.length ? (
                <ul>
                  {goal.skillIds.map((skillId) => {
                    const skill = skills.find((candidate) => candidate.id === skillId);
                    return (
                      <li key={skillId}>
                        <Check size={12} />
                        {skill?.name ?? t("goal.skillUnavailable", "A skill that is no longer available")}
                      </li>
                    );
                  })}
                </ul>
              ) : null}
              <button
                className={styles.clearButton}
                type="button"
                onClick={() => {
                  void (async () => {
                    if (
                      await confirmAction(
                        t("goal.clearConfirm", "Clear this Session Goal?"),
                        {
                          confirmLabel: t("goal.clearGoal", "Clear Goal"),
                          cancelLabel: t("goal.cancel", "Cancel"),
                        },
                      )
                    ) {
                      await onClear();
                    }
                  })();
                }}
                disabled={busy}
              >
                <Trash2 size={12} />
                {t("goal.clearGoal", "Clear Goal")}
              </button>
            </div>
          ) : null}
        </section>
      ) : null}

      {/* Over the page, not in the message box's own layer. */}
      {editorOpen ? createPortal(
        <Dialog
          backdropClassName={styles.backdrop}
          as="form"
          className={styles.editor}
          labelledBy={editorTitleId}
          busy={busy}
          // The menu item that opened a new Goal is gone by now.
          returnFocus={goal ? undefined : openerRef}
          onClose={() => void dismissEditor()}
          onSubmit={(event) => {
            event.preventDefault();
            void submit();
          }}
        >
          <header>
            <div>
              <strong id={editorTitleId}>{goal ? t("goal.editGoal", "Edit Goal") : t("goal.newGoal", "New Goal")}</strong>
              <span>
                {goal
                  ? t("goal.objectiveHint", "The Turn under way hears of the change too.")
                  : t("goal.newHint", "DeepCode keeps working, Turn after Turn, until this is done.")}
              </span>
            </div>
            <button
              type="button"
              onClick={() => void dismissEditor()}
              aria-label={t("goal.closeEditor", "Close Goal editor")}
            >
              <X size={14} />
            </button>
          </header>
          <label>
            <span>
              {t("goal.outcome", "Outcome")}
              {objective.length >= MAX_OBJECTIVE_LENGTH ? (
                <small>
                  {" "}
                  {t("goal.outcomeLimit", "at most {{limit}} characters", {
                    limit: MAX_OBJECTIVE_LENGTH,
                  })}
                </small>
              ) : null}
            </span>
            <textarea
              value={objective}
              maxLength={MAX_OBJECTIVE_LENGTH}
              onChange={(event) => setObjective(event.target.value)}
              placeholder={t("goal.describeOutcome", "Describe the complete outcome DeepCode should achieve.")}
              rows={4}
              autoFocus
            />
          </label>
          <div className={styles.limits}>
            <label>
              <span>{t("goal.tokenBudget", "Token budget")} <small>{t("goal.tokenBudgetOptional", "optional")}</small></span>
              <input
                type="number"
                min={1}
                step={1}
                value={tokenBudget}
                onChange={(event) => setTokenBudget(event.target.value)}
                placeholder={t("goal.noLimit", "No limit")}
              />
            </label>
            <label>
              <span>
                {t("goal.timeLimit", "Time limit, minutes")}{" "}
                <small>{t("goal.tokenBudgetOptional", "optional")}</small>
              </span>
              <input
                type="number"
                min={1}
                step={1}
                value={timeLimitMinutes}
                onChange={(event) => setTimeLimitMinutes(event.target.value)}
                placeholder={t("goal.noLimit", "No limit")}
              />
            </label>
          </div>
          {selectableSkills.length ? (
            <fieldset>
              <legend>
                <Sparkles size={12} />
                {t("goal.skills", "Skills")}
                <small>
                  {skillIds.length}/{MAX_GOAL_SKILLS}
                </small>
              </legend>
              <div className={styles.skillList}>
                {selectableSkills.map((skill) => {
                  const selected = skillIds.includes(skill.id);
                  return (
                    <button
                      type="button"
                      key={skill.id}
                      aria-pressed={selected}
                      onClick={() =>
                        setSkillIds((current) =>
                          selected
                            ? current.filter((id) => id !== skill.id)
                            : current.length < MAX_GOAL_SKILLS
                              ? [...current, skill.id]
                              : current,
                        )
                      }
                      title={skill.description}
                    >
                      {selected ? <Check size={12} /> : null}
                      {skill.name}
                      {selectableSkills.some(
                        (other) => other !== skill && other.name === skill.name,
                      ) ? (
                        <small>{skillOriginLabel(skill, t)}</small>
                      ) : null}
                    </button>
                  );
                })}
              </div>
            </fieldset>
          ) : null}
          <footer>
            <button type="button" onClick={finishEditing}>
              {t("goal.cancel", "Cancel")}
            </button>
            <button
              className={styles.primary}
              type="submit"
              disabled={!enabled || busy || !objective.trim()}
            >
              <Target size={12} />
              {goal ? (resumeAfterSave ? t("goal.saveResume", "Save & resume") : t("goal.saveGoal", "Save Goal")) : t("goal.startGoal", "Start Goal")}
            </button>
          </footer>
        </Dialog>,
        document.body,
      ) : null}
    </>
  );
}

function compactNumber(value: number): string {
  return new Intl.NumberFormat(i18n.language, {
    notation: "compact",
    maximumFractionDigits: 1,
  }).format(value);
}

function formatDuration(seconds: number): string {
  if (seconds < 60) return `${seconds}s`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}m`;
  return `${Math.floor(minutes / 60)}h ${minutes % 60}m`;
}
