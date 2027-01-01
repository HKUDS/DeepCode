/** The Sessions put away with Archive, each one step from coming back. */

import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { sessionTitle } from "../../../app/sessionTitle";
import type { Thread } from "../../../generated/app-server";
import type { SettingsSectionProps } from "../settingsSections";
import styles from "../../management/ManagementWorkspace.module.css";

export function ArchivedSection({ runtime, onRestoreThread }: SettingsSectionProps) {
  const { t } = useTranslation();
  const [threads, setThreads] = useState<Thread[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const report = (cause: unknown) =>
    setError(cause instanceof Error ? cause.message : String(cause));

  useEffect(() => {
    let stale = false;
    runtime.request("thread/list", { includeArchived: true, limit: 500 }).then(
      (result) => {
        if (stale) return;
        setThreads(
          result.threads
            .filter((thread) => thread.status === "archived")
            .sort((a, b) => (b.archivedAt ?? "").localeCompare(a.archivedAt ?? "")),
        );
      },
      (cause) => {
        if (!stale) report(cause);
      },
    );
    return () => {
      stale = true;
    };
  }, [runtime]);

  const restore = async (threadId: string) => {
    setError(null);
    try {
      await onRestoreThread(threadId);
      setThreads((current) => current?.filter((thread) => thread.id !== threadId) ?? null);
    } catch (cause) {
      report(cause);
    }
  };

  return (
    <section className={styles.settingGroup}>
      <h2>{t("settings.archived.title", "Archived Sessions")}</h2>
      {error ? <p className={styles.errorBanner}>{error}</p> : null}
      {threads?.length === 0 ? (
        <p className={styles.note}>
          {t("settings.archived.none", "Nothing archived. A Session you archive waits here.")}
        </p>
      ) : null}
      <div className={styles.rows}>
        {threads?.map((thread) => {
          const title = sessionTitle(thread.title, t);
          return (
            <article className={styles.row} key={thread.id}>
              <div>
                <h3>{title}</h3>
                <p>{thread.workspacePath}</p>
              </div>
              <button
                type="button"
                className={styles.secondaryButton}
                onClick={() => void restore(thread.id)}
                aria-label={t("settings.archived.restoreNamed", "Restore {{title}}", { title })}
              >
                {t("settings.archived.restore", "Restore")}
              </button>
            </article>
          );
        })}
      </div>
    </section>
  );
}
