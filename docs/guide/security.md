# Security and data

DeepCode runs on your computer and works in folders you choose. This page
describes where its data lives, what runs in the background, how tool access is
controlled, and what is sent to model providers. To report a vulnerability, see
[SECURITY.md](../../SECURITY.md).

## Before your first task

1. Read the [project trust rules](#project-trust) and inspect the repository's
   [hooks](#hooks) before granting trust.
2. Choose [Read only or Ask](#access-presets) for the work you intend to do.
   Check the scope on each approval card.
3. Check [what your model receives](#what-is-sent-to-model-providers).
   Local storage and the destination of model requests are separate choices.

## Where your data lives

Everything DeepCode stores is under `~/.deepcode` (or `$DEEPCODE_HOME`),
except notes the agent keeps inside a project:

| Path | Contents |
|---|---|
| `deepcode_config.json` | Your settings. See [Configuration](configuration.md). |
| `credentials.json` | Model connection keys. Written atomically with owner-only permissions (`0600`; an owner-only ACL on Windows). Clients never receive a saved key back. |
| `auth/mcp.json` | Sign-in tokens for MCP servers that use OAuth. |
| `auth/mcp-keys.json` | API keys you typed for MCP servers. Owner-only (`0600`). Clients never receive a saved key back. |
| `sessions/<id>/session.jsonl` | The record of each Session: messages, tool calls and tool results. |
| `state/deepcode.sqlite3` | Projects, trust decisions, Turns, approvals, Goals and automations. |
| `state/deepcode.sqlite3.service/` | The background service's address, private access token and `service.log`. |
| `file-history/` | Copies of the files in your project folders from before and after each Turn, so that you can [go back to before a message](sessions.md#go-back-to-before-a-message). Readable by you only, kept for 30 days. Files that Git ignores when a Turn begins are left out. |
| `logs/llm.jsonl` | One line per model call: provider, model, timing, token counts, and the first 2,000 characters of the request and response. |
| `plugins/`, `agent-presets/`, `hooks.json` | Your plugins, presets and hooks, if any. |
| `<project>/.deepcode/memory/` | Notes the agent keeps for that project (`MEMORY.md` and topic files). |

DeepCode has no account system, no product analytics and no crash reporter. It
sends nothing to its developers. Deleting a Session removes its records but
never your project files. To back up or move this data, see
[Upgrading DeepCode](../UPGRADE_AND_RESTORE.md).

## The background service

All clients (TUI, Desktop, Web and `deepcode exec`) talk to one local service.
It starts when a client needs it and keeps running after the client closes, so
accepted work continues. Stop it with `deepcode service stop`.

- It listens on `127.0.0.1` only, port `3081` by default (another free port if
  3081 is taken). `deepcode service status` shows the address.
- Native clients authenticate with a private token stored in the service
  folder. They first check, with a challenge, that the server knows the token
  before sending it.
- The Web client gets a one-time link from `deepcode web`. The link expires
  after 60 seconds; the browser session it creates lasts while a page is open and
  up to 12 hours after that, and ends when the service restarts. The session is not stored in a cookie, and pages are
  served with a strict Content Security Policy.
- Requests with an unexpected `Host` header are refused, and management routes
  reject browser requests.
- It is not a remote or multi-user server. Every client acts as the local user.

The service runs only while you are logged in. `deepcode service install
--at-login` starts it at login (launchd on macOS, a systemd user unit on Linux,
Task Scheduler on Windows); `deepcode service uninstall` removes that. Details
are in [Local background service](../SERVICE_RUNTIME.md).

## Project trust

The agent does not run in a folder until you trust it: confirm the prompt in
Desktop or Web, or start the TUI or `deepcode exec` with `--trust`. Trust is
remembered per project. It lets the agent work there; it does not grant Full
access.

A project's own `deepcode_config.json` cannot point model requests at another
host, bring a provider key of its own, change the dictation endpoint, select
Full access, or turn the sandbox off. It can make your access and permission rules stricter, never looser:

- Its `ask` and `deny` rules apply on top of your own. Its `allow` rules only
  make exceptions to its own rules; none of its rules replaces or loosens one
  of yours.
- Its default access is used only when it is at least as strict as yours. A
  project cannot turn Read only into Ask, or remove the approvals Ask gives
  you.

Settings shows when a project file asked for Full access, the sandbox off or
a looser default access, and DeepCode left it out.

Trusting a project also allows the [hooks](#hooks) and
[MCP servers](#mcp-servers-and-plugins) it declares at that moment. Ones added or
changed later, by a `git pull` for example, stay off until you allow them.

## Access presets

Each Turn runs with one of three presets, chosen per Session in the composer,
with `/permissions` in the TUI, or with `--access` on the command line.
`deepcode init` makes **Ask** the default.

| Preset | What the agent may do |
|---|---|
| **Ask** | Read freely. Asks before edits, shell commands and other actions with side effects. Shell commands run in the OS sandbox, and credential files stay out of reach. |
| **Read only** | Read and search only. Edits, shell commands and other tools with side effects are denied. |
| **Full access** | Normal approvals and sandboxing are off. Explicit deny rules still apply. Use it only for work you would run yourself. |

- An approval resumes the exact tool call that was waiting. A Session's access
  is frozen into each Turn when it is accepted; changing it affects later Turns.
- Your own rules in `security.permissions` can `allow`, `ask` or `deny` a tool
  or a command pattern. A `deny` rule applies under every preset. A rule on
  `bash` does not cover `code` or an external agent started with
  `spawn_agent`: both run commands of their own, so deny those tools as well
  where commands must not run.
- DeepCode's file tools (`write`, `edit`, `apply_patch`, `notebook_edit`)
  cannot change your own settings file (`~/.deepcode/deepcode_config.json`)
  under any preset; other tools, such as an MCP server's, are refused when
  they name it in a path argument. That keeps a rule from being rewritten by
  the tool it restricts. It does not make Full access a boundary: there shell
  commands, code mode and agents run through another tool work outside the
  sandbox and can change any file you can, that one and your hooks included.
  Under Full access your rules guard against mistakes. Use Ask or Read only
  when a rule must hold.
- Under Ask and Read only, file tools cannot read or write credential
  locations such as `~/.ssh` private keys, `~/.aws`, `~/.config/gcloud`,
  `.env` files, `*.pem` and `*.key` files, `deepcode_config.json` and
  DeepCode's own `credentials.json`. Sandboxed shell commands are kept out of
  the fixed locations in your home folder, such as `~/.ssh`, `~/.aws` and
  `~/.netrc`.
- A screen for destructive commands (for example `rm -rf /`) is always on.
  `DEEPCODE_COMMAND_SCREEN=strict` adds screens for piping downloads into a
  shell, for unusual package installs, and for Python calls whose working or
  script directory would shadow the standard library. `DEEPCODE_RISK_EVALUATOR=1`
  turns calls that would run without asking, but look risky, into approval
  requests.
- Stopping a Turn ends the processes it started. After a crash, interrupted
  Turns are settled without re-running their side effects.

### The command sandbox

Under Ask, shell commands run in an OS sandbox that limits writes to the
project (and temporary files):

| Platform | Mechanism |
|---|---|
| macOS | `sandbox-exec`, deny by default |
| Linux | bubblewrap (`bwrap`); install it from your distribution's packages |
| Windows | A Job Object: process-tree cleanup, but no write restriction; writes rely on approvals |

Network access stays available inside the sandbox, because builds and package
installs need it. Shell commands do not see the model keys DeepCode uses
(`DEEPCODE_BASH_FULL_ENV=1` restores them; `DEEPCODE_BASH_SCRUB_ENV=1` removes
all credential-like variables).

### A command policy file

`DEEPCODE_EXEC_POLICY` names a file of command rules that apply to every
Session started with it, whatever each user's own rules allow. Give the
file's full path. A rule matches the start of a command and either refuses it
or asks first:

```toml
[[rule]]
pattern = ["terraform", "apply"]
decision = "prompt"
justification = "changes live infrastructure"
match = [["terraform", "apply", "-auto-approve"]]
not_match = [["terraform", "plan"]]

[[rule]]
pattern = ["kubectl", "delete"]
decision = "forbid"
justification = "deletions go through the release pipeline"
match = [["kubectl", "delete", "pod", "web-1"]]
```

- `forbid` refuses the command. `prompt` asks you before it runs; the prompt
  names the rule and its justification, unless one of your own rules or
  another check asks about the same line, whose reason is shown instead.
  Where nobody can be asked (Full access, an unattended run), a `prompt` rule
  refuses the command.
- Answering **Always allow this Session** to such a prompt covers that exact
  command line only, and an earlier answer for the same program does not
  cover a command the policy asks about.
- Each command of a line is checked, so `cd infra && terraform apply` and
  `/usr/local/bin/terraform apply` are both seen as `terraform apply`.
- A rule matches the words a command starts with. `["kubectl", "delete"]`
  does not match `kubectl -n prod delete …`; write the rule for the forms you
  mean, or for `["kubectl"]` alone. A word is read without what the shell
  would put into it, so `delete$X` counts as `delete`, and a word that is
  only a variable (`$SUDO kubectl delete …`) counts as nothing. Each element of `pattern` is one plain
  word (no spaces, quotes, backslashes, or shell expansions such as `$VAR`
  and `*`), or a list of alternatives (`["git", ["push", "pull"]]`). When
  several rules match, the strictest decides. A rule can add a refusal or an
  approval, never remove one.
- A rule has `pattern`, `decision` (`allow`, `prompt` or `forbid`; `allow`
  when left out), `justification`, and the examples `match` and `not_match`,
  at least one of which is required: the rule is tested against them when
  the file loads.
- If the file is named but cannot be loaded (it is missing or unreadable, is
  not valid TOML, has a key that is not one of these, or a rule fails its own
  examples), the policy is not treated as absent: every command asks first,
  with the problem as the reason, and is refused where nobody can be asked.
  The problem is also logged. An empty file is a policy with no rules.

Like your own rules, this is a guard on the commands the agent writes, not a
boundary. A command can reach a program in ways a rule on its first words
does not see (a script, `sudo`, `xargs`, a line the shell reads differently
from DeepCode), and the sandbox is what confines a command. Keep the file
outside the project, where the agent cannot write to it; under Full access
the agent can change any file you can.

## Hooks

Hooks are shell commands that run on agent events. Your own hooks in
`~/.deepcode/hooks.json` always run. Hooks a repository declares, in
`.deepcode/hooks.json` or `.claude/settings.json`, run only after you approve
them:

- Trusting a project approves the hooks it declares at that moment.
- If the declarations change later, they stop running until you run
  `deepcode hooks approve` in the project.
- `deepcode hooks status` lists the hooks and whether they are approved.

File tools ask before writing those hook files, except under Full access.

## MCP servers and plugins

MCP servers run with your user's rights, outside the command sandbox. An enabled
server starts when a Session's agent runs, or when its connection is tested. In
Desktop and the browser, adding a server or installing a Plugin tests it at once;
`deepcode mcp add` copies a disabled entry and starts nothing.

A project can declare servers in its `deepcode_config.json`. Trusting the project
allows the ones in its own folder as they are then. One that is added or changed
later, or that comes from a parent folder's file, stays off until you turn it on
in Extensions or with `deepcode mcp enable ID --workspace PATH`.
`deepcode mcp list --workspace PATH` shows the ID, what it would run, in which
folder, and the names of the variables it sets and of yours it is given. The ID
stands for the entry as you saw it: after another change it no longer works. What
counts is the entry in that file, not the contents of a script it starts.
Projects you trusted before DeepCode recorded this keep the servers they declare
at their next Turn. Paper2Code takes its own servers (`tools.mcpServers`) only
from your settings, never from a project's.

Before a Plugin is installed, DeepCode shows the commands its MCP servers would
run, the addresses they would connect to and the commit it came from. DeepCode
does not review Plugins: install only what you trust. Their Skills and commands
are instructions the model reads; nothing in them runs by itself, and a command
allows no tool. Hooks and agents inside a Plugin are not used.

`deepcode mcp list` flags `npx` and `uvx` servers whose package version is not
fixed. Plugin manifests that contain secret-like literal values produce a
warning. See the [MCP guide](../integrations/MCP.md) and
[Plugins](../LOCAL_PLUGINS.md).

## What is sent to model providers

Each model request goes to the endpoint of the connection you selected, and
contains:

- DeepCode's system prompt and the Session's access mode;
- project instructions (`AGENTS.md`, `CLAUDE.md` and similar files) and the
  project memory index;
- the list of available Skills and the tool definitions, including MCP tools;
- the conversation so far, including tool results: file contents the agent
  read, command output, fetched web pages and attachments.

Your API key is sent only to the endpoint of the connection it belongs to.
`providers.egress` can restrict which hosts receive requests
([Model egress](configuration.md#model-egress)). The provider's own data
policy applies to what it receives. With a local model (Ollama, vLLM), requests
stay on your machine.

Other features can make their own network requests, including model discovery,
`web_fetch`, MCP servers and commands. Opening the Plugins page fetches the two
plugin catalogs from GitHub the first time; after that, GitHub is contacted only
when you update the list, look inside a Plugin or check for a new version.
`web_search` sends the search words to DeepSeek when a DeepSeek key is set up.
Without one, or when DeepSeek fails or finds nothing, the same words go to
[Exa](https://exa.ai), then DuckDuckGo, then Bing, until one answers. A `deny`
rule for `web_search` under `security.permissions` turns searching off.

Where a proxy app answers every host name with a made-up address (`198.18.…`),
or a name cannot be looked up here while a proxy is set, DeepCode asks
Cloudflare (`1.1.1.1`) and AliDNS (`223.5.5.5`) for the real address, so they see
the names of the hosts it opens, not the full addresses.

`web_fetch`, `web_search`, paper downloads and page checks use the proxy set in `HTTP_PROXY` and
`HTTPS_PROXY`, or else in the system settings of macOS or Windows; `NO_PROXY` is
respected, and SOCKS proxies are not supported. The system settings count only
while no `*_PROXY` variable is set, `NO_PROXY` included. Addresses inside your own
network are refused. Behind a proxy DeepCode checks where a name leads before it
asks, but the proxy looks the name up again by itself and could get another
answer. A name that only your network knows, or one that neither lookup server
answers for, goes to the proxy unchecked. So behind a proxy the block of your own
network also depends on the proxy.

If you enable [voice dictation](dictation.md)
with a remote endpoint, that endpoint receives your recording even if you
choose a local chat model.
