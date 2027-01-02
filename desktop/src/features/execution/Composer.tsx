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
  useEffectEvent,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type ClipboardEvent,
  type DragEvent,
  type KeyboardEvent,
  type ReactNode,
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
import { isComposing } from "../../app/composing";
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
import { COMMAND_KEY } from "../../platform/commandKey";
import { Dialog } from "../../components/Dialog";
import { keyboardInUse } from "../../components/dialogStack";
import { PresetPicker } from "../presets/PresetPicker";
import { usePresetCatalog } from "../presets/usePresetCatalog";
import { useSkillCatalog } from "../skills/useSkillCatalog";
import { GoalRail, type GoalRailHandle } from "../goal/GoalRail";
import { skillOriginLabel } from "../extensions/skillPresentation";
import { promptTokenAt, useFileMatches } from "./promptSuggestions";
import {
  matchingCommands,
  parseComposerCommand,
  type ComposerCommand,
} from "./commands";
import styles from "./Composer.module.css";
import {
  fileName,
  isUnseenPicture,
  isUpload,
  normalizedPath,
  pastedFile,
  withContextFiles,
} from "./contextFiles";
import { attachmentErrorText } from "./attachmentErrorText";
import { useDictation } from "./useDictation";
import {
  appendToDraft,
  isShared,
  putBack,
  usePromptDraft,
} from "./usePromptDraft";
import { ModelPicker } from "./ModelPicker";

interface ComposerProps {
  editable: boolean;
  /** The service answers; without it one can still write. */
  connected: boolean;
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
  /** How much of its context window the model used for its latest answer. */
  contextUse?: { tokens: number; window: number } | null;
  disabledReason: string | null;
  onOpenModelSettings(): void;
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
  onCommand(command: ComposerCommand): Promise<boolean>;
  onSend(
    prompt: string,
    skillIds?: string[],
  ): Promise<InteractiveDelivery | null>;
  onQueue(prompt: string, skillIds?: string[]): Promise<boolean>;
  onInterrupt(): void;
  /** Said above the box. */
  notice?: ReactNode;
  launchIntent: ComposerLaunchIntent | null;
  onLaunchIntentConsumed(): void;
}

export interface ComposerLaunchIntent {
  threadId: string;
  prompt: string;
  skillIds: string[];
}

interface Suggestion {
  text: string;
  label: string;
  note: string;
  /** Choosing it runs it, instead of putting it in the draft. */
  runs?: boolean;
}

