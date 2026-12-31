import { Play } from "lucide-react";
import { useTranslation } from "react-i18next";

import type { Turn } from "../../generated/app-server";
import type { CodeWorkbenchController } from "../workbench/useCodeWorkbench";
import { InspectorEmpty } from "./InspectorEmpty";
import styles from "./Inspector.module.css";

interface TestsPanelProps {
  trusted: boolean;
  hasActiveTurn: boolean;
  latestTurn: Turn | null;
  workbench: CodeWorkbenchController;
}

export function TestsPanel({
  trusted,
  hasActiveTurn,
  latestTurn,
  workbench,
}: TestsPanelProps) {
  const { t } = useTranslation();
  return (
    <div className={styles.content}>
      {workbench.tests.length ? (
        <div className={styles.testList}>
          {workbench.tests.map((command) => (
            <button
              key={command.id}
              type="button"
              disabled={
                !trusted ||
                hasActiveTurn ||
                !latestTurn ||
                workbench.loading ||
                workbench.runningTest !== null
              }
              onClick={() =>
                latestTurn && void workbench.runTest(latestTurn.id, command.id)
              }
            >
              <Play size={14} aria-hidden="true" />
              <strong>{command.label}</strong>
              <code>{command.argv.join(" ")}</code>
              {workbench.runningTest === command.id ? (
                <small role="status">
                  {t("inspector.tests.running", "Running…")}
                </small>
              ) : null}
            </button>
          ))}
        </div>
      ) : (
        <InspectorEmpty
          label={t(
            "inspector.tests.none",
            "No supported test command was detected.",
          )}
        />
      )}
      {workbench.testError ? (
        <p className={styles.panelError}>{workbench.testError}</p>
      ) : null}
      {!latestTurn ? (
        <p className={styles.note}>
          {t(
            "inspector.tests.needTurn",
            "Complete a Turn before attaching a durable TestResult.",
          )}
        </p>
      ) : hasActiveTurn ? (
        <p className={styles.note}>
          {t(
            "inspector.tests.locked",
            "Verification is locked while a Turn is active.",
          )}
        </p>
      ) : null}
      {workbench.lastTestRun ? (
        <section
          className={styles.testResult}
          data-passed={
            workbench.lastTestRun.exitCode === 0 &&
            !workbench.lastTestRun.timedOut
          }
          aria-live="polite"
        >
          <header>
            <strong>{workbench.lastTestRun.command.label}</strong>
            <span>
              {workbench.lastTestRun.timedOut
                ? t("inspector.tests.timedOut", "Timed out")
                : t("inspector.tests.exit", "Exit {{code}}", {
                    code:
                      workbench.lastTestRun.exitCode ??
                      t("inspector.tests.unknownCode", "unknown"),
                  })}
              {" · "}
              {(workbench.lastTestRun.durationMs / 1000).toFixed(1)}s
            </span>
          </header>
          {workbench.lastTestRun.stdout ? (
            <pre>{workbench.lastTestRun.stdout}</pre>
          ) : null}
          {workbench.lastTestRun.stderr ? (
            <pre>{workbench.lastTestRun.stderr}</pre>
          ) : null}
          {workbench.lastTestRun.outputTruncated ? (
            <small>
              {t(
                "inspector.tests.truncated",
                "Output was truncated to the bounded tail.",
              )}
            </small>
          ) : null}
        </section>
      ) : null}
    </div>
  );
}
