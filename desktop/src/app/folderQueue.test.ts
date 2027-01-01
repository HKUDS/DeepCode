import { expect, it } from "vitest";

import type { Thread } from "../generated/app-server";
import { folderHolder } from "./folderQueue";

const session = (id: string, change: Partial<Thread> = {}) =>
  ({
    id,
    projectId: "p1",
    status: "running",
    queued: false,
    worktreePath: null,
    ...change,
  }) as Thread;

it("names the Session that has the folder a queued one waits for", () => {
  const first = session("first");
  const second = session("second", { queued: true });
  const third = session("third", { queued: true });
  expect(folderHolder(second, [third, first, second])).toBe(first);
  expect(folderHolder(first, [first, second])).toBeNull();

  const asking = session("asking", { status: "waiting" });
  expect(folderHolder(second, [asking, second])).toBe(asking);
});

it("names nobody when the wait is not for the folder", () => {
  const asking = session("asking", { status: "waiting" });
  const second = session("second", { queued: true });
  const third = session("third", { queued: true });
  expect(folderHolder(second, [second, third])).toBeNull();
  const apart = session("apart", { queued: true, worktreePath: "/tmp/apart" });
  expect(folderHolder(apart, [asking, apart])).toBeNull();
  const elsewhere = session("elsewhere", { queued: true, projectId: "p2" });
  expect(folderHolder(elsewhere, [asking, elsewhere])).toBeNull();
});
