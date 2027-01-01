import { AlertTriangle, CheckCircle2, ChevronRight } from "lucide-react";
import { useTranslation } from "react-i18next";

import type { GoalOutcome } from "../../generated/app-server";
import { MarkdownContent } from "../thread/MarkdownContent";
import { readableCommand, useSessionFolder } from "../thread/sessionFolder";
import styles from "./GoalOutcomeView.module.css";
import { formatOutcomeTime, outcomeDecider, outcomeReason } from "./goalPresentation";

/**
 * How a Goal ended: who decided it and why, and the work behind it. The
 * caller frames it (the Goal rail, or the Turn that decided it) and names it.
 */
export function GoalOutcomeView({
  outcome,
  headingId,
  showReason = true,
  onSelectEvidence,
}: {
  outcome: GoalOutcome;
  /** Lets the caller's landmark take its name from the heading. */
  headingId?: string;
  showReason?: boolean;
  onSelectEvidence(itemId: string): void;
}) {
  const { t } = useTranslation();
  const folder = useSessionFolder();
  const complete = outcome.status === "complete";
  // A file read, changed and read again is one line: its last step.
  const activity = new Map(
    outcome.evidenceRefs.map((evidence) => [
      readableCommand(evidence.summary, folder),
      evidence.itemId,
    ]),
  );
  return (
    <div className={styles.outcome} data-status={outcome.status}>
      <header>
        {complete ? (
          <CheckCircle2 size={15} aria-hidden="true" />
        ) : (
          <AlertTriangle size={15} aria-hidden="true" />
        )}
        <strong id={headingId}>
          {complete
            ? t("goal.reached.complete", "Goal complete")
            : outcome.source === "runtime"
              ? t("goal.reached.stopped", "Goal stopped")
              : t("goal.reached.blocked", "Goal blocked")}
        </strong>
        <small>
          {outcomeDecider(outcome.source, t)} · {formatOutcomeTime(outcome.decidedAt)}
        </small>
      </header>
      {showReason ? (
        <MarkdownContent compact>{outcomeReason(outcome, t)}</MarkdownContent>
      ) : null}
      {activity.size ? (
        <details className={styles.related}>
          <summary>
            <ChevronRight size={13} aria-hidden="true" />
            {t("goal.relatedActivity", "Related activity")}
            <small>{activity.size}</small>
          </summary>
          <ul>
            {[...activity].map(([label, itemId]) => (
              <li key={itemId}>
                <button type="button" onClick={() => onSelectEvidence(itemId)}>
                  <span>{label}</span>
                  <ChevronRight size={13} aria-hidden="true" />
                </button>
              </li>
            ))}
          </ul>
        </details>
      ) : null}
    </div>
  );
}
