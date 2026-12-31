import { useCallback, useState, useSyncExternalStore } from "react";

import { readDraft, writeDraft } from "../../app/draftStorage";
import type { Turn } from "../../generated/app-server";
import { messageOf } from "./contextFiles";

const HISTORY_LIMIT = 30;

function draftKey(threadId: string): string {
  return `deepcode.desktop.draft.${threadId}`;
}

function historyKey(threadId: string): string {
  return `deepcode.desktop.promptHistory.${threadId}`;
}

function attachmentsKey(threadId: string): string {
  return `deepcode.desktop.attachments.${threadId}`;
}

function skillsKey(threadId: string): string {
  return `deepcode.desktop.draftSkills.${threadId}`;
}

/** Files that more than one window may have on its message. */
function sharedKey(threadId: string): string {
  return `deepcode.desktop.sharedAttachments.${threadId}`;
}

/** The next message of a Session, as far as it is written. */
export interface PromptDraft {
  prompt: string;
  attachments: string[];
  skillIds: string[];
  /** Names of the files still on their way, one list for each time. */
  uploads: string[][];
}

function parseList(text: string | null): string[] {
  try {
    const value = JSON.parse(text || "[]");
    return Array.isArray(value)
      ? value.filter((entry): entry is string => typeof entry === "string")
      : [];
  } catch {
    return [];
  }
}

function readList(key: string): string[] {
  try {
    return parseList(localStorage.getItem(key));
  } catch {
    return [];
  }
}

const writeList = (key: string, list: string[]) =>
  writeDraft(key, list.length ? JSON.stringify(list) : "");

// Kept by Session and not by message box: an upload or a failed send may end
// after its Session has been left.
const drafts = new Map<string, PromptDraft>();
const listeners = new Set<() => void>();

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

const storedDraft = (threadId: string) => ({
  prompt: readDraft(draftKey(threadId)),
  attachments: parseList(readDraft(attachmentsKey(threadId))),
  skillIds: parseList(readDraft(skillsKey(threadId))),
});

function draftOf(threadId: string): PromptDraft {
  let draft = drafts.get(threadId);
  if (!draft) {
    draft = { ...storedDraft(threadId), uploads: [] };
    drafts.set(threadId, draft);
    if (draft.attachments.length) shareAttachments(threadId, draft.attachments);
  }
  return draft;
}

/** Files that were on the message before this page opened: the window they
 * were added in may still list them. */
function shareAttachments(threadId: string, paths: string[]): void {
  const key = sharedKey(threadId);
  try {
    localStorage.setItem(
      key,
      JSON.stringify([...new Set([...readList(key), ...paths])]),
    );
  } catch {
    // Without storage no window starts from another one's draft.
  }
}

export const isShared = (threadId: string, path: string) =>
  readList(sharedKey(threadId)).includes(path);

// Only a page of this same window changes its storage: the one beside.
window.addEventListener("storage", ({ storageArea, key }) => {
  const threadId = key?.split(".").at(-1) ?? "";
  const draft = drafts.get(threadId);
  if (storageArea !== sessionStorage || !draft) return;
  drafts.set(threadId, { ...draft, ...storedDraft(threadId) });
  for (const listener of listeners) listener();
});

function editDraft(
  threadId: string,
  change: (draft: PromptDraft) => Partial<PromptDraft>,
): void {
  const before = draftOf(threadId);
  const draft = { ...before, ...change(before) };
  drafts.set(threadId, draft);
  if (draft.prompt !== before.prompt) writeDraft(draftKey(threadId), draft.prompt);
  if (draft.attachments !== before.attachments)
    writeList(attachmentsKey(threadId), draft.attachments);
  if (draft.skillIds !== before.skillIds)
    writeList(skillsKey(threadId), draft.skillIds);
  for (const listener of listeners) listener();
}

/** Add to the end of a Session's draft, also while another Session is shown. */
export function appendToDraft(threadId: string, text: string): void {
  editDraft(threadId, ({ prompt }) => ({
    prompt: prompt && !/\s$/.test(prompt) ? `${prompt} ${text}` : prompt + text,
  }));
}

