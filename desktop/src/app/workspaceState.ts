import type {
  Approval,
  Event,
  Goal,
  GoalOutcome,
  GoalReview,
  Artifact,
  Item,
  ItemDelta,
  Project,
  SettingsSnapshot,
  Thread,
  TurnPlan,
  TurnPlanStep,
  Turn,
  TurnSnapshotResult,
  WorkflowRun,
  WorkflowSnapshotResult,
} from "../generated/app-server";
import type { BridgeError, SidecarStatus } from "../rpc/contracts";
import { trackWork, type WorkingTurns } from "./folderQueue";
import {
  adoptLiveText,
  applyLiveDelta,
  byteLength,
  channelText,
  liveKey,
  streamedBytes,
  streamsText,
  withoutItem,
} from "./liveText";
import { appendReasoningDelta } from "./reasoningPayload";

export interface TurnPlanState extends TurnPlan {
  turnId: string;
  updatedAt: string;
}

export interface WorkspaceState {
  runtime: SidecarStatus;
  projects: Project[];
  /** The Projects, and the chosen one's Sessions, have arrived. */
  loaded: boolean;
  settings: SettingsSnapshot | null;
  threads: Thread[];
  selectedProjectId: string | null;
  selectedThreadId: string | null;
  /** A thread whose Session file is on disk but could not be read. */
  unreadableThreadId: string | null;
  /** The selected thread's history has been replayed up to the live head. */
  historyLoaded: boolean;
  turns: Turn[];
  workingTurns: WorkingTurns;
  items: Item[];
  approvals: Approval[];
  workflows: WorkflowRun[];
  artifacts: Artifact[];
  plansByTurnId: Record<string, TurnPlanState>;
  goal: Goal | null;
  goalOutcome: GoalOutcome | null;
  /** The Goal's latest completion reviews, oldest first. */
  goalReviews: GoalReview[];
  entitySequences: Record<string, number>;
  /** UTF-8 bytes of streamed text per in-progress item channel. */
  liveBytes: Record<string, number>;
  /** Turns whose streamed text missed a delta; `turn/read` fills them. */
  liveGaps: string[];
  selectedItemId: string | null;
  busy: boolean;
  error: BridgeError | null;
  logs: string[];
}

export type WorkspaceAction =
  | { type: "runtime"; status: SidecarStatus }
  | { type: "projects"; projects: Project[]; selectedProjectId: string | null }
  | { type: "settings"; settings: SettingsSnapshot }
  | { type: "project-upsert"; project: Project }
  | { type: "select-project"; projectId: string | null }
  | { type: "threads"; threads: Thread[]; selectedThreadId: string | null }
  | { type: "thread-upsert"; thread: Thread }
  | { type: "thread-remove"; threadId: string }
  | { type: "select-thread"; threadId: string | null }
  | { type: "thread-unreadable"; threadId: string | null }
  | { type: "trace-reset" }
  | { type: "history-loaded" }
  | { type: "snapshot"; snapshot: TurnSnapshotResult }
  | { type: "approval-upsert"; approval: Approval }
  | { type: "workflow-snapshot"; snapshot: WorkflowSnapshotResult }
  | {
      type: "goal";
      goal: Goal | null;
      outcome: GoalOutcome | null;
      /** Left out by results that do not carry reviews: keep the known ones. */
      reviews?: GoalReview[];
    }
  | { type: "event"; event: Event }
  | { type: "live-delta"; delta: ItemDelta }
  | { type: "live-text"; turnId: string; items: Item[] }
  | { type: "live-stale" }
  | { type: "select-item"; itemId: string | null }
  | { type: "busy"; busy: boolean }
  | { type: "error"; error: BridgeError | null }
  | { type: "log"; message: string };

export const initialRuntimeStatus: SidecarStatus = {
  phase: "starting",
  message: null,
  launchSource: null,
  serverInfo: null,
};

