import i18n, { type TFunction } from "i18next";

import type {
  Goal,
  GoalOutcome,
  GoalReview,
  Turn,
} from "../../generated/app-server";
import { serviceText } from "../../app/serviceText";
import { agentStopText } from "../execution/itemPresentation";

export type GoalPresentationStatus =
  | "working"
  | "readyToContinue"
  | "finishing"
  | "paused"
  | "blocked"
  | "stopped"
  | "budget_limited"
  | "complete";

export interface GoalPresentation {
  status: GoalPresentationStatus;
  linkedTurnCount: number;
  liveTurnId: string | null;
}

/** A Goal's state, in words. */
export function goalStatusLabel(
  status: GoalPresentationStatus,
  t: TFunction,
): string {
  switch (status) {
    case "working":
      return t("goal.status.working", "Working");
    case "readyToContinue":
      return t("goal.status.readyToContinue", "Ready to continue");
    case "finishing":
      return t("goal.status.finishing", "Finishing");
    case "paused":
      return t("goal.status.paused", "Paused");
    case "blocked":
      return t("goal.status.blocked", "Needs input");
    case "stopped":
      return t("goal.status.stopped", "Stopped");
    case "budget_limited":
      return t("goal.status.budgetLimited", "Budget reached");
    case "complete":
      return t("goal.status.complete", "Complete");
  }
}

/** Derive transient Goal UI state without extending the persisted ledger. */
export function deriveGoalPresentation(
  goal: Goal,
  turns: readonly Turn[],
  outcome: GoalOutcome | null = null,
): GoalPresentation {
  const decidingTurnId = outcome?.decidedByTurnId;
  const linkedTurns = turns.filter((turn) => turn.goalId === goal.id);
  const liveTurn =
    linkedTurns
      .filter((turn) => !isTerminal(turn.status))
      .sort((left, right) => right.ordinal - left.ordinal)[0] ?? null;

  let status: GoalPresentationStatus;
  if (goal.status === "active") {
    status = liveTurn ? "working" : "readyToContinue";
  } else if (goal.status === "complete" && decidingTurnId) {
    const decidingTurn = turns.find((turn) => turn.id === decidingTurnId);
    status =
      decidingTurn && !isTerminal(decidingTurn.status)
        ? "finishing"
        : "complete";
  } else if (goal.status === "blocked" && outcome?.source === "runtime") {
    // The agent asks for nothing: DeepCode stopped the work.
    status = "stopped";
  } else {
    status = goal.status;
  }

  return {
    status,
    linkedTurnCount: linkedTurns.length,
    liveTurnId: liveTurn?.id ?? null,
  };
}

function isTerminal(status: Turn["status"]): boolean {
  return (
    status === "completed" ||
    status === "failed" ||
    status === "interrupted"
  );
}

/** Who decided a Goal's outcome, as the user reads it. */
export function outcomeDecider(
  source: GoalOutcome["source"],
  t: TFunction,
): string {
  switch (source) {
    case "user":
      return t("goal.decidedBy.user", "Decided by you");
    case "agent":
      return t("goal.decidedBy.agent", "Decided by the agent");
    case "runtime":
      return t("goal.decidedBy.runtime", "Decided by DeepCode");
    case "migration":
      return t("goal.decidedBy.migration", "Carried over from an earlier version");
  }
}

/** Why a Goal ended: DeepCode's own stops in the user's language. */
export function outcomeReason(outcome: GoalOutcome, t: TFunction): string {
  switch (outcome.reasonCode) {
    case "no_work":
      return t("goal.stopped.noWork", "The last automatic Turns did no work.");
    case "no_step_succeeded":
      return t(
        "goal.stopped.noStepSucceeded",
        "No step of the last automatic Turns succeeded.",
      );
    case "no_decision":
      return t(
        "goal.stopped.noDecision",
        "DeepCode went on by itself many times, and the agent never said whether the Goal is met.",
      );
    case "error":
      // What went wrong says more than that something did.
      return serviceText(outcome.reason);
    default:
      return agentStopText(outcome.reasonCode, t) ?? serviceText(outcome.reason);
  }
}

export function formatOutcomeTime(value: string): string {
  const timestamp = new Date(value);
  if (Number.isNaN(timestamp.getTime())) return value;
  return timestamp.toLocaleString(i18n.language, {
    dateStyle: "medium",
    timeStyle: "short",
  });
}

/** How a completion check ended, as the user reads it. */
export function reviewResultLabel(review: GoalReview, t: TFunction): string {
  switch (review.result) {
    case "passed":
      return t("goal.review.passed", "Completion check passed");
    case "rejected":
      return t("goal.review.rejected", "Completion claim turned back");
    case "impossible":
      return t("goal.review.impossible", "Found the Goal cannot be met");
    case "unavailable":
      return t("goal.review.unavailable", "Completion check could not run");
  }
}