/** What was not sent, or was taken back, goes before what is written now. */
export const putBack = (sent: Partial<PromptDraft>) => (draft: PromptDraft) => ({
  prompt: [sent.prompt, draft.prompt].filter(Boolean).join("\n"),
  attachments: [...new Set([...(sent.attachments ?? []), ...draft.attachments])],
  skillIds: [...new Set([...(sent.skillIds ?? []), ...draft.skillIds])],
});

const without = (list: string[], taken: string[]) =>
  list.filter((entry) => !taken.includes(entry));

/** The files and Skills each message brought that the draft did not have. */
const brought = new Map<string, Pick<PromptDraft, "attachments" | "skillIds">>();

/** Put the message of a Turn that was taken back into its Session's draft, also
 * while another Session is shown. */
export function returnToDraft(turn: Turn): void {
  const message = messageOf(turn);
  const { attachments, skillIds } = draftOf(turn.threadId);
  brought.set(turn.id, {
    attachments: without(message.attachments, attachments),
    skillIds: without(message.skillIds, skillIds),
  });
  editDraft(turn.threadId, putBack(message));
}

/** Take it out again, if it is still there as it was: whether it was. What was
 * written or chosen besides stays. */
export function takeOutOfDraft(turn: Turn): boolean {
  const message = messageOf(turn);
  const { prompt } = draftOf(turn.threadId);
  const alone = prompt === message.prompt;
  if (!alone && !prompt.startsWith(`${message.prompt}\n`)) return false;
  const taken = brought.get(turn.id) ?? message;
  editDraft(turn.threadId, ({ attachments, skillIds }) => ({
    prompt: alone ? "" : prompt.slice(message.prompt.length + 1),
    attachments: without(attachments, taken.attachments),
    skillIds: without(skillIds, taken.skillIds),
  }));
  return true;
}

/** The Session was deleted: nothing written in it stays in this browser. */
export function forgetPromptDraft(threadId: string): void {
  drafts.delete(threadId);
  const paper = `deepcode.desktop.paper.${threadId}`;
  try {
    for (const storage of [localStorage, sessionStorage]) {
      for (const key of [
        draftKey,
        historyKey,
        attachmentsKey,
        skillsKey,
        sharedKey,
      ]) {
        storage.removeItem(key(threadId));
      }
      for (const field of [
        "type",
        "source",
        "source.local",
        "source.url",
        "source.repository",
        "feedback",
      ]) {
        storage.removeItem(`${paper}.${field}`);
      }
    }
  } catch {
    // Without storage nothing was kept.
  }
}

export function usePromptDraft(threadId: string) {
  const draft = useSyncExternalStore(subscribe, () => draftOf(threadId));
  const [historyIndex, setHistoryIndex] = useState(-1);
  const edit = useCallback(
    (change: (draft: PromptDraft) => Partial<PromptDraft>) =>
      editDraft(threadId, change),
    [threadId],
  );

  const record = (value: string) => {
    const clean = value.trim();
    if (!clean) return;
    const previous = readList(historyKey(threadId)).filter((entry) => entry !== clean);
    try {
      localStorage.setItem(
        historyKey(threadId),
        JSON.stringify([clean, ...previous].slice(0, HISTORY_LIMIT)),
      );
    } catch {
      // History is a convenience and never an execution dependency.
    }
    setHistoryIndex(-1);
  };

  const setPrompt = (prompt: string) => {
    edit(() => ({ prompt }));
    setHistoryIndex(-1);
  };

  const browse = (direction: "older" | "newer") => {
    const history = readList(historyKey(threadId));
    if (history.length === 0) return;
    const nextIndex =
      direction === "older"
        ? Math.min(historyIndex + 1, history.length - 1)
        : Math.max(historyIndex - 1, -1);
    setHistoryIndex(nextIndex);
    edit(() => ({ prompt: nextIndex === -1 ? "" : history[nextIndex] }));
  };

  return {
    ...draft,
    edit,
    setPrompt,
    record,
    browse,
    browsingHistory: historyIndex >= 0,
  };
}

/** Tests: a window that has just been opened. */
export function __resetPromptDraftsForTests(): void {
  drafts.clear();
  sessionStorage.clear();
}
