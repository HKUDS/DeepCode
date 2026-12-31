import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { initI18n } from "../../app/i18n";
import type { GoalOutcome, Item, Turn } from "../../generated/app-server";
import { ThreadConversation } from "./ThreadConversation";

initI18n();

const turn: Turn = {
  id: "turn-1",
  threadId: "thread-1",
  ordinal: 1,
  prompt: "Inspect and repair",
  status: "running",
  stopReason: null,
  errorCode: null,
  errorMessage: null,
  startedAt: "2026-07-23T01:00:00Z",
  completedAt: null,
};

function item(
  id: string,
  ordinal: number,
  text: string,
  status: Item["status"] = "completed",
): Item {
  return {
    id,
    threadId: turn.threadId,
    turnId: turn.id,
    ordinal,
    kind: ordinal === 1 ? "user_message" : "assistant_message",
    status,
    summary: text,
    payload: { text },
    createdAt: "2026-07-23T01:00:01Z",
    updatedAt: `2026-07-23T01:00:0${ordinal}Z`,
  };
}

function conversation(
  turns: Turn[],
  items: Item[],
  goalOutcome: GoalOutcome | null = null,
  historyLoaded = true,
  extra: Partial<Parameters<typeof ThreadConversation>[0]> = {},
) {
  return (
    <ThreadConversation
      turns={turns}
      items={items}
      approvals={[]}
      plansByTurnId={{}}
      contextChanges={[]}
      canRetry
      noRewind={null}
      sent={0}
      goalOutcome={goalOutcome}
      historyLoaded={historyLoaded}
      selectedItemId={null}
      transcriptMode="normal"
      busy={false}
      heldBy={null}
      onOpenThread={vi.fn()}
      onSelectItem={vi.fn()}
      onOpenInspector={vi.fn()}
      onRespondToApproval={vi.fn()}
      onRetryTurn={vi.fn()}
      onOpenModelSettings={vi.fn()}
      onCancelQueuedTurn={vi.fn()}
      onRewind={vi.fn()}
      {...extra}
    />
  );
}

const VIEW_HEIGHT = 500;

/**
 * jsdom has no layout: a 500px viewport over a transcript as tall as
 * `transcriptHeight()`, whose scroll position the "browser" clamps.
 */
function layOut(viewport: HTMLElement, transcriptHeight: () => number) {
  let top = 0;
  const maxTop = () => Math.max(0, transcriptHeight() - VIEW_HEIGHT);
  Object.defineProperties(viewport, {
    scrollHeight: { configurable: true, get: transcriptHeight },
    clientHeight: { configurable: true, value: VIEW_HEIGHT },
    scrollTop: {
      configurable: true,
      get: () => Math.min(top, maxTop()),
      set: (value: number) => {
        top = Math.max(0, Math.min(value, maxTop()));
      },
    },
  });
}

function distanceFromEnd(viewport: HTMLElement) {
  return viewport.scrollHeight - viewport.scrollTop - viewport.clientHeight;
}

function userScrollsTo(viewport: HTMLElement, scrollTop: number) {
  viewport.scrollTop = scrollTop;
  fireEvent.scroll(viewport);
}

function latestButton() {
  return screen.queryByRole("button", { name: "Latest" });
}

/** Stands in for the browser reporting that the transcript resized. */
class FakeResizeObserver implements ResizeObserver {
  static observers: FakeResizeObserver[] = [];

  constructor(private readonly callback: ResizeObserverCallback) {
    FakeResizeObserver.observers.push(this);
  }

  observe() {}

  unobserve() {}

  disconnect() {
    FakeResizeObserver.observers = FakeResizeObserver.observers.filter(
      (observer) => observer !== this,
    );
  }

  static resize() {
    act(() => {
      for (const observer of FakeResizeObserver.observers) {
        observer.callback([], observer);
      }
    });
  }
}

