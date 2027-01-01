import { type CSSProperties, useEffect, useState } from "react";

import {
  APPEARANCE_DEFAULTS,
  APPEARANCE_SETTINGS,
  THEME_PREFERENCES,
  type AppearanceState,
  type ThemePreference,
} from "../../app/appearance";
import {
  appendFamily,
  availableFontCandidates,
  type FontCandidate,
} from "../../app/fontCandidates";
import { useAppearance } from "../../app/useAppearance";
import { parseVsCodeTheme, ThemeImportError } from "../../app/importedTheme";
import { useTranslation } from "react-i18next";
import styles from "../management/ManagementWorkspace.module.css";
import { PageSettings } from "./PageSettings";
import { SettingRow } from "./SettingRow";
import themeStyles from "./AppearanceSettings.module.css";

// Record, not Partial — TypeScript fails the build if a palette is added to
// THEME_PREFERENCES without a name to show for it.
const THEME_LABELS: Record<ThemePreference, string> = {
  system: "System",
  light: "Light",
  dark: "Dark",
  paper: "Paper",
  midnight: "Midnight",
  claude: "Claude",
  "claude-dark": "Claude Dark",
  contrast: "High contrast",
  imported: "Imported theme",
};

function themeTranslationKey(preference: ThemePreference): string {
  const suffix = preference === "claude-dark" ? "claudeDark" : preference;
  return `settings.appearance.${suffix}`;
}

// The theme is picked from its cards; everything else is a row.
const ROWS = APPEARANCE_SETTINGS.filter((setting) => setting.key !== "theme");

const FONT_GROUPS = [
  {
    value: "Interface",
    key: "settings.appearance.fontGroup.interface",
    defaultValue: "Interface",
  },
  {
    value: "Monospace",
    key: "settings.appearance.fontGroup.monospace",
    defaultValue: "Monospace",
  },
  {
    value: "CJK",
    key: "settings.appearance.fontGroup.cjk",
    defaultValue: "CJK",
  },
] as const;

/**
 * Appearance controls, rendered from `APPEARANCE_SETTINGS`.
 *
 * The table owns each preference's label, range, validation and field copy, so
 * adding one is a row there rather than another block of near-identical JSX
 * here. Changes apply immediately and persist locally — these are per-machine
 * display choices, not project configuration, so there is nothing to save.
 */