export const initialWorkspaceState: WorkspaceState = {
  runtime: initialRuntimeStatus,
  projects: [],
  loaded: false,
  settings: null,
  threads: [],
  selectedProjectId: null,
  selectedThreadId: null,
  unreadableThreadId: null,
  historyLoaded: false,
  turns: [],
  workingTurns: {},
  items: [],
  approvals: [],
  workflows: [],
  artifacts: [],
  plansByTurnId: {},
  goal: null,
  goalOutcome: null,
  goalReviews: [],
  entitySequences: {},
  liveBytes: {},
  liveGaps: [],
  selectedItemId: null,
  busy: false,
  error: null,
  logs: [],
};

function upsert<T extends { id: string }>(values: T[], value: T): T[] {
  const existing = values.findIndex((candidate) => candidate.id === value.id);
  if (existing === -1) {
    return [...values, value];
  }
  const next = values.slice();
  next[existing] = value;
  return next;
}

/** The list holds the Sessions in use: news that one was archived takes it out. */
function listThread(threads: Thread[], thread: Thread): Thread[] {
  return thread.status === "archived"
    ? threads.filter((candidate) => candidate.id !== thread.id)
    : upsert(threads, thread);
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function payloadEntity<T>(event: Event, key: string): T | null {
  const value = event.payload[key];
  return isRecord(value) ? (value as T) : null;
}

function isPlanStep(value: unknown): value is TurnPlanStep {
  if (!isRecord(value)) return false;
  return (
    typeof value.step === "string" &&
    value.step.trim().length > 0 &&
    (value.status === "pending" ||
      value.status === "in_progress" ||
      value.status === "completed")
  );
}

function eventPlan(event: Event): TurnPlanState | null {
  if (!event.turnId) return null;
  const value = event.payload.plan;
  if (!isRecord(value) || !Array.isArray(value.steps)) return null;
  if (
    value.explanation !== null &&
    typeof value.explanation !== "string"
  ) {
    return null;
  }
  const steps: TurnPlanStep[] = [];
  for (const candidate of value.steps) {
    if (!isPlanStep(candidate)) return null;
    steps.push(candidate);
  }
  return {
    turnId: event.turnId,
    explanation: value.explanation as string | null,
    steps,
    updatedAt: event.timestamp,
  };
}

function applyItemDelta(state: WorkspaceState, event: Event): WorkspaceState {
  const itemId = event.itemId;
  const delta = event.payload.delta;
  if (!itemId || typeof delta !== "string") {
    return state;
  }
  const key = `item:${itemId}`;
  if ((state.entitySequences[key] ?? 0) >= event.sequence) {
    return state;
  }
  const index = state.items.findIndex((candidate) => candidate.id === itemId);
  if (index === -1) {
    return state;
  }

  const current = state.items[index];
  const reasoningChannel = event.payload.reasoningChannel;
  const isReasoningDelta =
    current.kind === "reasoning_summary" &&
    (reasoningChannel === "summary" ||
      reasoningChannel === "provider_trace");
  if (current.kind === "reasoning_summary" && !isReasoningDelta) {
    return {
      ...state,
      entitySequences: {
        ...state.entitySequences,
        [key]: event.sequence,
      },
    };
  }
  const currentText =
    typeof current.payload.text === "string" ? current.payload.text : "";
  const summary =
    typeof event.payload.summary === "string"
      ? event.payload.summary
      : current.summary;
  const updatedAt =
    typeof event.payload.updatedAt === "string"
      ? event.payload.updatedAt
      : event.timestamp;
  const payload = isReasoningDelta
    ? appendReasoningDelta(current.payload, reasoningChannel, delta)
    : {
        ...current.payload,
        text: currentText + delta,
        streaming: true,
      };
  const items = state.items.slice();
  items[index] = {
    ...current,
    status: "in_progress",
    summary,
    payload,
    updatedAt,
  };
  return {
    ...state,
    items,
    entitySequences: {
      ...state.entitySequences,
      [key]: event.sequence,
    },
  };
}

/** An item from an event, keeping streamed text the event does not have
 * yet: an in-progress item's events carry only the text it started with. */
function withStreamedText(
  state: WorkspaceState,
  item: Item,
): { item: Item; bytes: Record<string, number> } {
  if (item.status !== "in_progress") {
    return { item, bytes: withoutItem(state.liveBytes, item.id) };
  }
  const bytes = { ...withoutItem(state.liveBytes, item.id), ...streamedBytes(item) };
  const held = state.items.find((candidate) => candidate.id === item.id);
  return held ? adoptLiveText(item, held, bytes) : { item, bytes };
}

function applyLiveText(state: WorkspaceState, delta: ItemDelta): WorkspaceState {
  const index = state.items.findIndex((item) => item.id === delta.itemId);
  const current = state.items[index];
  // Before its item.created arrives, the text is in that event and later reads.
  if (!current || current.status !== "in_progress") return state;
  const key = liveKey(delta.itemId, delta.channel);
  const known =
    state.liveBytes[key] ?? byteLength(channelText(current, delta.channel));
  const applied = applyLiveDelta(current, known, delta);
  if (!applied) {
    return state.liveGaps.includes(delta.turnId)
      ? state
      : { ...state, liveGaps: [...state.liveGaps, delta.turnId] };
  }
  if (applied.item === current) return state;
  const items = state.items.slice();
  items[index] = applied.item;
  return { ...state, items, liveBytes: { ...state.liveBytes, [key]: applied.known } };
}

/** After a replay: replayed items hold only the text they started with. */
function markStreamingStale(state: WorkspaceState): WorkspaceState {
  const turnIds = new Set(state.liveGaps);
  for (const item of state.items) {
    if (item.status === "in_progress" && streamsText(item)) turnIds.add(item.turnId);
  }
  return turnIds.size === state.liveGaps.length
    ? state
    : { ...state, liveGaps: [...turnIds] };
}

function fillLiveText(
  state: WorkspaceState,
  turnId: string,
  read: Item[],
): WorkspaceState {
  let items = state.items;
  let liveBytes = state.liveBytes;
  for (const value of read) {
    const index = items.findIndex((item) => item.id === value.id);
    if (index === -1 || items[index].status !== "in_progress") continue;
    const adopted = adoptLiveText(items[index], value, liveBytes);
    if (adopted.item !== items[index]) {
      if (items === state.items) items = items.slice();
      items[index] = adopted.item;
    }
    liveBytes = adopted.bytes;
  }
  return {
    ...state,
    items,
    liveBytes,
    liveGaps: state.liveGaps.filter((candidate) => candidate !== turnId),
  };
}

function applyDomainEvent(state: WorkspaceState, event: Event): WorkspaceState {
  if (event.type === "item.delta") {
    return applyItemDelta(state, event);
  }
  if (event.type === "turn.plan.updated") {
    const plan = eventPlan(event);
    const key = event.turnId ? `plan:${event.turnId}` : null;
    if (!plan || !key || (state.entitySequences[key] ?? 0) >= event.sequence) {
      return state;
    }
    return {
      ...state,
      plansByTurnId: {
        ...state.plansByTurnId,
        [plan.turnId]: plan,
      },
      entitySequences: {
        ...state.entitySequences,
        [key]: event.sequence,
      },
    };
  }
  if (event.type === "goal.updated") {
    const key = `goal:${event.threadId}`;
    if ((state.entitySequences[key] ?? 0) > event.sequence) {
      return state;
    }
    const rawGoal = event.payload.goal;
    const rawOutcome = event.payload.outcome;
    const goal = isRecord(rawGoal) ? (rawGoal as unknown as Goal) : null;
    return {
      ...state,
      goal,
      goalOutcome: isRecord(rawOutcome)
        ? (rawOutcome as unknown as GoalOutcome)
        : null,
      goalReviews: mergeGoalReviews(
        goal && goal.id === state.goal?.id ? state.goalReviews : [],
        goal ? eventReviews(event.payload.reviews, goal.id) : [],
      ),
      entitySequences: {
        ...state.entitySequences,
        [key]: event.sequence,
      },
    };
  }
  const thread = payloadEntity<Thread>(event, "thread");
  const turn = payloadEntity<Turn>(event, "turn");
  const item = payloadEntity<Item>(event, "item");
  const approval = payloadEntity<Approval>(event, "approval");
  const workflow = payloadEntity<WorkflowRun>(event, "workflow");
  const artifact = payloadEntity<Artifact>(event, "artifact");
  const entities: Array<[string, { id: string } | null]> = [
    ["thread", thread],
    ["turn", turn],
    ["item", item],
    ["approval", approval],
    ["workflow", workflow],
    ["artifact", artifact],
  ];
  const nextSequences = { ...state.entitySequences };
  const accepts = (kind: string, entity: { id: string } | null) => {
    if (!entity) return false;
    const key = `${kind}:${entity.id}`;
    if ((nextSequences[key] ?? 0) > event.sequence) return false;
    nextSequences[key] = event.sequence;
    return true;
  };
  const accepted = new Map(
    entities.map(([kind, entity]) => [kind, accepts(kind, entity)]),
  );
  const streamed = item && accepted.get("item") ? withStreamedText(state, item) : null;
  return {
    ...state,
    threads: thread && accepted.get("thread") ? listThread(state.threads, thread) : state.threads,
    turns: turn && accepted.get("turn") ? upsert(state.turns, turn) : state.turns,
    workingTurns:
      turn && accepted.get("turn")
        ? trackWork(state.workingTurns, turn)
        : state.workingTurns,
    items: streamed ? upsert(state.items, streamed.item) : state.items,
    liveBytes: streamed ? streamed.bytes : state.liveBytes,
    approvals:
      approval && accepted.get("approval")
        ? upsert(state.approvals, approval)
        : state.approvals,
    workflows:
      workflow && accepted.get("workflow")
        ? upsert(state.workflows, workflow)
        : state.workflows,
    artifacts:
      artifact && accepted.get("artifact")
        ? upsert(state.artifacts, artifact)
        : state.artifacts,
    entitySequences: nextSequences,
  };
}

function preserveEventVersion<T extends { id: string }>(
  state: WorkspaceState,
  kind: "thread" | "turn" | "item" | "approval" | "workflow" | "artifact",
  current: T[],
  incoming: T,
): T[] {
  const eventSequence = state.entitySequences[`${kind}:${incoming.id}`];
  if (eventSequence) return current;
  return upsert(current, incoming);
}

export function workspaceReducer(
  state: WorkspaceState,
  action: WorkspaceAction,
): WorkspaceState {
  switch (action.type) {
    case "runtime":
      return { ...state, runtime: action.status };
    case "projects":
      return {
        ...state,
        projects: action.projects,
        selectedProjectId: action.selectedProjectId,
        loaded: action.selectedProjectId === null,
      };
    case "settings":
      return { ...state, settings: action.settings };
    case "project-upsert":
      return { ...state, projects: upsert(state.projects, action.project) };
    case "select-project":
      return {
        ...state,
        selectedProjectId: action.projectId,
        loaded: false,
        selectedThreadId: null,
        historyLoaded: false,
        turns: [],
        items: [],
        approvals: [],
        workflows: [],
        artifacts: [],
        plansByTurnId: {},
        goal: null,
        goalOutcome: null,
        goalReviews: [],
        entitySequences: {},
        selectedItemId: null,
      };
    case "threads":
      return {
        ...state,
        threads: action.threads.reduce(
          (threads, thread) =>
            preserveEventVersion(state, "thread", threads, thread),
          state.threads.filter((thread) =>
            action.threads.some((incoming) => incoming.id === thread.id),
          ),
        ),
        loaded: true,
        selectedThreadId: action.selectedThreadId,
      };
    case "thread-upsert":
      return { ...state, threads: listThread(state.threads, action.thread) };
    case "thread-remove": {
      const selected = state.selectedThreadId === action.threadId;
      return {
        ...state,
        threads: state.threads.filter((thread) => thread.id !== action.threadId),
        selectedThreadId: selected ? null : state.selectedThreadId,
        historyLoaded: selected ? false : state.historyLoaded,
        turns: selected ? [] : state.turns,
        items: selected ? [] : state.items,
        approvals: selected ? [] : state.approvals,
        workflows: selected ? [] : state.workflows,
        artifacts: selected ? [] : state.artifacts,
        plansByTurnId: selected ? {} : state.plansByTurnId,
        goal: selected ? null : state.goal,
        goalOutcome: selected ? null : state.goalOutcome,
        entitySequences: selected ? {} : state.entitySequences,
        selectedItemId: selected ? null : state.selectedItemId,
      };
    }
    case "select-thread":
      return {
        ...state,
        loaded: true,
        selectedThreadId: action.threadId,
        historyLoaded: false,
        turns: [],
        items: [],
        approvals: [],
        workflows: [],
        artifacts: [],
        plansByTurnId: {},
        goal: null,
        goalOutcome: null,
        goalReviews: [],
        entitySequences: {},
        selectedItemId: null,
      };
    case "thread-unreadable":
      return { ...state, unreadableThreadId: action.threadId };
    case "trace-reset":
      return {
        ...state,
        historyLoaded: false,
        turns: [],
        items: [],
        approvals: [],
        workflows: [],
        artifacts: [],
        plansByTurnId: {},
        goal: null,
        goalOutcome: null,
        goalReviews: [],
        entitySequences: {},
        liveBytes: {},
        liveGaps: [],
        selectedItemId: null,
      };
    case "snapshot":
      return {
        ...state,
        workingTurns: trackWork(state.workingTurns, action.snapshot.turn),
        turns: preserveEventVersion(
          state,
          "turn",
          state.turns,
          action.snapshot.turn,
        ),
        items: action.snapshot.items.reduce(
          (items, item) => preserveEventVersion(state, "item", items, item),
          state.items,
        ),
        approvals: action.snapshot.approvals.reduce(
          (approvals, approval) =>
            preserveEventVersion(state, "approval", approvals, approval),
          state.approvals,
        ),
      };
    case "approval-upsert":
      return {
        ...state,
        approvals: upsert(state.approvals, action.approval),
      };
    case "workflow-snapshot":
      return {
        ...state,
        workflows: preserveEventVersion(
          state,
          "workflow",
          state.workflows,
          action.snapshot.workflow,
        ),
        turns: preserveEventVersion(
          state,
          "turn",
          state.turns,
          action.snapshot.turn,
        ),
        items: action.snapshot.items.reduce(
          (items, item) => preserveEventVersion(state, "item", items, item),
          state.items,
        ),
        artifacts: action.snapshot.artifacts.reduce(
          (artifacts, artifact) =>
            preserveEventVersion(state, "artifact", artifacts, artifact),
          state.artifacts,
        ),
      };
    case "goal":
      return {
        ...state,
        goal: action.goal,
        goalOutcome: action.outcome,
        goalReviews: !action.goal
          ? []
          : action.reviews
            ? action.reviews.filter((review) => review.goalId === action.goal?.id)
            : action.goal.id === state.goal?.id
              ? state.goalReviews
              : [],
      };
    case "event":
      return applyDomainEvent(state, action.event);
    case "live-delta":
      return applyLiveText(state, action.delta);
    case "live-text":
      return fillLiveText(state, action.turnId, action.items);
    case "history-loaded":
      return state.historyLoaded ? state : { ...state, historyLoaded: true };
    case "live-stale":
      return markStreamingStale(state);
    case "select-item":
      return { ...state, selectedItemId: action.itemId };
    case "busy":
      return { ...state, busy: action.busy };
    case "error":
      return { ...state, error: action.error };
    case "log":
      return { ...state, logs: [...state.logs.slice(-99), action.message] };
  }
}

/** How many reviews the Goal card keeps. */
const MAX_GOAL_REVIEWS = 20;

function eventReviews(raw: unknown, goalId: string): GoalReview[] {
  if (!Array.isArray(raw)) return [];
  return raw.filter(
    (review): review is GoalReview =>
      isRecord(review) &&
      review.goalId === goalId &&
      typeof review.recordedAt === "string",
  );
}

/** Known reviews plus newly published ones, oldest first, without repeats. */
export function mergeGoalReviews(
  known: readonly GoalReview[],
  incoming: readonly GoalReview[],
): GoalReview[] {
  const key = (review: GoalReview) =>
    `${review.turnId}|${review.recordedAt}|${review.stage}`;
  const seen = new Set(known.map(key));
  const merged = [...known];
  for (const review of incoming) {
    if (seen.has(key(review))) continue;
    seen.add(key(review));
    merged.push(review);
  }
  merged.sort((left, right) => left.recordedAt.localeCompare(right.recordedAt));
  return merged.slice(-MAX_GOAL_REVIEWS);
}
