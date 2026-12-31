/**
 * Appearance preferences: one declarative table, one apply path.
 *
 * Conversation width (#151), theme (#152) and typography (#155) are the same
 * shape of problem — a value the user picks, persisted locally, surfaced to
 * CSS. Writing three hooks would mean three copies of read/validate/persist
 * and three chances for them to drift, so each setting is a row in
 * `APPEARANCE_SETTINGS` and the machinery below is shared.
 *
 * Values reach the UI as custom properties on `:root`. Nothing imports this
 * module to read a preference mid-render: stylesheets consume the variables,
 * which keeps components free of appearance conditionals.
 */

import {
  applyImportedTheme,
  sanitizeImportedTheme,
  type ImportedTheme,
} from "./importedTheme";
import { familyNames } from "./fontCandidates";
import { storedState } from "./storedState";

/**
 * Follow the OS, or pin one palette regardless of it.
 *
 * Each name past "system" is also a `:root[data-theme="…"]` block in
 * tokens.css; adding one is those two edits, plus `DARK_THEMES` for a dark
 * one. Dropping one is safe too — `sanitize` returns a stored name that is no
 * longer listed to the default.
 */
export type ThemePreference =
  | "system"
  | "light"
  | "dark"
  | "paper"
  | "midnight"
  | "claude"
  | "claude-dark"
  | "contrast"
  | "imported";

export const THEME_PREFERENCES: readonly ThemePreference[] = [
  "system",
  "light",
  "dark",
  "paper",
  "midnight",
  "claude",
  "claude-dark",
  "contrast",
  "imported",
];

/** For the parts CSS cannot colour: code highlighting and the file editor. */
export const DARK_THEMES: ReadonlySet<ThemePreference> = new Set([
  "dark",
  "midnight",
  "claude-dark",
] as const);

/** What can lie behind the conversation. */
export const BACKDROPS = ["none", "sea", "picture"] as const;
export type Backdrop = (typeof BACKDROPS)[number];

export interface AppearanceState {
  /** Percentage of the available width the conversation column occupies. */
  conversationWidth: number;
  theme: ThemePreference;
  /** Base UI font size in px; everything else is relative to it. */
  fontSize: number;
  /**
   * Extra families tried before the built-in stack. Free text rather than a
   * curated dropdown: the fonts a user actually has are theirs to know, and a
   * fixed list would be both wrong and stale. Empty means "use the default".
   */
  fontFamily: string;
  /**
   * The same thing for monospace text: code, diffs and the small labels that
   * use the built-in monospace stack, which the interface list cannot reach.
   * Kept separate because a face that reads well in prose is rarely the one
   * that reads well in a code block. The terminal pane is out of reach: it
   * paints its own canvas and is configured in `TerminalPanel`.
   */
  fontFamilyMono: string;
  /** Complete, normalized palette imported from one local VS Code theme. */
  importedTheme: ImportedTheme | null;
  /** The colour of links, marks and your own messages; "": the theme's. */
  accent: string;
  backdrop: Backdrop;
  /** How much of the backdrop shows through, in percent. */
  backdropStrength: number;
  /** What an empty Session says instead of the usual question. */
  greeting: string;
}

export const APPEARANCE_DEFAULTS: AppearanceState = {
  conversationWidth: 100,
  theme: "system",
  fontSize: 14,
  fontFamily: "",
  fontFamilyMono: "",
  importedTheme: null,
  accent: "",
  backdrop: "none",
  backdropStrength: 30,
  greeting: "",
};

/**
 * How one preference is validated and handed to CSS.
 *
 * `cssVariable` is `null` for settings applied some other way — the theme is
 * a `data-theme` attribute, because a stylesheet cannot switch on a variable.
 */
interface AppearanceSetting<K extends keyof AppearanceState> {
  key: K;
  label: string;
  description: string;
  cssVariable: string | null;
  /** Coerce anything (stale storage, a bad edit) into a usable value. */
  sanitize(value: unknown): AppearanceState[K];
  /** Render the stored value as the CSS custom property's value. */
  toCss?(value: AppearanceState[K]): string;
  /** Present for numeric settings so the UI can build a slider. */
  range?: { min: number; max: number; step: number; unit: string };
  /** Present for free-text settings: the field's placeholder, key and fallback. */
  placeholder?: { key: string; fallback: string };
  /**
   * i18n key for the note under the form. Lives here so the table stays the one
   * place that knows everything about a preference; `description` is its
   * fallback, which keeps the English copy in this file.
   */
  noteKey?: string;
}

