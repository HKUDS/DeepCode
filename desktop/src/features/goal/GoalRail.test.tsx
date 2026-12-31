import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { createRef } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { initI18n } from "../../app/i18n";
import { mergeGoalReviews } from "../../app/workspaceState";
import type { Goal, GoalOutcome, GoalReview } from "../../generated/app-server";
import { GoalRail, type GoalRailHandle } from "./GoalRail";

initI18n();

const goal: Goal = {
  id: "goal_1",
  threadId: "thread-1",
  objective: "Fix the cart",
  status: "active",
  tokenBudget: null,
  tokensUsed: 0,
  timeUsedSeconds: 0,
  skillIds: [],
  checks: [],
  proposedChecks: [
    { requirement: "Cart tests pass", command: ["python", "-m", "pytest", "-q"] },
    { requirement: "Zero stock removes the item", command: [] },
  ],
  createdAt: "2026-11-02T01:00:00Z",
  updatedAt: "2026-11-02T01:00:00Z",
};

function review(overrides: Partial<GoalReview> = {}): GoalReview {
  return {
    goalId: "goal_1",
    turnId: "turn-1",
    recordedAt: "2026-11-02T01:05:00Z",
    stage: "reviewer",
    result: "rejected",
    justification: "An independent review did not accept the claim.",
    summary: "Zero stock is kept.",
    requirements: [
      { requirement: "Cart tests pass", finding: "proved", evidence: "ran pytest" },
      {
        requirement: "Zero stock removes the item",
        finding: "contradicted",
        evidence: "remove() keeps qty 0",
      },
    ],
    checks: [
      {
        requirement: "Cart tests pass",
        command: ["python", "-m", "pytest", "-q"],
        exitCode: 0,
        problem: "",
        seconds: 1.2,
        output: "",
      },
    ],
    checked: [],
    tokens: 900,
    ...overrides,
  };
}

function renderRail(props: Partial<Parameters<typeof GoalRail>[0]> = {}) {
  const onConfirmChecks = vi.fn(async () => {});
  const onDismissChecks = vi.fn(async () => {});
  render(
    <GoalRail
      goal={goal}
      outcome={null}
      turns={[]}
      enabled
      busy={false}
      skills={[]}
      onSet={async () => true}
      onPause={async () => {}}
      onResume={async () => {}}
      onContinue={async () => {}}
      onClear={async () => {}}
      onConfirmChecks={onConfirmChecks}
      onDismissChecks={onDismissChecks}
      onSelectEvidence={() => {}}
      {...props}
    />,
  );
  return { onConfirmChecks, onDismissChecks };
}

afterEach(cleanup);

describe("GoalRail checks and reviews", () => {
  it("asks the user to use or dismiss the agent's proposed checks", () => {
    const { onConfirmChecks, onDismissChecks } = renderRail();
    const proposal = screen.getByRole("region", { name: "Proposed checks" });
    expect(within(proposal).getByText("The agent proposed 2 checks")).toBeTruthy();
    expect(within(proposal).getByText("python -m pytest -q")).toBeTruthy();

    fireEvent.click(within(proposal).getByRole("button", { name: "Use these checks" }));
    expect(onConfirmChecks).toHaveBeenCalledWith(goal.proposedChecks);
    fireEvent.click(within(proposal).getByRole("button", { name: "Dismiss" }));
    expect(onDismissChecks).toHaveBeenCalled();
  });

  it("offers no checks to a Goal that is complete", () => {
    renderRail({ goal: { ...goal, status: "complete" } });
    expect(screen.queryByRole("region", { name: "Proposed checks" })).toBeNull();
  });

  it("shows the latest review's verdict on the card and its table when opened", () => {
    renderRail({
      goal: { ...goal, proposedChecks: [] },
      reviews: [review({ result: "passed", recordedAt: "2026-11-02T01:01:00Z" }), review()],
    });
    expect(screen.queryByRole("region", { name: "Proposed checks" })).toBeNull();
    expect(screen.getByText("Completion claim turned back")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: /Fix the cart/ }));
    const latest = screen.getByRole("region", { name: "Latest completion check" });
    expect(within(latest).getByText("1 of 2 requirements proved")).toBeTruthy();
    const row = within(latest).getByText("Zero stock removes the item").closest("tr");
    expect(row && within(row).getByText("Not met")).toBeTruthy();
    expect(within(latest).getByText("1 earlier check")).toBeTruthy();
  });

  it("keeps a failed check's output with the check", () => {
    renderRail({
      goal: { ...goal, proposedChecks: [] },
      reviews: [
        review({
          stage: "checks",
          requirements: [],
          justification: "DeepCode ran the Goal's 1 confirmed check(s); 1 did not pass:",
          checks: [
            {
              requirement: "Cart tests pass",
              command: ["python", "-m", "pytest", "-q"],
              exitCode: 1,
              problem: "",
              seconds: 0.8,
              output: "1 failed",
            },
          ],
        }),
      ],
    });
    fireEvent.click(screen.getByRole("button", { name: /Fix the cart/ }));
    const latest = screen.getByRole("region", { name: "Latest completion check" });
    expect(within(latest).getByText(/exited 1/)).toBeTruthy();
    expect(within(latest).getByText("1 failed")).toBeTruthy();
    // The rejection text repeats the output, so it is not shown twice.
    expect(within(latest).queryByText(/did not pass/)).toBeNull();
  });
});

