import styles from "./Switch.module.css";

/** On or off, at once. */
export function Switch({
  checked,
  label,
  disabled,
  onChange,
}: {
  checked: boolean;
  label: string;
  disabled?: boolean;
  onChange(checked: boolean): void;
}) {
  return (
    <input
      type="checkbox"
      role="switch"
      className={styles.switch}
      checked={checked}
      aria-label={label}
      title={label}
      disabled={disabled}
      onChange={(event) => onChange(event.target.checked)}
    />
  );
}
