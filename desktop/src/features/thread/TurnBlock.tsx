import {
  AlertTriangle,
  BookOpen,
  Check,
  ChevronDown,
  ChevronRight,
  Clock3,
  FilePenLine,
  FlaskConical,
  ListTree,
  ListChecks,
  PackageOpen,
  Paperclip,
  RotateCcw,
  ScrollText,
  Search,
  Sparkles,
  Target,
  TerminalSquare,
  Undo2,
  Wrench,
  X,
} from "lucide-react";
import type { TFunction } from "i18next";
import { Fragment, type ReactNode, useEffect, useId, useState } from "react";
import { useTranslation } from "react-i18next";

import type {
  Approval,
  ApprovalDecision,
  GoalOutcome,
  Item,
  Thread,
  Turn,
} from "../../generated/app-server";
import { fileName, splitContextFiles } from "../execution/contextFiles";
import { serviceText } from "../../app/serviceText";
import { sessionTitle } from "../../app/sessionTitle";
import type { DesktopInspectorTab } from "../../app/useDesktopUi";
import { CopyButton } from "../../components/CopyButton";
import { ApprovalCard } from "../execution/ApprovalCard";
import { effortLabel } from "../execution/effortLabel";
import { GoalOutcomeView } from "../goal/GoalOutcomeView";
import {
  activityLabel,
  agentStopText,
  approvalCategoryLabel,
  approvalOutcome,
  isWarning,
  itemStatusText,
  itemSummary,
  presentItem,
  wasStopped,
  workflowStageText,
} from "../execution/itemPresentation";
import {
  formatTurnDuration,
  goalPrompt,
  itemActivity,
  summarizeWork,
  turnDurationSeconds,
  type ConversationTurn,
  type GoalPrompt,
  type TimelineWorkGroup,
  type WorkTally,
} from "./conversationModel";
import { MarkdownContent } from "./MarkdownContent";
import { ReasoningBlock } from "./ReasoningBlock";
import { pathInFolder, readableCommand, useSessionFolder } from "./sessionFolder";
import type { TranscriptMode } from "./transcriptMode";
import styles from "./ThreadConversation.module.css";

interface TurnBlockProps {
  group: ConversationTurn;
  approvalsByItem: ReadonlyMap<string, Approval>;
  selectedItemId: string | null;
  transcriptMode: TranscriptMode;
  /** Whether the conversation view follows its end (see ThreadConversation). */
  following: boolean;
  /** The Goal outcome this Turn decided, if it decided one. */
  goalOutcome: GoalOutcome | null;
  /** A Paper2Code run is retried from its own box, not from the Turn. */
  paper?: boolean;
  busy: boolean;
  /** Whether a Turn could start in this Session now. */
  canRetry: boolean;
  /** Why nothing can be taken back now, or null. */
  noRewind: string | null;
  /** The Session this queued Turn stands behind, if one is known. */
  heldBy: Thread | null;
  onOpenThread(threadId: string): void;
  onSelectItem(itemId: string): void;
  onOpenInspector(tab?: DesktopInspectorTab): void;
  onRespondToApproval(approvalId: string, decision: ApprovalDecision): void;
  onRetryTurn(turnId: string): void;
  onOpenModelSettings(): void;
  onCancelQueuedTurn(turnId: string): void;
  /** Go back to before this Turn's message. */
  onRewind(turnId: string): void;
}

const activeTurnStatuses = new Set(["queued", "running", "waiting_approval"]);
/** The Turn did not end itself, and nobody stopped it: DeepCode went away. */
const serviceStops = new Set([
  "application_restarted",
  "worker_crashed",
  "application_closed",
]);
const summaryVisibleItemKinds = new Set<Item["kind"]>([
  "file_change",
  "diff",
  "test_result",
  "approval_request",
  "error",
]);

interface SkillInvocationView {
  skillId: string;
  name: string;
  revision?: string;
  invocation?: string;
}

function itemSkills(item: Item): SkillInvocationView[] {
  const value = item.payload.skills;
  if (!Array.isArray(value)) return [];
  return value.flatMap((candidate) => {
    if (
      typeof candidate !== "object" ||
      candidate === null ||
      Array.isArray(candidate)
    ) {
      return [];
    }
    const skillId = candidate.skillId;
    const name = candidate.name;
    if (typeof skillId !== "string" || typeof name !== "string") return [];
    return [
      {
        skillId,
        name,
        revision:
          typeof candidate.revision === "string" ? candidate.revision : undefined,
        invocation:
          typeof candidate.invocation === "string"
            ? candidate.invocation
            : undefined,
      },
    ];
  });
}

