import { act, renderHook } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { APPEARANCE_DEFAULTS } from "./appearance";
import { initI18n, setLocale } from "./i18n";
import { storedState } from "./storedState";
import { useAppearance } from "./useAppearance";

const APPEARANCE = "deepcode.desktop.appearance.v1";

/** What another window's write looks like from this one. */
function elsewhere(key: string, value: string, told = true) {
  localStorage.setItem(key, value);
  if (told) act(() => void window.dispatchEvent(new StorageEvent("storage", { key })));
}

afterEach(() => {
  vi.restoreAllMocks();
  localStorage.clear();
  window.dispatchEvent(new StorageEvent("storage", { key: null }));
});

it("follows another window's appearance and keeps it when changing one part", () => {
  const { result } = renderHook(() => useAppearance());
  elsewhere(APPEARANCE, JSON.stringify({ theme: "midnight", fontSize: 16 }));
  expect(result.current.appearance).toMatchObject({ theme: "midnight", fontSize: 16 });
  expect(document.documentElement.dataset.theme).toBe("midnight");

  // Its next change is stored, but the news has not arrived here yet.
  elsewhere(APPEARANCE, JSON.stringify({ theme: "paper", fontSize: 18 }), false);
  act(() => result.current.set("fontFamily", "Georgia"));
  expect(result.current.appearance).toMatchObject({
    theme: "paper",
    fontSize: 18,
    fontFamily: "Georgia",
  });
});

it("keeps every choice of this window when the storage is full", () => {
  const { result } = renderHook(() => useAppearance());
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
    throw new Error("QuotaExceededError");
  });
  act(() => result.current.set("theme", "dark"));
  act(() => result.current.set("fontSize", 18));
  expect(result.current.appearance).toEqual({
    ...APPEARANCE_DEFAULTS,
    theme: "dark",
    fontSize: 18,
  });
});

it("reads a choice an earlier version wrote as plain text", () => {
  localStorage.setItem("test.mode", "verbose");
  expect(storedState("test.mode", String).get()).toBe("verbose");
});

it("follows the language chosen in another window and tells the browser", () => {
  const i18n = initI18n();
  act(() => setLocale("en"));
  expect(document.documentElement.lang).toBe("en");
  elsewhere("deepcode.desktop.locale.v1", "zh-CN");
  expect(i18n.language).toBe("zh-CN");
  expect(document.documentElement.lang).toBe("zh-CN");
});
