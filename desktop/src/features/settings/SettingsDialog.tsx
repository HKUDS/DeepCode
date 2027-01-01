/**
 * Settings dialog — the dsh settings-chrome adaptation: a centered modal
 * with a left navigation rail, a content column, and a header carrying the
 * two document-level actions (where writes go, and opening the config file
 * itself). Sections come from `SETTINGS_SECTIONS`; the shell owns zero
 * section copy.
 */

import { FileText, X } from "lucide-react";
import {
  type RefObject,
  useCallback,
  useEffect,
  useRef,
  useState,
} from "react";
import { useTranslation } from "react-i18next";

import type {
  ConfigScope,
  JsonObject,
  Project,
  SettingsSnapshot,
} from "../../generated/app-server";
import { configScopeLabel } from "../../app/configScope";
import { confirmDiscard } from "../../app/useUnsavedEdits";
import { Dialog } from "../../components/Dialog";
import { runtimeNoticeText } from "../../components/runtimeNoticeText";
import type { BridgeError, ClientRuntime } from "../../rpc/contracts";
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
  error: BridgeError | null;
  onRefresh(): Promise<void>;
  onUpdate(
    patch: JsonObject,
    scope: ConfigScope,
    riskAcknowledged?: boolean,
  ): Promise<boolean>;
  onRestoreThread: SettingsSectionProps["onRestoreThread"];
  onTry: SettingsSectionProps["onTry"];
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
  onTry,
  onClose,
  returnFocus,
}: SettingsDialogProps) {
  const { t } = useTranslation();
  const [activeId, setActiveId] = useState(initialSection);
  const openedRef = useRef<HTMLButtonElement | null>(null);
  const [scope, setScope] = useState<ConfigScope>("user");
  const [openError, setOpenError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [saveFailed, setSaveFailed] = useState(false);
  const [saveError, setSaveError] = useState<BridgeError | null>(null);
  const canWriteProject = project?.trustState === "trusted";
  const effectiveScope: ConfigScope =
    scope === "project" && canWriteProject ? "project" : "user";
  const active =
    SETTINGS_SECTIONS.find((section) => section.id === activeId) ??
    SETTINGS_SECTIONS[0];
  const ActiveSection = active.component;

  const unread = settings === null;
  useEffect(() => {
    // The reason may have been dismissed with the app's notice: ask again.
    if (unread) void onRefresh();
  }, [unread, onRefresh]);

  // The app forgets its error at the next refresh; the reason a save failed
  // stays here until the next save. A broken file is shown below as long as
  // it is broken.
  if (saveFailed && error) {
    setSaveFailed(false);
    if (error.code !== "CONFIG_INVALID") setSaveError(error);
  }
  const update: typeof onUpdate = async (...change) => {
    setSaveError(null);
    const saved = await onUpdate(...change);
    setSaveFailed(!saved);
    return saved;
  };
  const unsaved = useRef(false);
  const noteUnsaved = useCallback((value: boolean) => {
    unsaved.current = value;
  }, []);
  const leaveSection = async (go: () => void) => {
    if (!unsaved.current || (await confirmDiscard(t))) go();
  };
  const close = () =>
    leaveSection(() => {
      // Escape takes a field away without a blur, and some save on blur.
      if (document.activeElement instanceof HTMLElement)
        document.activeElement.blur();
      onClose();
    });
  const errorText = ({ code, message }: BridgeError) =>
    code === "CONFLICT"
      ? t(
          "settings.saveConflict",
          "Not saved: the settings changed in the meantime. Try again.",
        )
      : code === "CONFIG_INVALID"
        ? t(
            "settings.configInvalid",
            "The configuration needs a fix: {{message}}",
            { message },
          )
        : runtimeNoticeText(
            code,
            message,
            { serviceOffline: false, browser: runtime.host?.kind === "browser" },
            t,
          )[1];
  const readError = unread || error?.code === "CONFIG_INVALID" ? error : null;
  const failure = saveError ?? readError;
  const shownError = openError ?? (failure ? errorText(failure) : null);

  useEffect(() => {
    if (!copied) return;
    const timeout = window.setTimeout(() => setCopied(false), 1600);
    return () => window.clearTimeout(timeout);
  }, [copied]);

  const copiesPath = runtime.host?.nativeOpen === false;
  const openConfigFile = async () => {
    setOpenError(null);
    try {
      // A file that cannot be read is the one to open, so ask for its path.
      const path =
        settings?.configPath ??
        (await runtime.request("diagnostics/read", {})).diagnostics.userConfigPath;
      await runtime.openPath(path);
      setCopied(copiesPath);
    } catch (cause) {
      setOpenError(cause instanceof Error ? cause.message : String(cause));
    }
  };

  const configLabel = copiesPath
    ? t("settings.copyConfigPath", "Copy configuration path")
    : t("settings.openConfig", "Open configuration file");

  return (
    // The dialog is the outermost Escape layer: a nested editor that opens
    // later takes the key first, so dismissing it never tears down the
    // dialog around it. The agent model may hold an unsaved draft: a stray
    // press on the backdrop does not close it, and other ways out ask first.
    <Dialog
      className={styles.dialog}
      backdropClassName={styles.backdrop}
      labelledBy="settings-dialog-title"
      onClose={() => void close()}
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
          <span className={styles.scope} role="status">
            {copied ? t("markdown.copied", "Copied") : null}
          </span>
          <button
            className={styles.close}
            type="button"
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
            onClick={() => void close()}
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
                onClick={() => {
                  if (section.id === active.id) return;
                  void leaveSection(() => setActiveId(section.id));
                }}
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
            onUnsaved={noteUnsaved}
            onRestoreThread={onRestoreThread}
            onTry={onTry}
          />
        </div>
      </div>
    </Dialog>
  );
}
