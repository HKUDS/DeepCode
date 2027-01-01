import { useState } from "react";
import { useTranslation } from "react-i18next";

import { NOTICES_POSSIBLE, sessionNotices } from "../../../app/sessionNotices";
import { Switch } from "../../../components/Switch";
import { SettingRow } from "../SettingRow";

/** Whether the system tells about Sessions while DeepCode is out of sight. */
export function NoticesCard() {
  const { t } = useTranslation();
  const on = sessionNotices.use();
  const [refused, setRefused] = useState(
    () => NOTICES_POSSIBLE && Notification.permission === "denied",
  );
  if (!NOTICES_POSSIBLE) return null;
  const label = t("settings.notices.label", "Tell me about Sessions");
  return (
    <SettingRow
      label={label}
      hint={
        refused
          ? t(
              "settings.notices.refused",
              "This browser blocks notices from DeepCode. Allow them in the site's settings first.",
            )
          : t(
              "settings.notices.hint",
              "A system notice when one needs your answer, finishes or stops on an error while you are elsewhere.",
            )
      }
    >
      {() => (
        <Switch
          checked={on && !refused}
          label={label}
          onChange={(wanted) => {
            if (!wanted) {
              sessionNotices.set(false);
              return;
            }
            void Notification.requestPermission().then((answer) => {
              setRefused(answer === "denied");
              sessionNotices.set(answer === "granted");
            });
          }}
        />
      )}
    </SettingRow>
  );
}
