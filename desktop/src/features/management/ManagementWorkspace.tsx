import { useTranslation } from "react-i18next";

import type { Project, SkillInfo, Thread } from "../../generated/app-server";
import type { DesktopDestination } from "../../app/useDesktopUi";
import type { ClientRuntime } from "../../rpc/contracts";
import { AutomationsPage } from "../automations/AutomationsPage";
import { SkillsPage } from "../extensions/SkillsPage";
import { PluginsPage } from "../plugins/PluginsPage";
import { McpPage } from "../mcp/McpPage";
import styles from "./ManagementWorkspace.module.css";

interface ManagementWorkspaceProps {
  destination: DesktopDestination;
  onDestination(destination: DesktopDestination): void;
  runtime: ClientRuntime;
  project: Project | null;
  onThreadCreated(thread: Thread): void;
  onOpenThread(threadId: string): void;
  onCreateSkill(skill: SkillInfo): Promise<void>;
  onTry(prompt: string): void;
  /** A form here holds something that is not saved. */
  onDirtyChange(dirty: boolean): void;
}

export function ManagementWorkspace({
  destination,
  onDestination,
  runtime,
  project,
  onThreadCreated,
  onOpenThread,
  onCreateSkill,
  onTry,
  onDirtyChange,
}: ManagementWorkspaceProps) {
  const { t } = useTranslation();
  if (destination === "automations") {
    return (
      <AutomationsPage
        key={project?.id ?? "global"}
        runtime={runtime}
        project={project}
        onThreadCreated={onThreadCreated}
        onOpenThread={onOpenThread}
        onDirtyChange={onDirtyChange}
      />
    );
  }
  const extensions = [
    ["skills", t("sidebar.skills", "Skills")],
    ["plugins", t("sidebar.plugins", "Plugins")],
    ["mcp", t("sidebar.mcp", "MCP")],
  ] as const;
  return (
    <div className={styles.extensions}>
      <nav aria-label={t("sidebar.extensions", "Extensions")}>
        {extensions.map(([value, label]) => (
          <button
            type="button"
            key={value}
            aria-current={destination === value ? "page" : undefined}
            onClick={() => onDestination(value)}
          >
            {label}
          </button>
        ))}
      </nav>
      {destination === "skills" ? (
        <SkillsPage
          runtime={runtime}
          project={project}
          onCreateSkill={onCreateSkill}
        />
      ) : destination === "plugins" ? (
        <PluginsPage runtime={runtime} project={project} onTry={onTry} />
      ) : (
        <McpPage
          key={project?.id ?? "global"}
          runtime={runtime}
          project={project}
          onDirtyChange={onDirtyChange}
        />
      )}
    </div>
  );
}
