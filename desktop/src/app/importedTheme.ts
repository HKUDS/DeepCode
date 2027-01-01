import { parse, type ParseError } from "jsonc-parser";

export const IMPORTED_THEME_TOKEN_NAMES = [
  "--surface-shell",
  "--surface-canvas",
  "--surface-sidebar",
  "--surface-raised",
  "--surface-overlay",
  "--surface-hover",
  "--surface-selected",
  "--surface-user",
  "--surface-code",
  "--surface-inset",
  "--text-primary",
  "--text-secondary",
  "--text-tertiary",
  "--text-inverse",
  "--text-on-accent",
  "--border-subtle",
  "--border-strong",
  "--border-emphasis",
  "--signal",
  "--signal-strong",
  "--signal-soft",
  "--signal-faint",
  "--success",
  "--success-soft",
  "--attention",
  "--attention-soft",
  "--danger",
  "--danger-soft",
  "--shadow-soft",
  "--shadow-float",
  "--shadow-menu",
] as const;

export type ImportedThemeToken = (typeof IMPORTED_THEME_TOKEN_NAMES)[number];
export type ImportedThemeBase = "light" | "dark";
export type ImportedThemeTokens = Record<ImportedThemeToken, string>;

export interface ImportedTheme {
  name: string;
  base: ImportedThemeBase;
  tokens: ImportedThemeTokens;
}

export class ThemeImportError extends Error {
  /** `key` and `values` find and fill the translation; `message` is English. */
  constructor(
    readonly key: string,
    message: string,
    readonly values: Record<string, string | number> = {},
  ) {
    super(message);
    this.name = "ThemeImportError";
  }
}

export const LIGHT_IMPORTED_THEME_BASE: ImportedThemeTokens = {
  "--surface-shell": "#f6f7f8",
  "--surface-canvas": "#ffffff",
  "--surface-sidebar": "#f6f7f8",
  "--surface-raised": "#ffffff",
  "--surface-overlay": "rgb(255 255 255 / 94%)",
  "--surface-hover": "#eff1f2",
  "--surface-selected": "#e6e9eb",
  "--surface-user": "#f1f3f4",
  "--surface-code": "#f5f6f7",
  "--surface-inset": "#eceff0",
  "--text-primary": "#17191c",
  "--text-secondary": "#4b5258",
  "--text-tertiary": "#62696f",
  "--text-inverse": "#ffffff",
  "--text-on-accent": "#ffffff",
  "--border-subtle": "#e7e9eb",
  "--border-strong": "#d8dcdf",
  "--border-emphasis": "#a9b1b6",
  "--signal": "#086a9f",
  "--signal-strong": "#06547f",
  "--signal-soft": "rgb(10 120 180 / 14%)",
  "--signal-faint": "rgb(10 120 180 / 7%)",
  "--success": "#1a7047",
  "--success-soft": "#e6f5ec",
  "--attention": "#8c5300",
  "--attention-soft": "#fdf3e2",
  "--danger": "#b23627",
  "--danger-soft": "#fdeeeb",
  "--shadow-soft": "0 1px 2px rgb(18 26 32 / 4%)",
  "--shadow-float":
    "0 16px 44px rgb(18 26 32 / 12%), 0 2px 8px rgb(18 26 32 / 5%)",
  "--shadow-menu":
    "0 12px 36px rgb(18 26 32 / 14%), 0 2px 8px rgb(18 26 32 / 6%)",
};

export const DARK_IMPORTED_THEME_BASE: ImportedThemeTokens = {
  "--surface-shell": "#1c1f21",
  "--surface-canvas": "#17191b",
  "--surface-sidebar": "#1c1f21",
  "--surface-raised": "#212427",
  "--surface-overlay": "rgb(33 36 39 / 94%)",
  "--surface-hover": "#292d30",
  "--surface-selected": "#303539",
  "--surface-user": "#272a2d",
  "--surface-code": "#1d2022",
  "--surface-inset": "#131517",
  "--text-primary": "#e9ebec",
  "--text-secondary": "#b0b7bc",
  "--text-tertiary": "#969da3",
  "--text-inverse": "#17191b",
  "--text-on-accent": "#0c1a22",
  "--border-subtle": "#2a2e31",
  "--border-strong": "#3a3f43",
  "--border-emphasis": "#5a6267",
  "--signal": "#4db8ea",
  "--signal-strong": "#7accf1",
  "--signal-soft": "rgb(77 184 234 / 18%)",
  "--signal-faint": "rgb(77 184 234 / 9%)",
  "--success": "#5cc491",
  "--success-soft": "rgb(92 196 145 / 15%)",
  "--attention": "#e2a240",
  "--attention-soft": "rgb(226 162 64 / 14%)",
  "--danger": "#ef8372",
  "--danger-soft": "rgb(239 131 114 / 15%)",
  "--shadow-soft": "0 1px 2px rgb(0 0 0 / 18%)",
  "--shadow-float":
    "0 18px 48px rgb(0 0 0 / 40%), 0 2px 8px rgb(0 0 0 / 24%)",
  "--shadow-menu":
    "0 14px 40px rgb(0 0 0 / 46%), 0 2px 8px rgb(0 0 0 / 28%)",
};

