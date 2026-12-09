/* AUTO-GENERATED from protocol/app-server.schema.json. DO NOT EDIT. */

export type ClientSurface = "cli" | "desktop" | "web" | "headless" | "automation" | "app_server" | "internal";
export type TrustState = "untrusted" | "trusted";
export type JsonValue =
  | null
  | boolean
  | number
  | string
  | JsonValue[]
  | {
      [k: string]: JsonValue;
    };
export type ConfigScope = "user" | "project";
export type Tokenlimitfield = ("max_tokens" | "max_completion_tokens") | null;
export type Temperature = boolean | null;
export type Systemrole = ("system" | "developer" | "user") | null;
export type Reasoningfield = ("reasoning_effort" | "reasoning" | "omit") | null;
export type Reasoningcontent = ("preserve" | "empty" | "omit") | null;
export type Toolmessagename = boolean | null;
export type Paralleltoolcalls = boolean | null;
export type ProviderProtocol = "auto" | "openai_chat" | "openai_responses" | "anthropic_messages";
export type SkillReadParams = SkillReadParams1 & {
  projectId: string;
  skillId?: string;
  /**
   * Deprecated compatibility selector; use skillId.
   */
  name?: string;
};
export type SkillReadParams1 =
  | {
      skillId: string;
      [k: string]: unknown;
    }
  | {
      name: string;
      [k: string]: unknown;
    };
export type AutomationScheduleKind = "manual" | "interval";
/**
 * Controls interval scheduling. Manual Automations are always enabled.
 */
export type AutomationActivationStatus = "enabled" | "paused";
export type ThreadMode = "code" | "paper" | "brief" | "review" | "goal";
/**
 * User-facing tool access preset shared by Desktop and CLI.
 */
export type ExecutionAccessPreset = "ask" | "read_only" | "full_access";
export type ApprovalDecision = "approved_once" | "approved_session" | "denied";
export type ExecutionPermissionMode = "default" | "plan" | "full_auto";
export type AutomationStatus = "enabled" | "paused" | "retired";
export type AutomationTrigger = "manual" | "scheduled";
export type AutomationRunStatus =
  "queued" | "running" | "waiting" | "blocked" | "completed" | "failed" | "interrupted" | "skipped";
export type ThreadStatus = "idle" | "running" | "waiting" | "failed" | "archived";
export type TurnStatus = "queued" | "running" | "waiting_approval" | "completed" | "failed" | "interrupted";
export type GoalStatus = "active" | "paused" | "blocked" | "budget_limited" | "complete";
export type ItemKind =
  | "user_message"
  | "assistant_message"
  | "reasoning_summary"
  | "plan"
  | "tool_call"
  | "command_execution"
  | "file_change"
  | "diff"
  | "test_result"
  | "approval_request"
  | "workflow_stage"
  | "artifact"
  | "error"
  | "completion";
export type ItemStatus = "pending" | "in_progress" | "completed" | "failed" | "declined";
export type ApprovalStatus = "pending" | "approved_once" | "approved_session" | "denied" | "cancelled" | "expired";
export type WorkflowStatus = "queued" | "running" | "waiting" | "completed" | "failed" | "cancelled";
export type TurnPlanUpdatedEvent = Event & {
  payload: {
    plan: TurnPlan;
  };
  [k: string]: unknown;
};
export type PlanStepStatus = "pending" | "in_progress" | "completed";

/**
 * Canonical JSON-RPC data contracts for the DeepCode desktop client.
 */
