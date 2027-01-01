/**
 * Default agent preset for NEW Sessions (dsh's `agent-presets.default`).
 * Writes `agents.defaults.defaultPreset`; the application layer resolves it
 * at Session creation through the same by-value snapshot an explicit pick
 * uses, so running Sessions keep the preset they began with.
 */

import { useEffect, useState } from "react";

import type { AgentPresetEntry } from "../../../generated/app-server";
import type { SettingsSectionProps } from "../settingsSections";
import { useTranslation } from "react-i18next";
import { SettingRow } from "../SettingRow";
import { presetText, presetTrustLabel } from "../../presets/presetPresentation";

/** Not a name a preset can have. */
const INHERIT = "*";

export function DefaultPresetCard({
  runtime,
  project,
  settings,
  busy,
  scope,
  onUpdate,
}: SettingsSectionProps) {
  const { t } = useTranslation();
  const projectId = project?.id ?? null;
  const [roster, setRoster] = useState<{
    projectId: string;
    entries: AgentPresetEntry[];
  } | null>(null);

  useEffect(() => {
    if (!projectId) return;
    let stale = false;
    runtime
      .request("preset/list", { projectId })
      .then((result) => {
        if (!stale) setRoster({ projectId, entries: result.presets });
      })
      .catch(() => {
        if (!stale) setRoster({ projectId, entries: [] });
      });
    return () => {
      stale = true;
    };
  }, [projectId, runtime]);

  const entries = roster?.projectId === projectId ? roster.entries : [];
  const inProject = scope === "project";
  const selection = inProject
    ? (settings?.projectDefaultPreset ?? INHERIT)
    : (settings?.userDefaultPreset ?? "");
  // The configured id may name a preset this project cannot see; keep it
  // selectable so the row shows the truth instead of silently blanking.
  const known = entries.some((entry) => entry.id === selection);

  return (
    <SettingRow
      label={t("settings.preset.label", "Agent preset for new Sessions")}
      hint={t(
        "settings.preset.note",
        "The agent preset a Session starts with. A blank Session can still change it from the composer.",
      )}
    >
      {(id) => (
        <select
          id={id}
          value={selection}
          disabled={!settings}
          aria-busy={busy}
          onChange={(event) => {
            // An empty name in a project's file says "none here"; null leaves
            // the choice out of the file.
            const { value } = event.target;
            const defaultPreset =
              value === INHERIT || (!value && !inProject) ? null : value;
            void onUpdate({ agents: { defaults: { defaultPreset } } }, scope);
          }}
        >
          {inProject ? (
            <option value={INHERIT}>
              {t("settings.permissions.inherit", "Inherit user default")}
            </option>
          ) : null}
          <option value="">{t("settings.preset.none", "None")}</option>
          {selection && selection !== INHERIT && !known ? (
            <option value={selection}>
              {t("settings.preset.notFound", "{{id}} · not found here", {
                id: selection,
              })}
            </option>
          ) : null}
          {entries.map((entry) => (
            <option key={entry.id} value={entry.id} disabled={!!entry.broken}>
              {presetText(entry, "name", t)} · {presetTrustLabel(entry.trust, t)}
            </option>
          ))}
        </select>
      )}
    </SettingRow>
  );
}
