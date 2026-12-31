# Configuration

Most settings can be changed in **Settings** in Desktop and Web, with `/model`,
`/permissions` and other commands in the TUI, or with `deepcode provider` on
the command line. Use this reference when you need to edit JSON, define a
preset or set an environment variable.

Before editing your user file, keep a backup. Merge the fields shown below
into the existing JSON object. Replacing the entire file with one example
can remove your other settings. After editing, run `deepcode doctor` and
check the settings in a new session.

## Where settings live

DeepCode reads two JSON files and merges them:

| Layer | File | Notes |
|---|---|---|
| User | `~/.deepcode/deepcode_config.json` | Created by `deepcode init`. Set `DEEPCODE_HOME` to move the whole directory. |
| Project | `deepcode_config.json` in the project, or the nearest parent folder that has one | Overrides allowed settings only. |

A project file cannot change what belongs to you: it cannot set provider
endpoints, headers or named connections, the `dictation` endpoint, Full
access, or turn the command sandbox off. Those keys are ignored when they
appear in a project file.

For `security`, a project file can make your settings stricter, never looser.
Its `accessPreset` is used only when it is at least as strict as your own
(Read only, then Ask, then Full access). Its `permissions` are added to yours
instead of overriding them: its `ask` and `deny` rules apply, its `allow`
rules only exempt a call from the project's own rules, and for each call the
stricter of your rules and the project's decides.

`deepcode init` writes a user file that sets the default access to **Ask**:

```json
{
  "security": {
    "accessPreset": "ask"
  }
}
```

Model connections and their keys are managed with `deepcode provider` or in
**Settings → Models → AI providers**. See [Models and providers](models.md). Keys are
kept in `~/.deepcode/credentials.json`, not in `deepcode_config.json`.

## Settings reference

