/**
 * Interface language — machine-local (dsh's `locale` row). English strings
 * are the source of truth at every call site; picking a language applies
 * immediately through i18next with no reload.
 */

import { useTranslation } from "react-i18next";

import { LOCALES, setLocale, type Locale } from "../../../app/i18n";
import { SettingRow } from "../SettingRow";

export function LanguageCard() {
  const { t, i18n } = useTranslation();
  return (
    <SettingRow label={t("settings.language.label", "Interface language")}>
      {(id) => (
        <select
          id={id}
          value={
            LOCALES.some((locale) => locale.value === i18n.language)
              ? i18n.language
              : "en"
          }
          onChange={(event) => setLocale(event.target.value as Locale)}
        >
          {LOCALES.map((locale) => (
            <option key={locale.value} value={locale.value}>
              {locale.label}
            </option>
          ))}
        </select>
      )}
    </SettingRow>
  );
}
