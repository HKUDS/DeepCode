import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { FileDiff, FileEntry, Item, Thread } from "../../generated/app-server";
import type { DesktopInspectorTab } from "../../app/useDesktopUi";
import {
  type ConfirmHandler,
  setConfirmHandler,
} from "../../platform/confirmAction";
import type { ClientRuntime } from "../../rpc/contracts";
import { initI18n } from "../../app/i18n";
import { Inspector } from "./Inspector";

initI18n();

vi.mock("../workbench/LocalMonacoEditor", () => ({
  default: ({
    value,
    onChange,
    options,
  }: {
    value?: string;
    onChange?(value: string | undefined): void;
    options: { readOnly: boolean };
  }) => (
    <textarea
      aria-label="File editor"
      value={value}
      readOnly={options.readOnly}
      onChange={(event) => onChange?.(event.target.value)}
    />
  ),
}));

const thread: Thread = {
  id: "thread-1",
  projectId: "project-1",
  parentThreadId: null,
  title: "Thread",
  mode: "code",
  status: "idle",
  model: null,
  connectionId: null,
  reasoningEffort: null,
  contextWindow: null,
  accessPresetOverride: null,
  workspacePath: "/workspace/thread-1",
  worktreePath: null,
  createdAt: "2026-07-16T00:00:00Z",
  updatedAt: "2026-07-16T00:00:00Z",
  archivedAt: null,
};

function diff(path: string): FileDiff {
  return {
    path,
    originalPath: null,
    status: "modified",
    binary: false,
    additions: 1,
    deletions: 1,
    revision: `rev-${path}`,
    hunks: [],
  };
}

function entry(path: string, kind: FileEntry["kind"] = "file"): FileEntry {
  const name = path.split("/").at(-1) ?? path;
  return { path, name, kind, size: 1, modifiedAt: null, hidden: false };
}

const fileChange: Item = {
  id: "item-1",
  threadId: "thread-1",
  turnId: "turn-1",
  ordinal: 1,
  kind: "file_change",
  status: "completed",
  summary: "main.ts",
  payload: {},
  createdAt: "2026-07-16T00:00:00Z",
  updatedAt: "2026-07-16T00:00:00Z",
};

function workbenchRuntime() {
  const request = vi.fn(async (method: string, params: { path?: string; query?: string }) => {
    switch (method) {
      case "file/list":
        return {
          entries:
            params.path === "src" || params.query
              ? [entry("src/inner.ts")]
              : [entry("src", "directory"), entry("main.ts")],
          truncated: false,
        };
      case "git/status":
        return { status: { branch: "main", entries: [] } };
      case "file/write":
        throw Object.assign(new Error("changed"), { code: "FILE_CHANGED" });
      case "git/diff":
        return { files: [diff("main.ts"), diff("other.ts")] };
      case "test/discover":
        return { commands: [] };
      case "file/read":
        return {
          file: {
            path: params.path,
            content: `saved ${params.path}`,
            byteSize: 1,
            sha256: "sha",
            lineCount: 1,
            truncated: false,
          },
        };
      default:
        throw new Error(method);
    }
  });
  return { request, runtime: { request } as unknown as ClientRuntime };
}

/** The same runtime with other answers for some methods. */
function answering(answers: Record<string, (params: { path?: string }) => unknown>) {
  const { request, runtime } = workbenchRuntime();
  const answer = request.getMockImplementation()!;
  request.mockImplementation((async (method: string, params: { path?: string }) =>
    method in answers
      ? answers[method](params)
      : answer(method, params)) as typeof answer);
  return { request, runtime };
}

