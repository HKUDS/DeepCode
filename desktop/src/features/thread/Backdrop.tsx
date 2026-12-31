import type { CSSProperties } from "react";

import { useAppearance } from "../../app/useAppearance";
import { backdropPicture } from "../../app/backdropPicture";
import styles from "./Backdrop.module.css";

/** What lies behind the conversation, faint enough to read over. */
export function Backdrop({ kind }: { kind: "sea" | "picture" }) {
  const { backdropStrength } = useAppearance().appearance;
  const picture = backdropPicture.use();
  return (
    <div
      className={styles.backdrop}
      data-kind={kind}
      style={{ "--strength": `${backdropStrength}%` } as CSSProperties}
      aria-hidden="true"
    >
      {kind === "picture" ? (
        <img src={picture} alt="" />
      ) : (
        <>
          <i className={styles.rays} />
          <i className={styles.plankton} />
        </>
      )}
    </div>
  );
}
