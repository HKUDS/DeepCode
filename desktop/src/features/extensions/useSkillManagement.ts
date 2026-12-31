import { useCallback, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import type {
  ConfigScope,
  SkillDetail,
} from "../../generated/app-server";
import { configScopeLabel } from "../../app/configScope";
import type { ClientRuntime } from "../../rpc/contracts";
import { useSkillCatalog } from "../skills/useSkillCatalog";

interface SkillManagementState {
  projectId: string | null;
  selectedSkill: SkillDetail | null;
  loading: boolean;
  error: string | null;
}

const emptyState: SkillManagementState = {
  projectId: null,
  selectedSkill: null,
  loading: false,
  error: null,
};

function message(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

export function useSkillManagement(
  runtime: ClientRuntime,
  projectId: string | null,
) {
  const { t } = useTranslation();
  const catalog = useSkillCatalog(runtime, projectId);
  const refreshCatalog = catalog.refresh;
  const replaceCatalog = catalog.replace;
  const [state, setState] = useState<SkillManagementState>(emptyState);
  const generation = useRef(0);

  useEffect(
    () => () => {
      generation.current += 1;
    },
    [projectId],
  );

  useEffect(() => {
    const selected = state.selectedSkill;
    if (!selected || state.projectId !== projectId) return;
    const current = catalog.skills.find((skill) => skill.id === selected.id);
    if (current?.revision === selected.revision) return;
    // The generation stays: a change under way, such as this Skill's own
    // deletion, still has to end the loading state.
    setState((value) => ({ ...value, selectedSkill: null }));
  }, [catalog.skills, projectId, state.projectId, state.selectedSkill]);

  const selectSkill = useCallback(
    async (skillId: string) => {
      if (!projectId) return;
      const requestGeneration = ++generation.current;
      setState({
        projectId,
        selectedSkill: null,
        loading: true,
        error: null,
      });
      try {
        const result = await runtime.request("skill/read", {
          projectId,
          skillId,
        });
        if (generation.current !== requestGeneration) return;
        setState({
          projectId,
          selectedSkill: result.skill,
          loading: false,
          error: null,
        });
      } catch (error) {
        if (generation.current !== requestGeneration) return;
        setState({
          projectId,
          selectedSkill: null,
          loading: false,
          error: message(error),
        });
      }
    },
    [projectId, runtime],
  );

  const closeSkill = useCallback(() => {
    generation.current += 1;
    setState({ ...emptyState, projectId });
  }, [projectId]);

  const mutate = useCallback(
    async (operation: (requestGeneration: number) => Promise<void>) => {
      const requestGeneration = ++generation.current;
      setState((current) => ({
        ...current,
        projectId,
        loading: true,
        error: null,
      }));
      try {
        await operation(requestGeneration);
        if (generation.current !== requestGeneration) return;
        setState((current) => ({ ...current, loading: false }));
      } catch (error) {
        if (generation.current !== requestGeneration) return;
        setState((current) => ({
          ...current,
          loading: false,
          error: message(error),
        }));
      }
    },
    [projectId],
  );

  const importSkill = useCallback(
    (path: string, scope: ConfigScope) =>
      mutate(async (requestGeneration) => {
        if (!projectId) return;
        const result = await runtime.request("skills/import", {
          projectId,
          path,
          scope,
        });
        if (generation.current !== requestGeneration) return;
        await refreshCatalog();
        if (generation.current !== requestGeneration) return;
        setState((current) => ({
          ...current,
          selectedSkill: result.skill,
        }));
      }),
    [mutate, projectId, refreshCatalog, runtime],
  );

  const setEnabled = useCallback(
    (skillId: string, enabled: boolean, scope: ConfigScope) =>
      mutate(async (requestGeneration) => {
        if (!projectId) return;
        const result = await runtime.request("skills/set-enabled", {
          projectId,
          skillId,
          enabled,
          scope,
        });
        if (generation.current !== requestGeneration) return;
        replaceCatalog(result);
        const changed = result.skills.find((skill) => skill.id === skillId);
        setState((current) => ({
          ...current,
          selectedSkill:
            current.selectedSkill?.id === skillId
              ? changed
                ? { ...current.selectedSkill, ...changed }
                : null
              : current.selectedSkill,
        }));
        // Off in either place is off.
        if (enabled && changed && !changed.enabled) {
          throw new Error(
            t(
              "skills.offElsewhere",
              "{{name}} is still off, because it is turned off in “{{scope}}”. Set “Store changes in” to “{{scope}}” and turn it on there.",
              {
                name: changed.displayName ?? changed.name,
                scope: configScopeLabel(scope === "user" ? "project" : "user", t),
              },
            ),
          );
        }
      }),
    [mutate, projectId, replaceCatalog, runtime, t],
  );

  const deleteSkill = useCallback(
    (skillId: string) =>
      mutate(async (requestGeneration) => {
        if (!projectId) return;
        await runtime.request("skills/delete", { projectId, skillId });
        if (generation.current !== requestGeneration) return;
        await refreshCatalog();
        if (generation.current !== requestGeneration) return;
        setState((current) => ({ ...current, selectedSkill: null }));
      }),
    [mutate, projectId, refreshCatalog, runtime],
  );

  const visible =
    state.projectId === projectId
      ? state
      : { ...emptyState, projectId };

  const refresh = useCallback(async () => {
    const requestGeneration = ++generation.current;
    await refreshCatalog();
    if (generation.current !== requestGeneration) return;
    setState({ ...emptyState, projectId });
  }, [projectId, refreshCatalog]);

  return {
    ...catalog,
    selectedSkill: visible.selectedSkill,
    loading: catalog.loading || visible.loading,
    error: catalog.error ?? visible.error,
    refresh,
    selectSkill,
    closeSkill,
    importSkill,
    setEnabled,
    deleteSkill,
  };
}