export interface DeepCodeAppServerProtocol {
  methodParams: MethodParams;
  methodResults: MethodResults;
  notifications: Notifications;
}
export interface MethodParams {
  initialize: InitializeParams;
  shutdown: EmptyParams;
  "project/list": ProjectListParams;
  "project/add": ProjectAddParams;
  "project/read": ProjectReadParams;
  "project/update": ProjectUpdateParams;
  "project/remove": ProjectReadParams;
  "directory/list": DirectoryListParams;
  "settings/read": OptionalProjectParams;
  "settings/update": SettingsUpdateParams;
  "provider/list": OptionalProjectParams;
  "provider/upsert": ProviderUpsertParams;
  "provider/remove": ConnectionIdentityParams;
  "provider/test": ProviderTestParams;
  "provider/discover": ProviderDiscoverParams;
  "model/list": ModelListParams;
  "preset/list": PresetListParams;
  "preset/current": PresetCurrentParams;
  "preset/select": PresetSelectParams;
  "skills/list": SkillListParams;
  "skill/read": SkillReadParams;
  "skills/import": SkillImportParams;
  "skills/set-enabled": SkillSetEnabledParams;
  "skills/delete": SkillIdentityParams;
  "skills/reload": ProjectReadParams;
  "plugins/list": EmptyParams;
  "plugins/add": PluginAddParams;
  "plugins/set-enabled": PluginSetEnabledParams;
  "plugins/remove": PluginIdentityParams;
  "plugins/catalog": PluginCatalogParams;
  "plugins/catalog/remove": PluginCatalogIdentityParams;
  "plugins/preview": PluginPreviewParams;
  "plugins/install": PluginInstallParams;
  "pets/list": EmptyParams;
  "pets/read": PetReadParams;
  "pets/upload": PetUploadParams;
  "pets/save": PetSaveParams;
  "pets/remove": PetIdentityParams;
  "hooks/list": ProjectReadParams;
  "hooks/approve": HookApproveParams;
  "mcp/list": OptionalProjectParams;
  "mcp/upsert": McpUpsertParams;
  "mcp/remove": McpRemoveParams;
  "mcp/presets": OptionalProjectParams;
  "mcp/preset/add": McpPresetAddParams;
  "mcp/set-enabled": McpSetEnabledParams;
  "mcp/probe": McpIdentityParams;
  "mcp/keys/set": McpKeysSetParams;
  "mcp/tool-changes/accept": McpToolChangesAcceptParams;
  "mcp/oauth/start": McpOAuthStartParams;
  "mcp/oauth/cancel": McpIdentityParams;
  "mcp/oauth/logout": McpIdentityParams;
  "diagnostics/read": OptionalProjectParams;
  "automation/list": AutomationListParams;
  "automation/create": AutomationCreateParams;
  "automation/update": AutomationUpdateParams;
  "automation/remove": AutomationIdentityParams;
  "automation/run": AutomationRunParams;
  "automation/runs": AutomationRunsParams;
  "thread/start": ThreadStartParams;
  "thread/list": ThreadListParams;
  "thread/read": ThreadReadParams;
  "thread/rename": ThreadRenameParams;
  "thread/model": ThreadModelParams;
  "thread/execution/update": ThreadExecutionParams;
  "thread/permission/update": ThreadPermissionUpdateParams;
  "thread/archive": ThreadArchiveParams;
  "thread/delete": ThreadDeleteParams;
  "thread/fork": ThreadForkParams;
  "thread/rewind/preview": ThreadRewindPreviewParams;
  "thread/rewind": ThreadRewindParams;
  "thread/rewind/undo": ThreadRewindUndoParams;
  "thread/goal/get": ThreadReadParams;
  "thread/goal/set": GoalSetParams;
  "thread/goal/pause": GoalIdentityParams;
  "thread/goal/resume": GoalContinuationParams;
  "thread/goal/continue": GoalContinuationParams;
  "thread/goal/clear": GoalIdentityParams;
  "thread/goal/checks/confirm": GoalChecksConfirmParams;
  "thread/goal/checks/dismiss": GoalIdentityParams;
  "turn/start": TurnStartParams;
  "turn/enqueue": TurnStartParams;
  "turn/steer": TurnSteerParams;
  "turn/read": TurnReadParams;
  "turn/interrupt": TurnInterruptParams;
  "turn/retry": TurnRetryParams;
  "workflow/start": WorkflowStartParams;
  "workflow/read": WorkflowRunParams;
  "workflow/list": ThreadReadParams;
  "workflow/interrupt": WorkflowRunParams;
  "workflow/retry": WorkflowRunParams;
  "workflow/respond": WorkflowRespondParams;
  "artifact/list": ThreadReadParams;
  "artifact/read": ArtifactReadParams;
  "approval/list": EmptyParams;
  "approval/respond": ApprovalRespondParams;
  "process/list": ProcessListParams;
  "process/adjust-timeout": ProcessAdjustTimeoutParams;
  "event/replay": EventReplayParams;
  "file/list": FileListParams;
  "file/read": FileReadParams;
  "file/write": FileWriteParams;
  "git/status": ThreadReadParams;
  "git/diff": GitDiffParams;
  "git/discard": GitDiscardParams;
  "git/worktree/create": ThreadReadParams;
  "git/worktree/remove": WorktreeRemoveParams;
  "terminal/list": TerminalListParams;
  "terminal/read": TerminalReadParams;
  "terminal/create": TerminalCreateParams;
  "terminal/write": TerminalWriteParams;
  "terminal/resize": TerminalResizeParams;
  "terminal/close": TerminalIdentityParams;
  "test/discover": ThreadReadParams;
  "test/run": TestRunParams;
  "thread/resume": ThreadResumeParams;
  "turn/input/read": TurnInputReadParams;
  "thread/execution/read": ThreadReadParams;
  "thread/context/clear": ThreadReadParams;
  "thread/context/compact": ThreadReadParams;
  "turn/list": TurnListParams;
  "model/reasoning": ModelReasoningParams;
  "provider/login/start": ProviderLoginStartParams;
  "provider/login/poll": ProviderLoginFlowParams;
  "provider/login/cancel": ProviderLoginFlowParams;
  "provider/logout": ProviderLogoutParams;
  "dictation/status": OptionalProjectParams;
  "dictation/transcribe": DictationTranscribeParams;
}
export interface InitializeParams {
  protocolVersion: "1.0";
  clientInfo: ClientInfo;
}
export interface ClientInfo {
  name: string;
  version: string;
  surface?: ClientSurface;
}
export interface EmptyParams {}
export interface ProjectListParams {
  limit?: number;
  offset?: number;
}
export interface ProjectAddParams {
  path: string;
  displayName?: string;
  trustState?: TrustState;
}
export interface ProjectReadParams {
  projectId: string;
}
export interface ProjectUpdateParams {
  projectId: string;
  displayName?: string;
  trustState?: TrustState;
  settings?: JsonObject;
}
export interface JsonObject {
  [k: string]: JsonValue;
}
export interface DirectoryListParams {
  path?: string;
}
export interface OptionalProjectParams {
  projectId?: string;
}
export interface SettingsUpdateParams {
  patch: JsonObject;
  scope?: ConfigScope;
  projectId?: string;
  riskAcknowledged?: boolean;
  expectedRevision?: string;
}
export interface ProviderUpsertParams {
  expectedRevision?: string;
  connection: ConnectionMutation;
}
export interface ConnectionMutation {
  id: string;
  label?: string;
  template?: string;
  adapter?: "openai_compat" | "anthropic" | null;
  apiBase?: string | null;
  apiKeyEnv?: string | null;
  apiKey?: string;
  clearApiKey?: boolean;
  extraHeaders?: JsonObject;
  modelCatalog?: "auto" | "openrouter" | "openai" | "anthropic" | "manual";
  manualModels?: (string | ManualModelEntry)[];
  enabled?: boolean;
  protocol?: ProviderProtocol;
  auth?: "api_key" | "none" | "oauth";
  compat?: ProviderCompat;
}
export interface ManualModelEntry {
  id: string;
  label?: string | null;
  contextWindow?: number | null;
  maxOutputTokens?: number | null;
  reasoningEfforts?: string[] | false | null;
  compat?: ProviderCompat;
  /**
   * @minItems 1
   */
  inputModalities?: ["text" | "image", ...("text" | "image")[]] | null;
  toolCalling?: boolean | null;
}
export interface ProviderCompat {
  tokenLimitField?: Tokenlimitfield;
  temperature?: Temperature;
  systemRole?: Systemrole;
  reasoningField?: Reasoningfield;
  reasoningContent?: Reasoningcontent;
  toolMessageName?: Toolmessagename;
  parallelToolCalls?: Paralleltoolcalls;
}
export interface ConnectionIdentityParams {
  connectionId: string;
  expectedRevision?: string;
}
export interface ProviderTestParams {
  connectionId?: string;
  projectId?: string;
  model?: string;
  connection?: ConnectionMutation;
  mode?: "quick" | "agent";
}
export interface ProviderDiscoverParams {
  connectionId?: string;
  template?: string;
  apiBase?: string;
  apiKey?: string;
  projectId?: string;
  connection?: ConnectionMutation;
}
export interface ModelListParams {
  connectionId: string;
  projectId?: string;
  refresh?: boolean;
}
export interface PresetListParams {
  projectId: string;
}
export interface PresetCurrentParams {
  threadId: string;
}
export interface PresetSelectParams {
  threadId: string;
  agentPreset: string | null;
}
export interface SkillListParams {
  projectId: string;
  refresh?: boolean;
}
export interface SkillImportParams {
  projectId: string;
  path: string;
  scope: ConfigScope;
}
export interface SkillSetEnabledParams {
  projectId: string;
  skillId: string;
  enabled: boolean;
  scope: ConfigScope;
}
export interface SkillIdentityParams {
  projectId: string;
  skillId: string;
}
export interface PluginAddParams {
  path: string;
}
export interface PluginSetEnabledParams {
  pluginId: string;
  enabled: boolean;
}
export interface PluginIdentityParams {
  pluginId: string;
}
export interface PluginCatalogParams {
  refresh?: boolean;
}
export interface PluginCatalogIdentityParams {
  catalogId: string;
}
export interface PluginPreviewParams {
  source?: string;
  catalogId?: string;
  name?: string;
  pluginId?: string;
}
export interface PluginInstallParams {
  previewId: string;
}
export interface PetReadParams {
  petId: string;
  offset?: number;
}
export interface PetUploadParams {
  /**
   * One part of the picture in base64, in order.
   */
  data: string;
  uploadId?: string;
}
export interface PetSaveParams {
  petId?: string;
  name?: string;
  description?: string;
  /**
   * The uploaded picture or zipped pet. Left out: the pet keeps its picture.
   */
  uploadId?: string;
}
export interface PetIdentityParams {
  petId: string;
}
export interface HookApproveParams {
  projectId: string;
  digest: string;
}
export interface McpUpsertParams {
  projectId?: string;
  scope: ConfigScope;
  name: string;
  server: JsonObject;
}
export interface McpRemoveParams {
  projectId?: string;
  scope: ConfigScope;
  name: string;
}
export interface McpPresetAddParams {
  projectId?: string;
  presetId: string;
  enabled?: boolean;
}
export interface McpSetEnabledParams {
  projectId?: string;
  name: string;
  enabled: boolean;
}
export interface McpIdentityParams {
  projectId?: string;
  name: string;
}
export interface McpKeysSetParams {
  projectId?: string;
  name: string;
  keys: {
    [k: string]: string | null;
  };
}
export interface McpToolChangesAcceptParams {
  projectId?: string;
  name: string;
  /**
   * The toolChangesToken of the changes the user was shown.
   */
  token: string;
}
export interface McpOAuthStartParams {
  projectId?: string;
  name: string;
  openBrowser?: boolean;
  resetCredentials?: boolean;
}
export interface AutomationListParams {
  projectId?: string;
  limit?: number;
  offset?: number;
}
export interface AutomationCreateParams {
  projectId: string;
  name: string;
  prompt: string;
  scheduleKind: AutomationScheduleKind;
  intervalSeconds?: number;
  /**
   * Controls interval scheduling. Manual Automations must omit this field or set it to true.
   */
  enabled?: boolean;
}
export interface AutomationUpdateParams {
  automationId: string;
  name?: string;
  prompt?: string;
  status?: AutomationActivationStatus;
  scheduleKind?: AutomationScheduleKind;
  intervalSeconds?: number;
}
export interface AutomationIdentityParams {
  automationId: string;
}
export interface AutomationRunParams {
  automationId: string;
  requestId?: string;
}
export interface AutomationRunsParams {
  automationId: string;
  limit?: number;
  offset?: number;
}
export interface ThreadStartParams {
  projectId: string;
  title: string;
  mode?: ThreadMode;
  connectionId?: string;
  model?: string;
  reasoningEffort?: string;
  /**
   * Optional Session cap for future Turns. Omit or pass null to follow the model's published window.
   */
  contextWindow?: number | null;
  workspacePath?: string;
  parentThreadId?: string;
  agentPreset?: string;
}
export interface ThreadListParams {
  projectId?: string;
  includeArchived?: boolean;
  limit?: number;
  offset?: number;
  cwd?: string;
}
export interface ThreadReadParams {
  threadId: string;
}
export interface ThreadRenameParams {
  threadId: string;
  title: string;
}
export interface ThreadModelParams {
  threadId: string;
  model: string | null;
  connectionId?: string | null;
}
export interface ThreadExecutionParams {
  threadId: string;
  connectionId: string | null;
  model: string | null;
  reasoningEffort: string | null;
  /**
   * Null clears the Session cap and follows the model's published context window.
   */
  contextWindow?: number | null;
}
export interface ThreadPermissionUpdateParams {
  threadId: string;
  /**
   * Null clears the Session override and inherits Settings.
   */
  accessPreset: ExecutionAccessPreset | null;
  /**
   * Required true when selecting full_access.
   */
  riskAcknowledged?: boolean;
}
export interface ThreadArchiveParams {
  threadId: string;
  archived?: boolean;
}
export interface ThreadDeleteParams {
  threadId: string;
  removeWorktree?: boolean;
}
export interface ThreadForkParams {
  threadId: string;
  title?: string;
}
export interface ThreadRewindPreviewParams {
  threadId: string;
  turnId: string;
}
export interface ThreadRewindParams {
  threadId: string;
  turnId: string;
  lastTurnId: string;
  /**
   * The files that go back too, each with its RewindFile revision.
   */
  files: {
    [k: string]: string;
  };
}
export interface ThreadRewindUndoParams {
  threadId: string;
  rewindId: string;
}
export interface GoalSetParams {
  threadId: string;
  objective?: string;
  tokenBudget?: number | null;
  /**
   * Active time the Goal may use, in seconds; null for no limit. Left out when editing, the current limit stays.
   */
  timeBudgetSeconds?: number | null;
  /**
   * @maxItems 8
   */
  skills?:
    | []
    | [string]
    | [string, string]
    | [string, string, string]
    | [string, string, string, string]
    | [string, string, string, string, string]
    | [string, string, string, string, string, string]
    | [string, string, string, string, string, string, string]
    | [string, string, string, string, string, string, string, string];
  expectedGoalId?: string | null;
  start?: boolean;
  /**
   * Confirmed checks for a new Goal; only when creating one.
   *
   * @maxItems 12
   */
  checks?:
    | []
    | [GoalCheckInput]
    | [GoalCheckInput, GoalCheckInput]
    | [GoalCheckInput, GoalCheckInput, GoalCheckInput]
    | [GoalCheckInput, GoalCheckInput, GoalCheckInput, GoalCheckInput]
    | [GoalCheckInput, GoalCheckInput, GoalCheckInput, GoalCheckInput, GoalCheckInput]
    | [GoalCheckInput, GoalCheckInput, GoalCheckInput, GoalCheckInput, GoalCheckInput, GoalCheckInput]
    | [GoalCheckInput, GoalCheckInput, GoalCheckInput, GoalCheckInput, GoalCheckInput, GoalCheckInput, GoalCheckInput]
    | [
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput
      ]
    | [
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput
      ]
    | [
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput
      ]
    | [
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput
      ]
    | [
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput
      ];
}
export interface GoalCheckInput {
  requirement: string;
  /**
   * An argument list DeepCode runs in the workspace without a shell when the Goal is claimed complete; empty when the requirement is left to the reviewer.
   *
   * @maxItems 64
   */
  command?: string[];
}
export interface GoalIdentityParams {
  threadId: string;
  expectedGoalId: string;
}
export interface GoalContinuationParams {
  threadId: string;
  expectedGoalId: string;
  connectionId?: string;
  model?: string;
  reasoningEffort?: string;
}
export interface GoalChecksConfirmParams {
  threadId: string;
  expectedGoalId: string;
  /**
   * @maxItems 12
   */
  checks:
    | []
    | [GoalCheckInput]
    | [GoalCheckInput, GoalCheckInput]
    | [GoalCheckInput, GoalCheckInput, GoalCheckInput]
    | [GoalCheckInput, GoalCheckInput, GoalCheckInput, GoalCheckInput]
    | [GoalCheckInput, GoalCheckInput, GoalCheckInput, GoalCheckInput, GoalCheckInput]
    | [GoalCheckInput, GoalCheckInput, GoalCheckInput, GoalCheckInput, GoalCheckInput, GoalCheckInput]
    | [GoalCheckInput, GoalCheckInput, GoalCheckInput, GoalCheckInput, GoalCheckInput, GoalCheckInput, GoalCheckInput]
    | [
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput
      ]
    | [
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput
      ]
    | [
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput
      ]
    | [
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput
      ]
    | [
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput,
        GoalCheckInput
      ];
}
export interface TurnStartParams {
  threadId: string;
  prompt: string;
  messageId: string;
  /**
   * @maxItems 8
   */
  skills?:
    | []
    | [string]
    | [string, string]
    | [string, string, string]
    | [string, string, string, string]
    | [string, string, string, string, string]
    | [string, string, string, string, string, string]
    | [string, string, string, string, string, string, string]
    | [string, string, string, string, string, string, string, string];
  connectionId?: string;
  model?: string;
  reasoningEffort?: string;
}
export interface TurnSteerParams {
  threadId: string;
  expectedTurnId: string;
  prompt: string;
  messageId: string;
}
export interface TurnReadParams {
  turnId: string;
}
export interface TurnInterruptParams {
  threadId: string;
  turnId: string;
}
export interface TurnRetryParams {
  turnId: string;
  useCurrentSelection?: boolean;
}
export interface WorkflowStartParams {
  threadId: string;
  kind: "paper2code";
  sourceType: "local" | "url" | "repository" | "requirement";
  source: string;
  options?: {
    enableIndexing?: boolean;
    planReview?: boolean;
  };
}
export interface WorkflowRunParams {
  workflowRunId: string;
}
export interface WorkflowRespondParams {
  workflowRunId: string;
  interactionId: string;
  response: JsonObject;
}
export interface ArtifactReadParams {
  artifactId: string;
  maxBytes?: number;
}
export interface ApprovalRespondParams {
  approvalId: string;
  decision: ApprovalDecision;
  message?: string;
}
export interface ProcessInfo {
  pid: string;
  command: string;
  startTime: string;
  timeoutMs: number;
  deadlineAt: string;
  timedOut: boolean;
  threadId: string;
  exitCode?: number | null;
}
export interface ProcessListParams {
  threadId: string;
}
export interface ProcessListResult {
  processes: ProcessInfo[];
}
export interface ProcessAdjustTimeoutParams {
  threadId: string;
  processId: string;
  deltaMs?: number;
}
export interface ProcessAdjustTimeoutResult {
  process: ProcessInfo;
}
export interface EventReplayParams {
  through?: number;
  threadId: string;
  after?: number;
  limit?: number;
}
export interface FileListParams {
  threadId: string;
  path?: string;
  depth?: number;
  limit?: number;
  query?: string;
}
export interface FileReadParams {
  threadId: string;
  path: string;
  maxBytes?: number;
}
export interface FileWriteParams {
  threadId: string;
  path: string;
  content: string;
  expectedSha256: string | null;
}
export interface GitDiffParams {
  threadId: string;
  scope?: "all" | "staged" | "working";
  path?: string;
}
export interface GitDiscardParams {
  threadId: string;
  path: string;
  expectedRevision: string;
}
export interface WorktreeRemoveParams {
  threadId: string;
  disposition: "keep" | "clean";
  force?: boolean;
  deleteBranch?: boolean;
}
export interface TerminalListParams {
  threadId: string;
}
export interface TerminalReadParams {
  threadId: string;
  terminalId: string;
  offset?: number;
  limit?: number;
  through?: number;
}
export interface TerminalCreateParams {
  threadId: string;
  columns?: number;
  rows?: number;
}
export interface TerminalWriteParams {
  threadId: string;
  terminalId: string;
  data: string;
}
export interface TerminalResizeParams {
  threadId: string;
  terminalId: string;
  columns: number;
  rows: number;
}
export interface TerminalIdentityParams {
  threadId: string;
  terminalId: string;
}
export interface TestRunParams {
  threadId: string;
  turnId: string;
  commandId: string;
  timeoutSeconds?: number;
}
export interface ThreadResumeParams {
  sessionId: string;
  workspacePath?: string;
}
export interface TurnInputReadParams {
  threadId: string;
  messageId: string;
}
export interface TurnListParams {
  threadId: string;
  limit?: number;
  offset?: number;
  state?: "all" | "active" | "executing";
}
export interface ModelReasoningParams {
  projectId?: string;
  connectionId: string;
  model: string;
}
export interface ProviderLoginStartParams {
  connectionId: string;
  openBrowser?: boolean;
}
export interface ProviderLoginFlowParams {
  flowId: string;
}
export interface ProviderLogoutParams {
  connectionId: string;
}
export interface DictationTranscribeParams {
  audio: string;
  mimeType: string;
  language?: string | null;
  projectId?: string;
}
export interface MethodResults {
  initialize: InitializeResult;
  shutdown: {
    accepted: boolean;
  };
  "provider/list": ConnectionCatalogResult;
  "provider/upsert": ConnectionCatalogResult;
  "provider/remove": ConnectionRemoveResult;
  "provider/test": ProviderTestResult;
  "provider/discover": ProviderDiscoverResult;
  "model/list": ModelCatalogResult;
  "project/list": {
    projects: Project[];
  };
  "project/add": {
    project: Project;
  };
  "project/read": {
    project: Project;
  };
  "project/update": {
    project: Project;
  };
  "project/remove": {
    removed: boolean;
  };
  "directory/list": {
    path: string;
    parent: string | null;
    home: string;
    folders: {
      name: string;
      path: string;
    }[];
    truncated: boolean;
  };
  "settings/read": {
    settings: SettingsSnapshot;
  };
  "settings/update": {
    settings: SettingsSnapshot;
  };
  "preset/list": PresetListResult;
  "preset/current": PresetCurrentResult;
  "preset/select": PresetSelectResult;
  "skills/list": SkillCatalogResult;
  "skill/read": {
    skill: SkillDetail;
  };
  "skills/import": {
    skill: SkillDetail;
  };
  "skills/set-enabled": SkillCatalogResult;
  "skills/delete": {
    removed: boolean;
  };
  "skills/reload": SkillCatalogResult;
  "plugins/list": PluginCatalogResult;
  "plugins/add": PluginCatalogResult;
  "plugins/set-enabled": PluginCatalogResult;
  "plugins/remove": {
    removed: boolean;
    plugin: PluginInfo;
  };
  "plugins/catalog": PluginMarketResult;
  "plugins/catalog/remove": PluginMarketResult;
  "plugins/preview": PluginPreviewResult;
  "plugins/install": PluginCatalogResult;
  "pets/list": PetListResult;
  "pets/read": PetReadResult;
  "pets/upload": PetUploadResult;
  "pets/save": PetSaveResult;
  "pets/remove": PetListResult;
  "hooks/list": HookCatalogResult;
  "hooks/approve": HookCatalogResult;
  "mcp/list": McpInventory;
  "mcp/upsert": McpInventory;
  "mcp/remove": McpInventory;
  "mcp/presets": McpPresetInventory;
  "mcp/preset/add": McpInventory;
  "mcp/set-enabled": McpInventory;
  "mcp/probe": McpProbeResult;
  "mcp/keys/set": McpInventory;
  "mcp/tool-changes/accept": McpInventory;
  "mcp/oauth/start": McpOAuthFlow;
  "mcp/oauth/cancel": {
    cancelled: boolean;
  };
  "mcp/oauth/logout": {
    removed: boolean;
  };
  "diagnostics/read": {
    diagnostics: DiagnosticsSnapshot;
  };
  "automation/list": {
    automations: Automation[];
    latestRuns: AutomationRun[];
    schedulerActive: boolean;
    executionMode: "requires_live_runtime";
    hasMore: boolean;
    nextOffset: number | null;
  };
  "automation/create": {
    automation: Automation;
    thread: Thread;
  };
  "automation/update": {
    automation: Automation;
  };
  "automation/remove": {
    removed: boolean;
  };
  "automation/run": {
    run: AutomationRun;
    turn: Turn | null;
  };
  "automation/runs": {
    runs: AutomationRun[];
    hasMore: boolean;
    nextOffset: number | null;
  };
  "thread/start": {
    thread: Thread;
  };
  "thread/list": {
    threads: Thread[];
  };
  "thread/read": {
    thread: Thread;
  };
  "thread/rename": {
    thread: Thread;
  };
  "thread/model": {
    thread: Thread;
  };
  "thread/execution/update": {
    thread: Thread;
  };
  "thread/permission/update": {
    thread: Thread;
  };
  "thread/archive": {
    thread: Thread;
  };
  "thread/delete": {
    threadId: string;
    cleanupPending: boolean;
  };
  "thread/fork": {
    thread: Thread;
  };
  "thread/rewind/preview": RewindPreview;
  "thread/rewind": Rewind;
  "thread/rewind/undo": Rewind;
  "thread/goal/get": GoalResult;
  "thread/goal/set": GoalResult;
  "thread/goal/pause": GoalResult;
  "thread/goal/resume": GoalResult;
  "thread/goal/continue": GoalContinueResult;
  "thread/goal/clear": GoalResult;
  "thread/goal/checks/confirm": GoalResult;
  "thread/goal/checks/dismiss": GoalResult;
  "turn/start": TurnSnapshotResult;
  "turn/enqueue": TurnSnapshotResult;
  "turn/steer": TurnSteerResult;
  "turn/read": TurnSnapshotResult;
  "turn/interrupt": {
    accepted: boolean;
    turn: Turn;
  };
  "turn/retry": TurnSnapshotResult;
  "workflow/start": WorkflowSnapshotResult;
  "workflow/read": WorkflowSnapshotResult;
  "workflow/list": {
    workflows: WorkflowRun[];
  };
  "workflow/interrupt": {
    accepted: boolean;
    workflow: WorkflowRun;
  };
  "workflow/retry": WorkflowSnapshotResult;
  "workflow/respond": {
    workflow: WorkflowRun;
  };
  "artifact/list": {
    artifacts: Artifact[];
  };
  "artifact/read": {
    artifact: Artifact;
    content: string | null;
    truncated: boolean;
    directory: boolean;
  };
  "approval/list": ApprovalListResult;
  "approval/respond": {
    approval: Approval;
  };
  "process/list": ProcessListResult;
  "process/adjust-timeout": ProcessAdjustTimeoutResult;
  "event/replay": {
    headSequence?: number;
    events: Event[];
    nextAfter: number | null;
    hasMore: boolean;
  };
  "file/list": {
    entries: FileEntry[];
    truncated: boolean;
  };
  "file/read": {
    file: FileContent;
  };
  "file/write": {
    file: FileContent;
  };
  "git/status": {
    status: GitStatus;
  };
  "git/diff": {
    files: FileDiff[];
  };
  "git/discard": {
    discarded: boolean;
    path: string;
  };
  "git/worktree/create": WorktreeResult;
  "git/worktree/remove": WorktreeResult;
  "terminal/list": TerminalListResult;
  "terminal/read": TerminalReadResult;
  "terminal/create": {
    terminal: TerminalInfo;
  };
  "terminal/write": {
    written: number;
  };
  "terminal/resize": {
    terminal: TerminalInfo;
  };
  "terminal/close": {
    accepted: boolean;
  };
  "test/discover": {
    commands: TestCommand[];
  };
  "test/run": {
    item: Item;
    command: TestCommand;
    exitCode: number | null;
    timedOut: boolean;
    durationMs: number;
    stdout: string;
    stderr: string;
    outputTruncated: boolean;
  };
  "thread/resume": {
    thread: Thread;
  };
  "turn/input/read": TurnInputReadResult;
  "thread/execution/read": ThreadExecutionReadResult;
  "thread/context/clear": EmptyParams;
  "thread/context/compact": JsonObject;
  "turn/list": TurnListResult;
  "model/reasoning": ModelReasoningResult;
  "provider/login/start": ProviderLoginFlow;
  "provider/login/poll": ProviderLoginFlow;
  "provider/login/cancel": ProviderLoginFlow;
  "provider/logout": ProviderLogoutResult;
  "dictation/status": DictationStatusResult;
  "dictation/transcribe": DictationTranscribeResult;
}
export interface InitializeResult {
  protocolVersion: "1.0";
  serverInfo: ClientInfo;
  clientInfo: ClientInfo;
  capabilities: {
    methods: string[];
    eventReplay: boolean;
    liveEvents: boolean;
    maxMessageBytes: number;
    requestTimeouts?: {
      defaultSeconds: number;
      methodSeconds: {
        [k: string]: number;
      };
    };
    requestRetry?: {
      default: "never";
      readMethods: string[];
      keyedMethods: {
        [k: string]: string;
      };
    };
  };
  serviceInfo?: {
    frontendBuildId?: string | null;
    instanceId: string;
    schemaVersion: number;
    transport: "websocket";
    shutdownScope: "connection";
  };
}
export interface ConnectionCatalogResult {
  connections: ConnectionInfo[];
  templates: ConnectionTemplate[];
  configPath: string;
  configRevision: string;
  credentialPath: string;
}
export interface ConnectionInfo {
  id: string;
  label: string;
  providerName: string;
  adapter: "openai_compat" | "anthropic";
  apiBase: string | null;
  apiKeyEnv: string | null;
  modelCatalog: "auto" | "openrouter" | "openai" | "anthropic" | "manual";
  manualModels: string[];
  manualModelEntries: ManualModelEntry[];
  configured: boolean;
  credentialSource: "environment" | "credential_store" | "legacy_config" | "not_required" | "missing" | "oauth";
  local: boolean;
  enabled: boolean;
  explicit: boolean;
  protocol?: ProviderProtocol;
  auth?: "api_key" | "none" | "oauth";
  compat?: ProviderCompat;
  accountId?: string | null;
}
export interface ConnectionTemplate {
  name: string;
  label: string;
  adapter: string;
  defaultApiBase: string | null;
  apiKeyEnv: string | null;
  requiresApiBase: boolean;
  local: boolean;
}
export interface ConnectionRemoveResult {
  removed: boolean;
  connections: ConnectionInfo[];
  templates: ConnectionTemplate[];
  configPath: string;
  configRevision: string;
  credentialPath: string;
}
export interface ProviderTestResult {
  connectionId: string;
  status: "connected" | "ready" | "limited" | "error";
  ok: boolean;
  latencyMs: number;
  modelCount: number;
  error: string | null;
  /**
   * @minItems 3
   * @maxItems 7
   */
  stages:
    | [ProviderVerificationStage, ProviderVerificationStage, ProviderVerificationStage]
    | [ProviderVerificationStage, ProviderVerificationStage, ProviderVerificationStage, ProviderVerificationStage]
    | [
        ProviderVerificationStage,
        ProviderVerificationStage,
        ProviderVerificationStage,
        ProviderVerificationStage,
        ProviderVerificationStage
      ]
    | [
        ProviderVerificationStage,
        ProviderVerificationStage,
        ProviderVerificationStage,
        ProviderVerificationStage,
        ProviderVerificationStage,
        ProviderVerificationStage
      ]
    | [
        ProviderVerificationStage,
        ProviderVerificationStage,
        ProviderVerificationStage,
        ProviderVerificationStage,
        ProviderVerificationStage,
        ProviderVerificationStage,
        ProviderVerificationStage
      ];
}
export interface ProviderVerificationStage {
  id: "credential" | "catalog" | "model" | "stream" | "tool" | "continuation" | "reasoning" | "image";
  status: "passed" | "failed" | "skipped" | "not_run";
  detail: string;
  latencyMs: number | null;
  modelCount: number | null;
  modelId: string | null;
}
export interface ProviderDiscoverResult {
  models: CatalogModel[];
  error: string | null;
}
export interface CatalogModel {
  id: string;
  name: string;
  contextWindow: number;
  maxOutputTokens: number;
  supportedParameters: string[];
  reasoning: ReasoningCapabilities | null;
  /**
   * @minItems 1
   * @maxItems 2
   */
  inputModalities?: ["text" | "image"] | ["text" | "image", "text" | "image"] | null;
  toolCalling?: boolean | null;
}
export interface ReasoningCapabilities {
  supportedEfforts: string[];
  defaultEffort: string | null;
  defaultEnabled: boolean;
  mandatory: boolean;
  supportsSummary: boolean;
}
export interface ModelCatalogResult {
  connectionId: string;
  models: CatalogModel[];
  source: string;
  stale: boolean;
  error: string | null;
  refreshedAt: number | null;
}
export interface Project {
  id: string;
  canonicalPath: string;
  folderExists: boolean;
  displayName: string;
  trustState: TrustState;
  settings: JsonObject;
  createdAt: string;
  updatedAt: string;
  lastOpenedAt: string;
}
export interface SettingsSnapshot {
  configPath: string;
  configRevision: string;
  agents: JsonObject;
  userAgents: JsonObject;
  security: JsonObject;
  /**
   * Goal completion checking: goal.completionVerifier and goal.maxRejections.
   */
  goal?: {
    completionVerifier: "off" | "rule" | "reviewer";
    maxRejections: number;
  };
  permissionModeExplicit: boolean;
  userAccessPreset: ExecutionAccessPreset | null;
  projectAccessPreset: ExecutionAccessPreset | null;
  /**
   * The preset for new Sessions in the user's own file; null when it names none.
   */
  userDefaultPreset: string | null;
  /**
   * The preset for new Sessions in the project's file: empty for none, null when the user's choice counts.
   */
  projectDefaultPreset: string | null;
  /**
   * goal.completionVerifier in the user's own file; null when it is not set there.
   */
  userCompletionVerifier: ("off" | "rule" | "reviewer") | null;
  /**
   * goal.completionVerifier in the project's file; null when the user's choice counts.
   */
  projectCompletionVerifier: ("off" | "rule" | "reviewer") | null;
  resolvedDefaultSecurityProfile: ExecutionSecurityProfile;
  resolvedDefaultSecuritySource: "user" | "project" | "environment" | "user_legacy" | "project_legacy" | "built_in";
  /**
   * Security settings the project's config file asks for but cannot set: Full access (accessPreset), the sandbox off, or a default access less strict than the user's own (looserAccess).
   */
  ignoredProjectSecurity: ("accessPreset" | "sandbox" | "looserAccess")[];
  providers: SettingsProvider[];
  models: SettingsModel[];
}
/**
 * Immutable, resolved tool-security snapshot used by one Turn.
 */
