# Plugins

A Plugin brings Skills, commands and MCP servers. DeepCode installs Plugins from GitHub,
including those made for Claude Code and Codex, and uses folders of your own.

## Find and install

Open **Extensions → Plugins** in Desktop or the browser. Search the catalogs of
Claude Code (`anthropics/claude-plugins-official`) and Codex (`openai/plugins`),
or paste a GitHub address. DeepCode downloads the Plugin and shows, before
anything is installed:

- its Skills and commands;
- its MCP servers, with the exact command each would run or the address it would
  connect to, and the keys it needs;
- the parts DeepCode does not use;
- the repository and commit it came from.

**Install** copies it to `$DEEPCODE_HOME/plugins/installed/` and tries its MCP
servers once. A server that needs a key or a sign-in asks for it in its row.

The command line does the same:

```console
deepcode plugin search linear
deepcode plugin install codex:linear
deepcode plugin install obra/superpowers
deepcode plugin install https://github.com/owner/repo/tree/main/plugins/one
deepcode plugin update linear
deepcode plugin remove linear
```

`install` and `update` show the same summary and ask first; `--yes` skips the
question. An address may also hold a catalog (a `marketplace.json`). It is then
added to the list, and can be removed from it. A Plugin never updates by itself.

## What works from Claude Code and Codex packages

| Part | In DeepCode |
|---|---|
| Skills | Used. `${CLAUDE_PLUGIN_ROOT}` and `${CLAUDE_SKILL_DIR}` are filled in. |
| MCP servers | Used, including `${VAR}` in `env`, headers and URLs. A server that needs `headersHelper` or a placeholder DeepCode does not know is skipped and named. |
| Commands | Used. You start one with `/plugin:command` and its arguments; see below. |
| Agents, hooks, language servers, ChatGPT apps | Not used and never run. The Plugin's page lists them. |

Enter `/` in the message box or the TUI to find a command, for example
`/commit-commands:commit`. Its text becomes the instructions for that one
message: `$ARGUMENTS`, named and numbered arguments and `${CLAUDE_PLUGIN_ROOT}`
are filled in. A command is text and nothing in it runs by itself. Claude Code
runs the `` !`command` `` lines before it reads the file; here the agent runs
them if it needs to, with the usual sandbox and approvals. `allowed-tools` and
`model` are ignored, so a command neither allows a tool nor takes one away. Only
you can start a command, the agent cannot. Some commands count on agents or hooks
of their Plugin and do less here.

Some of these MCP servers sign in with a client registered for Claude Code or
Codex. DeepCode registers its own client instead, so such a service may refuse
the sign-in.

## Plugins and standalone Skills

A Skill remains a first-class DeepCode resource. It can live independently in
`.agents/skills`, `~/.agents/skills`, or a supported compatibility root. A
Plugin is an optional package that can contribute additional Skills to the
same catalog; it does not replace the standalone Skill lifecycle.

```text
Standalone Skill ─┐
                  ├── SkillCatalog → SkillRuntime
Plugin Skill ─────┘
```

Local Skills retain precedence when a Plugin contributes a Skill with the same
name. The Plugin copy remains visible as shadowed metadata instead of changing
the active local workflow.

## Write a portable package

DeepCode also reads Agent Plugins 1.0.0, with its fixed Skill location. A
package with both this manifest and another uses this one:

```text
review-tools/
├── plugin.json
├── skills/
│   ├── review/SKILL.md
│   └── verify/SKILL.md
└── mcp.json                 # optional Agent Plugins 1.0 MCP component
```

The smallest manifest is:

```json
{
  "$schema": "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json",
  "name": "review-tools"
}
```

`version` and `description` are optional metadata. In this
format `$schema` must identify Agent Plugins 1.0.0. Skills
are discovered only as immediate child directories of the fixed `skills/`
directory; the manifest does not list Skill paths. Unknown manifest fields are
reported and ignored. Unknown `extensions` namespaces remain opaque and are
not validated by DeepCode.

Plugin Skills use the Agent Skills contract: the frontmatter `name` is required,
must be a lowercase slug, and must exactly match its parent directory. An
invalid Skill is skipped with a diagnostic while the remaining Skills and
components continue loading. Standalone DeepCode Skills retain their existing
compatibility parser; this stricter package boundary does not migrate or break
user Skill directories.

DeepCode validates the Agent Plugins 1.0 `mcp.json` contract independently of
the manifest and Skills. A valid component contributes stdio, SSE, or
Streamable HTTP servers to the same session-scoped MCP runtime used by
standalone configuration. Invalid server entries are skipped independently;
an invalid MCP component does not disable valid Plugin Skills.

> [!WARNING]
> Never place credentials in `mcp.json`. Literal `env` and `headers` values are
> plaintext package data: they can be committed, copied, or disclosed with the
> Plugin. Bind secrets at runtime from user configuration with `credentialEnv`,
> `bearerTokenCredential`, or another supported environment reference instead.

Listing Plugins never imports Python code or starts a process. When an Agent
Session first uses the package, or when you test one of its MCP servers,
DeepCode supplies immutable `PLUGIN_ROOT` and installation-specific
`PLUGIN_DATA` paths, applies tool filters and permissions, then starts the MCP
server. Startup failure is non-fatal unless a user policy explicitly marks the
server required.

The package cannot embed DeepCode credential references. User configuration
may bind credentials and narrow an active Plugin server without replacing its
command, URL, arguments, or working directory:

```json
{
  "pluginMcpServers": {
    "review-tools/analyzer": {
      "enabledTools": ["inspect"],
      "approvalMode": "writes",
      "credentialEnv": {
        "SERVICE_API_KEY": {
          "credentialRef": "provider:service"
        }
      }
    }
  }
}
```

## Use a folder of your own

```console
deepcode plugin add ./review-tools
deepcode plugin list
deepcode plugin disable review-tools
deepcode plugin enable review-tools
deepcode plugin remove review-tools --yes
```

The registry lives under `$DEEPCODE_HOME/plugins/registry.json` (normally
`~/.deepcode/plugins/registry.json`). `add` assigns an opaque `plg_...`
installation ID and links the canonical source directory; it does not copy it.
`remove` unregisters the installation; it does not delete the source. For a Plugin
DeepCode downloaded, `remove` deletes the copy, and the keys and sign-ins saved
for its MCP servers. Desktop offers the same with **Add a folder** and **Remove**.

Plugin Skills use the ordinary `/skill`, `$name`, `--skill`, and Desktop
Composer flows. Plugin MCP tools use the ordinary `mcp__server__tool` catalog,
approval, timeout, and cancellation flow. Disabling a Plugin invalidates idle
Sessions; an already running Turn keeps its immutable Skill and tool snapshot.

## Security boundary

DeepCode rejects oversized or malformed manifests, duplicate JSON keys,
unsupported schemas, external symbolic-link targets, and authority/package
mismatches. An invalid package contributes no Skills; invalid fixed components
and individual Skills are reported independently; standalone and bundled
Skills continue to work in every case.

Downloads use Git over HTTPS only. Repository hooks, symbolic links, submodules
and Git LFS files are not followed, and a package is limited to 20,000 files and
200 MB. A download is not signed or reviewed by DeepCode: the page shows the
commit, and what the Plugin would run, so that you can decide.

DeepCode runs no hooks, apps, or other code of a Plugin. An MCP server that a
Plugin declares is executable code. It runs as a session capability or when you
test it, with a minimal environment and explicit user policy.
