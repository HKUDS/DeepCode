import { EyeOff, ImagePlus, PencilRuler, Trash2 } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import type { PetInfo } from "../../generated/app-server";
import { confirmAction } from "../../platform/confirmAction";
import styles from "../management/ManagementWorkspace.module.css";
import themeStyles from "../settings/AppearanceSettings.module.css";
import { SettingRow } from "../settings/SettingRow";
import type { SettingsSectionProps } from "../settings/settingsSections";
import { addPet } from "./petLibrary";
import { PetSprite } from "./PetSprite";
import {
  changePet,
  FISH_COLORS,
  FISH_EXTRAS,
  LANTERNFISH,
  noteChangedPets,
  PET_SIZES,
  PET_STATES,
  petPreferences,
  type FishExtra,
  type PetState,
} from "./petState";
import { usePets } from "./usePets";
import petStyles from "./CompanionSettings.module.css";

const STATE_LABELS: Record<PetState, string> = {
  idle: "At rest",
  working: "Working",
  waiting: "Needs you",
  done: "Finished",
  failed: "Error",
  asleep: "Asleep",
  happy: "Stroked",
  held: "Carried",
};

const EXTRA_LABELS: Record<FishExtra, string> = {
  none: "Nothing",
  mask: "Diving mask",
  headphones: "Headphones",
  cap: "Captain's cap",
  bow: "Bow tie",
};

