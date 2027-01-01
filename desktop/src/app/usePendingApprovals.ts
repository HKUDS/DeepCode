import { useCallback, useEffect, useState } from "react";

import type { Approval, ApprovalDecision } from "../generated/app-server";
import type { ClientRuntime } from "../rpc/contracts";

/**
 * What the waiting Sessions ask, in any Project. The page holds only the open
 * Session's approvals, so this reads the list while someone looks at it, again
 * whenever a Session starts or stops waiting.
 */
export function usePendingApprovals(
  runtime: ClientRuntime,
  waiting: readonly string[],
  shown: boolean,
) {
  const [approvals, setApprovals] = useState<Approval[]>([]);
  const [busy, setBusy] = useState(false);
  const wanted = shown ? waiting.join() : "";
  const refresh = useCallback(async () => {
    try {
      setApprovals((await runtime.request("approval/list", {})).approvals);
    } catch {
      // The Session itself still shows its question.
      setApprovals([]);
    }
  }, [runtime]);
  useEffect(() => {
    if (!wanted) return;
    let current = true;
    void runtime.request("approval/list", {}).then(
      (result) => current && setApprovals(result.approvals),
      () => undefined,
    );
    return () => {
      current = false;
    };
  }, [runtime, wanted]);
  const respond = useCallback(
    async (approvalId: string, decision: ApprovalDecision) => {
      setBusy(true);
      try {
        await runtime.request("approval/respond", { approvalId, decision });
      } catch {
        // Answered in another window meanwhile: the fresh list says so.
      } finally {
        await refresh();
        setBusy(false);
      }
    },
    [refresh, runtime],
  );
  return {
    approvals: approvals.filter((approval) => waiting.includes(approval.threadId)),
    busy,
    respond,
  };
}