export function Composer({
  editable,
  connected,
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
  contextUse = null,
  disabledReason,
  onOpenModelSettings,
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
  onCommand,
  onSend,
  onQueue,
  onInterrupt,
  notice,
  launchIntent,
  onLaunchIntentConsumed,
}: ComposerProps) {
  const active = executingTurn !== null;
  const { busyEnter } = useComposerBehavior();
  const { t } = useTranslation();
  const launch =
    launchIntent && launchIntent.threadId === thread?.id ? launchIntent : null;
  const draftId = thread?.id ?? "unselected";
  const {
    prompt,
    setPrompt,
    record,
    browse,
    browsingHistory,
    attachments,
    skillIds: selectedSkillIds,
    uploads,
    edit,
  } = usePromptDraft(draftId);
  const regionRef = useRef<HTMLElement | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const caretRef = useRef<number | null>(null);
  const [contextError, setContextError] = useState<string | null>(null);
  const [commandError, setCommandError] = useState<string | null>(null);
  const [compacting, setCompacting] = useState(false);
  const [skillPickerOpen, setSkillPickerOpen] = useState(false);
  const [addMenuOpen, setAddMenuOpen] = useState(false);
  const addRef = useRef<HTMLDivElement | null>(null);
  const addButtonRef = useRef<HTMLButtonElement | null>(null);
  const goalRailRef = useRef<GoalRailHandle | null>(null);
  const [skillQuery, setSkillQuery] = useState("");
  const [delivery, setDelivery] = useState<InteractiveDelivery | null>(null);
  // What was said about a Turn goes when the Turn does.
  if (
    delivery &&
    !(delivery === "steered" ? active : delivery === "queued" && queuedTurns.length)
  ) {
    setDelivery(null);
  }
  const [dropping, setDropping] = useState(false);
  const [caret, setCaret] = useState(0);
  const [highlight, setHighlight] = useState(0);
  const [dismissed, setDismissed] = useState(false);
  // A recalled message is not being typed: the arrows go on through history.
  const token =
    dismissed || browsingHistory ? null : promptTokenAt(prompt, caret);
  const files = useFileMatches(
    runtime,
    thread?.id ?? null,
    token?.kind === "@" ? token.query : null,
  );
  useEscapeLayer(() => setDismissed(true), token !== null);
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

  // What another page hands over may arrive after this box is on screen. It
  // goes before a draft that is already here.
  const takenRef = useRef<ComposerLaunchIntent | null>(null);
  useEffect(() => {
    if (!launch || launch === takenRef.current) return;
    takenRef.current = launch;
    edit(putBack(launch));
    if (!keyboardInUse()) textareaRef.current?.focus();
    onLaunchIntentConsumed();
  }, [edit, launch, onLaunchIntentConsumed]);

  /**
   * Insert a transcript at the caret.
   *
   * Function declaration (not a const) because `useDictation` is constructed
   * above it and only calls back after the user speaks.
   */
  function insertDictation(text: string): void {
    const textarea = textareaRef.current;
    if (!textarea) {
      // The user went to another Session while the clip was being transcribed.
      appendToDraft(draftId, text);
      return;
    }
    const start = textarea.selectionStart;
    const end = textarea.selectionEnd;
    const before = prompt.slice(0, start);
    const after = prompt.slice(end);
    const separator = before && !/\s$/.test(before) ? " " : "";
    const insertion = `${separator}${text}`;
    setPrompt(`${before}${insertion}${after}`);
    caretRef.current = start + insertion.length;
    setCommandError(null);
    setDelivery(null);
    textarea.focus();
  }

  const submit = async (text = prompt, queue = false) => {
    const value = text.trim();
    if (!value || !canExecute || busy) return;
    const parsed = parseComposerCommand(value, t);
    if (parsed) {
      if (!parsed.ok) {
        setCommandError(parsed.message);
        return;
      }
      const { command } = parsed;
      if (command.type === "goal" && command.action !== "write" && !goal) {
        setCommandError(t("composer.command.noGoal", "This Session has no Goal yet."));
        return;
      }
      if (
        (command.type === "fork" ||
          command.type === "rewind" ||
          command.type === "clear" ||
          command.type === "compact") &&
        (executingTurn || queuedTurns.length || compacting)
      ) {
        setCommandError(
          t("composer.command.afterTurn", "/{{name}} is possible once the Turn is done.", {
            name: command.type,
          }),
        );
        return;
      }
      record(value);
      setCommandError(null);
      // Cleared first: a command that opens another Session closes this box.
      setPrompt("");
      if (command.type === "goal") {
        if (command.action === "write") goalRailRef.current?.openEditor(command.objective);
        else await (command.action === "pause" ? onPauseGoal : onResumeGoal)();
      } else {
        if (command.type === "compact") setCompacting(true);
        if (!(await onCommand(command))) {
          edit(putBack({ prompt: value }));
          if (command.type === "rewind")
            setCommandError(
              t("composer.command.noMessage", "There is no message to go back to yet."),
            );
        }
        if (command.type === "compact") setCompacting(false);
      }
      return;
    }
    // A file still on its way belongs to this message.
    if (uploads.length) return;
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
    // The box is free for the next message at once.
    setPrompt("");
    edit(() => ({ attachments: [], skillIds: [] }));
    setSkillPickerOpen(false);
    // What joins the running Turn loads no command, so one waits for its own.
    const first = value.split(/\s/, 1)[0];
    const waits =
      active && skillCatalog.commands.some((command) => first === `/${command.name}`);
    const sent = queue || waits
      ? (await onQueue(executionPrompt, selectedIds)) && "queued"
      : await onSend(executionPrompt, selectedIds);
    if (!sent) {
      edit(putBack({ prompt: value, attachments, skillIds: selectedSkillIds }));
      return;
    }
    // Skills start with a Turn; one that already runs leaves them waiting.
    if (sent === "steered") edit(putBack({ skillIds: selectedSkillIds }));
    setDelivery(sent);
  };

  const isTyped = (name: string) => name.toLocaleLowerCase() === token?.query;
  const suggestions: Suggestion[] = !token
    ? []
    : token.kind === "/"
      ? [
          ...matchingCommands(prompt).map((command) => ({
            text: command.usage,
            label: `/${command.name}`,
            note: t(`composer.command.${command.name}`, command.description),
            // One that takes no argument has nothing left to type.
            runs: !command.usage.endsWith(" "),
          })),
          ...skillCatalog.commands
            .filter((command) => command.name.toLocaleLowerCase().includes(token.query))
            // Return takes the first, which must be the one whose name was typed.
            .sort((a, b) => Number(isTyped(b.name)) - Number(isTyped(a.name)))
            .map((command) => ({
              text: `/${command.name} `,
              label: `/${command.name}`,
              note: command.description,
            })),
        ]
      : token.kind === "@"
        ? (files ?? []).slice(0, 8).map((file) => ({
            text:
              file.kind === "directory"
                ? `@${/\s/.test(file.path) ? '"' : ""}${file.path}/`
                : /\s/.test(file.path)
                  ? `"${file.path}" `
                  : `${file.path} `,
            label: file.kind === "directory" ? `${file.name}/` : file.name,
            note: file.path === file.name ? "" : file.path,
          }))
        : skillCatalog.activeSkills
            // What joins the running Turn loads no Skill, so offer none there.
            .filter(() => !active || busyEnter === "queue")
            .filter((skill) =>
              skill.name.toLocaleLowerCase().includes(token.query.toLocaleLowerCase()),
            )
            .slice(0, 8)
            .map((skill) => ({
              text: `$${skill.name} `,
              label: `$${skill.name}`,
              note: skill.shortDescription || skill.description,
            }));
  const highlighted = Math.min(highlight, suggestions.length - 1);

  const accept = (suggestion: Suggestion) => {
    if (!token) return;
    if (suggestion.runs) {
      void submit(suggestion.text);
      return;
    }
    const end = token.start + suggestion.text.length;
    setPrompt(prompt.slice(0, token.start) + suggestion.text + prompt.slice(caret));
    caretRef.current = end;
    setCaret(end);
    setHighlight(0);
    textareaRef.current?.focus();
  };
  const sendable =
    canExecute && !busy && !uploads.length && prompt.trim() !== "";
  // Under the box only when there is something to say.
  const status =
    commandError ??
    contextError ??
    dictation.error ??
    // A Turn that started shows itself in the conversation.
    (delivery === "steered"
      ? t("composer.notice.steered", "Update delivered to the active Turn.")
      : delivery === "queued"
        ? t("composer.notice.queued", "Queued for the next Turn.")
        : compacting
          ? t("composer.notice.compacting", "Summing up the conversation so far…")
          : null);
  const dictationStatus = dictation.recording
    ? t("composer.dictation.recording", "Recording {{seconds}}s · stop to transcribe", {
        seconds: dictation.elapsedSeconds,
      })
    : dictation.asking
      ? t("composer.dictation.asking", "Waiting for the microphone…")
      : dictation.transcribing
        ? t("composer.dictation.transcribing", "Transcribing…")
        : null;

  /** Adds files to this Session's message, even if it is left meanwhile. */
  const attach = async (
    find: (onUpload: (names: string[]) => void) => Promise<string[]>,
  ) => {
    setContextError(null);
    let names: string[] = [];
    try {
      const selected = await find((started) => {
        names = started;
        edit((draft) => ({ uploads: [...draft.uploads, names] }));
      });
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
      edit((draft) => ({
        attachments: [...new Set([...draft.attachments, ...accepted])],
      }));
    } catch (error) {
      setContextError(attachmentErrorText(error, t));
    } finally {
      edit((draft) => ({
        uploads: draft.uploads.filter((upload) => upload !== names),
      }));
    }
  };
  const attachPaths = useEffectEvent((paths: string[]) => {
    void attach(async () => paths);
  });

  // Dragged files are announced again and again until they are dropped or
  // taken away, so the highlight ends when that stops.
  useEffect(() => {
    let ended: ReturnType<typeof setTimeout> | undefined;
    const hover = () => {
      setDropping(true);
      clearTimeout(ended);
      ended = setTimeout(() => setDropping(false), 500);
    };
    const onDragOver = (event: globalThis.DragEvent) => {
      if (!event.dataTransfer?.types.includes("Files")) return;
      hover();
      if (event.defaultPrevented) return;
      // Dropped beside the box, a file would open in place of this page.
      event.preventDefault();
      event.dataTransfer.dropEffect = "none";
    };
    window.addEventListener("dragover", onDragOver);
    const native = runtime.onFileDrag?.((paths) => {
      if (!paths) return hover();
      setDropping(false);
      attachPaths(paths);
    });
    return () => {
      clearTimeout(ended);
      window.removeEventListener("dragover", onDragOver);
      void native?.then((stop) => stop());
    };
  }, [runtime]);

  const upload = (files: File[]) =>
    attach((onUpload) => {
      if (!thread || !runtime.uploadFiles) return Promise.resolve([]);
      onUpload(files.map((file) => file.name));
      return runtime.uploadFiles(thread.id, files);
    });

  const removeAttachment = (path: string) => {
    edit((draft) => ({
      attachments: draft.attachments.filter((candidate) => candidate !== path),
    }));
    // The project's own files stay, and an upload that another window may
    // have on its message; of any other upload nothing else knows.
    if (thread && isUpload(path) && !isShared(thread.id, path)) {
      void runtime.discardUpload?.(thread.id, path).catch(() => undefined);
    }
  };

  const onPaste = (event: ClipboardEvent<HTMLTextAreaElement>) => {
    const files = Array.from(event.clipboardData.files);
    // Copied text and table cells may carry a picture of themselves.
    const text = event.clipboardData.getData("text/plain");
    if (
      !runtime.uploadFiles ||
      !files.length ||
      (text && !files.some((file) => text.includes(file.name)))
    ) {
      return;
    }
    event.preventDefault();
    void upload(files.map((file) => pastedFile(file)));
  };

  const takesDrop = (event: DragEvent) =>
    editable &&
    runtime.uploadFiles !== undefined &&
    event.dataTransfer.types.includes("Files");

  const onDrop = (event: DragEvent) => {
    if (!takesDrop(event)) return;
    event.preventDefault();
    setDropping(false);
    const files = Array.from(event.dataTransfer.items)
      .filter((item) => !item.webkitGetAsEntry()?.isDirectory)
      .flatMap((item) => item.getAsFile() ?? []);
    if (files.length) void upload(files);
    else setContextError(t("attach.folder", "Only files can be added, not folders."));
  };

  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    const composing = isComposing(event.nativeEvent);
    if (event.key === "Escape" && (dictation.recording || dictation.asking)) {
      event.preventDefault();
      dictation.cancel();
      return;
    }
    if (
      suggestions.length &&
      !composing &&
      !event.shiftKey &&
      !event.metaKey &&
      !event.ctrlKey
    ) {
      if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        event.preventDefault();
        const step = event.key === "ArrowDown" ? 1 : suggestions.length - 1;
        setHighlight((highlighted + step) % suggestions.length);
        return;
      }
      if (event.key === "Enter" || event.key === "Tab") {
        event.preventDefault();
        accept(suggestions[highlighted]);
        return;
      }
    }
    if (
      event.key === "Enter" &&
      !event.shiftKey &&
      !composing
    ) {
      event.preventDefault();
      // While a Turn runs, plain Enter follows the busy-Enter preference
      // (steer or queue); Cmd/Ctrl+Enter always performs the other verb.
      const inverted = event.metaKey || event.ctrlKey;
      const queues = active && (busyEnter === "queue") !== inverted;
      void submit(prompt, queues);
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
      {notice}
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
      <div
        className={styles.composer}
        data-composer=""
        onDragOver={(event) => {
          if (takesDrop(event)) event.preventDefault();
        }}
        onDrop={onDrop}
      >
        {dropping && editable ? (
          <div className={styles.drop}>
            {t("composer.drop", "Drop files here to add them")}
          </div>
        ) : null}
        <label className={styles.promptLabel} htmlFor="turn-prompt">
          {t("composer.taskInstruction", "Task instruction")}
        </label>
        <textarea
          ref={textareaRef}
          id="turn-prompt"
          value={prompt}
          aria-autocomplete="list"
          aria-controls={suggestions.length ? "prompt-suggestions" : undefined}
          aria-activedescendant={
            suggestions.length ? `prompt-suggestion-${highlighted}` : undefined
          }
          onSelect={(event) => setCaret(event.currentTarget.selectionStart)}
          onChange={(event) => {
            setCaret(event.target.selectionStart);
            setHighlight(0);
            setDismissed(false);
            setPrompt(event.target.value);
            setCommandError(null);
            setDelivery(null);
          }}
          onKeyDown={onKeyDown}
          onPaste={onPaste}
          placeholder={
            active
              ? t(
                  "composer.placeholder.active",
                  "Send guidance or corrections to the active Turn…",
                )
              : t(
                  "composer.placeholder.idle",
                  "Ask DeepCode anything. @ for files, / for commands",
                )
          }
          rows={1}
          disabled={!editable}
        />
        {suggestions.length ? (
          <div
            className={styles.suggestions}
            id="prompt-suggestions"
            role="listbox"
            aria-label={
              token?.kind === "/"
                ? t("composer.commands", "Commands")
                : token?.kind === "@"
                  ? t("composer.files", "Files")
                  : t("composer.skillNames", "Skills")
            }
          >
            {suggestions.map((suggestion, index) => (
              <button
                type="button"
                role="option"
                id={`prompt-suggestion-${index}`}
                aria-selected={index === highlighted}
                tabIndex={-1}
                key={suggestion.text}
                onMouseDown={(event) => event.preventDefault()}
                onMouseMove={() => setHighlight(index)}
                onClick={() => accept(suggestion)}
              >
                <strong>{suggestion.label}</strong>
                <span>{suggestion.note}</span>
              </button>
            ))}
          </div>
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
                    edit((draft) => ({
                      skillIds: draft.skillIds.filter(
                        (skillId) => skillId !== skill.id,
                      ),
                    }))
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
        {attachments.length || uploads.length ? (
          <div
            className={styles.attachments}
            aria-label={t("composer.attachments", "Attached context files")}
          >
            {attachments.map((path) => (
              <span key={path} title={path}>
                <Paperclip size={12} />
                <b>{fileName(path)}</b>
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
            {uploads.flat().map((name, index) => (
              <span key={`${index} ${name}`} title={name} data-uploading="">
                <Paperclip size={12} />
                <b>{t("composer.uploading", "Adding {{name}}…", { name })}</b>
              </span>
            ))}
            {attachments.some(isUnseenPicture) ? (
              <small>
                {t(
                  "composer.pictureNote",
                  "The model cannot see this kind of picture. Use PNG, JPEG, GIF or WebP.",
                )}
              </small>
            ) : null}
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
                      void attach((onUpload) =>
                        runtime.pickContextFiles(thread?.id, onUpload),
                      );
                    }}
                  >
                    <Paperclip size={16} />
                    {t("composer.attach", "Add files")}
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
              {skillPickerOpen && !active ? (
                <Dialog
                  as="section"
                  className={styles.skillMenu}
                  data-popover=""
                  label={t("composer.skills.select", "Select Skills")}
                  dismissOnPressOutside={addRef}
                  returnFocus={textareaRef}
                  onClose={() => setSkillPickerOpen(false)}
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
                              edit((draft) => {
                                const selectable = new Set(
                                  skillCatalog.activeSkills.map((entry) => entry.id),
                                );
                                const valid = draft.skillIds.filter((skillId) =>
                                  selectable.has(skillId),
                                );
                                return {
                                  skillIds: selected
                                    ? valid.filter((skillId) => skillId !== skill.id)
                                    : valid.length < 8
                                      ? [...valid, skill.id]
                                      : valid,
                                };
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
            {!conversationStarted || thread?.agentPreset ? (
              <PresetPicker
                entries={presetCatalog.entries}
                current={thread?.agentPreset ?? null}
                locked={conversationStarted}
                busy={busy || presetCatalog.busy}
                error={presetCatalog.error}
                onSelect={(presetId) => void presetCatalog.select(presetId)}
              />
            ) : null}
          </div>
          <div className={styles.run}>
            {contextUse ? <ContextUse {...contextUse} /> : null}
            <ModelPicker
              runtime={runtime}
              project={project}
              thread={thread}
              settings={settings}
              disabled={busy}
              onOpenModelSettings={onOpenModelSettings}
              onChange={onModelChange}
            />
            {dictation.available ? (
              <button
                className={styles.dictationButton}
                data-recording={dictation.recording}
                type="button"
                onClick={dictation.toggle}
                disabled={
                  dictation.transcribing ||
                  (!(editable && connected) && !dictation.recording)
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
            {dictation.recording || dictation.asking ? (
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
                disabled={!sendable}
              >
                {t("composer.steer", "Steer")}
              </button>
              <button
                className={styles.queueButton}
                type="button"
                onClick={() => void submit(prompt, true)}
                disabled={!sendable}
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
              disabled={!sendable}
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
                ? t("composer.hint.queueSteer", "↵ queue · {{key}}↵ steer", { key: COMMAND_KEY })
                : t("composer.hint.steerQueue", "↵ steer · {{key}}↵ queue", { key: COMMAND_KEY })}
            </span>
          ) : null}
        </p>
      ) : null}
    </footer>
  );
}

function ContextUse({ tokens, window }: { tokens: number; window: number }) {
  const { t, i18n } = useTranslation();
  const percent = Math.min(100, Math.ceil((tokens / window) * 100));
  const short = (value: number) =>
    new Intl.NumberFormat(i18n.language, {
      notation: "compact",
      maximumFractionDigits: 1,
    }).format(value);
  return (
    <span
      className={styles.contextUse}
      role="meter"
      aria-label={t("composer.contextUse", "Context in use")}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={percent}
      title={t(
        "composer.contextUseHint",
        "The model has {{used}} of the {{window}} tokens it can keep in view in use. /compact makes room.",
        { used: short(tokens), window: short(window) },
      )}
    >
      {percent}%
    </span>
  );
}

function isInsideWorkspace(path: string, workspace: string): boolean {
  const candidate = normalizedPath(path);
  const root = normalizedPath(workspace);
  return candidate === root || candidate.startsWith(`${root}/`);
}
