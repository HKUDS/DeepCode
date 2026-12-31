/**
 * Default Session access — extracted from the old SettingsPage with the
 * full-access risk acknowledgement chain intact (confirm here, dispatcher
 * check server-side, frozen per-turn snapshot beyond that).
 */

import type {
  ConfigScope,
  ExecutionAccessPreset,
  JsonObject,
  SettingsSnapshot,
} from "../../../generated/app-server";
import {
  ACCESS_PRESET_OPTIONS,
  settingsDefaultAccessLabel,
} from "../../../app/accessPreset";
import { confirmAction } from "../../../platform/confirmAction";
import { useTranslation } from "react-i18next";
import { SettingRow } from "../SettingRow";
import styles from "../../management/ManagementWorkspace.module.css";

interface PermissionCardProps {
  settings: SettingsSnapshot | null;
  busy: boolean;
  scope: ConfigScope;
  onUpdate(
    patch: JsonObject,
    scope: ConfigScope,
    riskAcknowledged?: boolean,
  ): Promise<boolean>;
}

export function PermissionCard({
  settings,
  busy,
  scope,
  onUpdate,
}: PermissionCardProps) {
  const { t } = useTranslation();
  const accessPreset =
    scope === "project"
      ? (settings?.projectAccessPreset ?? null)
      : (settings?.userAccessPreset ?? null);
  const defaultAccessLabel = settingsDefaultAccessLabel(settings, t);
  const source = settings?.resolvedDefaultSecuritySource;
  const ignored = settings?.ignoredProjectSecurity ?? [];
  // Full access and the sandbox are the user's alone to choose; a default
  // access is something a project may only make stricter. Each gets a note.
  const ignoredBoundaries = ignored.filter(
    (name) => name === "accessPreset" || name === "sandbox",
  );
  const ignoresLooserAccess = ignored.includes("looserAccess");

  const choose = async (accessPreset: ExecutionAccessPreset | null) => {
    if (
      accessPreset === "full_access" &&
      !(await confirmAction(
        t(
          "settings.permissions.fullAccessConfirm",
          "Full access becomes the default for Sessions without an override. Tools may run without approval and outside the workspace sandbox.",
        ),
        {
          title: t(
            "settings.permissions.fullAccessTitle",
            "Use Full access by default?",
          ),
          kind: "warning",
          confirmLabel: t(
            "settings.permissions.fullAccessSave",
            "Save Full access default",
          ),
          cancelLabel: t("settings.permissions.cancel", "Cancel"),
        },
      ))
    ) {
      return;
    }
    await onUpdate(
      { security: { accessPreset } },
      scope,
      accessPreset === "full_access",
    );
  };

  return (
    <>
      <SettingRow
        label={t("settings.permissions.label", "Default Session access")}
        hint={t(
          "settings.permissions.effective",
          "Effective default: {{label}} · source: {{source}}. A Session with its own choice keeps it.",
          {
            label: defaultAccessLabel,
            source: source
              ? t(
                  `settings.permissions.source.${source}`,
                  source.replaceAll("_", " "),
                )
              : t("settings.permissions.source.loading", "loading"),
          },
        )}
      >
        {(id) => (
          <select
            id={id}
            value={accessPreset ?? ""}
            // Not while busy: a disabled control loses the keyboard focus.
            disabled={!settings}
            aria-busy={busy}
            onChange={(event) =>
              void choose(
                (event.target.value as ExecutionAccessPreset | "") || null,
              )
            }
          >
            <option value="">
              {scope === "project"
                ? t("settings.permissions.inherit", "Inherit user default")
                : settings?.userAccessPreset || source?.startsWith("project")
                  ? t("settings.permissions.fallbackPlain", "Default")
                  : t(
                      "settings.permissions.fallback",
                      "Default · {{label}}",
                      { label: defaultAccessLabel },
                    )}
            </option>
            {ACCESS_PRESET_OPTIONS.map((option) => {
              // A project's settings file comes with its repository, so it
              // cannot make Full access the default (the server refuses it).
              const userOnly =
                scope === "project" && option.value === "full_access";
              // Nor can it be less strict than the user's own default.
              const looserThanUser =
                scope === "project" &&
                option.value === "ask" &&
                settings?.userAccessPreset === "read_only";
              const label = t(`access.preset.${option.value}`, option.label);
              return (
                <option
                  key={option.value}
                  value={option.value}
                  disabled={userOnly || looserThanUser}
                >
                  {userOnly
                    ? t(
                        "settings.permissions.fullAccessUserOnly",
                        "{{label}} · user settings or one Session only",
                        { label },
                      )
                    : looserThanUser
                      ? t(
                          "settings.permissions.looserThanUser",
                          "{{label}} · less strict than your user default",
                          { label },
                        )
                      : label}
                </option>
              );
            })}
          </select>
        )}
      </SettingRow>
      {ignoredBoundaries.length > 0 ? (
        <p className={styles.note} role="status">
          {t(
            "settings.permissions.ignored",
            "This project's deepcode_config.json asks for {{what}}. DeepCode ignores that: a project's settings file comes with its repository. Choose Full access in user settings or for one Session.",
            {
              what: ignoredBoundaries
                .map((name) =>
                  name === "accessPreset"
                    ? t("settings.permissions.ignored.accessPreset", "Full access")
                    : t(
                        "settings.permissions.ignored.sandbox",
                        "the sandbox off",
                      ),
                )
                .join(t("settings.permissions.ignored.and", " and ")),
            },
          )}
        </p>
      ) : null}
      {ignoresLooserAccess ? (
        <p className={styles.note} role="status">
          {t(
            "settings.permissions.ignoredLooserAccess",
            "This project's deepcode_config.json asks for a default access less strict than yours. DeepCode ignores that: a project's settings file can make your settings stricter, not looser. Change the default in your user settings.",
          )}
        </p>
      ) : null}
    </>
  );
}
