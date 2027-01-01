import { Rows3 } from "lucide-react";
import { useTranslation } from "react-i18next";

import {
  transcriptModes,
  type TranscriptMode,
} from "../thread/transcriptMode";
import styles from "./TranscriptModePicker.module.css";

interface TranscriptModePickerProps {
  mode: TranscriptMode;
  onChange(mode: TranscriptMode): void;
}

export function TranscriptModePicker({
  mode,
  onChange,
}: TranscriptModePickerProps) {
  const { t } = useTranslation();
  return (
    <label
      className={styles.picker}
      title={t(
        "composer.transcript.title",
        "Transcript detail · Ctrl+O cycles modes",
      )}
    >
      <Rows3 size={16} aria-hidden="true" />
      <span>{t("composer.transcript.label", "Transcript detail")}</span>
      <select
        aria-label={t("composer.transcript.label", "Transcript detail")}
        value={mode}
        onChange={(event) => onChange(event.target.value as TranscriptMode)}
      >
        {transcriptModes.map((value) => (
          <option key={value} value={value}>
            {t(
              `composer.transcript.${value}`,
              value[0].toUpperCase() + value.slice(1),
            )}
          </option>
        ))}
      </select>
    </label>
  );
}
