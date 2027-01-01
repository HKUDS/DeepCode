import { cleanup, fireEvent, render, renderHook, screen } from "@testing-library/react";
import { useState } from "react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { useEscapeLayer } from "../../app/escapeLayer";
import { initI18n } from "../../app/i18n";
import type { Thread } from "../../generated/app-server";
import { SessionRow } from "./SessionRow";

const thread = {
  id: "thread-1",
  projectId: "project-1",
  parentThreadId: null,
  title: "Recovered task",
  mode: "code",
  status: "idle",
  model: null,
  connectionId: null,
  reasoningEffort: null,
  contextWindow: null,
  accessPresetOverride: null,
  workspacePath: "/workspace",
  worktreePath: null,
  createdAt: "2026-07-16T00:00:00Z",
  updatedAt: "2026-07-16T00:00:00Z",
  archivedAt: null,
} as Thread;

beforeEach(() => {
  initI18n();
});
afterEach(cleanup);

function Row({ title = thread.title, onRename = vi.fn() }) {
  const [renaming, setRenaming] = useState<string | null>(null);
  return (
    <SessionRow
      thread={{ ...thread, title }}
      active={false}
      mood="idle"
      busy={false}
      renaming={renaming}
      onRenaming={setRenaming}
      onSelect={vi.fn()}
      onRename={onRename}
      onArchive={vi.fn()}
      onDelete={vi.fn()}
    />
  );
}

const more = () => screen.getByRole("button", { name: "Session actions for Recovered task" });
const press = (key: string) => fireEvent.keyDown(document.activeElement!, { key });

it("closes its menu on Escape without closing the drawer or dialog around it", () => {
  // The layer underneath, as the narrow layout's drawer registers it.
  const closeDrawer = vi.fn();
  renderHook(() => useEscapeLayer(closeDrawer, true));
  render(<Row />);

  fireEvent.click(more());
  expect(screen.getByRole("menu")).toBeTruthy();
  press("Escape");

  expect(screen.queryByRole("menu")).toBeNull();
  expect(closeDrawer).not.toHaveBeenCalled();
});

it("can be used with the keyboard alone and gives the focus back", () => {
  render(<Row />);
  more().focus();
  fireEvent.click(more());
  expect(document.activeElement?.textContent).toBe("Rename");
  press("ArrowDown");
  expect(document.activeElement?.textContent).toBe("Archive");
  press("ArrowUp");
  press("ArrowUp");
  expect(document.activeElement?.textContent).toBe("Delete permanently");
  press("Escape");
  expect(document.activeElement).toBe(more());

  fireEvent.click(more());
  fireEvent.click(screen.getByRole("menuitem", { name: "Rename" }));
  expect(document.activeElement).toBe(screen.getByLabelText("Rename Session"));
  press("Escape");
  expect(screen.queryByLabelText("Rename Session")).toBeNull();
  expect(document.activeElement).toBe(more());
});

it("renames from the name it shows, and saves nothing when that stays", () => {
  const onRename = vi.fn();
  render(<Row title="Fork of New task" onRename={onRename} />);
  fireEvent.click(screen.getByRole("button", { name: /^Session actions/ }));
  fireEvent.click(screen.getByRole("menuitem", { name: "Rename" }));
  const input = screen.getByLabelText<HTMLInputElement>("Rename Session");
  expect(input.value).toBe("Fork of New Session");
  fireEvent.submit(input);
  expect(onRename).not.toHaveBeenCalled();
  expect(screen.queryByLabelText("Rename Session")).toBeNull();
});
