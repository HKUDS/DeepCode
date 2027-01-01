import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { ConfirmDialog } from "../../components/ConfirmDialog";
import type {
  Rewind,
  RewindFile,
  RewindPreview,
  Turn,
} from "../../generated/app-server";
import type { ClientRuntime } from "../../rpc/contracts";
import { messageOf } from "../execution/contextFiles";
import styles from "./Rewind.module.css";

/** Goes back unless the user says otherwise: DeepCode's own work, as it left
 * it. The others would take someone else's change along. */
const isOurs = ({ note }: RewindFile) => note === null || note === "command";

const messageIn = (error: unknown) =>
  error instanceof Error ? error.message : String(error);

/**
 * Says what going back to before a message does, and does it: how much of the
 * conversation is put away and which files change back.
 */
export function RewindDialog({
  runtime,
  turn,
  onRewound,
  onCancel,
}: {
  runtime: ClientRuntime;
  turn: Turn;
  onRewound(rewind: Rewind): void;
  onCancel(): void;
}) {
  const { t } = useTranslation();
  const [preview, setPreview] = useState<RewindPreview | null>(null);
  const [chosen, setChosen] = useState<ReadonlySet<string>>(new Set());
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const { id: turnId, threadId } = turn;

  const look = useCallback(
    () => runtime.request("thread/rewind/preview", { threadId, turnId }),
    [runtime, threadId, turnId],
  );
  useEffect(() => {
    look().then(
      (found) => {
        setChosen(new Set(found.files.filter(isOurs).map((file) => file.path)));
        setPreview(found);
      },
      (failure: unknown) => setError(messageIn(failure)),
    );
  }, [look]);

  /** Each file stays ticked or not as it was; one that someone changed
   * meanwhile is no longer ticked. */
  const showAgain = (found: RewindPreview) => {
    const goes = (file: RewindFile) => {
      const old = preview?.files.find(({ path }) => path === file.path);
      if (!old) return isOurs(file);
      return chosen.has(file.path) && (old.revision === file.revision || isOurs(file));
    };
    setChosen(new Set(found.files.filter(goes).map((file) => file.path)));
    setPreview(found);
  };

  const goBack = async () => {
    if (!preview) return;
    setBusy(true);
    setError(null);
    try {
      onRewound(
        await runtime.request("thread/rewind", {
          threadId,
          turnId,
          lastTurnId: preview.lastTurnId,
          files: Object.fromEntries(
            preview.files
              .filter((file) => chosen.has(file.path))
              .map((file) => [file.path, file.revision]),
          ),
        }),
      );
    } catch (failure) {
      setError(messageIn(failure));
      // It may be the files that changed: show them as they are now.
      await look().then(showAgain, () => undefined);
      setBusy(false);
    }
  };

  const files = preview?.files ?? [];
  const choose = (paths: string[], on: boolean) =>
    setChosen((before) => {
      const after = new Set(before);
      for (const path of paths) after[on ? "add" : "delete"](path);
      return after;
    });
  const effect = {
    revert: t("rewind.effect.revert", "changes back"),
    recreate: t("rewind.effect.recreate", "comes back"),
    delete: t("rewind.effect.delete", "is removed"),
  };
  const note = {
    command: null,
    changed_since: t(
      "rewind.note.changedSince",
      "Changed again after that. Going back drops the later change too.",
    ),
    not_ours: t(
      "rewind.note.notOurs",
      "Changed while DeepCode worked, but not by it.",
    ),
  };

  return (
    <ConfirmDialog
      title={t("rewind.title", "Go back to before this message?")}
      confirmLabel={t("rewind.confirm", "Go back")}
      cancelLabel={t("confirm.cancel", "Cancel")}
      busy={busy}
      confirmDisabled={!preview}
      onConfirm={() => void goBack()}
      onCancel={onCancel}
    >
      <blockquote className={styles.message}>{messageOf(turn).prompt}</blockquote>
      {preview ? (
        <p>
          {t("rewind.conversation", {
            count: preview.turnCount,
            defaultValue_one:
              "The message and its answer are put away. The text goes back into the message box, to change and send again.",
            defaultValue_other:
              "The message and everything after it, {{count}} Turns, are put away. The text goes back into the message box, to change and send again.",
          })}
        </p>
      ) : error ? null : (
        <p role="status">{t("rewind.looking", "Looking at what changed since…")}</p>
      )}
      {files.length ? (
        <fieldset className={styles.files}>
          <legend>
            <label>
              <input
                type="checkbox"
                checked={chosen.size === files.length}
                ref={(box) => {
                  if (box)
                    box.indeterminate =
                      chosen.size > 0 && chosen.size < files.length;
                }}
                disabled={busy}
                onChange={(event) =>
                  choose(
                    files.map((file) => file.path),
                    event.target.checked,
                  )
                }
              />
              {t("rewind.files", "Files go back too: {{chosen}} of {{all}}", {
                chosen: chosen.size,
                all: files.length,
              })}
            </label>
          </legend>
          <ul>
            {files.map((file) => (
              <li key={file.path}>
                <label>
                  <input
                    type="checkbox"
                    checked={chosen.has(file.path)}
                    disabled={busy}
                    onChange={(event) => choose([file.path], event.target.checked)}
                  />
                  <span className={styles.path}>{file.path}</span>
                  <small>{effect[file.effect]}</small>
                  {file.note && note[file.note] ? (
                    <small className={styles.note}>{note[file.note]}</small>
                  ) : null}
                </label>
              </li>
            ))}
          </ul>
        </fieldset>
      ) : null}
      {preview?.unrecordedFiles.length ? (
        <p className={styles.names}>
          {t(
            "rewind.unrecorded",
            "These stay as they are, since DeepCode does not record them: {{files}}",
            { files: preview.unrecordedFiles.join(", ") },
          )}
        </p>
      ) : null}
      {preview?.incomplete ? (
        <p>
          {t(
            "rewind.incomplete",
            "Some of this work was not recorded file by file. What it changed stays.",
          )}
        </p>
      ) : null}
      {files.length || preview?.incomplete || preview?.unrecordedFiles.length ? (
        <p className={styles.limits}>
          {t(
            "rewind.limits",
            "Installed packages, git commits and anything sent out do not go back.",
          )}
        </p>
      ) : null}
      {error ? (
        <p role="alert" className={styles.error}>
          {error}
        </p>
      ) : null}
    </ConfirmDialog>
  );
}
