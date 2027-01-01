/**
 * Which Session this window shows, kept in its address: a reload, a second
 * window and a copied link each open the right one. While a Project without
 * Sessions is open, the address names the Project. A window without an address
 * starts with the Session last opened in any window.
 */

const THREAD_KEY = "deepcode.desktop.selectedThread";
const PROJECT_KEY = "deepcode.desktop.selectedProject";

/** This page stands beside another one, inside the same window. */
export const EMBEDDED = window.self !== window.top;

const parameters = () => new URLSearchParams(location.hash.slice(1));

function remember(name: string, value: string | null): void {
  const next = parameters();
  if (value) next.set(name, value);
  else next.delete(name);
  const hash = next.toString();
  history.replaceState(
    null,
    "",
    location.pathname + location.search + (hash && `#${hash}`),
  );
}

/** This window has an address of its own, not one left by another window. */
export const hasAddress = () =>
  parameters().has("session") || parameters().has("project");

export const rememberedSession = () =>
  hasAddress() ? parameters().get("session") : localStorage.getItem(THREAD_KEY);
export const rememberedProject = () =>
  parameters().get("project") ?? localStorage.getItem(PROJECT_KEY);

export function rememberSession(
  threadId: string | null,
  projectId: string | null,
): void {
  remember("session", threadId);
  remember("project", threadId ? null : projectId);
  if (EMBEDDED) {
    window.parent.postMessage({ beside: threadId }, location.origin);
    return;
  }
  if (threadId) localStorage.setItem(THREAD_KEY, threadId);
  else localStorage.removeItem(THREAD_KEY);
  if (projectId) localStorage.setItem(PROJECT_KEY, projectId);
}

export const rememberedBeside = () =>
  EMBEDDED ? null : parameters().get("beside");
export const rememberBeside = (threadId: string | null) =>
  remember("beside", threadId);

export const sessionAddress = (threadId: string) =>
  `${location.pathname}#session=${encodeURIComponent(threadId)}`;

/** Someone put another Session's link into this window. */
export function onSessionLink(listener: (threadId: string) => void): () => void {
  const follow = () => {
    const threadId = parameters().get("session");
    if (threadId) listener(threadId);
  };
  window.addEventListener("hashchange", follow);
  return () => window.removeEventListener("hashchange", follow);
}