function ActivityIcon({
  kind,
  activityKind,
}: {
  kind: Item["kind"];
  activityKind?: string;
}) {
  const props = { size: 14, strokeWidth: 1.8 };
  switch (activityKind) {
    case "read":
      return <BookOpen {...props} />;
    case "search":
      return <Search {...props} />;
    case "list":
      return <ListTree {...props} />;
  }
  switch (kind) {
    case "plan":
      return <ListChecks {...props} />;
    case "reasoning_summary":
      return <ScrollText {...props} />;
    case "command_execution":
      return <TerminalSquare {...props} />;
    case "file_change":
    case "diff":
      return <FilePenLine {...props} />;
    case "test_result":
      return <FlaskConical {...props} />;
    case "artifact":
      return <PackageOpen {...props} />;
    default:
      return <Wrench {...props} />;
  }
}

function useElapsedNow(active: boolean): number {
  const [now, setNow] = useState(Date.now);

  useEffect(() => {
    if (!active) return;
    const interval = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(interval);
  }, [active]);

  return now;
}

function runLabel(group: ConversationTurn, now: number, t: TFunction): string {
  const status = group.turn?.status;
  const duration = turnDurationSeconds(group.turn, now);
  const formatted = duration ? formatTurnDuration(duration) : null;
  const options = { duration: formatted };
  switch (status) {
    case "queued":
      return t("turn.run.queued", "Queued");
    case "running":
      return formatted
        ? t("turn.run.workingFor", "Working for {{duration}}", options)
        : t("turn.run.working", "Working");
    case "waiting_approval":
      return formatted
        ? t("turn.run.waitingAfter", "Waiting after {{duration}}", options)
        : t("turn.run.waitingApproval", "Waiting for approval");
    case "failed":
      return formatted
        ? t("turn.run.failedAfter", "Failed after {{duration}}", options)
        : t("turn.run.failed", "Run failed");
    case "interrupted":
      return formatted
        ? t("turn.run.stoppedAfter", "Stopped after {{duration}}", options)
        : t("turn.run.stopped", "Run stopped");
    default:
      return formatted
        ? t("turn.run.workedFor", "Worked for {{duration}}", options)
        : t("turn.run.completed", "Work completed");
  }
}

function shouldShowRunStatus(group: ConversationTurn, now: number): boolean {
  if (group.timeline.length > 0 || group.completion) return true;
  if (group.turn?.status === "queued") return false;
  if (group.turn && group.turn.status !== "completed") return true;
  return (turnDurationSeconds(group.turn, now) ?? 0) > 0;
}

