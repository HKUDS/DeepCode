import { describe, expect, it } from "vitest";

import type {
  Approval,
  Event,
  Goal,
  GoalOutcome,
  Item,
  JsonValue,
  Project,
  SettingsSnapshot,
  Thread,
  Turn,
  WorkflowRun,
} from "../generated/app-server";
import {
  initialWorkspaceState,
  shownError,
  workspaceReducer,
  type WorkspaceAction,
  type WorkspaceState,
} from "./workspaceState";

const turn: Turn = {
  id: "turn-1",
  threadId: "thread-1",
  ordinal: 1,
  prompt: "test",
  status: "running",
  stopReason: null,
  errorCode: null,
  errorMessage: null,
  startedAt: "2026-07-16T00:00:00Z",
  completedAt: null,
};

function item(status: Item["status"], text: string): Item {
  return {
    id: "item-1",
    threadId: "thread-1",
    turnId: turn.id,
    ordinal: 1,
    kind: "assistant_message",
    status,
    summary: text,
    payload: { text },
    createdAt: "2026-07-16T00:00:00Z",
    updatedAt: "2026-07-16T00:00:00Z",
  };
}

function event(sequence: number, value: Item): Event {
  return {
    eventId: `event-${sequence}`,
    sequence,
    type: "item.updated",
    threadId: "thread-1",
    turnId: turn.id,
    itemId: value.id,
    timestamp: "2026-07-16T00:00:00Z",
    payload: { item: value as unknown as JsonValue },
  };
}

