import { type ReactNode, useId } from "react";

import styles from "../management/ManagementWorkspace.module.css";

/** One setting: what it is on the left, its control on the right. */
export function SettingRow({
  label,
  hint,
  children,
}: {
  label: string;
  hint?: ReactNode;
  children(id: string): ReactNode;
}) {
  const id = useId();
  return (
    <div className={styles.settingRow}>
      <div>
        <label htmlFor={id}>{label}</label>
        {hint ? <small>{hint}</small> : null}
      </div>
      <div>{children(id)}</div>
    </div>
  );
}
