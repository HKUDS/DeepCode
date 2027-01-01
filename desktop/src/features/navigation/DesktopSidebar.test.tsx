import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ComponentProps } from "react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import type { Mood } from "../../app/attention";
import { initI18n } from "../../app/i18n";
import { Dialog } from "../../components/Dialog";
import type { Project, Thread } from "../../generated/app-server";
import { initialRuntimeStatus } from "../../app/workspaceState";
import { MOOD_LABELS } from "../pet/moodLabels";
import { DesktopSidebar } from "./DesktopSidebar";

const shop: Project = {
  id: "proj_shop",
  canonicalPath: "/work/shop",
  folderExists: true,
  displayName: "shop",
  trustState: "trusted",
  settings: {},
  createdAt: "2026-07-16T00:00:00Z",
  updatedAt: "2026-07-16T00:00:00Z",
  lastOpenedAt: "2026-07-16T00:00:00Z",
};
const blog: Project = { ...shop, id: "proj_blog", canonicalPath: "/work/blog", displayName: "blog" };

const session = (id: string, change: Partial<Thread> = {}) =>
  ({
    id,
    projectId: shop.id,
    title: id,
    status: "idle",
    workspacePath: "/work/shop",
    updatedAt: "2026-07-16T00:00:00Z",
    ...change,
  }) as Thread;

function sidebar(change: Partial<ComponentProps<typeof DesktopSidebar>> = {}) {
  return (
    <DesktopSidebar
      projects={[shop, blog]}
      threads={[session("one")]}
      moods={new Map<string, Mood>()}
      loaded
      selectedProjectId={shop.id}
      selectedThreadId={null}
      query=""
      busy={false}
      runtime={initialRuntimeStatus}
      destination="threads"
      settingsOpen={false}
      onDestination={vi.fn()}
      onOpenSettings={vi.fn()}
      onQueryChange={vi.fn()}
      onOpenProject={vi.fn()}
      onSelectProject={vi.fn()}
      onRenameProject={vi.fn()}
      onTrustProject={vi.fn()}
      onRemoveProject={vi.fn()}
      onCreateThread={vi.fn()}
      onSelectThread={vi.fn()}
      onRenameThread={vi.fn()}
      onArchiveThread={vi.fn()}
      onDeleteThread={vi.fn()}
      {...change}
    />
  );
}

beforeEach(() => {
  localStorage.clear();
  initI18n();
});
afterEach(cleanup);

it("renames a project in its row and gives the focus back", async () => {
  const onRenameProject = vi.fn(async () => {});
  render(sidebar({ onRenameProject }));
  fireEvent.click(screen.getByRole("button", { name: "Project actions for shop" }));
  fireEvent.click(screen.getByRole("menuitem", { name: "Rename" }));
  const input = screen.getByLabelText("Rename project");
  fireEvent.change(input, { target: { value: " Corner shop " } });
  fireEvent.submit(input);

  expect(onRenameProject).toHaveBeenCalledWith(shop.id, "Corner shop");
  await waitFor(() =>
    expect(document.activeElement).toBe(
      screen.getByRole("button", { name: "Project actions for shop" }),
    ),
  );
});

it("does not offer to remove a project whose Session is at work", () => {
  render(sidebar({ threads: [session("one", { status: "waiting" })] }));
  for (const [project, blocked] of [["shop", true], ["blog", false]] as const) {
    fireEvent.click(screen.getByRole("button", { name: `Project actions for ${project}` }));
    const remove = screen.getByRole<HTMLButtonElement>("menuitem", { name: "Remove from the list" });
    expect(remove.disabled).toBe(blocked);
    fireEvent.keyDown(document.activeElement!, { key: "Escape" });
  }
});

it("says in its row that a project's folder is gone", () => {
  render(sidebar({ projects: [shop, { ...blog, folderExists: false }] }));
  expect(screen.getByRole("button", { name: "blog Missing" })).toBeTruthy();
  expect(screen.getByRole("button", { name: "shop" })).toBeTruthy();
});

it("shows on a folded project the most pressing mark of its Sessions", () => {
  const moods = new Map<string, Mood>([
    ["one", "working"],
    ["two", "done"],
    ["three", "idle"],
  ]);
  render(sidebar({ threads: [session("one"), session("two"), session("three")], moods }));
  const open = screen.getByRole("button", { name: "shop" });
  expect(within(open).queryByRole("img")).toBeNull();
  fireEvent.click(open);
  expect(within(open).getByRole("img", { name: MOOD_LABELS.done })).toBeTruthy();
});