describe("workspace event projection", () => {
  const thread: Thread = {
    id: "thread-1",
    projectId: "project-1",
    parentThreadId: null,
    title: "Session",
    mode: "code",
    status: "idle",
    model: null,
    connectionId: null,
    reasoningEffort: null,
    contextWindow: null,
    accessPresetOverride: null,
    workspacePath: "/workspace/project-1",
    worktreePath: null,
    createdAt: "2026-07-16T00:00:00Z",
    updatedAt: "2026-07-16T00:00:00Z",
    archivedAt: null,
  };

  it("does not let replayed older events overwrite newer live state", () => {
    const live = workspaceReducer(initialWorkspaceState, {
      type: "event",
      event: event(20, item("completed", "final")),
    });
    const replayed = workspaceReducer(live, {
      type: "event",
      event: event(10, item("in_progress", "partial")),
    });

    expect(replayed.items[0].status).toBe("completed");
    expect(replayed.items[0].payload.text).toBe("final");
    expect(replayed.entitySequences["item:item-1"]).toBe(20);
  });

  it("projects Goal outcome from the same versioned event", () => {
    const goal: Goal = {
      id: "goal-1",
      threadId: thread.id,
      objective: "Ship",
      status: "complete",
      tokenBudget: null,
      tokensUsed: 12,
      timeUsedSeconds: 4,
      skillIds: [],
      checks: [],
      proposedChecks: [],
      createdAt: "2026-07-16T00:00:00Z",
      updatedAt: "2026-07-16T00:00:04Z",
    };
    const outcome: GoalOutcome = {
      status: "complete",
      reason: "Focused tests passed.",
      source: "agent",
      decidedByTurnId: turn.id,
      decidedAt: "2026-07-16T00:00:03Z",
      evidenceRefs: [],
    };

    const projected = workspaceReducer(initialWorkspaceState, {
      type: "event",
      event: {
        eventId: "event-goal",
        sequence: 7,
        type: "goal.updated",
        threadId: thread.id,
        turnId: turn.id,
        itemId: null,
        timestamp: "2026-07-16T00:00:04Z",
        payload: {
          goal: goal as unknown as JsonValue,
          outcome: outcome as unknown as JsonValue,
        },
      },
    });

    expect(projected.goal).toEqual(goal);
    expect(projected.goalOutcome).toEqual(outcome);
  });

  it("counts a message sent in the open Session", () => {
    const sent = workspaceReducer(
      { ...initialWorkspaceState, selectedThreadId: turn.threadId },
      { type: "snapshot", snapshot: { turn, items: [], approvals: [] }, sent: true },
    );
    expect(sent.sent).toBe(1);
    expect(sent.turns).toEqual([turn]);
  });

  it("drops answers for a Session or a project that is no longer shown", () => {
    const { threadId } = turn;
    const shown = {
      ...initialWorkspaceState,
      selectedProjectId: "project-2",
      selectedThreadId: "thread-2",
    };
    const late: WorkspaceAction[] = [
      { type: "snapshot", snapshot: { turn, items: [], approvals: [] }, sent: true },
      {
        type: "workflow-snapshot",
        snapshot: { workflow: { threadId } as WorkflowRun, turn, items: [], artifacts: [] },
      },
      { type: "approval-upsert", approval: { threadId } as Approval },
      { type: "goal", threadId, goal: { id: "goal-1", threadId } as Goal, outcome: null },
      { type: "settings", projectId: "project-1", settings: {} as SettingsSnapshot },
    ];
    for (const action of late) {
      expect(workspaceReducer(shown, action), action.type).toBe(shown);
    }
  });

  it("keeps the Goal when news of its Turn does not carry it", () => {
    const goal = { id: "goal-1", objective: "Ship" } as Goal;
    const next = workspaceReducer(
      { ...initialWorkspaceState, goal },
      {
        type: "event",
        event: {
          ...event(8, item("completed", "")),
          type: "goal.updated",
          payload: { reviews: [] },
        },
      },
    );
    expect(next.goal).toBe(goal);
  });

  it("knows how full the model's view is, and when it was cleared", () => {
    const news = (
      sequence: number,
      type: string,
      payload: Event["payload"] = {},
      threadId = "thread-1",
    ) => ({
      type: "event" as const,
      event: { ...event(sequence, item("completed", "")), type, payload, threadId },
    });
    const open = { ...initialWorkspaceState, selectedThreadId: "thread-1" };
    const used = workspaceReducer(
      open,
      news(1, "turn.usage.recorded", {
        responseOrdinal: 1,
        usage: { prompt_tokens: 900, completion_tokens: 100 },
      }),
    );
    expect(used.contextUse).toEqual({ turnId: turn.id, tokens: 1000 });

    // Another Session's news changes nothing here.
    expect(
      workspaceReducer(used, news(2, "thread.context_cleared", {}, "thread-2")).contextUse,
    ).toEqual(used.contextUse);

    const cleared = workspaceReducer(used, news(3, "thread.context_cleared"));
    expect(cleared.contextUse).toBeNull();
    expect(cleared.contextChanges).toEqual([{ turnId: turn.id, kind: "cleared" }]);

    // What was taken back before that cannot be brought back any more.
    const payload = { rewindId: "r1", turnIds: ["turn-2"], files: [], keptFiles: [] };
    const rewound = workspaceReducer(used, news(3, "thread.rewound", payload));
    expect(rewound.rewinds).toEqual([payload]);
    // The answer to a request made in another Session changes nothing here.
    const late = { type: "rewound", threadId: "thread-2", rewind: payload } as const;
    expect(workspaceReducer(rewound, late)).toBe(rewound);
    expect(
      workspaceReducer(rewound, news(4, "thread.context_cleared")).rewinds,
    ).toEqual([{ ...payload, settled: true }]);
    expect(
      workspaceReducer(rewound, news(4, "thread.rewind_undone", payload)).rewinds,
    ).toEqual([]);
  });

  it("rebuilds streamed assistant text from compact delta events", () => {
    const created = workspaceReducer(initialWorkspaceState, {
      type: "event",
      event: event(1, item("in_progress", "Hello")),
    });
    const projected = workspaceReducer(created, {
      type: "event",
      event: {
        eventId: "event-2",
        sequence: 2,
        type: "item.delta",
        threadId: turn.threadId,
        turnId: turn.id,
        itemId: "item-1",
        timestamp: "2026-07-16T00:00:01Z",
        payload: {
          delta: " world",
          summary: "Hello world",
          streaming: true,
          updatedAt: "2026-07-16T00:00:01Z",
        },
      },
    });
    const duplicate = workspaceReducer(projected, {
      type: "event",
      event: {
        eventId: "event-2",
        sequence: 2,
        type: "item.delta",
        threadId: turn.threadId,
        turnId: turn.id,
        itemId: "item-1",
        timestamp: "2026-07-16T00:00:01Z",
        payload: { delta: " world" },
      },
    });

    expect(projected.items[0].payload.text).toBe("Hello world");
    expect(projected.items[0].summary).toBe("Hello world");
    expect(duplicate.items[0].payload.text).toBe("Hello world");
  });

  // The server publishes its throttled tail as a delta before completing an
  // item, so the streamed text a client has already matches the completion.
  function delta(sequence: number, text: string): Event {
    return {
      eventId: `event-${sequence}`,
      sequence,
      type: "item.delta",
      threadId: "thread-1",
      turnId: turn.id,
      itemId: "item-1",
      timestamp: "2026-07-16T00:00:01Z",
      payload: { delta: text, streaming: true },
    };
  }

  it("ends a streamed message with the flushed tail and the same final text", () => {
    let state = workspaceReducer(initialWorkspaceState, {
      type: "event",
      event: event(1, {
        ...item("in_progress", "Hello "),
        payload: { text: "Hello ", streaming: true },
      }),
    });
    state = workspaceReducer(state, { type: "event", event: delta(2, "world") });
    expect(state.items[0].payload.text).toBe("Hello world");

    state = workspaceReducer(state, {
      type: "event",
      event: event(3, {
        ...item("completed", "Hello world"),
        payload: { text: "Hello world", streaming: false },
      }),
    });

    expect(state.items[0].status).toBe("completed");
    expect(state.items[0].payload.text).toBe("Hello world");
    expect(state.items[0].payload.streaming).toBe(false);
  });

  it("keeps an interrupted message's full streamed text without a live cursor", () => {
    let state = workspaceReducer(initialWorkspaceState, {
      type: "event",
      event: event(1, {
        ...item("in_progress", "Hello "),
        payload: { text: "Hello ", streaming: true },
      }),
    });
    state = workspaceReducer(state, {
      type: "event",
      event: delta(2, "WORLD-TAIL"),
    });
    state = workspaceReducer(state, {
      type: "event",
      event: event(3, {
        ...item("failed", "Hello WORLD-TAIL"),
        payload: {
          text: "Hello WORLD-TAIL",
          streaming: false,
          interrupted: true,
        },
      }),
    });

    expect(state.items[0].status).toBe("failed");
    expect(state.items[0].payload.text).toBe("Hello WORLD-TAIL");
    expect(state.items[0].payload.streaming).toBe(false);
    expect(state.items[0].payload.interrupted).toBe(true);
  });

  it("rebuilds typed reasoning channels without mixing them into answer text", () => {
    const reasoning: Item = {
      ...item("in_progress", "Thinking"),
      id: "reasoning-1",
      kind: "reasoning_summary",
      payload: {
        schemaVersion: 1,
        summaryText: "",
        traceText: "",
        availability: "available",
        effort: "high",
        durationMs: null,
        streaming: true,
      },
    };
    const created = workspaceReducer(initialWorkspaceState, {
      type: "event",
      event: event(1, reasoning),
    });
    const summary = workspaceReducer(created, {
      type: "event",
      event: {
        eventId: "reasoning-summary",
        sequence: 2,
        type: "item.delta",
        threadId: turn.threadId,
        turnId: turn.id,
        itemId: reasoning.id,
        timestamp: "2026-07-16T00:00:01Z",
        payload: {
          delta: "Checked constraints.",
          reasoningChannel: "summary",
          streaming: true,
        },
      },
    });
    const trace = workspaceReducer(summary, {
      type: "event",
      event: {
        eventId: "reasoning-trace",
        sequence: 3,
        type: "item.delta",
        threadId: turn.threadId,
        turnId: turn.id,
        itemId: reasoning.id,
        timestamp: "2026-07-16T00:00:02Z",
        payload: {
          delta: "Provider trace.",
          reasoningChannel: "provider_trace",
          streaming: true,
        },
      },
    });

    expect(trace.items[0].payload.summaryText).toBe("Checked constraints.");
    expect(trace.items[0].payload.traceText).toBe("Provider trace.");
    expect(trace.items[0].payload.text).toBeUndefined();
  });

  it("ignores malformed untyped deltas for reasoning items", () => {
    const reasoning: Item = {
      ...item("in_progress", "Thinking"),
      id: "reasoning-invalid",
      kind: "reasoning_summary",
      payload: {
        schemaVersion: 1,
        summaryText: "Stable",
        traceText: "",
        availability: "available",
        streaming: true,
      },
    };
    const created = workspaceReducer(initialWorkspaceState, {
      type: "event",
      event: event(1, reasoning),
    });
    const projected = workspaceReducer(created, {
      type: "event",
      event: {
        eventId: "reasoning-invalid-delta",
        sequence: 2,
        type: "item.delta",
        threadId: turn.threadId,
        turnId: turn.id,
        itemId: reasoning.id,
        timestamp: "2026-07-16T00:00:01Z",
        payload: { delta: "must not leak into text" },
      },
    });

    expect(projected.items[0].payload.summaryText).toBe("Stable");
    expect(projected.items[0].payload.text).toBeUndefined();
  });

  it("does not let an older request snapshot overwrite a live update", () => {
    const shown = { ...initialWorkspaceState, selectedThreadId: turn.threadId };
    const live = workspaceReducer(shown, {
      type: "event",
      event: event(20, item("completed", "final")),
    });
    const snapshotted = workspaceReducer(live, {
      type: "snapshot",
      snapshot: {
        turn,
        items: [item("in_progress", "partial")],
        approvals: [],
      },
    });

    expect(snapshotted.turns).toEqual([turn]);
    expect(snapshotted.items[0].status).toBe("completed");
    expect(snapshotted.items[0].payload.text).toBe("final");
  });

  it("takes the list read after a gap over what was heard before it", () => {
    const news = (state: WorkspaceState, status: Thread["status"], sequence: number) =>
      workspaceReducer(state, {
        type: "event",
        event: {
          ...event(sequence, item("completed", "")),
          type: "thread.status_changed",
          payload: { thread: { ...thread, status } as unknown as JsonValue },
        },
      });
    const list = (state: WorkspaceState) =>
      workspaceReducer(state, { type: "threads", threads: [thread] }).threads[0];
    const heard = news(initialWorkspaceState, "waiting", 9);
    expect(list(heard).status).toBe("waiting");

    const phase = (state: WorkspaceState, value: "starting" | "ready") =>
      workspaceReducer(state, {
        type: "runtime",
        status: { ...state.runtime, phase: value },
      });
    const back = phase(phase(heard, "starting"), "ready");
    expect(list(back).status).toBe(thread.status);
    // What arrives after the connection is back counts again.
    expect(list(news(back, "running", 10)).status).toBe("running");
    // That there was no access or no connection is over; another error is still true.
    for (const [code, left] of [
      ["AUTH_REQUIRED", undefined],
      ["CONNECTION_LOST", undefined],
      ["OTHER", "OTHER"],
    ]) {
      const error = { code: code!, message: "" } as WorkspaceState["error"];
      expect(phase({ ...heard, error }, "starting").error?.code).toBe(code);
      expect(phase({ ...heard, error }, "ready").error?.code).toBe(left);
    }
  });

  it("says that a message may have arrived until dismissed or sent again", () => {
    const unknown = { code: "RESULT_UNKNOWN", message: "", retryable: false };
    const lost = { ...unknown, code: "CONNECTION_LOST" };
    const said = (state: WorkspaceState) => shownError(state)?.code;
    const after = (state: WorkspaceState, ...actions: WorkspaceAction[]) =>
      actions.reduce(workspaceReducer, state);
    const ready: WorkspaceAction = {
      type: "runtime",
      status: { ...initialWorkspaceState.runtime, phase: "ready" },
    };
    // Reconnecting starts an action, and what reads meanwhile fails.
    const back = after(
      { ...initialWorkspaceState, selectedThreadId: turn.threadId },
      { type: "error", error: unknown, sentTo: turn.threadId },
      { type: "error", error: null },
      { type: "error", error: lost },
      ready,
    );
    expect(said(back)).toBe("RESULT_UNKNOWN");

    const again = {
      type: "snapshot" as const,
      snapshot: { turn, items: [], approvals: [] },
      sent: true,
    };
    expect(said(after(back, again))).toBeUndefined();
    // Closing another error that covers it is not closing this one.
    const covered = after(back, { type: "error", error: lost }, { type: "error-dismiss" });
    expect(said(covered)).toBe("RESULT_UNKNOWN");
    const dismissed = after(covered, { type: "error-dismiss" });
    expect(said(after(dismissed, { type: "error", error: null }, ready))).toBeUndefined();

    // Another Session has nothing to do with it, and sending there settles nothing.
    const elsewhere = after(back, { type: "select-thread", threadId: "thread-2" }, {
      ...again,
      snapshot: { ...again.snapshot, turn: { ...turn, threadId: "thread-2" } },
    });
    expect(said(elsewhere)).toBeUndefined();
    expect(
      said(after(elsewhere, { type: "select-thread", threadId: turn.threadId })),
    ).toBe("RESULT_UNKNOWN");
  });

  it("does not say 'not sent' over a message that may have arrived", () => {
    const say = (code: string) => ({ code, message: "", retryable: false });
    const lost = [
      { type: "error" as const, error: say("RESULT_UNKNOWN"), sentTo: turn.threadId },
      { type: "error" as const, error: null },
      // Another Session clicked while the service was away.
      { type: "error" as const, error: say("NOT_CONNECTED") },
      { type: "runtime" as const, status: { ...initialWorkspaceState.runtime, phase: "ready" as const } },
    ].reduce<WorkspaceState>(workspaceReducer, { ...initialWorkspaceState, selectedThreadId: turn.threadId });
    expect(shownError(lost)?.code).toBe("RESULT_UNKNOWN");
    const closed = workspaceReducer(lost, { type: "error-dismiss" });
    expect(shownError(closed)).toBeNull();
  });

  it("projects workflow state from the same durable event stream", () => {
    const workflow: WorkflowRun = {
      id: "workflow-1",
      threadId: turn.threadId,
      turnId: turn.id,
      kind: "paper2code",
      status: "running",
      input: { sourceType: "requirement", source: "Build", options: {} },
      result: {},
      attempt: 1,
      retryOf: null,
      currentStage: "testing",
      progressCurrent: 90,
      progressTotal: 100,
      checkpoint: {},
      createdAt: "2026-07-16T00:00:00Z",
      updatedAt: "2026-07-16T00:00:00Z",
      startedAt: "2026-07-16T00:00:00Z",
      completedAt: null,
      errorCode: null,
      errorMessage: null,
    };
    const projected = workspaceReducer(initialWorkspaceState, {
      type: "event",
      event: {
        eventId: "event-workflow",
        sequence: 21,
        type: "workflow.updated",
        threadId: turn.threadId,
        turnId: turn.id,
        itemId: null,
        timestamp: workflow.updatedAt,
        payload: { workflow: workflow as unknown as JsonValue },
      },
    });

    expect(projected.workflows).toEqual([workflow]);
    expect(projected.entitySequences[`workflow:${workflow.id}`]).toBe(21);
  });

  it("replays structured Turn plans and ignores stale updates", () => {
    const current = workspaceReducer(initialWorkspaceState, {
      type: "event",
      event: {
        eventId: "event-plan-2",
        sequence: 22,
        type: "turn.plan.updated",
        threadId: turn.threadId,
        turnId: turn.id,
        itemId: null,
        timestamp: "2026-07-16T00:00:02Z",
        payload: {
          plan: {
            explanation: "Implementing",
            steps: [
              { step: "Inspect", status: "completed" },
              { step: "Implement", status: "in_progress" },
            ],
          },
        },
      },
    });
    const stale = workspaceReducer(current, {
      type: "event",
      event: {
        eventId: "event-plan-1",
        sequence: 21,
        type: "turn.plan.updated",
        threadId: turn.threadId,
        turnId: turn.id,
        itemId: null,
        timestamp: "2026-07-16T00:00:01Z",
        payload: {
          plan: {
            explanation: "Starting",
            steps: [
              { step: "Inspect", status: "in_progress" },
              { step: "Implement", status: "pending" },
            ],
          },
        },
      },
    });

    expect(stale.plansByTurnId[turn.id]).toEqual({
      turnId: turn.id,
      explanation: "Implementing",
      steps: [
        { step: "Inspect", status: "completed" },
        { step: "Implement", status: "in_progress" },
      ],
      updatedAt: "2026-07-16T00:00:02Z",
    });
    expect(stale.entitySequences[`plan:${turn.id}`]).toBe(22);
  });

  it("keeps the global Session index when project context changes", () => {
    const changed = workspaceReducer(
      {
        ...initialWorkspaceState,
        threads: [thread],
        selectedProjectId: thread.projectId,
        selectedThreadId: thread.id,
      },
      { type: "select-project", projectId: "project-2" },
    );

    expect(changed.threads).toEqual([thread]);
    expect(changed.selectedProjectId).toBe("project-2");
    expect(changed.selectedThreadId).toBeNull();
  });

  it("puts a newly opened project first and leaves the others in place", () => {
    const project = (id: string) => ({ id, displayName: id }) as Project;
    const listed = {
      ...initialWorkspaceState,
      projects: [project("one"), project("two")],
    };
    const after = (id: string) =>
      workspaceReducer(listed, {
        type: "project-upsert",
        project: project(id),
      }).projects.map((entry) => entry.id);
    expect(after("three")).toEqual(["three", "one", "two"]);
    expect(after("two")).toEqual(["one", "two"]);
  });

  it("takes a Session out of the list when news of its archiving arrives", () => {
    const listed = { ...initialWorkspaceState, threads: [thread] };
    const archived: Thread = { ...thread, status: "archived" };
    expect(
      workspaceReducer(listed, { type: "thread-upsert", thread: archived }).threads,
    ).toEqual([]);
    expect(
      workspaceReducer(initialWorkspaceState, { type: "thread-upsert", thread: archived }).threads,
    ).toEqual([]);
  });

  it("keeps the chosen Session at hand when it is archived elsewhere", () => {
    const archived: Thread = { ...thread, status: "archived" };
    const open = {
      ...initialWorkspaceState,
      threads: [thread],
      selectedThreadId: thread.id,
    };
    const put = workspaceReducer(open, { type: "thread-upsert", thread: archived });
    expect([put.threads, put.archivedThread]).toEqual([[], archived]);
    const back = workspaceReducer(put, { type: "thread-upsert", thread });
    expect([back.threads, back.archivedThread]).toEqual([[thread], null]);
    for (const action of [
      { type: "select-thread", threadId: "other" },
      { type: "thread-remove", threadId: thread.id },
    ] as const) {
      expect(workspaceReducer(put, action).archivedThread).toBeNull();
    }
  });

  it("clears only the selected Session trace when a Session is removed", () => {
    const removed = workspaceReducer(
      {
        ...initialWorkspaceState,
        threads: [thread],
        selectedThreadId: thread.id,
        turns: [turn],
        items: [item("completed", "done")],
        plansByTurnId: {
          [turn.id]: {
            turnId: turn.id,
            explanation: null,
            steps: [{ step: "Done", status: "completed" }],
            updatedAt: "2026-07-16T00:00:00Z",
          },
        },
        entitySequences: { "item:item-1": 4 },
      },
      { type: "thread-remove", threadId: thread.id },
    );

    expect(removed.threads).toEqual([]);
    expect(removed.selectedThreadId).toBeNull();
    expect(removed.turns).toEqual([]);
    expect(removed.items).toEqual([]);
    expect(removed.plansByTurnId).toEqual({});
    expect(removed.entitySequences).toEqual({});
  });
});