describe("mergeGoalReviews", () => {
  it("says DeepCode stopped the Goal, and why, without opening it", () => {
    const outcome: GoalOutcome = {
      status: "blocked",
      reason: "Stopped: the last 3 automatic Turns did no work.",
      reasonCode: "no_work",
      source: "runtime",
      decidedByTurnId: "turn-1",
      decidedAt: "2026-11-02T01:05:00Z",
      evidenceRefs: [],
    };
    renderRail({ goal: { ...goal, status: "blocked", proposedChecks: [] }, outcome });
    expect(screen.getByText("Stopped")).toBeTruthy();
    expect(screen.getByText("The last automatic Turns did no work.")).toBeTruthy();
    expect(screen.queryByText("Needs input")).toBeNull();
  });

  it("offers a Goal at its limit the one step that helps", async () => {
    const onSet = vi.fn(async () => true);
    renderRail({
      goal: { ...goal, status: "budget_limited", tokenBudget: 100, proposedChecks: [] },
      onSet,
    });
    expect(screen.queryByRole("button", { name: "Resume" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Raise the limit" }));
    fireEvent.change(screen.getByLabelText(/Token budget/), { target: { value: "500" } });
    fireEvent.click(screen.getByRole("button", { name: "Save & resume" }));
    expect(onSet).toHaveBeenCalledWith(
      expect.objectContaining({ tokenBudget: 500, resume: true }),
    );
  });

  it("keeps a new Goal's text when its form is closed, and asks before dropping an edit", async () => {
    const opener = createRef<GoalRailHandle>();
    const form = (props: Partial<Parameters<typeof GoalRail>[0]> = {}) => (
      <GoalRail
        ref={opener}
        goal={null}
        outcome={null}
        turns={[]}
        enabled
        busy={false}
        skills={[]}
        onSet={async () => true}
        onPause={async () => {}}
        onResume={async () => {}}
        onContinue={async () => {}}
        onClear={async () => {}}
        onSelectEvidence={() => {}}
        {...props}
      />
    );
    const { rerender } = render(form());
    const text = () => screen.getByLabelText<HTMLTextAreaElement>("Outcome");
    act(() => opener.current?.openEditor());
    fireEvent.change(text(), { target: { value: "Ship the cart" } });
    fireEvent.click(screen.getByRole("button", { name: "Close Goal editor" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    act(() => opener.current?.openEditor());
    expect(text().value).toBe("Ship the cart");
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));

    rerender(form({ goal }));
    act(() => opener.current?.openEditor());
    expect(text().value).toBe(goal.objective);
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    const minutes = screen.getByLabelText<HTMLInputElement>(/minutes/i);
    fireEvent.change(minutes, { target: { value: "45" } });
    await act(async () =>
      fireEvent.click(screen.getByRole("button", { name: "Close Goal editor" })),
    );
    expect(minutes.value).toBe("45");
    fireEvent.change(text(), { target: { value: "Something else" } });
    await act(async () =>
      fireEvent.click(screen.getByRole("button", { name: "Close Goal editor" })),
    );
    expect(text().value).toBe("Something else");
    confirm.mockReturnValue(true);
    await act(async () =>
      fireEvent.click(screen.getByRole("button", { name: "Close Goal editor" })),
    );
    expect(screen.queryByRole("dialog")).toBeNull();
    confirm.mockRestore();
  });

  it("adds newly published reviews once, oldest first", () => {
    const first = review({ recordedAt: "2026-11-02T01:01:00Z" });
    const second = review({ recordedAt: "2026-11-02T01:02:00Z" });
    expect(mergeGoalReviews([first], [second, first])).toEqual([first, second]);
    expect(mergeGoalReviews([second], [first])).toEqual([first, second]);
  });
});
