import { Undo2, X } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import type { Rewound } from "../../app/useWorkspaceController";
import styles from "./Rewind.module.css";

/** Above the message box after going back: what was put away, and the way to
 * have it again until something new is said. */
export function RewindNotice({
  rewound,
  busy,
  onUndo,
}: {
  rewound: Rewound | null;
  busy: boolean;
  onUndo(): Promise<string[] | null>;
}) {
  const { t } = useTranslation();
  // The files an undo did not bring back.
  const [kept, setKept] = useState<string[]>([]);

  if (rewound) {
    const { rewind } = rewound;
    const undo = async () => setKept((await onUndo()) ?? []);
    return (
      <div className={styles.notice} role="status">
        <Undo2 size={14} aria-hidden />
        <span>
          {t("rewind.done", {
            count: rewind.turnIds.length,
            defaultValue_one: "Went back. {{count}} Turn put away",
            defaultValue_other: "Went back. {{count}} Turns put away",
          })}
          {rewind.files.length
            ? t("rewind.doneFiles", {
                count: rewind.files.length,
                defaultValue_one: ", {{count}} file changed back",
                defaultValue_other: ", {{count}} files changed back",
              })
            : null}
        </span>
        <button type="button" disabled={busy} onClick={() => void undo()}>
          {t("rewind.undo", "Undo")}
        </button>
      </div>
    );
  }
  if (!kept.length) return null;
  return (
    <div className={styles.notice} role="status">
      <span>
        {t(
          "rewind.kept",
          "The conversation is back. These files changed in the meantime and stay as they are: {{files}}",
          { files: kept.join(", ") },
        )}
      </span>
      <button
        type="button"
        aria-label={t("rewind.dismiss", "Close")}
        onClick={() => setKept([])}
      >
        <X size={14} />
      </button>
    </div>
  );
}
