import {
  ArrowUp,
  Check,
  ChevronDown,
  Mic,
  Paperclip,
  Plus,
  Sparkles,
  Square,
  Target,
  X,
} from "lucide-react";
import {
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
} from "react";

import type {
  ExecutionAccessPreset,
  Goal,
  GoalCheck,
  GoalOutcome,
  GoalReview,
  Project,
  SettingsSnapshot,
  Thread,
  Turn,
} from "../../generated/app-server";
import type { GoalDefinitionInput } from "../../app/useWorkspaceController";
import type { InteractiveDelivery } from "../../app/interactiveTurnRouter";
import { useComposerBehavior } from "../../app/composerBehavior";
import { useEscapeLayer } from "../../app/escapeLayer";
import { useTranslation } from "react-i18next";
import {
  ACCESS_PRESET_OPTIONS,
  settingsDefaultAccessLabel,
  settingsProductAccessPreset,
  turnExecutionAccessLabel,
  turnExecutionAccessState,
} from "../../app/accessPreset";
import type { ClientRuntime } from "../../rpc/contracts";
import { Dialog } from "../../components/Dialog";
import { PresetPicker } from "../presets/PresetPicker";
import { usePresetCatalog } from "../presets/usePresetCatalog";
import { useSkillCatalog } from "../skills/useSkillCatalog";
import { GoalRail, type GoalRailHandle } from "../goal/GoalRail";
import { skillOriginLabel } from "../extensions/skillPresentation";
import {
  matchingCommands,
  parseComposerCommand,
  type ComposerCommand,
} from "./commands";
import styles from "./Composer.module.css";
import { attachmentErrorText } from "./attachmentErrorText";
import { useDictation } from "./useDictation";
import { usePromptDraft } from "./usePromptDraft";
import { ModelPicker } from "./ModelPicker";

interface ComposerProps {
  editable: boolean;
  canExecute: boolean;
  busy: boolean;
  /** True once this thread has any Turn — the agent preset is then fixed. */
  conversationStarted: boolean;
  executingTurn: Turn | null;
  queuedTurns: readonly Turn[];
  runtime: ClientRuntime;
  project: Project | null;
  thread: Thread | null;
  settings: SettingsSnapshot | null;
  goal: Goal | null;
  goalOutcome: GoalOutcome | null;
  goalReviews?: readonly GoalReview[];
  goalTurns: readonly Turn[];
  disabledReason: string | null;
  onModelChange(
    connectionId: string | null,
    model: string | null,
    reasoningEffort: string | null,
    contextWindow: number | null,
  ): void;
  onAccessPresetChange(preset: ExecutionAccessPreset | null): Promise<boolean>;
  onSetGoal(input: GoalDefinitionInput): Promise<boolean>;
  onPauseGoal(): Promise<void>;
  onResumeGoal(): Promise<void>;
  onContinueGoal(): Promise<void>;
  onClearGoal(): Promise<void>;
  onConfirmGoalChecks?(checks: GoalCheck[]): Promise<void>;
  onDismissGoalChecks?(): Promise<void>;
  onSelectGoalEvidence(itemId: string): void;
  onPickContextFiles(): Promise<string[]>;
  onCommand(command: ComposerCommand): Promise<boolean>;
  onSend(
    prompt: string,
    skillIds?: string[],
  ): Promise<InteractiveDelivery | null>;
  onQueue(prompt: string, skillIds?: string[]): Promise<boolean>;
  onInterrupt(): void;
  launchIntent: ComposerLaunchIntent | null;
  onLaunchIntentConsumed(): void;
}

export interface ComposerLaunchIntent {
  threadId: string;
  prompt: string;
  skillIds: string[];
}

