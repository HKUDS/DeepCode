import { expect, test } from "vitest";

import { agentDraft, agentPatch } from "./agentDraft";

test("a save writes only what was edited", () => {
  expect(agentPatch({ maxTokens: "4000" })).toEqual({
    agents: { defaults: { maxTokens: 4000 } },
  });
  expect(
    agentPatch({ defaultConnection: "", defaultModel: "m", planningModel: "" }),
  ).toEqual({
    agents: {
      defaults: { connection: null, provider: "auto", model: "m" },
      planning: { model: null },
    },
  });
});

test("an older file's provider name reads as the connection", () => {
  const draft = agentDraft({ defaults: { provider: "openrouter", model: "m" } });
  expect(draft.defaultConnection).toBe("openrouter");
  expect(agentDraft({ defaults: { provider: "auto" } }).defaultConnection).toBe("");
});
