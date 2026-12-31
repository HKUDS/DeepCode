import type { TFunction } from "i18next";

import type { BridgeError, SidecarStatus } from "../rpc/contracts";

/** Whether this browser has no access: signed out, or its link was used up. */
export function needsAccess(
  runtime: SidecarStatus,
  error: BridgeError | null,
  browserHost: boolean,
): boolean {
  return browserHost && (runtime.errorCode ?? error?.code) === "AUTH_REQUIRED";
}

/**
 * What the browser's own connection reports, by the codes it raises itself
 * (src/rpc/browserRuntime.ts): a title and a text in the user's language.
 * Only the browser host raises these meanings; the Desktop relay reuses some
 * codes for a slow service, and its message says so.
 */
function browserReport(
  code: string | null | undefined,
  serviceOffline: boolean,
  t: TFunction,
): [title: string, message: string] | null {
  switch (code) {
    case "AUTH_REQUIRED":
      return [
        t("runtime.browserAuthRequired", "Browser access required"),
        t("runtime.browserAuthHelp", "On the computer that runs DeepCode, type this in a terminal and open the link it gives you. No account is needed."),
      ];
    case "CONNECTION_LOST":
      return [
        t("runtime.connectionLost", "Connection to DeepCode lost"),
        serviceOffline
          ? t("runtime.connectionLostOffline", "The service is unavailable. Reconnect when it is ready.")
          : t("runtime.connectionLostHelp", "Connection lost; the service may still be running."),
      ];
    case "RESPONSE_TIMEOUT":
      return [
        t("runtime.responseTimeout", "No response from DeepCode"),
        t("runtime.responseTimeoutHelp", "The response timed out; the task may still be running."),
      ];
    case "RESULT_UNKNOWN":
      return [
        t("runtime.resultUnknown", "The last action may have gone through"),
        t("runtime.resultUnknownHelp", "The connection dropped before DeepCode answered. Check the Session before trying again."),
      ];
    case "NOT_CONNECTED":
    case "DISCONNECTED":
      return [
        t("runtime.notConnected", "Not connected to DeepCode"),
        t("runtime.notConnectedHelp", "The request was not sent. Reconnect and try again."),
      ];
    case "CLIENT_BUSY":
      return [
        t("runtime.clientBusy", "Too many requests at once"),
        t("runtime.clientBusyHelp", "Wait for the pending requests to finish, then try again."),
      ];
    case "REQUEST_TOO_LARGE":
      return [
        t("runtime.requestTooLarge", "Request too large"),
        t("runtime.requestTooLargeHelp", "The request is larger than the service accepts. Send less at once."),
      ];
    case "WEB_BUILD_MISMATCH":
      return [
        t("runtime.buildMismatch", "This page is out of date"),
        t("runtime.buildMismatchHelp", "This page and the service come from different builds. Reload the page or reinstall the complete release."),
      ];
  }
  return null;
}

/** What became of a Session or a request in it, in the same words on every host. */
function sessionReport(
  code: string | null | undefined,
  t: TFunction,
): [title: string, message: string] | null {
  switch (code) {
    case "THREAD_NOT_FOUND":
      return [
        t("runtime.sessionGone", "This Session no longer exists"),
        t("runtime.sessionGoneHelp", "It was deleted, so it cannot be opened or written to any more."),
      ];
    case "APPROVAL_EXPIRED":
      return [
        t("runtime.answerLate", "Your answer came too late"),
        t("runtime.answerLateHelp", "The request was already answered in another window, or its Turn was stopped. The conversation shows what came of it."),
      ];
    case "FORK_SHARES_FOLDER":
      return [
        t("runtime.forkShares", "The fork works in the same folder"),
        t("runtime.forkSharesHelp", "A fork gets its own copy of the folder only when the project folder is the top of a Git repository with at least one commit. What the fork changes here, the original Session sees too."),
      ];
  }
  return null;
}

/** The title and text of the runtime banner. */
export function runtimeNoticeText(
  code: string | null | undefined,
  serviceMessage: string,
  { serviceOffline, browser }: { serviceOffline: boolean; browser: boolean },
  t: TFunction,
): [title: string, message: string] {
  const report =
    (serviceOffline ? null : sessionReport(code, t)) ??
    (browser ? browserReport(code, serviceOffline, t) : null);
  return (
    report ?? [
      serviceOffline
        ? t("runtime.serviceUnavailable", "Local service unavailable")
        : t("runtime.requestFailed", "Request failed"),
      serviceMessage,
    ]
  );
}