function ActivityItem({
  item,
  approval,
  active,
  busy,
  onSelectItem,
  onOpenInspector,
  onRespondToApproval,
  transcriptMode,
  following,
}: {
  item: Item;
  approval: Approval | undefined;
  active: boolean;
  busy: boolean;
  onSelectItem(itemId: string): void;
  onOpenInspector(tab?: DesktopInspectorTab): void;
  onRespondToApproval(approvalId: string, decision: ApprovalDecision): void;
  transcriptMode: TranscriptMode;
  following: boolean;
}) {
  const { t } = useTranslation();
  const folder = useSessionFolder();
  if (item.kind === "reasoning_summary") {
    return (
      <ReasoningBlock item={item} mode={transcriptMode} following={following} />
    );
  }
  if (item.kind === "approval_request" && approval) {
    if (approval.status === "pending") {
      return (
        <ApprovalCard
          approval={approval}
          busy={busy}
          onRespond={onRespondToApproval}
        />
      );
    }
    const allowed = approval.status.startsWith("approved");
    return (
      <div className={styles.runApproval} data-allowed={allowed}>
        {allowed ? <Check size={14} /> : <X size={14} />}
        <strong>{approvalOutcome(approval.status, t)}</strong>
        <small>{approvalCategoryLabel(approval.category, t)}</small>
      </div>
    );
  }

  const presentation = presentItem(item, t);
  const activity = itemActivity(item);
  const warning = isWarning(item);
  const stopped = wasStopped(item);
  if (item.kind === "error" && !warning) {
    return (
      <p className={styles.runError}>
        {serviceText(presentation.body ?? item.summary)}
      </p>
    );
  }
  const body = presentation.body;
  const hasBody = Boolean(body && body.trim() && body.trim() !== item.summary.trim());
  const subject = pathInFolder(readableCommand(stepSubject(item, t), folder), folder);
  const label = stepLabel(item, t);
  // Commands and paths read as code; a search or a tool's name as words.
  const literal =
    activity?.kind === "run" ||
    activity?.kind === "read" ||
    activity?.kind === "edit" ||
    activity?.kind === "list";
  const heading = (
    <>
      {warning ? (
        <AlertTriangle size={14} strokeWidth={1.8} />
      ) : (
        <ActivityIcon kind={item.kind} activityKind={activity?.kind} />
      )}
      <span className={styles.runStepCopy} data-literal={literal || undefined}>
        <strong title={subject}>{subject}</strong>
        {label !== subject ? <small>{label}</small> : null}
      </span>
      {warning ? null : (
        <span className={styles.runStepStatus}>
          {stopped ? t("turn.run.stopped", "Run stopped") : itemStatusText(item.status, t)}
        </span>
      )}
      {hasBody ? <ChevronRight className={styles.runStepChevron} size={14} /> : null}
    </>
  );

  if (!hasBody) {
    return (
      <div
        className={styles.runStep}
        data-active={active}
        data-status={stopped ? "stopped" : item.status}
        data-warning={warning || undefined}
      >
        {heading}
      </div>
    );
  }

  const markdownDetail = item.kind === "plan";
  return (
    <details
      className={styles.runStep}
      data-active={active}
      data-status={stopped ? "stopped" : item.status}
      data-warning={warning || undefined}
      open={
        item.status === "in_progress" ||
        active ||
        transcriptMode === "verbose"
      }
    >
      <summary>{heading}</summary>
      <div className={styles.runStepDetail}>
        {markdownDetail ? (
          <MarkdownContent compact>{body ?? ""}</MarkdownContent>
        ) : (
          <pre>{body}</pre>
        )}
        <button
          type="button"
          onClick={() => {
            onSelectItem(item.id);
            onOpenInspector("details");
          }}
        >
          {t("turn.inspectDetails", "Inspect details")}
        </button>
      </div>
    </details>
  );
}

/** Stands in for the instruction the Goal runtime sent; the text is one click away. */
function GoalPromptNote({
  kind,
  text,
  transcriptMode,
}: {
  kind: GoalPrompt;
  text: string;
  transcriptMode: TranscriptMode;
}) {
  const { t } = useTranslation();
  const label =
    kind === "automatic"
      ? t("turn.goalContinued", "Goal continued automatically")
      : t("turn.goalRequested", "Working toward the Goal");
  return (
    <details
      className={styles.goalPrompt}
      open={transcriptMode === "verbose"}
    >
      <summary>
        <Target size={12} aria-hidden="true" />
        <span>{label}</span>
        <ChevronDown size={12} aria-hidden="true" />
      </summary>
      <div className={styles.goalPromptText}>
        <small>{t("turn.goalInstruction", "Instruction sent to the model")}</small>
        <MarkdownContent>{text}</MarkdownContent>
      </div>
    </details>
  );
}

function RunStatus({ group }: { group: ConversationTurn }) {
  const active = Boolean(
    group.turn && activeTurnStatuses.has(group.turn.status),
  );
  const now = useElapsedNow(active);
  const { t } = useTranslation();
  if (!shouldShowRunStatus(group, now)) return null;
  const profile = group.turn?.executionProfile;

  return (
    <div className={styles.runStatus} data-status={group.turn?.status}>
      <span>{runLabel(group, now, t)}</span>
      {profile ? (
        <small title={`${profile.connectionId} / ${profile.modelId}`}>
          {profile.modelId}
          {profile.reasoningEffort ? (
            <span>
              {t("turn.thinking", "Thinking {{effort}}", {
                effort: effortLabel(profile.reasoningEffort, t),
              })}
            </span>
          ) : null}
        </small>
      ) : null}
    </div>
  );
}

const tallyLabels: Record<WorkTally, [key: string, fallback: string]> = {
  commands: ["turn.work.commands", "Commands {{count}}"],
  edits: ["turn.work.edits", "Edits {{count}}"],
  reads: ["turn.work.reads", "Reads {{count}}"],
  searches: ["turn.work.searches", "Searches {{count}}"],
  tools: ["turn.work.tools", "Tools {{count}}"],
};

