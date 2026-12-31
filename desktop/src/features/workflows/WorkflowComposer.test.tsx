import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { WorkflowRun } from "../../generated/app-server";
import { __setLocaleForTests, initI18n } from "../../app/i18n";
import { WorkflowComposer } from "./WorkflowComposer";

initI18n();

const waiting: WorkflowRun = {
  id: "workflow-1",
  threadId: "thread-1",
  turnId: "turn-1",
  kind: "paper2code",
  status: "waiting",
  input: {},
  result: {},
  attempt: 2,
  retryOf: null,
  currentStage: "plan_review",
  progressCurrent: 1,
  progressTotal: 4,
  checkpoint: { interaction: { id: "interaction-1", request: {} } },
  createdAt: "2026-07-23T01:00:00Z",
  updatedAt: "2026-07-23T01:00:00Z",
  startedAt: "2026-07-23T01:00:00Z",
  completedAt: null,
  errorCode: null,
  errorMessage: null,
};

function composer(workflow: WorkflowRun | null, threadId = "thread-1") {
  return (
    <WorkflowComposer
      key={threadId}
      threadId={threadId}
      editable
      enabled
      busy={false}
      workflow={workflow}
      disabledReason={null}
      onPickFile={vi.fn(async () => null)}
      onStart={vi.fn(async () => undefined)}
      onRetry={vi.fn(async () => undefined)}
      onRespond={vi.fn(async () => undefined)}
      onInterrupt={vi.fn()}
    />
  );
}

describe("WorkflowComposer", () => {
  afterEach(() => {
    cleanup();
    __setLocaleForTests("en");
  });

  it("shows the Paper2Code controls in the interface language", () => {
    __setLocaleForTests("zh-CN");
    const { unmount } = render(composer(null));
    expect(screen.getByRole("tablist", { name: "论文从哪来" })).toBeTruthy();
    expect(screen.getByRole("tab", { name: "文件" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "开始" })).toBeTruthy();
    expect(screen.getByText(/不会每次都先问你/)).toBeTruthy();
    unmount();

    render(composer(waiting));
    expect(screen.getByText("第 2 次尝试")).toBeTruthy();
    expect(screen.getByText("看一下计划")).toBeTruthy();
    expect(screen.getByRole("button", { name: "同意，开始写" })).toBeTruthy();
  });

  it("keeps the text of each kind of source", () => {
    render(composer(null, "paper-kinds"));
    const pick = (name: string) => fireEvent.click(screen.getByRole("tab", { name }));
    const write = (value: string) =>
      fireEvent.change(screen.getByRole("textbox"), { target: { value } });
    pick("In your words");
    write("a small app");
    pick("In your words");
    expect(screen.getByDisplayValue("a small app")).toBeTruthy();
    pick("Link");
    expect(screen.queryByDisplayValue("a small app")).toBeNull();
    write("https://example.com");
    pick("In your words");
    expect(screen.getByDisplayValue("a small app")).toBeTruthy();
    pick("Link");
    expect(screen.getByDisplayValue("https://example.com")).toBeTruthy();
  });

  it("says why the last run failed in the interface language", () => {
    __setLocaleForTests("zh-CN");
    const errorMessage = "The code is written, but its tests did not pass.";
    render(composer({ ...waiting, status: "failed", errorMessage }));
    expect(screen.getByText("代码写完了，但测试没有通过。")).toBeTruthy();
  });

  it("keeps what is written for each paper Session", () => {
    const { rerender } = render(composer(null, "paper-a"));
    fireEvent.click(screen.getByRole("tab", { name: "In your words" }));
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "for A" } });
    rerender(composer(null, "paper-b"));
    expect(screen.queryByDisplayValue("for A")).toBeNull();
    rerender(composer(null, "paper-a"));
    expect(screen.getByDisplayValue("for A")).toBeTruthy();
  });
});