const DIRECT_MAPPINGS: Partial<
  Record<ImportedThemeToken, readonly string[]>
> = {
  "--surface-shell": ["activityBar.background", "sideBar.background"],
  "--surface-canvas": ["editor.background"],
  "--surface-sidebar": ["sideBar.background"],
  "--surface-raised": ["editorWidget.background", "panel.background"],
  "--surface-overlay": ["editorWidget.background", "quickInput.background"],
  "--surface-hover": ["list.hoverBackground"],
  "--surface-selected": [
    "list.activeSelectionBackground",
    "list.inactiveSelectionBackground",
  ],
  "--surface-user": [
    "list.inactiveSelectionBackground",
    "editor.selectionBackground",
  ],
  "--surface-code": ["textCodeBlock.background", "editor.background"],
  "--surface-inset": ["input.background"],
  "--text-primary": ["foreground", "editor.foreground"],
  "--text-secondary": ["descriptionForeground"],
  "--text-tertiary": ["disabledForeground"],
  "--text-inverse": ["button.foreground", "activityBar.foreground"],
  "--text-on-accent": ["button.foreground"],
  "--border-subtle": ["widget.border", "panel.border"],
  "--border-strong": ["panel.border", "contrastBorder"],
  "--border-emphasis": ["contrastBorder", "focusBorder"],
  "--success": [
    "testing.iconPassed",
    "gitDecoration.addedResourceForeground",
  ],
  "--attention": ["editorWarning.foreground", "list.warningForeground"],
  "--danger": ["errorForeground", "editorError.foreground"],
};

const HEX_COLOR = /^#(?:[0-9a-f]{3,4}|[0-9a-f]{6}|[0-9a-f]{8})$/i;

export function parseVsCodeTheme(
  source: string,
  sourceLabel: string,
): ImportedTheme {
  const errors: ParseError[] = [];
  const decoded = parse(source, errors, {
    allowTrailingComma: true,
    disallowComments: false,
  }) as unknown;
  if (errors.length) {
    throw new ThemeImportError(
      "settings.appearance.importSyntax",
      "The theme file has a mistake on line {{line}}.",
      { line: source.slice(0, errors[0].offset).split("\n").length },
    );
  }
  if (!isRecord(decoded)) {
    throw new ThemeImportError(
      "settings.appearance.importNotObject",
      "The theme file must contain a JSON object.",
    );
  }
  if ("include" in decoded) {
    throw new ThemeImportError(
      "settings.appearance.importInclude",
      "Theme include chains are not supported yet; import one standalone color-theme file.",
    );
  }
  if (!isRecord(decoded.colors)) {
    throw new ThemeImportError(
      "settings.appearance.importNoColors",
      "The theme file must define a colors object.",
    );
  }

  const colors: Record<string, string> = {};
  for (const [name, value] of Object.entries(decoded.colors)) {
    if (typeof value !== "string" || !HEX_COLOR.test(value.trim())) {
      throw new ThemeImportError(
        "settings.appearance.importBadColor",
        "Invalid color for {{name}}; VS Code theme colors must use hexadecimal notation.",
        { name },
      );
    }
    colors[name] = normalizeHex(value.trim());
  }

  const base = inferThemeBase(decoded, colors);
  const tokens: ImportedThemeTokens = {
    ...(base === "dark" ? DARK_IMPORTED_THEME_BASE : LIGHT_IMPORTED_THEME_BASE),
  };
  for (const token of IMPORTED_THEME_TOKEN_NAMES) {
    const mapped = firstColor(colors, DIRECT_MAPPINGS[token] ?? []);
    if (mapped) tokens[token] = mapped;
  }

  // Many themes make focusBorder invisible, and links are drawn in the signal
  // colour: one that cannot be made out on the canvas leaves the base's.
  const readable = (names: readonly string[]) =>
    names
      .map((name) => colors[name])
      .find((color) => color && contrast(color, tokens["--surface-canvas"]) >= 3);
  const signal = readable([
    "textLink.foreground",
    "button.background",
    "focusBorder",
  ]);
  if (signal) {
    tokens["--signal"] = signal;
    tokens["--signal-strong"] =
      readable(["button.hoverBackground", "focusBorder"]) ?? signal;
    tokens["--signal-soft"] = withAlpha(signal, 0.16);
    tokens["--signal-faint"] = withAlpha(signal, 0.08);
  }
  const success = firstColor(colors, [
    "testing.iconPassed",
    "gitDecoration.addedResourceForeground",
  ]);
  if (success) tokens["--success-soft"] = withAlpha(success, 0.16);
  const attention = firstColor(colors, [
    "editorWarning.foreground",
    "list.warningForeground",
  ]);
  if (attention) tokens["--attention-soft"] = withAlpha(attention, 0.15);
  const danger = firstColor(colors, [
    "errorForeground",
    "editorError.foreground",
  ]);
  if (danger) tokens["--danger-soft"] = withAlpha(danger, 0.15);
  const shadow = colors["widget.shadow"];
  if (shadow) {
    tokens["--shadow-soft"] = `0 1px 2px ${withAlpha(shadow, 0.16)}`;
    tokens["--shadow-float"] =
      `0 18px 48px ${withAlpha(shadow, 0.32)}, ` +
      `0 3px 10px ${withAlpha(shadow, 0.22)}`;
    tokens["--shadow-menu"] =
      `0 18px 42px ${withAlpha(shadow, 0.42)}, ` +
      `0 3px 10px ${withAlpha(shadow, 0.26)}`;
  }

  return {
    name: themeName(decoded.name, sourceLabel),
    base,
    tokens,
  };
}

