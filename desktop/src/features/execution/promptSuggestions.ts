import { useEffect, useMemo, useState } from "react";

import type { FileEntry } from "../../generated/app-server";
import type { ClientRuntime } from "../../rpc/contracts";

/** What is being typed that the message box can complete. */
export interface PromptToken {
  kind: "/" | "@" | "$";
  /** Where its sign stands in the draft. */
  start: number;
  query: string;
}

/** The command, `@file` or `$skill` that ends at the caret, if any. */
export function promptTokenAt(value: string, caret: number): PromptToken | null {
  const before = value.slice(0, caret);
  if (/^\/\S*$/.test(value) && before) {
    return { kind: "/", start: 0, query: before.slice(1).toLocaleLowerCase() };
  }
  // Not inside a Latin word, so an e-mail address offers nothing; Chinese
  // text runs into the sign without a space. A path with spaces is quoted.
  const [, token, sign, quoted, word] =
    /(?:^|[^\w.@$-])(([@$])(?:"([^"\n]*)|([^\s@$]*)))$/.exec(before) ?? [];
  return token
    ? {
        kind: sign as PromptToken["kind"],
        start: caret - token.length,
        query: quoted ?? word,
      }
    : null;
}

/** Entries by how well they answer: the name's start, the name, the path. */
export function matchingFiles(entries: FileEntry[], query: string): FileEntry[] {
  const wanted = query.toLocaleLowerCase();
  const rank = ({ name, path }: FileEntry) => {
    const own = name.toLocaleLowerCase();
    const whole = path.toLocaleLowerCase();
    if (own.startsWith(wanted) || whole.startsWith(wanted)) return 0;
    if (own.includes(wanted)) return 1;
    return whole.includes(wanted) ? 2 : -1;
  };
  return entries
    .filter((entry) => !entry.hidden || wanted.includes("."))
    .map((entry) => ({ entry, rank: rank(entry) }))
    .filter((match) => match.rank >= 0)
    .sort((left, right) => left.rank - right.rank)
    .map((match) => match.entry);
}

/** The Session's files that answer a query; its top level for an empty one.
 * Null while there is nothing to show and the answer is not here yet. */
export function useFileMatches(
  runtime: ClientRuntime,
  threadId: string | null,
  query: string | null,
): FileEntry[] | null {
  const [listed, setListed] = useState<{
    threadId: string;
    query: string;
    entries: FileEntry[];
  } | null>(null);

  useEffect(() => {
    if (threadId === null || query === null) return;
    let cancelled = false;
    runtime
      .request("file/list", {
        threadId,
        ...(query ? { query, limit: 100 } : { depth: 1 }),
      })
      .then(
        (result) => {
          if (!cancelled) setListed({ threadId, query, entries: result.entries });
        },
        // A folder that cannot be read has nothing to offer.
        () => undefined,
      );
    return () => {
      cancelled = true;
    };
  }, [query, runtime, threadId]);

  // The last answer serves, narrowed, until the next one arrives.
  return useMemo(() => {
    if (query === null || listed?.threadId !== threadId) return null;
    const matches = matchingFiles(listed.entries, query);
    return matches.length || listed.query === query ? matches : null;
  }, [listed, query, threadId]);
}
