import { ChevronLeft, ChevronRight, FileText, Folder, Search } from "lucide-react";
import { Fragment, lazy, Suspense, useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { useDarkMode } from "../../app/useDarkMode";
import { confirmDiscard } from "../../app/useUnsavedEdits";
import type { FileEntry } from "../../generated/app-server";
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
  onOpenFile(path: string): Promise<void>;
  onDownload?: (path: string) => Promise<void>;
}

export function FilesPanel({
  runtime,
  threadId,
  trusted,
  hasActiveTurn,
  workbench,
  onOpenFile,
  onDownload,
}: FilesPanelProps) {
  const { t } = useTranslation();
  const [downloadError, setDownloadError] = useState<string | null>(null);
  const darkMode = useDarkMode();
  const dirty = Boolean(
    workbench.file && workbench.draft !== workbench.file.content,
  );

  const [query, setQuery] = useState("");
  const [browsing, setBrowsing] = useState(false);
  const matches = useFileMatches(runtime, threadId, query.trim() || null);

  const open = async (path: string) => {
    await onOpenFile(path);
    setBrowsing(false);
  };
  const rows = (entries: FileEntry[], depth: number): ReactNode =>
    entries.map((entry) => {
      const folder = workbench.folders[entry.path];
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
          {folder ? rows(folder, depth + 1) : null}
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
            ? matches
                .filter((entry) => entry.kind === "file")
                .map((entry) => (
                  <button key={entry.path} type="button" onClick={() => void open(entry.path)}>
                    <FileText size={14} aria-hidden="true" />
                    <strong>{entry.name}</strong>
                    <small>{entry.path.split("/").slice(0, -1).join("/")}</small>
                  </button>
                ))
            : rows(workbench.entries, 0)}
          {workbench.entriesTruncated && !query.trim() ? (
            <p className={styles.treeNotice}>
              {t(
                "inspector.files.truncated",
                "File list limited to the first 750 entries.",
              )}
            </p>
          ) : null}
        </div>
      </div>
    );
  }

  return (
      <div className={styles.fileEditor}>
        <header>
          <button
          type="button"
          onClick={() => setBrowsing(true)}
          aria-label={t("inspector.files.back", "All files")}
          title={t("inspector.files.back", "All files")}
        >
          <ChevronLeft size={16} />
        </button>
        <span title={workbench.file.path}>{workbench.file.path}</span>
          <div>
            {onDownload && <button type="button" onClick={() => {
              setDownloadError(null);
              void onDownload(workbench.file!.path).catch((error) => setDownloadError(error instanceof Error ? error.message : String(error)));
            }}>{t("inspector.files.download", "Download")}</button>}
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
              disabled={
                !trusted ||
                hasActiveTurn ||
                workbench.file.truncated ||
                !dirty ||
                workbench.loading
              }
            >
              {t("inspector.files.save", "Save")}
            </button>
          </div>
        </header>
        {/* Always there: the editor is the grid's third row. */}
        <div>
          {downloadError && <p role="alert">{downloadError}</p>}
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
                disabled={workbench.loading}
                onClick={() => void reload(workbench.file!.path)}
              >
                {t("inspector.files.reload", "Reload")}
              </button>
              <button
                type="button"
                disabled={!trusted || hasActiveTurn || workbench.loading}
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
            height="100%"
            language={languageFor(workbench.file.path)}
            value={workbench.draft}
            onChange={(value) => workbench.setDraft(value ?? "")}
            theme={darkMode ? "vs-dark" : "vs-light"}
            options={{
              minimap: { enabled: false },
              readOnly:
                !trusted || hasActiveTurn || workbench.file.truncated,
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