/**
 * Why a Turn failed, in words. The agent's own stops have a fixed reason;
 * any other failure keeps the service's message.
 */
function turnErrorText(turn: Turn, t: TFunction): string | null {
  const stopped =
    turn.errorCode === "AGENT_TURN_FAILED" ? agentStopText(turn.stopReason, t) : null;
  return stopped ?? (turn.errorMessage && serviceText(turn.errorMessage));
}

/** How a skill came into a Turn, in words; its revision hash is not for people. */
function skillInvocationText(
  invocation: string | undefined,
  t: TFunction,
): string | undefined {
  switch (invocation) {
    case "explicit":
      return t("turn.skill.explicit", "Selected for this Turn");
    case "text_mention":
      return t("turn.skill.mentioned", "Mentioned in the message");
    case "implicit":
      return t("turn.skill.implicit", "Loaded by the agent");
    case "dependency":
      return t("turn.skill.dependency", "Needed by another skill");
    default:
      return undefined;
  }
}

/** What a step is about, for its row and for a group's live title. */
function stepSubject(item: Item, t: TFunction): string {
  if (item.kind === "reasoning_summary") {
    return t("thread.reasoning.thinking", "Thinking");
  }
  if (item.kind === "workflow_stage") {
    return workflowStageText(item.payload.stage, t) ?? item.summary;
  }
  const activity = itemActivity(item);
  if (activity?.subject) return activity.subject;
  // Read back from a Session file by an earlier version: its summary is what
  // the tool printed, not what it did.
  if (!activity && item.payload.projectedFromSession && typeof item.payload.name === "string") {
    return item.payload.name;
  }
  // A step with nothing more to say is summarised by its tool's raw name.
  const named =
    item.summary &&
    item.summary !== item.payload.name &&
    !item.payload.interactionId;
  return named ? itemSummary(item) : stepLabel(item, t);
}

/** What kind of step this is, in words. */
function stepLabel(item: Item, t: TFunction): string {
  const activity = itemActivity(item);
  if (!activity) return presentItem(item, t).label;
  const name = typeof item.payload.name === "string" ? item.payload.name : undefined;
  return activityLabel(activity, t, name);
}

// A run opened on its own shows only its latest steps: a long one is hundreds.
const AUTO_OPEN_STEPS = 20;
// While the reader is away from the end the shown steps stay put, up to this
// many; past that they slide again, so a run nobody watches stays cheap.
const KEPT_STEPS_MAX = 2 * AUTO_OPEN_STEPS;

/**
 * Whether a run of steps is open, and from which step it shows.
 *
 * The run still at work at the end of a live Turn opens on its own, showing
 * its latest steps as they come. It folds once the agent moves on, unless the
 * reader is away from the end then: it is held open until they come back.
 * While they are away the shown steps stay put and new ones join at the end,
 * up to `KEPT_STEPS_MAX`.
 * Opening or closing it by hand, or the verbose transcript, wins over all of
 * that and shows every step.
 */
function useRunDisclosure({
  live,
  following,
  verbose,
  stepCount,
}: {
  live: boolean;
  following: boolean;
  verbose: boolean;
  stepCount: number;
}) {
  const latestStart = Math.max(0, stepCount - AUTO_OPEN_STEPS);
  const [chosen, setChosen] = useState<boolean | null>(null);
  const [held, setHeld] = useState(false);
  const [keptStart, setKeptStart] = useState<number | null>(
    following ? null : latestStart,
  );
  const [wasLive, setWasLive] = useState(live);
  const [wasFollowing, setWasFollowing] = useState(following);
  if (wasLive !== live) {
    setWasLive(live);
    if (!live && !following) setHeld(true);
  }
  if (wasFollowing !== following) {
    setWasFollowing(following);
    if (following) setHeld(false);
    setKeptStart(following ? null : latestStart);
  }

  const automatic = live || held;
  const open = chosen ?? (verbose || automatic);
  const showsLatest = chosen === null && !verbose && automatic;
  return {
    open,
    firstShown: showsLatest
      ? Math.max(keptStart ?? latestStart, stepCount - KEPT_STEPS_MAX)
      : 0,
    toggle: () => setChosen(!open),
    showAll: () => setChosen(true),
  };
}

