import { expect, it } from "vitest";

import type { Thread } from "../generated/app-server";
import { sessionMood, settleSeen } from "./attention";

const thread = (id: string, status: Thread["status"]) =>
  ({ id, status, projectId: "p", worktreePath: null }) as Thread;

it("marks work that ended while nobody looked, until someone looks", () => {
  const start = settleSeen(
    { working: [], unseen: [] },
    [thread("a", "running"), thread("b", "waiting"), thread("c", "idle")],
    [],
  );
  expect(start).toEqual({ working: ["a", "b"], unseen: [] });

  const ended = [thread("a", "idle"), thread("b", "failed"), thread("c", "idle")];
  const after = settleSeen(start, ended, []);
  expect(after).toEqual({ working: [], unseen: ["a", "b"] });
  expect(ended.map((one) => sessionMood(one, after.unseen))).toEqual([
    "done",
    "failed",
    "idle",
  ]);
  // The one on screen is seen at once, and looking at it clears the mark.
  expect(settleSeen(start, ended, ["a"]).unseen).toEqual(["b"]);
  expect(settleSeen(after, ended, ["b"]).unseen).toEqual(["a"]);
  // Nothing changed: the same object, so windows do not answer each other for ever.
  expect(settleSeen(after, ended, [])).toBe(after);
  // Work again, or a Session that is gone, takes the mark away.
  expect(settleSeen(after, [thread("a", "running")], [])).toEqual({
    working: ["a"],
    unseen: [],
  });
});

it("tells a queued Session from a working one", () => {
  expect(sessionMood(thread("a", "running"), [])).toBe("working");
  expect(sessionMood({ ...thread("b", "running"), queued: true }, [])).toBe("queued");
});

it("does not call a Session finished while its Automation run needs someone", () => {
  const blocked = { ...thread("a", "idle"), blocked: true };
  expect(sessionMood(blocked, ["a"])).toBe("waiting");
  expect(sessionMood({ ...blocked, status: "running" }, [])).toBe("working");
});
