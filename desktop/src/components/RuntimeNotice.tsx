import { AlertTriangle, RotateCw, X } from "lucide-react";
import { useId } from "react";
import { useTranslation } from "react-i18next";

import type { BridgeError, SidecarStatus } from "../rpc/contracts";
import styles from "./RuntimeNotice.module.css";
import { BrandMark } from "./BrandMark";
import { Dialog } from "./Dialog";
import { needsAccess, runtimeNoticeText } from "./runtimeNoticeText";

interface RuntimeNoticeProps {
  runtime: SidecarStatus;
  error: BridgeError | null;
  busy: boolean;
  onRestart(): void;
  onDismissError(): void;
  browserHost?: boolean;
}

export function RuntimeNotice({
  runtime,
  error,
  busy,
  onRestart,
  onDismissError,
  browserHost = false,
}: RuntimeNoticeProps) {
  const { t } = useTranslation();
  const titleId = useId();
  const bodyId = useId();
  if (!error && runtime.phase !== "crashed" && runtime.phase !== "stopped") return null;
  const serviceOffline = runtime.phase === "crashed" || runtime.phase === "stopped";
  const code = runtime.errorCode ?? error?.code;
  // Only a fresh page can match the service; connecting again cannot.
  const outdated = browserHost && code === "WEB_BUILD_MISMATCH";
  const serviceMessage =
    (runtime.errorCode ? runtime.message : error?.message) ??
    runtime.message ??
    t("runtime.offline", "The local App Server is unavailable.");
  const [title, message] = runtimeNoticeText(
    code,
    serviceMessage,
    { serviceOffline, browser: browserHost },
    t,
  );
  if (needsAccess(runtime, error, browserHost)) {
    return (
      // Above any other dialog: a question still open waits under it for its
      // answer. Only access closes it.
      <Dialog
        role="alertdialog"
        className={styles.access}
        backdropClassName={styles.accessBackdrop}
        labelledBy={titleId}
        aria-describedby={bodyId}
        busy
        onClose={() => {}}
      >
        <BrandMark size={46} />
        <h1 id={titleId}>{title}</h1>
        <p id={bodyId}>{message}</p>
        <code>deepcode web</code>
      </Dialog>
    );
  }
  return (
    <div className={styles.notice} role="alert">
      <AlertTriangle size={18} aria-hidden="true" />
      <div className={styles.copy}>
        <strong>{title}</strong>
        <span>{message}</span>
      </div>
      <div className={styles.actions}>
        {/* What the service itself says stays until it is back. An error
            behind it was not read yet. */}
        {error && !(serviceOffline && runtime.errorCode) ? (
          <button
            className={styles.dismiss}
            type="button"
            onClick={onDismissError}
            aria-label={t("runtime.dismissError", "Dismiss error")}
          >
            <X size={14} />
          </button>
        ) : null}
        {serviceOffline ? (
          <button
            type="button"
            onClick={outdated ? () => window.location.reload() : onRestart}
            disabled={busy}
          >
            <RotateCw size={14} />
            {outdated
              ? t("runtime.reload", "Reload page")
              : browserHost || runtime.serverInfo?.serviceInfo?.shutdownScope === "connection"
              ? t("runtime.reconnect", "Reconnect")
              : t("runtime.restart", "Restart service")}
          </button>
        ) : null}
      </div>
    </div>
  );
}