function clampNumber(value: unknown, min: number, max: number, fallback: number) {
  const parsed = typeof value === "string" ? Number(value) : value;
  if (typeof parsed !== "number" || !Number.isFinite(parsed)) return fallback;
  return Math.min(max, Math.max(min, Math.round(parsed)));
}

/**
 * The conversation column's own slider domain. Exported because the drag
 * handle that resizes the same column reads its floor, ceiling and step from
 * here rather than restating them.
 */
export const CONVERSATION_WIDTH_RANGE = {
  min: 40,
  max: 100,
  step: 5,
  unit: "%",
} as const;
/** A free-text family list: trimmed, bounded, and never anything but a string. */
function familyList(value: unknown): string {
  return typeof value === "string" ? value.trim().slice(0, 200) : "";
}

/**
 * Rendered as a prefix of the built-in stack, never the whole of it, so an
 * unavailable font degrades instead of leaving the text unstyled.
 *
 * The trailing comma carries the mechanism. The stack it is prepended to has no
 * comma of its own (`var(--font-mono-preferred) "SFMono-Regular", …`), so
 * without one the two become a single bogus family name and the browser drops
 * the whole declaration. Measured in Edge 153, the engine Tauri uses on
 * Windows: with the comma the built-in stack follows the preference as
 * intended; without it the element falls back to the inherited interface font —
 * no error, just the wrong font.
 *
 * One bad name would drop the declaration too, so any name that is not made of
 * plain words is quoted. Quotes the user typed, perhaps only one of a pair,
 * are left out first.
 */
