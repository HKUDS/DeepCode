import { act, renderHook } from "@testing-library/react";
import { beforeEach, expect, it } from "vitest";

import {
  __resetPromptDraftsForTests as openNewWindow,
  isShared,
  usePromptDraft,
} from "./usePromptDraft";

const KEY = "deepcode.desktop.draft.s1";
const draft = () => renderHook(() => usePromptDraft("s1")).result;

beforeEach(() => {
  localStorage.clear();
  openNewWindow();
});

it("starts a new window from the last draft and leaves that one alone", () => {
  const first = draft();
  act(() => first.current.setPrompt("typed in window one"));
  openNewWindow();
  const second = draft();
  expect(second.current.prompt).toBe("typed in window one");

  // Window one writes on; what window two clears is its own.
  localStorage.setItem(KEY, "more in window one");
  act(() => second.current.setPrompt(""));
  expect(sessionStorage.getItem(KEY)).toBe("");
  expect(localStorage.getItem(KEY)).toBe("more in window one");
});

it("clears the last draft once it is sent", () => {
  const box = draft();
  act(() => box.current.setPrompt("sent"));
  act(() => box.current.setPrompt(""));
  openNewWindow();
  expect(draft().current.prompt).toBe("");
});

it("knows which files another window may still list", () => {
  const first = draft();
  act(() => first.current.edit(() => ({ attachments: ["/w/one.txt"] })));
  expect(isShared("s1", "/w/one.txt")).toBe(false);
  openNewWindow();
  const second = draft();
  expect(second.current.attachments).toEqual(["/w/one.txt"]);
  // For either window: the first one still lists it.
  expect(isShared("s1", "/w/one.txt")).toBe(true);
  act(() => second.current.edit(() => ({ attachments: ["/w/two.txt"] })));
  expect(isShared("s1", "/w/two.txt")).toBe(false);
});

it("shows what the page beside this one wrote", () => {
  const main = draft();
  act(() => main.current.setPrompt("here"));
  sessionStorage.setItem(KEY, "beside");
  act(() => {
    window.dispatchEvent(
      new StorageEvent("storage", { storageArea: sessionStorage, key: KEY }),
    );
  });
  expect(main.current.prompt).toBe("beside");
});

it("does not take a recalled message for one being typed", () => {
  const box = draft();
  act(() => box.current.record("/review"));
  act(() => box.current.browse("older"));
  expect(box.current).toMatchObject({ prompt: "/review", browsingHistory: true });
  act(() => box.current.setPrompt("/revie"));
  expect(box.current.browsingHistory).toBe(false);
});
