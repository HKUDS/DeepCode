import { useCallback } from "react";

import type { ComposerCommand } from "../features/execution/commands";
import type { DesktopUiController } from "./useDesktopUi";
import type { WorkspaceController } from "./useWorkspaceController";

export function useComposerCommands(
  controller: WorkspaceController,
  ui: DesktopUiController,
  newSession: () => Promise<void>,
  forkSession: () => Promise<void>,
  /** False when nothing was said yet. */
  rewindLast: () => boolean,
) {
  return useCallback(
    async (command: ComposerCommand) => {
      switch (command.type) {
        case "new":
          if (!(await ui.confirmDiscardInspectorDraft())) return false;
          await newSession();
          return true;
        case "paper":
          if (!(await ui.confirmDiscardInspectorDraft())) return false;
          await controller.createThread("paper");
          return true;
        case "review":
          ui.openInspector("changes");
          return true;
        case "fork":
          if (!(await ui.confirmDiscardInspectorDraft())) return false;
          await forkSession();
          return true;
        case "rewind":
          return rewindLast();
        case "clear":
        case "compact":
          return controller.changeContext(command.type);
        case "rename":
          if (controller.selectedThread) {
            await controller.renameThread(
              controller.selectedThread.id,
              command.title,
            );
          }
          return true;
        case "model":
          // The default model belongs to the default connection.
          if (command.model === null)
            await controller.setThreadExecution(null, null, null, null);
          else await controller.setThreadModel(command.model);
          return true;
        case "permission":
          return controller.setAccessPreset(command.accessPreset);
      }
    },
    [controller, forkSession, newSession, rewindLast, ui],
  );
}