function TestInspector({
  runtime,
  initialTab = "files",
  items = [],
  requestedFile = null,
  shown = thread,
  historyLoaded = true,
}: {
  runtime: ClientRuntime;
  shown?: Thread;
  historyLoaded?: boolean;
  items?: Item[];
  requestedFile?: string | null;
  initialTab?: DesktopInspectorTab;
}) {
  const [tab, setTab] = useState<DesktopInspectorTab>(initialTab);
  const [requested, setRequested] = useState(requestedFile);
  return (
    <>
      <a onClick={() => setRequested("src/linked.ts")}>link in an answer</a>
      <Inspector
        runtime={runtime}
        thread={shown}
        trusted
        historyLoaded={historyLoaded}
        turns={[]}
        items={items}
        workflows={[]}
        artifacts={[]}
        selectedItemId={null}
        tab={tab}
        onSelectItem={vi.fn()}
        onTabChange={setTab}
        onDirtyChange={vi.fn()}
        requestedFile={requested}
        onFileOpened={() => setRequested(null)}
        onClose={vi.fn()}
      />
    </>
  );
}

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe("Inspector", () => {
  it("opens the file an answer links to", async () => {
    const { request, runtime } = workbenchRuntime();
    render(<TestInspector runtime={runtime} requestedFile="src/linked.ts" />);
    const editor = await screen.findByLabelText<HTMLTextAreaElement>("File editor");
    await waitFor(() => expect(editor.value).toBe("saved src/linked.ts"));
    expect(request).toHaveBeenCalledWith(
      "file/read",
      expect.objectContaining({ path: "src/linked.ts" }),
    );
  });

  it("locks the editor until a linked file is there, also over the list", async () => {
    let release!: () => void;
    const { runtime } = answering({
      "file/read": async ({ path }) => {
        if (path === "src/linked.ts") {
          await new Promise<void>((resolve) => (release = resolve));
        }
        return { file: { path, content: path, sha256: "sha", truncated: false } };
      },
    });
    render(<TestInspector runtime={runtime} />);
    fireEvent.click(await screen.findByRole("button", { name: /main\.ts/ }));
    const before = await screen.findByLabelText<HTMLTextAreaElement>("File editor");
    expect(before.readOnly).toBe(false);
    fireEvent.click(screen.getByText("link in an answer"));
    expect(before.readOnly).toBe(true);
    release();
    await screen.findByTitle("src/linked.ts");
    const after = screen.getByLabelText<HTMLTextAreaElement>("File editor");
    expect(after.readOnly).toBe(false);
    // Another editor, whose undo does not lead back to the other file.
    expect(after).not.toBe(before);

    fireEvent.click(screen.getByRole("button", { name: "All files" }));
    fireEvent.click(screen.getByText("link in an answer"));
    release();
    expect(await screen.findByLabelText("File editor")).toBeTruthy();
  });

  it("keeps an unsaved draft when a change is opened in the editor", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    const { request, runtime } = workbenchRuntime();
    render(<TestInspector runtime={runtime} />);

    fireEvent.click(await screen.findByRole("button", { name: /main\.ts/ }));
    const editor = (await screen.findByLabelText(
      "File editor",
    )) as HTMLTextAreaElement;
    await waitFor(() => expect(editor.value).toBe("saved main.ts"));
    fireEvent.change(editor, { target: { value: "my edit" } });

    // The open file itself: back to its draft, nothing to confirm.
    fireEvent.click(screen.getByRole("tab", { name: /changes/ }));
    fireEvent.click(
      (await screen.findAllByRole("button", { name: "Open in editor" }))[0],
    );
    expect(
      ((await screen.findByLabelText("File editor")) as HTMLTextAreaElement)
        .value,
    ).toBe("my edit");
    expect(confirm).not.toHaveBeenCalled();

    // Another file asks first, and declining keeps the draft.
    fireEvent.click(screen.getByRole("tab", { name: /changes/ }));
    fireEvent.click(
      (await screen.findAllByRole("button", { name: "Open in editor" }))[1],
    );
    await waitFor(() => expect(confirm).toHaveBeenCalledTimes(1));
    expect(
      ((await screen.findByLabelText("File editor")) as HTMLTextAreaElement)
        .value,
    ).toBe("my edit");
    expect(
      request.mock.calls.filter(([method]) => method === "file/read"),
    ).toHaveLength(1);
  });

  it("shows only the selected tab after leaving Artifacts", async () => {
    const { runtime } = workbenchRuntime();
    render(<TestInspector runtime={runtime} initialTab="artifacts" />);
    const artifactsEmpty = "Verified workflow outputs will appear here.";
    expect(screen.getByText(artifactsEmpty)).toBeTruthy();

    for (const name of [/^files/, /^tests/, /^terminal/, /^changes/]) {
      fireEvent.click(screen.getByRole("tab", { name }));
      await waitFor(() =>
        expect(screen.getByRole("tab", { name }).getAttribute("aria-selected")).toBe("true"),
      );
      expect(screen.queryByText(artifactsEmpty)).toBeNull();
    }

    // With no workflow there is nothing to go back to.
    expect(screen.queryByRole("tab", { name: /^artifacts/ })).toBeNull();
  });

  it("reads the folder again when a Turn has changed a file", async () => {
    const { request, runtime } = workbenchRuntime();
    const { rerender } = render(<TestInspector runtime={runtime} initialTab="changes" />);
    await screen.findByText("other.ts");
    const reads = () => request.mock.calls.filter(([method]) => method === "git/diff").length;
    expect(reads()).toBe(1);
    rerender(<TestInspector runtime={runtime} initialTab="changes" items={[fileChange]} />);
    await waitFor(() => expect(reads()).toBe(2));
  });

  it("reads the folder of a Session at once, when its history is in, then one by one", async () => {
    let release!: () => void;
    const held = new Promise<void>((resolve) => (release = resolve));
    const { request, runtime } = answering({
      "git/diff": async () => {
        await held;
        return { files: [diff("main.ts")] };
      },
    });
    const reads = () => request.mock.calls.filter(([method]) => method === "git/diff").length;
    const at = (historyLoaded: boolean, changes: number) => (
      <TestInspector
        runtime={runtime}
        initialTab="changes"
        historyLoaded={historyLoaded}
        items={Array.from({ length: changes }, () => fileChange)}
      />
    );
    const { rerender } = render(at(false, 0));
    rerender(at(false, 1));
    expect(reads()).toBe(1);
    rerender(at(true, 1));
    expect(reads()).toBe(2);
    rerender(at(true, 2));
    rerender(at(true, 3));
    expect(reads()).toBe(2);
    release();
    await waitFor(() => expect(reads()).toBe(3));
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Refresh" })).toHaveProperty("disabled", false),
    );
    expect(reads()).toBe(3);
  });

  it("reads the folder again when the connection is back", async () => {
    const { request, runtime } = workbenchRuntime();
    const reads = () => request.mock.calls.filter(([method]) => method === "git/diff").length;
    const { rerender } = render(<TestInspector runtime={runtime} />);
    await waitFor(() => expect(reads()).toBe(1));
    rerender(<TestInspector runtime={runtime} historyLoaded={false} />);
    rerender(<TestInspector runtime={runtime} />);
    await waitFor(() => expect(reads()).toBe(2));
  });

  it("reads the folder again when a tab is opened", async () => {
    const { request, runtime } = workbenchRuntime();
    render(<TestInspector runtime={runtime} initialTab="terminal" />);
    const reads = () => request.mock.calls.filter(([method]) => method === "git/diff").length;
    await waitFor(() => expect(reads()).toBe(1));
    fireEvent.click(screen.getByRole("tab", { name: /^changes/ }));
    await waitFor(() => expect(reads()).toBe(2));
  });

  it("lists every changed file, also one whose content is not shown", async () => {
    const file = (path: string, more: Partial<FileDiff>) => ({
      ...diff(path),
      additions: 0,
      deletions: 0,
      ...more,
    });
    const { runtime } = answering({
      "git/diff": () => ({
        files: [
          file("lock.json", { status: "untracked", additions: 4500 }),
          file("docs/GUIDE.md", { status: "renamed", originalPath: "README.md" }),
          file("inner/", { status: "untracked" }),
          ...Array.from({ length: 497 }, (_, index) => file(`${index}.ts`, {})),
        ],
      }),
    });
    render(<TestInspector runtime={runtime} initialTab="changes" />);
    expect(await screen.findByText("Too much to show here.")).toBeTruthy();
    expect(screen.getByText("README.md → GUIDE.md")).toBeTruthy();
    expect(screen.getByText(". → docs")).toBeTruthy();
    expect(screen.getByText(/^Only the first 500/)).toBeTruthy();
    // A repository inside the project is not one file to discard.
    expect(screen.getByText(/^A Git repository of its own/)).toBeTruthy();
    expect(screen.getAllByText("inner")).toHaveLength(1);
    expect(screen.getAllByRole("button", { name: "Discard file" })).toHaveLength(499);
    // 500 rows take a busy computer longer than the usual five seconds.
  }, 20_000);

  it("keeps no row of a file that is listed twice, deleted and new", async () => {
    const twice: FileDiff[] = [
      { ...diff("app.py"), status: "deleted" },
      { ...diff("app.py"), status: "untracked" },
    ];
    let files = [diff("README.md"), twice[0], diff("aaa.txt"), twice[1]];
    const { runtime } = answering({ "git/diff": () => ({ files }) });
    render(<TestInspector runtime={runtime} initialTab="changes" />);
    await screen.findByText("README.md");

    const rows = () =>
      screen.getAllByText("app.py").map((name) => name.dataset.status);
    files = [twice[0], diff("aaa.txt"), twice[1]];
    fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
    await waitFor(() => expect(screen.queryByText("README.md")).toBeNull());
    expect(rows()).toEqual(["deleted", "untracked"]);
  });

  it("asks before it removes a worktree, and names the branch that stays", async () => {
    const confirm = vi.fn<ConfirmHandler>(async () => true);
    const previous = setConfirmHandler(confirm);
    try {
      const { request, runtime } = answering({
        "git/status": () => {
          throw new Error("cannot be read");
        },
        "git/worktree/remove": () => ({}),
      });
      render(
        <TestInspector
          runtime={runtime}
          initialTab="changes"
          shown={{ ...thread, worktreePath: "/copies/thread-1" }}
        />,
      );
      expect(await screen.findByText("Changes cannot be shown")).toBeTruthy();
      const remove = screen.getByRole("button", { name: "Clean worktree" });
      fireEvent.click(remove);
      await waitFor(() =>
        expect(request).toHaveBeenCalledWith(
          "git/worktree/remove",
          expect.objectContaining({ force: true }),
        ),
      );
      expect(confirm).toHaveBeenLastCalledWith(
        expect.stringMatching(/discard its uncommitted changes.*deepcode\/thread-1.*Git ignores/),
        expect.objectContaining({ destructive: true }),
      );

      const answer = request.getMockImplementation()!;
      request.mockImplementation(async (method, params) =>
        method === "git/status"
          ? { status: { branch: "deepcode/thread-1", entries: [] } }
          : answer(method, params),
      );
      fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
      await screen.findByText("deepcode/thread-1");
      await waitFor(() => expect(remove).toHaveProperty("disabled", false));
      fireEvent.click(remove);
      await waitFor(() =>
        expect(request).toHaveBeenCalledWith(
          "git/worktree/remove",
          expect.objectContaining({ force: false }),
        ),
      );
      expect(confirm).toHaveBeenLastCalledWith(
        expect.stringMatching(/^Remove this worktree\? .*deepcode\/thread-1.*Git ignores/),
        expect.objectContaining({ destructive: true }),
      );
    } finally {
      setConfirmHandler(previous);
    }
  });

  it("offers a file that is not text for download and stays in the list", async () => {
    const { runtime } = answering({
      "file/list": () => ({
        entries: [entry("main.ts"), entry("pic.png")],
        truncated: false,
      }),
      "file/read": ({ path }) => {
        if (path === "pic.png") {
          throw Object.assign(new Error("not text: pic.png"), { code: "BINARY_FILE" });
        }
        return { file: { path, content: "text", sha256: "sha", truncated: false } };
      },
    });
    const downloadFile = vi.fn(async () => {});
    runtime.downloadFile = downloadFile;
    render(<TestInspector runtime={runtime} />);
    fireEvent.click(await screen.findByRole("button", { name: "main.ts" }));
    fireEvent.click(await screen.findByRole("button", { name: "All files" }));
    fireEvent.click(screen.getByRole("button", { name: "pic.png" }));
    expect((await screen.findByRole("alert")).textContent).toContain("pic.png");
    expect(screen.queryByLabelText("File editor")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Download" }));
    expect(downloadFile).toHaveBeenCalledWith("thread-1", "pic.png");
  });

  it("says when a search finds nothing and when a folder is listed in part", async () => {
    let answerSearch!: (result: unknown) => void;
    const { runtime } = answering({
      "file/list": (params) =>
        "query" in params
          ? new Promise((resolve) => {
              answerSearch = resolve;
            })
          : params.path === "src"
            ? { entries: [entry("src/inner.ts")], truncated: true }
            : { entries: [entry("src", "directory")], truncated: false },
    });
    render(<TestInspector runtime={runtime} />);
    fireEvent.click(await screen.findByRole("button", { name: "src" }));
    expect(await screen.findByText(/^File list limited/)).toBeTruthy();

    fireEvent.change(screen.getByLabelText("Find a file"), { target: { value: "zzz" } });
    expect(screen.queryByText("No matching file.")).toBeNull();
    answerSearch({ entries: [], truncated: false });
    expect(await screen.findByText("No matching file.")).toBeTruthy();
  });

  it("saves the open file with the keyboard", async () => {
    const { request, runtime } = workbenchRuntime();
    render(<TestInspector runtime={runtime} />);
    fireEvent.click(await screen.findByRole("button", { name: /main\.ts/ }));
    let editor = await screen.findByLabelText<HTMLTextAreaElement>("File editor");
    const save = () => fireEvent.keyDown(editor, { key: "s", ctrlKey: true });
    // Nothing to save yet, but the page is not saved either.
    expect(save()).toBe(false);
    expect(request).not.toHaveBeenCalledWith("file/write", expect.anything());
    // The folder may still be read, which takes a while in a large project.
    const answer = request.getMockImplementation()!;
    request.mockImplementation((method, params) =>
      method === "git/diff" ? new Promise(() => {}) : answer(method, params),
    );
    fireEvent.click(screen.getByRole("tab", { name: /^changes/ }));
    expect(screen.getByRole("button", { name: "Refresh" })).toHaveProperty("disabled", true);
    fireEvent.click(screen.getByRole("tab", { name: /^files/ }));
    editor = await screen.findByLabelText<HTMLTextAreaElement>("File editor");
    fireEvent.change(editor, { target: { value: "my edit" } });
    save();
    expect(request).toHaveBeenCalledWith(
      "file/write",
      expect.objectContaining({ content: "my edit" }),
    );
  });

  it("opens folders one at a time and finds files by name", async () => {
    const { request, runtime } = workbenchRuntime();
    render(<TestInspector runtime={runtime} />);
    fireEvent.click(await screen.findByRole("button", { name: "src" }));
    expect(await screen.findByRole("button", { name: "inner.ts" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "src" }));
    expect(screen.queryByRole("button", { name: "inner.ts" })).toBeNull();

    fireEvent.change(screen.getByLabelText("Find a file"), { target: { value: "inner" } });
    expect(await screen.findByRole("button", { name: /inner\.ts/ })).toBeTruthy();
    expect(request).toHaveBeenLastCalledWith("file/list", {
      threadId: "thread-1",
      query: "inner",
      limit: 100,
    });
  });

  it("lists a folder named like something every object has", async () => {
    const { runtime } = answering({
      "file/list": ({ path }) => ({
        entries: path
          ? [entry("constructor/inner.ts")]
          : [entry("constructor", "directory")],
        truncated: false,
      }),
    });
    render(<TestInspector runtime={runtime} />);
    const folder = await screen.findByRole("button", { name: "constructor" });
    expect(folder.getAttribute("aria-expanded")).toBe("false");
    fireEvent.click(folder);
    expect(await screen.findByRole("button", { name: "inner.ts" })).toBeTruthy();
  });

  it("offers a way out when the file changed on disk", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(true);
    const { runtime } = workbenchRuntime();
    render(<TestInspector runtime={runtime} />);
    fireEvent.click(await screen.findByRole("button", { name: /main\.ts/ }));
    const editor = (await screen.findByLabelText("File editor")) as HTMLTextAreaElement;
    fireEvent.change(editor, { target: { value: "my edit" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(await screen.findByRole("button", { name: "Overwrite" })).toBeTruthy();
    expect(editor.value).toBe("my edit");
    fireEvent.click(screen.getByRole("button", { name: "Reload" }));
    await waitFor(() => expect(editor.value).toBe("saved main.ts"));
    expect(confirm).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("button", { name: "Overwrite" })).toBeNull();
  });
});
