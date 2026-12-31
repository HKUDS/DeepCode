/**
 * Settings section registry — the dialog shell renders whatever is listed
 * here and owns no section knowledge of its own (the dsh composition rule,
 * sized for a single desktop app: an array, not a plugin slot system).
 * Adding a section is one entry + one component; the shell never changes.
 */

import type { ComponentType } from "react";
import type { LucideIcon } from "lucide-react";
import { Archive, Bot, Database, Fish, Info, Palette, Settings as SettingsIcon } from "lucide-react";

import type {
  ConfigScope,
  JsonObject,
  Project,
  SettingsSnapshot,
} from "../../generated/app-server";
import type { ClientRuntime } from "../../rpc/contracts";
import { CompanionSettings } from "../pet/CompanionSettings";
import { AppearanceSettings } from "./AppearanceSettings";
import { AboutSection } from "./sections/AboutSection";
import { ArchivedSection } from "./sections/ArchivedSection";
import { GeneralSection } from "./sections/GeneralSection";
import { ModelsSection } from "./sections/ModelsSection";
import { PresetsSection } from "./sections/PresetsSection";

export type SettingsSectionId = "general" | "appearance" | "companion" | "models" | "agent-presets" | "archived" | "about";

/** Everything a section may need; each uses the subset it cares about. */
export interface SettingsSectionProps {
  runtime: ClientRuntime;
  project: Project | null;
  settings: SettingsSnapshot | null;
  busy: boolean;
  /** The dialog-level "write changes to" choice, already trust-checked. */
  scope: ConfigScope;
  onRefresh(): Promise<void>;
  onUpdate(
    patch: JsonObject,
    scope: ConfigScope,
    riskAcknowledged?: boolean,
  ): Promise<boolean>;
  /** Whether leaving the section now would drop typed settings. */
  onUnsaved(unsaved: boolean): void;
  onRestoreThread(threadId: string): Promise<void>;
  /** Leave Settings for a new Session with this in its message box. */
  onTry(prompt: string): void;
}

export interface SettingsSection {
  id: SettingsSectionId;
  order: number;
  /** i18n key; `label` is the English source of truth (the defaultValue). */
  labelKey: string;
  label: string;
  icon: LucideIcon;
  component: ComponentType<SettingsSectionProps>;
  /** Its settings can be kept for one project instead of for all. */
  scoped?: boolean;
}

const SECTIONS: readonly SettingsSection[] = [
  {
    id: "general",
    order: 0,
    labelKey: "settings.section.general",
    label: "General",
    icon: SettingsIcon,
    component: GeneralSection,
    scoped: true,
  },
  {
    id: "models",
    order: 10,
    labelKey: "settings.section.models",
    label: "Models",
    icon: Database,
    component: ModelsSection,
    scoped: true,
  },
  {
    id: "appearance",
    order: 5,
    labelKey: "settings.appearance.title",
    label: "Appearance",
    icon: Palette,
    component: AppearanceSettings,
  },
  {
    id: "companion",
    order: 6,
    labelKey: "pet.title",
    label: "Companion",
    icon: Fish,
    component: CompanionSettings,
  },
  {
    id: "agent-presets",
    order: 20,
    labelKey: "settings.section.presets",
    label: "Agent presets",
    icon: Bot,
    component: PresetsSection,
  },
  {
    id: "archived",
    order: 30,
    labelKey: "settings.section.archived",
    label: "Archived",
    icon: Archive,
    component: ArchivedSection,
  },
  {
    id: "about",
    order: 40,
    labelKey: "settings.section.about",
    label: "About",
    icon: Info,
    component: AboutSection,
  },
];

export const SETTINGS_SECTIONS: readonly SettingsSection[] = [...SECTIONS].sort(
  (left, right) => left.order - right.order,
);