it("puts a Session whose Automation run is blocked under what waits for you", () => {
  render(sidebar({ threads: [session("stuck", { blocked: true }), session("one")] }));
  const waiting = screen.getByRole("region", { name: "Waiting for you" });
  const names = within(waiting).getAllByRole("button", { name: /^Open Session/ });
  expect(names.map((row) => row.getAttribute("aria-label"))).toEqual(["Open Session stuck"]);
  expect(names[0].querySelector("[data-status]")?.getAttribute("data-status")).toBe("waiting");
  expect(screen.getAllByRole("button", { name: "Open Session stuck" })).toHaveLength(1);
});

it("keeps a half-typed name when its Session moves to the top of the list", () => {
  const view = render(sidebar({ threads: [session("one", { status: "running" })] }));
  fireEvent.click(screen.getByRole("button", { name: "Session actions for one" }));
  fireEvent.click(screen.getByRole("menuitem", { name: "Rename" }));
  fireEvent.change(screen.getByLabelText("Rename Session"), { target: { value: "My new na" } });

  view.rerender(sidebar({ threads: [session("one", { status: "waiting" })] }));

  const input = within(screen.getByRole("region", { name: "Waiting for you" }))
    .getByLabelText<HTMLInputElement>("Rename Session");
  expect(input.value).toBe("My new na");
  expect(document.activeElement).toBe(input);
  // The rest is added to it, and does not replace it.
  expect([input.selectionStart, input.selectionEnd]).toEqual([9, 9]);
});

it("folds another project in place, and opens one that is folded or empty", () => {
  const onSelectProject = vi.fn();
  const threads = [session("one"), session("post", { projectId: blog.id })];
  const view = render(sidebar({ threads, onSelectProject }));
  const row = screen.getByRole("button", { name: "blog" });
  fireEvent.click(row);
  expect(onSelectProject).toHaveBeenCalledTimes(1);
  expect(row.getAttribute("aria-expanded")).toBe("true");
  fireEvent.click(row);
  expect(onSelectProject).toHaveBeenCalledTimes(1);
  expect(row.getAttribute("aria-expanded")).toBe("false");

  fireEvent.click(row);
  view.rerender(sidebar({ onSelectProject }));
  fireEvent.click(row);
  expect(onSelectProject).toHaveBeenCalledTimes(3);
});

it("unfolds the open project for a new Session", () => {
  const onCreateThread = vi.fn();
  render(sidebar({ onCreateThread }));
  const row = screen.getByRole("button", { name: "shop" });
  fireEvent.click(row);
  expect(row.getAttribute("aria-expanded")).toBe("false");
  fireEvent.click(screen.getByRole("button", { name: /^New Session/ }));
  expect(onCreateThread).toHaveBeenCalledTimes(1);
  expect(row.getAttribute("aria-expanded")).toBe("true");
});

it("tells projects of the same name apart by where they lie", () => {
  const at = (canonicalPath: string) => ({
    ...shop,
    id: canonicalPath,
    canonicalPath,
    displayName: "web",
  });
  const paths = ["/work/one/web", "/work/two/web", "/old/two/web"];
  render(sidebar({ projects: [blog, ...paths.map(at)] }));
  const rows = screen.getAllByRole("button", { name: /^web/ });
  expect(rows.map((row) => row.textContent?.trim())).toEqual(["web one", "web work/two", "web old/two"]);
  expect(screen.getByRole("button", { name: "blog" })).toBeTruthy();
});

it("keeps the Enter that opens a found Session from pressing what has the focus next", () => {
  const onSelectThread = vi.fn();
  render(sidebar({ query: "one", onSelectThread }));
  const pressed = fireEvent.keyDown(screen.getByLabelText("Search Sessions"), { key: "Enter" });
  expect(onSelectThread).toHaveBeenCalledWith("one");
  expect(pressed).toBe(false);
});

it("finds an untitled Session by the name it shows", () => {
  render(sidebar({ threads: [session("one", { title: "New task" })], query: "new session" }));
  expect(screen.getByRole("button", { name: "Open Session New Session" })).toBeTruthy();
});

it("takes its shortcuts from this computer's command key, and not behind a dialog", () => {
  const onCreateThread = vi.fn();
  const view = render(sidebar({ onCreateThread }));
  // jsdom is not a Mac: there the command key is Ctrl.
  fireEvent.keyDown(window, { key: "n", metaKey: true });
  expect(onCreateThread).not.toHaveBeenCalled();
  fireEvent.keyDown(window, { key: "n", ctrlKey: true });
  expect(onCreateThread).toHaveBeenCalledTimes(1);

  view.rerender(
    <>
      {sidebar({ onCreateThread })}
      <Dialog label="Question" onClose={vi.fn()}>
        <button type="button">Yes</button>
      </Dialog>
    </>,
  );
  fireEvent.keyDown(window, { key: "n", ctrlKey: true });
  expect(onCreateThread).toHaveBeenCalledTimes(1);
});
