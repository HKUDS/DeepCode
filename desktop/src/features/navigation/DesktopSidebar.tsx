import {
  Blocks,
  Clock3,
  FolderOpen,
  Plus,
  Search,
  Settings,
  SquarePen,
  X,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import {
  isRecoveredHistoryProject,
  projectCanExecute,
} from "../../app/projectPresentation";
import type { Project, Thread } from "../../generated/app-server";
import { MOODS, needsYou, type Mood } from "../../app/attention";
import { sessionTitle } from "../../app/sessionTitle";
import { isComposing } from "../../app/composing";
import type { DesktopDestination } from "../../app/useDesktopUi";
import { BrandMark } from "../../components/BrandMark";
import {
  focusLost,
  isDialogOpen,
  restoreFocus,
} from "../../components/dialogStack";
import type { SidecarStatus } from "../../rpc/contracts";
import { runtimePhaseLabel } from "./runtimePhaseLabel";
import { COMMAND_KEY, commandHeld } from "../../platform/commandKey";
import { ProjectRow, type ProjectActions } from "./ProjectRow";
import { SessionRow, type RemoveSession } from "./SessionRow";
import { useProjectDisclosure } from "./useProjectDisclosure";
import type { TFunction } from "i18next";
import { useTranslation } from "react-i18next";

import styles from "./DesktopSidebar.module.css";


interface DesktopSidebarProps extends ProjectActions {
  /** The element id the narrow layout's menu button controls. */
  id?: string;
  /** On a narrow window the sidebar is a drawer, open or closed. */
  drawer?: "open" | "closed";
  /** Behind a panel that holds the keyboard (the floating review panel). */
  inert?: boolean;
  onRevealDrawer?(): void;
  onCloseDrawer?(): void;
  projects: Project[];
  threads: Thread[];
  moods: ReadonlyMap<string, Mood>;
  loaded: boolean;
  browserHost?: boolean;
  selectedProjectId: string | null;
  selectedThreadId: string | null;
  query: string;
  busy: boolean;
  runtime: SidecarStatus;
  destination: DesktopDestination;
  settingsOpen: boolean;
  onDestination(destination: DesktopDestination): void;
  onOpenSettings(): void;
  onQueryChange(query: string): void;
  onOpenProject(): void;
  onSelectProject(projectId: string): void;
  onCreateThread(): void;
  onSelectThread(threadId: string): void;
  onRenameThread(threadId: string, title: string): Promise<void>;
  onArchiveThread(threadId: string): Promise<void>;
  onDeleteThread(threadId: string): Promise<void>;
}

interface SidebarProjectGroup {
  key: string;
  project: Project | null;
  displayName: string;
  description: string;
  /** Tells it from the others with its name, if there are any. */
  folder?: string;
  threads: Thread[];
  active: boolean;
}

function matches(
  project: Project,
  thread: Thread,
  normalizedQuery: string,
  t: TFunction,
): boolean {
  if (!normalizedQuery) return true;
  return [
    project.displayName,
    project.canonicalPath,
    sessionTitle(thread.title, t),
    thread.workspacePath,
  ]
    .join("\n")
    .toLocaleLowerCase()
    .includes(normalizedQuery);
}

function projectDescription(project: Project): string {
  const segments = project.canonicalPath.split("/").filter(Boolean);
  if (segments.length < 2) return project.canonicalPath;
  return `…/${segments.slice(-2).join("/")}`;
}

/** As much of where it lies as no other project of its name shares. */
function folderApart(project: Project, listed: Project[]): string | undefined {
  const upwards = ({ canonicalPath }: Project) =>
    canonicalPath.split(/[\\/]/).filter(Boolean).reverse();
  const others = listed
    .filter(
      ({ id, displayName }) =>
        id !== project.id && displayName === project.displayName,
    )
    .map(upwards);
  if (!others.length) return undefined;
  const own = upwards(project);
  const shared = Math.max(
    ...others.map((path) => own.findIndex((folder, at) => folder !== path[at])),
  );
  // Its own folder says nothing when the others are called that too.
  return own.slice(shared && 1, shared + 1).reverse().join("/");
}

export function DesktopSidebar({
  projects,
  threads,
  moods,
  loaded,
  browserHost = false,
  selectedProjectId,
  selectedThreadId,
  query,
  busy,
  runtime,
  destination,
  settingsOpen,
  onDestination,
  onOpenSettings,
  onQueryChange,
  onOpenProject,
  onSelectProject,
  onRenameProject,
  onTrustProject,
  onRemoveProject,
  onCreateThread,
  onSelectThread,
  onRenameThread,
  onArchiveThread,
  onDeleteThread,
  id,
  drawer,
  inert,
  onRevealDrawer,
  onCloseDrawer,
}: DesktopSidebarProps) {
  const { t } = useTranslation();
  const searchRef = useRef<HTMLInputElement | null>(null);
  const normalizedQuery = query.trim().toLocaleLowerCase();
  const selectedProject =
    projects.find((project) => project.id === selectedProjectId) ?? null;
  const canCreateThread = projectCanExecute(selectedProject);
  // Here and not in the row: a Session that stops on a question half way
  // through its new name moves to the top of the list.
  const [renaming, setRenaming] = useState<Renaming | null>(null);
  // On another page no Session is the one being looked at.
  const activeThreadId = destination === "threads" ? selectedThreadId : null;
  // Sessions that stand still until someone acts, whatever project they are
  // in. They stand at the top instead of in their project until then.
  const waitingThreads = useMemo(
    () =>
      threads
        .filter(needsYou)
        .flatMap((thread) => {
          const project = projects.find((entry) => entry.id === thread.projectId);
          return project && matches(project, thread, normalizedQuery, t)
            ? [{ thread, project }]
            : [];
        })
        .sort((left, right) =>
          right.thread.updatedAt.localeCompare(left.thread.updatedAt),
        ),
    [normalizedQuery, projects, t, threads],
  );
  const projectGroups = useMemo<SidebarProjectGroup[]>(() => {
    const projectById = new Map(projects.map((project) => [project.id, project]));
    const recoveredProjectIds = new Set(
      projects
        .filter(isRecoveredHistoryProject)
        .map((project) => project.id),
    );
    const regularGroups: SidebarProjectGroup[] = projects
      .filter((project) => !recoveredProjectIds.has(project.id))
      .map((project, _at, listed) => {
        const projectThreads = threads
          .filter(
            (thread) =>
              thread.projectId === project.id && !needsYou(thread),
          )
          .filter((thread) => matches(project, thread, normalizedQuery, t))
          .sort((left, right) =>
            right.updatedAt.localeCompare(left.updatedAt),
          );
        return {
          key: project.id,
          project,
          displayName: project.displayName,
          description: projectDescription(project),
          folder: folderApart(project, listed),
          threads: projectThreads,
          active: project.id === selectedProjectId,
        };
      })
      .filter((group) => !normalizedQuery || group.threads.length > 0);

    const recoveredThreads = threads
      .filter(
        (thread) =>
          recoveredProjectIds.has(thread.projectId) &&
          !needsYou(thread),
      )
      .filter((thread) => {
        const project = projectById.get(thread.projectId);
        return project ? matches(project, thread, normalizedQuery, t) : false;
      })
      .sort((left, right) => right.updatedAt.localeCompare(left.updatedAt));
    if (recoveredThreads.length > 0) {
      regularGroups.push({
        key: "recovered-history",
        project: null,
        displayName: t("sidebar.previousSessions", "Previous Sessions"),
        description: t("sidebar.folderUnavailable", "Original folders unavailable"),
        threads: recoveredThreads,
        active: recoveredThreads.some(
          (thread) => thread.projectId === selectedProjectId,
        ),
      });
    }
    return regularGroups;
  }, [normalizedQuery, projects, selectedProjectId, t, threads]);
  const activeGroupKey =
    projectGroups.find((group) => group.active)?.key ?? null;
  const disclosure = useProjectDisclosure(activeGroupKey);
  const { expand } = disclosure;
  // The new one is to be seen in the list.
  const createThread = useCallback(() => {
    if (selectedProjectId) expand(selectedProjectId);
    onCreateThread();
  }, [expand, onCreateThread, selectedProjectId]);

  // A Session that leaves the list takes the focus along. After the last match
  // of a search only the search field is left.
  const [places, setPlaces] = useState<Parameters<RemoveSession>[1]>([]);
  useEffect(() => {
    if (places.length && focusLost()) {
      restoreFocus(places.find((place) => place?.isConnected) ?? searchRef.current);
    }
  }, [places]);
  const removeWith =
    (remove: (threadId: string) => Promise<void>): RemoveSession =>
    async (threadId, next) => {
      await remove(threadId);
      setPlaces(next);
    };
  const archiveSession = removeWith(onArchiveThread);
  const deleteSession = removeWith(onDeleteThread);

  // Cmd+K on a narrow window first opens the drawer the search field is in;
  // the field takes focus once the drawer is open.
  const searchWhenOpen = useRef(false);
  useEffect(() => {
    if (drawer !== "open" || !searchWhenOpen.current) return;
    searchWhenOpen.current = false;
    searchRef.current?.focus();
    searchRef.current?.select();
  }, [drawer]);

  useEffect(() => {
    const handleShortcut = (event: KeyboardEvent) => {
      if (!commandHeld(event) || event.altKey) return;
      // Behind something that holds the keyboard, the sidebar takes no shortcut.
      if (inert || isDialogOpen()) return;
      if (event.key.toLocaleLowerCase() === "k") {
        event.preventDefault();
        if (drawer === "closed") {
          searchWhenOpen.current = true;
          onRevealDrawer?.();
          return;
        }
        searchRef.current?.focus();
        searchRef.current?.select();
      }
      if (
        event.key.toLocaleLowerCase() === "n" &&
        canCreateThread &&
        !busy
      ) {
        event.preventDefault();
        createThread();
      }
    };
    window.addEventListener("keydown", handleShortcut);
    return () => window.removeEventListener("keydown", handleShortcut);
  }, [busy, canCreateThread, createThread, drawer, inert, onRevealDrawer]);

  return (
    <aside
      id={id}
      className={styles.sidebar}
      aria-label={t("sidebar.label", "Projects and Sessions")}
      data-drawer={drawer}
      inert={inert}
    >
      <div className={styles.brandRow}>
        <BrandMark size={20} />
        <strong>DeepCode</strong>
        {drawer ? (
          // A phone has no Escape key, and the menu button is behind the drawer.
          <button
            className={styles.drawerClose}
            type="button"
            onClick={onCloseDrawer}
            aria-label={t("sidebar.closeNavigation", "Close navigation")}
          >
            <X size={16} />
          </button>
        ) : null}
      </div>

      <div className={styles.destinations}>
        <button
          type="button"
          onClick={createThread}
          disabled={busy || !canCreateThread}
        >
          <SquarePen size={16} />
          {t("sidebar.newThread", "New Session")}
          {/* A browser keeps this one for its own new window. */}
          {browserHost ? null : <kbd>{COMMAND_KEY}N</kbd>}
        </button>
        <label className={styles.search}>
          <Search size={16} aria-hidden="true" />
          <span className={styles.srOnly}>{t("sidebar.searchSessions", "Search Sessions")}</span>
          <input
            ref={searchRef}
            value={query}
            onChange={(event) => onQueryChange(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Escape") {
                onQueryChange("");
                event.currentTarget.blur();
              }
              const found =
                waitingThreads[0]?.thread ?? projectGroups[0]?.threads[0];
              // An Enter that ends an input method's composition is not one.
              if (
                event.key === "Enter" &&
                !isComposing(event.nativeEvent) &&
                normalizedQuery &&
                found
              ) {
                // It closes the drawer, and the same press would then open it
                // again from the menu button, which has the focus by then.
                event.preventDefault();
                onSelectThread(found.id);
              }
            }}
            placeholder={t("sidebar.searchSessions", "Search Sessions")}
            spellCheck={false}
          />
          {query ? (
            <button
              type="button"
              onClick={() => {
                onQueryChange("");
                searchRef.current?.focus();
              }}
              aria-label={t("sidebar.clearSearch", "Clear search")}
            >
              <X size={14} />
            </button>
          ) : (
            <kbd>{COMMAND_KEY}K</kbd>
          )}
        </label>
        <nav aria-label={t("sidebar.destinations", "DeepCode destinations")}>
          <button
            type="button"
            data-active={destination === "automations"}
            onClick={() => onDestination("automations")}
          >
            <Clock3 size={16} />
            {t("sidebar.automations", "Automations")}
          </button>
          <button
            type="button"
            data-active={["skills", "plugins", "mcp"].includes(destination)}
            title={t("sidebar.extensionsHint", "Skills, plugins and MCP servers")}
            onClick={() => onDestination("skills")}
          >
            <Blocks size={16} />
            {t("sidebar.extensions", "Extensions")}
          </button>
        </nav>
      </div>

      <nav className={styles.projectList} aria-label={t("sidebar.sessionHistory", "Session history")}>
        {waitingThreads.length ? (
          <section
            className={styles.waiting}
            aria-label={t("sidebar.waiting", "Waiting for you")}
          >
            <div className={styles.sectionHeading}>
              <span>{t("sidebar.waiting", "Waiting for you")}</span>
            </div>
            {waitingThreads.map(({ thread, project }) => (
              <SessionRow
                key={thread.id}
                thread={thread}
                note={projects.length > 1 ? project.displayName : undefined}
                active={thread.id === activeThreadId}
                mood="waiting"
                busy={busy}
                renaming={renaming?.threadId === thread.id ? renaming.name : null}
                onRenaming={(name) =>
                  setRenaming(name === null ? null : { threadId: thread.id, name })
                }
                onSelect={onSelectThread}
                onRename={onRenameThread}
                onArchive={archiveSession}
                onDelete={deleteSession}
              />
            ))}
          </section>
        ) : null}
        <div className={styles.sectionHeading}>
          <span>{t("sidebar.projects", "Projects")}</span>
          <button
            type="button"
            onClick={onOpenProject}
            disabled={busy}
            aria-label={t("sidebar.openProject", "Open project folder")}
            title={t("sidebar.openProject", "Open project folder")}
          >
            <Plus size={16} />
          </button>
        </div>
        {projects.length === 0 && !loaded ? null : projects.length === 0 ? (
          <button className={styles.emptyProject} type="button" onClick={onOpenProject}>
            <FolderOpen size={18} />
            <span>
              <strong>{t("sidebar.openFolder", "Open a local folder")}</strong>
              <small>{t("sidebar.openFolderHint", "Your CLI Sessions will appear here.")}</small>
            </span>
          </button>
        ) : normalizedQuery && projectGroups.length === 0 && waitingThreads.length === 0 ? (
          <div className={styles.noResults}>
            <Search size={16} />
            <strong>{t("sidebar.noResults", "No matching Sessions")}</strong>
            <small>{t("sidebar.noResultsHint", "Search by title, project, or workspace path.")}</small>
          </div>
        ) : (
          projectGroups.map((group) => {
            const project = group.project;
            const expanded =
              Boolean(normalizedQuery) || disclosure.isExpanded(group.key);
            return (
              <section className={styles.projectGroup} key={group.key}>
                <ProjectRow
                  project={project}
                  name={group.displayName}
                  description={group.description}
                  folder={group.folder}
                  active={group.active}
                  expanded={expanded}
                  controls={`project-sessions-${group.key}`}
                  mood={
                    expanded
                      ? undefined
                      : MOODS.find(
                          (mood) =>
                            mood !== "idle" &&
                            group.threads.some((thread) => moods.get(thread.id) === mood),
                        )
                  }
                  working={threads.some(
                    (thread) =>
                      thread.projectId === project?.id &&
                      (thread.status === "running" || thread.status === "waiting"),
                  )}
                  busy={busy}
                  onOpen={() => {
                    // An unfolded list only folds, unless it is empty or the
                    // search holds it open: then the row is there to be opened.
                    if (
                      project &&
                      project.id !== selectedProjectId &&
                      (!expanded || normalizedQuery || !group.threads.length)
                    ) {
                      expand(group.key);
                      onSelectProject(project.id);
                    } else {
                      disclosure.toggle(group.key);
                    }
                  }}
                  onRenameProject={onRenameProject}
                  onTrustProject={onTrustProject}
                  onRemoveProject={onRemoveProject}
                />

                <ProjectSessions
                  id={`project-sessions-${group.key}`}
                  moods={moods}
                  expanded={
                    expanded &&
                    // Its only Sessions stand under "Waiting for you".
                    (group.threads.length > 0 ||
                      !waitingThreads.some(({ project }) => project.id === group.key))
                  }
                  threads={group.threads}
                  selectedThreadId={activeThreadId}
                  searching={Boolean(normalizedQuery)}
                  busy={busy}
                  renaming={renaming}
                  onRenaming={setRenaming}
                  onSelectThread={(threadId) => {
                    expand(group.key);
                    onSelectThread(threadId);
                  }}
                  onRenameThread={onRenameThread}
                  onArchiveThread={archiveSession}
                  onDeleteThread={deleteSession}
                />
              </section>
            );
          })
        )}
      </nav>

      <footer className={styles.footer}>
        <button
          className={styles.settings}
          type="button"
          data-active={settingsOpen}
          onClick={onOpenSettings}
        >
          <Settings size={16} />
          {t("sidebar.settings", "Settings")}
        </button>
        {/* Ready is the normal state: a dot, and the words for a screen reader. */}
        <span
          className={runtime.phase === "ready" ? styles.srOnly : styles.runtimePhase}
        >
          {runtimePhaseLabel(runtime.phase, t)}
        </span>
        <i
          className={styles.runtimeDot}
          data-phase={runtime.phase}
          title={runtimePhaseLabel(runtime.phase, t)}
          aria-hidden="true"
        />
      </footer>
    </aside>
  );
}

