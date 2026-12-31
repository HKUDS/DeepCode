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
import type { ClientRuntime } from "../../rpc/contracts";
import { Inspector } from "./Inspector";

vi.mock("../workbench/LocalMonacoEditor", () => ({
  default: ({
    value,
    onChange,
  }: {
    value?: string;
    onChange?(value: string | undefined): void;
  }) => (
    <textarea
      aria-label="File editor"
      value={value}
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

function TestInspector({
  runtime,
  initialTab = "files",
  items = [],
  requestedFile = null,
}: {
  runtime: ClientRuntime;
  items?: Item[];
  requestedFile?: string | null;
  initialTab?: DesktopInspectorTab;
}) {
  const [tab, setTab] = useState<DesktopInspectorTab>(initialTab);
  const [requested, setRequested] = useState(requestedFile);
  return (
    <Inspector
      runtime={runtime}
      thread={thread}
      trusted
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