export interface ExecutionSecurityProfile {
  accessPreset: ExecutionAccessPreset | null;
  permissionMode: ExecutionPermissionMode;
  commandSandbox: boolean;
  filesystemScope: "workspace" | "unrestricted";
  approvalPolicy: "on_request" | "never";
  /**
   * Ordered, immutable rules evaluated within the preset safety boundary.
   */
  permissionRules: ExecutionPermissionRule[];
}
/**
 * One immutable tool-permission rule captured for a Turn.
 */
export interface ExecutionPermissionRule {
  permission: string;
  pattern: string;
  action: "allow" | "ask" | "deny";
  /**
   * Present for a rule from the project's config file. Such a rule can only make a call stricter than the user's own rules decide; one that allows only makes an exception to the project's other rules.
   */
  source?: "user" | "project";
}
export interface SettingsProvider {
  id: string;
  name: string;
  label: string;
  configured: boolean;
  credentialSource: "environment" | "config" | "not_required" | "missing";
  apiBase: string | null;
  local: boolean;
}
export interface SettingsModel {
  id: string;
  contextWindow: number;
  maxOutputTokens: number;
  source: string;
}
export interface PresetListResult {
  presets: AgentPresetEntry[];
}
export interface AgentPresetEntry {
  id: string;
  trust: "system" | "user" | "project";
  name: string;
  description: string;
  tools: string[] | null;
  disallowedTools: string[] | null;
  broken: string | null;
}
export interface PresetCurrentResult {
  agentPreset: string | null;
}
export interface PresetSelectResult {
  agentPreset: string | null;
}
export interface SkillCatalogResult {
  skills: SkillInfo[];
  warnings: string[];
  catalogRevision: string;
  authoringSkillId: string | null;
}
export interface SkillInfo {
  id: string;
  name: string;
  description: string;
  allowedTools: string[];
  scope: "user" | "project" | "system";
  sourceRoot: "agents" | "deepcode" | "claude" | "system";
  source: string;
  location: string;
  originKind: "local" | "bundled" | "provider";
  originLabel: string;
  providerKind: "local" | "executor" | "orchestrator" | "custom";
  providerId: string;
  packageId: string;
  status: "active" | "shadowed" | "disabled" | "invalid";
  enabled: boolean;
  selectable: boolean;
  revision: string;
  byteSize: number;
  shadowedBy: string | null;
  error: string | null;
  displayName: string | null;
  shortDescription: string | null;
  iconSmall: string | null;
  iconLarge: string | null;
  brandColor: string | null;
  defaultPrompt: string | null;
  allowImplicitInvocation: boolean;
  configurableScopes: ConfigScope[];
  deletable: boolean;
}
export interface SkillDetail {
  id: string;
  name: string;
  description: string;
  allowedTools: string[];
  scope: "user" | "project" | "system";
  sourceRoot: "agents" | "deepcode" | "claude" | "system";
  source: string;
  location: string;
  originKind: "local" | "bundled" | "provider";
  originLabel: string;
  providerKind: "local" | "executor" | "orchestrator" | "custom";
  providerId: string;
  packageId: string;
  status: "active" | "shadowed" | "disabled" | "invalid";
  enabled: boolean;
  selectable: boolean;
  revision: string;
  byteSize: number;
  shadowedBy: string | null;
  error: string | null;
  displayName: string | null;
  shortDescription: string | null;
  iconSmall: string | null;
  iconLarge: string | null;
  brandColor: string | null;
  defaultPrompt: string | null;
  allowImplicitInvocation: boolean;
  configurableScopes: ConfigScope[];
  deletable: boolean;
  instructions: string;
  truncated: boolean;
}
export interface PluginCatalogResult {
  plugins: PluginInfo[];
  diagnostics: PluginDiagnostic[];
  revision: string;
}
export interface PluginInfo {
  id: string;
  name: string;
  version: string | null;
  description: string;
  status: "active" | "disabled" | "invalid";
  enabled: boolean;
  source: "linked-directory" | "downloaded";
  path: string;
  schema: "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json" | "claude-plugin" | "codex-plugin" | null;
  manifestPath: string;
  manifestRevision: string | null;
  components: PluginComponent[];
  diagnostics: PluginDiagnostic[];
  error: string | null;
  displayName: string;
  homepage: string | null;
  prompts: string[];
  skills: {
    name: string;
    description: string;
  }[];
  servers: {
    id: string;
    name: string;
    transport: "stdio" | "sse" | "streamableHttp";
    target: string;
    neededKeys: string[];
  }[];
  origin: {
    url: string;
    path: string;
    commit: string;
    catalogId: string | null;
  } | null;
}
export interface PluginComponent {
  kind: "skills" | "mcp" | "commands" | "agents" | "hooks" | "lsp" | "apps";
  status: "ready" | "unsupported" | "invalid";
  resource: string | null;
  itemCount: number | null;
  diagnostics: PluginDiagnostic[];
}
export interface PluginDiagnostic {
  code: string;
  severity: "warning" | "error";
  message: string;
  component: "skills" | "mcp" | "commands" | "agents" | "hooks" | "lsp" | "apps" | null;
  resource: string | null;
}
export interface PluginMarketResult {
  catalogs: {
    id: string;
    name: string;
    url: string;
    fetchedAt: number;
    removable: boolean;
    error: string | null;
  }[];
  entries: PluginMarketEntry[];
}
export interface PluginMarketEntry {
  catalogId: string;
  name: string;
  displayName: string;
  description: string;
  category: string | null;
  homepage: string | null;
  pluginId: string | null;
}
export interface PluginPreviewResult {
  preview: PluginPreview | null;
  catalogId: string | null;
}
export interface PluginPreview {
  id: string;
  change: "new" | "update" | "same";
  plugin: PluginInfo;
}
export interface PetListResult {
  pets: PetInfo[];
}
export interface PetInfo {
  id: string;
  name: string;
  description: string;
  source: "own" | "codex";
  mediaType: string | null;
  size: number;
  version: string;
  frame: {
    columns: number;
    rows: number;
  } | null;
  animations: {
    [k: string]: {
      frames: number[];
      fps: number;
    };
  };
  problem: string | null;
}
export interface PetReadResult {
  data: string;
  mediaType: string | null;
  version: string;
  next: number | null;
}
export interface PetUploadResult {
  uploadId: string;
}
export interface PetSaveResult {
  pet: PetInfo;
}
export interface HookCatalogResult {
  hooks: HookInfo[];
  warnings: string[];
  truncated: boolean;
  projectHooks: ProjectHooksApproval;
}
export interface HookInfo {
  eventName: string;
  matcher: string | null;
  command: string;
  timeoutSeconds: number;
  source: "user" | "project";
  sourcePath: string;
  displayOrder: number;
  statusMessage: string | null;
}
/**
 * Whether the project's own hooks run on the next Turn. status is none when the project declares no runnable hooks, approved when digest is the approved one, else unapproved (new or changed since approval).
 */