function familyListCss(value: string): string {
  return familyNames(value.replace(/["']/g, ""))
    .map((name) =>
      /^-?[a-z_][\w-]*( +[a-z_][\w-]*)*$/i.test(name) ? name : JSON.stringify(name),
    )
    .map((name) => `${name},`)
    .join(" ");
}

const CONVERSATION_WIDTH: AppearanceSetting<"conversationWidth"> = {
  key: "conversationWidth",
  label: "Conversation width",
  description:
    "How much of the window the conversation column fills. The default keeps " +
    "lines short for readability; widen it to use more of a large display.",
  cssVariable: "--conversation-width",
  range: CONVERSATION_WIDTH_RANGE,
  sanitize: (value) =>
    clampNumber(
      value,
      CONVERSATION_WIDTH_RANGE.min,
      CONVERSATION_WIDTH_RANGE.max,
      APPEARANCE_DEFAULTS.conversationWidth,
    ),
  // 100% restores the built-in cap rather than stretching edge to edge, so
  // the default stays exactly what it was before this setting existed.
  toCss: (value) => (value >= 100 ? "min(820px, 100%)" : `${value}%`),
};

const THEME: AppearanceSetting<"theme"> = {
  key: "theme",
  label: "Theme",
  description:
    "'System' follows the OS setting; every other choice overrides it. Paper " +
    "is warmer and lower in blue, Midnight deeper and cooler, Claude an ivory " +
    "and terracotta pair. High contrast clears WCAG AAA throughout.",
  cssVariable: null,
  sanitize: (value) =>
    THEME_PREFERENCES.includes(value as ThemePreference)
      ? (value as ThemePreference)
      : APPEARANCE_DEFAULTS.theme,
};

const FONT_SIZE: AppearanceSetting<"fontSize"> = {
  key: "fontSize",
  label: "Font size",
  description: "Base interface text size. Other sizes scale with it.",
  cssVariable: "--font-size-base",
  range: { min: 11, max: 22, step: 1, unit: "px" },
  sanitize: (value) => clampNumber(value, 11, 22, APPEARANCE_DEFAULTS.fontSize),
  toCss: (value) => `${value}px`,
};

const FONT_FAMILY: AppearanceSetting<"fontFamily"> = {
  key: "fontFamily",
  label: "Preferred fonts",
  description:
    "Several names, separated by commas, are tried in order; one this " +
    "computer lacks is skipped.",
  cssVariable: "--font-ui-preferred",
  noteKey: "settings.appearance.fontDescription",
  placeholder: {
    key: "settings.appearance.fontPlaceholder",
    fallback: "e.g. Sarasa Mono SC, Inter",
  },
  sanitize: familyList,
  toCss: familyListCss,
};

const FONT_FAMILY_MONO: AppearanceSetting<"fontFamilyMono"> = {
  key: "fontFamilyMono",
  label: "Preferred monospace fonts",
  description:
    "For code, diffs and commands, written the same way. The terminal keeps " +
    "its own font.",
  cssVariable: "--font-mono-preferred",
  noteKey: "settings.appearance.fontMonoDescription",
  placeholder: {
    key: "settings.appearance.fontMonoPlaceholder",
    fallback: "e.g. JetBrains Mono, Cascadia Code",
  },
  sanitize: familyList,
  toCss: familyListCss,
};

/** Whatever the hue, enough of the text's own colour goes in to read well:
 * at least 4.4:1 on the canvas of every built-in theme. */
const ACCENT_TOKENS = {
  "--signal": (accent: string) =>
    `color-mix(in oklab, ${accent} 60%, var(--text-primary))`,
  "--signal-strong": (accent: string) =>
    `color-mix(in oklab, ${accent} 46%, var(--text-primary))`,
  "--signal-soft": (accent: string) =>
    `color-mix(in srgb, ${accent} 20%, transparent)`,
  "--signal-faint": (accent: string) =>
    `color-mix(in srgb, ${accent} 10%, transparent)`,
  "--surface-user": (accent: string) =>
    `color-mix(in oklab, ${accent} 13%, var(--surface-canvas))`,
};

/** Above 35 %, words over a colourful picture fall below a contrast of 4.5. */
export const BACKDROP_STRENGTH = { min: 10, max: 35, step: 5 } as const;

export const APPEARANCE_SETTINGS = [
  THEME,
  FONT_SIZE,
  CONVERSATION_WIDTH,
  FONT_FAMILY,
  FONT_FAMILY_MONO,
] as const;

/** Coerce a parsed blob of unknown provenance into a complete state. */
export function sanitizeAppearance(value: unknown): AppearanceState {
  const raw = typeof value === "object" && value !== null ? value : {};
  const source = raw as Record<string, unknown>;
  const importedTheme = sanitizeImportedTheme(source.importedTheme);
  const state = APPEARANCE_SETTINGS.reduce<AppearanceState>(
    (state, setting) => ({
      ...state,
      [setting.key]: setting.sanitize(source[setting.key]),
    }),
    {
      ...APPEARANCE_DEFAULTS,
      importedTheme,
      accent: /^#[0-9a-f]{6}$/i.test(String(source.accent))
        ? String(source.accent)
        : "",
      backdrop:
        BACKDROPS.find((backdrop) => backdrop === source.backdrop) ?? "none",
      backdropStrength: clampNumber(
        source.backdropStrength,
        BACKDROP_STRENGTH.min,
        BACKDROP_STRENGTH.max,
        APPEARANCE_DEFAULTS.backdropStrength,
      ),
      greeting:
        typeof source.greeting === "string" ? source.greeting.slice(0, 120) : "",
    },
  );
  return state.theme === "imported" && !importedTheme
    ? { ...state, theme: "system" }
    : state;
}

export const appearanceStore = storedState(
  "deepcode.desktop.appearance.v1",
  sanitizeAppearance,
);

/**
 * Push the state onto `root`, clearing anything left at its default so the
 * stylesheet's own value shows through instead of a duplicate copy of it.
 */
/**
 * Push one setting onto `root`, clearing it when it sits at its default so the
 * stylesheet's own value shows through instead of a duplicate copy of it.
 *
 * Exported for the conversation pane's drag handle (#151): a drag previews its
 * own setting on every pointermove, and that preview must not restyle the theme
 * dozens of times a second to move one column.
 */
export function applyAppearanceSetting<K extends keyof AppearanceState>(
  key: K,
  value: AppearanceState[K],
  root: HTMLElement,
): void {
  // Matched by key, so narrowing the table's union to this key is sound.
  const setting = APPEARANCE_SETTINGS.find((candidate) => candidate.key === key) as
    | AppearanceSetting<K>
    | undefined;
  if (!setting?.cssVariable) return;
  const rendered = setting.toCss ? setting.toCss(value) : String(value);
  if (rendered === "" || value === APPEARANCE_DEFAULTS[key]) {
    root.style.removeProperty(setting.cssVariable);
  } else {
    root.style.setProperty(setting.cssVariable, rendered);
  }
}

/**
 * Push the state onto `root` — one pass over the table, in table order.
 */
export function applyAppearance(state: AppearanceState, root: HTMLElement): void {
  for (const setting of APPEARANCE_SETTINGS) {
    if (!setting.cssVariable) continue;
    applyAppearanceSetting(setting.key, state[setting.key], root);
  }

  // Clears every token first, so the accent goes on after it.
  applyImportedTheme(state.theme === "imported" ? state.importedTheme : null, root);
  if (state.accent) {
    for (const [token, mix] of Object.entries(ACCENT_TOKENS)) {
      root.style.setProperty(token, mix(state.accent));
    }
  }

  if (state.theme === "system") {
    root.removeAttribute("data-theme");
  } else {
    root.setAttribute("data-theme", state.theme);
  }
}