/** A run of steps folded into one line that says what they did. */
function WorkGroup({
  group,
  live,
  following,
  transcriptMode,
  renderActivity,
}: {
  group: TimelineWorkGroup;
  live: boolean;
  following: boolean;
  transcriptMode: TranscriptMode;
  renderActivity(item: Item): ReactNode;
}) {
  const { t } = useTranslation();
  const summary = summarizeWork(group.items);
  const disclosure = useRunDisclosure({
    live,
    following,
    verbose: transcriptMode === "verbose",
    stepCount: group.items.length,
  });
  const steps = group.items.slice(disclosure.firstShown);
  const title = summary.current
    ? t("turn.work.now", "Now: {{step}}", {
        step: stepSubject(summary.current, t),
      })
    : live
      ? t("turn.work.working", "Working")
      : t("turn.work.steps", "Steps");

  return (
    <details
      className={styles.workGroup}
      data-status={live ? "in_progress" : undefined}
      open={disclosure.open}
    >
      <summary
        onClick={(event) => {
          event.preventDefault();
          disclosure.toggle();
        }}
      >
        <span>
          <strong>{title}</strong>
          <small className={styles.workTallies}>
            {/* A live run's last update is not its end. */}
            {summary.seconds && !live ? (
              <span>{formatTurnDuration(summary.seconds)}</span>
            ) : null}
            {summary.tallies.map(([tally, count]) => {
              const [key, fallback] = tallyLabels[tally];
              return <span key={tally}>{t(key, fallback, { count })}</span>;
            })}
            {summary.failed ? (
              <span data-failed="true">
                {t("turn.work.failed", "Failed {{count}}", {
                  count: summary.failed,
                })}
              </span>
            ) : null}
          </small>
        </span>
        <ChevronRight size={14} aria-hidden="true" />
      </summary>
      {disclosure.open ? (
        <div className={styles.workGroupItems}>
          {disclosure.firstShown > 0 ? (
            <button
              type="button"
              className={styles.workGroupAll}
              // Revealing steps above is reading them: see ThreadConversation.
              data-reveals=""
              onClick={disclosure.showAll}
            >
              {t("turn.work.showAll", "Show all {{count}} steps", {
                count: group.items.length,
              })}
            </button>
          ) : null}
          {steps.map(renderActivity)}
        </div>
      ) : null}
    </details>
  );
}

function AssistantMessage({ item }: { item: Item }) {
  const { t } = useTranslation();
  const presentation = presentItem(item, t);
  const phase =
    item.payload.phase === "commentary" ? "commentary" : "final_answer";
  const text = presentation.body ?? item.summary;
  const streaming = item.status === "in_progress";
  return (
    <article
      className={styles.assistantMessage}
      data-phase={phase}
      data-status={item.status}
    >
      <span className={styles.srOnly}>
        {phase === "commentary"
          ? t("turn.progressUpdate", "DeepCode progress update")
          : t("turn.response", "DeepCode response")}
      </span>
      <div
        className={styles.messageBody}
        aria-live={streaming ? "polite" : undefined}
      >
        <MarkdownContent>{text}</MarkdownContent>
        {streaming ? (
          <span
            className={styles.streamingCursor}
            aria-label={t("turn.responding", "Agent is responding")}
          />
        ) : null}
      </div>
      {phase === "final_answer" && !streaming ? (
        <div className={styles.copyMessage}>
          <CopyButton
            text={text}
            label={t("turn.copyAnswer", "Copy answer")}
            iconOnly
          />
        </div>
      ) : null}
    </article>
  );
}

function timelineItems(group: ConversationTurn): Item[] {
  return group.timeline.flatMap((entry) =>
    entry.type === "item" ? [entry.item] : entry.items,
  );
}

