/** About — keeping DeepCode up to date and finding out what is wrong. */

import { useTranslation } from "react-i18next";

import type { SettingsSectionProps } from "../settingsSections";
import { DiagnosticsCard } from "./DiagnosticsCard";
import { ServiceCard } from "./ServiceCard";
import { UpdatesCard } from "./UpdatesCard";
import styles from "../../management/ManagementWorkspace.module.css";

export function AboutSection({ runtime, project }: SettingsSectionProps) {
  const { t } = useTranslation();
  return (
    <>
      <UpdatesCard runtime={runtime} />
      <ServiceCard runtime={runtime} />
      <DiagnosticsCard runtime={runtime} project={project} />
      <p className={styles.note}>
        {t("settings.credits.body", "Agent preset icon: Uicons by Flaticon.")}
      </p>
    </>
  );
}