export function sanitizeImportedTheme(value: unknown): ImportedTheme | null {
  if (!isRecord(value) || !isRecord(value.tokens)) return null;
  const base = value.base === "dark" ? "dark" : value.base === "light" ? "light" : null;
  if (!base) return null;
  const name = typeof value.name === "string" ? value.name.trim().slice(0, 120) : "";
  if (!name) return null;
  const tokens: ImportedThemeTokens = {
    ...(base === "dark" ? DARK_IMPORTED_THEME_BASE : LIGHT_IMPORTED_THEME_BASE),
  };
  for (const token of IMPORTED_THEME_TOKEN_NAMES) {
    const candidate = value.tokens[token];
    if (typeof candidate === "string" && safeStoredValue(candidate)) {
      tokens[token] = candidate.trim();
    }
  }
  return { name, base, tokens };
}

export function applyImportedTheme(
  theme: ImportedTheme | null,
  root: HTMLElement,
): void {
  for (const token of IMPORTED_THEME_TOKEN_NAMES) {
    root.style.removeProperty(token);
  }
  root.style.removeProperty("--imported-color-scheme");
  if (!theme) return;
  root.style.setProperty("--imported-color-scheme", theme.base);
  for (const token of IMPORTED_THEME_TOKEN_NAMES) {
    root.style.setProperty(token, theme.tokens[token]);
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function firstColor(
  colors: Record<string, string>,
  names: readonly string[],
): string | null {
  for (const name of names) {
    if (colors[name]) return colors[name];
  }
  return null;
}

function normalizeHex(value: string): string {
  const raw = value.slice(1).toLowerCase();
  if (raw.length === 3 || raw.length === 4) {
    return `#${[...raw].map((part) => `${part}${part}`).join("")}`;
  }
  return `#${raw}`;
}

function withAlpha(value: string, opacity: number): string {
  const normalized = normalizeHex(value);
  const rgb = normalized.slice(0, 7);
  const sourceAlpha = normalized.length === 9 ? parseInt(normalized.slice(7), 16) / 255 : 1;
  const alpha = Math.round(255 * sourceAlpha * opacity)
    .toString(16)
    .padStart(2, "0");
  return `${rgb}${alpha}`;
}

/** The WCAG contrast of a colour, seen through its alpha, on a background. */
function contrast(color: string, background: string): number {
  const channels = (hex: string) =>
    [1, 3, 5].map((at) => parseInt(hex.slice(at, at + 2), 16) / 255);
  const luminance = (rgb: number[]) => {
    const [r, g, b] = rgb.map((channel) =>
      channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4,
    );
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };
  const alpha = color.length === 9 ? parseInt(color.slice(7), 16) / 255 : 1;
  const behind = channels(background);
  const [low, high] = [
    luminance(channels(color).map((c, i) => c * alpha + behind[i] * (1 - alpha))),
    luminance(behind),
  ].sort((left, right) => left - right);
  return (high + 0.05) / (low + 0.05);
}

function inferThemeBase(
  decoded: Record<string, unknown>,
  colors: Record<string, string>,
): ImportedThemeBase {
  const declared = String(decoded.type ?? decoded.uiTheme ?? "").toLowerCase();
  if (declared.includes("dark")) return "dark";
  if (declared.includes("light")) return "light";
  const background = colors["editor.background"];
  if (!background) return "light";
  const rgb = background
    .slice(1, 7)
    .match(/.{2}/g)
    ?.map((part) => parseInt(part, 16) / 255);
  if (!rgb || rgb.length !== 3) return "light";
  const luminance = 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2];
  return luminance < 0.5 ? "dark" : "light";
}

function themeName(value: unknown, sourceLabel: string): string {
  if (typeof value === "string" && value.trim()) return value.trim().slice(0, 120);
  const fallback = sourceLabel
    .replace(/\.(?:jsonc?|code-workspace)$/i, "")
    .replace(/[-_]?color[-_]?theme$/i, "")
    .trim();
  return (fallback || "Imported theme").slice(0, 120);
}

function safeStoredValue(value: string): boolean {
  const clean = value.trim().toLowerCase();
  return (
    clean.length > 0 &&
    clean.length <= 240 &&
    !/[;{}]/.test(clean) &&
    !clean.includes("url(") &&
    !clean.includes("var(")
  );
}
