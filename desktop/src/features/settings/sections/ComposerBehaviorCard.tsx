/**
 * Enter behavior while busy — dsh's `busyEnter` preference. Machine-local
 * (localStorage), applied immediately; Cmd/Ctrl+Enter always performs the
 * other verb so neither is ever more than one keystroke away.
 */

import {
  BUSY_ENTER_BEHAVIORS,
  useComposerBehavior,
  type BusyEnterBehavior,
} from "../../../app/composerBehavior";
import { useTranslation } from "react-i18next";
import { SettingRow } from "../SettingRow";

const BEHAVIOR_LABELS: Record<BusyEnterBehavior, string> = {
  steer: "Steer the active Turn",
  queue: "Queue for the next Turn",
};

export function ComposerBehaviorCard() {
  const { busyEnter, setBusyEnter } = useComposerBehavior();
  const { t } = useTranslation();
  return (
    <SettingRow
      label={t("settings.composer.label", "While a Turn is running, Enter…")}
      hint={t(
        "settings.composer.note",
        "Cmd/Ctrl+Enter uses the other behavior. When idle, Enter always sends.",
      )}
    >
      {(id) => (
        <select
          id={id}
          value={busyEnter}
          onChange={(event) =>
            setBusyEnter(event.target.value as BusyEnterBehavior)
          }
        >
          {BUSY_ENTER_BEHAVIORS.map((behavior) => (
            <option key={behavior} value={behavior}>
              {t(`settings.composer.${behavior}`, BEHAVIOR_LABELS[behavior])}
            </option>
          ))}
        </select>
      )}
    </SettingRow>
  );
}