export interface ProjectHooksApproval {
  digest: string;
  approvedDigest: string | null;
  status: "none" | "approved" | "unapproved";
}
export interface McpInventory {
  servers: McpServerInfo[];
  userConfigPath: string;
  projectConfigPath: string | null;
}
export interface McpServerInfo {
  id: string;
  name: string;
  pluginId: string | null;
  policyKey: string | null;
  transport: "stdio" | "sse" | "streamableHttp";
  command: string | null;
  args: string[];
  cwd: string | null;
  url: string | null;
  auth: "oauth" | null;
  enabled: boolean;
  required: boolean;
  enabledTools: string[] | null;
  disabledTools: string[];
  startupTimeoutSeconds: number;
  toolTimeoutSeconds: number;
  approvalMode: "auto" | "prompt" | "writes" | "approve";
  description: string | null;
  envKeys: string[];
  forwardedEnvKeys: string[];
  requiredEnvKeys: string[];
  missingEnvKeys: string[];
  savedKeyNames: string[];
  credentialEnvKeys: string[];
  credentialEnv: {
    [k: string]: string;
  };
  headerKeys: string[];
  envHttpHeaders: {
    [k: string]: string;
  };
  envUrlParams: {
    [k: string]: string;
  };
  source: "user" | "project" | "plugin";
  configurationState: "configured" | "invalid" | "disabled" | "blocked" | "missing_credentials";
  configurationMessage: string;
  authState: "not_required" | "login_required" | "authorizing" | "authenticated";
  runtimeState: "stopped" | "connecting" | "deferred" | "tested" | "connected" | "failed";
  runtimeMessage: string;
  toolCount: number;
  resourceCount: number;
  promptCount: number;
  /**
   * What the server says differently from when it was first connected or last reviewed, as far as it fits the response. Kept until accepted with mcp/tool-changes/accept.
   */
  toolChanges: McpToolChange[];
  /**
   * How many changes there are, shown or not.
   */
  toolChangeCount: number;
  /**
   * Whether toolChanges holds every change and every text in full. When false a client cannot show everything and should not offer to accept; `deepcode mcp review` prints all of it.
   */
  toolChangesComplete: boolean;
  /**
   * Names exactly the changes that would be shown. Passed to mcp/tool-changes/accept so that what is accepted is what was shown. Null when there are none.
   */
  toolChangesToken: string | null;
}
/**
 * One thing an MCP server says differently from when it was first connected or last reviewed. Texts are bounded and written with hidden characters spelled out; when a text was cut it ends with an ellipsis and the server's toolChangesComplete is false.
 */
