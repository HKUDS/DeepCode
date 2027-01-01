import type { RefObject } from "react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import styles from "../../App.module.css";
import { sessionAddress } from "../../app/sessionAddress";

/** A second Session with everything it has, in a page of its own. The query
 * tells its address from this page's, which a browser would refuse to frame. */
export function BesidePane({
  threadId,
  frame,
}: {
  threadId: string;
  frame: RefObject<HTMLIFrameElement | null>;
}) {
  const { t } = useTranslation();
  const [source] = useState(() => sessionAddress(threadId).replace("#", "?beside#"));
  return (
    <iframe
      ref={frame}
      className={styles.beside}
      src={source}
      title={t("session.beside", "Session beside")}
      allow="clipboard-read; clipboard-write; microphone"
    />
  );
}
