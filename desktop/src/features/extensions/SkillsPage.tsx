import type { TFunction } from "i18next";
import { ChevronLeft, RefreshCw } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import type {
  ConfigScope,
  Project,
  SkillInfo,
} from "../../generated/app-server";
import { Switch } from "../../components/Switch";
import { confirmAction } from "../../platform/confirmAction";
import type { ClientRuntime } from "../../rpc/contracts";
import styles from "../management/ManagementWorkspace.module.css";
import { MarkdownContent } from "../thread/MarkdownContent";
import { configScopeLabel } from "../../app/configScope";
import { serviceText } from "../../app/serviceText";
import { skillOriginLabel, skillStatusLabel } from "./skillPresentation";
import { useSkillManagement } from "./useSkillManagement";

interface SkillsPageProps {
  runtime: ClientRuntime;
  project: Project | null;
  onCreateSkill(skill: SkillInfo): Promise<void>;
}

export function SkillsPage({ runtime, project, onCreateSkill }: SkillsPageProps) {
  const { t } = useTranslation();
  const catalog = useSkillManagement(runtime, project?.id ?? null);
  const [scope, setScope] = useState<ConfigScope>("project");
  const [creating, setCreating] = useState(false);
  const creator = catalog.authoringSkillId
    ? catalog.skills.find(
        (skill) =>
          skill.id === catalog.authoringSkillId &&
          skill.selectable &&
          skill.enabled,
      )
    : undefined;

  const createSkill = async () => {
    if (!creator || creating) return;
    setCreating(true);
    try {
      await onCreateSkill(creator);
    } finally {
      setCreating(false);
    }
  };

  const importSkill = async () => {
    const path = await runtime.pickDirectory();
    if (path) await catalog.importSkill(path, scope);
  };

  const setEnabled = (skill: SkillInfo) =>
    void catalog.setEnabled(skill.id, !skill.enabled, scope);

  const removeSkill = async (skill: SkillInfo) => {
    if (
      await confirmAction(
        t("skills.deleteConfirm", "Delete the managed Skill “{{name}}”?", {
          name: skill.name,
        }),
        { destructive: true, confirmLabel: t("skills.delete", "Delete") },
      )
    ) {
      await catalog.deleteSkill(skill.id);
    }
  };

  const error = catalog.error ? (
    <p className={styles.errorBanner}>{catalog.error}</p>
  ) : null;

  const selected = catalog.selectedSkill;
  if (selected) {
    return (
      <section className={styles.page} aria-labelledby="skills-title">
        <button type="button" className={styles.back} onClick={catalog.closeSkill}>
          <ChevronLeft size={15} aria-hidden="true" />
          {t("skills.title", "Skills")}
        </button>
        <header className={styles.pageHeader}>
          <div>
            <h1 id="skills-title">{skillName(selected, t)}</h1>
            <p>{selected.shortDescription ?? selected.description}</p>
          </div>
          <div className={styles.headerActions}>
            {selected.configurableScopes.length ? (
              <button
                className={styles.secondaryButton}
                type="button"
                disabled={catalog.loading}
                onClick={() => setEnabled(selected)}
              >
                {selected.enabled
                  ? t("skills.disable", "Disable")
                  : t("skills.enable", "Enable")}
              </button>
            ) : null}
            {selected.deletable ? (
              <button
                className={styles.dangerButton}
                type="button"
                disabled={catalog.loading}
                onClick={() => void removeSkill(selected)}
              >
                {t("skills.delete", "Delete")}
              </button>
            ) : null}
          </div>
        </header>
        {error}
        {selected.error ? (
          <p className={styles.errorBanner}>{serviceText(selected.error)}</p>
        ) : null}
        <dl className={styles.metadata}>
          {selected.status !== "active" ? (
            <div>
              <dt>{t("skills.detail.status", "Status")}</dt>
              <dd>{skillStatusLabel(selected.status, t)}</dd>
            </div>
          ) : null}
          <div>
            <dt>{t("skills.detail.location", "Location")}</dt>
            <dd title={selected.revision}>{selected.location}</dd>
          </div>
          {selected.allowedTools.length ? (
            <div>
              <dt>{t("skills.detail.intendedTools", "Intended tools")}</dt>
              <dd>{selected.allowedTools.join(", ")}</dd>
            </div>
          ) : null}
          <div>
            <dt>{t("skills.detail.invocation", "Invocation")}</dt>
            <dd>
              {selected.allowImplicitInvocation
                ? t("skills.detail.invocationAutomatic", "Explicit or automatic")
                : t("skills.detail.invocationExplicit", "Explicit selection only")}
            </dd>
          </div>
        </dl>
        <MarkdownContent>{selected.instructions}</MarkdownContent>
        {selected.truncated ? (
          <p className={styles.note}>
            {t(
              "skills.detail.truncated",
              "Instructions were truncated at the safe preview limit.",
            )}
          </p>
        ) : null}
      </section>
    );
  }

  const origins = new Map<string, SkillInfo[]>();
  for (const skill of catalog.skills) {
    const origin = skillOriginLabel(skill, t);
    origins.set(origin, [...(origins.get(origin) ?? []), skill]);
  }

  return (
    <section className={styles.page} aria-labelledby="skills-title">
      <header className={styles.pageHeader}>
        <div>
          <h1 id="skills-title">{t("skills.title", "Skills")}</h1>
          <p>
            {t(
              "skills.description",
              "Import, inspect, and enable the same project or user Skills used by Desktop and CLI turns.",
            )}
          </p>
        </div>
        <div className={styles.headerActions}>
          <button
            className={styles.iconButton}
            type="button"
            disabled={!project || catalog.loading}
            onClick={() => void catalog.refresh()}
            aria-label={t("skills.reload", "Reload")}
            title={t("skills.reload", "Reload")}
          >
            <RefreshCw size={15} />
          </button>
          <button
            className={styles.secondaryButton}
            type="button"
            disabled={!project || catalog.loading}
            onClick={() => void importSkill()}
          >
            {t("skills.import", "Import folder")}
          </button>
          <button
            className={styles.primaryButton}
            type="button"
            disabled={!project || !creator || catalog.loading || creating}
            onClick={() => void createSkill()}
          >
            {creating
              ? t("skills.opening", "Opening…")
              : t("skills.create", "Create Skill")}
          </button>
        </div>
      </header>

      {!project ? (
        <EmptyProject />
      ) : (
        <>
          {error}
          {catalog.warnings.length ? (
            <details className={styles.warningBlock}>
              <summary>
                {t("skills.warningsSummary", "{{total}} discovery warning(s)", {
                  total: catalog.warnings.length,
                })}
              </summary>
              {catalog.warnings.map((warning, index) => (
                <p key={`${warning}-${index}`}>{serviceText(warning)}</p>
              ))}
            </details>
          ) : null}
          {[...origins].map(([origin, skills]) => (
            <section className={styles.rows} key={origin} aria-label={origin}>
              <h2>{origin}</h2>
              {skills.map((skill) => (
                <article
                  className={styles.row}
                  key={skill.id}
                  data-status={skill.status}
                >
                  <div>
                    <h3>
                      <button
                        type="button"
                        onClick={() => void catalog.selectSkill(skill.id)}
                      >
                        {skillName(skill, t)}
                      </button>
                    </h3>
                    <p>
                      {skill.shortDescription ??
                        (skill.description || serviceText(skill.error ?? ""))}
                    </p>
                  </div>
                  {skill.status === "shadowed" || skill.status === "invalid" ? (
                    <span className={styles.badge} data-status={skill.status}>
                      {skillStatusLabel(skill.status, t)}
                    </span>
                  ) : skill.configurableScopes.length ? (
                    <Switch
                      checked={skill.enabled}
                      label={t("skills.use", "Use {{name}}", {
                        name: skillName(skill, t),
                      })}
                      disabled={catalog.loading}
                      onChange={() => setEnabled(skill)}
                    />
                  ) : null}
                </article>
              ))}
            </section>
          ))}
          {catalog.skills.length ? (
            <label className={styles.compactSelect}>
              <span>{t("skills.storeChangesIn", "Store changes in")}</span>
              <select
                aria-label={t("skills.scopeLabel", "Skill configuration scope")}
                title={t(
                  "skills.scopeTitle",
                  "Controls the import destination and enablement policy layer",
                )}
                value={scope}
                onChange={(event) => setScope(event.target.value as ConfigScope)}
              >
                <option value="project">{configScopeLabel("project", t)}</option>
                <option value="user">{configScopeLabel("user", t)}</option>
              </select>
            </label>
          ) : catalog.loading ? null : (
            <div className={styles.emptyState}>
              <p>
                {t(
                  "skills.empty",
                  "No Skills yet. Import a folder containing a valid SKILL.md or create a reusable workflow.",
                )}
              </p>
            </div>
          )}
        </>
      )}
    </section>
  );
}

function skillName(skill: SkillInfo, t: TFunction): string {
  return (
    skill.displayName ?? (skill.name || t("skills.invalid", "Invalid Skill"))
  );
}

function EmptyProject() {
  const { t } = useTranslation();
  return (
    <div className={styles.emptyState}>
      <h2>{t("skills.noProject.title", "Open a project to manage its Skills.")}</h2>
      <p>
        {t(
          "skills.noProject.hint",
          "Project and user Skills are resolved through the same Agent runtime.",
        )}
      </p>
    </div>
  );
}
