import { expect, it } from "vitest";

import type { Thread } from "../generated/app-server";
import { isBlankSession, UNTITLED_PAPER, UNTITLED_SESSION } from "./sessionTitle";

const blank = {
  title: UNTITLED_SESSION,
  mode: "code",
  status: "idle",
  parentThreadId: null,
  createdAt: "2026-12-29T03:37:49Z",
  updatedAt: "2026-12-29T03:37:49Z",
} as Thread;

it("counts only an untouched Session as blank", () => {
  expect(isBlankSession(blank)).toBe(true);
  expect(isBlankSession({ ...blank, mode: "paper", title: UNTITLED_PAPER })).toBe(true);
  for (const change of [
    { title: "Fix the build" },
    { mode: "paper" },
    { status: "running" },
    { parentThreadId: "thread-1" },
    { updatedAt: "2026-12-29T04:00:00Z" },
  ] as Partial<Thread>[]) {
    expect(isBlankSession({ ...blank, ...change })).toBe(false);
  }
});
