import { expect, it } from "vitest";

import type { FileEntry } from "../../generated/app-server";
import { matchingFiles, promptTokenAt } from "./promptSuggestions";

const at = (value: string, caret = value.length) => promptTokenAt(value, caret);

it("finds the command, file or skill being typed", () => {
  expect(at("/re")).toEqual({ kind: "/", start: 0, query: "re" });
  expect(at("/rename x")).toBeNull();
  expect(at("fix @src/ma")).toEqual({ kind: "@", start: 4, query: "src/ma" });
  expect(at("看看@re")).toEqual({ kind: "@", start: 2, query: "re" });
  expect(at("use $rev then", 8)).toEqual({ kind: "$", start: 4, query: "rev" });
  expect(at("mail me@example.com")).toBeNull();
  expect(at("fix @a ")).toBeNull();
});

it("puts names before paths and keeps hidden files out until asked for", () => {
  const entries = ["tests/test_restock.py", "a/restock/notes.md", "restock.py", ".env"].map(
    (path) =>
      ({ path, name: path.split("/").at(-1), kind: "file", hidden: path === ".env" }) as FileEntry,
  );
  const paths = (query: string) => matchingFiles(entries, query).map((entry) => entry.path);
  expect(paths("rest")).toEqual(["restock.py", "tests/test_restock.py", "a/restock/notes.md"]);
  expect(paths("tests/")).toEqual(["tests/test_restock.py"]);
  expect(paths(".e")).toEqual([".env"]);
});

it("goes on into a folder whose name has a space", () => {
  expect(at('see @"my docs/pl')).toEqual({ kind: "@", start: 4, query: "my docs/pl" });
  expect(at('see "my docs/plan.md" ')).toBeNull();
});
