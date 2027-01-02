import {
  cleanup,
  act,
  fireEvent,
  render,
  renderHook,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type {
  Approval,
  Automation,
  AutomationRun,
  DiagnosticsSnapshot,
  Event,
  ExecutionSecurityProfile,
  Goal,
  GoalOutcome,
  Item,
  ItemDelta,
  JsonValue,
  MethodParams,
  MethodResults,
  Project,
  SettingsSnapshot,
  Thread,
  Turn,
  WorkflowRun,
} from "./generated/app-server";
import { App } from "./App";
import { useWorkspaceController } from "./app/useWorkspaceController";
import { shownError } from "./app/workspaceState";
import { __resetComposerBehaviorForTests } from "./app/composerBehavior";
import { __resetEscapeLayersForTests } from "./app/escapeLayer";
import { __setLocaleForTests } from "./app/i18n";
import { __resetPromptDraftsForTests } from "./features/execution/usePromptDraft";
import type {
  AnyRpcNotification,
  ClientRuntime,
  DesktopUpdateInfo,
  DesktopUpdateProgress,
  RpcMethod,
  SidecarStatus,
} from "./rpc/contracts";

const readyStatus: SidecarStatus = {
  phase: "ready",
  message: null,
  launchSource: "test",
  serverInfo: {
    protocolVersion: "1.0",
    serverInfo: { name: "deepcode-app-server", version: "test" },
    clientInfo: { name: "desktop-test", version: "test" },
    capabilities: {
      methods: [],
      eventReplay: true,
      liveEvents: true,
      maxMessageBytes: 1024 * 1024,
    },
  },
};

const askSecurityProfile: ExecutionSecurityProfile = {
  accessPreset: "ask",
  permissionMode: "default",
  commandSandbox: true,
  filesystemScope: "workspace",
  approvalPolicy: "on_request",
  permissionRules: [],
};

const fullAccessSecurityProfile: ExecutionSecurityProfile = {
  accessPreset: "full_access",
  permissionMode: "full_auto",
  commandSandbox: false,
  filesystemScope: "unrestricted",
  approvalPolicy: "never",
  permissionRules: [],
};

const readOnlySecurityProfile: ExecutionSecurityProfile = {
  accessPreset: "read_only",
  permissionMode: "plan",
  commandSandbox: true,
  filesystemScope: "workspace",
  approvalPolicy: "never",
  permissionRules: [],
};

const desktopSettings: SettingsSnapshot = {
  configPath: "/tmp/deepcode_config.json",
  configRevision: "rev-test-1",
  agents: {
    defaults: {
      model: "gpt-5",
    },
  },
  userAgents: {
    defaults: {
      model: "gpt-5",
    },
  },
  security: {
    permissionMode: "full_auto",
    permissions: {},
    sandbox: true,
  },
  permissionModeExplicit: false,
  userAccessPreset: null,
  projectAccessPreset: null,
  userDefaultPreset: null,
  projectDefaultPreset: null,
  userCompletionVerifier: null,
  projectCompletionVerifier: null,
  resolvedDefaultSecurityProfile: askSecurityProfile,
  resolvedDefaultSecuritySource: "built_in",
  ignoredProjectSecurity: [],
  providers: [
    {
      id: "openai",
      name: "openai",
      label: "OpenAI",
      configured: true,
      credentialSource: "environment",
      apiBase: null,
      local: false,
    },
  ],
  models: [
    {
      id: "gpt-5",
      contextWindow: 400000,
      maxOutputTokens: 128000,
      source: "catalog",
    },
    {
      id: "gpt-5-mini",
      contextWindow: 400000,
      maxOutputTokens: 128000,
      source: "catalog",
    },
  ],
};

const SKILL_ID = "sk_0123456789abcdef01234567";
const VERIFY_SKILL_ID = "sk_89abcdef0123456701234567";
const CREATOR_SKILL_ID = "sk_111111111111111111111111";
const SKILL_REVISION = `sha256:${"a".repeat(64)}`;
const CATALOG_REVISION = `sha256:${"b".repeat(64)}`;
const reviewSkill = {
  id: SKILL_ID,
  name: "review",
  description: "Review a change carefully",
  allowedTools: ["read", "grep"],
  scope: "project",
  sourceRoot: "agents",
  source: "project:agents",
  location: "project/.agents/skills/review",
  originKind: "local",
  originLabel: "project:agents",
  providerKind: "local",
  providerId: "local",
  packageId: SKILL_ID,
  status: "active",
  enabled: true,
  selectable: true,
  revision: SKILL_REVISION,
  byteSize: 137,
  shadowedBy: null,
  error: null,
  displayName: null,
  shortDescription: null,
  iconSmall: null,
  iconLarge: null,
  brandColor: null,
  defaultPrompt: null,
  allowImplicitInvocation: true,
  configurableScopes: ["project", "user"],
  deletable: true,
} as const;
const verifySkill = {
  ...reviewSkill,
  id: VERIFY_SKILL_ID,
  packageId: VERIFY_SKILL_ID,
  name: "verify",
  description: "Run the focused verification",
  allowedTools: ["bash"],
  revision: `sha256:${"c".repeat(64)}`,
  byteSize: 121,
  location: "project/.agents/skills/verify",
} as const;
const creatorSkill = {
  ...reviewSkill,
  id: CREATOR_SKILL_ID,
  name: "skill-creator",
  displayName: "Skill Creator",
  description: "Create reusable Agent Skills",
  shortDescription: "Create and validate reusable Agent Skills",
  scope: "system",
  sourceRoot: "system",
  source: "system:system",
  location: "system/bundled/skills/skill-creator",
  originKind: "bundled",
  originLabel: "DeepCode bundled",
  packageId: CREATOR_SKILL_ID,
  revision: `sha256:${"d".repeat(64)}`,
  defaultPrompt:
    "Use $skill-creator to create a focused reusable Skill for this project.",
  deletable: false,
} as const;

const diagnostics: DiagnosticsSnapshot = {
  appVersion: "1.2.0",
  pythonVersion: "3.12.9",
  pythonExecutable: "/usr/bin/python3",
  platform: "macOS-15",
  architecture: "arm64",
  processId: 1234,
  databasePath: "/tmp/deepcode.sqlite3",
  databaseSchemaVersion: 5,
  databaseBytes: 4096,
  sessionStorePath: "/tmp/sessions",
  sessionCount: 4,
  projectCount: 1,
  threadCount: 2,
  workflowCount: 0,
  automationCount: 1,
  userConfigPath: "/tmp/deepcode_config.json",
  projectConfigPath: "/workspace/deepcode/deepcode_config.json",
  projectPath: "/workspace/deepcode",
  projectTrust: "trusted",
  configError: null,
  checks: [
    {
      id: "database",
      label: "Desktop database",
      status: "ok",
      detail: "SQLite integrity check passed",
    },
  ],
};

const threadNews = (sequence: number, changed: Thread): AnyRpcNotification => ({
  jsonrpc: "2.0",
  method: "thread.updated",
  params: {
    eventId: `news-${changed.id}-${sequence}`,
    sequence,
    type: "thread.reconciled",
    threadId: changed.id,
    turnId: null,
    itemId: null,
    timestamp: "2026-07-16T00:00:03Z",
    payload: { thread: changed as unknown as JsonValue },
  },
});

class TestRuntime implements ClientRuntime {
  readonly notifications = new Set<(notification: AnyRpcNotification) => void>();
  readonly statuses = new Set<(status: SidecarStatus) => void>();
  readonly calls: string[] = [];
  readonly requests: Array<{ method: string; params: unknown }> = [];
  readonly diagnosticsExports: DiagnosticsSnapshot[] = [];
  readonly openedPaths: string[] = [];
  updateInstallCount = 0;
  threadState: Thread[];
  settingsState: SettingsSnapshot = {
    ...desktopSettings,
    agents: { ...desktopSettings.agents },
    security: { ...desktopSettings.security },
    providers: desktopSettings.providers.map((provider) => ({ ...provider })),
    models: desktopSettings.models.map((model) => ({ ...model })),
  };
  private automationStatus: Automation["status"] = "enabled";
  private goalState: Goal | null;
  private goalOutcomeState: GoalOutcome | null;
  private readonly disabledSkillIds = new Set<string>();
  private readonly deletedSkillIds = new Set<string>();

  constructor(
    private projects: Project[] = [],
    threads: Thread[] = [],
    private readonly events: Event[] = [],
    private readonly contextFiles: string[] = [],
    private readonly availableUpdate: DesktopUpdateInfo | null = null,
    initialGoal: Goal | null = null,
    initialGoalOutcome: GoalOutcome | null = null,
  ) {
    this.threadState = threads.map((candidate) => ({ ...candidate }));
    this.goalState = initialGoal;
    this.goalOutcomeState = initialGoalOutcome;
  }

  /** Commands of the hooks the project declares (hooks/list). */
  projectHooks: string[] = [];
  /** Threads whose Session file the service reports it can't read. */
  readonly unreadable = new Set<string>();
  /** What provider/upsert was last given, as provider/list shows it. */
  private savedConnection: object | null = null;
  /** What turn/read returns per Turn: the items as the service holds them. */
  readonly turnItems: Record<string, Item[]> = {};

  async request<M extends RpcMethod>(
    method: M,
    params: MethodParams[M],
  ): Promise<MethodResults[M]> {
    void params;
    this.calls.push(method);
    this.requests.push({ method, params });
    switch (method) {
      case "provider/list":
        return {
          connections: [
            {
              id: "openai",
              label: "OpenAI",
              providerName: "openai",
              adapter: "openai_compat",
              apiBase: "https://api.openai.com/v1",
              apiKeyEnv: "OPENAI_API_KEY",
              modelCatalog: "openai",
              manualModels: [],
              manualModelEntries: [],
              configured: true,
              credentialSource: "environment",
              local: false,
              enabled: true,
              explicit: false,
            },
            {
              id: "anthropic",
              label: "Anthropic",
              providerName: "anthropic",
              adapter: "anthropic",
              apiBase: "https://api.anthropic.com",
              apiKeyEnv: "ANTHROPIC_API_KEY",
              modelCatalog: "anthropic",
              manualModels: [],
              manualModelEntries: [],
              configured: false,
              credentialSource: "missing",
              local: false,
              enabled: true,
              explicit: false,
            },
            ...(this.savedConnection ? [this.savedConnection] : []),
          ],
          templates: [
            {
              name: "openai",
              label: "OpenAI",
              adapter: "openai_compat",
              defaultApiBase: "https://api.openai.com/v1",
              apiKeyEnv: "OPENAI_API_KEY",
              requiresApiBase: false,
              local: false,
            },
            {
              name: "openrouter",
              label: "OpenRouter",
              adapter: "openai_compat",
              defaultApiBase: "https://openrouter.ai/api/v1",
              apiKeyEnv: "OPENROUTER_API_KEY",
              requiresApiBase: false,
              local: false,
            },
            {
              name: "anthropic",
              label: "Anthropic",
              adapter: "anthropic",
              defaultApiBase: "https://api.anthropic.com",
              apiKeyEnv: "ANTHROPIC_API_KEY",
              requiresApiBase: false,
              local: false,
            },
          ],
          configPath: "/tmp/deepcode_config.json",
          credentialPath: "/tmp/credentials.json",
        } as unknown as MethodResults[M];
      case "model/list": {
        const request = params as MethodParams["model/list"];
        return {
          connectionId: request.connectionId,
          models: desktopSettings.models.map((model) => ({
            id: model.id,
            name: model.id,
            contextWindow: model.contextWindow,
            maxOutputTokens: model.maxOutputTokens,
            supportedParameters: [],
            reasoning: {
              supportedEfforts: ["low", "medium", "high"],
              defaultEffort: "medium",
              defaultEnabled: true,
              mandatory: false,
              supportsSummary: true,
            },
          })),
          source: "test",
          stale: false,
          error: null,
          refreshedAt: 1_768_000_000,
        } as unknown as MethodResults[M];
      }
      case "provider/discover":
        return {
          models: desktopSettings.models.map((model) => ({
            id: model.id,
            name: model.id,
            contextWindow: model.contextWindow,
            maxOutputTokens: model.maxOutputTokens,
            supportedParameters: [],
            reasoning: null,
          })),
          error: null,
        } as unknown as MethodResults[M];
      case "provider/upsert": {
        const request = params as MethodParams["provider/upsert"];
        const connection = request.connection;
        this.savedConnection = {
          id: connection.id,
          label: connection.label ?? connection.id,
          providerName: connection.template ?? "custom",
          adapter: connection.adapter ?? "openai_compat",
          apiBase: connection.apiBase ?? null,
          apiKeyEnv: connection.apiKeyEnv ?? null,
          modelCatalog:
            connection.modelCatalog === "auto" ||
            connection.modelCatalog === undefined
              ? "openrouter"
              : connection.modelCatalog,
          manualModels: connection.manualModels ?? [],
          configured: Boolean(connection.apiKey || connection.apiKeyEnv),
          credentialSource: connection.apiKey
            ? "credential_store"
            : "environment",
          local: false,
          enabled: connection.enabled ?? true,
          explicit: true,
        };
        return this.request("provider/list", {}) as Promise<MethodResults[M]>;
      }
      case "provider/test": {
        const request = params as MethodParams["provider/test"];
        return {
          connectionId: request.connectionId,
          status: request.model ? "ready" : "connected",
          ok: true,
          latencyMs: 42,
          modelCount: 2,
          error: null,
          stages: [
            {
              id: "credential",
              status: "passed",
              detail: "Credential loaded from DeepCode private storage",
              latencyMs: null,
              modelCount: null,
              modelId: null,
            },
            {
              id: "catalog",
              status: "passed",
              detail: "Discovered 2 models",
              latencyMs: 12,
              modelCount: 2,
              modelId: null,
            },
            {
              id: "model",
              status: request.model ? "passed" : "not_run",
              detail: request.model
                ? "The provider accepted a real inference request"
                : "Choose a model to run a minimal verification request",
              latencyMs: request.model ? 30 : null,
              modelCount: null,
              modelId: request.model ?? null,
            },
          ],
        } as unknown as MethodResults[M];
      }
      case "provider/remove":
        return {
          removed: true,
          connections: [],
          templates: [],
          configPath: "/tmp/deepcode_config.json",
          credentialPath: "/tmp/credentials.json",
        } as unknown as MethodResults[M];
      case "project/list":
        return { projects: this.projects } as MethodResults[M];
      case "project/read": {
        const { projectId } = params as MethodParams["project/read"];
        return {
          project: this.projects.find((candidate) => candidate.id === projectId),
        } as MethodResults[M];
      }
      case "project/remove": {
        const { projectId } = params as MethodParams["project/remove"];
        this.projects = this.projects.filter((candidate) => candidate.id !== projectId);
        this.threadState = this.threadState.filter(
          (candidate) => candidate.projectId !== projectId,
        );
        return { removed: true } as MethodResults[M];
      }
      case "project/update": {
        const request = params as MethodParams["project/update"];
        const index = this.projects.findIndex(
          (candidate) => candidate.id === request.projectId,
        );
        if (index === -1) {
          throw new Error(`Missing test project: ${request.projectId}`);
        }
        this.projects[index] = {
          ...this.projects[index],
          ...(request.displayName ? { displayName: request.displayName } : {}),
          ...(request.trustState ? { trustState: request.trustState } : {}),
        };
        return { project: this.projects[index] } as MethodResults[M];
      }
      case "settings/read":
        return { settings: this.settingsState } as MethodResults[M];
      case "settings/update": {
        const request = params as MethodParams["settings/update"];
        const security = request.patch.security;
        const accessPreset =
          typeof security === "object" &&
          security !== null &&
          !Array.isArray(security) &&
          Object.hasOwn(security, "accessPreset")
            ? security.accessPreset
            : undefined;
        const updatesPermissionMode =
          typeof security === "object" &&
          security !== null &&
          !Array.isArray(security) &&
          Object.hasOwn(security, "permissionMode");
        this.settingsState = {
          ...this.settingsState,
          security:
            typeof security === "object" &&
            security !== null &&
            !Array.isArray(security)
              ? { ...this.settingsState.security, ...security }
              : this.settingsState.security,
          permissionModeExplicit:
            this.settingsState.permissionModeExplicit || updatesPermissionMode,
          ...(accessPreset !== undefined
            ? {
                [request.scope === "project"
                  ? "projectAccessPreset"
                  : "userAccessPreset"]:
                  accessPreset === "ask" ||
                  accessPreset === "read_only" ||
                  accessPreset === "full_access"
                    ? accessPreset
                    : null,
                resolvedDefaultSecurityProfile:
                  accessPreset === "full_access"
                    ? fullAccessSecurityProfile
                    : accessPreset === "read_only"
                      ? readOnlySecurityProfile
                      : askSecurityProfile,
                resolvedDefaultSecuritySource:
                  request.scope === "project" ? "project" : "user",
              }
            : {}),
        };
        return { settings: this.settingsState } as MethodResults[M];
      }
      case "preset/list":
        return {
          presets: [
            {
              id: "code-reader",
              trust: "system",
              name: "Code reader",
              description: "Read-only investigator",
              tools: ["read", "grep", "glob", "skill"],
              broken: null,
            },
            {
              id: "damaged",
              trust: "project",
              name: "damaged",
              description: "",
              tools: null,
              broken: "missing YAML frontmatter block",
            },
          ],
        } as unknown as MethodResults[M];
      case "preset/select": {
        const request = params as MethodParams["preset/select"];
        const chosen = this.threadState.find(({ id }) => id === request.threadId)!;
        // Whoever chose it, the service tells every window with the Session.
        for (const receive of this.notifications)
          receive(
            threadNews(1, { ...chosen, agentPreset: request.agentPreset }),
          );
        return { agentPreset: request.agentPreset } as MethodResults[M];
      }
      case "skills/list":
        return this.skillCatalog() as unknown as MethodResults[M];
      case "skill/read": {
        const request = params as MethodParams["skill/read"];
        const skill =
          [reviewSkill, verifySkill, creatorSkill].find(
            (candidate) =>
              candidate.id === request.skillId ||
              candidate.name === request.name,
          ) ?? reviewSkill;
        return {
          skill: {
            ...skill,
            ...(this.disabledSkillIds.has(skill.id)
              ? {
                  status: "disabled" as const,
                  enabled: false,
                  selectable: false,
                }
              : {}),
            instructions:
              "Inspect the change and report **concrete evidence**.",
            truncated: false,
          },
        } as unknown as MethodResults[M];
      }
      case "skills/set-enabled": {
        const request = params as MethodParams["skills/set-enabled"];
        if (request.enabled) {
          this.disabledSkillIds.delete(request.skillId);
        } else {
          this.disabledSkillIds.add(request.skillId);
        }
        return this.skillCatalog() as unknown as MethodResults[M];
      }
      case "skills/delete": {
        const request = params as MethodParams["skills/delete"];
        this.deletedSkillIds.add(request.skillId);
        return { removed: true } as MethodResults[M];
      }
      case "skills/reload":
        return this.skillCatalog() as unknown as MethodResults[M];
      case "plugins/list":
        return {
          plugins: [],
          diagnostics: [],
          revision: `sha256:${"0".repeat(64)}`,
        } as unknown as MethodResults[M];
      case "mcp/list":
        return {
          servers: [],
          userConfigPath: "/tmp/deepcode_config.json",
          projectConfigPath: "/workspace/deepcode/deepcode_config.json",
        } as unknown as MethodResults[M];
      case "diagnostics/read":
        return { diagnostics } as MethodResults[M];
      case "automation/list":
        return {
          automations: [{ ...automation, status: this.automationStatus }],
          latestRuns: [automationRun],
          schedulerActive: true,
          executionMode: "requires_live_runtime",
          hasMore: false,
          nextOffset: null,
        } as unknown as MethodResults[M];
      case "automation/create":
        return {
          automation,
          thread: goalThread,
        } as unknown as MethodResults[M];
      case "automation/update": {
        const request = params as MethodParams["automation/update"];
        if (request.status) this.automationStatus = request.status;
        return {
          automation: {
            ...automation,
            status: this.automationStatus,
          },
        } as unknown as MethodResults[M];
      }
      case "automation/remove":
        return { removed: true } as MethodResults[M];
      case "automation/run":
        return {
          run: { ...automationRun, status: "queued", completedAt: null },
          turn: {
            ...turn,
            id: "turn-automation",
            threadId: goalThread.id,
            status: "queued",
            prompt: automation.prompt,
            completedAt: null,
            stopReason: null,
          },
        } as unknown as MethodResults[M];
      case "automation/runs":
        return {
          runs: [automationRun],
          hasMore: false,
          nextOffset: null,
        } as unknown as MethodResults[M];
      case "thread/list":
        return {
          threads: this.threadState.filter(
            (candidate) =>
              (params as MethodParams["thread/list"]).includeArchived ||
              candidate.status !== "archived",
          ),
        } as MethodResults[M];
      case "thread/start": {
        const request = params as MethodParams["thread/start"];
        const created = {
          ...thread,
          id: `thread-created-${this.threadState.length + 1}`,
          projectId: request.projectId,
          workspacePath:
            this.projects.find(
              (candidate) => candidate.id === request.projectId,
            )?.canonicalPath ?? thread.workspacePath,
          title: request.title,
          mode: request.mode ?? "code",
        };
        this.threadState.push(created);
        return { thread: created } as MethodResults[M];
      }
      case "thread/resume": {
        const sessionId = (params as MethodParams["thread/resume"]).sessionId;
        if (this.unreadable.has(sessionId))
          throw {
            code: "THREAD_UNREADABLE",
            message: "This Session's file is on disk but can't be read right now.",
            retryable: true,
          };
        const resumed = this.threadState.find(
          (candidate) => candidate.id === sessionId,
        );
        if (!resumed) throw new Error(`Missing test thread: ${sessionId}`);
        return { thread: resumed } as MethodResults[M];
      }
      case "thread/rename": {
        const request = params as MethodParams["thread/rename"];
        const index = this.threadState.findIndex(
          (candidate) => candidate.id === request.threadId,
        );
        if (index === -1)
          throw new Error(`Missing test thread: ${request.threadId}`);
        this.threadState[index] = {
          ...this.threadState[index],
          title: request.title,
        };
        return { thread: this.threadState[index] } as MethodResults[M];
      }
      case "thread/model": {
        const request = params as MethodParams["thread/model"];
        const index = this.threadState.findIndex(
          (candidate) => candidate.id === request.threadId,
        );
        if (index === -1)
          throw new Error(`Missing test thread: ${request.threadId}`);
        this.threadState[index] = {
          ...this.threadState[index],
          connectionId:
            request.connectionId === undefined
              ? this.threadState[index].connectionId
              : request.connectionId,
          model: request.model,
        };
        return { thread: this.threadState[index] } as MethodResults[M];
      }
      case "thread/execution/update": {
        const request = params as MethodParams["thread/execution/update"];
        const index = this.threadState.findIndex(
          (candidate) => candidate.id === request.threadId,
        );
        if (index === -1)
          throw new Error(`Missing test thread: ${request.threadId}`);
        this.threadState[index] = {
          ...this.threadState[index],
          connectionId: request.connectionId,
          model: request.model,
          reasoningEffort: request.reasoningEffort,
          contextWindow:
            request.contextWindow === undefined
              ? this.threadState[index].contextWindow
              : request.contextWindow,
        };
        return { thread: this.threadState[index] } as MethodResults[M];
      }
      case "thread/permission/update": {
        const request = params as MethodParams["thread/permission/update"];
        const index = this.threadState.findIndex(
          (candidate) => candidate.id === request.threadId,
        );
        if (index === -1)
          throw new Error(`Missing test thread: ${request.threadId}`);
        this.threadState[index] = {
          ...this.threadState[index],
          accessPresetOverride: request.accessPreset,
        };
        return { thread: this.threadState[index] } as MethodResults[M];
      }
      case "thread/goal/get":
        return {
          goal: this.goalState,
          outcome: this.goalOutcomeState,
        } as MethodResults[M];
      case "thread/goal/set": {
        const request = params as MethodParams["thread/goal/set"];
        const now = "2026-07-16T02:00:00Z";
        this.goalState = {
          id: this.goalState?.id ?? "goal-desktop",
          threadId: request.threadId,
          objective: request.objective ?? this.goalState?.objective ?? "Goal",
          status: this.goalState?.status ?? "active",
          tokenBudget:
            request.tokenBudget !== undefined
              ? request.tokenBudget
              : (this.goalState?.tokenBudget ?? null),
          tokensUsed: this.goalState?.tokensUsed ?? 0,
          timeUsedSeconds: this.goalState?.timeUsedSeconds ?? 0,
          skillIds: request.skills ?? this.goalState?.skillIds ?? [],
          createdAt: this.goalState?.createdAt ?? now,
          updatedAt: now,
        } as Goal;
        return {
          goal: this.goalState,
          outcome: this.goalOutcomeState,
        } as MethodResults[M];
      }
      case "thread/goal/pause":
      case "thread/goal/resume": {
        if (!this.goalState) {
          throw new Error("Missing test Goal");
        }
        this.goalState = {
          ...this.goalState,
          status: method === "thread/goal/pause" ? "paused" : "active",
          updatedAt: "2026-07-16T02:01:00Z",
        };
        this.goalOutcomeState = null;
        return {
          goal: this.goalState,
          outcome: this.goalOutcomeState,
        } as MethodResults[M];
      }
      case "thread/goal/continue": {
        if (!this.goalState) {
          throw new Error("No Goal");
        }
        return {
          goal: this.goalState,
          disposition: "started",
          turnId: "turn-goal-continuation",
          outcome: this.goalOutcomeState,
        } as MethodResults[M];
      }
      case "thread/goal/clear":
        this.goalState = null;
        this.goalOutcomeState = null;
        return { goal: null, outcome: null } as MethodResults[M];
      case "thread/archive": {
        const request = params as MethodParams["thread/archive"];
        const index = this.threadState.findIndex(
          (candidate) => candidate.id === request.threadId,
        );
        if (index === -1)
          throw new Error(`Missing test thread: ${request.threadId}`);
        this.threadState[index] = {
          ...this.threadState[index],
          status: request.archived === false ? "idle" : "archived",
          archivedAt: request.archived === false ? null : "2026-07-16T02:00:00Z",
        };
        return { thread: this.threadState[index] } as MethodResults[M];
      }
      case "thread/delete": {
        const request = params as MethodParams["thread/delete"];
        const index = this.threadState.findIndex(
          (candidate) => candidate.id === request.threadId,
        );
        if (index === -1)
          throw new Error(`Missing test thread: ${request.threadId}`);
        this.threadState.splice(index, 1);
        return {
          threadId: request.threadId,
          cleanupPending: false,
        } as MethodResults[M];
      }
      case "turn/start": {
        const request = params as MethodParams["turn/start"];
        const startedTurn: Turn = {
          id: "turn-retry",
          threadId: request.threadId,
          ordinal: 2,
          prompt: request.prompt,
          skillIds: request.skills,
          status: "queued",
          stopReason: null,
          errorCode: null,
          errorMessage: null,
          startedAt: null,
          completedAt: null,
        };
        const userItem: Item = {
          id: "item-retry-user",
          threadId: request.threadId,
          turnId: startedTurn.id,
          ordinal: 1,
          kind: "user_message",
          status: "completed",
          summary: request.prompt,
          payload: {
            text: request.prompt,
            skillIds: request.skills ?? [],
            skills: (request.skills ?? []).map((skillId) => ({
              skillId,
              name:
                skillId === SKILL_ID
                  ? reviewSkill.name
                  : skillId === VERIFY_SKILL_ID
                    ? verifySkill.name
                    : skillId,
              revision: SKILL_REVISION,
              invocation: "explicit",
            })),
          },
          createdAt: "2026-07-16T02:00:00Z",
          updatedAt: "2026-07-16T02:00:00Z",
        };
        return {
          turn: startedTurn,
          items: [userItem],
          approvals: [],
        } as unknown as MethodResults[M];
      }
      case "turn/enqueue": {
        const request = params as MethodParams["turn/enqueue"];
        const queuedTurn: Turn = {
          id: "turn-queued",
          threadId: request.threadId,
          ordinal: 2,
          prompt: request.prompt,
          skillIds: request.skills,
          status: "queued",
          stopReason: null,
          errorCode: null,
          errorMessage: null,
          startedAt: null,
          completedAt: null,
        };
        const userItem: Item = {
          id: "item-queued-user",
          threadId: request.threadId,
          turnId: queuedTurn.id,
          ordinal: 1,
          kind: "user_message",
          status: "completed",
          summary: request.prompt,
          payload: {
            text: request.prompt,
            skillIds: request.skills ?? [],
            skills: (request.skills ?? []).map((skillId) => ({
              skillId,
              name:
                skillId === SKILL_ID
                  ? reviewSkill.name
                  : skillId === VERIFY_SKILL_ID
                    ? verifySkill.name
                    : skillId,
              revision: SKILL_REVISION,
              invocation: "explicit",
            })),
          },
          createdAt: "2026-07-16T02:00:00Z",
          updatedAt: "2026-07-16T02:00:00Z",
        };
        return {
          turn: queuedTurn,
          items: [userItem],
          approvals: [],
        } as unknown as MethodResults[M];
      }
      case "turn/steer": {
        const request = params as MethodParams["turn/steer"];
        return {
          messageId: request.messageId ?? "desktop-steer",
          delivery: "current_turn",
          duplicate: false,
          turn: runningTurn,
        } as MethodResults[M];
      }
      case "turn/retry": {
        const request = params as MethodParams["turn/retry"];
        return {
          turn: {
            ...failedTurn,
            id: "turn-retry",
            ordinal: failedTurn.ordinal + 1,
            status: "queued",
            stopReason: null,
            errorCode: null,
            errorMessage: null,
            startedAt: null,
            completedAt: null,
          },
          items: [],
          approvals: [],
          originalTurnId: request.turnId,
        } as unknown as MethodResults[M];
      }
      case "turn/interrupt": {
        const request = params as MethodParams["turn/interrupt"];
        const interrupted: Turn = {
          id: request.turnId,
          threadId: thread.id,
          ordinal: request.turnId === "turn-queued" ? 2 : 1,
          prompt: request.turnId === "turn-queued" ? "queued" : "active",
          status: "interrupted",
          stopReason: "interrupted",
          errorCode: null,
          errorMessage: null,
          startedAt: null,
          completedAt: "2026-07-16T02:00:01Z",
        };
        return {
          accepted: true,
          turn: interrupted,
        } as unknown as MethodResults[M];
      }
      case "approval/respond": {
        const request = params as MethodParams["approval/respond"];
        return {
          approval: {
            ...pendingApproval,
            status: request.decision,
            decision: { status: request.decision },
            resolvedAt: "2026-07-16T02:00:00Z",
          },
        } as unknown as MethodResults[M];
      }
      case "turn/read": {
        const { turnId } = params as MethodParams["turn/read"];
        return {
          turn,
          items: this.turnItems[turnId] ?? [],
          approvals: [],
        } as unknown as MethodResults[M];
      }
      case "event/replay": {
        const { threadId, after = 0, through, limit = 500 } = params as MethodParams["event/replay"];
        const history = this.events.filter((event) => event.threadId === threadId);
        const headSequence = Math.min(through ?? Infinity, history.at(-1)?.sequence ?? 0);
        const remaining = history.filter((event) => event.sequence > after && event.sequence <= headSequence);
        const events = remaining.slice(0, limit);
        return {
          events,
          nextAfter: remaining.length > limit ? events.at(-1)!.sequence : null,
          hasMore: remaining.length > limit,
          headSequence,
        } as MethodResults[M];
      }
      case "file/list":
        return { entries: [], truncated: false } as unknown as MethodResults[M];
      case "git/status":
        return {
          status: {
            repositoryRoot: "/workspace/deepcode",
            branch: null,
            upstream: null,
            ahead: 0,
            behind: 0,
            detached: false,
            entries: [],
          },
        } as unknown as MethodResults[M];
      case "git/diff":
        return { files: [] } as unknown as MethodResults[M];
      case "test/discover":
        return { commands: [] } as unknown as MethodResults[M];
      case "hooks/list":
        return {
          hooks: this.projectHooks.map((command, index) => ({
            eventName: "PreToolUse",
            matcher: null,
            command,
            timeoutSeconds: 60,
            source: "project",
            sourcePath: ".deepcode/hooks.json",
            displayOrder: index,
            statusMessage: null,
          })),
          warnings: [],
          truncated: false,
          projectHooks: {
            digest: "digest",
            approvedDigest: null,
            status: this.projectHooks.length ? "unapproved" : "none",
          },
        } as unknown as MethodResults[M];
      default:
        throw new Error(`Unexpected test RPC method: ${method}`);
    }
  }

  async status() {
    return readyStatus;
  }

  async restart() {
    return readyStatus;
  }

  async pickDirectory() {
    return null;
  }

  async pickFile() {
    return null;
  }

  async pickContextFiles() {
    return [...this.contextFiles];
  }

  async exportDiagnostics(snapshot: DiagnosticsSnapshot) {
    this.diagnosticsExports.push(snapshot);
    return "/tmp/deepcode-diagnostics-test.json";
  }

  async openPath(path: string) {
    this.openedPaths.push(path);
  }

  async checkForUpdate() {
    return this.availableUpdate;
  }

  async installUpdate(listener: (progress: DesktopUpdateProgress) => void) {
    this.updateInstallCount += 1;
    listener({
      phase: "finished",
      downloadedBytes: 100,
      totalBytes: 100,
    });
  }

  async onNotification(listener: (notification: AnyRpcNotification) => void) {
    this.notifications.add(listener);
    return () => { this.notifications.delete(listener); };
  }

  async onStatus(listener: (status: SidecarStatus) => void) {
    this.statuses.add(listener);
    return () => { this.statuses.delete(listener); };
  }

  async onLog(listener: (message: string) => void) {
    void listener;
    return () => undefined;
  }

  private skillCatalog() {
    return {
      skills: [reviewSkill, verifySkill, creatorSkill]
        .filter((skill) => !this.deletedSkillIds.has(skill.id))
        .map((skill) =>
          this.disabledSkillIds.has(skill.id)
            ? {
                ...skill,
                status: "disabled" as const,
                enabled: false,
                selectable: false,
              }
            : skill,
        ),
      warnings: [],
      catalogRevision: CATALOG_REVISION,
      authoringSkillId: CREATOR_SKILL_ID,
    };
  }
}

const project: Project = {
  id: "project-1",
  canonicalPath: "/workspace/deepcode",
  folderExists: true,
  displayName: "DeepCode",
  trustState: "trusted",
  settings: {},
  createdAt: "2026-07-16T00:00:00Z",
  updatedAt: "2026-07-16T00:00:00Z",
  lastOpenedAt: "2026-07-16T00:00:00Z",
};

const thread: Thread = {
  id: "thread-1",
  projectId: project.id,
  parentThreadId: null,
  title: "Recovered task",
  mode: "code",
  status: "idle",
  model: null,
  connectionId: null,
  reasoningEffort: null,
  contextWindow: null,
  accessPresetOverride: null,
  workspacePath: project.canonicalPath,
  worktreePath: null,
  createdAt: "2026-07-16T00:00:00Z",
  updatedAt: "2026-07-16T00:00:00Z",
  archivedAt: null,
};

const goalThread: Thread = {
  ...thread,
  id: "thread-goal",
  title: "Repository caretaker",
  mode: "goal",
};

const automation: Automation = {
  id: "auto-test",
  projectId: project.id,
  threadId: goalThread.id,
  name: "Repository caretaker",
  currentRevisionId: "arev-test",
  prompt: "Review and maintain the repository",
  status: "enabled",
  scheduleKind: "interval",
  intervalSeconds: 3600,
  nextRunAt: "2026-07-16T03:00:00Z",
  lastRunAt: "2026-07-16T02:00:00Z",
  createdAt: "2026-07-16T00:00:00Z",
  updatedAt: "2026-07-16T02:00:00Z",
};

const automationRun: AutomationRun = {
  id: "arun-test",
  automationId: automation.id,
  revisionId: automation.currentRevisionId,
  occurrenceId: "aocc-test",
  goalId: "goal-automation",
  threadId: goalThread.id,
  turnId: "turn-automation",
  trigger: "scheduled",
  status: "completed",
  scheduledFor: "2026-07-16T02:00:00Z",
  detail: "completed",
  createdAt: "2026-07-16T02:00:00Z",
  updatedAt: "2026-07-16T02:00:05Z",
  startedAt: "2026-07-16T02:00:01Z",
  completedAt: "2026-07-16T02:00:05Z",
};

const turn: Turn = {
  id: "turn-1",
  threadId: thread.id,
  ordinal: 1,
  prompt: "Inspect the repository",
  status: "completed",
  stopReason: "completed",
  errorCode: null,
  errorMessage: null,
  startedAt: "2026-07-16T00:00:01Z",
  completedAt: "2026-07-16T00:00:03Z",
};

const failedTurn: Turn = {
  ...turn,
  status: "interrupted",
  stopReason: "application_restarted",
  completedAt: "2026-07-16T00:00:04Z",
};

const runningTurn: Turn = {
  ...turn,
  status: "running",
  stopReason: null,
  completedAt: null,
};

const failedCompletion: Item = {
  id: "item-recovered-completion",
  threadId: thread.id,
  turnId: failedTurn.id,
  ordinal: 2,
  kind: "completion",
  status: "failed",
  summary: "Turn interrupted after application restart",
  payload: { stopReason: "application_restarted" },
  createdAt: "2026-07-16T00:00:04Z",
  updatedAt: "2026-07-16T00:00:04Z",
};

const pendingApproval: Approval = {
  id: "apr-1",
  threadId: thread.id,
  turnId: turn.id,
  itemId: "item-approval",
  category: "command",
  status: "pending",
  request: {
    toolName: "execute_bash",
    arguments: { command: "pytest -q" },
    reason: "Run the project test suite.",
  },
  decision: null,
  requestedAt: "2026-07-16T00:00:02Z",
  resolvedAt: null,
};

const recoveryEvents: Event[] = [
  {
    eventId: "event-1",
    sequence: 1,
    type: "turn.completed",
    threadId: thread.id,
    turnId: turn.id,
    itemId: null,
    timestamp: "2026-07-16T00:00:03Z",
    payload: { turn: turn as unknown as JsonValue },
  },
  {
    eventId: "event-2",
    sequence: 2,
    type: "item.created",
    threadId: thread.id,
    turnId: turn.id,
    itemId: "item-1",
    timestamp: "2026-07-16T00:00:02Z",
    payload: {
      item: {
        id: "item-1",
        threadId: thread.id,
        turnId: turn.id,
        ordinal: 1,
        kind: "assistant_message",
        status: "completed",
        summary: "Recovered final answer",
        payload: { text: "Recovered final answer", streaming: false },
        createdAt: "2026-07-16T00:00:02Z",
        updatedAt: "2026-07-16T00:00:02Z",
      },
    },
  },
];

function durableDelta(sequence: number, delta: string): Event {
  // Older services stored streamed text in the log; their history replays.
  return {
    ...recoveryEvents[1],
    eventId: `event-${sequence}`,
    sequence,
    type: "item.delta",
    payload: { delta },
  };
}

function itemUpdate(sequence: number, text: string): Event {
  const item = recoveryEvents[1].payload.item as unknown as Item;
  return {
    ...recoveryEvents[1],
    eventId: `event-${sequence}`,
    sequence,
    type: "item.updated",
    payload: {
      item: { ...item, summary: text, payload: { ...item.payload, text } },
    } as unknown as Event["payload"],
  };
}

const streamingItem: Item = {
  ...(recoveryEvents[1].payload.item as unknown as Item),
  id: "item-live",
  status: "in_progress",
  summary: "你好",
  payload: { text: "你好", streaming: true },
};

function streamingCreated(sequence: number): Event {
  return {
    ...recoveryEvents[1],
    eventId: `event-${sequence}`,
    sequence,
    itemId: streamingItem.id,
    type: "item.created",
    payload: { item: streamingItem as unknown as JsonValue },
  };
}

/** A live delta of item-live; offsets count UTF-8 bytes after "你好". */
function live(text: string, before: string): ItemDelta {
  const bytes = (value: string) => new TextEncoder().encode(value).length;
  const offset = bytes("你好" + before);
  return {
    threadId: thread.id,
    turnId: turn.id,
    itemId: streamingItem.id,
    channel: "text",
    offset,
    nextOffset: offset + bytes(text),
    delta: text,
  };
}

const news = (runtime: TestRuntime, value: Pick<AnyRpcNotification, "method" | "params">) =>
  act(async () =>
    runtime.notifications.forEach((receive) =>
      receive({ jsonrpc: "2.0", ...value } as AnyRpcNotification),
    ),
  );

describe("workspace event recovery", () => {
  it("repairs skipped events and a dropped approval without resetting the selected item", async () => {
    const events = [...recoveryEvents];
    const asks: Thread = { ...thread, id: "asks", status: "running" };
    const put: Thread = { ...thread, id: "put-away" };
    const runtime = new TestRuntime([project], [thread, asks, put], events);
    const { result } = renderHook(() => useWorkspaceController(runtime));
    await waitFor(() => expect(result.current.state.items).toHaveLength(1));
    act(() => {
      result.current.selectItem("item-1");
      for (const receive of runtime.notifications) receive(threadNews(7, asks));
    });
    runtime.threadState = [
      thread,
      { ...asks, status: "waiting" },
      { ...put, status: "archived" },
    ];
    events.push(
      itemUpdate(3, "Recovered final answer A"),
      itemUpdate(4, "Recovered final answer AB"),
    );
    act(() =>
      runtime.notifications.forEach((receive) =>
        receive({ jsonrpc: "2.0", method: "item.updated", params: events[3] }),
      ),
    );
    await waitFor(() =>
      expect(result.current.state.items[0].payload.text).toBe(
        "Recovered final answer AB",
      ),
    );
    expect(result.current.state.selectedItemId).toBe("item-1");
    const approval = {
      ...recoveryEvents[0],
      eventId: "event-5",
      sequence: 5,
      type: "approval.requested",
      payload: { approval: pendingApproval as unknown as JsonValue },
    };
    events.push(approval);
    act(() =>
      runtime.notifications.forEach((receive) =>
        receive({
          jsonrpc: "2.0",
          method: "server.warning",
          params: {
            code: "EVENT_QUEUE_OVERFLOW",
            dropped: 1,
            replayRequired: true,
          },
        }),
      ),
    );
    await waitFor(() => expect(result.current.state.approvals).toHaveLength(1));
    // What was lost about the other Sessions is made up too.
    const others = () =>
      result.current.state.threads
        .filter(({ id }) => id !== thread.id)
        .map(({ id, status }) => [id, status]);
    await waitFor(() => expect(others()).toEqual([["asks", "waiting"]]));
    expect(result.current.state.selectedItemId).toBe("item-1");
    const replayRequests = runtime.requests.filter(
      (request) => request.method === "event/replay",
    );
    expect(
      replayRequests.map(
        (request) => (request.params as MethodParams["event/replay"]).after,
      ),
    ).toEqual([0, 2, 4]);
    // A noisy terminal loses output too, which is no reason to read the list.
    const lists = () =>
      runtime.requests.filter(({ method }) => method === "thread/list").length;
    const before = lists();
    act(() =>
      runtime.notifications.forEach((receive) =>
        receive({
          jsonrpc: "2.0",
          method: "server.warning",
          params: {
            code: "NOTIFICATION_QUEUE_OVERFLOW",
            dropped: 1,
            replayRequired: true,
          },
        }),
      ),
    );
    expect(lists()).toBe(before);
  });

  it("applies live text by byte offset, once, and reads past a missed piece", async () => {
    const runtime = new TestRuntime([project], [thread], [
      ...recoveryEvents,
      streamingCreated(3),
    ]);
    const { result } = renderHook(() => useWorkspaceController(runtime));
    const text = () =>
      result.current.state.items.find((item) => item.id === streamingItem.id)
        ?.payload.text;
    await waitFor(() => expect(text()).toBe("你好"));
    const push = (delta: ItemDelta) =>
      act(() =>
        runtime.notifications.forEach((receive) =>
          receive({ jsonrpc: "2.0", method: "item.delta", params: delta }),
        ),
      );
    push(live("，世界", ""));
    push(live("，世界", "")); // A repeat changes nothing.
    expect(text()).toBe("你好，世界");

    // " 😀" never arrived. The service's copy has it and what followed.
    runtime.turnItems[turn.id] = [
      { ...streamingItem, payload: { text: "你好，世界 😀!", streaming: true } },
    ];
    push(live("!", "，世界 😀"));
    await waitFor(() => expect(text()).toBe("你好，世界 😀!"));
    push(live("?", "，世界 😀!"));
    expect(text()).toBe("你好，世界 😀!?");
  });

  it("reads text that streamed while the thread was replaying", async () => {
    const events = [...recoveryEvents, streamingCreated(3)];
    const runtime = new TestRuntime([project], [thread], events);
    const original = runtime.request.bind(runtime);
    let resolve!: (value: MethodResults["event/replay"]) => void;
    const first = new Promise<MethodResults["event/replay"]>((yes) => {
      resolve = yes;
    });
    let paused = false;
    vi.spyOn(runtime, "request").mockImplementation(async (method, params) => {
      if (method === "event/replay" && !paused) {
        paused = true;
        return first as Promise<MethodResults[typeof method]>;
      }
      return original(method, params);
    });
    const { result } = renderHook(() => useWorkspaceController(runtime));
    await waitFor(() => expect(paused).toBe(true));
    // Sent before the item exists here: dropped, and then the model pauses.
    act(() =>
      runtime.notifications.forEach((receive) =>
        receive({ jsonrpc: "2.0", method: "item.delta", params: live("，世界", "") }),
      ),
    );
    runtime.turnItems[turn.id] = [
      { ...streamingItem, payload: { text: "你好，世界", streaming: true } },
    ];
    await act(async () =>
      resolve({
        events,
        nextAfter: null,
        hasMore: false,
        headSequence: 3,
      }),
    );
    await waitFor(() =>
      expect(
        result.current.state.items.find((item) => item.id === streamingItem.id)
          ?.payload.text,
      ).toBe("你好，世界"),
    );
  });

  it.each(["stopped", "starting"] as const)(
    "replays missed events when a %s runtime becomes ready again",
    async (phase) => {
      const events = [...recoveryEvents];
      const runtime = new TestRuntime([project], [thread], events);
      const { result } = renderHook(() => useWorkspaceController(runtime));
      await waitFor(() => expect(runtime.calls).toContain("thread/goal/get"));
      act(() =>
        runtime.statuses.forEach((receive) =>
          receive({ ...readyStatus, phase }),
        ),
      );
      events.push(durableDelta(3, " after reconnect"));
      act(() => runtime.statuses.forEach((receive) => receive(readyStatus)));
      await waitFor(() =>
        expect(result.current.state.items[0]?.payload.text).toBe(
          "Recovered final answer after reconnect",
        ),
      );
      expect(
        runtime.calls.filter((method) => method === "project/list"),
      ).toHaveLength(2);
    },
  );

  it("cleans up a notification subscription that resolves after unmount", async () => {
    const runtime = new TestRuntime();
    let resolve!: (cleanup: () => void) => void;
    vi.spyOn(runtime, "onNotification").mockImplementation(
      () =>
        new Promise((yes) => {
          resolve = yes;
        }),
    );
    const cleanup = vi.fn();
    const { unmount } = renderHook(() => useWorkspaceController(runtime));
    unmount();
    await act(async () => resolve(cleanup));
    expect(cleanup).toHaveBeenCalledOnce();
    expect(runtime.calls).toEqual([]);
  });
});

const presentationItems: Item[] = [
  {
    id: "item-presentation-user",
    threadId: thread.id,
    turnId: turn.id,
    ordinal: 1,
    kind: "user_message",
    status: "completed",
    summary: "Inspect the repository",
    payload: { text: "Inspect the repository" },
    createdAt: "2026-07-16T00:00:01Z",
    updatedAt: "2026-07-16T00:00:01Z",
  },
  {
    id: "item-presentation-plan",
    threadId: thread.id,
    turnId: turn.id,
    ordinal: 2,
    kind: "plan",
    status: "completed",
    summary: "Execution plan",
    payload: { resultPreview: "- Inspect files\n- Run tests" },
    createdAt: "2026-07-16T00:00:01Z",
    updatedAt: "2026-07-16T00:00:01Z",
  },
  {
    id: "item-presentation-tool",
    threadId: thread.id,
    turnId: turn.id,
    ordinal: 3,
    kind: "command_execution",
    status: "completed",
    summary: "Ran the focused tests",
    payload: { resultPreview: "3 tests passed" },
    createdAt: "2026-07-16T00:00:02Z",
    updatedAt: "2026-07-16T00:00:02Z",
  },
  {
    id: "item-presentation-answer",
    threadId: thread.id,
    turnId: turn.id,
    ordinal: 4,
    kind: "assistant_message",
    status: "completed",
    summary: "Repository findings",
    payload: {
      text: "## Repository findings\n\nThe implementation is ready for review.",
    },
    createdAt: "2026-07-16T00:00:03Z",
    updatedAt: "2026-07-16T00:00:03Z",
  },
  {
    id: "item-presentation-completion",
    threadId: thread.id,
    turnId: turn.id,
    ordinal: 5,
    kind: "completion",
    status: "completed",
    summary: "Turn complete",
    payload: { stopReason: "completed" },
    createdAt: "2026-07-16T00:00:03Z",
    updatedAt: "2026-07-16T00:00:03Z",
  },
];

const presentationEvents: Event[] = [
  {
    eventId: "event-presentation-turn",
    sequence: 1,
    type: "turn.completed",
    threadId: thread.id,
    turnId: turn.id,
    itemId: null,
    timestamp: "2026-07-16T00:00:03Z",
    payload: { turn: turn as unknown as JsonValue },
  },
  ...presentationItems.map((candidate, index): Event => ({
    eventId: `event-presentation-${candidate.id}`,
    sequence: index + 2,
    type: "item.created",
    threadId: thread.id,
    turnId: turn.id,
    itemId: candidate.id,
    timestamp: candidate.updatedAt,
    payload: { item: candidate as unknown as JsonValue },
  })),
];

const failedRecoveryEvents: Event[] = [
  {
    eventId: "event-recovered-turn",
    sequence: 1,
    type: "turn.recovered",
    threadId: thread.id,
    turnId: failedTurn.id,
    itemId: null,
    timestamp: failedTurn.completedAt ?? failedCompletion.updatedAt,
    payload: { turn: failedTurn as unknown as JsonValue },
  },
  {
    eventId: "event-recovered-completion",
    sequence: 2,
    type: "item.created",
    threadId: thread.id,
    turnId: failedTurn.id,
    itemId: failedCompletion.id,
    timestamp: failedCompletion.updatedAt,
    payload: { item: failedCompletion as unknown as JsonValue },
  },
];

const runningEvents: Event[] = [
  {
    eventId: "event-running-turn",
    sequence: 1,
    type: "turn.updated",
    threadId: thread.id,
    turnId: runningTurn.id,
    itemId: null,
    timestamp: "2026-07-16T00:00:02Z",
    payload: { turn: runningTurn as unknown as JsonValue },
  },
];

const approvalEvents: Event[] = [
  {
    eventId: "event-waiting-turn",
    sequence: 1,
    type: "turn.updated",
    threadId: thread.id,
    turnId: turn.id,
    itemId: null,
    timestamp: pendingApproval.requestedAt,
    payload: {
      turn: {
        ...turn,
        status: "waiting_approval",
      } as unknown as JsonValue,
    },
  },
  {
    eventId: "event-approval-item",
    sequence: 2,
    type: "item.created",
    threadId: thread.id,
    turnId: turn.id,
    itemId: pendingApproval.itemId,
    timestamp: pendingApproval.requestedAt,
    payload: {
      item: {
        id: pendingApproval.itemId,
        threadId: thread.id,
        turnId: turn.id,
        ordinal: 2,
        kind: "approval_request",
        status: "pending",
        summary: "Approval required: execute_bash",
        payload: pendingApproval.request,
        createdAt: pendingApproval.requestedAt,
        updatedAt: pendingApproval.requestedAt,
      },
    },
  },
  {
    eventId: "event-approval-requested",
    sequence: 3,
    type: "approval.requested",
    threadId: thread.id,
    turnId: turn.id,
    itemId: pendingApproval.itemId,
    timestamp: pendingApproval.requestedAt,
    payload: { approval: pendingApproval as unknown as JsonValue },
  },
];

const paperThread: Thread = {
  ...thread,
  id: "thread-paper",
  title: "Paper reproduction",
  mode: "paper",
  status: "waiting",
};

const waitingWorkflow: WorkflowRun = {
  id: "workflow-1",
  threadId: paperThread.id,
  turnId: "turn-paper",
  kind: "paper2code",
  status: "waiting",
  input: {
    sourceType: "url",
    source: "https://example.com/paper.pdf",
    options: {},
  },
  result: {},
  attempt: 1,
  retryOf: null,
  currentStage: "planning",
  progressCurrent: 65,
  progressTotal: 100,
  checkpoint: {
    interaction: {
      id: "wfi-1",
      request: {
        title: "Review Implementation Plan",
        description: "Check the generated plan before code generation.",
        data: { plan_preview: "file_structure:\n  - src/main.py" },
      },
    },
  },
  createdAt: "2026-07-16T00:00:00Z",
  updatedAt: "2026-07-16T00:00:03Z",
  startedAt: "2026-07-16T00:00:01Z",
  completedAt: null,
  errorCode: null,
  errorMessage: null,
};

const workflowEvents: Event[] = [
  {
    eventId: "event-workflow",
    sequence: 1,
    type: "workflow.interaction_requested",
    threadId: paperThread.id,
    turnId: waitingWorkflow.turnId,
    itemId: null,
    timestamp: waitingWorkflow.updatedAt,
    payload: { workflow: waitingWorkflow as unknown as JsonValue },
  },
];

describe("desktop command center", () => {
  beforeEach(() => {
    localStorage.clear();
    history.replaceState(null, "", "/");
    __resetPromptDraftsForTests();
    __resetComposerBehaviorForTests();
    __resetEscapeLayersForTests();
    __setLocaleForTests("en");
  });
  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it("renders an honest empty state backed by the ready runtime", async () => {
    render(<App runtime={new TestRuntime()} />);

    expect(
      screen.getByRole("heading", { name: "Start a local coding Session" }),
    ).toBeTruthy();
    // Nothing is said about Projects until the service has listed them.
    expect(screen.queryByText("Open a local folder")).toBeNull();
    expect(await screen.findByText("Open a local folder")).toBeTruthy();
    expect(
      screen.getAllByRole("button", { name: "Open project folder" }),
    ).toHaveLength(2);
    expect(screen.getByText("Local agent ready")).toBeTruthy();
  });

  it("keeps what sits above the composer clear of it as the composer grows", async () => {
    // The composer floats over the conversation and grows (Goal rail, the
    // active Turn's controls). The Latest button, plan progress and the last
    // lines are placed by its measured height, not a fixed offset.
    let onFooter: ResizeObserverCallback | undefined;
    vi.stubGlobal(
      "ResizeObserver",
      class {
        constructor(private callback: ResizeObserverCallback) {}
        observe(target: Element) {
          if (target.closest("footer")) onFooter ??= this.callback;
        }
        disconnect() {}
      },
    );
    let firstRowTop = 800;
    const rect = vi
      .spyOn(HTMLElement.prototype, "getBoundingClientRect")
      .mockImplementation(function (this: HTMLElement) {
        return this.tagName === "FOOTER"
          ? DOMRect.fromRect({ x: 0, y: 760, width: 800, height: 240 })
          : DOMRect.fromRect({ x: 0, y: firstRowTop, width: 800, height: 30 });
      });
    try {
      render(<App runtime={new TestRuntime([project], [thread], [])} />);
      await screen.findByRole("heading", { name: "Recovered task" });
      const host = document
        .getElementById("turn-prompt")!
        .closest("footer")!.parentElement!;
      await waitFor(() =>
        expect(host.style.getPropertyValue("--composer-clearance")).toBe("200px"),
      );

      firstRowTop = 740;
      act(() => onFooter!([], {} as ResizeObserver));
      expect(host.style.getPropertyValue("--composer-clearance")).toBe("260px");
    } finally {
      rect.mockRestore();
      vi.unstubAllGlobals();
    }
  });

  it("navigates to the shared Skill inventory for the selected project", async () => {
    const runtime = new TestRuntime([project], [thread], []);
    render(<App runtime={runtime} />);

    await screen.findByRole("heading", { name: "Recovered task" });
    fireEvent.click(screen.getByRole("button", { name: "Extensions" }));

    await screen.findByRole("heading", { name: "Skills" });
    await waitFor(() => {
      expect(runtime.calls).toContain("skills/list");
    });
    expect(runtime.calls).not.toContain("hooks/list");
    expect(screen.queryByRole("tab", { name: /Hooks/ })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /review/i }));
    expect(await screen.findByText("concrete evidence")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Disable" }));
    await waitFor(() =>
      expect(
        runtime.requests.some(
          (candidate) =>
            candidate.method === "skills/set-enabled" &&
            (candidate.params as MethodParams["skills/set-enabled"]).skillId ===
              SKILL_ID,
        ),
      ).toBe(true),
    );
    const policyRequest = runtime.requests.find(
      (candidate) => candidate.method === "skills/set-enabled",
    );
    expect(policyRequest?.params).toEqual({
      projectId: project.id,
      skillId: SKILL_ID,
      enabled: false,
      scope: "project",
    });

    const skillsRequest = runtime.requests.find(
      (candidate) => candidate.method === "skills/list",
    );
    expect(skillsRequest?.params).toEqual({ projectId: project.id });
    const detailRequest = runtime.requests.find(
      (candidate) => candidate.method === "skill/read",
    );
    expect(detailRequest?.params).toEqual({
      projectId: project.id,
      skillId: SKILL_ID,
    });
  });

  it("returns to the open Session from another page", async () => {
    render(<App runtime={new TestRuntime([project], [thread], [])} />);

    await screen.findByRole("heading", { name: "Recovered task" });
    fireEvent.click(screen.getByRole("button", { name: "Extensions" }));
    await screen.findByRole("heading", { name: "Skills" });
    expect(screen.queryByLabelText("Task instruction")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Open Session Recovered task" }));
    expect(await screen.findByLabelText("Task instruction")).toBeTruthy();
  });

  it("starts Skill creation through the shared skill-creator Turn", async () => {
    const runtime = new TestRuntime([project], [thread], []);
    // The new Session is on screen before its history has been read.
    const answer = runtime.request.bind(runtime) as (
      method: string,
      params: unknown,
    ) => Promise<unknown>;
    vi.spyOn(runtime, "request").mockImplementation((async (
      method: string,
      params: unknown,
    ) => {
      const result = await answer(method, params);
      if (method !== "thread/start") await new Promise((done) => setTimeout(done, 20));
      return result;
    }) as never);
    render(<App runtime={runtime} />);

    await screen.findByRole("heading", { name: "Recovered task" });
    fireEvent.click(screen.getByRole("button", { name: "Extensions" }));
    await screen.findByRole("heading", { name: "Skills" });
    fireEvent.click(await screen.findByRole("button", { name: "Create Skill" }));

    // Creating a Skill crosses an async navigation and a thread/start RPC.
    // Synchronize on that observable boundary before asserting the destination UI.
    await waitFor(
      () =>
        expect(
          runtime.requests.some((request) => request.method === "thread/start"),
        ).toBe(true),
      { timeout: 5_000 },
    );
    const composer = (await screen.findByRole(
      "textbox",
      { name: "Task instruction" },
      { timeout: 5_000 },
    )) as HTMLTextAreaElement;
    await waitFor(() =>
      expect(composer.value).toContain("$skill-creator"),
    );
    expect(
      runtime.requests.find((request) => request.method === "thread/start")
        ?.params,
    ).toMatchObject({
      projectId: project.id,
      title: "Create Skill",
      mode: "code",
    });
    expect(
      screen.getByLabelText("Selected Skills").textContent,
    ).toContain("Skill Creator");
  });

  it("asks for a new Skill in the language of the page", async () => {
    __setLocaleForTests("zh-CN");
    const runtime = new TestRuntime([project], [thread], []);
    render(<App runtime={runtime} />);
    fireEvent.click(await screen.findByRole("button", { name: "扩展" }));
    const create = await screen.findByRole("button", { name: "创建技能" });
    await waitFor(() => expect(create).toHaveProperty("disabled", false));
    fireEvent.click(create);
    expect(await screen.findByDisplayValue(/写一个技能/)).toBeTruthy();
    expect(
      runtime.requests.find(({ method }) => method === "thread/start")?.params,
    ).toMatchObject({ title: "创建技能" });
  });

  it("runs and manages a durable automation backed by a Goal Session", async () => {
    const runtime = new TestRuntime([project], [thread, goalThread], []);
    render(<App runtime={runtime} />);

    await screen.findByRole("heading", { name: "Recovered task" });
    fireEvent.click(screen.getByRole("button", { name: "Automations" }));

    await screen.findByRole("heading", { name: "Automations" });
    expect(
      await screen.findByRole("heading", { name: "Repository caretaker" }),
    ).toBeTruthy();
    expect(
      screen.getByText(/runs while a compatible DeepCode runtime is active/),
    ).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Run now" }));
    await waitFor(() => expect(runtime.calls).toContain("automation/run"));

    fireEvent.click(screen.getByRole("button", { name: "Runs" }));
    expect(await screen.findAllByText("completed")).toBeTruthy();

    fireEvent.click(screen.getByRole("switch"));
    await waitFor(() => {
      const request = runtime.requests.find(
        (candidate) =>
          candidate.method === "automation/update" &&
          (candidate.params as MethodParams["automation/update"]).status ===
            "paused",
      );
      expect(request).toBeTruthy();
    });

    fireEvent.click(screen.getByRole("button", { name: "Repository caretaker" }));
    await screen.findByRole("heading", { name: "Repository caretaker" });
    expect(
      runtime.requests.filter(
        (candidate) =>
          candidate.method === "thread/resume" &&
          (candidate.params as MethodParams["thread/resume"]).sessionId ===
            goalThread.id,
      ),
    ).toHaveLength(1);
  });

  it("creates and pauses a durable Session Goal with selected Skills", async () => {
    const runtime = new TestRuntime([project], [thread], []);
    render(<App runtime={runtime} />);

    await screen.findByRole("heading", { name: "Recovered task" });
    fireEvent.click(
      await screen.findByRole("button", { name: "Add files, Skills or a Goal" }),
    );
    fireEvent.click(screen.getByRole("button", { name: /Set a Goal/ }));
    fireEvent.change(screen.getByLabelText("Outcome"), {
      target: {
        value:
          "Ship the implementation. Focused tests pass and the change is reviewed.",
      },
    });
    fireEvent.click(screen.getByRole("button", { name: "review" }));
    fireEvent.click(screen.getByRole("button", { name: "Start Goal" }));

    await waitFor(() => {
      expect(
        screen.getByText(
          "Ship the implementation. Focused tests pass and the change is reviewed.",
        ),
      ).toBeTruthy();
      expect(screen.getByText(/Ready to continue/)).toBeTruthy();
    });
    const setRequest = runtime.requests.find(
      (candidate) => candidate.method === "thread/goal/set",
    );
    expect(setRequest?.params).toMatchObject({
      threadId: thread.id,
      objective:
        "Ship the implementation. Focused tests pass and the change is reviewed.",
      tokenBudget: null,
      skills: [SKILL_ID],
      start: true,
    });

    fireEvent.click(screen.getByRole("button", { name: "Continue" }));
    await waitFor(() =>
      expect(
        runtime.requests.find(
          (candidate) => candidate.method === "thread/goal/continue",
        )?.params,
      ).toMatchObject({
        threadId: thread.id,
        expectedGoalId: "goal-desktop",
      }),
    );

    fireEvent.click(screen.getByRole("button", { name: "Edit Goal" }));
    const revisedOutcome = screen.getByLabelText(
      "Outcome",
    ) as HTMLTextAreaElement;
    expect(revisedOutcome.value).toContain("Ship the implementation");
    fireEvent.change(revisedOutcome, {
      target: { value: "Ship the revised implementation and verify it." },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save Goal" }));
    await waitFor(() =>
      expect(
        screen.getByText("Ship the revised implementation and verify it."),
      ).toBeTruthy(),
    );
    const revisions = runtime.requests.filter(
      (candidate) => candidate.method === "thread/goal/set",
    );
    expect(revisions.at(-1)?.params).toMatchObject({
      expectedGoalId: "goal-desktop",
      objective: "Ship the revised implementation and verify it.",
    });

    fireEvent.click(screen.getByRole("button", { name: "Pause" }));
    await waitFor(() => {
      expect(screen.getByText(/Paused/)).toBeTruthy();
    });
    expect(
      runtime.requests.find(
        (candidate) => candidate.method === "thread/goal/pause",
      )?.params,
    ).toMatchObject({
      threadId: thread.id,
      expectedGoalId: "goal-desktop",
    });
  });

  it("keeps the Goal editor open when setting the Goal fails", async () => {
    const runtime = new TestRuntime([project], [thread], []);
    const original = runtime.request.bind(runtime);
    let failedSets = 0;
    vi.spyOn(runtime, "request").mockImplementation(async (method, params) => {
      if (method === "thread/goal/set") {
        failedSets += 1;
        throw new Error("Goal changed elsewhere");
      }
      return original(method, params);
    });
    render(<App runtime={runtime} />);

    await screen.findByRole("heading", { name: "Recovered task" });
    fireEvent.click(
      await screen.findByRole("button", { name: "Add files, Skills or a Goal" }),
    );
    fireEvent.click(screen.getByRole("button", { name: /Set a Goal/ }));
    fireEvent.change(screen.getByLabelText("Outcome"), {
      target: { value: "Ship the implementation and verify it." },
    });
    fireEvent.click(screen.getByRole("button", { name: "Start Goal" }));

    await waitFor(() => expect(failedSets).toBe(1));
    await waitFor(() =>
      expect(
        (screen.getByRole("button", { name: "Start Goal" }) as HTMLButtonElement)
          .disabled,
      ).toBe(false),
    );
    expect(
      (screen.getByLabelText("Outcome") as HTMLTextAreaElement).value,
    ).toBe("Ship the implementation and verify it.");
  });

  it("edits and resumes a complete Goal without changing its identity", async () => {
    const completedGoal: Goal = {
      id: "goal-completed",
      threadId: thread.id,
      objective: "Ship version one",
      status: "complete",
      tokenBudget: null,
      tokensUsed: 42,
      timeUsedSeconds: 8,
      skillIds: [],
      checks: [],
      proposedChecks: [],
      createdAt: "2026-07-16T02:00:00Z",
      updatedAt: "2026-07-16T02:01:00Z",
    };
    const decidingTurn: Turn = {
      ...turn,
      goalId: completedGoal.id,
    };
    const evidenceItem: Item = {
      id: "item-goal-evidence",
      threadId: thread.id,
      turnId: decidingTurn.id,
      ordinal: 2,
      kind: "test_result",
      status: "completed",
      summary: "Focused tests passed",
      payload: { command: "pytest -q", exitCode: 0 },
      createdAt: "2026-07-16T02:00:30Z",
      updatedAt: "2026-07-16T02:00:31Z",
    };
    const goalEvents: Event[] = [
      {
        eventId: "event-goal-turn",
        sequence: 1,
        type: "turn.completed",
        threadId: thread.id,
        turnId: decidingTurn.id,
        itemId: null,
        timestamp: decidingTurn.completedAt ?? "2026-07-16T02:00:31Z",
        payload: { turn: decidingTurn as unknown as JsonValue },
      },
      {
        eventId: "event-goal-evidence",
        sequence: 2,
        type: "item.created",
        threadId: thread.id,
        turnId: decidingTurn.id,
        itemId: evidenceItem.id,
        timestamp: evidenceItem.updatedAt,
        payload: { item: evidenceItem as unknown as JsonValue },
      },
    ];
    const goalOutcome: GoalOutcome = {
      status: "complete",
      reason: "The requested change is implemented and focused tests pass.",
      source: "agent",
      decidedByTurnId: decidingTurn.id,
      decidedAt: "2026-07-16T02:00:31Z",
      evidenceRefs: [
        {
          itemId: evidenceItem.id,
          turnId: decidingTurn.id,
          kind: evidenceItem.kind,
          status: evidenceItem.status,
          summary: evidenceItem.summary,
        },
      ],
    };
    const runtime = new TestRuntime(
      [project],
      [thread],
      goalEvents,
      [],
      null,
      completedGoal,
      goalOutcome,
    );
    render(<App runtime={runtime} />);

    await screen.findByText("Complete");
    // One Turn, said in the singular.
    expect(screen.getByText("Ship version one").closest("button")!.textContent).toContain(
      "1 Turn",
    );
    expect(
      screen.getByText("Ship version one").closest("button")!.textContent,
    ).not.toContain("1 Turns");
    fireEvent.click(screen.getByText("Ship version one").closest("button")!);
    const rail = screen.getByRole("region", { name: "Goal outcome" });
    expect(
      within(rail).getByText(
        "The requested change is implemented and focused tests pass.",
      ),
    ).toBeTruthy();
    // The deciding Turn shows the outcome in the conversation too.
    expect(screen.getByRole("region", { name: "Goal complete" })).toBeTruthy();
    fireEvent.click(
      within(rail).getByRole("button", { name: "Focused tests passed" }),
    );
    expect(
      await screen.findByRole("heading", { name: "Focused tests passed" }),
    ).toBeTruthy();

    // The work that finished it is taken back, and comes back.
    const took = { rewindId: "r1", turnIds: [decidingTurn.id], files: [], keptFiles: [] };
    const tell = (type: string, sequence: number) =>
      news(runtime, {
        method: "thread.updated",
        params: {
          eventId: `event-${sequence}`,
          sequence,
          type,
          turnId: null,
          itemId: null,
          threadId: thread.id,
          timestamp: "2026-07-16T02:01:00Z",
          payload: took,
        },
      });
    await tell("thread.rewound", 3);
    expect(screen.getByText("Paused")).toBeTruthy();
    expect(screen.queryByText("Complete")).toBeNull();
    await tell("thread.rewind_undone", 4);
    expect(screen.getByText("Complete")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Edit & reopen" }));
    const outcome = screen.getByLabelText("Outcome") as HTMLTextAreaElement;
    expect(outcome.value).toBe("Ship version one");
    fireEvent.change(outcome, {
      target: { value: "Ship version two" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save & resume" }));

    await waitFor(() =>
      expect(screen.getByText("Ship version two")).toBeTruthy(),
    );
    expect(
      runtime.requests.find(
        (candidate) =>
          candidate.method === "thread/goal/set" &&
          (candidate.params as MethodParams["thread/goal/set"])
            .expectedGoalId === "goal-completed",
      )?.params,
    ).toMatchObject({
      objective: "Ship version two",
      expectedGoalId: "goal-completed",
    });
    expect(
      runtime.requests.find(
        (candidate) => candidate.method === "thread/goal/resume",
      )?.params,
    ).toMatchObject({ expectedGoalId: "goal-completed" });
  });

  it("opens MCP management without reviving the dormant Hooks surface", async () => {
    const runtime = new TestRuntime([project], [thread], []);
    render(<App runtime={runtime} />);

    await screen.findByRole("heading", { name: "Recovered task" });
    fireEvent.click(screen.getByRole("button", { name: "Extensions" }));
    fireEvent.click(await screen.findByRole("button", { name: "MCP" }));
    await screen.findByRole("heading", { name: "MCP Servers" });
    expect(runtime.calls).toContain("mcp/list");

    fireEvent.click(screen.getByRole("button", { name: "Skills" }));
    await screen.findByRole("heading", { name: "Skills" });
    expect(screen.queryByRole("tab", { name: /Hooks/ })).toBeNull();
    expect(runtime.calls).not.toContain("hooks/list");
  });

  it("saves the default agent preset for new Sessions from Settings", async () => {
    const runtime = new TestRuntime([project], [thread], []);
    render(<App runtime={runtime} />);

    await screen.findByRole("heading", { name: "Recovered task" });
    fireEvent.click(screen.getByRole("button", { name: "Settings" }));
    const dialog = await screen.findByRole(
      "dialog",
      { name: "Settings" },
      { timeout: 5_000 },
    );
    const picker = await within(dialog).findByRole("combobox", {
      name: "Agent preset for new Sessions",
    });
    await within(dialog).findByRole("option", {
      name: "Code reader · Built in",
    });
    fireEvent.change(picker, { target: { value: "code-reader" } });

    await waitFor(() =>
      expect(
        runtime.requests.find(
          (request) =>
            request.method === "settings/update" &&
            (request.params as MethodParams["settings/update"]).patch.agents !==
              undefined,
        )?.params,
      ).toMatchObject({
        patch: { agents: { defaults: { defaultPreset: "code-reader" } } },
      }),
    );
  });

  it("switches the theme from its cards", async () => {
    const runtime = new TestRuntime([project], [thread], []);
    render(<App runtime={runtime} />);

    await screen.findByRole("heading", { name: "Recovered task" });
    fireEvent.click(screen.getByRole("button", { name: "Settings" }));
    const dialog = await screen.findByRole(
      "dialog",
      { name: "Settings" },
      { timeout: 5_000 },
    );
    fireEvent.click(within(dialog).getByRole("button", { name: "Appearance" }));
    const dark = within(dialog).getByRole("button", { name: "Dark" });
    expect(dark.getAttribute("aria-pressed")).toBe("false");
    fireEvent.click(dark);
    expect(dark.getAttribute("aria-pressed")).toBe("true");
    expect(document.documentElement.getAttribute("data-theme")).toBe("dark");
    fireEvent.click(within(dialog).getByRole("button", { name: "System" }));
    expect(document.documentElement.getAttribute("data-theme")).toBeNull();
  });

  it("marks the accent colour in use, also one of the user's own", async () => {
    render(<App runtime={new TestRuntime([project], [thread], [])} />);
    await screen.findByRole("heading", { name: "Recovered task" });
    fireEvent.click(screen.getByRole("button", { name: "Settings" }));
    fireEvent.click(await screen.findByRole("button", { name: "Appearance" }));
    const colors = screen.getByRole("group", { name: "Accent colour" });
    const other = within(colors).getByLabelText("Any other colour");
    const marked = () =>
      colors.querySelectorAll('[aria-pressed="true"], [aria-current="true"]');
    fireEvent.click(within(colors).getByRole("button", { name: "Colour 2" }));
    expect([...marked()]).toEqual([
      within(colors).getByRole("button", { name: "Colour 2" }),
    ]);
    fireEvent.change(other, { target: { value: "#d400ff" } });
    expect([...marked()]).toEqual([other]);
  });

  it("imports one VS Code theme and reports invalid colors", async () => {
    const runtime = new TestRuntime([project], [thread], []);
    render(<App runtime={runtime} />);

    await screen.findByRole("heading", { name: "Recovered task" });
    fireEvent.click(screen.getByRole("button", { name: "Settings" }));
    const dialog = await screen.findByRole(
      "dialog",
      { name: "Settings" },
      { timeout: 5_000 },
    );
    fireEvent.click(within(dialog).getByRole("button", { name: "Appearance" }));
    const input = within(dialog).getByLabelText(
      "Import VS Code theme",
    ) as HTMLInputElement;
    const valid = new File(["theme"], "ocean-color-theme.jsonc", {
      type: "application/json",
    });
    Object.defineProperty(valid, "text", {
      value: () =>
        Promise.resolve(`{
          // local JSONC only
          "name": "Ocean",
          "colors": {
            "editor.background": "#102030",
            "editor.foreground": "#f0f4f8",
          },
        }`),
    });

    fireEvent.change(input, { target: { files: [valid] } });

    await waitFor(() =>
      expect(document.documentElement.getAttribute("data-theme")).toBe(
        "imported",
      ),
    );
    expect(
      document.documentElement.style.getPropertyValue("--surface-canvas"),
    ).toBe("#102030");
    expect(within(dialog).getByRole("button", { name: /Ocean/ })).toBeTruthy();

    const invalid = new File(["theme"], "invalid.json");
    Object.defineProperty(invalid, "text", {
      value: () =>
        Promise.resolve('{"colors":{"editor.background":"not-a-color"}}'),
    });
    fireEvent.change(input, { target: { files: [invalid] } });
    expect((await within(dialog).findByRole("alert")).textContent).toContain(
      "Invalid color for editor.background",
    );
  });

  it("lets plain Enter queue while busy when the preference says queue", async () => {
    localStorage.setItem(
      "deepcode.desktop.composer.v1",
      JSON.stringify({ busyEnter: "queue" }),
    );
    __resetComposerBehaviorForTests();
    const runningThread = { ...thread, status: "running" as const };
    const runtime = new TestRuntime([project], [runningThread], runningEvents);
    render(<App runtime={runtime} />);

    const composer = await screen.findByRole("textbox", {
      name: "Task instruction",
    });
    fireEvent.change(composer, { target: { value: "run later" } });
    fireEvent.keyDown(composer, { key: "Enter" });
    await waitFor(() => expect(runtime.calls).toContain("turn/enqueue"));
    expect(runtime.calls).not.toContain("turn/steer");

    // Cmd/Ctrl+Enter performs the other verb: steer.
    fireEvent.change(composer, { target: { value: "steer now" } });
    fireEvent.keyDown(composer, { key: "Enter", metaKey: true });
    await waitFor(() => expect(runtime.calls).toContain("turn/steer"));
  });

  it.each(["steer", "queue"])(
    "offers Skills while busy only to a message that uses them (%s)",
    async (busyEnter) => {
      localStorage.setItem(
        "deepcode.desktop.composer.v1",
        JSON.stringify({ busyEnter }),
      );
      __resetComposerBehaviorForTests();
      const runningThread = { ...thread, status: "running" as const };
      render(
        <App runtime={new TestRuntime([project], [runningThread], runningEvents)} />,
      );

      const composer = await screen.findByRole("textbox", {
        name: "Task instruction",
      });
      await screen.findByRole("button", { name: "Stop turn" });
      fireEvent.change(composer, { target: { value: "$" } });
      const offers = () => screen.queryAllByRole("option", { name: /^\$/ }).length;
      if (busyEnter === "queue") await waitFor(() => expect(offers()).toBeGreaterThan(0));
      else expect(offers()).toBe(0);
    },
  );

  it("renders the settings dialog in Chinese after switching the language", async () => {
    const runtime = new TestRuntime([project], [thread], []);
    render(<App runtime={runtime} />);

    await screen.findByRole("heading", { name: "Recovered task" });
    fireEvent.click(screen.getByRole("button", { name: "Settings" }));
    const dialog = await screen.findByRole(
      "dialog",
      { name: "Settings" },
      { timeout: 5_000 },
    );
    fireEvent.change(
      within(dialog).getByRole("combobox", { name: "Interface language" }),
      { target: { value: "zh-CN" } },
    );

    // The shell, the section rail, and the sidebar all switch immediately.
    expect(
      await screen.findByRole("heading", { name: "设置" }),
    ).toBeTruthy();
    const nav = within(screen.getByRole("dialog", { name: "设置" })).getByRole(
      "navigation",
      { name: "设置分区" },
    );
    expect(
      within(nav)
        .getAllByRole("button")
        .map((button) => button.textContent),
    ).toEqual(["通用", "外观", "宠物", "模型", "智能体预设", "已归档", "关于"]);
    expect(screen.getByRole("button", { name: "打开配置文件" })).toBeTruthy();
    fireEvent.click(within(nav).getByRole("button", { name: "外观" }));
    expect(
      within(dialog).getByRole("group", { name: "主题" }),
    ).toBeTruthy();
    expect(
      within(dialog).getByRole("button", { name: "浅色" }),
    ).toBeTruthy();
    expect(
      within(dialog).getByRole("button", { name: "深色" }),
    ).toBeTruthy();
    expect(
      within(dialog).getByRole("button", { name: "跟随系统" }),
    ).toBeTruthy();
    expect(within(dialog).getByLabelText(/^对话宽度/)).toBeTruthy();
    expect(within(dialog).getByLabelText(/^字号/)).toBeTruthy();
    expect(within(dialog).getByLabelText("首选字体")).toBeTruthy();
    expect(
      within(dialog).getByRole("button", { name: "纸张" }),
    ).toBeTruthy();
    expect(
      within(dialog).getByRole("button", { name: "恢复默认设置" }),
    ).toBeTruthy();

    fireEvent.click(within(nav).getByRole("button", { name: "通用" }));
    // Switching back restores English for the remaining tests' queries.
    fireEvent.change(
      screen.getByRole("combobox", { name: "界面语言" }),
      { target: { value: "en" } },
    );
    expect(await screen.findByRole("heading", { name: "Settings" })).toBeTruthy();
  });

  it("renders the main surfaces in Chinese", async () => {
    __setLocaleForTests("zh-CN");
    const runtime = new TestRuntime([project], [thread], []);
    render(<App runtime={runtime} />);

    await screen.findByRole("heading", { name: "Recovered task" });
    const composer = screen.getByLabelText("任务指令");
    fireEvent.change(composer, { target: { value: "/rename " } });
    fireEvent.keyDown(composer, { key: "Enter" });
    expect(await screen.findByText("用法：/rename <会话标题>")).toBeTruthy();
    fireEvent.change(composer, { target: { value: "" } });
    expect(
      await screen.findByRole("heading", { name: "今天做点什么？" }),
    ).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "扩展" }));
    fireEvent.click(await screen.findByRole("button", { name: "MCP" }));
    expect(
      await screen.findByRole("heading", { name: "MCP 服务器" }),
    ).toBeTruthy();
    expect(screen.getByRole("button", { name: "新建" })).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "技能" }));
    expect(await screen.findByRole("heading", { name: "技能" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "导入文件夹" })).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "插件" }));
    expect(await screen.findByRole("heading", { name: "插件" })).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "自动化" }));
    expect(await screen.findByRole("heading", { name: "自动化" })).toBeTruthy();
    expect(screen.getByRole("button", { name: /新建自动化/ })).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "设置" }));
    const dialog = await screen.findByRole("dialog", { name: "设置" });
    expect(
      await within(dialog).findByRole("combobox", { name: "会话默认权限" }),
    ).toBeTruthy();
    fireEvent.click(within(dialog).getByRole("button", { name: "模型" }));
    expect(
      await within(dialog).findByRole("heading", { name: "AI 提供方" }),
    ).toBeTruthy();
    expect(
      within(dialog).getByRole("heading", { name: "智能体模型" }),
    ).toBeTruthy();
  });

  it("opens Settings as a sectioned dialog and closes it again", async () => {
    const runtime = new TestRuntime([project], [thread], []);
    render(<App runtime={runtime} />);

    await screen.findByRole("heading", { name: "Recovered task" });
    fireEvent.click(screen.getByRole("button", { name: "Settings" }));

    const dialog = await screen.findByRole(
      "dialog",
      { name: "Settings" },
      { timeout: 5_000 },
    );
    const nav = within(dialog).getByRole("navigation", {
      name: "Settings sections",
    });
    expect(
      within(nav)
        .getAllByRole("button")
        .map((button) => button.textContent),
    ).toEqual([
      "General",
      "Appearance",
      "Companion",
      "Models",
      "Agent presets",
      "Archived",
      "About",
    ]);

    // General is active by default and carries the permission card.
    expect(
      within(dialog).getByRole("combobox", { name: "Default Session access" }),
    ).toBeTruthy();

    // Sections switch without leaving the dialog.
    fireEvent.click(within(nav).getByRole("button", { name: "Agent presets" }));
    expect(
      await within(dialog).findByRole("heading", { name: "Agent presets" }),
    ).toBeTruthy();

    fireEvent.click(
      within(dialog).getByRole("button", { name: "Close settings" }),
    );
    expect(screen.queryByRole("dialog", { name: "Settings" })).toBeNull();
  });

  it("says provider connections ignore the project write scope", async () => {
    const runtime = new TestRuntime([project], [thread], []);
    render(<App runtime={runtime} />);

    await screen.findByRole("heading", { name: "Recovered task" });
    fireEvent.click(screen.getByRole("button", { name: "Settings" }));
    fireEvent.click(await screen.findByRole("button", { name: "Models" }));
    await screen.findByRole("heading", { name: "AI providers" });
    expect(screen.queryByRole("note")).toBeNull();

    fireEvent.change(screen.getByRole("combobox", { name: "Save to" }), {
      target: { value: "project" },
    });
    expect(
      await screen.findByText(/always user-scoped/, { selector: "span" }),
    ).toBeTruthy();
  });

  it("Escape closes the provider editor before the settings dialog", async () => {
    const runtime = new TestRuntime([project], [thread], []);
    render(<App runtime={runtime} />);

    await screen.findByRole("heading", { name: "Recovered task" });
    fireEvent.click(screen.getByRole("button", { name: "Settings" }));
    fireEvent.click(await screen.findByRole("button", { name: "Models" }));
    await screen.findByRole("heading", { name: "AI providers" });
    const connectionName = await screen.findByText("OpenAI", {
      selector: "strong",
    });
    fireEvent.click(
      within(connectionName.closest("article") as HTMLElement).getByRole(
        "button",
        { name: "Edit" },
      ),
    );
    const editor = await screen.findByRole("dialog", { name: /Edit provider/ });
    fireEvent.change(within(editor).getByLabelText("API key"), {
      target: { value: "half-typed-secret" },
    });

    // The innermost layer owns Escape: the draft closes, after a yes because
    // something was typed, and the dialog stays.
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(true);
    fireEvent.keyDown(window, { key: "Escape" });
    await waitFor(() =>
      expect(
        screen.queryByRole("dialog", { name: /Edit provider/ }),
      ).toBeNull(),
    );
    expect(confirm).toHaveBeenCalledOnce();
    expect(screen.getByRole("dialog", { name: "Settings" })).toBeTruthy();

    // The next Escape closes the dialog behind it.
    fireEvent.keyDown(window, { key: "Escape" });
    await waitFor(() =>
      expect(screen.queryByRole("dialog", { name: "Settings" })).toBeNull(),
    );
  });

  it("opens the configuration file from the dialog header", async () => {
    const runtime = new TestRuntime([project], [thread], []);
    render(<App runtime={runtime} />);

    await screen.findByRole("heading", { name: "Recovered task" });
    fireEvent.click(screen.getByRole("button", { name: "Settings" }));
    const dialog = await screen.findByRole(
      "dialog",
      { name: "Settings" },
      { timeout: 5_000 },
    );
    const openButton = within(dialog).getByRole("button", {
      name: "Open configuration file",
    });
    await waitFor(() =>
      expect((openButton as HTMLButtonElement).disabled).toBe(false),
    );
    fireEvent.click(openButton);
    await waitFor(() =>
      expect(runtime.openedPaths).toEqual(["/tmp/deepcode_config.json"]),
    );
  });

  it("loads effective Settings and sanitized diagnostics for the selected project", async () => {
    const runtime = new TestRuntime([project], [thread], []);
    render(<App runtime={runtime} />);

    await screen.findByRole("heading", { name: "Recovered task" });
    fireEvent.click(screen.getByRole("button", { name: "Settings" }));
    fireEvent.click(await screen.findByRole("button", { name: "About" }));

    await screen.findByRole("heading", { name: "Settings" });
    expect(
      await screen.findByText("The database integrity check passed."),
    ).toBeTruthy();
    expect(
      runtime.requests.find((request) => request.method === "diagnostics/read")
        ?.params,
    ).toEqual({ projectId: project.id });

    fireEvent.click(screen.getByRole("button", { name: "Export report" }));
    expect(
      await screen.findByText(
        "Sanitized diagnostics saved to /tmp/deepcode-diagnostics-test.json",
      ),
    ).toBeTruthy();
    expect(runtime.diagnosticsExports).toEqual([diagnostics]);
  });

  it("lets diagnostics run again after the first read fails", async () => {
    const runtime = new TestRuntime([project], [thread], []);
    const original = runtime.request.bind(runtime);
    let reads = 0;
    vi.spyOn(runtime, "request").mockImplementation(async (method, params) => {
      if (method === "diagnostics/read" && (reads += 1) === 1) {
        throw new Error("Diagnostics are unavailable");
      }
      return original(method, params);
    });
    render(<App runtime={runtime} />);

    await screen.findByRole("heading", { name: "Recovered task" });
    fireEvent.click(screen.getByRole("button", { name: "Settings" }));
    fireEvent.click(await screen.findByRole("button", { name: "About" }));
    expect(await screen.findByText("Diagnostics are unavailable")).toBeTruthy();
    const runChecks = screen.getByRole("button", {
      name: "Run checks",
    }) as HTMLButtonElement;
    await waitFor(() => expect(runChecks.disabled).toBe(false));

    fireEvent.click(runChecks);
    expect(
      await screen.findByText("The database integrity check passed."),
    ).toBeTruthy();
    expect(screen.queryByText("Diagnostics are unavailable")).toBeNull();
  });

  it("saves one coherent product access default without rewriting sandbox compatibility", async () => {
    const runtime = new TestRuntime([project], [thread], []);
    render(<App runtime={runtime} />);

    await screen.findByRole("heading", { name: "Recovered task" });
    fireEvent.click(screen.getByRole("button", { name: "Settings" }));
    const access = await screen.findByRole("combobox", {
      name: "Default Session access",
    });
    expect((access as HTMLSelectElement).value).toBe("");
    expect(
      within(access).getByRole("option", { name: "Default · Ask" }),
    ).toBeTruthy();
    expect(screen.queryByLabelText("Enable command sandbox")).toBeNull();

    fireEvent.change(access, { target: { value: "read_only" } });

    await waitFor(() =>
      expect(
        runtime.requests.find(
          (request) =>
            request.method === "settings/update" &&
            (request.params as MethodParams["settings/update"]).patch
              .security !== undefined,
        )?.params,
      ).toMatchObject({
        patch: { security: { accessPreset: "read_only" } },
      }),
    );
    const securityPatch = (
      runtime.requests.find(
        (request) =>
          request.method === "settings/update" &&
          (request.params as MethodParams["settings/update"]).patch.security !==
            undefined,
      )?.params as MethodParams["settings/update"]
    ).patch.security;
    expect(securityPatch).toEqual({ accessPreset: "read_only" });
  });

  it("requires acknowledgement for a Full access Settings default", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    const runtime = new TestRuntime([project], [thread], []);
    render(<App runtime={runtime} />);

    await screen.findByRole("heading", { name: "Recovered task" });
    fireEvent.click(screen.getByRole("button", { name: "Settings" }));
    const access = await screen.findByRole("combobox", {
      name: "Default Session access",
    });
    fireEvent.change(access, { target: { value: "full_access" } });
    await waitFor(() => expect(confirm).toHaveBeenCalledTimes(1));
    expect(
      runtime.requests.some(
        (request) =>
          request.method === "settings/update" &&
          (request.params as MethodParams["settings/update"]).patch.security !==
            undefined,
      ),
    ).toBe(false);

    confirm.mockReturnValue(true);
    fireEvent.change(access, { target: { value: "full_access" } });
    await waitFor(() =>
      expect(
        runtime.requests.find(
          (request) =>
            request.method === "settings/update" &&
            (request.params as MethodParams["settings/update"]).patch
              .security !== undefined,
        )?.params,
      ).toMatchObject({
        patch: { security: { accessPreset: "full_access" } },
        scope: "user",
        riskAcknowledged: true,
      }),
    );
  });

  it("edits the selected Settings scope and can restore project inheritance", async () => {
    const runtime = new TestRuntime([project], [thread], []);
    render(<App runtime={runtime} />);

    await screen.findByRole("heading", { name: "Recovered task" });
    fireEvent.click(screen.getByRole("button", { name: "Settings" }));
    const scope = await screen.findByRole("combobox", {
      name: "Save to",
    });
    fireEvent.change(scope, { target: { value: "project" } });
    const access = screen.getByRole("combobox", {
      name: "Default Session access",
    });
    expect((access as HTMLSelectElement).value).toBe("");
    expect(
      within(access).getByRole("option", { name: "Inherit user default" }),
    ).toBeTruthy();

    fireEvent.change(access, { target: { value: "read_only" } });
    await waitFor(() =>
      expect((access as HTMLSelectElement).value).toBe("read_only"),
    );
    // The effective default is the project's now, not what "Default" gives.
    fireEvent.change(scope, { target: { value: "user" } });
    expect(within(access).getByRole("option", { name: "Default" })).toBeTruthy();
    fireEvent.change(scope, { target: { value: "project" } });

    fireEvent.change(access, { target: { value: "" } });
    await waitFor(() => {
      const updates = runtime.requests.filter(
        (request) => request.method === "settings/update",
      );
      expect(updates.at(-1)?.params).toMatchObject({
        patch: { security: { accessPreset: null } },
        scope: "project",
      });
    });
  });

  it("shows and edits the preset and the Goal check of the layer in Save to", async () => {
    const runtime = new TestRuntime([project], [thread], []);
    runtime.settingsState = {
      ...runtime.settingsState,
      agents: { defaults: { defaultPreset: "code-reader" } },
      goal: { completionVerifier: "reviewer", maxRejections: 3 },
      projectDefaultPreset: "code-reader",
      userCompletionVerifier: "rule",
      projectCompletionVerifier: "reviewer",
    };
    render(<App runtime={runtime} />);

    await screen.findByRole("heading", { name: "Recovered task" });
    fireEvent.click(screen.getByRole("button", { name: "Settings" }));
    const scope = await screen.findByRole("combobox", { name: "Save to" });
    const row = (name: string) =>
      screen.getByRole("combobox", { name }) as HTMLSelectElement;
    const preset = () => row("Agent preset for new Sessions");
    const goal = () => row("Before a Goal is recorded complete");
    await within(preset()).findByRole("option", { name: /^Code reader/ });
    expect([preset().value, goal().value]).toEqual(["", "rule"]);

    fireEvent.change(scope, { target: { value: "project" } });
    expect([preset().value, goal().value]).toEqual(["code-reader", "reviewer"]);

    // "None" holds for this project; "Inherit" leaves it to the user again.
    const saved = async (select: HTMLSelectElement, option: string) => {
      const { value } = within(select).getByRole("option", {
        name: option,
      }) as HTMLOptionElement;
      const before = runtime.requests.length;
      fireEvent.change(select, { target: { value } });
      await waitFor(() => expect(runtime.requests.length).toBeGreaterThan(before));
      await waitFor(() => expect(select.getAttribute("aria-busy")).toBe("false"));
      return runtime.requests.at(-1)?.params;
    };
    expect(await saved(preset(), "None")).toMatchObject({
      patch: { agents: { defaults: { defaultPreset: "" } } },
      scope: "project",
    });
    expect(await saved(preset(), "Inherit user default")).toMatchObject({
      patch: { agents: { defaults: { defaultPreset: null } } },
    });
    expect(await saved(goal(), "Inherit user default")).toMatchObject({
      patch: { goal: { completionVerifier: null } },
      scope: "project",
    });
  });

  it("offers Full access only outside the project scope and says when a project asks for it", async () => {
    const runtime = new TestRuntime([project], [thread], []);
    runtime.settingsState = {
      ...runtime.settingsState,
      ignoredProjectSecurity: ["accessPreset"],
    };
    render(<App runtime={runtime} />);

    await screen.findByRole("heading", { name: "Recovered task" });
    fireEvent.click(screen.getByRole("button", { name: "Settings" }));
    const scope = await screen.findByRole("combobox", { name: "Save to" });
    expect(
      screen.getByText(/project's deepcode_config\.json asks for Full access/),
    ).toBeTruthy();
    const fullAccess = () =>
      within(
        screen.getByRole("combobox", { name: "Default Session access" }),
      ).getByRole("option", { name: /^Full access/ }) as HTMLOptionElement;
    expect(fullAccess().disabled).toBe(false);

    fireEvent.change(scope, { target: { value: "project" } });

    expect(fullAccess().disabled).toBe(true);
    expect(fullAccess().textContent).toContain("user settings or one Session");
  });

  it("says when a project asks for looser settings and keeps a looser project default closed", async () => {
    const runtime = new TestRuntime([project], [thread], []);
    runtime.settingsState = {
      ...runtime.settingsState,
      userAccessPreset: "read_only",
      ignoredProjectSecurity: ["looserAccess"],
    };
    render(<App runtime={runtime} />);

    await screen.findByRole("heading", { name: "Recovered task" });
    fireEvent.click(screen.getByRole("button", { name: "Settings" }));
    const scope = await screen.findByRole("combobox", { name: "Save to" });
    expect(
      screen.getByText(
        /asks for a default access less strict than yours\. DeepCode ignores that: a project's settings file can make your settings stricter, not looser/,
      ),
    ).toBeTruthy();
    expect(screen.queryByText(/asks for Full access/)).toBeNull();
    const ask = () =>
      within(
        screen.getByRole("combobox", { name: "Default Session access" }),
      ).getByRole("option", { name: /^Ask/ }) as HTMLOptionElement;
    expect(ask().disabled).toBe(false);

    fireEvent.change(scope, { target: { value: "project" } });

    expect(ask().disabled).toBe(true);
    expect(ask().textContent).toContain("less strict than your user default");
  });

  it("says when a setting did not save and keeps the model draft", async () => {
    const runtime = new TestRuntime([project], [thread], []);
    const original = runtime.request.bind(runtime);
    let failedUpdates = 0;
    vi.spyOn(runtime, "request").mockImplementation(async (method, params) => {
      if (method === "settings/update") {
        failedUpdates += 1;
        throw new Error("config is locked");
      }
      return original(method, params);
    });
    render(<App runtime={runtime} />);

    await screen.findByRole("heading", { name: "Recovered task" });
    fireEvent.click(screen.getByRole("button", { name: "Settings" }));
    const dialog = await screen.findByRole(
      "dialog",
      { name: "Settings" },
      { timeout: 5_000 },
    );
    const access = (await within(dialog).findByRole("combobox", {
      name: "Default Session access",
    })) as HTMLSelectElement;
    fireEvent.change(access, { target: { value: "read_only" } });
    // A choice that did not save shows the old value again, and why.
    expect((await within(dialog).findByRole("alert")).textContent).toBe(
      "config is locked",
    );
    await waitFor(() => expect(access.getAttribute("aria-busy")).toBe("false"));
    // The row keeps the keyboard focus: it was never disabled.
    expect(access.disabled).toBe(false);
    expect(access.value).toBe("");
    expect(failedUpdates).toBe(1);
    // The app's own error is gone after any other action; the reason is not.
    fireEvent.click(screen.getByRole("button", { name: "Dismiss error" }));
    expect(within(dialog).getByRole("alert").textContent).toBe("config is locked");

    fireEvent.click(within(dialog).getByRole("button", { name: "Models" }));
    const effort = (await within(dialog).findByRole("combobox", {
      name: "Reasoning effort",
    })) as HTMLSelectElement;
    await waitFor(() =>
      expect(Array.from(effort.options, (option) => option.value)).toContain(
        "high",
      ),
    );
    fireEvent.change(effort, { target: { value: "high" } });
    const saveDefaults = within(dialog).getByRole("button", {
      name: "Save defaults",
    }) as HTMLButtonElement;
    fireEvent.click(saveDefaults);
    await waitFor(() => expect(failedUpdates).toBe(2));
    await waitFor(() => expect(saveDefaults.disabled).toBe(false));
    expect(effort.value).toBe("high");
  });

  it("says why the settings cannot be read and still leads to the file", async () => {
    const runtime = new TestRuntime([project], [thread], []);
    const original = runtime.request.bind(runtime);
    let broken = true;
    vi.spyOn(runtime, "request").mockImplementation(async (method, params) => {
      if (broken && method.startsWith("settings/")) {
        throw Object.assign(new Error("Invalid JSON in deepcode_config.json"), {
          code: "CONFIG_INVALID",
        });
      }
      return original(method, params);
    });
    render(<App runtime={runtime} />);

    fireEvent.click(await screen.findByRole("button", { name: "Dismiss error" }));
    fireEvent.click(screen.getByRole("button", { name: "Settings" }));
    const dialog = await screen.findByRole(
      "dialog",
      { name: "Settings" },
      { timeout: 5_000 },
    );
    expect((await within(dialog).findByRole("alert")).textContent).toBe(
      "The configuration needs a fix: Invalid JSON in deepcode_config.json",
    );
    fireEvent.click(
      within(dialog).getByRole("button", { name: "Open configuration file" }),
    );
    await waitFor(() =>
      expect(runtime.openedPaths).toEqual(["/tmp/deepcode_config.json"]),
    );

    // Repaired, broken again under a save, and repaired once more.
    const announce = () =>
      act(async () =>
        runtime.notifications.forEach((receive) =>
          receive({
            jsonrpc: "2.0",
            method: "settings.changed",
            params: { configRevision: "rev-repaired" },
          }),
        ),
      );
    broken = false;
    await announce();
    expect(within(dialog).queryByRole("alert")).toBeNull();
    broken = true;
    fireEvent.change(within(dialog).getByLabelText("Before a Goal is recorded complete"), {
      target: { value: "rule" },
    });
    expect((await within(dialog).findByRole("alert")).textContent).toContain(
      "The configuration needs a fix:",
    );
    broken = false;
    await announce();
    expect(within(dialog).queryByRole("alert")).toBeNull();
  });

  it("configures one shared credential-safe LLM connection from Settings", async () => {
    const runtime = new TestRuntime([project], [thread], []);
    render(<App runtime={runtime} />);

    await screen.findByRole("heading", { name: "Recovered task" });
    fireEvent.click(screen.getByRole("button", { name: "Settings" }));
    fireEvent.click(await screen.findByRole("button", { name: "Models" }));
    await screen.findByRole("heading", { name: "AI providers" });
    fireEvent.change(
      await screen.findByRole("combobox", { name: "Add provider" }),
      { target: { value: "openrouter" } },
    );

    fireEvent.change(screen.getByLabelText("Display name"), {
      target: { value: "Router Desktop" },
    });
    fireEvent.change(screen.getByLabelText("API key"), {
      target: { value: "desktop-test-secret" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save and check" }));

    const connectionName = await screen.findByText("Router Desktop", {
      selector: "strong",
    });
    const card = connectionName.closest("article");
    expect(card).toBeTruthy();
    const request = runtime.requests.find(
      (candidate) => candidate.method === "provider/upsert",
    )?.params as MethodParams["provider/upsert"];
    expect(request.connection).toMatchObject({
      id: "openrouter",
      label: "Router Desktop",
      template: "openrouter",
      apiKey: "desktop-test-secret",
    });

    // Saving runs the staged check automatically; its result lands on the
    // row card without a separate Check action.
    expect(
      await within(card as HTMLElement).findByText("Catalog connected"),
    ).toBeTruthy();

    fireEvent.click(
      within(card as HTMLElement).getByRole("button", { name: "Edit" }),
    );
    expect((screen.getByLabelText("API key") as HTMLInputElement).value).toBe(
      "",
    );
    fireEvent.click(screen.getByLabelText("Remove saved API key"));
    fireEvent.click(screen.getByRole("button", { name: "Save and check" }));
    await waitFor(() => {
      expect(
        runtime.requests.filter(
          (candidate) => candidate.method === "provider/upsert",
        ),
      ).toHaveLength(2);
    });
    const clearRequest = runtime.requests.filter(
      (candidate) => candidate.method === "provider/upsert",
    )[1].params as MethodParams["provider/upsert"];
    expect(clearRequest.connection.clearApiKey).toBe(true);
    expect(clearRequest.connection.apiKey).toBeUndefined();
  });

  it("warns when the launch environment shadows a pasted API key", async () => {
    const runtime = new TestRuntime([project], [thread], []);
    render(<App runtime={runtime} />);

    await screen.findByRole("heading", { name: "Recovered task" });
    fireEvent.click(screen.getByRole("button", { name: "Settings" }));
    fireEvent.click(await screen.findByRole("button", { name: "Models" }));
    await screen.findByRole("heading", { name: "AI providers" });

    // The stubbed openai connection resolves its key from the environment.
    const connectionName = await screen.findByText("OpenAI", {
      selector: "strong",
    });
    const card = connectionName.closest("article");
    fireEvent.click(
      within(card as HTMLElement).getByRole("button", { name: "Edit" }),
    );
    expect(
      screen.getByText(/OPENAI_API_KEY currently provides this key/),
    ).toBeTruthy();
    // The dsh posture: an environment-provided key locks the field instead
    // of accepting a paste that cannot take effect.
    const keyInput = screen.getByLabelText("API key") as HTMLInputElement;
    expect(keyInput.disabled).toBe(true);
    expect(keyInput.placeholder).toMatch(/launch environment/);
  });

  it("offers the provider directory through the Add provider dropdown", async () => {
    const runtime = new TestRuntime([project], [thread], []);
    render(<App runtime={runtime} />);

    await screen.findByRole("heading", { name: "Recovered task" });
    fireEvent.click(screen.getByRole("button", { name: "Settings" }));
    fireEvent.click(await screen.findByRole("button", { name: "Models" }));
    await screen.findByRole("heading", { name: "AI providers" });

    const picker = (await screen.findByRole("combobox", {
      name: "Add provider",
    })) as HTMLSelectElement;
    const labels = Array.from(picker.options).map((option) => option.text);
    expect(labels.some((label) => label.includes("Anthropic"))).toBe(true);
    fireEvent.change(picker, { target: { value: "anthropic" } });
    // One pick opens the editor prefilled from the template.
    expect(
      await screen.findByRole("dialog", { name: /Connect a provider/ }),
    ).toBeTruthy();
    expect(
      (screen.getByLabelText("Display name") as HTMLInputElement).placeholder,
    ).toBe("Anthropic");
  });

  it("fetches a connection's live models and adopts picks into its manual list", async () => {
    const runtime = new TestRuntime([project], [thread], []);
    render(<App runtime={runtime} />);

    await screen.findByRole("heading", { name: "Recovered task" });
    fireEvent.click(screen.getByRole("button", { name: "Settings" }));
    fireEvent.click(await screen.findByRole("button", { name: "Models" }));
    await screen.findByRole("heading", { name: "AI providers" });
    const connectionName = await screen.findByText("OpenAI", {
      selector: "strong",
    });
    const card = connectionName.closest("article");
    fireEvent.click(
      within(card as HTMLElement).getByRole("button", { name: "Edit" }),
    );

    fireEvent.click(
      screen.getByRole("button", { name: "Fetch models from provider" }),
    );
    const discovered = await screen.findByRole("list", {
      name: "Discovered models",
    });
    const option = within(discovered).getByText("gpt-5-mini", {
      selector: "strong",
    });
    fireEvent.click(option.closest("label") as HTMLElement);
    fireEvent.click(
      screen.getByRole("button", { name: /Add 1 model to this connection/ }),
    );
    // Adoption lands the pick as an editable declaration row carrying what
    // discovery learned (capacities), and the fetch probed the form state
    // through provider/discover — nothing was stored by the probe itself.
    const idInputs = screen.getAllByLabelText("Model ID") as HTMLInputElement[];
    expect(idInputs.map((input) => input.value)).toContain("gpt-5-mini");
    expect(runtime.calls).toContain("provider/discover");
    const discoverParams = runtime.requests.find(
      (request) => request.method === "provider/discover",
    )?.params as MethodParams["provider/discover"];
    expect(discoverParams.connection).toMatchObject({ id: "openai", protocol: "auto", auth: "api_key" });

    fireEvent.click(screen.getByRole("button", { name: "Save and check" }));
    await waitFor(() => {
      const request = runtime.requests.find(
        (candidate) => candidate.method === "provider/upsert",
      )?.params as MethodParams["provider/upsert"];
      expect(request.connection.modelCatalog).toBe("manual");
      expect(request.connection.manualModels).toEqual([
        {
          id: "gpt-5-mini",
          contextWindow: 400000,
          maxOutputTokens: 128000,
        },
      ]);
    });
  });

  it("saves and verifies the selected Agent model with the project context", async () => {
    const runtime = new TestRuntime([project], [thread], []);
    render(<App runtime={runtime} />);

    await screen.findByRole("heading", { name: "Recovered task" });
    fireEvent.click(screen.getByRole("button", { name: "Settings" }));
    fireEvent.click(await screen.findByRole("button", { name: "Models" }));
    const providersHeading = await screen.findByRole("heading", {
      name: "AI providers",
    });
    const modelHeading = screen.getByRole("heading", { name: "Agent model" });
    expect(
      providersHeading.compareDocumentPosition(modelHeading) &
        Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();

    const verifyModel = screen.getByRole("button", {
      name: "Save and verify model",
    }) as HTMLButtonElement;
    await waitFor(() => expect(verifyModel.disabled).toBe(false));
    fireEvent.change(screen.getByLabelText("Max output tokens"), {
      target: { value: "4096" },
    });
    fireEvent.click(verifyModel);

    await waitFor(() => {
      const request = runtime.requests.find(
        (candidate) => candidate.method === "provider/test",
      );
      // No connection is chosen, so the service picks as a Session would.
      expect(request?.params).toEqual({
        projectId: project.id,
        model: "gpt-5",
      });
    });
    expect(await screen.findByText("Model request verified")).toBeTruthy();
    const methods = runtime.requests.map((request) => request.method);
    expect(methods).toContain("settings/update");
    expect(methods.indexOf("settings/update")).toBeLessThan(
      methods.indexOf("provider/test"),
    );
  });

  it("offers the default model's published effort ladder and saves the pick", async () => {
    const runtime = new TestRuntime([project], [thread], []);
    render(<App runtime={runtime} />);

    await screen.findByRole("heading", { name: "Recovered task" });
    fireEvent.click(screen.getByRole("button", { name: "Settings" }));
    fireEvent.click(await screen.findByRole("button", { name: "Models" }));
    const effort = (await screen.findByRole("combobox", {
      name: "Reasoning effort",
    })) as HTMLSelectElement;

    // Adapter-owned options: auto/off plus the model's published levels.
    await waitFor(() => {
      const values = Array.from(effort.options).map((option) => option.value);
      expect(values).toEqual(["", "auto", "none", "low", "medium", "high"]);
    });

    fireEvent.change(effort, { target: { value: "high" } });
    fireEvent.click(screen.getByRole("button", { name: "Save defaults" }));

    await waitFor(() =>
      expect(
        runtime.requests.find(
          (request) =>
            request.method === "settings/update" &&
            (request.params as MethodParams["settings/update"]).patch.agents !==
              undefined,
        )?.params,
      ).toMatchObject({
        // Only what was edited is written.
        patch: { agents: { defaults: { reasoningEffort: "high" } } },
      }),
    );
  });

  it("checks and installs only a verified desktop update selected by the user", async () => {
    const runtime = new TestRuntime([project], [thread], [], [], {
      currentVersion: "0.1.0",
      version: "0.2.0",
      date: "2026-07-16T00:00:00Z",
      body: "Release reliability improvements.",
    });
    render(<App runtime={runtime} />);

    await screen.findByRole("heading", { name: "Recovered task" });
    fireEvent.click(screen.getByRole("button", { name: "Settings" }));
    fireEvent.click(await screen.findByRole("button", { name: "About" }));
    await screen.findByRole("heading", { name: "Application updates" });
    fireEvent.click(screen.getByRole("button", { name: "Check for updates" }));

    expect(await screen.findByText(/DeepCode 0.2.0 is available/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Install 0.2.0" }));
    await waitFor(() => expect(runtime.updateInstallCount).toBe(1));
  });

  it("restores a thread and its final durable item from event replay", async () => {
    const runtime = new TestRuntime([project], [thread], recoveryEvents);
    render(<App runtime={runtime} />);

    await waitFor(() => {
      expect(
        screen.getByRole("heading", { name: "Recovered task" }),
      ).toBeTruthy();
      expect(screen.getByText("Recovered final answer")).toBeTruthy();
    });
    expect(runtime.calls.slice(0, 5)).toEqual([
      "project/list",
      "thread/list",
      "thread/resume",
      "event/replay",
      "thread/goal/get",
    ]);
    expect(runtime.calls).toContain("settings/read");
    expect(runtime.calls).not.toContain("file/list");
    fireEvent.click(screen.getByRole("button", { name: /Review/ }));
    await waitFor(() => {
      expect(runtime.calls).toContain("file/list");
      expect(runtime.calls).toContain("git/diff");
    });
  });

  it("keeps missing-workspace Sessions readable and non-executable", async () => {
    const recoveredProject: Project = {
      ...project,
      id: "project-recovered-history",
      canonicalPath:
        "/srv/deepcode-data/sessions/.missing-workspaces/session-77f8ff1b",
      displayName: "session-77f8ff1b",
    };
    const recoveredThread: Thread = {
      ...thread,
      id: "session-77f8ff1b",
      projectId: recoveredProject.id,
      title: "Session 77f8ff1b",
      workspacePath: recoveredProject.canonicalPath,
    };
    const runtime = new TestRuntime([recoveredProject], [recoveredThread], []);
    render(<App runtime={runtime} />);

    await screen.findByRole("heading", { name: "Session 77f8ff1b" });

    expect(screen.getAllByText("Previous Sessions").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Folder unavailable").length).toBeGreaterThan(0);
    expect(
      screen.getByText(
        "The original folder is unavailable. This Session remains readable.",
      ),
    ).toBeTruthy();
    expect(
      (
        screen.getByRole("textbox", {
          name: "Task instruction",
        }) as HTMLTextAreaElement
      ).disabled,
    ).toBe(true);
    expect(
      (
        screen.getByRole("button", {
          name: /New Session/,
        }) as HTMLButtonElement
      ).disabled,
    ).toBe(true);
    expect(screen.queryByText("Trusted")).toBeNull();
  });

  it("keeps a restored untrusted Session editable and runs only after trust", async () => {
    const discoveredProject: Project = {
      ...project,
      id: "project-discovered",
      canonicalPath: "/workspace/existing-cli-project",
      displayName: "Existing CLI project",
      trustState: "untrusted",
      settings: { sessionDiscovered: true },
    };
    const restoredThread: Thread = {
      ...thread,
      id: "session-restored",
      projectId: discoveredProject.id,
      workspacePath: discoveredProject.canonicalPath,
      title: "Existing CLI Session",
    };
    const runtime = new TestRuntime([discoveredProject], [restoredThread], []);
    render(<App runtime={runtime} />);

    const composer = await screen.findByRole("textbox", {
      name: "Task instruction",
    });
    expect((composer as HTMLTextAreaElement).disabled).toBe(false);
    expect(
      screen.getByText("Trust this folder before agent execution."),
    ).toBeTruthy();

    fireEvent.change(composer, {
      target: { value: "Continue this existing Session" },
    });
    fireEvent.keyDown(composer, { key: "Enter" });
    expect(runtime.calls).not.toContain("turn/start");
    expect((composer as HTMLTextAreaElement).value).toBe(
      "Continue this existing Session",
    );

    fireEvent.click(screen.getByRole("button", { name: "Trust folder" }));
    const dialog = await screen.findByRole("alertdialog", {
      name: "Trust “Existing CLI project”?",
    });
    fireEvent.click(within(dialog).getByRole("button", { name: "Trust folder" }));
    await waitFor(() => expect(runtime.calls).toContain("project/update"));
    fireEvent.keyDown(composer, { key: "Enter" });
    await waitFor(() => expect(runtime.calls).toContain("turn/start"));
  });

  it("asks before trusting a folder and names the access and hooks that apply", async () => {
    const untrusted: Project = { ...project, trustState: "untrusted" };
    const runtime = new TestRuntime([untrusted], [thread], []);
    runtime.settingsState = {
      ...runtime.settingsState,
      resolvedDefaultSecurityProfile: fullAccessSecurityProfile,
    };
    runtime.projectHooks = ["sh .deepcode/check.sh", "npm run lint"];
    render(<App runtime={runtime} />);

    const trigger = await screen.findByRole("button", { name: "Trust folder" });
    trigger.focus();
    fireEvent.click(trigger);
    const dialog = await screen.findByRole("alertdialog", {
      name: `Trust “${project.displayName}”?`,
    });
    // The access that will apply, read from the resolved default.
    expect(
      within(dialog).getByText(
        "Agent access for new Turns: Full access (the current default).",
      ),
    ).toBeTruthy();
    expect(dialog.textContent).toContain("outside the workspace sandbox");
    expect(dialog.textContent).toContain("hooks");
    expect(
      await within(dialog).findByText("Project hooks declared now: 2.", {
        exact: false,
      }),
    ).toBeTruthy();
    expect(dialog.textContent).toContain(project.canonicalPath);
    // Cancel is the default, and cancelling trusts nothing.
    expect(document.activeElement).toBe(
      within(dialog).getByRole("button", { name: "Cancel" }),
    );
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(document.activeElement).toBe(trigger);
    expect(runtime.calls).not.toContain("project/update");

    // Escape cancels too.
    fireEvent.click(trigger);
    await screen.findByRole("alertdialog");
    fireEvent.keyDown(document.activeElement!, { key: "Escape" });
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(runtime.calls).not.toContain("project/update");
  });

  it("names the Session's own access override in the trust confirmation", async () => {
    const untrusted: Project = { ...project, trustState: "untrusted" };
    const readOnlyThread: Thread = { ...thread, accessPresetOverride: "read_only" };
    const runtime = new TestRuntime([untrusted], [readOnlyThread], []);
    render(<App runtime={runtime} />);

    fireEvent.click(await screen.findByRole("button", { name: "Trust folder" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(
      within(dialog).getByText("Agent access in this Session: Read only."),
    ).toBeTruthy();
    expect(
      await within(dialog).findByText(
        "This folder declares no project hooks right now.",
        { exact: false },
      ),
    ).toBeTruthy();
    fireEvent.click(within(dialog).getByRole("button", { name: "Trust folder" }));
    await waitFor(() => expect(runtime.calls).toContain("project/update"));
    expect(
      runtime.requests.find((request) => request.method === "project/update")
        ?.params,
    ).toEqual({ projectId: project.id, trustState: "trusted" });
  });

  it("takes a project off the list and opens the next one", async () => {
    const secondProject: Project = {
      ...project,
      id: "project-2",
      canonicalPath: "/workspace/another",
      displayName: "Another repo",
    };
    const secondThread: Thread = {
      ...thread,
      id: "thread-2",
      projectId: secondProject.id,
      title: "Cross-project task",
    };
    const runtime = new TestRuntime([project, secondProject], [thread, secondThread], []);
    render(<App runtime={runtime} />);
    await screen.findByRole("heading", { name: "Recovered task" });

    fireEvent.click(
      screen.getByRole("button", { name: `Project actions for ${project.displayName}` }),
    );
    fireEvent.click(screen.getByRole("menuitem", { name: "Remove from the list" }));
    const question = screen.getByRole("alertdialog");
    expect(question.textContent).toContain("Nothing on disk is deleted.");
    fireEvent.click(within(question).getByRole("button", { name: "Remove from the list" }));

    await screen.findByRole("heading", { name: "Cross-project task" });
    expect(screen.queryByRole("button", { name: project.displayName })).toBeNull();
    expect(screen.queryByText("Recovered task")).toBeNull();
  });

  it("asks before it trusts a project from its menu, and not before it stops", async () => {
    const other: Project = {
      ...project,
      id: "project-2",
      canonicalPath: "/workspace/another",
      displayName: "Another repo",
    };
    const runtime = new TestRuntime([project, other], [thread], []);
    render(<App runtime={runtime} />);
    await screen.findByRole("heading", { name: "Recovered task" });
    const choose = (item: string) => {
      fireEvent.click(
        screen.getByRole("button", { name: "Project actions for Another repo" }),
      );
      fireEvent.click(screen.getByRole("menuitem", { name: item }));
    };
    const changes = () =>
      runtime.requests
        .filter((request) => request.method === "project/update")
        .map((request) => request.params);

    choose("Stop trusting this folder");
    await screen.findByLabelText("Project not trusted");
    expect(changes()).toEqual([{ projectId: other.id, trustState: "untrusted" }]);

    choose("Trust this folder");
    const dialog = await screen.findByRole("alertdialog", { name: "Trust “Another repo”?" });
    expect(dialog.textContent).toContain(other.canonicalPath);
    expect(changes()).toHaveLength(1);
    fireEvent.click(within(dialog).getByRole("button", { name: "Trust folder" }));
    await waitFor(() =>
      expect(changes()[1]).toEqual({ projectId: other.id, trustState: "trusted" }),
    );
    // The open Session stays open.
    expect(screen.getByRole("heading", { name: "Recovered task" })).toBeTruthy();
  });

  it("reveals Session rows through project disclosure instead of expanding every project", async () => {
    const secondProject: Project = {
      ...project,
      id: "project-collapsed",
      canonicalPath: "/workspace/collapsed",
      displayName: "Collapsed project",
    };
    const secondThread: Thread = {
      ...thread,
      id: "thread-collapsed",
      projectId: secondProject.id,
      title: "Hidden until expanded",
      workspacePath: secondProject.canonicalPath,
    };
    const runtime = new TestRuntime(
      [project, secondProject],
      [thread, secondThread],
      [],
    );
    render(<App runtime={runtime} />);

    await screen.findByRole("heading", { name: "Recovered task" });
    expect(
      screen.getByRole("button", { name: "Open Session Recovered task" }),
    ).toBeTruthy();
    expect(
      screen.queryByRole("button", {
        name: "Open Session Hidden until expanded",
      }),
    ).toBeNull();

    const projectDisclosure = screen.getByRole("button", {
      name: "Collapsed project",
    });
    expect(projectDisclosure.getAttribute("aria-expanded")).toBe("false");
    fireEvent.click(projectDisclosure);

    await screen.findByRole("heading", { name: "Hidden until expanded" });
    expect(projectDisclosure.getAttribute("aria-expanded")).toBe("true");
    expect(
      screen.getByRole("button", {
        name: "Open Session Hidden until expanded",
      }),
    ).toBeTruthy();

    fireEvent.click(projectDisclosure);
    expect(projectDisclosure.getAttribute("aria-expanded")).toBe("false");
    expect(
      screen.queryByRole("button", {
        name: "Open Session Hidden until expanded",
      }),
    ).toBeNull();
  });

  it("searches Sessions across projects and changes project context atomically", async () => {
    const secondProject: Project = {
      ...project,
      id: "project-2",
      canonicalPath: "/workspace/another",
      displayName: "Another repo",
    };
    const secondThread: Thread = {
      ...thread,
      id: "thread-2",
      projectId: secondProject.id,
      title: "Cross-project task",
      workspacePath: secondProject.canonicalPath,
      updatedAt: "2026-07-16T01:00:00Z",
    };
    const runtime = new TestRuntime(
      [project, secondProject],
      [thread, secondThread],
      [],
    );
    render(<App runtime={runtime} />);

    await waitFor(() =>
      expect(
        screen.getByRole("heading", { name: "Recovered task" }),
      ).toBeTruthy(),
    );
    const search = screen.getByPlaceholderText("Search Sessions");
    fireEvent.change(search, { target: { value: "Cross-project" } });
    expect(
      screen.getByRole("button", { name: "Open Session Cross-project task" }),
    ).toBeTruthy();
    // Enter opens the first match.
    fireEvent.keyDown(search, { key: "Enter" });

    await waitFor(() => {
      expect(
        screen.getByRole("heading", { name: "Cross-project task" }),
      ).toBeTruthy();
      expect(screen.getAllByText("Another repo").length).toBeGreaterThanOrEqual(
        2,
      );
    });
  });

  it("renames and archives the canonical Session through the App Server", async () => {
    const runtime = new TestRuntime([project], [thread], recoveryEvents);
    render(<App runtime={runtime} />);

    await waitFor(() =>
      expect(
        screen.getByRole("heading", { name: "Recovered task" }),
      ).toBeTruthy(),
    );
    fireEvent.click(
      screen.getByRole("button", {
        name: "Session actions for Recovered task",
      }),
    );
    fireEvent.click(screen.getByRole("menuitem", { name: "Rename" }));
    const renameInput = screen.getByRole("textbox", { name: "Rename Session" });
    fireEvent.change(renameInput, { target: { value: "Architecture audit" } });
    fireEvent.click(screen.getByRole("button", { name: "Save Session name" }));

    await waitFor(() =>
      expect(
        screen.getByRole("heading", { name: "Architecture audit" }),
      ).toBeTruthy(),
    );
    fireEvent.click(
      screen.getByRole("button", {
        name: "Session actions for Architecture audit",
      }),
    );
    fireEvent.click(screen.getByRole("menuitem", { name: "Archive" }));
    fireEvent.click(screen.getByRole("button", { name: "Archive" }));

    await waitFor(() => {
      expect(
        screen.getByRole("heading", {
          name: "No Sessions here yet",
        }),
      ).toBeTruthy();
      expect(
        screen.queryByRole("button", {
          name: "Open Session Architecture audit",
        }),
      ).toBeNull();
    });
    expect(runtime.calls).toContain("thread/rename");
    expect(runtime.calls).toContain("thread/archive");

    fireEvent.click(screen.getByRole("button", { name: "Settings" }));
    fireEvent.click(await screen.findByRole("button", { name: "Archived" }));
    fireEvent.click(
      await screen.findByRole("button", { name: "Restore Architecture audit" }),
    );
    expect(await screen.findByText(/Nothing archived/)).toBeTruthy();
    expect(
      screen.getByRole("button", { name: "Open Session Architecture audit" }),
    ).toBeTruthy();
  });

  it("permanently deletes a Session only after explicit destructive confirmation", async () => {
    const runtime = new TestRuntime([project], [thread], recoveryEvents);
    render(<App runtime={runtime} />);

    await screen.findByRole("heading", { name: "Recovered task" });
    fireEvent.click(
      screen.getByRole("button", {
        name: "Session actions for Recovered task",
      }),
    );
    fireEvent.click(
      screen.getByRole("menuitem", { name: "Delete permanently" }),
    );

    const dialog = screen.getByRole("alertdialog", {
      name: "Delete “Recovered task” permanently?",
    });
    expect(
      within(dialog).getByText("Workspace files stay untouched.", {
        exact: false,
      }),
    ).toBeTruthy();
    expect(runtime.calls).not.toContain("thread/delete");

    fireEvent.click(
      within(dialog).getByRole("button", { name: "Delete permanently" }),
    );

    await waitFor(() => expect(runtime.calls).toContain("thread/delete"));
    expect(
      screen.queryByRole("button", { name: "Open Session Recovered task" }),
    ).toBeNull();
    expect(
      runtime.requests.find((request) => request.method === "thread/delete")
        ?.params,
    ).toEqual({ threadId: thread.id });
  });

  it("retries a turn that was interrupted by App Server recovery", async () => {
    const runtime = new TestRuntime([project], [thread], failedRecoveryEvents);
    render(<App runtime={runtime} />);

    const retry = await screen.findByRole("button", { name: "Retry" });
    expect(
      screen.getByText(
        "The previous process stopped. Retry from the same prompt.",
      ),
    ).toBeTruthy();
    fireEvent.click(retry);

    await waitFor(() => expect(runtime.calls).toContain("turn/retry"));
    expect(
      runtime.requests.find((request) => request.method === "turn/retry")
        ?.params,
    ).toEqual({
      turnId: failedTurn.id,
      // The model and permissions chosen now, not the ones that failed.
      useCurrentSelection: true,
    });
  });

  it("resumes the Goal when its stopped Turn is tried again", async () => {
    const goal = {
      id: "goal-1",
      threadId: thread.id,
      objective: "Ship",
      status: "blocked",
      tokenBudget: null,
      tokensUsed: 0,
      timeUsedSeconds: 0,
      skillIds: [],
      checks: [],
      proposedChecks: [],
      createdAt: turn.startedAt!,
      updatedAt: turn.startedAt!,
    } as Goal;
    const goalTurn: Turn = { ...failedTurn, goalId: goal.id };
    const events: Event[] = [
      { ...failedRecoveryEvents[0], payload: { turn: goalTurn as unknown as JsonValue } },
      {
        ...failedRecoveryEvents[1],
        payload: {
          item: {
            ...failedCompletion,
            kind: "user_message",
            status: "completed",
            summary: "Continue",
            payload: { text: "Continue", source: "goal_continuation" },
          } as unknown as JsonValue,
        },
      },
    ];
    const runtime = new TestRuntime([project], [thread], events, [], null, goal);
    render(<App runtime={runtime} />);
    fireEvent.click(await screen.findByRole("button", { name: "Retry" }));

    await waitFor(() => expect(runtime.calls).toContain("thread/goal/resume"));
    expect(runtime.calls).not.toContain("turn/retry");
  });

  it("presents legacy Turn items in their durable ordinal order", async () => {
    const runtime = new TestRuntime([project], [thread], presentationEvents);
    render(<App runtime={runtime} />);

    const answer = await screen.findByRole("heading", {
      name: "Repository findings",
    });
    const plan = screen.getByText("Execution plan", { selector: "strong" });
    const tool = screen.getByText("Ran the focused tests");

    expect(screen.getByText("Worked for 2s")).toBeTruthy();
    expect(
      plan.compareDocumentPosition(tool) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
    expect(
      tool.compareDocumentPosition(answer) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
    expect(screen.getByText("Inspect files")).toBeTruthy();
    expect(screen.queryByText("Turn complete")).toBeNull();
  });

  it("shows approval arguments and applies the durable decision", async () => {
    const runtime = new TestRuntime([project], [thread], approvalEvents);
    render(<App runtime={runtime} />);

    await screen.findByText("execute_bash");
    expect(screen.getByText(/pytest -q/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Allow once" }));

    // The resolved approval says what was decided, once.
    await waitFor(() => expect(screen.getAllByText("Allowed once")).toHaveLength(1));
    expect(runtime.calls).toContain("approval/respond");
  });

  it("keeps a per-Session draft and sends with Enter", async () => {
    const firstRuntime = new TestRuntime([project], [thread], []);
    const firstView = render(<App runtime={firstRuntime} />);
    const firstComposer = await screen.findByRole("textbox", {
      name: "Task instruction",
    });
    fireEvent.change(firstComposer, {
      target: { value: "Finish the recovery audit" },
    });
    firstView.unmount();

    const secondRuntime = new TestRuntime([project], [thread], []);
    render(<App runtime={secondRuntime} />);
    const restoredComposer = await screen.findByRole("textbox", {
      name: "Task instruction",
    });
    expect((restoredComposer as HTMLTextAreaElement).value).toBe(
      "Finish the recovery audit",
    );
    fireEvent.keyDown(restoredComposer, { key: "Enter" });

    await waitFor(() => expect(secondRuntime.calls).toContain("turn/start"));
    expect((restoredComposer as HTMLTextAreaElement).value).toBe("");
  });

  it("titles a new Desktop Session from its first prompt like the CLI", async () => {
    const untitledThread = { ...thread, title: "New task" };
    const runtime = new TestRuntime([project], [untitledThread], []);
    render(<App runtime={runtime} />);

    const composer = await screen.findByRole("textbox", {
      name: "Task instruction",
    });
    fireEvent.change(composer, {
      target: {
        value:
          "Implement durable model selection\nKeep CLI behavior unchanged.",
      },
    });
    fireEvent.keyDown(composer, { key: "Enter" });

    await waitFor(() =>
      expect(
        screen.getByRole("heading", {
          name: "Implement durable model selection",
        }),
      ).toBeTruthy(),
    );
    expect(runtime.calls).toContain("thread/rename");
  });

  it("completes a file and a command from the message box with the keyboard", async () => {
    const runtime = new TestRuntime([project], [thread], []);
    const request = runtime.request.bind(runtime);
    vi.spyOn(runtime, "request").mockImplementation((async (method, params) =>
      method === "file/list"
        ? {
            entries: [
              { path: "src", name: "src", kind: "directory", hidden: false },
              { path: "src/main.py", name: "main.py", kind: "file", hidden: false },
            ],
            truncated: false,
          }
        : request(method, params)) as typeof runtime.request);
    render(<App runtime={runtime} />);

    const box = (await screen.findByLabelText("Task instruction")) as HTMLTextAreaElement;
    fireEvent.change(box, { target: { value: "Fix @mai" } });
    expect(
      (await screen.findByRole("option", { name: /main\.py/ })).getAttribute("aria-selected"),
    ).toBe("true");
    fireEvent.keyDown(box, { key: "Enter" });
    expect(box.value).toBe("Fix src/main.py ");
    expect(runtime.calls).not.toContain("turn/start");

    fireEvent.change(box, { target: { value: "/re" } });
    fireEvent.keyDown(box, { key: "ArrowDown" });
    fireEvent.keyDown(box, { key: "Enter" });
    expect(box.value).toBe("/rename ");
  });

  it("applies real per-Session model and access settings", async () => {
    const runtime = new TestRuntime([project], [thread], []);
    render(<App runtime={runtime} />);

    const model = await screen.findByRole("button", { name: "Session model" });
    const permissions = screen.getByRole("combobox", {
      name: "New submissions access",
    });
    expect((permissions as HTMLSelectElement).value).toBe("");
    expect(screen.getByRole("option", { name: "Default · Ask" })).toBeTruthy();

    // Opening it reads the connections again: a key saved meanwhile counts.
    const lists = () =>
      runtime.calls.filter((method) => method === "provider/list").length;
    const before = lists();
    fireEvent.click(model);
    await waitFor(() => expect(lists()).toBe(before + 1));
    const option = await screen.findByRole("option", { name: /gpt-5-mini/ });
    fireEvent.click(option);
    const highEffort = screen.getByRole("radio", { name: "High" });
    fireEvent.click(highEffort);
    expect(highEffort.getAttribute("aria-checked")).toBe("true");
    fireEvent.change(
      screen.getByRole("combobox", { name: "Context window cap" }),
      { target: { value: "64000" } },
    );
    await waitFor(() => {
      expect(runtime.calls).toContain("thread/execution/update");
      expect(screen.getByText("gpt-5-mini")).toBeTruthy();
    });
    expect(
      runtime.requests
        .filter((request) => request.method === "thread/execution/update")
        .at(-1)?.params,
    ).toEqual({
      threadId: thread.id,
      connectionId: "openai",
      model: "gpt-5-mini",
      reasoningEffort: "high",
      contextWindow: 64_000,
    });

    fireEvent.change(permissions, { target: { value: "read_only" } });
    await waitFor(() => {
      expect((permissions as HTMLSelectElement).value).toBe("read_only");
      expect(runtime.calls).toContain("thread/permission/update");
    });
    expect(
      runtime.requests.find(
        (request) => request.method === "thread/permission/update",
      )?.params,
    ).toEqual({
      threadId: thread.id,
      accessPreset: "read_only",
    });
  });

  it("selects an agent preset for a blank Session and hides broken ones", async () => {
    const runtime = new TestRuntime([project], [thread], []);
    render(<App runtime={runtime} />);

    const trigger = await screen.findByRole("button", {
      name: "Agent preset",
    });
    expect(trigger.textContent).toContain("Agent");
    fireEvent.click(trigger);
    expect(
      await screen.findByRole("option", { name: /Code reader/ }),
    ).toBeTruthy();
    // A broken preset cannot compose a session, so it is never offered.
    expect(screen.queryByRole("option", { name: /damaged/ })).toBeNull();

    fireEvent.click(screen.getByRole("option", { name: /Code reader/ }));
    await waitFor(() => {
      expect(runtime.calls).toContain("preset/select");
      expect(trigger.textContent).toContain("Code reader");
    });
    expect(
      runtime.requests.find((request) => request.method === "preset/select")
        ?.params,
    ).toEqual({
      threadId: thread.id,
      agentPreset: "code-reader",
    });
    expect((trigger as HTMLButtonElement).disabled).toBe(false);
  });

  it("requires confirmation before enabling persistent Full access", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    const runtime = new TestRuntime([project], [thread], []);
    render(<App runtime={runtime} />);

    const permissions = await screen.findByRole("combobox", {
      name: "New submissions access",
    });
    fireEvent.change(permissions, { target: { value: "full_access" } });
    await waitFor(() => expect(confirm).toHaveBeenCalledTimes(1));
    expect((permissions as HTMLSelectElement).value).toBe("");
    expect(permissions.closest("label")?.getAttribute("data-access")).toBe(
      "ask",
    );
    expect(runtime.calls).not.toContain("thread/permission/update");

    confirm.mockReturnValue(true);
    fireEvent.change(permissions, { target: { value: "full_access" } });
    await waitFor(() => {
      expect((permissions as HTMLSelectElement).value).toBe("full_access");
      expect(runtime.calls).toContain("thread/permission/update");
    });
    expect(permissions.closest("label")?.getAttribute("data-access")).toBe(
      "full_access",
    );
    expect(
      runtime.requests.find(
        (request) => request.method === "thread/permission/update",
      )?.params,
    ).toEqual({
      threadId: thread.id,
      accessPreset: "full_access",
      riskAcknowledged: true,
    });
  });

  it("keeps frozen Current and Queued access separate from new submissions", async () => {
    const executingTurn: Turn = {
      ...runningTurn,
      executionSecurityProfile: fullAccessSecurityProfile,
    };
    const queuedTurn: Turn = {
      ...turn,
      id: "turn-frozen-queued",
      ordinal: 2,
      prompt: "Run the queued verification",
      status: "queued",
      executionSecurityProfile: askSecurityProfile,
      startedAt: null,
      completedAt: null,
    };
    const events: Event[] = [executingTurn, queuedTurn].map(
      (candidate, index) => ({
        eventId: `event-frozen-access-${candidate.id}`,
        sequence: index + 1,
        type: "turn.updated",
        threadId: thread.id,
        turnId: candidate.id,
        itemId: null,
        timestamp: "2026-07-16T00:00:02Z",
        payload: { turn: candidate as unknown as JsonValue },
      }),
    );
    const runtime = new TestRuntime(
      [project],
      [{ ...thread, status: "running" }],
      events,
    );
    render(<App runtime={runtime} />);

    const currentAccess = await screen.findByLabelText(
      "Current Turn access: Full access",
    );
    const queuedAccess = screen.getByLabelText(
      "Queued Turn access: Ask",
    );
    expect(currentAccess.getAttribute("data-access")).toBe("full_access");
    expect(queuedAccess.getAttribute("data-access")).toBe("ask");
    expect(
      screen.getByText(
        "Active and queued Turns keep their frozen model and access.",
      ),
    ).toBeTruthy();

    const newSubmissions = screen.getByRole("combobox", {
      name: "New submissions access",
    });
    fireEvent.change(newSubmissions, { target: { value: "read_only" } });
    await waitFor(() =>
      expect((newSubmissions as HTMLSelectElement).value).toBe("read_only"),
    );

    expect(currentAccess.getAttribute("data-access")).toBe("full_access");
    expect(currentAccess.textContent).toContain(
      "Current Turn\u00b7Full access",
    );
    expect(queuedAccess.textContent).toContain(
      "Queued (1)\u00b7Ask",
    );
    expect(screen.queryByText("Model & access apply next Turn")).toBeNull();
  });

  it("attaches only workspace files and sends relative context references", async () => {
    const runtime = new TestRuntime(
      [project],
      [thread],
      [],
      ["/workspace/deepcode/src/App.tsx", "/tmp/outside.txt"],
    );
    render(<App runtime={runtime} />);

    await screen.findByRole("heading", { name: "Recovered task" });
    fireEvent.click(
      await screen.findByRole("button", { name: "Add files, Skills or a Goal" }),
    );
    fireEvent.click(
      screen.getByRole("button", { name: "Add files" }),
    );
    await screen.findByText("App.tsx");
    expect(
      screen.getByText(
        "Only files inside this Session workspace can be attached.",
      ),
    ).toBeTruthy();

    const composer = screen.getByRole("textbox", { name: "Task instruction" });
    fireEvent.change(composer, { target: { value: "Review this component" } });
    fireEvent.keyDown(composer, { key: "Enter" });

    await waitFor(() => expect(runtime.calls).toContain("turn/start"));
    const request = runtime.requests.find(
      (candidate) => candidate.method === "turn/start",
    )?.params as MethodParams["turn/start"];
    expect(request.prompt).toContain("Review this component");
    expect(request.prompt).toContain("- src/App.tsx");
    expect(request.prompt).not.toContain("/tmp/outside.txt");
  });

  it("attaches an opaque Skill selection to exactly one Desktop turn", async () => {
    const runtime = new TestRuntime([project], [thread], []);
    render(<App runtime={runtime} />);

    fireEvent.click(
      await screen.findByRole("button", { name: "Add files, Skills or a Goal" }),
    );
    const skillButton = await screen.findByRole("button", {
      name: "Select Skills for this turn",
    });
    await waitFor(() =>
      expect((skillButton as HTMLButtonElement).disabled).toBe(false),
    );
    fireEvent.click(skillButton);
    fireEvent.click(await screen.findByRole("option", { name: /verify/i }));
    fireEvent.click(screen.getByRole("option", { name: /review/i }));

    expect(screen.getByRole("button", { name: "Remove review" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Remove verify" })).toBeTruthy();
    const composer = screen.getByRole("textbox", { name: "Task instruction" });
    fireEvent.change(composer, { target: { value: "Audit this patch" } });
    fireEvent.keyDown(composer, { key: "Enter" });

    await waitFor(() => expect(runtime.calls).toContain("turn/start"));
    const request = runtime.requests.find(
      (candidate) => candidate.method === "turn/start",
    )?.params as MethodParams["turn/start"];
    expect(request.skills).toEqual([VERIFY_SKILL_ID, SKILL_ID]);
    expect(screen.queryByRole("button", { name: "Remove review" })).toBeNull();
    expect(
      (await screen.findByLabelText("Skills used in this turn")).textContent,
    ).toContain("review");
  });

  it("executes slash commands locally instead of sending fake Agent prompts", async () => {
    const runtime = new TestRuntime([project], [thread], []);
    render(<App runtime={runtime} />);
    const composer = await screen.findByRole("textbox", {
      name: "Task instruction",
    });

    fireEvent.change(composer, {
      target: { value: "/rename Command-driven Session" },
    });
    fireEvent.keyDown(composer, { key: "Enter" });
    await waitFor(() =>
      expect(
        screen.getByRole("heading", { name: "Command-driven Session" }),
      ).toBeTruthy(),
    );
    expect(runtime.calls).not.toContain("turn/start");

    fireEvent.change(composer, { target: { value: "/review" } });
    fireEvent.keyDown(composer, { key: "Enter" });
    await waitFor(() =>
      expect(
        screen.getByRole("complementary", { name: "Inspector" }),
      ).toBeTruthy(),
    );
    expect(runtime.calls).not.toContain("turn/start");
  });

  it.each([
    ["turn/start", false],
    ["turn/enqueue", true],
  ] as const)("starts a plugin's command with %s", async (method, running) => {
    const runtime = new TestRuntime(
      [project],
      [running ? { ...thread, status: "running" as const } : thread],
      running ? runningEvents : [],
    );
    const request = runtime.request.bind(runtime);
    runtime.request = (async (name: RpcMethod, params: never) => {
      const result = await request(name, params);
      if (name !== "skills/list") return result;
      const { skills } = result as MethodResults["skills/list"];
      return {
        ...(result as object),
        skills: [
          ...skills,
          { ...skills[0], id: "sk_333333333333333333333333", name: "docs:ask-again" },
          { ...skills[0], id: "sk_222222222222222222222222", name: "docs:ask" },
        ],
      };
    }) as typeof runtime.request;
    render(<App runtime={runtime} />);
    const composer = (await screen.findByRole("textbox", {
      name: "Task instruction",
    })) as HTMLTextAreaElement;
    if (running) await screen.findByRole("button", { name: "Stop turn" });

    fireEvent.change(composer, { target: { value: "/docs:ask" } });
    await screen.findByRole("option", { name: /^\/docs:ask-again/ });
    fireEvent.keyDown(composer, { key: "Enter" });
    expect(composer.value).toBe("/docs:ask ");
    fireEvent.change(composer, { target: { value: "/docs:ask why" } });
    fireEvent.keyDown(composer, { key: "Enter" });
    await waitFor(() => expect(runtime.calls).toContain(method));
    expect(runtime.calls).not.toContain("turn/steer");
    expect(
      runtime.requests.find((candidate) => candidate.method === method)?.params,
    ).toMatchObject({ prompt: "/docs:ask why" });
  });

  it("steers the active Turn instead of creating a competing Turn", async () => {
    const runningThread = { ...thread, status: "running" as const };
    const runtime = new TestRuntime([project], [runningThread], runningEvents);
    render(<App runtime={runtime} />);

    const composer = await screen.findByRole("textbox", {
      name: "Task instruction",
    });
    fireEvent.change(composer, {
      target: { value: "Run the next verification pass" },
    });
    fireEvent.keyDown(composer, { key: "Enter" });

    await waitFor(() => expect(runtime.calls).toContain("turn/steer"));
    expect(
      screen.getByText("Update delivered to the active Turn."),
    ).toBeTruthy();
    expect(runtime.calls).not.toContain("turn/enqueue");
    const request = runtime.requests.find(
      (candidate) => candidate.method === "turn/steer",
    )?.params as MethodParams["turn/steer"];
    expect(request.expectedTurnId).toBe(runningTurn.id);
    expect(request.messageId).toMatch(/^desktop-/);
  });

  it("queues a next Turn only through the explicit Queue action", async () => {
    const runningThread = { ...thread, status: "running" as const };
    const runtime = new TestRuntime([project], [runningThread], runningEvents);
    render(<App runtime={runtime} />);

    const composer = await screen.findByRole("textbox", {
      name: "Task instruction",
    });
    fireEvent.change(composer, {
      target: { value: "Run this after the current work" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Queue next" }));

    await waitFor(() => expect(runtime.calls).toContain("turn/enqueue"));
    expect(screen.getByText("Queued for the next Turn.")).toBeTruthy();
    expect(runtime.calls).not.toContain("turn/steer");
    const request = runtime.requests.find(
      (candidate) => candidate.method === "turn/enqueue",
    )?.params as MethodParams["turn/enqueue"];
    expect(request.prompt).toBe("Run this after the current work");
    expect(request.messageId).toMatch(/^desktop-/);
  });

  it("restores a waiting Paper2Code review without using the agent composer", async () => {
    const view = render(
      <App
        runtime={new TestRuntime([project], [paperThread], workflowEvents)}
      />,
    );

    await waitFor(() => {
      expect(screen.getByText("Review Implementation Plan")).toBeTruthy();
      expect(screen.getByText("65%")).toBeTruthy();
      expect(
        screen.getByRole("button", { name: "Approve & continue" }),
      ).toBeTruthy();
    });
    expect(view.container.querySelector("#turn-prompt")).toBeNull();
  });
});

describe("one window among several", () => {
  beforeEach(() => {
    localStorage.clear();
    history.replaceState(null, "", "/");
    __resetComposerBehaviorForTests();
    __resetEscapeLayersForTests();
    __setLocaleForTests("en");
  });
  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  const other: Thread = { ...thread, id: "thread-2", title: "Other task" };
  const blank: Thread = { ...thread, id: "thread-blank", title: "New task" };
  /** Answers of one's own for some calls; the rest are the test runtime's. */
  const answering = (
    runtime: TestRuntime,
    answer: (method: string, params: unknown) => Promise<unknown> | undefined,
  ) => {
    const original = runtime.request.bind(runtime);
    vi.spyOn(runtime, "request").mockImplementation(
      ((method: RpcMethod, params: never) =>
        answer(method, params) ?? original(method, params)) as typeof runtime.request,
    );
  };
  const opened = async (runtime: TestRuntime) => {
    const { result } = renderHook(() => useWorkspaceController(runtime));
    await waitFor(() => {
      const { settings, selectedThreadId, historyLoaded } = result.current.state;
      expect(settings).not.toBeNull();
      expect(historyLoaded || !selectedThreadId).toBe(true);
    });
    return result;
  };

  it("follows settings changed elsewhere and leaves the error shown alone", async () => {
    const runtime = new TestRuntime([project], [thread], recoveryEvents);
    let refused = true;
    answering(runtime, (method) =>
      method === "settings/update" && refused
        ? Promise.reject(new Error("the configuration changed"))
        : undefined,
    );
    const result = await opened(runtime);
    await act(() => result.current.updateSettings({ security: {} }));
    expect(result.current.state.error?.message).toBe("the configuration changed");

    runtime.settingsState = {
      ...runtime.settingsState,
      configRevision: "rev-elsewhere",
      resolvedDefaultSecurityProfile: fullAccessSecurityProfile,
    };
    await news(runtime, {
      method: "settings.changed",
      params: { configRevision: "rev-elsewhere" },
    });
    expect(
      result.current.state.settings?.resolvedDefaultSecurityProfile.accessPreset,
    ).toBe("full_access");
    expect(result.current.state.error?.message).toBe("the configuration changed");

    refused = false;
    await act(() => result.current.updateSettings({ security: {} }));
    expect(runtime.requests.at(-1)?.params ?? {}).toMatchObject({
      expectedRevision: "rev-elsewhere",
    });
  });

  it("saves one settings change after another, each on top of the last", async () => {
    const runtime = new TestRuntime([project], [thread], recoveryEvents);
    let revision = 1;
    const save = async (params: unknown) => {
      await new Promise((resolve) => setTimeout(resolve, 5));
      if ((params as { expectedRevision?: string }).expectedRevision !== `rev-test-${revision}`)
        throw Object.assign(new Error("the configuration changed"), { code: "CONFLICT" });
      revision += 1;
      return { settings: { ...runtime.settingsState, configRevision: `rev-test-${revision}` } };
    };
    answering(runtime, (method, params) =>
      method === "settings/update" ? save(params) : undefined,
    );
    const result = await opened(runtime);
    const saved = await act(() =>
      Promise.all([
        result.current.updateSettings({ goal: { completionVerifier: "rule" } }),
        result.current.updateSettings({ agents: { defaults: { defaultPreset: "a" } } }),
        result.current.updateSettings({ goal: { completionVerifier: "off" } }),
      ]),
    );
    expect(saved).toEqual([true, true, true]);
    expect(result.current.state.settings?.configRevision).toBe("rev-test-4");
    expect(result.current.state.error).toBeNull();
  });

  it("starts its own new Session instead of a blank one it did not make", async () => {
    // The Session last opened in any window: another one may be writing in it.
    localStorage.setItem("deepcode.desktop.selectedThread", blank.id);
    const runtime = new TestRuntime([project], [thread, blank]);
    const result = await opened(runtime);
    expect(result.current.selectedThread?.id).toBe(blank.id);

    const mine = await act(() => result.current.createThread());
    expect(mine?.id).not.toBe(blank.id);
    await act(() => result.current.selectThread(thread.id));
    expect((await act(() => result.current.createThread()))?.id).toBe(mine?.id);
  });

  it("lets the last click on a Session win", async () => {
    const third: Thread = { ...thread, id: "thread-3", title: "Third task" };
    const runtime = new TestRuntime([project], [thread, other, third]);
    const waiting = new Map<string, () => void>();
    answering(runtime, (method, params) => {
      const id = (params as { sessionId?: string }).sessionId;
      const target = [other, third].find((candidate) => candidate.id === id);
      return method === "thread/resume" && target
        ? new Promise((resolve) =>
            waiting.set(target.id, () => resolve({ thread: target })),
          )
        : undefined;
    });
    const result = await opened(runtime);
    const answer = (id: string) => act(async () => waiting.get(id)?.());

    act(() => void result.current.selectThread(other.id));
    expect(result.current.state.busy).toBe(false);
    act(() => void result.current.selectThread(third.id));
    await answer(third.id);
    await answer(other.id);
    expect(result.current.selectedThread?.id).toBe(third.id);

    // Clicking the open one calls off a move that has not arrived.
    act(() => void result.current.selectThread(other.id));
    await act(() => result.current.selectThread(third.id));
    await answer(other.id);
    expect(result.current.selectedThread?.id).toBe(third.id);
  });

  /** Holds back some calls until they are let go. */
  const holding = (runtime: TestRuntime, held: string[]) => {
    const original = runtime.request.bind(runtime);
    const waiting: Array<() => void> = [];
    vi.spyOn(runtime, "request").mockImplementation(async (method, params) => {
      if (held.includes(method)) await new Promise<void>((go) => waiting.push(go));
      return original(method, params);
    });
    return () => act(async () => waiting.splice(0).forEach((go) => go()));
  };

  it("keeps a message with its Session when another one is open by the time it is answered", async () => {
    const runtime = new TestRuntime([project], [thread, other]);
    const answer = holding(runtime, ["turn/start"]);
    const result = await opened(runtime);
    act(() => void result.current.sendTurn("secret of the first"));
    await act(() => result.current.selectThread(other.id));
    await answer();
    expect(result.current.selectedThread?.id).toBe(other.id);
    expect(result.current.state.turns).toEqual([]);
  });

  it("reads the settings of the project it shows, whichever click got it there", async () => {
    const quiet: Project = { ...project, id: "project-2", displayName: "Quiet" };
    const there: Thread = { ...other, projectId: quiet.id };
    const runtime = new TestRuntime([project, quiet], [thread, there], [
      { ...recoveryEvents[0], threadId: there.id, payload: { turn: { ...turn, threadId: there.id } } } as unknown as Event,
    ]);
    const answer = holding(runtime, ["thread/resume"]);
    const lastRead = () =>
      runtime.requests.filter(({ method }) => method === "settings/read").at(-1)?.params;
    const { result } = renderHook(() => useWorkspaceController(runtime));
    await waitFor(() => expect(result.current.selectedThread?.id).toBe(thread.id));
    await answer();
    expect(lastRead()).toEqual({ projectId: project.id });

    // Its Session is on the page and still loading when it is clicked again.
    act(() => void result.current.selectProject(quiet.id));
    await waitFor(() => expect(result.current.selectedThread?.id).toBe(there.id));
    act(() => void result.current.selectThread(there.id));
    await answer();
    expect(result.current.state.turns).toHaveLength(1);
    expect(lastRead()).toEqual({ projectId: quiet.id });
  });

  it("lets a later click win over a project, a new Session and a removal that are slow", async () => {
    const quiet: Project = { ...project, id: "project-2", displayName: "Quiet" };
    const third: Thread = { ...thread, id: "thread-3", title: "Third task" };
    const runtime = new TestRuntime(
      [project, quiet],
      [thread, other, third, { ...other, id: "thread-quiet", projectId: quiet.id }],
    );
    const answer = holding(runtime, ["project/read", "thread/start", "thread/archive"]);
    const result = await opened(runtime);
    act(() => void result.current.selectProject(quiet.id));
    await act(() => result.current.selectThread(other.id));
    await answer();
    expect(result.current.selectedThread?.id).toBe(other.id);
    expect(result.current.selectedProject?.id).toBe(project.id);

    act(() => void result.current.createThread("code", "Made meanwhile"));
    await act(() => result.current.selectThread(third.id));
    await answer();
    expect(result.current.selectedThread?.id).toBe(third.id);
    expect(result.current.state.threads.map(({ title }) => title)).toContain("Made meanwhile");

    act(() => void result.current.archiveThread(third.id));
    await act(() => result.current.selectThread(thread.id));
    await answer();
    expect(result.current.selectedThread?.id).toBe(thread.id);
  });

  it("stays on an empty project after a reload", async () => {
    const empty: Project = { ...project, id: "project-2", displayName: "Quiet" };
    const runtime = new TestRuntime([project, empty], [thread]);
    const result = await opened(runtime);
    await act(() => result.current.selectProject(empty.id));
    // Meanwhile another window opens a Session elsewhere.
    localStorage.setItem("deepcode.desktop.selectedThread", thread.id);
    localStorage.setItem("deepcode.desktop.selectedProject", project.id);
    cleanup();

    expect((await opened(runtime)).current.selectedProject?.id).toBe(empty.id);
  });

  it("reads the projects again when they change or a Session names a new one", async () => {
    const projects = [{ ...project, trustState: "untrusted" as const }];
    const runtime = new TestRuntime(projects, [thread]);
    const result = await opened(runtime);
    projects[0] = { ...projects[0], trustState: "trusted" } as never;
    await news(runtime, { method: "projects.changed", params: {} });
    expect(result.current.selectedProject?.trustState).toBe("trusted");

    const found: Project = { ...project, id: "project-2", displayName: "Found" };
    projects.unshift(found as never);
    await news(runtime, {
      method: "thread.updated",
      params: {
        eventId: "event-other",
        sequence: 1,
        type: "thread.updated",
        threadId: other.id,
        turnId: null,
        itemId: null,
        timestamp: other.updatedAt,
        payload: {
          thread: { ...other, projectId: found.id } as unknown as JsonValue,
        },
      },
    });
    expect(result.current.state.projects.map(({ id }) => id)).toEqual([
      found.id,
      project.id,
    ]);
    expect(result.current.selectedThread?.id).toBe(thread.id);
  });

  it("says that the open Session was deleted, and forgets what was typed in it", async () => {
    const untrusted: Project = { ...project, trustState: "untrusted" };
    const runtime = new TestRuntime([untrusted], [thread, other], recoveryEvents);
    localStorage.setItem("deepcode.desktop.selectedThread", thread.id);
    render(<App runtime={runtime} />);
    fireEvent.change(await screen.findByRole("textbox", { name: "Task instruction" }), {
      target: { value: "half a thought" },
    });
    const kept = (kind: string) =>
      localStorage.getItem(`deepcode.desktop.${kind}.${thread.id}`);
    localStorage.setItem(`deepcode.desktop.promptHistory.${thread.id}`, '["sent"]');
    expect(kept("draft")).toBe("half a thought");

    await news(runtime, {
      method: "thread.deleted",
      params: { threadId: thread.id },
    });
    expect(
      screen.getByRole("heading", { name: "This Session was deleted" }),
    ).toBeTruthy();
    expect(
      screen.queryByRole("button", { name: "Open Session Recovered task" }),
    ).toBeNull();
    expect(kept("draft")).toBeNull();
    expect(kept("promptHistory")).toBeNull();
  });

  it("offers to restore the open Session when it was archived elsewhere", async () => {
    const runtime = new TestRuntime([project], [thread, other]);
    localStorage.setItem("deepcode.desktop.selectedThread", thread.id);
    render(<App runtime={runtime} />);
    const box = await screen.findByRole("textbox", { name: "Task instruction" });
    fireEvent.change(box, { target: { value: "half a thought" } });
    await waitFor(() => expect(runtime.calls).toContain("thread/goal/get"));

    await news(runtime, {
      method: "thread.updated",
      params: {
        eventId: "event-archived",
        sequence: 1,
        type: "thread.archived",
        threadId: thread.id,
        turnId: null,
        itemId: null,
        timestamp: thread.updatedAt,
        payload: { thread: { ...thread, status: "archived" } as unknown as JsonValue },
      },
    });
    expect(
      screen.getByRole("heading", { name: "This Session is archived" }),
    ).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Restore" }));
    expect(
      (await screen.findByRole<HTMLTextAreaElement>("textbox", { name: "Task instruction" })).value,
    ).toBe("half a thought");
  });

  it("opens an archived Session that something still points to", async () => {
    const old: Thread = { ...thread, id: "thread-old", status: "archived" };
    const runtime = new TestRuntime([project], [thread, old]);
    const result = await opened(runtime);
    await act(() => result.current.selectThread(old.id));
    expect(result.current.state.selectedThreadId).toBe(old.id);
    await act(() => result.current.reopenThread());
    expect(result.current.selectedThread?.id).toBe(old.id);
  });

  it("stays with a Session that was archived while the connection was away", async () => {
    const runtime = new TestRuntime([project], [thread, other]);
    localStorage.setItem("deepcode.desktop.selectedThread", other.id);
    const shown: Array<string | undefined> = [];
    const { result } = renderHook(() => {
      const controller = useWorkspaceController(runtime);
      // An edit in the review panel lives as long as one of these names it.
      shown.push((controller.selectedThread ?? controller.state.archivedThread)?.id);
      return controller;
    });
    await waitFor(() => expect(result.current.state.historyLoaded).toBe(true));
    const status = (phase: SidecarStatus["phase"]) =>
      act(async () =>
        runtime.statuses.forEach((receive) => receive({ ...readyStatus, phase })),
      );
    shown.length = 0;
    await status("starting");
    runtime.threadState[1] = { ...other, status: "archived" };
    await status("ready");
    await status("starting");
    await status("ready");
    await waitFor(() => expect(result.current.state.historyLoaded).toBe(true));
    expect(result.current.state.selectedThreadId).toBe(other.id);
    expect(new Set(shown)).toEqual(new Set([other.id]));
    cleanup();

    // Its address opens it after a reload too.
    const again = (await opened(runtime)).current;
    expect(again.state.archivedThread?.id).toBe(other.id);
  });

  it("opens another Session when its address leads to none it can show", async () => {
    const removed: Thread = {
      ...thread,
      id: "thread-removed",
      projectId: "project-removed",
      status: "archived",
    };
    const runtime = new TestRuntime([project], [thread, removed]);
    answering(runtime, (method, params) =>
      method === "thread/resume" &&
      (params as { sessionId: string }).sessionId === "odd/"
        ? Promise.reject({ code: "INTERNAL_ERROR", message: "internal error" })
        : undefined,
    );
    for (const address of [removed.id, "odd/"]) {
      history.replaceState(null, "", `/#session=${address}`);
      const { state } = (await opened(runtime)).current;
      expect(state).toMatchObject({
        selectedProjectId: project.id,
        selectedThreadId: thread.id,
        error: null,
      });
      cleanup();
    }
  });

  it("says that the Session its address names was deleted, and opens no other", async () => {
    const runtime = new TestRuntime([project], [thread]);
    answering(runtime, (method) =>
      method === "thread/resume"
        ? Promise.reject({ code: "THREAD_NOT_FOUND", message: "session not found" })
        : undefined,
    );
    // The same after a reload.
    for (const address of ["/#session=gone", location.hash]) {
      history.replaceState(null, "", address);
      const { state } = (await opened(runtime)).current;
      expect(state).toMatchObject({
        selectedThreadId: null,
        deletedElsewhere: true,
        loaded: true,
        error: null,
      });
      expect(location.hash).toBe("#session=gone");
      cleanup();
    }
  });

  it("says after the connection was away that the open Session was deleted", async () => {
    const runtime = new TestRuntime([project], [thread, other]);
    localStorage.setItem("deepcode.desktop.selectedThread", other.id);
    answering(runtime, (method, params) =>
      method === "thread/resume" &&
      !runtime.threadState.some(({ id }) => id === (params as { sessionId: string }).sessionId)
        ? Promise.reject({ code: "THREAD_NOT_FOUND", message: "session not found" })
        : undefined,
    );
    const result = await opened(runtime);
    runtime.threadState.pop();
    for (const phase of ["starting", "ready"] as const)
      await act(async () =>
        runtime.statuses.forEach((receive) => receive({ ...readyStatus, phase })),
      );
    expect(result.current.state).toMatchObject({
      selectedThreadId: null,
      deletedElsewhere: true,
      loaded: true,
      error: null,
    });
  });

  it("goes back to before a message, and undoes it", async () => {
    const said = (id: string, ordinal: number, prompt: string, skillIds: string[] = []) =>
      ({ ...turn, id, ordinal, prompt, skillIds }) as Turn;
    const second = `Rename it\n\nAttached workspace context:\n- notes.md`;
    const turns = [said("t1", 1, "Say hello"), said("t2", 2, second), said("t3", 3, "Go on")];
    const runtime = new TestRuntime(
      [project],
      [thread],
      turns.map((value, index) => ({
        ...recoveryEvents[0],
        eventId: `event-${value.id}`,
        sequence: index + 1,
        turnId: value.id,
        payload: { turn: value as unknown as JsonValue },
      })),
    );
    const rewinds: Record<string, object> = {
      t2: { rewindId: "r1", turnIds: ["t2", "t3"], files: ["a.py"], keptFiles: [] },
      t1: { rewindId: "r2", turnIds: ["t1"], files: [], keptFiles: [] },
    };
    const asked: unknown[] = [];
    let refused = false;
    answering(runtime, (method, params) => {
      if (method.startsWith("thread/rewind")) asked.push([method, params]);
      if (method === "thread/rewind/preview")
        return Promise.resolve({
          turnCount: 2,
          files: [
            { path: "a.py", effect: "revert", note: null, revision: "a" },
            { path: "b.py", effect: "revert", note: null, revision: "b" },
            {
              path: "mine.py",
              effect: "revert",
              note: "changed_since",
              revision: `m${asked.length}`,
            },
          ],
          unrecordedFiles: [],
          incomplete: false,
          lastTurnId: "t3",
        });
      if (method === "thread/rewind") {
        if (refused) return Promise.resolve(rewinds[(params as { turnId: string }).turnId]);
        refused = true;
        return Promise.reject(new Error("Another Session is working in this folder."));
      }
      if (method === "thread/rewind/undo")
        return Promise.resolve({ rewindId: "", turnIds: [], files: [], keptFiles: [] });
      return undefined;
    });
    // The draft has this file too.
    __resetPromptDraftsForTests();
    const attached = `deepcode.desktop.attachments.${thread.id}`;
    sessionStorage.setItem(attached, '["notes.md"]');
    render(<App runtime={runtime} />);
    const box = (await screen.findByLabelText("Task instruction")) as HTMLTextAreaElement;
    await screen.findByText("Go on");
    const back = () =>
      screen.getAllByRole("button", { name: "Go back to before this message" });
    const tick = async (name: RegExp) =>
      (await screen.findByRole("checkbox", { name })) as HTMLInputElement;
    fireEvent.change(box, { target: { value: "A thought" } });
    fireEvent.click(back()[1]);
    // What someone changed after DeepCode is not chosen by itself.
    expect((await tick(/mine\.py/)).checked).toBe(false);
    fireEvent.click(await tick(/mine\.py/));
    fireEvent.click(await tick(/b\.py/));
    fireEvent.click(screen.getByRole("button", { name: "Go back" }));
    // Refused and looked at again, the choice is still the same, but for the
    // one that changed once more.
    await screen.findByText("Another Session is working in this folder.");
    await waitFor(() => expect(asked).toHaveLength(3));
    await waitFor(async () => expect((await tick(/mine\.py/)).checked).toBe(false));
    expect((await tick(/b\.py/)).checked).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "Go back" }));

    await screen.findByText(/2 Turns put away, 1 file changed back/);
    expect(asked[3]).toEqual([
      "thread/rewind",
      { threadId: thread.id, turnId: "t2", lastTurnId: "t3", files: { "a.py": "a" } },
    ]);
    expect(screen.queryByText("Go on")).toBeNull();
    expect(box.value).toBe("Rename it\nA thought");
    await waitFor(() => expect(document.activeElement).toBe(box));
    expect(screen.getByText("notes.md")).toBeTruthy();

    // One step further back, only that message is in the box.
    fireEvent.click(back()[0]);
    await tick(/b\.py/);
    fireEvent.click(screen.getByRole("button", { name: "Go back" }));
    await screen.findByText(/1 Turn put away/);
    expect(box.value).toBe("Say hello\nA thought");
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    await screen.findByText(/2 Turns put away/);
    expect(box.value).toBe("Rename it\nA thought");
    // Never in the conversation and in the box at once, not even for a moment.
    const boxWhenBack: string[] = [];
    const watch = new MutationObserver(() => {
      if (screen.queryByText("Go on")) boxWhenBack.push(box.value);
    });
    watch.observe(document.body, { childList: true, subtree: true });
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    await screen.findByText("Go on");
    watch.disconnect();
    expect(boxWhenBack[0]).toBe("A thought");
    expect(sessionStorage.getItem(attached)).toBe('["notes.md"]');
    await screen.findByText(/stay as they are: a\.py/);
    expect(box.value).toBe("A thought");
    await waitFor(() => expect(document.activeElement).toBe(box));

    // `/rewind` asks about the latest message, once.
    fireEvent.change(box, { target: { value: "/rewind" } });
    fireEvent.keyDown(box, { key: "Enter" });
    await tick(/mine\.py/);
    expect(asked.at(-1)).toEqual([
      "thread/rewind/preview",
      { threadId: thread.id, turnId: "t3" },
    ]);
  });

  it("takes the message out of the box when another window undoes the step", async () => {
    __resetPromptDraftsForTests();
    const said = (id: string, ordinal: number) => ({
      type: "turn.completed" as const,
      turnId: id,
      payload: { turn: { ...turn, id, ordinal, prompt: `Message ${id}` } },
    });
    const step = (type: "thread.rewound" | "thread.rewind_undone", id: string) => ({
      type,
      turnId: null,
      payload: { rewindId: `back-${id}`, turnIds: [id], files: [], keptFiles: [] },
    });
    const event = (value: object, index: number) =>
      ({ ...recoveryEvents[0], eventId: `event-${index}`, sequence: index + 1, ...value }) as Event;
    const history = [
      said("A", 1),
      said("B", 2),
      step("thread.rewound", "B"),
      said("C", 3),
      step("thread.rewound", "C"),
    ].map(event);
    sessionStorage.setItem(`deepcode.desktop.draft.${thread.id}`, "Message C");
    const runtime = new TestRuntime([project], [thread], history);
    render(<App runtime={runtime} />);
    const box = await screen.findByLabelText<HTMLTextAreaElement>("Task instruction");
    await screen.findByText(/1 Turn put away/);
    expect(box.value).toBe("Message C");

    await news(runtime, {
      method: "thread.updated",
      params: event(step("thread.rewind_undone", "C"), history.length),
    });
    expect(screen.getByText("Message C")).toBeTruthy();
    // Nor does B come back into it: C was sent in its place.
    expect(box.value).toBe("");
  });

  it("goes back in a Session that was left meanwhile", async () => {
    __resetPromptDraftsForTests();
    const runtime = new TestRuntime([project], [thread, other], recoveryEvents);
    let answer: (rewind: object) => void = () => undefined;
    answering(runtime, (method, params) => {
      const { threadId } = params as { threadId: string };
      if (method === "thread/rewind/preview")
        return Promise.resolve({
          turnCount: 1,
          files: [],
          unrecordedFiles: [],
          incomplete: false,
          lastTurnId: turn.id,
        });
      if (method === "thread/rewind")
        return new Promise((resolve) => {
          answer = resolve;
        });
      if (method === "event/replay" && threadId === other.id)
        return Promise.resolve({
          events: recoveryEvents.slice(0, 1).map((event) => ({
            ...event,
            threadId,
            turnId: "turn-other",
            payload: { turn: { ...turn, id: "turn-other", threadId, prompt: "Beside" } },
          })),
          nextSequence: 1,
          hasMore: false,
        });
      return undefined;
    });
    render(<App runtime={runtime} />);
    const ask = async () =>
      fireEvent.click(
        (await screen.findAllByRole("button", { name: "Go back to before this message" }))[0],
      );
    const visit = (id: string) => {
      history.replaceState(null, "", `/#session=${id}`);
      fireEvent(window, new HashChangeEvent("hashchange"));
    };
    await ask();
    const go = await screen.findByRole("button", { name: "Go back" });
    await waitFor(() => expect((go as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(go);
    visit(other.id);
    await screen.findAllByText("Beside");
    await ask();
    await screen.findByRole("alertdialog");
    await act(async () =>
      answer({ rewindId: "r1", turnIds: [turn.id], files: [], keptFiles: [] }),
    );
    // The other Session's own question stays, and the message is not lost.
    expect(screen.getByRole("alertdialog").textContent).toContain("Beside");
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    visit(thread.id);
    expect(await screen.findByDisplayValue(turn.prompt)).toBeTruthy();
  });

  it("says when there is no message to go back to", async () => {
    render(<App runtime={new TestRuntime([project], [thread])} />);
    const box = await screen.findByLabelText("Task instruction");
    fireEvent.change(box, { target: { value: "/rewind" } });
    fireEvent.keyDown(box, { key: "Enter" });
    expect(await screen.findByText("There is no message to go back to yet.")).toBeTruthy();
  });

  it("names no Session of a project that was removed elsewhere", async () => {
    const quiet: Project = { ...project, id: "project-2", displayName: "Quiet" };
    const runtime = new TestRuntime([project, quiet], [
      thread,
      { ...other, projectId: quiet.id, status: "waiting" },
    ]);
    localStorage.setItem("deepcode.desktop.selectedThread", thread.id);
    render(<App runtime={runtime} />);
    expect((await screen.findAllByText("Other task")).length).toBeGreaterThan(0);
    expect(document.title).toContain("(1)");
    Object.assign(runtime, { projects: [project] });
    await news(runtime, { method: "projects.changed", params: {} });
    expect(screen.queryAllByText("Other task")).toEqual([]);
    expect(document.title).not.toContain("(1)");
  });

  it("says when a Session does not exist and stays where it is", async () => {
    const runtime = new TestRuntime([project], [thread, other]);
    const gone = { code: "THREAD_NOT_FOUND", message: "session not found" };
    answering(runtime, (method, params) =>
      method === "thread/resume" &&
      (params as { sessionId: string }).sessionId === other.id
        ? Promise.reject(gone)
        : undefined,
    );
    render(<App runtime={runtime} />);
    await screen.findByRole("button", { name: "Open Session Other task" });
    // Its link, put into this window.
    history.replaceState(null, "", `/#session=${other.id}`);
    fireEvent(window, new HashChangeEvent("hashchange"));
    expect((await screen.findByRole("alert")).textContent).toContain(
      "This Session no longer exists",
    );
    expect(screen.queryByRole("button", { name: "Open Session Other task" })).toBeNull();
    expect(screen.getByRole("heading", { name: "Recovered task" })).toBeTruthy();
    expect(location.hash).toBe(`#session=${thread.id}`);
  });

  it("keeps a fork that gets no folder of its own and says so", async () => {
    const fork: Thread = { ...thread, id: "thread-fork", title: "Fork of Recovered task" };
    const runtime = new TestRuntime([project], [thread]);
    answering(runtime, (method) =>
      method === "thread/fork"
        ? Promise.resolve({ thread: fork })
        : method === "git/worktree/create"
          ? Promise.reject({ code: "GIT_UNAVAILABLE", message: "fatal: not a git repository" })
          : undefined,
    );
    const result = await opened(runtime);
    await act(() => result.current.forkThread());
    expect(result.current.selectedThread?.id).toBe(fork.id);
    expect(result.current.state.error?.code).toBe("FORK_SHARES_FOLDER");
  });

  it("closes the pane beside when its Session is deleted here", async () => {
    history.replaceState(null, "", `/#session=${thread.id}&beside=${other.id}`);
    render(<App runtime={new TestRuntime([project], [thread, other])} />);
    fireEvent.click(
      await screen.findByRole("button", { name: "Session actions for Other task" }),
    );
    fireEvent.click(screen.getByRole("menuitem", { name: "Delete permanently" }));
    fireEvent.click(screen.getByRole("button", { name: "Delete permanently" }));
    await waitFor(() => expect(location.hash).toBe(`#session=${thread.id}`));
  });

  it("puts the cursor in the message box of a new Session", async () => {
    render(<App runtime={new TestRuntime([project], [thread])} />);
    await screen.findByRole("heading", { name: "Recovered task" });
    fireEvent.click(screen.getByRole("button", { name: /^New Session/ }));
    await screen.findByRole("heading", { name: "New Session" });
    const box = screen.getByLabelText("Task instruction");
    await waitFor(() => expect(document.activeElement).toBe(box));
  });

  it("leaves the cursor in the field the user went on to while a new Session was made", async () => {
    const runtime = new TestRuntime([project], [thread]);
    const answer = holding(runtime, ["thread/start"]);
    render(<App runtime={runtime} />);
    await screen.findByRole("heading", { name: "Recovered task" });
    fireEvent.click(screen.getByRole("button", { name: /^New Session/ }));
    const search = screen.getByPlaceholderText("Search Sessions");
    await waitFor(() => expect(runtime.calls.length).toBeGreaterThan(0));
    act(() => search.focus());
    await answer();
    await screen.findByRole("heading", { name: "New Session" });
    await screen.findByLabelText("Task instruction");
    expect(document.activeElement).toBe(search);
  });

  it.each(["/fork", "the menu"])("goes on in the message box of a fork made with %s", async (way) => {
    const fork: Thread = { ...thread, id: "thread-fork", title: "Fork of Recovered task" };
    const runtime = new TestRuntime([project], [thread]);
    answering(runtime, (method) =>
      method === "thread/fork" || method === "git/worktree/create"
        ? Promise.resolve({ thread: fork })
        : undefined,
    );
    render(<App runtime={runtime} />);
    await screen.findByRole("heading", { name: "Recovered task" });
    if (way === "/fork") {
      const box = await screen.findByLabelText("Task instruction");
      box.focus();
      fireEvent.change(box, { target: { value: way } });
      fireEvent.keyDown(box, { key: "Escape" });
      fireEvent.keyDown(box, { key: "Enter" });
    } else {
      fireEvent.click(screen.getByRole("button", { name: "Session options" }));
      fireEvent.click(screen.getByRole("button", { name: "Fork" }));
    }
    await screen.findByRole("heading", { name: fork.title });
    const box = screen.getByLabelText("Task instruction");
    await waitFor(() => expect(document.activeElement).toBe(box));
  });

  it("keeps the keyboard in the list when a Session is deleted, open or not", async () => {
    render(<App runtime={new TestRuntime([project], [thread, other])} />);
    const actions = (name: string) => screen.findByRole("button", { name });
    for (const [title, next] of [
      ["Recovered task", "Session actions for Other task"],
      ["Other task", "Project actions for DeepCode"],
    ]) {
      const more = await actions(`Session actions for ${title}`);
      act(() => more.focus());
      fireEvent.click(more);
      fireEvent.click(screen.getByRole("menuitem", { name: "Delete permanently" }));
      fireEvent.click(screen.getByRole("button", { name: "Delete permanently" }));
      await waitFor(() =>
        expect(document.activeElement?.getAttribute("aria-label")).toBe(next),
      );
    }
  });

  it("presses and sends nothing with an Enter still held when the focus moves on", async () => {
    const runtime = new TestRuntime([project], [thread, other]);
    render(<App runtime={runtime} />);
    const box = await screen.findByLabelText("Task instruction");
    fireEvent.change(box, { target: { value: "not ready yet" } });
    const more = screen.getByRole("button", { name: "Session actions for Other task" });
    fireEvent.keyDown(screen.getByRole("button", { name: /^New Session/ }), { key: "Enter" });
    act(() => more.focus());
    // False: the browser presses no button with it.
    expect(fireEvent.keyDown(more, { key: "Enter", repeat: true })).toBe(false);
    act(() => box.focus());
    fireEvent.keyDown(box, { key: "Enter", repeat: true });
    expect(runtime.calls).not.toContain("turn/start");
    fireEvent.keyDown(box, { key: "Enter" });
    await waitFor(() => expect(runtime.calls).toContain("turn/start"));
  });

  it("says that a lost message may have arrived only in its own Session, and of no other action", async () => {
    const runtime = new TestRuntime([project], [thread, other]);
    let lost = true;
    answering(runtime, (method) =>
      lost && ["thread/rename", "turn/start"].includes(method)
        ? Promise.reject({ code: "RESULT_UNKNOWN", message: "", retryable: false })
        : undefined,
    );
    const result = await opened(runtime);
    const said = () => shownError(result.current.state)?.code;
    await act(() => result.current.renameThread(thread.id, "One"));
    expect(said()).toBe("RESULT_UNKNOWN");
    lost = false;
    await act(() => result.current.renameThread(thread.id, "Two"));
    expect(said()).toBeUndefined();

    lost = true;
    await act(async () => void (await result.current.sendTurn("first")));
    lost = false;
    await act(() => result.current.selectThread(other.id));
    await act(async () => void (await result.current.sendTurn("something else")));
    expect(said()).toBeUndefined();
    await act(() => result.current.selectThread(thread.id));
    expect(said()).toBe("RESULT_UNKNOWN");
    await act(async () => void (await result.current.sendTurn("first")));
    expect(said()).toBeUndefined();
  });

  it("tells before deleting a fork that its folder goes too, and asks for that", async () => {
    const fork: Thread = { ...thread, worktreePath: "/workspace/.copies/fork" };
    const runtime = new TestRuntime([project], [fork]);
    render(<App runtime={runtime} />);
    fireEvent.click(
      await screen.findByRole("button", { name: "Session actions for Recovered task" }),
    );
    fireEvent.click(screen.getByRole("menuitem", { name: "Delete permanently" }));
    const dialog = screen.getByRole("alertdialog");
    expect(dialog.textContent).toContain("own copy of the folder");
    fireEvent.click(within(dialog).getByRole("button", { name: "Delete permanently" }));
    await waitFor(() => expect(runtime.calls).toContain("thread/delete"));
    expect(
      runtime.requests.find((request) => request.method === "thread/delete")?.params,
    ).toEqual({ threadId: fork.id, removeWorktree: true });
  });
});

describe("the message box", () => {
  beforeEach(() => {
    localStorage.clear();
    history.replaceState(null, "", "/");
    __resetPromptDraftsForTests();
    __resetComposerBehaviorForTests();
    __resetEscapeLayersForTests();
    __setLocaleForTests("en");
  });
  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  const other: Thread = { ...thread, id: "thread-other", title: "Other task" };
  const copy = `${project.canonicalPath}/.deepcode/uploads/deepcode-upload-58de398276c05e1f58de3982-a.md`;
  const box = () =>
    screen.findByRole<HTMLTextAreaElement>("textbox", { name: "Task instruction" });
  const write = (target: HTMLElement, value: string) =>
    fireEvent.change(target, { target: { value } });
  const sent = (runtime: TestRuntime, method: string) =>
    runtime.requests
      .filter((request) => request.method === method)
      .map((request) => request.params as MethodParams["turn/start"]);
  const files = (...list: File[]) => ({
    files: list,
    types: ["Files"],
    getData: () => "",
    items: list.map((file) => ({
      getAsFile: () => file,
      webkitGetAsEntry: () => ({ isDirectory: false }),
    })),
  });

  it("is free for the next message at once and gets back what was not sent", async () => {
    const runtime = new TestRuntime([project], [thread], [], [
      `${project.canonicalPath}/a.md`,
    ]);
    let refuse: (error: Error) => void = () => {};
    const request = runtime.request.bind(runtime);
    vi.spyOn(runtime, "request").mockImplementation((method, params) =>
      method === "turn/start"
        ? new Promise((_resolve, reject) => {
            runtime.calls.push(method);
            refuse = reject;
          })
        : request(method, params),
    );
    render(<App runtime={runtime} />);
    const composer = await box();
    fireEvent.click(screen.getByRole("button", { name: "Add files, Skills or a Goal" }));
    fireEvent.click(screen.getByRole("button", { name: "Add files" }));
    await screen.findByText("a.md");

    write(composer, "first");
    fireEvent.keyDown(composer, { key: "Enter" });
    fireEvent.keyDown(composer, { key: "Enter" });
    expect(composer.value).toBe("");
    expect(screen.queryByText("a.md")).toBeNull();
    write(composer, "next idea");
    await waitFor(() => expect(runtime.calls).toContain("turn/start"));
    await act(async () => refuse(new Error("refused")));

    expect(composer.value).toBe("first\nnext idea");
    expect(screen.getByText("a.md")).toBeTruthy();
    expect(runtime.calls.filter((method) => method === "turn/start")).toHaveLength(1);
    expect(runtime.calls).not.toContain("turn/steer");
  });

  it("stays as it is under the notice while the browser has no access", async () => {
    const runtime = new TestRuntime([project], [thread], []);
    Object.assign(runtime, { host: { kind: "browser", nativeOpen: false, updates: false } });
    render(<App runtime={runtime} />);
    const composer = await box();
    const page = composer.closest("main")!;
    write(composer, "half a sentence");
    const status = (next: SidecarStatus) =>
      act(() => runtime.statuses.forEach((receive) => receive(next)));

    status({ ...readyStatus, phase: "stopped", errorCode: "AUTH_REQUIRED" });
    const notice = screen.getByRole("alertdialog");
    expect(notice.textContent).toContain("Browser access required");
    expect(page.hasAttribute("inert")).toBe(true);
    expect(page.contains(notice)).toBe(false);

    status(readyStatus);
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(page.hasAttribute("inert")).toBe(false);
    expect(await box()).toBe(composer);
    expect(composer.value).toBe("half a sentence");
  });

  it("clears the context on /clear, and gives the command back when refused", async () => {
    const runtime = new TestRuntime([project], [thread], recoveryEvents);
    const request = runtime.request.bind(runtime);
    vi.spyOn(runtime, "request").mockImplementation(((method: RpcMethod, params: never) => {
      if (!method.startsWith("thread/context/")) return request(method, params);
      runtime.requests.push({ method, params });
      return method === "thread/context/clear"
        ? Promise.resolve({})
        : Promise.reject(new Error("Nothing to sum up yet."));
    }) as typeof runtime.request);
    render(<App runtime={runtime} />);
    const composer = await box();
    write(composer, "/clear");
    fireEvent.keyDown(composer, { key: "Enter" });
    await waitFor(() =>
      expect(sent(runtime, "thread/context/clear")).toEqual([{ threadId: thread.id }]),
    );
    expect(composer.value).toBe("");

    write(composer, "/compact");
    fireEvent.keyDown(composer, { key: "Enter" });
    expect(await screen.findByText("Nothing to sum up yet.")).toBeTruthy();
    await waitFor(() => expect(composer.value).toBe("/compact"));
    expect(runtime.calls).not.toContain("turn/start");
  });

  it("keeps commands that need a quiet Session waiting while a Turn runs", async () => {
    const running = { ...thread, status: "running" as const };
    const runtime = new TestRuntime([project], [running], runningEvents);
    render(<App runtime={runtime} />);
    const composer = await box();
    await screen.findByRole("button", { name: /Stop/ });
    for (const command of ["/fork", "/clear", "/compact"]) {
      write(composer, command);
      fireEvent.keyDown(composer, { key: "Enter" });
      expect(
        await screen.findByText(`${command} is possible once the Turn is done.`),
      ).toBeTruthy();
      expect(composer.value).toBe(command);
    }
    expect(runtime.calls).not.toContain("thread/fork");
  });

  it("shows quietly how full the model's context is", async () => {
    const executionProfile = { contextWindow: 200_000 } as Turn["executionProfile"];
    const runtime = new TestRuntime([project], [thread], [
      {
        ...recoveryEvents[0],
        payload: { turn: { ...turn, executionProfile } as unknown as JsonValue },
      },
      {
        ...recoveryEvents[0],
        eventId: "event-usage",
        sequence: 2,
        type: "turn.usage.recorded",
        payload: {
          responseOrdinal: 1,
          usage: { prompt_tokens: 35_000, completion_tokens: 1_000 },
        },
      },
    ]);
    render(<App runtime={runtime} />);
    const meter = await screen.findByRole("meter", { name: "Context in use" });
    expect(meter.textContent).toBe("18%");
    expect(meter.title).toContain("36K of the 200K");
  });

  it("stays open for typing while the connection is away", async () => {
    const runtime = new TestRuntime([project], [thread], []);
    render(<App runtime={runtime} />);
    const composer = await box();
    composer.focus();
    act(() =>
      runtime.statuses.forEach((receive) =>
        receive({ ...readyStatus, phase: "starting" }),
      ),
    );
    write(composer, "typed meanwhile");
    fireEvent.keyDown(composer, { key: "Enter" });
    expect(composer.disabled).toBe(false);
    expect(document.activeElement).toBe(composer);
    expect(composer.value).toBe("typed meanwhile");
    expect(runtime.calls).not.toContain("turn/start");
  });

  it("holds the message until its files are here, in the Session they were added to", async () => {
    const runtime = new TestRuntime([project], [thread, other], []);
    let arrive: (paths: string[]) => void = () => {};
    const discardUpload = vi.fn(async () => undefined);
    Object.assign(runtime, {
      uploadFiles: () => new Promise((resolve) => (arrive = resolve)),
      discardUpload,
    });
    render(<App runtime={runtime} />);
    await screen.findByRole("heading", { name: "Recovered task" });
    write(await box(), "read this");
    fireEvent.paste(await box(), { clipboardData: files(new File(["x"], "a.md")) });
    await screen.findByText("Adding a.md…");
    fireEvent.keyDown(await box(), { key: "Enter" });
    expect((await box()).value).toBe("read this");
    expect(runtime.calls).not.toContain("turn/start");

    fireEvent.click(screen.getByRole("button", { name: "Open Session Other task" }));
    await screen.findByRole("heading", { name: "Other task" });
    await act(async () => arrive([copy]));
    expect(screen.queryByText("a.md")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Open Session Recovered task" }));
    await screen.findByRole("heading", { name: "Recovered task" });
    await screen.findByText("a.md");

    fireEvent.click(screen.getByRole("button", { name: "Remove a.md" }));
    expect(discardUpload).toHaveBeenCalledWith(thread.id, copy);
    expect(screen.queryByText("a.md")).toBeNull();
  });

  it("takes dropped files and leaves other drags to their owners", async () => {
    const runtime = new TestRuntime([project], [thread], []);
    const uploadFiles = vi.fn(async () => [copy]);
    Object.assign(runtime, { uploadFiles });
    render(<App runtime={runtime} />);
    const composer = await box();

    const session = { types: ["application/x-deepcode-session"], items: [] };
    fireEvent.dragOver(composer, { dataTransfer: session });
    fireEvent.drop(composer, { dataTransfer: session });
    expect(screen.queryByText("Drop files here to add them")).toBeNull();

    const dataTransfer = files(new File(["x"], "a.md"));
    fireEvent.dragOver(composer, { dataTransfer });
    expect(screen.getByText("Drop files here to add them")).toBeTruthy();
    fireEvent.drop(composer, { dataTransfer });
    await screen.findByText("a.md");
    expect(uploadFiles).toHaveBeenCalledTimes(1);
    expect(screen.queryByText("Drop files here to add them")).toBeNull();
  });

  it("keeps the chosen Skills with their Session", async () => {
    const runtime = new TestRuntime([project], [thread, other], []);
    render(<App runtime={runtime} />);
    await screen.findByRole("heading", { name: "Recovered task" });
    fireEvent.click(screen.getByRole("button", { name: "Add files, Skills or a Goal" }));
    const pick = await screen.findByRole<HTMLButtonElement>("button", {
      name: "Select Skills for this turn",
    });
    await waitFor(() => expect(pick.disabled).toBe(false));
    fireEvent.click(pick);
    fireEvent.click(await screen.findByRole("option", { name: /review/i }));

    fireEvent.click(screen.getByRole("button", { name: "Open Session Other task" }));
    await screen.findByRole("heading", { name: "Other task" });
    expect(screen.queryByRole("button", { name: "Remove review" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Open Session Recovered task" }));
    await screen.findByRole("heading", { name: "Recovered task" });
    expect(await screen.findByRole("button", { name: "Remove review" })).toBeTruthy();
  });

  it("leaves the Enter that confirms Chinese characters to the input method", async () => {
    const runtime = new TestRuntime([project], [thread], []);
    render(<App runtime={runtime} />);
    const composer = await box();
    write(composer, "你好");
    fireEvent.keyDown(composer, { key: "Enter", keyCode: 229 });
    expect(composer.value).toBe("你好");
    fireEvent.keyDown(composer, { key: "Enter", keyCode: 13 });
    await waitFor(() => expect(sent(runtime, "turn/start")).toHaveLength(1));
  });

  it("walks past a command in the history", async () => {
    const runtime = new TestRuntime([project], [thread], []);
    localStorage.setItem(
      `deepcode.desktop.promptHistory.${thread.id}`,
      JSON.stringify(["/review", "older message"]),
    );
    render(<App runtime={runtime} />);
    const composer = await box();
    fireEvent.keyDown(composer, { key: "ArrowUp" });
    expect(composer.value).toBe("/review");
    fireEvent.keyDown(composer, { key: "ArrowUp" });
    expect(composer.value).toBe("older message");
  });

  it("stops saying that a message was delivered when its Turn is over", async () => {
    const runtime = new TestRuntime(
      [project],
      [{ ...thread, status: "running" }],
      runningEvents,
    );
    render(<App runtime={runtime} />);
    const composer = await box();
    write(composer, "also this");
    fireEvent.keyDown(composer, { key: "Enter" });
    await screen.findByText("Update delivered to the active Turn.");
    const done: Event = {
      ...runningEvents[0],
      sequence: 2,
      eventId: "event-over",
      type: "turn.completed",
      payload: { turn: { ...runningTurn, status: "completed" } as unknown as JsonValue },
    };
    act(() =>
      runtime.notifications.forEach((receive) =>
        receive({ jsonrpc: "2.0", method: "turn.completed", params: done }),
      ),
    );
    await waitFor(() =>
      expect(screen.queryByText("Update delivered to the active Turn.")).toBeNull(),
    );
  });

  it("goes back to the default model and its connection", async () => {
    const runtime = new TestRuntime(
      [project],
      [{ ...thread, connectionId: "openai", model: "gpt-5-mini", contextWindow: 64_000 }],
      [],
    );
    render(<App runtime={runtime} />);
    const composer = await box();
    write(composer, "/model default");
    fireEvent.keyDown(composer, { key: "Enter" });
    await waitFor(() =>
      expect(sent(runtime, "thread/execution/update")).toEqual([
        {
          threadId: thread.id,
          connectionId: null,
          model: null,
          reasoningEffort: null,
          contextWindow: null,
        },
      ]),
    );
  });

  it("names the coding model as the default and picks another one by keyboard", async () => {
    const runtime = new TestRuntime([project], [thread], []);
    runtime.settingsState.agents = {
      ...runtime.settingsState.agents,
      implementation: { model: "gpt-5-mini" },
    };
    render(<App runtime={runtime} />);
    const model = await screen.findByRole("button", { name: "Session model" });
    await waitFor(() => expect(model.textContent).toContain("gpt-5-mini"));

    fireEvent.click(model);
    const connection = screen.getByRole<HTMLSelectElement>("combobox", { name: "Connection" });
    await waitFor(() => expect(connection.value).toBe("openai"));
    await screen.findByRole("option", { name: /gpt-5-mini/ });
    fireEvent.change(connection, { target: { value: "" } });
    fireEvent.click(model);
    fireEvent.click(model);
    const search = await screen.findByRole("textbox", { name: "Search models" });
    expect(
      screen.getByRole<HTMLSelectElement>("combobox", { name: "Connection" }).value,
    ).toBe("openai");

    await screen.findByRole("option", { name: /gpt-5-mini/ });
    search.focus();
    fireEvent.keyDown(search, { key: "ArrowDown" });
    expect(document.activeElement?.getAttribute("role")).toBe("option");
    write(search, "gpt-5");
    fireEvent.keyDown(search, { key: "Enter" });
    await waitFor(() =>
      expect(sent(runtime, "thread/execution/update").at(-1)).toMatchObject({
        connectionId: "openai",
        model: "gpt-5",
      }),
    );
  });
});

describe("a Session whose file can't be read", () => {
  beforeEach(() => {
    localStorage.clear();
    history.replaceState(null, "", "/");
    __resetPromptDraftsForTests();
    __resetComposerBehaviorForTests();
    __resetEscapeLayersForTests();
    __setLocaleForTests("en");
  });
  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it("stays open, says why, and loads once the file can be read", async () => {
    // Reopening it on launch used to abort before settings loaded, so the
    // composer fell back to another connection, and the empty thread read
    // "What are we working on?"
    const runtime = new TestRuntime([project], [thread], recoveryEvents);
    runtime.unreadable.add(thread.id);
    localStorage.setItem("deepcode.desktop.selectedThread", thread.id);
    render(<App runtime={runtime} />);

    await screen.findByRole("heading", {
      name: "This Session can't be read right now.",
    });
    expect(screen.queryByText("What are we working on?")).toBeNull();
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Session model" }).textContent,
      ).toContain("gpt-5"),
    );
    expect(
      screen.getByText("This Session's file can't be read right now."),
    ).toBeTruthy();

    runtime.unreadable.delete(thread.id);
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await screen.findByLabelText("Conversation");
    expect(
      screen.queryByRole("heading", {
        name: "This Session can't be read right now.",
      }),
    ).toBeNull();
  });
});

describe("a long Session's history", () => {
  beforeEach(() => {
    localStorage.clear();
    __resetPromptDraftsForTests();
    __setLocaleForTests("en");
  });
  afterEach(() => {
    cleanup();
    localStorage.clear();
  });

  /** 40 Turns, each a prompt, ten runs of six commands with a note, and an answer. */
  function longSession(): Event[] {
    const events: Event[] = [];
    const push = (event: Omit<Event, "sequence" | "eventId">) => {
      const sequence = events.length + 1;
      events.push({ ...event, sequence, eventId: `event-${sequence}` } as Event);
    };
    for (let index = 0; index < 40; index += 1) {
      const turnId = `turn-long-${index}`;
      push({
        type: "turn.completed",
        threadId: thread.id,
        turnId,
        itemId: null,
        timestamp: "2026-07-16T00:00:03Z",
        payload: {
          turn: { ...turn, id: turnId, ordinal: index + 1, prompt: `Prompt ${index}` } as unknown as JsonValue,
        },
      });
      let ordinal = 0;
      const add = (kind: Item["kind"], text: string, extra: Record<string, JsonValue> = {}) => {
        ordinal += 1;
        const id = `item-long-${index}-${ordinal}`;
        push({
          type: "item.created",
          threadId: thread.id,
          turnId,
          itemId: id,
          timestamp: "2026-07-16T00:00:02Z",
          payload: {
            item: {
              id,
              threadId: thread.id,
              turnId,
              ordinal,
              kind,
              status: "completed",
              summary: text,
              payload: { text, ...extra },
              createdAt: "2026-07-16T00:00:02Z",
              updatedAt: "2026-07-16T00:00:02Z",
            } as unknown as JsonValue,
          },
        });
      };
      add("user_message", `Prompt ${index}`);
      for (let run = 0; run < 10; run += 1) {
        for (let step = 0; step < 6; step += 1) add("command_execution", `command ${step}`);
        add("assistant_message", `Turn ${index} note ${run}`, { phase: "commentary" });
      }
      add("assistant_message", `Turn ${index} answer`, { phase: "final_answer" });
    }
    return events;
  }

  /** Replay pages arrive in later tasks, as they do over a socket. */
  class PagedReplayRuntime extends TestRuntime {
    async request<M extends RpcMethod>(
      method: M,
      params: MethodParams[M],
    ): Promise<MethodResults[M]> {
      if (method === "event/replay") {
        await new Promise((resolve) => setTimeout(resolve, 1));
      }
      return super.request(method, params);
    }
  }

  it("opens at its recent history once every replayed page is in", async () => {
    const events = longSession();
    const runtime = new PagedReplayRuntime([project], [thread], events);
    render(<App runtime={runtime} />);

    await screen.findByText("Turn 39 answer", {}, { timeout: 5000 });
    expect(
      runtime.requests.filter((request) => request.method === "event/replay").length,
    ).toBeGreaterThan(1);
    // 22 rows a Turn: nine fit in a batch.
    expect(screen.queryByText("Turn 30 answer")).toBeNull();
    expect(screen.getByText("Turn 31 answer")).toBeTruthy();
    expect(
      screen.getByRole("button", { name: "Show earlier Turns · 31 more" }),
    ).toBeTruthy();

    // A Turn that arrives later does not push the opening batch out.
    const live: Event[] = [];
    const deliver = (event: Omit<Event, "sequence" | "eventId">) => {
      const sequence = events.length + live.length + 1;
      live.push({ ...event, sequence, eventId: `event-${sequence}` } as Event);
    };
    const later = "turn-long-40";
    deliver({
      type: "turn.completed",
      threadId: thread.id,
      turnId: later,
      itemId: null,
      timestamp: "2026-07-16T00:00:04Z",
      payload: {
        turn: { ...turn, id: later, ordinal: 41, prompt: "Prompt 40" } as unknown as JsonValue,
      },
    });
    for (let ordinal = 1; ordinal <= 21; ordinal += 1) {
      const id = `item-long-40-${ordinal}`;
      deliver({
        type: "item.created",
        threadId: thread.id,
        turnId: later,
        itemId: id,
        timestamp: "2026-07-16T00:00:04Z",
        payload: {
          item: {
            id,
            threadId: thread.id,
            turnId: later,
            ordinal,
            kind: "assistant_message",
            status: "completed",
            summary: `Turn 40 note ${ordinal}`,
            payload: { text: `Turn 40 note ${ordinal}`, phase: "commentary" },
            createdAt: "2026-07-16T00:00:04Z",
            updatedAt: "2026-07-16T00:00:04Z",
          } as unknown as JsonValue,
        },
      });
    }
    events.push(...live);
    act(() =>
      live.forEach((event) =>
        runtime.notifications.forEach((receive) =>
          receive({ jsonrpc: "2.0", method: event.type, params: event } as AnyRpcNotification),
        ),
      ),
    );
    await screen.findByText("Turn 40 note 21");
    expect(screen.getByText("Turn 31 answer")).toBeTruthy();
  });
});
