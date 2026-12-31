import { readdirSync, readFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { afterEach, beforeEach, expect, it } from "vitest";

import { BrowserRuntimeError } from "../rpc/browserRuntime";
import { normalizeBridgeError } from "../rpc/tauriRuntime";
import { __setLocaleForTests, initI18n } from "./i18n";
import { SERVICE_TEXT, serviceText } from "./serviceText";

beforeEach(() => {
  initI18n();
  __setLocaleForTests("zh-CN");
});
afterEach(() => {
  __setLocaleForTests("en");
});

/** Source text with split strings joined and every value it fills in as {}. */
const plain = (source: string) =>
  source.replace(/"\s+f?"/g, "").replace(/\$?\{[^{}"\n]*\}/g, "{}");

it("has only sentences that the service or the browser runtime still writes", () => {
  const python = ["core", "app_server"].flatMap((folder) =>
    readdirSync(resolve("..", folder), { recursive: true, encoding: "utf8" })
      .filter((file) => file.endsWith(".py"))
      .map((file) => join("..", folder, file)),
  );
  const written = plain(
    [...python, "src/rpc/browserRuntime.ts"]
      .map((file) => readFileSync(resolve(file), "utf8"))
      .join("\n"),
  );
  expect(
    Object.keys(SERVICE_TEXT).filter((sentence) => !written.includes(plain(sentence))),
  ).toEqual([]);
});

it("puts back what the service filled in, also a sentence inside a sentence", () => {
  expect(serviceText("project path does not exist: /tmp/a (b)")).toBe(
    "找不到项目文件夹，它可能被移走或删除了：/tmp/a (b)",
  );
  expect(serviceText("Error calling LLM: Connection error.")).toBe(
    "调用模型失败：连接不上模型服务器。",
  );
  expect(serviceText("Invalid JSON in /tmp/a.json: Expecting ',': line 2")).toBe(
    "/tmp/a.json 的 JSON 写错了：Expecting ',': line 2",
  );
  expect(serviceText("disk is on fire\nGoal no longer exists")).toBe(
    "disk is on fire\n这个目标已经不在了。",
  );
  // Every value named in the Chinese is one the sentence has.
  for (const [english, chinese] of Object.entries(SERVICE_TEXT)) {
    const names = (text: string) => text.match(/\{\w+\}/g) ?? [];
    expect(names(english)).toEqual(expect.arrayContaining(names(chinese)));
  }
});

it("words what both runtimes raise, and leaves English alone", () => {
  const refused = "Stop the active or queued Turn before archiving this Session.";
  const raise = () => [
    new BrowserRuntimeError("CONFLICT", refused).message,
    normalizeBridgeError({ code: "CONFLICT", message: refused }).message,
  ];
  const chinese = "先停下正在做或排队的那一轮，再归档这个会话。";
  expect(raise()).toEqual([chinese, chinese]);
  __setLocaleForTests("en");
  expect(raise()).toEqual([refused, refused]);
});
