import { act, renderHook, waitFor } from "@testing-library/react";
import { expect, it } from "vitest";

import { __setLocaleForTests, initI18n } from "../../app/i18n";
import type { SkillInfo } from "../../generated/app-server";
import type { ClientRuntime } from "../../rpc/contracts";
import { useSkillManagement } from "./useSkillManagement";

initI18n();
__setLocaleForTests("en");

const skill = { id: "sk_1", name: "tidy", revision: "r1", enabled: false } as SkillInfo;

function runtime() {
  let skills = [skill];
  return {
    request: async (method: string) => {
      if (method === "skill/read") return { skill };
      if (method === "skills/delete") skills = [];
      // The other place still turns it off.
      return { skills, warnings: [], catalogRevision: "", authoringSkillId: null };
    },
    onNotification: async () => () => undefined,
  } as unknown as ClientRuntime;
}

it("is ready again after the open Skill was deleted", async () => {
  const client = runtime();
  const { result } = renderHook(() => useSkillManagement(client, "project-1"));
  await waitFor(() => expect(result.current.skills).toHaveLength(1));
  await act(() => result.current.selectSkill("sk_1"));
  await act(() => result.current.deleteSkill("sk_1"));
  expect(result.current).toMatchObject({
    skills: [],
    selectedSkill: null,
    loading: false,
    error: null,
  });
});

it("says why a Skill stays off", async () => {
  const client = runtime();
  const { result } = renderHook(() => useSkillManagement(client, "project-1"));
  await waitFor(() => expect(result.current.skills).toHaveLength(1));
  await act(() => result.current.setEnabled("sk_1", true, "user"));
  expect(result.current.error).toContain("turned off in “This project”");
  expect(result.current.loading).toBe(false);
});
