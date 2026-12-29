import { expect, it } from "vitest";

import type { Thread, Turn } from "../generated/app-server";
import { folderHolder, trackWork } from "./folderQueue";

const session = (id: string, change: Partial<Thread> = {}) =>
  ({ id, projectId: "p1", status: "running", worktreePath: null, ...change }) as Thread;
const turn = (threadId: string, id: string, status: Turn["status"]) =>
  ({ id, threadId, status }) as Turn;

it("tells a queued Session from the one that has the folder", () => {
  const first = session("first");
  const second = session("second");
  const working = trackWork(
    trackWork({}, turn("first", "t1", "running")),
    turn("second", "t2", "queued"),
  );
  expect(folderHolder(second, [first, second], working)).toBe(first);
  expect(folderHolder(first, [first, second], working)).toBeNull();
  // Nothing is claimed about Sessions whose Turns were never seen.
  expect(folderHolder(second, [first, second], {})).toBeNull();

  const asking = session("asking", { status: "waiting" });
  expect(folderHolder(second, [asking, second], {})).toBe(asking);
  const apart = session("apart", { worktreePath: "/tmp/apart" });
  expect(folderHolder(apart, [asking, apart], {})).toBeNull();
  const elsewhere = session("elsewhere", { projectId: "p2" });
  expect(folderHolder(elsewhere, [asking, elsewhere], {})).toBeNull();
});

it("forgets a Turn once it ends, and only that one", () => {
  const working = trackWork({}, turn("first", "t1", "running"));
  expect(trackWork(working, turn("first", "t2", "interrupted"))).toBe(working);
  expect(trackWork(working, turn("first", "t1", "completed"))).toEqual({});
});
