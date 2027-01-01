import { DARK_THEMES } from "./appearance";
import { useAppearance } from "./useAppearance";
import { useMediaQuery } from "./useMediaQuery";

/** Whether the page is drawn dark: the chosen theme, or the system's when none is. */
export function useDarkMode(): boolean {
  const system = useMediaQuery("(prefers-color-scheme: dark)");
  const { theme, importedTheme } = useAppearance().appearance;
  if (theme === "system") return system;
  if (theme === "imported") return importedTheme?.base === "dark";
  return DARK_THEMES.has(theme);
}
