import { useId, type CSSProperties } from "react";

import type { FishExtra, PetState } from "./petState";
import styles from "./Lanternfish.module.css";

const EXTRAS: Record<FishExtra, React.ReactNode> = {
  none: null,
  mask: (
    <g>
      <path className={styles.strap} d="M28 60Q42 52 60 55" />
      <rect className={styles.glass} x="59" y="44" width="42" height="26" rx="11" />
      <path className={styles.strap} d="M57 47C46 40 45 26 47 12" />
      <path className={styles.trim} d="M45 7h5v8h-5z" />
    </g>
  ),
  headphones: (
    <g>
      <path className={styles.strap} d="M50 56C48 36 58 27 70 29" />
      <rect className={styles.trim} x="43" y="50" width="13" height="19" rx="6" />
    </g>
  ),
  cap: (
    <g transform="rotate(-16 52 32)">
      <path fill="#fff" stroke="#c9d3d9" d="M35 27C36 17 66 17 68 27L64 34H39Z" />
      <path fill="#12324f" d="M38 32h27v5H38z" />
      <path fill="#12324f" d="M62 36q9 0 9 4-6 1-12-1z" />
      <circle cx="52" cy="26" r="2.6" fill="#f0b429" />
    </g>
  ),
  bow: (
    <g className={styles.trimFill}>
      <path d="M80 84l-12-7q-3 7 0 14zM80 84l12-7q3 7 0 14z" />
      <circle cx="80" cy="84" r="3.4" />
    </g>
  ),
};

const EYES = {
  open: (
    <g>
      <ellipse cx="71" cy="57" rx="8.4" ry="9.4" fill="#fff" />
      <ellipse cx="91" cy="57" rx="7.2" ry="8.8" fill="#fff" />
      <g className={styles.pupils}>
        <circle className={styles.ink} cx="72.6" cy="57.6" r="5.1" />
        <circle className={styles.ink} cx="91.8" cy="57.6" r="4.7" />
        <circle cx="74.4" cy="55.4" r="1.7" fill="#fff" />
        <circle cx="93.4" cy="55.4" r="1.6" fill="#fff" />
      </g>
    </g>
  ),
  happy: <path className={styles.line} d="M63 59q7.5-9 15 0M85 59q6.5-9 13 0" />,
  closed: <path className={styles.line} d="M63 58q7.5 5 15 0M85 58q6.5 5 13 0" />,
  dizzy: <path className={styles.line} d="M66 53l9 9m0-9l-9 9M87 53l8 9m0-9l-8 9" />,
};

const MOUTHS = {
  smile: "M79 71q4.5 4.5 9 0",
  round: "M81 73a3 3.4 0 1 0 6 0a3 3.4 0 1 0-6 0",
  flat: "M79 73h8",
  sad: "M78 75q5-4.5 10 0",
};

const LOOKS: Record<PetState, [keyof typeof EYES, keyof typeof MOUTHS]> = {
  idle: ["open", "smile"],
  working: ["open", "smile"],
  waiting: ["open", "round"],
  done: ["happy", "smile"],
  failed: ["dizzy", "sad"],
  asleep: ["closed", "flat"],
  happy: ["happy", "smile"],
  held: ["open", "round"],
};

/**
 * DeepCode's own companion: a lanternfish, whose lamp says how things are.
 * Set `--look-x` and `--look-y` (-1 to 1) on it or above it to turn its eyes.
 */
export function Lanternfish({
  state,
  color,
  extra = "none",
  still = false,
}: {
  state: PetState;
  color: string;
  extra?: FishExtra;
  /** No movement of its own, for a crowd or a small picture. */
  still?: boolean;
}) {
  const id = useId();
  const [eyes, mouth] = LOOKS[state];
  return (
    <svg
      className={styles.fish}
      viewBox="0 0 120 110"
      data-state={state}
      data-still={still || undefined}
      style={{ "--body": color } as CSSProperties}
      aria-hidden="true"
    >
      <defs>
        <linearGradient id={id} x1=".75" y1="0" x2=".25" y2="1">
          <stop className={styles.shine} />
          <stop className={styles.middle} offset=".5" />
          <stop className={styles.shade} offset="1" />
        </linearGradient>
      </defs>
      <g className={styles.all}>
        <path
          className={`${styles.fins} ${styles.tail}`}
          d="M34 64C22 58 14 46 6 46c-3 0-3 4-1 8 2 4 5 7 5 10s-3 6-5 10c-2 4-2 8 1 8 8 0 16-12 28-18z"
        />
        <path className={styles.fins} d="M44 41C46 30 56 26 64 28c-2 5-2 8 0 12z" />
        <path
          d="M27 64C30 46 46 35 68 35c22 0 38 12 38 29S92 94 68 94C46 94 30 82 27 64z"
          fill={`url(#${id})`}
        />
        <path
          className={styles.belly}
          d="M44 82c12 8 34 9 48-1-4 9-14 13-24 13-10 0-18-4-24-12z"
        />
        <path
          className={`${styles.fins} ${styles.fin}`}
          d="M56 74c-4 8-12 13-17 12-2-5 3-13 11-16z"
        />
        <g className={styles.lure}>
          <path className={styles.stalk} d="M72 36V24L84 12H93" />
          <circle className={styles.glow} cx="99" cy="12" r="13" />
          <circle className={styles.bulb} cx="99" cy="12" r="6.2" />
          <circle cx="101" cy="10" r="1.9" fill="#fff" opacity=".9" />
        </g>
        {EYES[eyes]}
        <path className={styles.line} data-mouth={mouth} d={MOUTHS[mouth]} />
        {mouth === "smile" ? (
          <path d="M85.5 71.5l1.8 3.6 1-4z" fill="#fff" />
        ) : null}
        <ellipse className={styles.cheek} cx="61" cy="69" rx="4.5" ry="2.6" />
        <ellipse className={styles.cheek} cx="99" cy="68" rx="3.6" ry="2.4" />
        {EXTRAS[extra]}
      </g>
    </svg>
  );
}
