import styles from "./BrandMark.module.css";

/** DeepCode's mark (assets/logo.svg), with only the traces that survive small sizes. */
export function BrandMark({ size }: { size: number }) {
  return (
    <svg
      className={styles.mark}
      viewBox="0 8 120 104"
      width={size}
      height={size}
      aria-hidden="true"
    >
      <defs>
        <linearGradient
          id="deepcode-mark"
          gradientUnits="userSpaceOnUse"
          x1="36"
          y1="16"
          x2="72"
          y2="98"
        >
          <stop />
          <stop offset=".52" />
          <stop offset="1" />
        </linearGradient>
      </defs>
      <path
        fill="none"
        stroke="url(#deepcode-mark)"
        strokeWidth="5"
        strokeLinecap="round"
        strokeLinejoin="round"
        d="M43 33H54L69 18H76M43 87H55L71 103H77M55 55H70L78 47H99L105 53H110M51 73H68L74 79H78"
      />
      <g fill="url(#deepcode-mark)">
        <circle cx="78" cy="18" r="5" />
        <circle cx="79" cy="103" r="5" />
        <circle cx="111" cy="54" r="5" />
        <circle cx="80" cy="80" r="5" />
        <path d="M44 26H12Q8 26 8 30V90Q8 94 12 94H44V80H22V40H44Z" />
      </g>
    </svg>
  );
}
