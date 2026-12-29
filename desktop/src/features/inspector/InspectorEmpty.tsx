import styles from "./Inspector.module.css";

export function InspectorEmpty({ label }: { label: string }) {
  return <p className={styles.empty}>{label}</p>;
}
