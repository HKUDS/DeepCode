import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import type { Mood } from "../../app/attention";
import { sessionTitle } from "../../app/sessionTitle";
import type { Approval, ApprovalDecision, Project, Thread } from "../../generated/app-server";
import { ApprovalCard } from "../execution/ApprovalCard";
import { SessionFolderContext } from "../thread/sessionFolder";
import { MOOD_LABELS } from "./moodLabels";
import styles from "./SessionNote.module.css";

/** One Session in a few words, with its question answerable on the spot. */
export function SessionNote({
  thread,
  project,
  mood,
  approvals,
  busy,
  onOpen,
  onRespond,
  children,
}: {
  thread: Thread;
  project: Project | undefined;
  mood: Mood;
  approvals: Approval[];
  busy: boolean;
  onOpen(): void;
  onRespond(approvalId: string, decision: ApprovalDecision): void;
  children?: ReactNode;
}) {
  const { t } = useTranslation();
  return (
    <div className={styles.note} data-mood={mood}>
      <button type="button" className={styles.open} onClick={onOpen}>
        <i aria-hidden="true" />
        <span>
          <strong>{sessionTitle(thread.title, t)}</strong>
          <small>
            {t(`mood.${mood}`, MOOD_LABELS[mood])}
            {project ? <span>{project.displayName}</span> : null}
          </small>
        </span>
      </button>
      {approvals.map((approval) => (
        <SessionFolderContext.Provider key={approval.id} value={thread.workspacePath}>
          <ApprovalCard approval={approval} busy={busy} onRespond={onRespond} />
        </SessionFolderContext.Provider>
      ))}
      {children}
    </div>
  );
}