/** Choose, dress, draw or bring the pet that keeps you company. */
export function CompanionSettings({ runtime, project, onTry }: SettingsSectionProps) {
  const { t } = useTranslation();
  const preferences = petPreferences.use();
  const { pets, refresh } = usePets(runtime);
  const [acting, setActing] = useState<PetState>("idle");
  const [adding, setAdding] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [renaming, setRenaming] = useState<string | null>(null);
  const chosen = pets?.find((pet) => pet.id === preferences.pet) ?? null;
  const fish = preferences.pet === LANTERNFISH;

  const attempt = async (operation: () => Promise<void>) => {
    setError(null);
    setAdding(true);
    try {
      await operation();
      noteChangedPets();
      await refresh();
    } catch (cause) {
      setError(
        // The browser's own words for a picture it cannot read.
        cause instanceof DOMException
          ? t(
              "settings.appearance.pictureFailed",
              "That file can't be read as a picture.",
            )
          : ((cause as { message?: string }).message ?? String(cause)),
      );
    } finally {
      setAdding(false);
    }
  };
  const bring = (file: File | null) => {
    if (!file) return;
    void attempt(async () => {
      changePet({ pet: (await addPet(runtime, file)).id });
    });
  };
  const remove = (pet: PetInfo) =>
    void (async () => {
      const confirmed = await confirmAction(
        t("pet.removeConfirm", "Delete “{{name}}”? Its picture is deleted too.", {
          name: pet.name,
        }),
        { confirmLabel: t("pet.remove", "Delete"), destructive: true },
      );
      if (!confirmed) return;
      await attempt(async () => {
        await runtime.request("pets/remove", { petId: pet.id });
        if (petPreferences.get().pet === pet.id) changePet({ pet: LANTERNFISH });
      });
    })();

  return (
    <section className={styles.settingGroup}>
      <h2>{t("pet.title", "Companion")}</h2>
      <p className={petStyles.lead}>
        {t(
          "pet.lead",
          "It lives on the page and shows how your Sessions are doing. Drag it, throw it, stroke it; click it to see who needs you and answer there.",
        )}
      </p>

      {preferences.pet ? (
        <div className={petStyles.stage}>
          <div className={petStyles.actor} style={{ width: 128, height: 128 }}>
            <PetSprite
              runtime={runtime}
              pet={fish ? null : chosen}
              color={preferences.color}
              extra={preferences.extra}
              state={acting}
            />
          </div>
          <div
            className={petStyles.states}
            role="group"
            aria-label={t("pet.preview", "Preview")}
          >
            {PET_STATES.map((state) => (
              <button
                key={state}
                type="button"
                aria-pressed={acting === state}
                onClick={() => setActing(state)}
              >
                {t(`pet.state.${state}`, STATE_LABELS[state])}
              </button>
            ))}
          </div>
        </div>
      ) : null}

      <div
        className={petStyles.pets}
        role="group"
        aria-label={t("pet.choose", "Choose a companion")}
      >
        <button
          type="button"
          aria-pressed={fish}
          onClick={() => changePet({ pet: LANTERNFISH })}
        >
          <span>
            <PetSprite
              runtime={runtime}
              pet={null}
              color={preferences.color}
              extra={preferences.extra}
              state="idle"
            />
          </span>
          {t("pet.lanternfish", "Lanternfish")}
        </button>
        {pets?.map((pet) => (
          <div key={pet.id} className={petStyles.own}>
            <button
              type="button"
              aria-pressed={preferences.pet === pet.id}
              disabled={pet.problem !== null}
              title={pet.problem ?? pet.description}
              onClick={() => changePet({ pet: pet.id })}
            >
              <span>
                {pet.problem ? null : (
                  <PetSprite
                    runtime={runtime}
                    pet={pet}
                    color={preferences.color}
                    state="idle"
                  />
                )}
              </span>
              {pet.name}
            </button>
            {pet.problem ? <small role="note">{pet.problem}</small> : null}
            {pet.source === "codex" ? (
              <small>{t("pet.fromCodex", "From Codex")}</small>
            ) : (
              <button
                type="button"
                className={petStyles.remove}
                aria-label={t("pet.removeNamed", "Delete {{name}}", { name: pet.name })}
                title={t("pet.remove", "Delete")}
                disabled={adding}
                onClick={() => remove(pet)}
              >
                <Trash2 size={14} />
              </button>
            )}
          </div>
        ))}
        <button
          type="button"
          aria-pressed={preferences.pet === ""}
          onClick={() => changePet({ pet: "" })}
        >
          <span>
            <EyeOff strokeWidth={1.4} />
          </span>
          {t("pet.none", "None")}
        </button>
      </div>

      <SettingRow
        label={t("pet.make", "Make your own")}
        hint={t(
          "pet.makeHint",
          "Describe it and DeepCode draws it, or bring any picture, an SVG, or a pet pack made for Codex (zip).",
        )}
      >
        {(id) => (
          <span className={petStyles.make}>
            <button
              type="button"
              id={id}
              // It is drawn in a Session, and that needs a folder.
              disabled={!project}
              onClick={() =>
                onTry(
                  t(
                    "pet.makePrompt",
                    "Use $pet-maker to draw me a companion: ",
                  ),
                )
              }
            >
              <PencilRuler size={15} />
              {t("pet.draw", "Draw one…")}
            </button>
            <label className={petStyles.file} data-busy={adding || undefined}>
              <ImagePlus size={15} />
              {t("pet.bring", "Bring a picture or pack…")}
              <input
                type="file"
                accept="image/*,.svg,.zip"
                disabled={adding}
                onChange={(event) => {
                  const file = event.currentTarget.files?.[0] ?? null;
                  event.currentTarget.value = "";
                  bring(file);
                }}
              />
            </label>
          </span>
        )}
      </SettingRow>
      {error ? (
        <p className={styles.errorBanner} role="alert">
          {error}
        </p>
      ) : null}

      {fish || chosen?.source === "own" ? (
        <SettingRow label={t("pet.name", "Name")}>
          {(id) => (
            <input
              id={id}
              type="text"
              maxLength={40}
              key={preferences.pet}
              value={fish ? preferences.name : (renaming ?? chosen?.name ?? "")}
              placeholder={fish ? t("pet.lanternfish", "Lanternfish") : undefined}
              onChange={(event) =>
                fish
                  ? changePet({ name: event.target.value })
                  : setRenaming(event.target.value)
              }
              onBlur={() => {
                const name = renaming?.trim();
                setRenaming(null);
                if (!chosen || !name || name === chosen.name) return;
                void attempt(async () => {
                  await runtime.request("pets/save", { petId: chosen.id, name });
                });
              }}
              onKeyDown={(event) => {
                if (event.key === "Enter") event.currentTarget.blur();
              }}
            />
          )}
        </SettingRow>
      ) : null}
      {fish ? (
        <>
          <SettingRow label={t("pet.color", "Colour")}>
            {(id) => (
              <span
                id={id}
                className={themeStyles.colors}
                role="group"
                aria-label={t("pet.color", "Colour")}
              >
                {FISH_COLORS.map((color, index) => (
                  <button
                    key={color}
                    type="button"
                    style={{ background: color }}
                    aria-pressed={preferences.color === color}
                    aria-label={t("pet.colorNumber", "Colour {{number}}", {
                      number: index + 1,
                    })}
                    onClick={() => changePet({ color })}
                  />
                ))}
              </span>
            )}
          </SettingRow>
          <SettingRow label={t("pet.extra", "Wears")}>
            {(id) => (
              <select
                id={id}
                value={preferences.extra}
                onChange={(event) =>
                  changePet({ extra: event.target.value as FishExtra })
                }
              >
                {FISH_EXTRAS.map((extra) => (
                  <option key={extra} value={extra}>
                    {t(`pet.extra.${extra}`, EXTRA_LABELS[extra])}
                  </option>
                ))}
              </select>
            )}
          </SettingRow>
        </>
      ) : null}
      {preferences.pet ? (
        <SettingRow label={t("pet.size", "Size")}>
          {(id) => (
            <span className={themeStyles.range}>
              <input
                id={id}
                type="range"
                {...PET_SIZES}
                value={preferences.size}
                onChange={(event) => changePet({ size: Number(event.target.value) })}
              />
              <output htmlFor={id}>{preferences.size}px</output>
            </span>
          )}
        </SettingRow>
      ) : null}
    </section>
  );
}