export function TurnBlock({
  group,
  approvalsByItem,
  selectedItemId,
  busy,
  canRetry,
  noRewind,
  heldBy,
  onOpenThread,
  onSelectItem,
  onOpenInspector,
  onRespondToApproval,
  onRetryTurn,
  onOpenModelSettings,
  onCancelQueuedTurn,
  onRewind,
  transcriptMode,
  following,
  goalOutcome,
  paper = false,
}: TurnBlockProps) {
  const { t } = useTranslation();
  const queued = group.turn?.status === "queued";
  const turnId = group.turn?.id ?? null;
  const messageView = (item: Item) => {
    const { prompt, paths } = splitContextFiles(
      presentItem(item, t).body ?? item.summary,
    );
    return {
      id: item.id,
      // A Paper2Code run is asked for by its source alone. Older ones carry the
      // name of the uploaded copy.
      text: item.payload.workflowRunId
        ? prompt.replace(/^Run Paper2Code from \w+: (deepcode-upload-[0-9a-f]{24}-)?/, "")
        : prompt,
      files: paths,
      skills: itemSkills(item),
      goalPrompt: goalPrompt(item),
    };
  };
  const userMessages = group.userMessages.length
    ? group.userMessages.map(messageView)
    : // A Turn read back from the Session file has its message, if it had one.
      group.turn?.prompt && group.turn.stopReason !== "session_projection"
      ? [
          {
            id: `${group.id}-prompt`,
            text: splitContextFiles(group.turn.prompt).prompt,
            files: splitContextFiles(group.turn.prompt).paths,
            skills: [],
            goalPrompt: null,
          },
        ]
      : [];
  const orderedItems = timelineItems(group);
  const lastChange = [...orderedItems]
    .reverse()
    .find(
      (item) =>
        (item.kind === "file_change" || item.kind === "diff") &&
        item.status !== "failed" &&
        item.status !== "declined",
    );
  const explained = orderedItems.some(
    (item) => item.kind === "error" && !isWarning(item),
  );
  const failed =
    group.turn?.status === "failed" ||
    group.turn?.status === "interrupted" ||
    group.completion?.status === "failed";
  const errorMessage =
    serviceStops.has(
      String(group.completion?.payload.stopReason ?? group.turn?.stopReason),
    )
      ? t(
          "turn.restarted",
          "The previous process stopped. Retry from the same prompt.",
        )
      : group.turn && !(explained && group.turn.stopReason === "error")
        ? turnErrorText(group.turn, t)
        : null;

  const live = activeTurnStatuses.has(group.turn?.status ?? "");
  const goalOutcomeHeading = useId();
  const renderActivity = (item: Item) => (
    <ActivityItem
      key={item.id}
      item={item}
      approval={approvalsByItem.get(item.id)}
      active={item.id === selectedItemId}
      busy={busy}
      onSelectItem={onSelectItem}
      onOpenInspector={onOpenInspector}
      onRespondToApproval={onRespondToApproval}
      transcriptMode={transcriptMode}
      following={following}
    />
  );
  const renderItem = (item: Item) => {
    if (transcriptMode === "summary" && !summaryVisibleItemKinds.has(item.kind)) {
      return null;
    }
    return (
      <div className={styles.activityEntry} key={item.id}>
        {renderActivity(item)}
      </div>
    );
  };

  const renderMessage = (
    message: ReturnType<typeof messageView>,
    index?: number,
  ) => (
    <article
      className={styles.userMessage}
      data-queued={queued}
      data-goal-prompt={message.goalPrompt ?? undefined}
      key={message.id}
    >
      {message.goalPrompt ? (
        <GoalPromptNote
          kind={message.goalPrompt}
          text={message.text}
          transcriptMode={transcriptMode}
        />
      ) : (
        <div className={styles.userLine}>
          <div className={styles.userBubble}>{message.text}</div>
          <div className={styles.copyMessage}>
            <CopyButton
              text={message.text}
              label={t("turn.copyMessage", "Copy message")}
              iconOnly
            />
            {index === 0 && turnId && group.turn?.prompt && !queued && !paper ? (
              <button
                type="button"
                aria-label={t("turn.rewind", "Go back to before this message")}
                title={
                  noRewind ?? t("turn.rewind", "Go back to before this message")
                }
                disabled={busy || noRewind !== null}
                onClick={() => onRewind(turnId)}
              >
                <Undo2 size={14} />
              </button>
            ) : null}
          </div>
        </div>
      )}
      {message.files.length ? (
        <div
          className={styles.userSkills}
          aria-label={t("composer.attachments", "Attached context files")}
        >
          {message.files.map((path) => (
            <span key={path} title={path}>
              <Paperclip size={12} />
              {fileName(path)}
            </span>
          ))}
        </div>
      ) : null}
      {message.skills.length ? (
        <div
          className={styles.userSkills}
          aria-label={t("turn.skillsUsed", "Skills used in this turn")}
        >
          {message.skills.map((skill) => (
            <span
              key={skill.skillId}
              title={skillInvocationText(skill.invocation, t)}
            >
              <Sparkles size={12} />
              {skill.name}
            </span>
          ))}
        </div>
      ) : null}
      {queued && turnId ? (
        <div className={styles.queueState}>
          <Clock3 size={12} />
          <span>
            {!heldBy
              ? t("turn.queue.next", "Queued · starts when the work ahead is done")
              : heldBy.status === "waiting"
                ? t(
                    "turn.queue.held",
                    "Queued behind “{{title}}”, which is waiting for you",
                    { title: sessionTitle(heldBy.title, t) },
                  )
                : t(
                    "turn.queue.behind",
                    "Queued behind “{{title}}”, starts when it is done",
                    { title: sessionTitle(heldBy.title, t) },
                  )}
          </span>
          {heldBy ? (
            <button type="button" onClick={() => onOpenThread(heldBy.id)}>
              {t("turn.queue.open", "Go to it")}
            </button>
          ) : null}
          <button
            type="button"
            data-tone="danger"
            onClick={() => onCancelQueuedTurn(turnId)}
            disabled={busy}
          >
            {t("turn.cancel", "Cancel")}
          </button>
        </div>
      ) : null}
    </article>
  );
  // What the user adds at the end does not end the work before it.
  const lastStep = group.timeline
    .map((entry) => entry.type === "item" && entry.item.kind === "user_message")
    .lastIndexOf(false);

  return (
    <section className={styles.turnBlock} data-status={group.turn?.status}>
      {userMessages.map(renderMessage)}
      <RunStatus group={group} />

      <div className={styles.timeline}>
        {group.timeline.map((entry, index) => {
          if (entry.type === "work_group") {
            // The summary keeps a run's changes, not its steps.
            if (transcriptMode === "summary") {
              return <Fragment key={entry.id}>{entry.items.map(renderItem)}</Fragment>;
            }
            return (
              <WorkGroup
                // A new transcript mode starts the group in that mode's state.
                key={`${entry.id}:${transcriptMode}`}
                group={entry}
                live={live && index === lastStep}
                following={following}
                transcriptMode={transcriptMode}
                renderActivity={renderActivity}
              />
            );
          }
          if (entry.item.kind === "user_message") {
            return renderMessage(messageView(entry.item));
          }
          if (entry.item.kind === "assistant_message") {
            if (
              transcriptMode === "summary" &&
              entry.item.payload.phase === "commentary"
            ) {
              return null;
            }
            return <AssistantMessage key={entry.id} item={entry.item} />;
          }
          return renderItem(entry.item);
        })}
      </div>

      {errorMessage ? <p className={styles.runError}>{errorMessage}</p> : null}
      {(failed && !paper) || lastChange ? (
        <div className={styles.runActions}>
          {failed && turnId && !paper ? (
            <button
              type="button"
              onClick={() => onRetryTurn(turnId)}
              disabled={busy || !canRetry}
            >
              <RotateCcw size={14} />
              {t("turn.retry", "Retry")}
            </button>
          ) : null}
          {/* The model gave no answer: its key, its name or its provider. */}
          {failed && group.turn?.stopReason === "error" ? (
            <button type="button" onClick={onOpenModelSettings}>
              {t("turn.modelSettings", "Model settings")}
            </button>
          ) : null}
          {lastChange ? (
            <button
              type="button"
              onClick={() => {
                onSelectItem(lastChange.id);
                onOpenInspector("changes");
              }}
            >
              {t("turn.reviewChanges", "Review changes")}
              <ChevronRight size={14} />
            </button>
          ) : null}
        </div>
      ) : null}
      {goalOutcome && !live ? (
        <section
          className={styles.goalOutcome}
          data-status={goalOutcome.status}
          aria-labelledby={goalOutcomeHeading}
        >
          <GoalOutcomeView
            outcome={goalOutcome}
            headingId={goalOutcomeHeading}
            // The only runtime outcome a Turn decides is the block after it
            // failed, and its reason is that Turn's error, shown above.
            showReason={
              !(goalOutcome.source === "runtime" && (errorMessage || explained))
            }
            onSelectEvidence={(itemId) => {
              onSelectItem(itemId);
              onOpenInspector("details");
            }}
          />
        </section>
      ) : null}
    </section>
  );
}
