import { useCallback, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import type { SettingsSectionId } from "../features/settings/settingsSections";
import { confirmAction } from "../platform/confirmAction";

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
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [settingsSection, setSettingsSection] =
    useState<SettingsSectionId>("general");
  const openSettings = useCallback((section: SettingsSectionId = "general") => {
    setSettingsSection(section);
    setSettingsOpen(true);
  }, []);
  const closeSettings = useCallback(() => setSettingsOpen(false), []);

  const confirmDiscardInspectorDraft = useCallback(async () => {
    if (
      inspectorDirty &&
      !(await confirmAction(
        t(
          "confirm.discardDraft.continue",
          "Discard the unsaved editor draft and continue? Your edits cannot be recovered.",
        ),
        {
          confirmLabel: t("confirm.discardDraft.confirm", "Discard draft"),
        },
      ))
    ) {
      return false;
    }
    setInspectorDirty(false);
    return true;
  }, [inspectorDirty, t]);
  const navigateTo = useCallback(
    async (nextDestination: DesktopDestination) => {
      if (!(await confirmDiscardInspectorDraft())) return false;
      setDestination(nextDestination);
      if (nextDestination !== "threads") setInspectorOpen(false);
      return true;
    },
    [confirmDiscardInspectorDraft],
  );

  const openInspector = useCallback((tab?: DesktopInspectorTab) => {
    if (tab) setInspectorTab(tab);
    setInspectorOpen(true);
  }, []);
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
      settingsOpen,
      setDestination,
      navigateTo,
      setSessionQuery,
      settingsSection,
      openSettings,
      closeSettings,
      openInspector,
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
      navigateTo,
      openInspector,
      settingsSection,
      openSettings,
      sessionQuery,
      settingsOpen,
      toggleInspector,
      confirmDiscardInspectorDraft,
    ],
  );
}
