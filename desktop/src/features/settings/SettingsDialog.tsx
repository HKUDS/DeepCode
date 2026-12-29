/**
 * Settings dialog — the dsh settings-chrome adaptation: a centered modal
 * with a left navigation rail, a content column, and a header carrying the
 * two document-level actions (where writes go, and opening the config file
 * itself). Sections come from `SETTINGS_SECTIONS`; the shell owns zero
 * section copy.
 */

import { FileText, X } from "lucide-react";
import { type RefObject, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import type {
  ConfigScope,
  JsonObject,
  Project,
  SettingsSnapshot,
} from "../../generated/app-server";
import { configScopeLabel } from "../../app/configScope";
import { Dialog } from "../../components/Dialog";
import type { ClientRuntime } from "../../rpc/contracts";
import {
  SETTINGS_SECTIONS,
  type SettingsSectionId,
  type SettingsSectionProps,
} from "./settingsSections";
import styles from "./SettingsDialog.module.css";

interface SettingsDialogProps {
  initialSection: SettingsSectionId;
  runtime: ClientRuntime;
  project: Project | null;
  settings: SettingsSnapshot | null;
  busy: boolean;
  /** The app's latest error: behind the dialog nobody would see it. */
  error: string | null;
  onRefresh(): Promise<void>;
  onUpdate(
    patch: JsonObject,
    scope: ConfigScope,
    riskAcknowledged?: boolean,
  ): Promise<boolean>;
  onRestoreThread: SettingsSectionProps["onRestoreThread"];
  onClose(): void;
  /** Where focus goes on close when the button that opened it is gone. */
  returnFocus?: RefObject<HTMLElement | null>;
}

export function SettingsDialog({
  initialSection,
  runtime,
  project,
  settings,
  busy,
  error,
  onRefresh,
  onUpdate,
  onRestoreThread,
  onClose,
  returnFocus,
}: SettingsDialogProps) {
  const { t } = useTranslation();
  const [activeId, setActiveId] = useState(initialSection);
  const openedRef = useRef<HTMLButtonElement | null>(null);
  const [scope, setScope] = useState<ConfigScope>("user");
  const [openError, setOpenError] = useState<string | null>(null);
  const [saveFailed, setSaveFailed] = useState(false);
  const canWriteProject = project?.trustState === "trusted";
  const effectiveScope: ConfigScope =
    scope === "project" && canWriteProject ? "project" : "user";
  const active =
    SETTINGS_SECTIONS.find((section) => section.id === activeId) ??
    SETTINGS_SECTIONS[0];
  const ActiveSection = active.component;

  useEffect(() => {
    // The server pushes settings.changed when the config file moves under
    // us (another window, an external editor). Refreshing only while the
    // dialog is mounted is the dsh refresh-if-loaded rule: an unopened
    // surface never fetches on background invalidations.
    let disposed = false;
    let unsubscribe: (() => void) | null = null;
    void runtime
      .onNotification((note) => {
        if (note.method === "settings.changed") void onRefresh();
      })
      .then((dispose) => {
        if (disposed) dispose();
        else unsubscribe = dispose;
      });
    return () => {
      disposed = true;
      unsubscribe?.();
    };
  }, [runtime, onRefresh]);

  const update: typeof onUpdate = async (...change) => {
    const saved = await onUpdate(...change);
    setSaveFailed(!saved);
    return saved;
  };
  const shownError = openError ?? (saveFailed ? error : null);

  const openConfigFile = async () => {
    if (!settings?.configPath) return;
    setOpenError(null);
    try {
      await runtime.openPath(settings.configPath);
    } catch (cause) {
      setOpenError(cause instanceof Error ? cause.message : String(cause));
    }
  };

  const configLabel =
    runtime.host?.nativeOpen === false
      ? t("settings.copyConfigPath", "Copy configuration path")
      : t("settings.openConfig", "Open configuration file");

  return (
    // The dialog is the outermost Escape layer: a nested editor that opens
    // later takes the key first, so dismissing it never tears down the
    // dialog around it. The agent model holds an unsaved draft, so a stray
    // press on the backdrop does not close it.
    <Dialog
      className={styles.dialog}
      backdropClassName={styles.backdrop}
      labelledBy="settings-dialog-title"
      onClose={onClose}
      returnFocus={returnFocus}
      initialFocus={openedRef}
    >
      <header className={styles.header}>
        <h1 id="settings-dialog-title">{t("settings.title", "Settings")}</h1>
        <div className={styles.headerActions}>
          {active.scoped ? (
            <label className={styles.scope}>
              {t("settings.writeTo", "Save to")}
              <select
                value={effectiveScope}
                onChange={(event) =>
                  setScope(event.target.value as ConfigScope)
                }
              >
                <option value="user">{configScopeLabel("user", t)}</option>
                <option value="project" disabled={!canWriteProject}>
                  {configScopeLabel("project", t)}
                </option>
              </select>
            </label>
          ) : null}
          <button
            className={styles.close}
            type="button"
            disabled={!settings?.configPath}
            aria-label={configLabel}
            title={configLabel}
            onClick={() => void openConfigFile()}
          >
            <FileText size={16} />
          </button>
          <button
            className={styles.close}
            type="button"
            aria-label={t("settings.close", "Close settings")}
            onClick={onClose}
          >
            <X size={16} />
          </button>
        </div>
      </header>
      {shownError ? (
        <p className={styles.openError} role="alert">
          {shownError}
        </p>
      ) : null}
      <div className={styles.body}>
        <nav
          className={styles.rail}
          aria-label={t("settings.sectionsNav", "Settings sections")}
        >
          {SETTINGS_SECTIONS.map((section) => {
            const Icon = section.icon;
            return (
              <button
                key={section.id}
                type="button"
                ref={section.id === active.id ? openedRef : undefined}
                className={styles.railButton}
                data-active={section.id === active.id}
                onClick={() => setActiveId(section.id)}
              >
                <Icon size={16} />
                {t(section.labelKey, section.label)}
              </button>
            );
          })}
        </nav>
        <div className={styles.content} key={active.id}>
          <ActiveSection
            runtime={runtime}
            project={project}
            settings={settings}
            busy={busy}
            scope={effectiveScope}
            onRefresh={onRefresh}
            onUpdate={update}
            onRestoreThread={onRestoreThread}
          />
        </div>
      </div>
    </Dialog>
  );
}
