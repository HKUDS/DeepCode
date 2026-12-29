import {
  Blocks,
  ChevronRight,
  Clock3,
  Folder,
  FolderClock,
  FolderOpen,
  Plus,
  Search,
  Settings,
  ShieldAlert,
  SquarePen,
  X,
} from "lucide-react";
import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";

import {
  isRecoveredHistoryProject,
  projectCanExecute,
} from "../../app/projectPresentation";
import type { Project, Thread } from "../../generated/app-server";
import { folderHolder, type WorkingTurns } from "../../app/folderQueue";
import type { DesktopDestination } from "../../app/useDesktopUi";
import { BrandMark } from "../../components/BrandMark";
import type { SidecarStatus } from "../../rpc/contracts";
import { runtimePhaseLabel } from "./runtimePhaseLabel";
import { COMMAND_KEY } from "../../platform/commandKey";
import { SessionRow } from "./SessionRow";
import { useProjectDisclosure } from "./useProjectDisclosure";
import { useTranslation } from "react-i18next";

import styles from "./DesktopSidebar.module.css";


interface DesktopSidebarProps {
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
  workingTurns: WorkingTurns;
  loaded: boolean;
  browserHost?: boolean;
  selectedProjectId: string | null;
  selectedThreadId: string | null;
  query: string;
  busy: boolean;
  runtime: SidecarStatus;
  /** The host's own control beside Settings (the browser's sign-out). */
  account?: ReactNode;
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
  threads: Thread[];
  active: boolean;
}

function matches(
  project: Project,
  thread: Thread,
  normalizedQuery: string,
): boolean {
  if (!normalizedQuery) return true;
  return [project.displayName, project.canonicalPath, thread.title, thread.workspacePath]
    .join("\n")
    .toLocaleLowerCase()
    .includes(normalizedQuery);
}

function projectDescription(project: Project): string {
  const segments = project.canonicalPath.split("/").filter(Boolean);
  if (segments.length < 2) return project.canonicalPath;
  return `…/${segments.slice(-2).join("/")}`;
}

export function DesktopSidebar({
  projects,
  threads,
  workingTurns,
  loaded,
  browserHost = false,
  selectedProjectId,
  selectedThreadId,
  query,
  busy,
  runtime,
  account,
  destination,
  settingsOpen,
  onDestination,
  onOpenSettings,
  onQueryChange,
  onOpenProject,
  onSelectProject,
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
  // On another page no Session is the one being looked at.
  const activeThreadId = destination === "threads" ? selectedThreadId : null;
  // Sessions stopped on a question, whatever project they are in. They stand
  // at the top instead of in their project until they are answered.
  const waitingThreads = useMemo(
    () =>
      threads
        .filter((thread) => thread.status === "waiting")
        .flatMap((thread) => {
          const project = projects.find((entry) => entry.id === thread.projectId);
          return project && matches(project, thread, normalizedQuery)
            ? [{ thread, project }]
            : [];
        })
        .sort((left, right) =>
          right.thread.updatedAt.localeCompare(left.thread.updatedAt),
        ),
    [normalizedQuery, projects, threads],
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
      .map((project) => {
        const projectThreads = threads
          .filter(
            (thread) =>
              thread.projectId === project.id && thread.status !== "waiting",
          )
          .filter((thread) => matches(project, thread, normalizedQuery))
          .sort((left, right) =>
            right.updatedAt.localeCompare(left.updatedAt),
          );
        return {
          key: project.id,
          project,
          displayName: project.displayName,
          description: projectDescription(project),
          threads: projectThreads,
          active: project.id === selectedProjectId,
        };
      })
      .filter((group) => !normalizedQuery || group.threads.length > 0);

    const recoveredThreads = threads
      .filter(
        (thread) =>
          recoveredProjectIds.has(thread.projectId) &&
          thread.status !== "waiting",
      )
      .filter((thread) => {
        const project = projectById.get(thread.projectId);
        return project ? matches(project, thread, normalizedQuery) : false;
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
      if (!(event.metaKey || event.ctrlKey) || event.altKey) return;
      // Behind a panel that holds the keyboard, the sidebar takes no shortcut.
      if (inert) return;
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
        onCreateThread();
      }
    };
    window.addEventListener("keydown", handleShortcut);
    return () => window.removeEventListener("keydown", handleShortcut);
  }, [busy, canCreateThread, drawer, inert, onCreateThread, onRevealDrawer]);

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
          onClick={onCreateThread}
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
                !event.nativeEvent.isComposing &&
                normalizedQuery &&
                found
              ) {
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
                busy={busy}
                onSelect={onSelectThread}
                onRename={onRenameThread}
                onArchive={onArchiveThread}
                onDelete={onDeleteThread}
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
                <button
                  type="button"
                  className={styles.projectButton}
                  data-active={group.active}
                  data-static={!project || undefined}
                  aria-expanded={expanded}
                  aria-controls={`project-sessions-${group.key}`}
                  onClick={() => {
                    if (project && project.id !== selectedProjectId) {
                      disclosure.expand(group.key);
                      onSelectProject(project.id);
                    } else {
                      disclosure.toggle(group.key);
                    }
                  }}
                  title={project?.canonicalPath ?? group.description}
                >
                  {project ? (
                    group.active ? (
                      <FolderOpen size={16} />
                    ) : (
                      <Folder size={16} />
                    )
                  ) : (
                    <FolderClock size={16} />
                  )}
                  <strong>{group.displayName}</strong>
                  {project?.trustState === "untrusted" ? (
                    <ShieldAlert
                      size={14}
                      className={styles.untrusted}
                      aria-label={t("sidebar.projectUntrusted", "Project not trusted")}
                    />
                  ) : null}
                  <ChevronRight
                    size={14}
                    className={styles.disclosure}
                    aria-hidden="true"
                  />
                </button>

                <ProjectSessions
                  id={`project-sessions-${group.key}`}
                  isQueued={(thread) =>
                    folderHolder(thread, threads, workingTurns) !== null
                  }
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
                  onSelectThread={(threadId) => {
                    disclosure.expand(group.key);
                    onSelectThread(threadId);
                  }}
                  onRenameThread={onRenameThread}
                  onArchiveThread={onArchiveThread}
                  onDeleteThread={onDeleteThread}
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
        {account}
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

interface ProjectSessionsProps {
  id: string;
  isQueued(thread: Thread): boolean;
  expanded: boolean;
  threads: Thread[];
  selectedThreadId: string | null;
  searching: boolean;
  busy: boolean;
  onSelectThread(threadId: string): void;
  onRenameThread(threadId: string, title: string): Promise<void>;
  onArchiveThread(threadId: string): Promise<void>;
  onDeleteThread(threadId: string): Promise<void>;
}

function ProjectSessions({
  id,
  isQueued,
  expanded,
  threads,
  selectedThreadId,
  searching,
  busy,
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
      : // The latest few, and always the open one and those at work.
        threads.filter(
          (thread, index) =>
            index < SESSION_PREVIEW_LIMIT ||
            thread.id === selectedThreadId ||
            thread.status === "running",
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
            queued={isQueued(thread)}
            busy={busy}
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