describe("ThreadConversation", () => {
  let height = 2000;
  const prompt = item("user", 1, turn.prompt);

  /** Grows or shrinks the transcript, as layout would, and reports it. */
  function resizeTo(next: number) {
    height = next;
    FakeResizeObserver.resize();
  }

  let showItems: (items: Item[]) => void = () => {};

  /** Opens a Session whose history arrives after it opens, as switching does. */
  function openSession(items: Item[] = [prompt, item("reply", 2, "Working", "in_progress")]) {
    const { rerender } = render(conversation([], []));
    showItems = (next) => rerender(conversation([turn], next));
    showItems(items);
    const viewport = screen.getByLabelText("Conversation");
    layOut(viewport, () => height);
    // The history lays out after it arrives.
    FakeResizeObserver.resize();
    return viewport;
  }

  /** A run of commands the running Turn is still at. */
  function commands(count: number): Item[] {
    return Array.from({ length: count }, (_, index) => ({
      ...item(`run-${index}`, index + 2, `command ${index}`),
      kind: "command_execution" as const,
      payload: { activity: { kind: "run", label: "Run", subject: `command ${index}` } },
    }));
  }

  beforeEach(() => {
    height = 2000;
    vi.stubGlobal("ResizeObserver", FakeResizeObserver);
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
    FakeResizeObserver.observers = [];
  });

  it("opens at the latest and stays there as the transcript grows", () => {
    const viewport = openSession();
    expect(distanceFromEnd(viewport)).toBe(0);

    resizeTo(2600);
    expect(distanceFromEnd(viewport)).toBe(0);
    expect(latestButton()).toBeNull();
  });

  it("keeps following when content lands before the pin's scroll event", () => {
    const viewport = openSession();
    resizeTo(2100);
    // More arrives, then the scroll event of the last pin is delivered.
    height = 2200;
    fireEvent.scroll(viewport);
    expect(latestButton()).toBeNull();

    FakeResizeObserver.resize();
    expect(distanceFromEnd(viewport)).toBe(0);
  });

  it("stays put once the user scrolls up, until they ask for the latest", () => {
    const viewport = openSession();
    userScrollsTo(viewport, 1000);
    expect(latestButton()).not.toBeNull();

    resizeTo(2600);
    expect(viewport.scrollTop).toBe(1000);

    fireEvent.click(latestButton()!);
    expect(distanceFromEnd(viewport)).toBe(0);
    expect(latestButton()).toBeNull();

    resizeTo(3000);
    expect(distanceFromEnd(viewport)).toBe(0);
  });

  it("notices the user leaving again after they scrolled back to the end", () => {
    const viewport = openSession();
    userScrollsTo(viewport, 600);
    resizeTo(5000);
    userScrollsTo(viewport, 5000 - VIEW_HEIGHT);
    expect(latestButton()).toBeNull();

    userScrollsTo(viewport, 5000 - VIEW_HEIGHT - 600);
    expect(latestButton()).not.toBeNull();
    resizeTo(5020);
    expect(viewport.scrollTop).toBe(5000 - VIEW_HEIGHT - 600);
  });

  it("keeps following after a small nudge near the end", () => {
    const viewport = openSession();
    userScrollsTo(viewport, 2000 - VIEW_HEIGHT - 30);
    expect(latestButton()).toBeNull();

    resizeTo(2400);
    expect(distanceFromEnd(viewport)).toBe(0);
  });

  it("follows again once the user scrolls back to the end", () => {
    const viewport = openSession();
    userScrollsTo(viewport, 600);
    userScrollsTo(viewport, 2000 - VIEW_HEIGHT);
    expect(latestButton()).toBeNull();

    resizeTo(2200);
    expect(distanceFromEnd(viewport)).toBe(0);
  });

  it("goes to the end when the user sends a message from further up", () => {
    const items = [prompt, item("reply", 2, "Working", "in_progress")];
    const { rerender } = render(conversation([turn], items));
    const viewport = screen.getByLabelText("Conversation");
    layOut(viewport, () => height);
    FakeResizeObserver.resize();
    userScrollsTo(viewport, 600);

    rerender(conversation([turn], items, null, true, { sent: 1 }));
    expect(distanceFromEnd(viewport)).toBe(0);
    expect(latestButton()).toBeNull();
  });

  it("keeps the running Turn's plan in view when another Turn is queued", () => {
    const queued: Turn = { ...turn, id: "turn-2", ordinal: 2, status: "queued" };
    render(
      conversation([turn, queued], [prompt], null, true, {
        plansByTurnId: {
          [turn.id]: {
            turnId: turn.id,
            updatedAt: turn.startedAt!,
            explanation: null,
            steps: [{ step: "Read the cart", status: "in_progress" }],
          },
        },
      }),
    );
    expect(screen.getByRole("button", { name: "Step 1 / 1" })).toBeTruthy();
  });

  it("marks after which Turn the model stopped seeing the messages", () => {
    const later: Turn = { ...turn, id: "turn-2", ordinal: 2, prompt: "Next" };
    const { container } = render(
      conversation([{ ...turn, status: "completed" }, later], [prompt], null, true, {
        contextChanges: [{ turnId: turn.id, kind: "cleared" }],
      }),
    );
    const line = screen.getByText(/^Context cleared/);
    const [first, second] = container.querySelectorAll("section[data-status]");
    expect(first.compareDocumentPosition(line)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
    expect(second.compareDocumentPosition(line)).toBe(Node.DOCUMENT_POSITION_PRECEDING);
  });

  it("leaves an opened step where it is, and keeps following when one closes", () => {
    const instruction = "Continue working toward the active Thread Goal.";
    const goalPrompt: Item = {
      ...item("user", 1, instruction),
      payload: { text: instruction, source: "goal_continuation" },
    };
    const viewport = openSession([goalPrompt, item("reply", 2, "Working", "in_progress")]);
    const summary = screen.getByText("Working toward the Goal").closest("summary")!;
    const step = summary.closest("details")!;
    const before = viewport.scrollTop;

    fireEvent.click(summary);
    expect(step.open).toBe(true);
    resizeTo(3500);
    expect(viewport.scrollTop).toBe(before);
    expect(latestButton()).not.toBeNull();

    // Back at the end, closing the step pushes nothing away: still following.
    userScrollsTo(viewport, 3500 - VIEW_HEIGHT);
    fireEvent.click(summary);
    expect(step.open).toBe(false);
    expect(latestButton()).toBeNull();
    resizeTo(2000);
    expect(distanceFromEnd(viewport)).toBe(0);
  });

  it("stops following when the user reveals a run's earlier steps", () => {
    const viewport = openSession([prompt, ...commands(25)]);
    fireEvent.click(screen.getByRole("button", { name: "Show all 25 steps" }));
    expect(latestButton()).not.toBeNull();

    resizeTo(5000);
    expect(distanceFromEnd(viewport)).toBeGreaterThan(0);
  });

  it("holds a run open for a reader up in it, and folds it once they return", () => {
    const run = [prompt, ...commands(2)];
    const viewport = openSession(run);
    userScrollsTo(viewport, 600);

    showItems([...run, { ...item("note", 4, "Both commands pass"), payload: { text: "Both commands pass", phase: "commentary" } }]);
    expect(screen.getByText("Steps").closest("details")?.open).toBe(true);

    userScrollsTo(viewport, 2000 - VIEW_HEIGHT);
    expect(screen.getByText("Steps").closest("details")?.open).toBe(false);
  });

  it("shows a Goal's outcome with the Turn that decided it, and only there", () => {
    const later: Turn = { ...turn, id: "turn-2", ordinal: 2, status: "completed" };
    const reply = (id: string, turnId: string, text: string) => ({
      ...item(id, 2, text),
      turnId,
      payload: { text, phase: "final_answer" },
    });
    const turns = [{ ...turn, status: "completed" as const }, later];
    const items = [
      reply("reply-1", turn.id, "First done"),
      reply("reply-2", later.id, "Second done"),
    ];
    const outcome: GoalOutcome = {
      status: "complete",
      reason: "All checks pass.",
      source: "agent",
      decidedByTurnId: turn.id,
      decidedAt: "2026-07-23T01:10:00Z",
      evidenceRefs: [],
    };
    const { rerender } = render(conversation(turns, items, outcome));

    // An earlier Turn decided it, not the latest one.
    const [card, ...others] = screen.getAllByRole("region", { name: "Goal complete" });
    expect(others).toHaveLength(0);
    expect(card.textContent).toContain("All checks pass.");
    const deciding = card.parentElement?.textContent ?? "";
    expect(deciding).toContain("First done");
    expect(deciding).not.toContain("Second done");

    // An outcome no Turn decided stays in the Goal rail.
    rerender(conversation(turns, items, { ...outcome, decidedByTurnId: null }));
    expect(screen.queryByRole("region", { name: "Goal complete" })).toBeNull();
  });

  /** 30 Turns of 20 rows each (a prompt and 19 notes): a batch holds 10. */
  function longSession(count = 30, prefix = "turn") {
    const turns = Array.from({ length: count }, (_, index): Turn => ({
      ...turn,
      id: `${prefix}-${index}`,
      ordinal: index + 1,
      status: "completed",
    }));
    const items = turns.flatMap((each, index) =>
      Array.from({ length: 19 }, (_, step) =>
        note(`${each.id}-${step}`, each.id, `${prefix} ${index} line ${step}`),
      ),
    );
    return { turns, items };
  }

  function note(id: string, turnId: string, text: string): Item {
    return {
      ...item(id, 1, text),
      turnId,
      kind: "assistant_message",
      payload: { text, phase: "commentary" },
    };
  }

  it("opens a long Session at its recent history and loads earlier Turns on request", () => {
    const { turns, items } = longSession();
    const { rerender } = render(conversation(turns, items));
    expect(screen.queryByText("turn 19 line 0")).toBeNull();
    expect(screen.getByText("turn 20 line 0")).toBeTruthy();

    // A new Turn does not push the first shown one out.
    const next: Turn = { ...turn, id: "turn-30", ordinal: 31, status: "completed" };
    rerender(
      conversation([...turns, next], [...items, note("t30", next.id, "turn 30 line 0")]),
    );
    expect(screen.getByText("turn 20 line 0")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Show earlier Turns · 20 more" }));
    expect(screen.getByText("turn 10 line 0")).toBeTruthy();
    expect(screen.queryByText("turn 9 line 0")).toBeNull();
    // Reading back through history is leaving the end.
    expect(latestButton()).not.toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Show earlier Turns · 10 more" }));
    expect(screen.getByText("turn 0 line 0")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Show earlier Turns/ })).toBeNull();
  });

  it("chooses where history starts only once all of it has been replayed", () => {
    const { turns, items } = longSession();
    // Replay sends the oldest events first, a page at a time.
    const { rerender } = render(
      conversation(turns.slice(0, 15), items.slice(0, 15 * 19), null, false),
    );
    rerender(conversation(turns, items, null, true));

    expect(screen.queryByText("turn 19 line 0")).toBeNull();
    expect(screen.getByText("turn 20 line 0")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Show earlier Turns · 20 more" })).toBeTruthy();
  });

  it("keeps the reader in place and focused when earlier Turns load", () => {
    const { turns, items } = longSession();
    render(conversation(turns, items));
    const viewport = screen.getByLabelText("Conversation");
    // Each Turn shown is 1000px tall.
    layOut(viewport, () => viewport.querySelectorAll("section[data-status]").length * 1000);
    userScrollsTo(viewport, 300);
    const fromEnd = distanceFromEnd(viewport);

    const button = screen.getByRole("button", { name: /Show earlier Turns/ });
    button.focus();
    fireEvent.click(button);
    expect(distanceFromEnd(viewport)).toBe(fromEnd);

    const last = screen.getByRole("button", { name: /Show earlier Turns/ });
    last.focus();
    fireEvent.click(last);
    expect(screen.queryByRole("button", { name: /Show earlier Turns/ })).toBeNull();
    expect(document.activeElement).toBe(viewport);
  });

  it("chooses again after a fresh replay brings other Turns, and keeps a reader's start otherwise", () => {
    const first = longSession();
    const { rerender } = render(conversation(first.turns, first.items));
    fireEvent.click(screen.getByRole("button", { name: "Show earlier Turns · 20 more" }));
    expect(screen.getByText("turn 10 line 0")).toBeTruthy();

    // The same history replayed afresh keeps where the reader got to.
    rerender(conversation([], [], null, false));
    rerender(conversation(first.turns, first.items));
    expect(screen.getByText("turn 10 line 0")).toBeTruthy();

    // Other Turns start again from their latest batch.
    const other = longSession(30, "other");
    rerender(conversation([], [], null, false));
    rerender(conversation(other.turns, other.items));
    expect(screen.queryByText("other 19 line 0")).toBeNull();
    expect(screen.getByText("other 20 line 0")).toBeTruthy();
    // ...and that start holds as more Turns come.
    const more = longSession(31, "other");
    rerender(conversation(more.turns, more.items));
    expect(screen.getByText("other 20 line 0")).toBeTruthy();
  });
});