| Key | Values (default) | What it does |
|---|---|---|
| `security.accessPreset` | `ask`, `read_only`, `full_access` | Tool access for new Turns. See [Security and data](security.md#access-presets). |
| `security.permissions` | object (`{}`) | Per-tool rules, see below. |
| `agents.defaults.connection` / `agents.defaults.model` | connection id / model id | Default connection and model for new Sessions. |
| `agents.defaults.reasoningEffort` | a level the model supports | Default reasoning effort. |
| `agents.defaults.defaultPreset` | preset id | Agent preset for new Sessions. |
| `agents.defaults.microcompact` | `true` / `false` (`false`) | When a long Session nears its context limit, replace stale tool results with a short placeholder (keeping paths to saved output) before asking the model for a summary. |
| `goal.completionVerifier` | `"off"` / `"rule"` / `"reviewer"` (`"off"`) | With `"rule"`, a claim that a Goal is complete is turned back while the latest check failed or no work was done. `"reviewer"` adds an independent review: a second agent reads the changes and re-runs the checks before the Goal is recorded complete. A Goal's confirmed checks run in every mode. Also in Desktop under **Settings → General → Before a Goal is recorded complete**. See [Goals](goals-and-headless.md#check-completion-claims). |
| `goal.maxRejections` | integer ≥ 1 (`3`) | After this many rejected completion claims in a row with no file changes in between, the Goal is marked blocked (and after 10 rejected claims in all). |
| `providers.egress` | object | Limits which hosts receive model requests; see below. |
| `mcpServers` | object | MCP servers for the agent. See the [MCP guide](../integrations/MCP.md). |
| `skills.disabled` | list of Skill ids | Skills that are not offered to the agent. |
| `dictation` | object (absent = off) | Voice input. See [Voice dictation](dictation.md). |

### Permission rules

`security.permissions` maps a tool name to rules of the form
`pattern: action`, where the action is `allow`, `ask`, or `deny`. Tool names
and patterns use shell-style wildcards; the pattern is matched against the
command line or the target path. A plain string applies to every call of that
tool.

```json
{
  "security": {
    "permissions": {
      "bash": { "git push*": "deny", "npm test*": "allow" },
      "web_fetch": "ask"
    }
  }
}
```

A `deny` rule applies under every access preset, including Full access.
Path patterns cover paths passed to file tools, including files named in an
`apply_patch` payload. They do not inspect paths used inside shell commands;
use a command rule for `bash` (or another shell tool) to control those calls.

Rules are read when a Turn starts. DeepCode's file tools cannot write your
user settings file under any preset. Under Full access a shell command or code
mode can still change it, as they can any file of yours; see
[Access presets](security.md#access-presets).

### Model egress

`providers.egress` restricts the hosts that receive prompts and tool results:

```json
{
  "providers": {
    "egress": {
      "allowedDomains": ["api.deepseek.com"],
      "blockedDomains": [],
      "mode": "enforce"
    }
  }
}
```

An empty `allowedDomains` list allows every host that is not blocked. A blocked
domain always wins. `mode` is `enforce` (default) or `warn`, which only logs.
The environment variables `DEEPCODE_EGRESS_ALLOW_DOMAINS`,
`DEEPCODE_EGRESS_BLOCK_DOMAINS` (comma-separated) and `DEEPCODE_EGRESS_MODE`
add to these settings. This setting is ignored in a project file.

## Agent presets

An agent preset is a Markdown file with YAML front matter. The body is added
to the system prompt; the file name is the preset id. DeepCode looks for
presets in these folders, nearest first:

1. `<project>/.agents/presets/` and `<project>/.claude/agents/`
2. `~/.deepcode/agent-presets/`, `~/.agents/presets/` and `~/.claude/agents/`
3. The presets that ship with DeepCode (`minimal`, `code-reader`)

```markdown
---
name: Reviewer
description: Reads and comments; no editing tools and no shell.
disallowed-tools: write, edit, multi_edit, notebook_edit, bash
allow-spawn: false
---
Review the change for correctness and explain each finding.
```

| Key | Meaning |
|---|---|
| `name`, `description` | Shown in the preset picker. |
| `tools` | Allow list of tools. Absent or `*` means all tools. A list without `bash` also leaves out `code`, `bash_output` and `bash_kill`. |
| `disallowed-tools` | Tools to remove. Also accepted as `disallowedTools`. Removing `write`, `edit` or `multi_edit` also removes `apply_patch`. Removing `bash` also removes `code`, `bash_output` and `bash_kill`: a `code` program can run commands and open files itself, and the other two only work on commands `bash` started. `*` and rules such as `Bash(rm:*)` are rejected. |
| `prompt-mode` | `append` (default) or `replace` the base system prompt. |
| `allow-spawn` | Whether the Session may start sub-agents. |
| `model` | Suggested model. |
| `order` | Position in the picker. |

Pick a preset with `/preset` in the TUI or the preset picker in Desktop and
Web. A preset is fixed when the Session is created; editing the file later
does not change existing Sessions. Presets do not change the access preset or
the model route.

A preset is a tool list, not a sandbox. A Session without `bash` cannot start
an external agent with `spawn_agent` either. Under Full access, though, an
agent that still has a file-writing tool can change files DeepCode acts on
later, such as a project's MCP servers or your hooks file. Where a limit must
hold, use Ask or Read only, or remove the file-writing tools as well.

## Environment variables

| Variable | Default | Effect |
|---|---|---|
| `DEEPCODE_HOME` | `~/.deepcode` | Where configuration, credentials, Sessions, state and logs live. |
| `DEEPCODE_SESSIONS_DIR` | `$DEEPCODE_HOME/sessions` | Where Session files are stored. |
| `DEEPCODE_RISK_EVALUATOR` | off | `1` screens a tool call that would run without asking; a risky call asks for approval instead. Not used under Full access. |
| `DEEPCODE_COMMAND_SCREEN` | not set | `strict` adds screens for piping downloads into a shell, for package installs from unusual indexes or with look-alike names, and for Python calls that would import a shadow module from the working directory or the script's directory. The destructive-command screen is always on. |
| `DEEPCODE_EXEC_POLICY` | not set | Path of a command policy file: rules that refuse a command or ask before it runs. See [A command policy file](security.md#a-command-policy-file). |
| `DEEPCODE_ALLOW_REMOTE_SCRIPT` | off | `1` lets one deliberate run pass the download-into-shell screen. |
| `DEEPCODE_ALLOW_CWD_SHADOW` | off | `1` lets a deliberate Python run pass the working-directory shadow screen (only used with `DEEPCODE_COMMAND_SCREEN=strict`). |
| `DEEPCODE_BASH_SCRUB_ENV` | off | `1` removes credential-like variables (names containing KEY, TOKEN, SECRET, PASSWORD, CREDENTIAL or AUTH) from the environment of shell commands, hooks and code mode. |
| `DEEPCODE_BASH_FULL_ENV` | off | `1` gives shell commands the full environment, including the model keys DeepCode itself uses, which are otherwise removed. |
| `DEEPCODE_KEYRING` | off | `1` also reads connection keys from the OS keychain (service name `deepcode`) when `credentials.json` has none. Needs the `keyring` Python package; DeepCode still writes keys only to `credentials.json`. |
| `DEEPCODE_EGRESS_ALLOW_DOMAINS`, `DEEPCODE_EGRESS_BLOCK_DOMAINS`, `DEEPCODE_EGRESS_MODE` | not set | See [Model egress](#model-egress). |
| `DEEPCODE_INSTRUCTION_EXCLUDES` | not set | Comma-separated globs of instruction files not to load, for example `code/CLAUDE.md,**/vendor/**`. |
| `DEEPCODE_COMPACTION_MEMORY` | on | `0` stops writing compaction summaries into the project memory note `compactions.md`. |
| `DEEPCODE_PROMPT_CUE` | off | `1` adds a short section on stepwise work to the system prompt of every Session: name each step before taking it, check a claim with a tool before making it, keep the final answer short, and say which memory note or tool result an answer relies on. Sub-agents, the Goal reviewer and the workflow pipeline do not get it. The background service reads the variable when it starts: set it in the shell that runs the first `deepcode` command, or run `deepcode service restart` from a shell that has it. A service installed to start at login (`deepcode service install`) does not get variables from your shell, so the section cannot be switched on for it. |
| `DEEPCODE_LOG_LEVEL` | `INFO` (TUI), `WARNING` (`deepcode mcp serve`) | Log level for those two commands. |

Provider keys can also come from the provider's own variable, such as
`OPENROUTER_API_KEY` or `DEEPSEEK_API_KEY`; `deepcode provider list` shows which
connections are ready. A background service started at login does not read
your shell profile, so set keys with `deepcode provider set` rather than only
in the shell.

### Optional web search provider

Set `CONTEXT_DEV_API_KEY` in the DeepCode process environment to add Context.dev
search with query-relevant Highlights. The existing DeepSeek search API stays
first; Context runs before the public HTML engines. `DEEPCODE_WEB_SEARCH_URL`
still overrides the whole ladder. Without a Context key, behavior is unchanged.
Requests use the configured Context.dev account credits. No extra package is
required; missing passages use the result description.
