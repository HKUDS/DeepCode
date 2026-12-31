import {
  ChevronRight,
  Folder,
  FolderClock,
  FolderMinus,
  FolderOpen,
  FolderX,
  MoreHorizontal,
  Pencil,
  ShieldAlert,
  ShieldCheck,
  ShieldOff,
} from "lucide-react";
import { useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import type { Mood } from "../../app/attention";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { Menu } from "../../components/Menu";
import type { Project } from "../../generated/app-server";
import { MOOD_LABELS } from "../pet/moodLabels";
import { RenameForm } from "./RenameForm";
import styles from "./DesktopSidebar.module.css";
import row from "./SessionRow.module.css";

export interface ProjectActions {
  onRenameProject(projectId: string, name: string): Promise<void>;
  onTrustProject(projectId: string, trusted: boolean): void;
  onRemoveProject(projectId: string): void;
}

interface ProjectRowProps extends ProjectActions {
  /** Null for the Sessions whose folder is not known. */
  project: Project | null;
  name: string;
  description: string;
  /** Shown after its name when another project has the same one. */
  folder?: string;
  active: boolean;
  expanded: boolean;
  /** The id of the list it folds. */
  controls: string;
  /** The most pressing of its folded Sessions, if any has news. */
  mood?: Mood;
  /** One of its Sessions is at work or waiting for an answer. */
  working: boolean;
  busy: boolean;
  onOpen(): void;
}

export function ProjectRow({
  project,
  name,
  description,
  folder,
  active,
  expanded,
  controls,
  mood,
  working,
  busy,
  onOpen,
  onRenameProject,
  onTrustProject,
  onRemoveProject,
}: ProjectRowProps) {
  const { t } = useTranslation();
  const rootRef = useRef<HTMLDivElement | null>(null);
  const moreRef = useRef<HTMLButtonElement | null>(null);
  const [mode, setMode] = useState<"closed" | "menu" | "remove">("closed");
  const [draft, setDraft] = useState<string | null>(null);
  const missing = project !== null && !project.folderExists;
  const trusted = project?.trustState === "trusted";
  const Icon = !project
    ? FolderClock
    : missing
      ? FolderX
      : active
        ? FolderOpen
        : Folder;

  if (project && draft !== null) {
    return (
      <RenameForm
        icon={<Icon size={16} aria-hidden="true" />}
        name={name}
        draft={draft}
        label={t("sidebar.project.rename", "Rename project")}
        saveLabel={t("sidebar.project.saveName", "Save project name")}
        cancelLabel={t("sidebar.project.cancelRename", "Cancel project rename")}
        busy={busy}
        returnFocus={moreRef}
        onDraft={setDraft}
        onRename={(next) => onRenameProject(project.id, next)}
        onClose={() => setDraft(null)}
      />
    );
  }

  return (
    <div className={`${row.row} ${styles.projectRow}`} ref={rootRef}>
      <button
        type="button"
        className={styles.projectButton}
        data-active={active}
        data-static={!project || undefined}
        aria-expanded={expanded}
        aria-controls={controls}
        onClick={onOpen}
        title={
          missing
            ? `${project.canonicalPath}\n${t("sidebar.project.missingHint", "This folder was moved or deleted.")}`
            : (project?.canonicalPath ?? description)
        }
      >
        <Icon size={16} />
        <strong>{name}</strong>{" "}
        {folder ? <small className={styles.folder}>{folder}</small> : null}{" "}
        {missing ? (
          <small>{t("sidebar.project.missing", "Missing")}</small>
        ) : null}
        {project && !trusted ? (
          <ShieldAlert
            size={14}
            className={styles.untrusted}
            aria-label={t("sidebar.projectUntrusted", "Project not trusted")}
          />
        ) : null}
        <span className={styles.rowEnd}>
          {mood ? (
            <span
              className={row.beacon}
              data-status={mood === "working" ? "running" : mood}
              role="img"
              aria-label={t(`mood.${mood}`, MOOD_LABELS[mood])}
            />
          ) : null}
          <ChevronRight
            size={14}
            className={styles.disclosure}
            aria-hidden="true"
          />
        </span>
      </button>
      {project ? (
        <button
          ref={moreRef}
          className={row.moreButton}
          type="button"
          onClick={() => setMode((current) => (current === "closed" ? "menu" : "closed"))}
          disabled={busy}
          aria-label={t("sidebar.project.actionsFor", "Project actions for {{name}}", { name })}
          aria-expanded={mode !== "closed"}
          aria-haspopup="menu"
        >
          <MoreHorizontal size={16} />
        </button>
      ) : null}

      {project && mode === "menu" ? (
        <Menu
          label={t("session.actions", "Actions for {{title}}", { title: name })}
          button={moreRef}
          within={rootRef}
          onClose={() => setMode("closed")}
        >
          <button
            type="button"
            role="menuitem"
            onClick={() => {
              setMode("closed");
              setDraft(name);
            }}
          >
            <Pencil size={14} />
            {t("session.renameAction", "Rename")}
          </button>
          <button
            type="button"
            role="menuitem"
            onClick={() => {
              setMode("closed");
              onTrustProject(project.id, !trusted);
            }}
          >
            {trusted ? <ShieldOff size={14} /> : <ShieldCheck size={14} />}
            {trusted
              ? t("sidebar.project.untrust", "Stop trusting this folder")
              : t("sidebar.project.trust", "Trust this folder")}
          </button>
          <button
            type="button"
            role="menuitem"
            onClick={() => setMode("remove")}
            disabled={working}
            title={
              working
                ? t(
                    "sidebar.project.removeBlocked",
                    "Stop active work in this project before removing it.",
                  )
                : undefined
            }
          >
            <FolderMinus size={14} />
            {t("sidebar.project.remove", "Remove from the list")}
          </button>
        </Menu>
      ) : null}

      {project && mode === "remove" ? (
        <ConfirmDialog
          title={t("sidebar.project.removeTitle", "Remove “{{name}}” from the list?", { name })}
          confirmLabel={t("sidebar.project.remove", "Remove from the list")}
          cancelLabel={t("session.cancel", "Cancel")}
          busy={busy}
          returnFocus={moreRef}
          onCancel={() => setMode("closed")}
          onConfirm={() => {
            setMode("closed");
            onRemoveProject(project.id);
          }}
        >
          {t(
            "sidebar.project.removeNote",
            "Nothing on disk is deleted. Its Sessions are kept and come back when you open the folder again.",
          )}
        </ConfirmDialog>
      ) : null}
    </div>
  );
}
