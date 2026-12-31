import { useState } from "react";
import { useTranslation } from "react-i18next";

import {
  BACKDROP_STRENGTH,
  BACKDROPS,
  type Backdrop,
} from "../../app/appearance";
import { backdropPicture, setBackdropPicture } from "../../app/backdropPicture";
import { useAppearance } from "../../app/useAppearance";
import styles from "../management/ManagementWorkspace.module.css";
import { FISH_COLORS } from "../pet/petState";
import themeStyles from "./AppearanceSettings.module.css";
import { SettingRow } from "./SettingRow";

const BACKDROP_LABELS: Record<Backdrop, string> = {
  none: "None",
  sea: "Deep sea",
  picture: "Your picture",
};

/** The Session page made one's own: its colour, what lies behind it, and what
 * it says when it is empty. */
export function PageSettings() {
  const { t } = useTranslation();
  const { appearance, set, update } = useAppearance();
  const picture = backdropPicture.use();
  const [error, setError] = useState(false);
  const { accent, backdrop, backdropStrength, greeting } = appearance;

  const choosePicture = async (file: File | null) => {
    if (!file) return;
    setError(false);
    try {
      await setBackdropPicture(file);
      update({ backdrop: "picture" });
    } catch {
      setError(true);
    }
  };

  return (
    <>
      <SettingRow label={t("settings.appearance.accent", "Accent colour")}>
        {(id) => (
          <span
            id={id}
            className={themeStyles.colors}
            role="group"
            aria-label={t("settings.appearance.accent", "Accent colour")}
          >
            <button
              type="button"
              data-none=""
              aria-pressed={accent === ""}
              aria-label={t("settings.appearance.accentTheme", "The theme's own")}
              title={t("settings.appearance.accentTheme", "The theme's own")}
              onClick={() => set("accent", "")}
            />
            {FISH_COLORS.map((color, index) => (
              <button
                key={color}
                type="button"
                style={{ background: color }}
                aria-pressed={accent === color}
                aria-label={t("pet.colorNumber", "Colour {{number}}", {
                  number: index + 1,
                })}
                onClick={() => set("accent", color)}
              />
            ))}
            <input
              type="color"
              value={accent || FISH_COLORS[0]}
              aria-current={
                (accent !== "" && !FISH_COLORS.some((color) => color === accent)) ||
                undefined
              }
              aria-label={t("settings.appearance.accentOther", "Any other colour")}
              title={t("settings.appearance.accentOther", "Any other colour")}
              onChange={(event) => set("accent", event.target.value)}
            />
          </span>
        )}
      </SettingRow>
      <SettingRow
        label={t("settings.appearance.backdrop", "Behind the conversation")}
        hint={t(
          "settings.appearance.backdropHint",
          "Your picture stays in this browser.",
        )}
      >
        {(id) => (
          <>
            <select
              id={id}
              value={backdrop}
              onChange={(event) => set("backdrop", event.target.value as Backdrop)}
            >
              {BACKDROPS.filter((kind) => kind !== "picture" || picture).map(
                (kind) => (
                  <option key={kind} value={kind}>
                    {t(`settings.appearance.backdrop.${kind}`, BACKDROP_LABELS[kind])}
                  </option>
                ),
              )}
            </select>
            <label className={themeStyles.file}>
              {t("settings.appearance.choosePicture", "Choose a picture…")}
              <input
                type="file"
                accept="image/*"
                onChange={(event) => {
                  const file = event.currentTarget.files?.[0] ?? null;
                  event.currentTarget.value = "";
                  void choosePicture(file);
                }}
              />
            </label>
          </>
        )}
      </SettingRow>
      {error ? (
        <p className={styles.errorBanner} role="alert">
          {t(
            "settings.appearance.pictureFailed",
            "That file can't be read as a picture.",
          )}
        </p>
      ) : null}
      {backdrop === "none" ? null : (
        <SettingRow
          label={t("settings.appearance.backdropStrength", "How much shows through")}
        >
          {(id) => (
            <span className={themeStyles.range}>
              <input
                id={id}
                type="range"
                {...BACKDROP_STRENGTH}
                value={backdropStrength}
                onChange={(event) =>
                  set("backdropStrength", Number(event.target.value))
                }
              />
              <output htmlFor={id}>{backdropStrength}%</output>
            </span>
          )}
        </SettingRow>
      )}
      <SettingRow
        label={t("settings.appearance.greeting", "Greeting")}
        hint={t(
          "settings.appearance.greetingHint",
          "What a new Session says to you.",
        )}
      >
        {(id) => (
          <input
            id={id}
            type="text"
            maxLength={120}
            value={greeting}
            placeholder={t("thread.empty.title", "What are we working on?")}
            onChange={(event) => set("greeting", event.target.value)}
          />
        )}
      </SettingRow>
    </>
  );
}
