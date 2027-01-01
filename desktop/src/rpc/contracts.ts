/** Typed protocol relationships shared by the desktop runtime and test doubles. */

import type {
  DiagnosticsSnapshot,
  MethodParams,
  MethodResults,
  Notifications,
} from "../generated/app-server";

export type RpcMethod = keyof MethodParams & keyof MethodResults;
export type NotificationMethod = keyof Notifications;

export interface RpcRequest<M extends RpcMethod = RpcMethod> {
  jsonrpc: "2.0";
  id: number;
  method: M;
  params: MethodParams[M];
}

export interface RpcSuccess<M extends RpcMethod = RpcMethod> {
  jsonrpc: "2.0";
  id: number;
  result: MethodResults[M];
}

export interface RpcErrorData {
  code: string;
  retryable: boolean;
  correlationId: string;
  details?: Record<string, unknown>;
}

export interface RpcFailure {
  jsonrpc: "2.0";
  id: number | string | null;
  error: {
    code: number;
    message: string;
    data: RpcErrorData;
  };
}

export interface RpcNotification<
  M extends NotificationMethod = NotificationMethod,
> {
  jsonrpc: "2.0";
  method: M;
  params: Notifications[M];
}

export type AnyRpcRequest = {
  [M in RpcMethod]: RpcRequest<M>;
}[RpcMethod];

export type AnyRpcNotification = {
  [M in NotificationMethod]: RpcNotification<M>;
}[NotificationMethod];

export interface RpcTransport {
  request<M extends RpcMethod>(
    method: M,
    params: MethodParams[M],
  ): Promise<MethodResults[M]>;
}

export interface SidecarStatus {
  phase: "starting" | "ready" | "stopping" | "stopped" | "crashed";
  message: string | null;
  /** Connection failure code, when the transport can identify the cause. */
  errorCode?: string | null;
  launchSource: string | null;
  serverInfo: MethodResults["initialize"] | null;
}

export interface BridgeError {
  code: string;
  message: string;
  retryable: boolean;
  data?: unknown;
}

export interface DesktopUpdateInfo {
  currentVersion: string;
  version: string;
  date: string | null;
  body: string | null;
}

export interface DesktopUpdateProgress {
  phase: "started" | "progress" | "finished";
  downloadedBytes: number;
  totalBytes: number | null;
}

export interface ClientRuntime extends RpcTransport {
  readonly host?: {
    kind: "desktop" | "browser";
    nativeOpen: boolean;
    updates: boolean;
  };
  status(): Promise<SidecarStatus>;
  restart(): Promise<SidecarStatus>;
  serviceStatus?(): Promise<{ phase: string; activeTurns: number; queuedTurns: number; terminals: number }>;
  stopService?(): Promise<void>;
  pickDirectory(): Promise<string | null>;
  pickFile(threadId?: string): Promise<string | null>;
  /** `onUpload` hears the names of files that take time to get here. */
  pickContextFiles(
    threadId?: string,
    onUpload?: (names: string[]) => void,
  ): Promise<string[]>;
  /** Copy the browser's files into the Session's workspace. */
  uploadFiles?(threadId: string, files: File[]): Promise<string[]>;
  /** Delete the copy of a file that its message will not carry after all. */
  discardUpload?(threadId: string, path: string): Promise<void>;
  /** Files dragged onto the native window: null while they hover over it. */
  onFileDrag?(listener: (paths: string[] | null) => void): Promise<() => void>;
  downloadFile?(threadId: string, path: string): Promise<void>;
  exportDiagnostics(diagnostics: DiagnosticsSnapshot): Promise<string | null>;
  /** Open a local file in the platform's default application. */
  openPath(path: string): Promise<void>;
  checkForUpdate(): Promise<DesktopUpdateInfo | null>;
  installUpdate(
    listener: (progress: DesktopUpdateProgress) => void,
  ): Promise<void>;
  onNotification(
    listener: (notification: AnyRpcNotification) => void,
  ): Promise<() => void>;
  onStatus(listener: (status: SidecarStatus) => void): Promise<() => void>;
  onLog(listener: (message: string) => void): Promise<() => void>;
}
