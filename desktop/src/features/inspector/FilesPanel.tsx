import { ChevronLeft, ChevronRight, FileText, Folder, Search } from "lucide-react";
import { Fragment, lazy, Suspense, useState, type ReactNode } from "react";
import { flushSync } from "react-dom";
import { useTranslation } from "react-i18next";

import { useDarkMode } from "../../app/useDarkMode";
import { confirmDiscard } from "../../app/useUnsavedEdits";
import type { FileEntry } from "../../generated/app-server";
import { commandHeld } from "../../platform/commandKey";
import type { ClientRuntime } from "../../rpc/contracts";
import { useFileMatches } from "../execution/promptSuggestions";
import type { CodeWorkbenchController } from "../workbench/useCodeWorkbench";
import { languageFor } from "./inspectorFormat";
import styles from "./Inspector.module.css";

const LocalMonacoEditor = lazy(() => import("../workbench/LocalMonacoEditor"));

interface FilesPanelProps {
  runtime: ClientRuntime;
  threadId: string | null;
  trusted: boolean;
  hasActiveTurn: boolean;
  workbench: CodeWorkbenchController;
  /** Rises with each file opened from the conversation. */
  linked: number;
  /** Whether the file is the one shown now. */
  onOpenFile(path: string): Promise<boolean>;
}