export interface McpToolChange {
  /**
   * The tool's name, or null for the server's instructions.
   */
  tool: string | null;
  /**
   * added: the server did not offer the tool before. Otherwise the parts that changed; hints are what the tool says about itself, such as being read-only, which decides whether a call asks first.
   */
  changes: ("added" | "description" | "schema" | "hints" | "instructions")[];
  /**
   * What the model is told now.
   */
  description: string;
  /**
   * What the model was told before, when that changed.
   */
  previousDescription: string | null;
  /**
   * The input schema now, when it changed or the tool is new.
   */
  schema: string | null;
  /**
   * The input schema before, when it changed.
   */
  previousSchema: string | null;
  /**
   * The hints that changed, or the ones a new tool states, in words.
   */
  hints: string | null;
  /**
   * The server has since gone back to what it said before for this item; the change is still shown until accepted.
   */
  reverted: boolean;
}
export interface McpPresetInventory {
  presets: McpPresetInfo[];
  source: string;
  sourceRevision: string;
}
export interface McpPresetInfo {
  id: string;
  displayName: string;
  category: string;
  description: string;
  docsUrl: string;
  transport: "stdio" | "sse" | "streamableHttp";
  auth: "oauth" | null;
  requires: string;
  note: string;
  requiredEnvironment: string[];
  missingEnvironment: string[];
  configured: boolean;
}
export interface McpProbeResult {
  serverId: string;
  name: string;
  ok: boolean;
  transport: "stdio" | "sse" | "streamableHttp";
  toolCount: number;
  resourceCount: number;
  promptCount: number;
  elapsedSeconds: number;
  error: string | null;
  needsLogin: boolean;
}
export interface McpOAuthFlow {
  flowId: string;
  serverId: string;
  name: string;
  status:
    "starting" | "authorization_required" | "connecting" | "authenticated" | "failed" | "cancelled" | "logged_out";
  authorizationUrl: string | null;
  expiresInSeconds: number;
  error: string | null;
}
export interface DiagnosticsSnapshot {
  appVersion: string;
  pythonVersion: string;
  pythonExecutable: string;
  platform: string;
  architecture: string;
  processId: number;
  databasePath: string;
  databaseSchemaVersion: number;
  databaseBytes: number;
  sessionStorePath: string;
  sessionCount: number;
  projectCount: number;
  threadCount: number;
  workflowCount: number;
  automationCount: number;
  userConfigPath: string;
  projectConfigPath: string | null;
  projectPath: string | null;
  projectTrust: TrustState | null;
  configError: string | null;
  checks: DiagnosticsCheck[];
}
export interface DiagnosticsCheck {
  id: string;
  label: string;
  status: "ok" | "warning" | "error";
  detail: string;
}
export interface Automation {
  id: string;
  projectId: string;
  threadId: string;
  name: string;
  currentRevisionId: string;
  prompt: string;
  status: AutomationStatus;
  scheduleKind: AutomationScheduleKind;
  intervalSeconds: number | null;
  nextRunAt: string | null;
  lastRunAt: string | null;
  createdAt: string;
  updatedAt: string;
}
export interface AutomationRun {
  id: string;
  automationId: string;
  revisionId: string;
  occurrenceId: string;
  threadId: string;
  goalId: string | null;
  turnId: string | null;
  trigger: AutomationTrigger;
  status: AutomationRunStatus;
  scheduledFor: string;
  detail: string;
  createdAt: string;
  updatedAt: string;
  startedAt: string | null;
  completedAt: string | null;
}
export interface Thread {
  id: string;
  projectId: string;
  parentThreadId: string | null;
  title: string;
  mode: ThreadMode;
  status: ThreadStatus;
  /**
   * A Turn waits to start and none is at work. The status is running already. Absent in events stored by older versions.
   */
  queued?: boolean;
  /**
   * The last run of its Automation stopped and needs someone. Absent in events stored by older versions.
   */
  blocked?: boolean;
  /**
   * The agent preset the Session was given, or null. Absent in events stored by older versions.
   */
  agentPreset?: string | null;
  model: string | null;
  connectionId: string | null;
  reasoningEffort: string | null;
  /**
   * Optional Session cap for future Turns. Null uses the model's published window.
   */
  contextWindow: number | null;
  /**
   * Session override. Null inherits the effective Settings default.
   */
  accessPresetOverride: ExecutionAccessPreset | null;
  workspacePath: string;
  worktreePath: string | null;
  createdAt: string;
  updatedAt: string;
  archivedAt: string | null;
}
export interface Turn {
  id: string;
  threadId: string;
  ordinal: number;
  prompt: string;
  /**
   * @maxItems 8
   */
  skillIds?:
    | []
    | [string]
    | [string, string]
    | [string, string, string]
    | [string, string, string, string]
    | [string, string, string, string, string]
    | [string, string, string, string, string, string]
    | [string, string, string, string, string, string, string]
    | [string, string, string, string, string, string, string, string];
  executionProfile?: ExecutionProfile | null;
  executionPermissionMode?: ExecutionPermissionMode | null;
  executionSecurityProfile?: ExecutionSecurityProfile | null;
  goalId?: string | null;
  status: TurnStatus;
  stopReason: string | null;
  errorCode: string | null;
  errorMessage: string | null;
  startedAt: string | null;
  completedAt: string | null;
}
export interface ExecutionProfile {
  connectionId: string;
  providerName: string;
  adapter: "openai_compat" | "anthropic";
  modelId: string;
  contextWindow: number;
  maxOutputTokens: number;
  maxTokens: number;
  temperature: number;
  reasoningEffort: string | null;
  configRevision: string;
  protocol?: ProviderProtocol;
  providerRevision?: string;
  /**
   * @minItems 1
   * @maxItems 2
   */
  inputModalities?: ["text" | "image"] | ["text" | "image", "text" | "image"];
  toolCalling?: boolean;
  reasoningSupported?: boolean;
}
export interface RewindPreview {
  turnCount: number;
  files: RewindFile[];
  unrecordedFiles: string[];
  incomplete: boolean;
  lastTurnId: string;
}
export interface RewindFile {
  path: string;
  effect: "revert" | "recreate" | "delete";
  note: "command" | "changed_since" | "not_ours" | null;
  revision: string;
}
export interface Rewind {
  rewindId: string;
  turnIds: string[];
  files: string[];
  keptFiles: string[];
}
export interface GoalResult {
  goal: Goal | null;
  outcome: GoalOutcome | null;
  /**
   * Whether the terminal Goal deciding Turn has finished and its usage is durably accounted.
   */
  executionSettled?: boolean;
  /**
   * The Goal's latest completion reviews, oldest first.
   *
   * @maxItems 20
   */
  reviews?:
    | []
    | [GoalReview]
    | [GoalReview, GoalReview]
    | [GoalReview, GoalReview, GoalReview]
    | [GoalReview, GoalReview, GoalReview, GoalReview]
    | [GoalReview, GoalReview, GoalReview, GoalReview, GoalReview]
    | [GoalReview, GoalReview, GoalReview, GoalReview, GoalReview, GoalReview]
    | [GoalReview, GoalReview, GoalReview, GoalReview, GoalReview, GoalReview, GoalReview]
    | [GoalReview, GoalReview, GoalReview, GoalReview, GoalReview, GoalReview, GoalReview, GoalReview]
    | [GoalReview, GoalReview, GoalReview, GoalReview, GoalReview, GoalReview, GoalReview, GoalReview, GoalReview]
    | [
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview
      ]
    | [
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview
      ]
    | [
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview
      ]
    | [
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview
      ]
    | [
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview
      ]
    | [
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview
      ]
    | [
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview
      ]
    | [
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview
      ]
    | [
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview
      ]
    | [
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview
      ]
    | [
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview
      ];
}
export interface Goal {
  id: string;
  threadId: string;
  objective: string;
  status: GoalStatus;
  tokenBudget: number | null;
  /**
   * Active time the Goal may use; null for no limit.
   */
  timeBudgetSeconds?: number | null;
  tokensUsed: number;
  timeUsedSeconds: number;
  /**
   * @maxItems 8
   */
  skillIds:
    | []
    | [string]
    | [string, string]
    | [string, string, string]
    | [string, string, string, string]
    | [string, string, string, string, string]
    | [string, string, string, string, string, string]
    | [string, string, string, string, string, string, string]
    | [string, string, string, string, string, string, string, string];
  /**
   * The checklist the user confirmed.
   *
   * @maxItems 12
   */
  checks:
    | []
    | [GoalCheck]
    | [GoalCheck, GoalCheck]
    | [GoalCheck, GoalCheck, GoalCheck]
    | [GoalCheck, GoalCheck, GoalCheck, GoalCheck]
    | [GoalCheck, GoalCheck, GoalCheck, GoalCheck, GoalCheck]
    | [GoalCheck, GoalCheck, GoalCheck, GoalCheck, GoalCheck, GoalCheck]
    | [GoalCheck, GoalCheck, GoalCheck, GoalCheck, GoalCheck, GoalCheck, GoalCheck]
    | [GoalCheck, GoalCheck, GoalCheck, GoalCheck, GoalCheck, GoalCheck, GoalCheck, GoalCheck]
    | [GoalCheck, GoalCheck, GoalCheck, GoalCheck, GoalCheck, GoalCheck, GoalCheck, GoalCheck, GoalCheck]
    | [GoalCheck, GoalCheck, GoalCheck, GoalCheck, GoalCheck, GoalCheck, GoalCheck, GoalCheck, GoalCheck, GoalCheck]
    | [
        GoalCheck,
        GoalCheck,
        GoalCheck,
        GoalCheck,
        GoalCheck,
        GoalCheck,
        GoalCheck,
        GoalCheck,
        GoalCheck,
        GoalCheck,
        GoalCheck
      ]
    | [
        GoalCheck,
        GoalCheck,
        GoalCheck,
        GoalCheck,
        GoalCheck,
        GoalCheck,
        GoalCheck,
        GoalCheck,
        GoalCheck,
        GoalCheck,
        GoalCheck,
        GoalCheck
      ];
  /**
   * A checklist the agent proposed; never run until the user confirms it.
   *
   * @maxItems 12
   */
  proposedChecks:
    | []
    | [GoalCheck]
    | [GoalCheck, GoalCheck]
    | [GoalCheck, GoalCheck, GoalCheck]
    | [GoalCheck, GoalCheck, GoalCheck, GoalCheck]
    | [GoalCheck, GoalCheck, GoalCheck, GoalCheck, GoalCheck]
    | [GoalCheck, GoalCheck, GoalCheck, GoalCheck, GoalCheck, GoalCheck]
    | [GoalCheck, GoalCheck, GoalCheck, GoalCheck, GoalCheck, GoalCheck, GoalCheck]
    | [GoalCheck, GoalCheck, GoalCheck, GoalCheck, GoalCheck, GoalCheck, GoalCheck, GoalCheck]
    | [GoalCheck, GoalCheck, GoalCheck, GoalCheck, GoalCheck, GoalCheck, GoalCheck, GoalCheck, GoalCheck]
    | [GoalCheck, GoalCheck, GoalCheck, GoalCheck, GoalCheck, GoalCheck, GoalCheck, GoalCheck, GoalCheck, GoalCheck]
    | [
        GoalCheck,
        GoalCheck,
        GoalCheck,
        GoalCheck,
        GoalCheck,
        GoalCheck,
        GoalCheck,
        GoalCheck,
        GoalCheck,
        GoalCheck,
        GoalCheck
      ]
    | [
        GoalCheck,
        GoalCheck,
        GoalCheck,
        GoalCheck,
        GoalCheck,
        GoalCheck,
        GoalCheck,
        GoalCheck,
        GoalCheck,
        GoalCheck,
        GoalCheck,
        GoalCheck
      ];
  createdAt: string;
  updatedAt: string;
}
export interface GoalCheck {
  requirement: string;
  /**
   * An argument list DeepCode runs in the workspace without a shell when the Goal is claimed complete; empty when the requirement is left to the reviewer.
   *
   * @maxItems 64
   */
  command: string[];
}
export interface GoalOutcome {
  status: "complete" | "blocked";
  reason: string;
  /**
   * Why the runtime stopped the Goal: the failed Turn's stop reason, or a stop of the Goal's own. Null or absent for any other outcome.
   */
  reasonCode?: string | null;
  source: "user" | "agent" | "runtime" | "migration";
  decidedByTurnId: string | null;
  decidedAt: string;
  /**
   * @maxItems 12
   */
  evidenceRefs:
    | []
    | [GoalEvidenceRef]
    | [GoalEvidenceRef, GoalEvidenceRef]
    | [GoalEvidenceRef, GoalEvidenceRef, GoalEvidenceRef]
    | [GoalEvidenceRef, GoalEvidenceRef, GoalEvidenceRef, GoalEvidenceRef]
    | [GoalEvidenceRef, GoalEvidenceRef, GoalEvidenceRef, GoalEvidenceRef, GoalEvidenceRef]
    | [GoalEvidenceRef, GoalEvidenceRef, GoalEvidenceRef, GoalEvidenceRef, GoalEvidenceRef, GoalEvidenceRef]
    | [
        GoalEvidenceRef,
        GoalEvidenceRef,
        GoalEvidenceRef,
        GoalEvidenceRef,
        GoalEvidenceRef,
        GoalEvidenceRef,
        GoalEvidenceRef
      ]
    | [
        GoalEvidenceRef,
        GoalEvidenceRef,
        GoalEvidenceRef,
        GoalEvidenceRef,
        GoalEvidenceRef,
        GoalEvidenceRef,
        GoalEvidenceRef,
        GoalEvidenceRef
      ]
    | [
        GoalEvidenceRef,
        GoalEvidenceRef,
        GoalEvidenceRef,
        GoalEvidenceRef,
        GoalEvidenceRef,
        GoalEvidenceRef,
        GoalEvidenceRef,
        GoalEvidenceRef,
        GoalEvidenceRef
      ]
    | [
        GoalEvidenceRef,
        GoalEvidenceRef,
        GoalEvidenceRef,
        GoalEvidenceRef,
        GoalEvidenceRef,
        GoalEvidenceRef,
        GoalEvidenceRef,
        GoalEvidenceRef,
        GoalEvidenceRef,
        GoalEvidenceRef
      ]
    | [
        GoalEvidenceRef,
        GoalEvidenceRef,
        GoalEvidenceRef,
        GoalEvidenceRef,
        GoalEvidenceRef,
        GoalEvidenceRef,
        GoalEvidenceRef,
        GoalEvidenceRef,
        GoalEvidenceRef,
        GoalEvidenceRef,
        GoalEvidenceRef
      ]
    | [
        GoalEvidenceRef,
        GoalEvidenceRef,
        GoalEvidenceRef,
        GoalEvidenceRef,
        GoalEvidenceRef,
        GoalEvidenceRef,
        GoalEvidenceRef,
        GoalEvidenceRef,
        GoalEvidenceRef,
        GoalEvidenceRef,
        GoalEvidenceRef,
        GoalEvidenceRef
      ];
}
export interface GoalEvidenceRef {
  itemId: string;
  turnId: string;
  kind: ItemKind;
  status: ItemStatus;
  summary: string;
}
/**
 * One check of a completion claim, kept in the Goal's history.
 */