const SESSION_PREVIEW_LIMIT = 6;

/** A Session's new name, as far as it has been typed. */
interface Renaming {
  threadId: string;
  name: string;
}

interface ProjectSessionsProps {
  id: string;
  moods: ReadonlyMap<string, Mood>;
  expanded: boolean;
  threads: Thread[];
  selectedThreadId: string | null;
  searching: boolean;
  busy: boolean;
  renaming: Renaming | null;
  onRenaming(renaming: Renaming | null): void;
  onSelectThread(threadId: string): void;
  onRenameThread(threadId: string, title: string): Promise<void>;
  onArchiveThread: RemoveSession;
  onDeleteThread: RemoveSession;
}

function ProjectSessions({
  id,
  moods,
  expanded,
  threads,
  selectedThreadId,
  searching,
  busy,
  renaming,
  onRenaming,
  onSelectThread,
  onRenameThread,
  onArchiveThread,
  onDeleteThread,
}: ProjectSessionsProps) {
  const [showAll, setShowAll] = useState(false);
  const { t } = useTranslation();

  if (!expanded) return null;

  const visibleThreads =
    searching || showAll
      ? threads
      : // The latest few, and always the open one and those with news.
        threads.filter(
          (thread, index) =>
            index < SESSION_PREVIEW_LIMIT ||
            thread.id === selectedThreadId ||
            (moods.get(thread.id) ?? "idle") !== "idle",
        );
  const hiddenCount = threads.length - visibleThreads.length;

  return (
    <div className={styles.threadList} id={id}>
      {threads.length === 0 ? (
        <p className={styles.noSessions}>{t("sidebar.noSessions", "No Sessions")}</p>
      ) : (
        visibleThreads.map((thread) => (
          <SessionRow
            key={thread.id}
            thread={thread}
            active={thread.id === selectedThreadId}
            mood={moods.get(thread.id) ?? "idle"}
            busy={busy}
            renaming={renaming?.threadId === thread.id ? renaming.name : null}
            onRenaming={(name) =>
              onRenaming(name === null ? null : { threadId: thread.id, name })
            }
            onSelect={onSelectThread}
            onRename={onRenameThread}
            onArchive={onArchiveThread}
            onDelete={onDeleteThread}
          />
        ))
      )}
      {!searching && (hiddenCount > 0 || (showAll && threads.length > SESSION_PREVIEW_LIMIT)) ? (
        <button
          type="button"
          className={styles.showMore}
          onClick={() => setShowAll((current) => !current)}
        >
          {showAll ? t("sidebar.showLess", "Show less") : t("sidebar.showMore", "Show {{count}} more", { count: hiddenCount })}
        </button>
      ) : null}
    </div>
  );
}
