import { useTranslation } from "react-i18next";

import type { Item } from "../../generated/app-server";
import { itemStatusText, itemSummary, presentItem } from "../execution/itemPresentation";
import { pathInFolder, readableCommand } from "../thread/sessionFolder";
import { InspectorEmpty } from "./InspectorEmpty";
import styles from "./Inspector.module.css";

interface DetailsPanelProps {
  selected: Item | null;
  items: Item[];
  /** The Session's folder, left out of a leading `cd` in the title. */
  folder: string | null;
  onSelectItem(itemId: string): void;
}

export function DetailsPanel({
  selected,
  items,
  folder,
  onSelectItem,
}: DetailsPanelProps) {
  const { t } = useTranslation();
  if (!selected) {
    return (
      <div className={styles.content}>
        <InspectorEmpty
          label={t("inspector.details.empty", "Select an activity to inspect it.")}
        />
        {items.slice(-5).map((item) => (
          <button
            className={styles.detailShortcut}
            key={item.id}
            type="button"
            onClick={() => onSelectItem(item.id)}
          >
            {readableCommand(itemSummary(item), folder)}
          </button>
        ))}
      </div>
    );
  }

  const presentation = presentItem(selected, t);
  const title = pathInFolder(readableCommand(itemSummary(selected), folder), folder);
  return (
    <div className={styles.content}>
      <h2 className={styles.detailTitle}>{title}</h2>
      <p className={styles.note}>
        {presentation.label} · {itemStatusText(selected.status, t)}
      </p>
      {presentation.body && presentation.body !== selected.summary ? (
        <pre>{presentation.body}</pre>
      ) : null}
      <details className={styles.raw}>
        <summary>{t("inspector.details.payload", "Raw record")}</summary>
        <pre>
          {JSON.stringify(
            { id: selected.id, turnId: selected.turnId, ...selected.payload },
            null,
            2,
          )}
        </pre>
      </details>
    </div>
  );
}
