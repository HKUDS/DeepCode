import { Check, Copy, X } from "lucide-react";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

/** Copies `text`, and says for a moment whether it did. */
export function CopyButton({
  text,
  label,
  iconOnly = false,
}: {
  text: string;
  label: string;
  iconOnly?: boolean;
}) {
  const { t } = useTranslation();
  const [result, setResult] = useState<"copied" | "failed" | null>(null);

  useEffect(() => {
    if (!result) return;
    const timeout = window.setTimeout(() => setResult(null), 1600);
    return () => window.clearTimeout(timeout);
  }, [result]);

  const copy = async () => {
    try {
      // Missing on a page without https, refused when the user has blocked it.
      await navigator.clipboard.writeText(text);
      setResult("copied");
    } catch {
      setResult("failed");
    }
  };

  const word =
    result === "copied"
      ? t("markdown.copied", "Copied")
      : result === "failed"
        ? t("markdown.copyFailed", "Couldn't copy")
        : t("markdown.copy", "Copy");
  const Icon = result === "copied" ? Check : result === "failed" ? X : Copy;
  return (
    <button
      type="button"
      onClick={() => void copy()}
      aria-label={result ? word : label}
      title={iconOnly ? word : undefined}
    >
      <Icon size={14} />
      {iconOnly ? null : word}
    </button>
  );
}