export function Composer({
  editable,
  canExecute,
  busy,
  conversationStarted,
  executingTurn,
  queuedTurns,
  runtime,
  project,
  thread,
  settings,
  goal,
  goalOutcome,
  goalReviews,
  goalTurns,
  disabledReason,
  onModelChange,
  onAccessPresetChange,
  onSetGoal,
  onPauseGoal,
  onResumeGoal,
  onContinueGoal,
  onClearGoal,
  onConfirmGoalChecks,
  onDismissGoalChecks,
  onSelectGoalEvidence,
  onPickContextFiles,
  onCommand,
  onSend,
  onQueue,
  onInterrupt,
  launchIntent,
  onLaunchIntentConsumed,
}: ComposerProps) {
  const active = executingTurn !== null;
  const { busyEnter } = useComposerBehavior();
  const { t } = useTranslation();
  const initialLaunch =
    launchIntent && launchIntent.threadId === thread?.id ? launchIntent : null;
  const {
    prompt,
    setPrompt,
    record,
    browse,
    browsingHistory,
    attachments,
    addAttachments,
    removeAttachment,
    clearAttachments,
  } = usePromptDraft(
    thread?.id ?? "unselected",
    initialLaunch?.prompt,
  );
  const regionRef = useRef<HTMLElement | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const caretRef = useRef<number | null>(null);
  const [contextError, setContextError] = useState<string | null>(null);
  const [commandError, setCommandError] = useState<string | null>(null);
  const [skillPickerOpen, setSkillPickerOpen] = useState(false);
  const [addMenuOpen, setAddMenuOpen] = useState(false);
  const addRef = useRef<HTMLDivElement | null>(null);
  const addButtonRef = useRef<HTMLButtonElement | null>(null);
  const goalRailRef = useRef<GoalRailHandle | null>(null);
  const [skillQuery, setSkillQuery] = useState("");
  const [selectedSkillIds, setSelectedSkillIds] = useState<string[]>(() =>
    initialLaunch?.skillIds ?? [],
  );
  const [deliveryNotice, setDeliveryNotice] = useState<string | null>(null);
  // The Skill picker is a non-modal list beside the prompt (typing $name
  // still works while it is open), so it does not trap focus; Escape closes it.
  useEscapeLayer(() => setSkillPickerOpen(false), skillPickerOpen && !active);
  const dictation = useDictation({
    runtime,
    onTranscript: insertDictation,
  });
  const skillCatalog = useSkillCatalog(runtime, project?.id ?? null);
  const presetCatalog = usePresetCatalog(
    runtime,
    project?.id ?? null,
    thread?.id ?? null,
  );
  const availableSkills = useMemo(() => {
    const query = skillQuery.trim().toLocaleLowerCase();
    return skillCatalog.activeSkills.filter(
      (skill) =>
        !query ||
        skill.name.toLocaleLowerCase().includes(query) ||
        skill.description.toLocaleLowerCase().includes(query) ||
        skill.displayName?.toLocaleLowerCase().includes(query) ||
        skill.shortDescription?.toLocaleLowerCase().includes(query),
    );
  }, [skillCatalog.activeSkills, skillQuery]);
  const selectedSkills = useMemo(() => {
    if (active) return [];
    const byId = new Map(skillCatalog.skills.map((skill) => [skill.id, skill]));
    return selectedSkillIds.flatMap((skillId) => {
      const skill = byId.get(skillId);
      return skill ? [skill] : [];
    });
  }, [active, selectedSkillIds, skillCatalog.skills]);
  const accessPresetOverride = thread?.accessPresetOverride ?? null;
  const effectiveProductAccess =
    accessPresetOverride ?? settingsProductAccessPreset(settings);
  const defaultAccessLabel = settingsDefaultAccessLabel(settings, t);
  const executingAccessLabel = executingTurn
    ? turnExecutionAccessLabel(executingTurn, t)
    : null;
  const executingAccessState = executingTurn
    ? turnExecutionAccessState(executingTurn)
    : null;
  const queuedAccessLabels = [
    ...new Set(queuedTurns.map((turn) => turnExecutionAccessLabel(turn, t))),
  ];
  const queuedAccessStates = queuedTurns.map(turnExecutionAccessState);
  const queuedAccessState = queuedAccessStates.includes("full_access")
    ? "full_access"
    : new Set(queuedAccessStates).size === 1
      ? queuedAccessStates[0]
      : "mixed";
  // What the work already sent runs with, shown when the next message would
  // run with something else.
  const frozenAccessDiffers = [
    ...(executingTurn ? [executingAccessState] : []),
    ...queuedAccessStates,
  ].some((state) => state !== effectiveProductAccess);

  useEffect(() => {
    const textarea = textareaRef.current;
    if (!textarea) return;
    // The height itself is CSS now (`field-sizing: content` plus the
    // textarea's min/max-height in Composer.module.css), so nothing here
    // forces a layout just to measure scrollHeight on every keystroke.
    // A dictated transcript is inserted mid-text, so the caret has to be put
    // back where the text ended instead of jumping to the end of the draft.
    const caret = caretRef.current;
    if (caret !== null) {
      caretRef.current = null;
      textarea.setSelectionRange(caret, caret);
    }
  }, [prompt]);

  // The composer floats over the bottom of the conversation, and grows with
  // the Goal rail, the active Turn's controls and the draft. What sits just
  // above it (the Latest button, plan progress, the conversation's last
  // lines) reads its height from --composer-clearance.
  useLayoutEffect(() => {
    const region = regionRef.current;
    const host = region?.parentElement;
    if (!region || !host || typeof ResizeObserver === "undefined") return;
    const update = () => {
      const top = (region.firstElementChild ?? region).getBoundingClientRect().top;
      const clearance = region.getBoundingClientRect().bottom - top;
      host.style.setProperty("--composer-clearance", `${Math.round(clearance)}px`);
    };
    update();
    const observer = new ResizeObserver(update);
    observer.observe(region);
    return () => {
      observer.disconnect();
      host.style.removeProperty("--composer-clearance");
    };
  }, []);

  useEffect(() => {
    if (!initialLaunch) return;
    textareaRef.current?.focus();
    onLaunchIntentConsumed();
  }, [initialLaunch, onLaunchIntentConsumed]);

  /**
   * Insert a transcript at the caret.
   *
   * Function declaration (not a const) because `useDictation` is constructed
   * above it and only calls back after the user speaks.
   */
  function insertDictation(text: string): void {
    const textarea = textareaRef.current;
    const start = textarea ? textarea.selectionStart : prompt.length;
    const end = textarea ? textarea.selectionEnd : prompt.length;
    const before = prompt.slice(0, start);
    const after = prompt.slice(end);
    const separator = before && !/\s$/.test(before) ? " " : "";
    const insertion = `${separator}${text}`;
    setPrompt(`${before}${insertion}${after}`);
    caretRef.current = start + insertion.length;
    setCommandError(null);
    setDeliveryNotice(null);
    textarea?.focus();
  }

  const submit = async () => {
    const value = prompt.trim();
    if (!value || !canExecute || busy) return;
    const parsed = parseComposerCommand(value, t);
    if (parsed) {
      if (!parsed.ok) {
        setCommandError(parsed.message);
        return;
      }
      record(value);
      if (!(await onCommand(parsed.command))) return;
      setPrompt("");
      setCommandError(null);
      return;
    }
    record(value);
    const executionPrompt = withContextFiles(
      value,
      attachments,
      thread?.workspacePath,
    );
    const selectable = new Set(skillCatalog.activeSkills.map((skill) => skill.id));
    const selectedIds = selectedSkillIds.filter((skillId) =>
      selectable.has(skillId),
    );
    const delivery = await onSend(executionPrompt, selectedIds);
    if (!delivery) return;
    // A Turn that started shows itself in the conversation.
    setDeliveryNotice(
      delivery === "steered"
        ? t("composer.notice.steered", "Update delivered to the active Turn.")
        : delivery === "queued"
          ? t("composer.notice.queued", "Queued for the next Turn.")
          : null,
    );
    setPrompt("");
    clearAttachments();
    if (delivery !== "steered") setSelectedSkillIds([]);
    setSkillPickerOpen(false);
  };

  const submitQueued = async () => {
    const value = prompt.trim();
    if (!value || !canExecute || busy) return;
    if (parseComposerCommand(value, t)) {
      await submit();
      return;
    }
    const executionPrompt = withContextFiles(
      value,
      attachments,
      thread?.workspacePath,
    );
    const selectable = new Set(skillCatalog.activeSkills.map((skill) => skill.id));
    const selectedIds = selectedSkillIds.filter((skillId) =>
      selectable.has(skillId),
    );
    if (!(await onQueue(executionPrompt, selectedIds))) return;
    record(value);
    setDeliveryNotice(t("composer.notice.queued", "Queued for the next Turn."));
    setPrompt("");
    clearAttachments();
    setSelectedSkillIds([]);
    setSkillPickerOpen(false);
  };
  const commandSuggestions = matchingCommands(prompt);
  // Under the box only when there is something to say.
  const status =
    commandError ?? contextError ?? dictation.error ?? deliveryNotice;
  const dictationStatus = dictation.recording
    ? t("composer.dictation.recording", "Recording {{seconds}}s · stop to transcribe", {
        seconds: dictation.elapsedSeconds,
      })
    : dictation.transcribing
      ? t("composer.dictation.transcribing", "Transcribing…")
      : null;

  const pickContextFiles = async () => {
    setContextError(null);
    try {
      const selected = await onPickContextFiles();
      const workspace = thread?.workspacePath;
      const accepted = workspace
        ? selected.filter((path) => isInsideWorkspace(path, workspace))
        : [];
      if (accepted.length !== selected.length) {
        setContextError(
          t(
            "composer.attachOutsideWorkspace",
            "Only files inside this Session workspace can be attached.",
          ),
        );
      }
      addAttachments(accepted);
    } catch (error) {
      setContextError(attachmentErrorText(error, t));
    }
  };

  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Escape" && dictation.recording) {
      event.preventDefault();
      dictation.cancel();
      return;
    }
    if (
      event.key === "Enter" &&
      !event.shiftKey &&
      !event.nativeEvent.isComposing
    ) {
      event.preventDefault();
      // While a Turn runs, plain Enter follows the busy-Enter preference
      // (steer or queue); Cmd/Ctrl+Enter always performs the other verb.
      const inverted = event.metaKey || event.ctrlKey;
      const queues = active && (busyEnter === "queue") !== inverted;
      if (queues) {
        void submitQueued();
      } else {
        void submit();
      }
      return;
    }
    if (
      event.key === "ArrowUp" &&
      (!prompt || browsingHistory) &&
      !event.shiftKey &&
      !event.metaKey &&
      !event.ctrlKey
    ) {
      event.preventDefault();
      browse("older");
    } else if (
      event.key === "ArrowDown" &&
      browsingHistory &&
      !event.shiftKey &&
      !event.metaKey &&
      !event.ctrlKey
    ) {
      browse("newer");
    }
  };

  return (
    <footer className={styles.region} ref={regionRef}>
      <GoalRail
        ref={goalRailRef}
        openerRef={addButtonRef}
        goal={goal}
        outcome={goalOutcome}
        reviews={goalReviews}
        turns={goalTurns}
        enabled={canExecute}
        busy={busy}
        skills={skillCatalog.activeSkills}
        onSet={onSetGoal}
        onPause={onPauseGoal}
        onResume={onResumeGoal}
        onContinue={onContinueGoal}
        onClear={onClearGoal}
        onConfirmChecks={onConfirmGoalChecks}
        onDismissChecks={onDismissGoalChecks}
        onSelectEvidence={onSelectGoalEvidence}
      />
      <div className={styles.composer}>
        <label className={styles.promptLabel} htmlFor="turn-prompt">
          {t("composer.taskInstruction", "Task instruction")}
        </label>
        <textarea
          ref={textareaRef}
          id="turn-prompt"
          value={prompt}
          onChange={(event) => {
            setPrompt(event.target.value);
            setCommandError(null);
            setDeliveryNotice(null);
          }}
          onKeyDown={onKeyDown}
          placeholder={
            active
              ? t(
                  "composer.placeholder.active",
                  "Send guidance or corrections to the active Turn…",
                )
              : t(
                  "composer.placeholder.idle",
                  "Ask DeepCode to build, inspect, or verify…",
                )
          }
          rows={1}
          disabled={!editable}
        />
        {commandSuggestions.length ? (
          <div
            className={styles.commandMenu}
            role="listbox"
            aria-label={t("composer.commands", "Commands")}
          >
            {commandSuggestions.map((command) => (
              <button
                type="button"
                role="option"
                aria-selected={false}
                key={command.name}
                onMouseDown={(event) => event.preventDefault()}
                onClick={() => {
                  setPrompt(command.usage);
                  textareaRef.current?.focus();
                }}
              >
                <code>/{command.name}</code>
                <span>
                  {t(`composer.command.${command.name}`, command.description)}
                </span>
              </button>
            ))}
          </div>
        ) : null}
        {skillPickerOpen && !active ? (
          <section
            className={styles.skillMenu}
            aria-label={t("composer.skills.select", "Select Skills")}
          >
            <header>
              <div>
                <strong>{t("composer.skills.title", "Skills for this turn")}</strong>
                <span>
                  {t(
                    "composer.skills.hint",
                    "Choose up to 8. You can also type $name.",
                  )}
                </span>
              </div>
              <button
                type="button"
                onClick={() => setSkillPickerOpen(false)}
                aria-label={t("composer.skills.close", "Close Skill picker")}
              >
                <X size={14} />
              </button>
            </header>
            <input
              value={skillQuery}
              onChange={(event) => setSkillQuery(event.target.value)}
              placeholder={t("composer.skills.filter", "Filter Skills")}
              aria-label={t("composer.skills.filter", "Filter Skills")}
              autoFocus
            />
            <div className={styles.skillOptions} role="listbox" aria-multiselectable>
              {availableSkills.length ? (
                availableSkills.map((skill) => {
                  const selected = selectedSkillIds.includes(skill.id);
                  return (
                    <button
                      type="button"
                      role="option"
                      aria-selected={selected}
                      key={skill.id}
                      onClick={() =>
                        setSelectedSkillIds((current) => {
                          const selectable = new Set(
                            skillCatalog.activeSkills.map((entry) => entry.id),
                          );
                          const valid = current.filter((skillId) =>
                            selectable.has(skillId),
                          );
                          return selected
                            ? valid.filter((skillId) => skillId !== skill.id)
                            : valid.length < 8
                              ? [...valid, skill.id]
                              : valid;
                        })
                      }
                    >
                      <span className={styles.skillCheck}>
                        {selected ? <Check size={12} /> : null}
                      </span>
                      <span>
                        <strong>{skill.displayName ?? skill.name}</strong>
                        <small>
                          {skill.shortDescription ?? skill.description}
                        </small>
                      </span>
                      <em>{skillOriginLabel(skill, t)}</em>
                    </button>
                  );
                })
              ) : (
                <p>
                  {skillCatalog.loading
                    ? t("composer.skills.loading", "Loading Skills…")
                    : skillCatalog.error ??
                      t("composer.skills.noMatches", "No matching Skills.")}
                </p>
              )}
            </div>
          </section>
        ) : null}
        {selectedSkills.length ? (
          <div
            className={styles.skills}
            aria-label={t("composer.skills.selected", "Selected Skills")}
          >
            {selectedSkills.map((skill) => (
              <span
                key={skill.id}
                title={skill.shortDescription ?? skill.description}
              >
                <Sparkles size={12} />
                {skill.displayName ?? skill.name}
                <button
                  type="button"
                  onClick={() =>
                    setSelectedSkillIds((current) =>
                      current.filter((skillId) => skillId !== skill.id),
                    )
                  }
                  aria-label={t("composer.remove", "Remove {{name}}", {
                    name: skill.name,
                  })}
                >
                  <X size={12} />
                </button>
              </span>
            ))}
          </div>
        ) : null}
        {attachments.length ? (
          <div
            className={styles.attachments}
            aria-label={t("composer.attachments", "Attached context files")}
          >
            {attachments.map((path) => (
              <span key={path} title={path}>
                <Paperclip size={12} />
                {fileName(path)}
                <button
                  type="button"
                  onClick={() => removeAttachment(path)}
                  aria-label={t("composer.remove", "Remove {{name}}", {
                    name: fileName(path),
                  })}
                >
                  <X size={12} />
                </button>
              </span>
            ))}
          </div>
        ) : null}
        {frozenAccessDiffers ? (
          <div
            className={styles.accessStatusRail}
            aria-label={t("composer.access.frozen", "Frozen Turn access")}
          >
            <div className={styles.accessStatuses}>
              {executingTurn && executingAccessLabel ? (
                <span
                  className={styles.accessStatus}
                  data-access={executingAccessState}
                  aria-label={t(
                    "composer.access.current",
                    "Current Turn access: {{access}}",
                    { access: executingAccessLabel },
                  )}
                >
                  <strong>{t("composer.access.currentTurn", "Current Turn")}</strong>
                  <i aria-hidden="true">·</i>
                  {executingAccessLabel}
                </span>
              ) : null}
              {queuedTurns.length ? (
                <span
                  className={styles.accessStatus}
                  data-access={queuedAccessState}
                  aria-label={t(
                    "composer.access.queued",
                    "Queued Turn access: {{access}}",
                    { access: queuedAccessLabels.join(", ") },
                  )}
                >
                  <strong>
                    {t("composer.access.queuedTurns", "Queued ({{number}})", {
                      number: queuedTurns.length,
                    })}
                  </strong>
                  <i aria-hidden="true">·</i>
                  {queuedAccessLabels.join(" · ")}
                </span>
              ) : null}
            </div>
            <p className={styles.accessFrozenNote}>
              {t(
                "composer.access.frozenNote",
                "Active and queued Turns keep their frozen model and access.",
              )}
            </p>
          </div>
        ) : null}
        <div className={styles.toolbar}>
          <div className={styles.context}>
            <div className={styles.add} ref={addRef}>
              <button
                ref={addButtonRef}
                className={styles.iconButton}
                type="button"
                onClick={() => setAddMenuOpen((open) => !open)}
                disabled={!editable || busy}
                aria-expanded={addMenuOpen}
                aria-haspopup="dialog"
                aria-label={t("composer.add", "Add files, Skills or a Goal")}
                title={t("composer.add", "Add files, Skills or a Goal")}
              >
                <Plus size={18} strokeWidth={1.7} />
              </button>
              {addMenuOpen ? (
                <Dialog
                  className={styles.addMenu}
                  data-popover=""
                  label={t("composer.add", "Add files, Skills or a Goal")}
                  dismissOnPressOutside={addRef}
                  onClose={() => setAddMenuOpen(false)}
                >
                  <button
                    type="button"
                    onClick={() => {
                      setAddMenuOpen(false);
                      void pickContextFiles();
                    }}
                  >
                    <Paperclip size={16} />
                    {t("composer.attach", "Attach workspace files")}
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setAddMenuOpen(false);
                      setSkillPickerOpen(true);
                    }}
                    disabled={active || !skillCatalog.activeSkills.length}
                    title={
                      skillCatalog.activeSkills.length
                        ? undefined
                        : t("composer.skills.none", "No selectable Skills")
                    }
                  >
                    <Sparkles size={16} />
                    {t("composer.skills.open", "Select Skills for this turn")}
                  </button>
                  {goal ? null : (
                    <button
                      type="button"
                      onClick={() => {
                        setAddMenuOpen(false);
                        goalRailRef.current?.openEditor();
                      }}
                      disabled={!canExecute}
                      title={t(
                        "goal.setGoalHint",
                        "Keep a durable outcome across ordinary Turns",
                      )}
                    >
                      <Target size={16} />
                      {t("goal.setGoal", "Set a Goal")}
                    </button>
                  )}
                </Dialog>
              ) : null}
            </div>
            <label
              className={styles.selector}
              data-access={effectiveProductAccess ?? "inherit"}
              title={
                effectiveProductAccess === "full_access"
                  ? t(
                      "composer.access.newFullAccess",
                      "New submissions use Full access",
                    )
                  : t("composer.access.newTitle", "Tool access for new submissions")
              }
            >
              <select
                aria-label={t("composer.access.newLabel", "New submissions access")}
                value={accessPresetOverride ?? ""}
                onChange={(event) => {
                  const value = event.target.value;
                  void onAccessPresetChange(
                    value ? (value as ExecutionAccessPreset) : null,
                  );
                }}
                disabled={busy || !thread}
              >
                <option value="">
                  {t("composer.access.default", "Default · {{access}}", {
                    access: defaultAccessLabel,
                  })}
                </option>
                {ACCESS_PRESET_OPTIONS.map((option) => (
                  <option key={option.value} value={option.value}>
                    {t(`access.preset.${option.value}`, option.label)}
                  </option>
                ))}
              </select>
              <ChevronDown size={12} aria-hidden="true" />
            </label>
            {/* Chosen before the first message and fixed after it; from then on
                only a Session that is not the default one needs to say so. */}
            {!conversationStarted || presetCatalog.current ? (
              <PresetPicker
                entries={presetCatalog.entries}
                current={presetCatalog.current}
                locked={conversationStarted}
                busy={busy || presetCatalog.busy}
                error={presetCatalog.error}
                onSelect={(presetId) => void presetCatalog.select(presetId)}
              />
            ) : null}
          </div>
          <div className={styles.run}>
            <ModelPicker
              runtime={runtime}
              project={project}
              thread={thread}
              settings={settings}
              disabled={busy}
              onChange={onModelChange}
            />
            {dictation.available ? (
              <button
                className={styles.dictationButton}
                data-recording={dictation.recording}
                type="button"
                onClick={dictation.toggle}
                disabled={
                  dictation.transcribing || (!editable && !dictation.recording)
                }
                aria-pressed={dictation.recording}
                aria-label={
                  dictation.recording
                    ? t("composer.dictation.stop", "Stop and transcribe")
                    : t("composer.dictation.start", "Start voice input")
                }
                title={
                  dictation.recording
                    ? t("composer.dictation.stop", "Stop and transcribe")
                    : t("composer.dictation.start", "Start voice input")
                }
              >
                {dictation.recording ? <Square size={12} /> : <Mic size={16} strokeWidth={1.7} />}
              </button>
            ) : null}
            {dictation.recording ? (
              <button
                className={styles.dictationCancel}
                type="button"
                onClick={dictation.cancel}
                aria-label={t("composer.dictation.cancel", "Discard recording")}
                title={t("composer.dictation.cancel", "Discard recording")}
              >
                <X size={12} />
              </button>
            ) : null}
          {active ? (
            <div className={styles.activeActions}>
              <button
                className={styles.steerButton}
                type="button"
                onClick={() => void submit()}
                disabled={!canExecute || busy || !prompt.trim()}
              >
                {t("composer.steer", "Steer")}
              </button>
              <button
                className={styles.queueButton}
                type="button"
                onClick={() => void submitQueued()}
                disabled={!canExecute || busy || !prompt.trim()}
              >
                {t("composer.queueNext", "Queue next")}
              </button>
              <button
                className={styles.stopButton}
                type="button"
                onClick={onInterrupt}
                aria-label={t("composer.stopTurn", "Stop turn")}
                title={t("composer.stopTurn", "Stop turn")}
              >
                <Square size={11} fill="currentColor" />
              </button>
            </div>
          ) : (
            <button
              className={styles.sendButton}
              type="button"
              onClick={() => void submit()}
              disabled={!canExecute || busy || !prompt.trim()}
              aria-label={t("composer.runTurn", "Run turn")}
            >
              <ArrowUp size={17} strokeWidth={2.1} />
            </button>
          )}
          </div>
        </div>
      </div>
      {status || dictationStatus || disabledReason || active ? (
        <p className={styles.hint}>
          {status ?? dictationStatus ?? disabledReason}
          {active && prompt ? (
            <span>
              {busyEnter === "queue"
                ? t("composer.hint.queueSteer", "↵ queue · ⌘↵ steer")
                : t("composer.hint.steerQueue", "↵ steer · ⌘↵ queue")}
            </span>
          ) : null}
        </p>
      ) : null}
    </footer>
  );
}

function normalizedPath(path: string): string {
  return path.replaceAll("\\", "/").replace(/\/+$/, "");
}

function isInsideWorkspace(path: string, workspace: string): boolean {
  const candidate = normalizedPath(path);
  const root = normalizedPath(workspace);
  return candidate === root || candidate.startsWith(`${root}/`);
}

function fileName(path: string): string {
  return normalizedPath(path).split("/").at(-1) ?? path;
}

function withContextFiles(
  prompt: string,
  paths: string[],
  workspace: string | undefined,
): string {
  if (!paths.length) return prompt;
  const root = workspace ? normalizedPath(workspace) : "";
  const references = paths.map((path) => {
    const normalized = normalizedPath(path);
    return normalized.startsWith(`${root}/`)
      ? normalized.slice(root.length + 1)
      : normalized;
  });
  return [
    prompt,
    "",
    "Attached workspace context:",
    ...references.map((path) => `- ${path}`),
  ].join("\n");
}