export function FilesPanel({
  runtime,
  threadId,
  trusted,
  hasActiveTurn,
  workbench,
  linked,
  onOpenFile,
}: FilesPanelProps) {
  const { t } = useTranslation();
  const darkMode = useDarkMode();
  const dirty = Boolean(
    workbench.file && workbench.draft !== workbench.file.content,
  );
  const canSave =
    trusted &&
    !hasActiveTurn &&
    !workbench.file?.truncated &&
    dirty &&
    !workbench.busy;

  const [query, setQuery] = useState("");
  // The list stands before the open file until one is opened: here, or from
  // the conversation, which raises `linked`.
  const [listedAt, setListedAt] = useState<number | null>(null);
  const browsing = listedAt === linked;
  const matches = useFileMatches(runtime, threadId, query.trim() || null)?.filter(
    (entry) => entry.kind === "file",
  );

  const open = async (path: string) => {
    if (await onOpenFile(path)) setListedAt(null);
  };
  const truncatedNotice = (depth: number) => (
    <p className={styles.treeNotice} style={{ paddingLeft: `${depth * 14}px` }}>
      {t(
        "inspector.files.truncated",
        "File list limited to the first 750 entries.",
      )}
    </p>
  );
  const rows = (entries: FileEntry[], depth: number): ReactNode =>
    entries.map((entry) => {
      // One may be named "constructor".
      const folder = Object.hasOwn(workbench.folders, entry.path)
        ? workbench.folders[entry.path]
        : undefined;
      return (
        <Fragment key={entry.path}>
          <button
            type="button"
            disabled={entry.kind === "symlink"}
            aria-expanded={entry.kind === "directory" ? Boolean(folder) : undefined}
            data-active={entry.path === workbench.file?.path}
            onClick={() =>
              void (entry.kind === "directory"
                ? workbench.toggleFolder(entry.path)
                : open(entry.path))
            }
            style={{ paddingLeft: `${8 + depth * 14}px` }}
          >
            {entry.kind === "directory" ? (
              <ChevronRight size={14} aria-hidden="true" />
            ) : (
              <span />
            )}
            {entry.kind === "directory" ? (
              <Folder size={14} aria-hidden="true" />
            ) : (
              <FileText size={14} aria-hidden="true" />
            )}
            <strong>{entry.name}</strong>
          </button>
          {folder ? rows(folder.entries, depth + 1) : null}
          {folder?.truncated ? truncatedNotice(depth + 1) : null}
        </Fragment>
      );
    });

  const reload = async (path: string) => {
    if (await confirmDiscard(t)) await workbench.openFile(path);
  };

  if (!workbench.file || browsing) {
    return (
      <div className={styles.filesView}>
        <label className={styles.fileSearch}>
          <Search size={14} aria-hidden="true" />
          <input
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder={t("inspector.files.search", "Find a file")}
            aria-label={t("inspector.files.search", "Find a file")}
            spellCheck={false}
          />
        </label>
        <div
          className={styles.fileTree}
          aria-label={t("inspector.files.label", "Workspace files")}
        >
          {query.trim()
            ? matches?.map((entry) => (
                <button key={entry.path} type="button" onClick={() => void open(entry.path)}>
                  <FileText size={14} aria-hidden="true" />
                  <strong>{entry.name}</strong>
                  <small>{entry.path.split("/").slice(0, -1).join("/")}</small>
                </button>
              ))
            : rows(workbench.entries, 0)}
          {matches?.length === 0 ? (
            <p className={styles.treeNotice} role="status">
              {t("inspector.files.noMatch", "No matching file.")}
            </p>
          ) : null}
          {workbench.entriesTruncated && !query.trim() ? truncatedNotice(0) : null}
        </div>
      </div>
    );
  }

  return (
      <div
        className={styles.fileEditor}
        onKeyDown={(event) => {
          if (!commandHeld(event) || event.key.toLowerCase() !== "s") return;
          // Or the browser saves the page.
          event.preventDefault();
          if (canSave) void workbench.saveFile();
        }}
      >
        <header>
          <button
          type="button"
          onClick={() => setListedAt(linked)}
          aria-label={t("inspector.files.back", "All files")}
          title={t("inspector.files.back", "All files")}
        >
          <ChevronLeft size={16} />
        </button>
        <span title={workbench.file.path}>{workbench.file.path}</span>
          <div>
            {workbench.downloadFile ? (
              <button
                type="button"
                onClick={() => void workbench.downloadFile?.(workbench.file!.path)}
              >
                {t("inspector.files.download", "Download")}
              </button>
            ) : null}
            {workbench.file.truncated ? (
              <small>
                {t("inspector.files.truncatedReadOnly", "Truncated · read-only")}
              </small>
            ) : dirty ? (
              <small>{t("inspector.files.unsaved", "Unsaved")}</small>
            ) : null}
            <button
              type="button"
              onClick={() => void workbench.saveFile()}
              disabled={!canSave}
            >
              {t("inspector.files.save", "Save")}
            </button>
          </div>
        </header>
        {/* Always there: the editor is the grid's third row. */}
        <div>
          {workbench.conflict ? (
            <div className={styles.conflict} role="alert">
              <span>
                {t(
                  "inspector.files.conflict",
                  "This file changed on disk after you opened it. Reload shows the new version, Overwrite replaces it with yours.",
                )}
              </span>
              <button
                type="button"
                disabled={workbench.busy !== null}
                onClick={() => void reload(workbench.file!.path)}
              >
                {t("inspector.files.reload", "Reload")}
              </button>
              <button
                type="button"
                disabled={!trusted || hasActiveTurn || workbench.busy !== null}
                onClick={() => void workbench.saveFile(true)}
              >
                {t("inspector.files.overwrite", "Overwrite")}
              </button>
            </div>
          ) : null}
        </div>
        <Suspense
          fallback={
            <div className={styles.editorLoading}>
              {t("inspector.files.loadingEditor", "Loading editor…")}
            </div>
          }
        >
          <LocalMonacoEditor
            // One for each file, or undo brings back the text of the last one.
            key={workbench.file.path}
            height="100%"
            language={languageFor(workbench.file.path)}
            value={workbench.draft}
            // Rendered at once, so Cmd+S right after a key saves its letter too.
            onChange={(value) =>
              flushSync(() => workbench.setDraft(value ?? ""))
            }
            theme={darkMode ? "vs-dark" : "vs-light"}
            options={{
              minimap: { enabled: false },
              // A file on its way replaces what is typed until it is there.
              readOnly:
                !trusted ||
                hasActiveTurn ||
                workbench.file.truncated ||
                workbench.busy === "opening",
              fontSize: 12,
              lineHeight: 20,
              renderLineHighlight: "line",
              scrollBeyondLastLine: false,
              wordWrap: "on",
              automaticLayout: true,
            }}
          />
        </Suspense>
        {hasActiveTurn ? (
          <p className={styles.editorNotice}>
            {t(
              "inspector.files.locked",
              "Editing is locked until the active Turn finishes.",
            )}
          </p>
        ) : null}
      </div>
  );
}
