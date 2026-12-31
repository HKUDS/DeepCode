# Using DeepCode

DeepCode edits files, runs tools and checks changes in a project you trust.
Your work lives in a local service, so you can start in a terminal and review
the same changes in a browser.

**[Your first coding task](getting-started.md)** · [中文使用指南](zh.md) · [Troubleshooting](troubleshooting.md)

## Start here

1. [Install and connect a model](getting-started.md). Use the terminal or
   the browser to write a small Python function and check it with tests.
2. [Review what changed](sessions.md). Keep the conversation, approvals
   and test results together. You can switch clients without copying files.
3. [Try a longer task](goals-and-headless.md). Choose the commands DeepCode
   should run before it accepts a completion claim.

A **session** is a saved conversation in a project. A **turn** starts with an
instruction and includes the agent's tool calls and reply. A **Goal** gives
the session an objective that can take several turns to finish.

## Choose a client

| Where you work | Start with | What to expect |
|---|---|---|
| [Terminal](the-tui.md) | `deepcode` | Work in the current directory. Use `/help` for commands. |
| [Browser](../WEB_CLIENT.md) | `deepcode web` | Open files, diffs and approvals on this computer. Included in the Python release. |
| [Desktop](../../desktop/README.md#run-from-source) | `deepcode desktop` | The native workbench needs a source build first. |
| [Scripts and CI](../HEADLESS_AND_AUTOMATION.md) | `deepcode exec "<task>"` | Run a single turn. Add `--json` to stream NDJSON events. |

Use `deepcode web --no-open` to print a single-use link that expires after
60 seconds. Keep the link private. Closing the client leaves accepted work
running while the service is up and the computer is awake. Use `/stop` to
interrupt the current turn or `/goal pause` to pause a Goal.

## Set up your workspace

- [Models and providers](models.md) covers API keys, local models, reasoning
  settings and connection tests.
- [Configuration](configuration.md) explains user settings, project overrides
  and agent presets.
- [Security and data](security.md) covers project trust, approvals, the
  sandbox and what your model provider receives.
- [Voice dictation](dictation.md) adds speech input to Web and Desktop.
- [Companion and windows](make-it-yours.md) covers pets, side-by-side Sessions
  and the look of the page.

## Work across sessions

- [Sessions](sessions.md) covers search, switching clients, queued instructions
  and compacting a long conversation.
- [Project instructions, Skills and memory](skills-and-memory.md) explains
  where to put team rules, reusable procedures and project notes.
- [Goals and automation](goals-and-headless.md) covers `/goal`, `deepcode loop`,
  recurring tasks and workflow previews.
- [Paper2Code](../paper2code.md) walks through reproducing a paper in Web or Desktop.

## Connect tools and manage the service

| Task | Reference |
|---|---|
| Add external tools and review server changes | [MCP](../integrations/MCP.md) · [Plugins](../LOCAL_PLUGINS.md) |
| Review requests from a phone | [Feishu approvals](../integrations/FEISHU_APPROVALS.md) (community package) |
| Check status, read logs or stop gracefully | [Background service](../SERVICE_RUNTIME.md) |
| Upgrade or recover saved work | [Backups and restore](../UPGRADE_AND_RESTORE.md) |
| Fix a startup or connection error | [Troubleshooting](troubleshooting.md) |

For integration details and the architecture of the shared service, browse
the [developer documentation](../).
