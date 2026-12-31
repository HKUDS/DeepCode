/** General — what new Sessions start with, then how the interface behaves. */

import { useTranslation } from "react-i18next";

import type { SettingsSectionProps } from "../settingsSections";
import { ComposerBehaviorCard } from "./ComposerBehaviorCard";
import { LanguageCard } from "./LanguageCard";
import { DefaultPresetCard } from "./DefaultPresetCard";
import { GoalCheckingCard } from "./GoalCheckingCard";
import { NoticesCard } from "./NoticesCard";
import { PermissionCard } from "./PermissionCard";
import styles from "../../management/ManagementWorkspace.module.css";

export function GeneralSection(props: SettingsSectionProps) {
  const { t } = useTranslation();
  return (
    <>
      <section className={styles.settingGroup}>
        <h2>{t("settings.group.sessions", "Sessions")}</h2>
        <PermissionCard {...props} />
        <DefaultPresetCard {...props} />
        <GoalCheckingCard {...props} />
      </section>
      <section className={styles.settingGroup}>
        <h2>{t("settings.group.interface", "Interface")}</h2>
        <LanguageCard />
        <ComposerBehaviorCard />
        <NoticesCard />
      </section>
    </>
  );
}
