# Troubleshooting

Find the problem that matches what you are seeing below. When asking for help,
include your DeepCode version, operating system, the command you ran, and the
error message. Remove API keys, access links, private paths and workspace
content from anything you share.

For an initial check, run `deepcode --version` and `deepcode doctor` in
your shell. The next step depends on which part failed.

| Symptom | First check |
|---|---|
| The shell cannot find DeepCode | [Check the installation](#my-terminal-cannot-find-deepcode). |
| The model cannot respond or use tools | [Test the connection](#the-wrong-model-is-selected-or-the-model-fails). |
| The Web sign-in link expired | [Get a new link](#the-browser-will-not-connect). |
| A task stopped making progress | [Check for an approval or a paused Goal](#a-task-is-waiting). |
| A source build opens an old client | [Rebuild the assets](#i-updated-the-source-but-deepcode-still-uses-the-previous-version). |

## My terminal cannot find `deepcode`

If you installed with `uv tool`, run:

```console
uv tool update-shell
```

Close and reopen your terminal, then check the installation:

```console
deepcode --version
```

If the command is still missing, follow the [installation steps](../../README.md#quick-start).

## Backspace or Ctrl+U appears to do nothing in the TUI

From a [development checkout](../../CONTRIBUTING.md#set-up-a-development-checkout)
with Python dependencies installed, run `python -m scripts.probe_tui_input` in
the affected terminal. The probe opens one local prompt without loading or
saving prompt history or contacting a model. Use only sample text.

1. Commit `中文` with your input method, then type `z`. Both `chars` and
   `cursor` should read 3. They count characters, not screen columns.
2. Press Backspace twice. The prompt should show `中` and the counters should
   read `chars=1 cursor=1 backspace=2`. Press Ctrl+U to reach
   `chars=0 cursor=0` and `ctrl-u=1`.
3. Press Enter to finish. Run again with pasted text for comparison.

If an edit counter stays at zero, the prompt did not receive that key as an
edit. If `chars` falls but the text stays visible, report a display issue.
Share only the final counters and which step differed. `paste` counts
bracketed pastes and `controls` counts control characters left in the buffer.

## DeepCode asks me to trust my project

For a project you trust, start the TUI with its folder path:

```console
deepcode --workspace /path/to/your-project --trust
```

Replace the path with your project directory. In Desktop/Web, open the Project
and use its trust control. You only need to record trust once per project;
individual tool actions may still ask for approval.

## The wrong model is selected, or the model fails

Use `/model` in the TUI or the model picker beside the Desktop/Web message box
to choose the connection and model for your conversation.

To check a connection from your terminal, replace `CONNECTION_ID` and `MODEL_ID`
with your configured connection name and model ID:

```console
deepcode provider test CONNECTION_ID --model MODEL_ID
```

If a model can answer messages but fails to use tools, try the tool-calling check:

```console
deepcode provider test CONNECTION_ID --model MODEL_ID --agent
```

Use the reported error to check your API key, endpoint, and model settings.
See [Models and providers](models.md) for setup examples.

## The browser will not connect

If the page shows **Browser access required**, run `deepcode web` and open the
new link. This also works when you paste the link into the same browser tab.

For `APP_SERVER_OFFLINE` or another connection error, first check
whether the background service is running:

```console
deepcode service status
```

If it reports `ready`, open a fresh browser link:

```console
deepcode web
```

Use the link within 60 seconds. Each link works once; the resulting browser
session lasts while a page is open and up to 12 hours after that. Restarting the service also requires a fresh link.
You do not need a DeepCode account.

If the service is stopped, start it and try again:

```console
deepcode service start
```

If startup fails, read the recent logs:

```console
deepcode service logs --lines 100
```

## A task is waiting

Look at the latest message in the original session. If an approval is
pending, review the requested action in that session. From another terminal,
`deepcode approvals list` shows pending requests. Use
`deepcode session search "part of the title"` to find a conversation.

For a Goal, enter `/goal show` in the terminal UI. A restart can pause the
Goal. If a check failed, read the output and address the cause before using
`/goal resume`. See [limits and restarts](goals-and-headless.md#limits-interruptions-and-restarts).

## I lost the connection while DeepCode was working

In the TUI, enter `/reconnect`. In Desktop/Web, use **Reconnect**; if the browser
asks you to sign in, run `deepcode web` again.

Open your conversation and check its latest messages and pending approvals.
The task may have kept running while you were disconnected. Continue from its
current state rather than sending the original task again.

If you see `RESULT_UNKNOWN` after an action, check what changed before retrying:
open the file after an edit, check the setting after saving, or look for the task
in your conversation. For details, see [connection recovery](../WEB_CLIENT.md#reconnection-and-uncertain-results).

## Desktop will not open

The Python installation alone does not build the native app.
Follow the [Desktop source setup](../../desktop/README.md#run-from-source).
If you built an app in a custom location, specify its path.

```console
deepcode desktop --app /path/to/app
```

For a source checkout in another directory:

```console
deepcode desktop --source /path/to/DeepCode
```

If the source app fails to build, check Node.js, Rust, and your platform's
prerequisites in the Desktop guide. Keep its launch terminal open while using it.

## I updated the source, but DeepCode still uses the previous version

For a version upgrade that changes stored data, follow
[Upgrading DeepCode](../UPGRADE_AND_RESTORE.md) to back up your installation first.
To update your source installation, rebuild and reinstall from the repository root:

```console
npm --prefix desktop ci
npm --prefix desktop run build:web
uv tool install --python 3.12 --force .
```

After current work finishes, restart the service:

```console
deepcode service restart --drain --timeout 60
```

Open a fresh `deepcode web` link if you use the browser. For source Desktop,
reopen with `deepcode desktop --setup` to refresh its bundled resources too.

If the restart times out, finish or stop the reported tasks and close any active
terminals, then try again.

## DeepCode will not discard changes or create a worktree

If `.git` in your project is a file that points to a folder elsewhere, as after
`git clone --separate-git-dir`, nothing in that folder says that it belongs to your
project. DeepCode then shows your changes but writes nothing there. Record it once,
in the project folder:

```console
git config core.worktree "$(git rev-parse --show-toplevel)"
```

## I need to recover saved conversations or settings

Follow the [backup and restore guide](../UPGRADE_AND_RESTORE.md). Back up your
project files too; restoring DeepCode's data does not undo changes to your code.

Keep `~/.deepcode/state/deepcode.sqlite3` when troubleshooting. It stores tasks,
approvals, and Automations as well as conversation-related state. Deleting it
can lose information that cannot be recovered from conversation files alone.
