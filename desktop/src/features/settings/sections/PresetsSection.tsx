/**
 * Agent presets — the roster of compositions this deployment can start a
 * Session with. Presets are selected per Session (composer) and snapshotted
 * by value at selection; this section is the directory view of what exists,
 * with trust provenance made visible.
 */

import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { serviceText } from "../../../app/serviceText";
import type { AgentPresetEntry } from "../../../generated/app-server";
import type { SettingsSectionProps } from "../settingsSections";
import styles from "../../management/ManagementWorkspace.module.css";
import { presetText, presetTrustLabel } from "../../presets/presetPresentation";

export function PresetsSection({ runtime, project }: SettingsSectionProps) {
  const { t } = useTranslation();
  const projectId = project?.id ?? null;
  const [roster, setRoster] = useState<{
    projectId: string;
    entries: AgentPresetEntry[];
  } | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!projectId) return;
    let stale = false;
    runtime
      .request("preset/list", { projectId })
      .then((result) => {
        if (!stale) setRoster({ projectId, entries: result.presets });
      })
      .catch((cause) => {
        if (!stale) {
          setRoster({ projectId, entries: [] });
          setError(cause instanceof Error ? cause.message : String(cause));
        }
      });
    return () => {
      stale = true;
    };
  }, [projectId, runtime]);

  const entries = roster?.projectId === projectId ? roster.entries : [];

  return (
    <section className={styles.settingGroup}>
      <h2>{t("settings.presets.title", "Agent presets")}</h2>
      <p className={styles.note}>
        {t(
          "settings.presets.description",
          "A preset is a role with its own instructions and tools. Pick one in the composer before a Session starts; the Session keeps it as it was then.",
        )}{" "}
        {t(
          "settings.presets.noneBefore",
          "Add your own as Markdown files under",
        )}{" "}
        <code>.agents/presets/</code>{" "}
        {t("settings.presets.noneAfter", "in the project or your home directory.")}
      </p>
      {!projectId ? (
        <p className={styles.note}>
          {t("settings.presets.openProject", "Open a project to list its presets.")}
        </p>
      ) : null}
      {error ? <p className={styles.errorBanner}>{error}</p> : null}
      <div className={styles.rows}>
        {entries.map((entry) => (
          <article className={styles.row} key={entry.id}>
            <div>
              <h3>{presetText(entry, "name", t)}</h3>
              {entry.broken ? null : (
                <p>
                  {presetText(entry, "description", t) ||
                    t("settings.presets.noDescription", "No description.")}
                </p>
              )}
            </div>
            <span
              className={styles.badge}
              data-status={entry.broken ? "invalid" : undefined}
            >
              {presetTrustLabel(entry.trust, t)}
            </span>
            {entry.broken ? (
              <p className={styles.rowNotice}>{serviceText(entry.broken)}</p>
            ) : null}
          </article>
        ))}
      </div>
    </section>
  );
}
