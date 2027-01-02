import { describe, expect, it } from "vitest";

import { approvalView } from "./approvalView";

describe("approvalView", () => {
  it("shows an edit as the lines it changes", () => {
    expect(
      approvalView({
        toolName: "edit",
        arguments: {
          file_path: "/ws/a.py",
          old_string: "one\ntwo\nthree\nold\nend",
          new_string: "one\ntwo\nthree\nnew\nmore\nend",
          replace_all: true,
        },
      }),
    ).toEqual({
      kind: "edit",
      path: "/ws/a.py",
      everyMatch: true,
      joinsNext: false,
      lines: [
        { kind: "context", text: "two" },
        { kind: "context", text: "three" },
        { kind: "deletion", text: "old" },
        { kind: "addition", text: "new" },
        { kind: "addition", text: "more" },
        { kind: "context", text: "end" },
      ],
      rest: {},
    });
  });

  it("names every file of a patch and marks its lines", () => {
    const view = approvalView({
      toolName: "apply_patch",
      arguments: {
        patch:
          "*** Begin Patch\n*** Update File: a.py\n@@\n keep\n-old\n+new\n*** Delete File: b.py\n*** End Patch",
      },
    });
    expect(view).toMatchObject({
      kind: "patch",
      paths: ["a.py", "b.py"],
      lines: [
        { kind: "heading", text: "Update File: a.py" },
        { kind: "heading", text: "@@" },
        { kind: "context", text: "keep" },
        { kind: "deletion", text: "old" },
        { kind: "addition", text: "new" },
        { kind: "heading", text: "Delete File: b.py" },
      ],
    });
  });

  it("never drops an argument it does not show", () => {
    expect(
      approvalView({
        toolName: "bash",
        arguments: { command: "make", cwd: "/tmp", timeout: 5 },
      }),
    ).toEqual({ kind: "command", command: "make", folder: "/tmp", rest: { timeout: 5 } });
    expect(
      approvalView({ toolName: "mail", arguments: { to: "a", path: "b" } }),
    ).toEqual({ kind: "other", rest: { to: "a", path: "b" } });
    expect(approvalView({ toolName: "mail" })).toEqual({ kind: "other", rest: {} });
  });
});
