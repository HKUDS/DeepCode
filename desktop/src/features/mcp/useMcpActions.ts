import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import type { McpInventory, McpServerInfo } from "../../generated/app-server";
import { capabilitySummary } from "./mcpPresentation";
import type { McpCatalog } from "./useMcpCatalog";

export type McpActions = ReturnType<typeof useMcpActions>;

interface Feedback {
  tone: "success" | "error";
  message: string;
}

/** What is being done to a page's MCP servers, one thing at a time. */
export function useMcpActions(catalog: McpCatalog) {
  const { t } = useTranslation();
  const [busy, setBusy] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<Feedback | null>(null);
  const [authorizationUrl, setAuthorizationUrl] = useState<string | null>(null);
  const [signingIn, setSigningIn] = useState<string | null>(null);
  const { probe, setEnabled, startOAuth } = catalog;

  const perform = useCallback(async (key: string, operation: () => Promise<void>) => {
    setBusy(key);
    setFeedback(null);
    setAuthorizationUrl(null);
    try {
      await operation();
    } catch (cause) {
      setFeedback({
        tone: "error",
        message: cause instanceof Error ? cause.message : String(cause),
      });
    } finally {
      setBusy(null);
    }
  }, []);

  /**
   * Try a server, and turn it on if that works and `turnOn` asks for it. One
   * that still needs a key or a sign-in is left alone: its row asks for it,
   * and also says why a try failed.
   */
  const connect = useCallback(
    async (server: McpServerInfo, turnOn = false) => {
      if (
        server.missingEnvKeys.length ||
        server.authState === "login_required" ||
        server.configurationState === "blocked"
      )
        return;
      const result = await probe(server.id);
      if (!result.ok) return;
      const enable = turnOn && !server.enabled && server.source !== "plugin";
      if (enable) await setEnabled(server.id, true);
      const summary = capabilitySummary(t, result.toolCount, result.resourceCount, result.promptCount);
      setFeedback({
        tone: "success",
        message: enable
          ? t("mcp.feedback.connectedAndOn", "{{name}} works and is on: {{summary}}.", { name: server.name, summary })
          : t("mcp.feedback.testPassed", "{{name}} works: {{summary}}.", { name: server.name, summary }),
      });
    },
    [probe, setEnabled, t],
  );

  const signIn = (server: McpServerInfo) =>
    perform(`login:${server.id}`, async () => {
      const flow = await startOAuth(server.id);
      setSigningIn(server.id);
      setAuthorizationUrl(flow.authorizationUrl);
      setFeedback({
        tone: "success",
        message: t(
          "mcp.feedback.authorizationStarted",
          "Authorization started for {{name}}. Return here after approving access.",
          { name: server.name },
        ),
      });
    });

  // The browser answers the service, not this page; the list then says so.
  const signedIn = catalog.inventory?.servers.find(
    (server) => server.id === signingIn && server.authState === "authenticated",
  );
  useEffect(() => {
    if (!signedIn || busy) return;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- it reacts to the service's answer
    void perform(`test:${signedIn.id}`, async () => {
      setSigningIn(null);
      await connect(signedIn, true);
    });
  }, [busy, connect, perform, signedIn]);

  return { busy, feedback, setFeedback, authorizationUrl, perform, connect, signIn };
}

/** The same server in a later list. */
export function sameServer(inventory: McpInventory, server: McpServerInfo): McpServerInfo {
  return (
    inventory.servers.find(
      (item) => item.id === server.id && item.source === server.source,
    ) ?? server
  );
}