export function AppearanceSettings() {
  const { appearance, set, update, reset } = useAppearance();
  const { t } = useTranslation();
  const [importError, setImportError] = useState<string | null>(null);
  // The installed set is probed once per mount — it does not change while the
  // settings page is open — and the probe is asynchronous because the engine's
  // only reliable answer, a `local()` font load, is.
  const [installed, setInstalled] = useState<FontCandidate[]>([]);
  useEffect(() => {
    void availableFontCandidates().then(setInstalled);
  }, []);
  const isDefault = Object.entries(APPEARANCE_DEFAULTS).every(
    ([key, value]) => appearance[key as keyof AppearanceState] === value,
  );

  const importTheme = async (file: File | null) => {
    if (!file) return;
    setImportError(null);
    try {
      if (file.size > 1_000_000) {
        throw new ThemeImportError(
          "settings.appearance.importTooLarge",
          "Theme files must be 1 MB or smaller.",
        );
      }
      const importedTheme = parseVsCodeTheme(await file.text(), file.name);
      update({ importedTheme, theme: "imported" });
    } catch (cause) {
      setImportError(
        cause instanceof ThemeImportError
          ? t(cause.key, cause.message, cause.values)
          : t(
              "settings.appearance.importFailed",
              "The theme could not be imported.",
            ),
      );
    }
  };

  return (
    <section className={styles.settingGroup}>
      <h2>{t("settings.appearance.title", "Appearance")}</h2>
      <div
        className={themeStyles.themes}
        role="group"
        aria-label={t("settings.appearance.theme", "Theme")}
      >
        {THEME_PREFERENCES.map((preference) => {
          const { importedTheme } = appearance;
          const imported = preference === "imported";
          if (imported && !importedTheme) return null;
          return (
            <button
              key={preference}
              type="button"
              aria-pressed={appearance.theme === preference}
              onClick={() => set("theme", preference)}
            >
              <span className={themeStyles.preview} aria-hidden="true">
                {(preference === "system" ? ["light", "dark"] : [preference]).map(
                  (sample) => (
                    <span
                      key={sample}
                      data-theme-sample={sample}
                      style={
                        imported ? (importedTheme?.tokens as CSSProperties) : undefined
                      }
                    >
                      <i />
                      <i />
                      <i />
                    </span>
                  ),
                )}
              </span>
              {imported && importedTheme
                ? importedTheme.name
                : t(themeTranslationKey(preference), THEME_LABELS[preference])}
            </button>
          );
        })}
      </div>

      <PageSettings />

      {ROWS.map((setting) => (
        <SettingRow
          key={setting.key}
          label={t(`settings.appearance.${setting.key}`, setting.label)}
          hint={setting.noteKey ? t(setting.noteKey, setting.description) : null}
        >
          {(id) => {
            const value = appearance[setting.key];
            if (setting.range) {
              const { min, max, step, unit } = setting.range;
              return (
                <span className={themeStyles.range}>
                  <input
                    id={id}
                    type="range"
                    min={min}
                    max={max}
                    step={step}
                    value={value as number}
                    onChange={(event) =>
                      set(
                        setting.key as "conversationWidth" | "fontSize",
                        Number(event.target.value),
                      )
                    }
                  />
                  <output htmlFor={id}>
                    {value as number}
                    {unit}
                  </output>
                </span>
              );
            }

            // The remaining settings are free-text family lists. Each edits the
            // key it was reached through, so the two cannot write each other.
            const fontKey = setting.key as "fontFamily" | "fontFamilyMono";
            return (
              <>
                <input
                  id={id}
                  type="text"
                  value={value as string}
                  placeholder={
                    setting.placeholder
                      ? t(setting.placeholder.key, setting.placeholder.fallback)
                      : undefined
                  }
                  onChange={(event) => set(fontKey, event.target.value)}
                />
                {installed.length > 0 ? (
                  <select
                    aria-label={t(
                      "settings.appearance.addInstalledFont",
                      "Add an installed font",
                    )}
                    value=""
                    onChange={(event) => {
                      if (!event.target.value) return;
                      set(
                        fontKey,
                        appendFamily(appearance[fontKey], event.target.value),
                      );
                    }}
                  >
                    <option value="">
                      {t(
                        "settings.appearance.addInstalledFont",
                        "Add an installed font…",
                      )}
                    </option>
                    {FONT_GROUPS.map((group) => {
                      const members = installed.filter(
                        (candidate) => candidate.group === group.value,
                      );
                      if (members.length === 0) return null;
                      return (
                        <optgroup
                          key={group.value}
                          label={t(group.key, group.defaultValue)}
                        >
                          {members.map((candidate) => (
                            <option
                              key={candidate.family}
                              value={candidate.family}
                            >
                              {candidate.family}
                            </option>
                          ))}
                        </optgroup>
                      );
                    })}
                  </select>
                ) : null}
              </>
            );
          }}
        </SettingRow>
      ))}

      <SettingRow
        label={t("settings.appearance.importTheme", "Import VS Code theme")}
        hint={
          appearance.importedTheme
            ? t(
                "settings.appearance.importedReady",
                "Imported {{name}} · {{base}} base",
                {
                  name: appearance.importedTheme.name,
                  base: t(
                    `settings.appearance.${appearance.importedTheme.base}`,
                    appearance.importedTheme.base,
                  ),
                },
              )
            : t(
                "settings.appearance.importHint",
                "Reads one local JSON/JSONC color-theme file. Theme includes and syntax colors are not imported.",
              )
        }
      >
        {(id) => (
          <label className={themeStyles.file}>
            {t("settings.appearance.chooseFile", "Choose a file…")}
            <input
              id={id}
              type="file"
              accept=".json,.jsonc,application/json"
              onChange={(event) => {
                const file = event.currentTarget.files?.[0] ?? null;
                event.currentTarget.value = "";
                void importTheme(file);
              }}
            />
          </label>
        )}
      </SettingRow>
      {importError ? (
        <p className={styles.errorBanner} role="alert">
          {importError}
        </p>
      ) : null}

      <footer className={styles.formActions}>
        <button type="button" disabled={isDefault} onClick={reset}>
          {t("settings.appearance.reset", "Reset to defaults")}
        </button>
      </footer>
    </section>
  );
}