export interface GoalReview {
  goalId: string;
  turnId: string;
  recordedAt: string;
  /**
   * The step that reached the result.
   */
  stage: "rule" | "checks" | "reviewer" | "error" | "other";
  result: "passed" | "rejected" | "impossible" | "unavailable";
  /**
   * How the review evidence bears on the completion report. Older reviews may omit this field.
   */
  faithfulness?: "supported" | "unsupported" | "contradicted" | "unassessed";
  justification: string;
  summary: string;
  requirements: GoalReviewRequirement[];
  checks: GoalReviewCheck[];
  checked: string[];
  tokens: number;
}
export interface GoalReviewRequirement {
  requirement: string;
  finding: "proved" | "contradicted" | "incomplete" | "weak" | "missing";
  evidence: string;
}
export interface GoalReviewCheck {
  requirement: string;
  command: string[];
  exitCode: number | null;
  problem: string;
  seconds: number;
  output: string;
}
export interface GoalContinueResult {
  goal: Goal;
  disposition: "started" | "alreadyRunning";
  turnId: string;
  outcome: GoalOutcome | null;
  /**
   * The Goal's latest completion reviews, oldest first.
   *
   * @maxItems 20
   */
  reviews?:
    | []
    | [GoalReview]
    | [GoalReview, GoalReview]
    | [GoalReview, GoalReview, GoalReview]
    | [GoalReview, GoalReview, GoalReview, GoalReview]
    | [GoalReview, GoalReview, GoalReview, GoalReview, GoalReview]
    | [GoalReview, GoalReview, GoalReview, GoalReview, GoalReview, GoalReview]
    | [GoalReview, GoalReview, GoalReview, GoalReview, GoalReview, GoalReview, GoalReview]
    | [GoalReview, GoalReview, GoalReview, GoalReview, GoalReview, GoalReview, GoalReview, GoalReview]
    | [GoalReview, GoalReview, GoalReview, GoalReview, GoalReview, GoalReview, GoalReview, GoalReview, GoalReview]
    | [
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview
      ]
    | [
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview
      ]
    | [
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview
      ]
    | [
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview
      ]
    | [
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview
      ]
    | [
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview
      ]
    | [
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview
      ]
    | [
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview
      ]
    | [
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview
      ]
    | [
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview
      ]
    | [
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview,
        GoalReview
      ];
}
export interface TurnSnapshotResult {
  turn: Turn;
  items: Item[];
  approvals: Approval[];
}
export interface Item {
  id: string;
  threadId: string;
  turnId: string;
  ordinal: number;
  kind: ItemKind;
  status: ItemStatus;
  summary: string;
  payload: JsonObject;
  createdAt: string;
  updatedAt: string;
}
export interface Approval {
  id: string;
  threadId: string;
  turnId: string;
  itemId: string;
  category: "command" | "file_write" | "network" | "external_tool" | "destructive";
  status: ApprovalStatus;
  request: JsonObject;
  decision: JsonObject | null;
  requestedAt: string;
  resolvedAt: string | null;
}
export interface TurnSteerResult {
  deliveryState?: "accepted";
  messageId: string;
  delivery: "current_turn";
  duplicate: boolean;
  turn: Turn;
}
export interface WorkflowSnapshotResult {
  workflow: WorkflowRun;
  turn: Turn;
  items: Item[];
  artifacts: Artifact[];
}
export interface WorkflowRun {
  id: string;
  threadId: string;
  turnId: string;
  kind: "paper2code";
  status: WorkflowStatus;
  input: JsonObject;
  result: JsonObject;
  attempt: number;
  retryOf: string | null;
  currentStage: string | null;
  progressCurrent: number;
  progressTotal: number | null;
  checkpoint: JsonObject;
  createdAt: string;
  updatedAt: string;
  startedAt: string | null;
  completedAt: string | null;
  errorCode: string | null;
  errorMessage: string | null;
}
export interface Artifact {
  id: string;
  threadId: string;
  turnId: string | null;
  workflowRunId: string | null;
  kind: string;
  name: string;
  mediaType: string;
  storagePath: string;
  byteSize: number | null;
  metadata: JsonObject;
  createdAt: string;
}
export interface ApprovalListResult {
  approvals: Approval[];
}
export interface Event {
  eventId: string;
  sequence: number;
  type: string;
  threadId: string;
  turnId: string | null;
  itemId: string | null;
  timestamp: string;
  payload: JsonObject;
}
export interface FileEntry {
  path: string;
  name: string;
  kind: "file" | "directory" | "symlink";
  size: number | null;
  modifiedAt: string | null;
  hidden: boolean;
}
export interface FileContent {
  path: string;
  content: string;
  byteSize: number;
  sha256: string | null;
  lineCount: number;
  truncated: boolean;
}
export interface GitStatus {
  repositoryRoot: string;
  branch: string | null;
  upstream: string | null;
  ahead: number;
  behind: number;
  detached: boolean;
  entries: GitStatusEntry[];
}
export interface GitStatusEntry {
  path: string;
  originalPath: string | null;
  indexStatus: string;
  worktreeStatus: string;
  kind: string;
}
export interface FileDiff {
  path: string;
  originalPath: string | null;
  status: string;
  binary: boolean;
  additions: number;
  deletions: number;
  revision: string;
  hunks: DiffHunk[];
}
export interface DiffHunk {
  oldStart: number;
  oldLines: number;
  newStart: number;
  newLines: number;
  heading: string;
  lines: DiffLine[];
}
export interface DiffLine {
  kind: "context" | "addition" | "deletion" | "meta";
  text: string;
  oldLine: number | null;
  newLine: number | null;
}
export interface WorktreeResult {
  thread: Thread;
  path: string;
  branch: string;
  disposition: "created" | "reclaimed" | "kept" | "cleaned";
  dirty: boolean;
}
export interface TerminalListResult {
  terminals: {
    terminal: TerminalInfo;
    exited: boolean;
    exitCode: number | null;
  }[];
}
export interface TerminalInfo {
  terminalId: string;
  threadId: string;
  pid: number;
  columns: number;
  rows: number;
  workspacePath: string;
}
export interface TerminalReadResult {
  threadId: string;
  terminalId: string;
  data: string;
  offset: number;
  nextOffset: number;
  availableFrom: number;
  headOffset: number;
  hasMore: boolean;
  truncated: boolean;
  exited: boolean;
  exitCode: number | null;
}
export interface TestCommand {
  id: string;
  label: string;
  argv: string[];
}
export interface TurnInputReadResult {
  item: Item | null;
}
export interface ThreadExecutionReadResult {
  executionProfile: ExecutionProfile;
  securityProfile: ExecutionSecurityProfile;
}
export interface TurnListResult {
  turns: Turn[];
  hasMore: boolean;
}
export interface ModelReasoningResult {
  reasoning: ReasoningCapabilities | null;
}
export interface ProviderLoginFlow {
  flowId: string;
  connectionId: string;
  provider: "openrouter";
  status: "starting" | "pending" | "exchanging" | "authenticated" | "cancelled" | "expired" | "failed";
  authorizationUrl: string | null;
  expiresInSeconds: number;
  error: string | null;
  accountId: string | null;
  refreshSupported: false;
}
export interface ProviderLogoutResult {
  disconnected: boolean;
  remoteRevoked: false;
  manageUrl: string;
}
export interface DictationStatusResult {
  available: boolean;
  model: string | null;
  maxAudioSeconds: number | null;
}
export interface DictationTranscribeResult {
  text: string;
  model: string;
}
export interface Notifications {
  "thread.updated": Event;
  "thread.deleted": {
    threadId: string;
  };
  "turn.started": Event;
  "turn.updated": Event;
  "turn.completed": Event;
  "turn.recovered": Event;
  "item.created": Event;
  "item.delta": ItemDelta;
  "item.updated": Event;
  "approval.requested": Event;
  "approval.resolved": Event;
  "process.started": {
    threadId: string;
    turnId?: string | null;
    process: ProcessInfo;
  };
  "process.output": {
    threadId: string;
    turnId?: string | null;
    pid: string;
    chunk: string;
  };
  "process.updated": {
    threadId: string;
    turnId?: string | null;
    process: ProcessInfo;
  };
  "process.exited": {
    threadId: string;
    turnId?: string | null;
    process: ProcessInfo;
  };
  "workflow.started": Event;
  "workflow.updated": Event;
  "workflow.interaction_requested": Event;
  "workflow.completed": Event;
  "artifact.created": Event;
  "automation.updated": Event;
  "goal.updated": Event;
  "turn.plan.updated": TurnPlanUpdatedEvent;
  "terminal.output": {
    offset?: number;
    nextOffset?: number;
    terminalId: string;
    threadId: string;
    data: string;
  };
  "terminal.exit": {
    nextOffset?: number;
    terminalId: string;
    threadId: string;
    exitCode: number | null;
  };
  "skills.changed": {
    projectId: string;
  };
  "plugins.changed": {};
  "settings.changed": {
    configRevision: string;
  };
  "projects.changed": {};
  "mcp.changed": {};
  "server.warning": {
    code: string;
    dropped: number;
    replayRequired: true;
  };
}
/**
 * Streamed text of an in-progress item, sent live and never stored. Offsets count UTF-8 bytes of the channel's text; a gap is filled by turn/read.
 */
export interface ItemDelta {
  threadId: string;
  turnId: string;
  itemId: string;
  channel: "text" | "summary" | "provider_trace";
  offset: number;
  nextOffset: number;
  delta: string;
}
export interface TurnPlan {
  explanation: string | null;
  steps: TurnPlanStep[];
}
export interface TurnPlanStep {
  step: string;
  status: PlanStepStatus;
}
