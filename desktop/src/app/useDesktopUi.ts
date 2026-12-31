import { useCallback, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import type { SettingsSectionId } from "../features/settings/settingsSections";
import { confirmDiscard } from "./useUnsavedEdits";

export type DesktopDestination =
  | "threads"
  | "automations"
  | "skills"
  | "plugins"
  | "mcp";
export type DesktopInspectorTab =
  | "changes"
  | "files"
  | "artifacts"
  | "tests"
  | "terminal"
  | "details";

export interface DesktopUiState {
  destination: DesktopDestination;
  sessionQuery: string;
  inspectorOpen: boolean;
  inspectorTab: DesktopInspectorTab;
  inspectorDirty: boolean;
  /** A file the review panel is asked to open, until it has. */
  requestedFile: string | null;
  /** The settings dialog overlays the current destination (dsh style). */
  settingsOpen: boolean;
}

export interface DesktopUiController extends DesktopUiState {
  setDestination(destination: DesktopDestination): void;
  navigateTo(destination: DesktopDestination): Promise<boolean>;
  setSessionQuery(query: string): void;
  settingsSection: SettingsSectionId;
  openSettings(section?: SettingsSectionId): void;
  closeSettings(): void;
  openInspector(tab?: DesktopInspectorTab): void;
  /** Show a file of the Session's folder in the review panel. */
  openFile(path: string): void;
  fileOpened(): void;
  closeInspector(): Promise<void>;
  toggleInspector(): Promise<void>;
  setInspectorTab(tab: DesktopInspectorTab): void;
  setInspectorDirty(dirty: boolean): void;
  confirmDiscardInspectorDraft(): Promise<boolean>;
}

export function useDesktopUi(): DesktopUiController {
  const { t } = useTranslation();
  const [destination, setDestination] = useState<DesktopDestination>("threads");
  const [sessionQuery, setSessionQuery] = useState("");
  const [inspectorOpen, setInspectorOpen] = useState(false);
  const [inspectorTab, setInspectorTab] =
    useState<DesktopInspectorTab>("changes");
  const [inspectorDirty, setInspectorDirty] = useState(false);
  const [requestedFile, setRequestedFile] = useState<string | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [settingsSection, setSettingsSection] =
    useState<SettingsSectionId>("general");
  const openSettings = useCallback((section: SettingsSectionId = "general") => {
    setSettingsSection(section);
    setSettingsOpen(true);
  }, []);
  const closeSettings = useCallback(() => setSettingsOpen(false), []);

  // The draft stays guarded until its form is really gone and says so: the
  // step that was asked for may still be called off.
  const confirmDiscardInspectorDraft = useCallback(
    async () => !inspectorDirty || (await confirmDiscard(t)),
    [inspectorDirty, t],
  );
  const navigateTo = useCallback(
    async (nextDestination: DesktopDestination) => {
      // On this page already: its form stays, so there is nothing to ask.
      if (nextDestination === destination && destination !== "threads") {
        return true;
      }
      if (!(await confirmDiscardInspectorDraft())) return false;
      setDestination(nextDestination);
      if (nextDestination !== "threads") setInspectorOpen(false);
      return true;
    },
    [confirmDiscardInspectorDraft, destination],
  );

  const openInspector = useCallback((tab?: DesktopInspectorTab) => {
    if (tab) setInspectorTab(tab);
    setInspectorOpen(true);
  }, []);
  const openFile = useCallback(
    (path: string) => {
      setRequestedFile(path);
      openInspector("files");
    },
    [openInspector],
  );
  const fileOpened = useCallback(() => setRequestedFile(null), []);
  const closeInspector = useCallback(async () => {
    if (await confirmDiscardInspectorDraft()) setInspectorOpen(false);
  }, [confirmDiscardInspectorDraft]);
  const toggleInspector = useCallback(async () => {
    if (inspectorOpen) {
      if (await confirmDiscardInspectorDraft()) setInspectorOpen(false);
      return;
    }
    setInspectorOpen(true);
  }, [confirmDiscardInspectorDraft, inspectorOpen]);

  return useMemo(
    () => ({
      destination,
      sessionQuery,
      inspectorOpen,
      inspectorTab,
      inspectorDirty,
      requestedFile,
      settingsOpen,
      setDestination,
      navigateTo,
      setSessionQuery,
      settingsSection,
      openSettings,
      closeSettings,
      openInspector,
      openFile,
      fileOpened,
      closeInspector,
      toggleInspector,
      setInspectorTab,
      setInspectorDirty,
      confirmDiscardInspectorDraft,
    }),
    [
      closeInspector,
      closeSettings,
      destination,
      inspectorOpen,
      inspectorTab,
      inspectorDirty,
      requestedFile,
      navigateTo,
      openInspector,
      openFile,
      fileOpened,
      settingsSection,
      openSettings,
      sessionQuery,
      settingsOpen,
      toggleInspector,
      confirmDiscardInspectorDraft,
    ],
  );
}