describe("live streamed text in the workspace", () => {
  const live = (offset: number, text: string) => ({
    threadId: "thread-1",
    turnId: turn.id,
    itemId: "item-1",
    channel: "text" as const,
    offset,
    nextOffset: offset + new TextEncoder().encode(text).length,
    delta: text,
  });

  it("keeps streamed text when an older copy of the item arrives", () => {
    let state = workspaceReducer(initialWorkspaceState, {
      type: "event",
      event: { ...event(1, item("in_progress", "Hello")), type: "item.created" },
    });
    state = workspaceReducer(state, { type: "live-delta", delta: live(5, " world") });
    expect(state.items[0].payload.text).toBe("Hello world");

    // An in-progress item's events carry only the text it started with.
    state = workspaceReducer(state, {
      type: "event",
      event: event(2, item("in_progress", "Hello")),
    });
    expect(state.items[0].payload.text).toBe("Hello world");
    state = workspaceReducer(state, { type: "live-delta", delta: live(11, "!") });
    expect(state.items[0].payload.text).toBe("Hello world!");

    state = workspaceReducer(state, {
      type: "event",
      event: event(3, item("completed", "Hello world!")),
    });
    expect(state.liveBytes).toEqual({});
    // A late delta of a completed item is ignored.
    state = workspaceReducer(state, { type: "live-delta", delta: live(12, "?") });
    expect(state.items[0].payload.text).toBe("Hello world!");
  });

  it("asks for a read when a delta was missed, once per Turn", () => {
    let state = workspaceReducer(initialWorkspaceState, {
      type: "event",
      event: { ...event(1, item("in_progress", "Hello")), type: "item.created" },
    });
    state = workspaceReducer(state, { type: "live-delta", delta: live(9, "x") });
    state = workspaceReducer(state, { type: "live-delta", delta: live(10, "y") });
    expect(state.liveGaps).toEqual([turn.id]);
    expect(state.items[0].payload.text).toBe("Hello");

    state = workspaceReducer(state, {
      type: "live-text",
      turnId: turn.id,
      items: [item("in_progress", "Hello worxy")],
    });
    expect(state.items[0].payload.text).toBe("Hello worxy");
    expect(state.liveGaps).toEqual([]);
  });
});

describe("thread history", () => {
  it("knows when a thread's history has been replayed in full", () => {
    const loaded = workspaceReducer(initialWorkspaceState, { type: "history-loaded" });
    expect(initialWorkspaceState.historyLoaded).toBe(false);
    expect(loaded.historyLoaded).toBe(true);
    expect(workspaceReducer(loaded, { type: "trace-reset" }).historyLoaded).toBe(false);
    // Leaving the thread drops its history, and with it the flag.
    expect(
      workspaceReducer(loaded, { type: "select-thread", threadId: "other" }).historyLoaded,
    ).toBe(false);
    expect(
      workspaceReducer(loaded, { type: "select-project", projectId: "other" }).historyLoaded,
    ).toBe(false);
  });
});
