# MCP clients in DeepCode

DeepCode has one MCP client system shared by Agent sessions, Desktop, the
interactive TUI, the management CLI, and the App Server protocol. A server
definition is configuration; it does not start a process until an Agent
session needs it or its connection is tested.

## Bundled preset catalog

The distribution contains a validated catalog based on the MCP templates in
HKUDS Nanobot at the source revision recorded in `core/mcp/presets.json`. The
catalog currently includes Browserbase, Playwright, Context7, Firecrawl,
Parallel Search, Exa, Microsoft Learn, AWS Documentation, Brave Search,
Postman, Figma, Xmind, Notion, Linear, GitHub, and Supabase. DeepCode also
includes the Atomic Mail preset for testing email delivery.

"Bundled" means the configuration templates are available locally. Nothing
runs until you add one.

In Desktop or the browser, open **Extensions → MCP** and choose **Add server**.
DeepCode saves the definition and tries the connection at once: for a local
server this runs its command (`npx`, `uvx` or Docker), which may download a
package first. If that works, the server is turned on. If it needs a key or a
sign-in, its row asks for it, and the test follows. If it fails, the server stays
off and its row says why.

On the command line and in the TUI, each step is yours. `add` copies the
definition in a disabled state:

```console
deepcode mcp presets
deepcode mcp add context7
deepcode mcp test context7
deepcode mcp enable context7
```

The same flow is available in the TUI:

```text
/mcp presets
/mcp add context7
/mcp test context7
/mcp enable context7
```

A passing test is one-shot: it
discovers capabilities and closes. Only an enabled server is connected for an
Agent turn and offered to the model.

## Authentication and environment

Templates never contain literal credentials. When a server needs a key, type it
in the server's row in **Extensions → MCP**. DeepCode keeps it in the private
file `~/.deepcode/auth/mcp-keys.json`, gives it only to that server, and never
shows it again. It is tied to the server's command or address: if that changes,
the key is asked for again. **Forget** in the server's details deletes it. You
can also export the variable before starting DeepCode; a typed key is used first.
Keys are not kept for the servers of a project. Custom user-scoped servers may instead reference
a credential held in DeepCode's private provider store.

OAuth-capable HTTP servers use an explicit browser flow:

```console
deepcode mcp add notion
deepcode mcp login notion
deepcode mcp test notion
deepcode mcp logout notion
```

The TUI equivalents are `/mcp login notion` and `/mcp logout notion`.
Desktop exposes **Authenticate** and **Logout** on the server card. OAuth
tokens and dynamic client metadata are stored separately from
`deepcode_config.json` in a private `~/.deepcode/auth/mcp.json` file. The Agent
runtime may reuse stored credentials, but it never opens a browser implicitly.

### Test signup email with Atomic Mail

[Atomic Mail](https://docs.atomicmail.ai/mcp-remote) gives your agent a
dedicated email inbox. Use a test address when you want to check what a
new user receives without connecting a personal mailbox.

```console
deepcode mcp add atomicmail
deepcode mcp login atomicmail
deepcode mcp test atomicmail
deepcode mcp enable atomicmail
```

Sign in with a separate test account. OAuth can reach every inbox on that account. Read access is enough
for this check. Review the tools reported by the test before enabling them.
Trigger one signup in your staging app, then ask DeepCode:

> Search the test inbox for welcome emails from our staging app in the last
> ten minutes. Did exactly one arrive? Report the subject and delivery time.
> Do not open links or send a reply.

## Custom servers

Use Desktop's custom server form or the management CLI. For example:

```console
deepcode mcp add local-tools --command python3 /absolute/path/server.py
deepcode mcp add remote-docs \
  --url https://example.com/mcp \
  --transport streamableHttp
deepcode mcp list
```

Top-level `mcpServers` in `~/.deepcode/deepcode_config.json` defines user
servers. A trusted project's `deepcode_config.json` can define project
servers; one added or changed after you trusted the project stays off until you
turn it on. Project configuration cannot request credentials from the private
user provider store. The historical Paper2Code `tools.mcpServers` section is a
different subsystem and is intentionally ignored by the coding Agent runtime.

Plugin-provided MCP components are resolved into this same runtime. Their
transport remains owned by the Plugin, while user policy may disable tools or
make approval stricter; edit or remove the Plugin rather than treating its MCP
component as a standalone server.

## Connection state

DeepCode keeps three states distinct:

- **Configuration** reports validation, disabled state, project trust, and
  missing environment requirements without starting anything.
- **Authentication** reports whether OAuth is required, in progress, or
  available in the private credential store.
- **Runtime** reports stopped, connecting, tested, connected, or failed.
  `tested` means a one-shot check succeeded and closed; `connected` is
  reserved for a server owned by a live Agent session.

`deepcode mcp test <name>`, `/mcp test <name>`, and Desktop **Test
connection** all call the same one-shot probe. It gives a local server up to two
minutes, because a first start may download the package. A successful test performs MCP initialization and bounded
capability discovery, then closes the connection. Enabled servers are started
again with session-owned lifecycle when an Agent turn needs its tools.

`deepcode mcp test --all` runs the same probe on every enabled server, one at a
time, and prints one line per server and a summary. It exits 1 when any server
fails, so it can serve as a startup or CI check; add `--json` for a
machine-readable report. Without `--workspace` it tests the user-level servers;
add `--workspace DIR` to test the servers an Agent session in that project
uses, including project and plugin servers.

After enabling, users keep working normally in Desktop, TUI, or headless mode.
DeepCode publishes the server's tool schemas to the model, which calls the
appropriate MCP tool when the task requires it. Users do not need to type the
internal `mcp__server__tool` name. For example:

```text
Use Playwright to open http://localhost:5173, verify the login flow, and report
browser console errors.
```

MCP approval modes narrow the normal **Ask** policy. **Read only** still blocks
tools not declared read-only. An explicitly selected **Full access** Turn skips
MCP confirmation gates along with other approvals, while explicit deny rules
continue to win.

## When a server changes what it says

A server writes each tool's description, input schema and hints, and its own
instructions. The model reads the text as instructions for using the tools,
and a tool that says it is read-only runs without asking under **Ask**. A
server can change any of this after you first looked at it, for example when
an unpinned package updates.

DeepCode records what a server tells the model the first time a Session
connects it, and compares on every later connection. It tells you which tools
are new, which have a different description, input schema or hints, and
whether the server's instructions changed:

- `deepcode mcp list` marks the server `tools-changed`, and `/mcp` in the TUI
  names it.
- `deepcode mcp review <name>` prints each change with the text before and
  now; a new tool is printed with its schema and hints. Characters a screen
  would hide or act on are written out (`\x1b`, `\u200b`). A schema longer
  than 16,000 characters is printed up to there, with a note of how much more
  there is. For a project's or a plugin's server add `--workspace DIR`.
- `/mcp review <name>` in the TUI and the server's card under **Extensions → MCP** in
  Desktop and Web show the same, with long texts cut.

The tools keep working: this is a notice, not a block, and DeepCode does not
judge what a description says. A change stays reported until you accept it,
whatever the server says afterwards; one the server has taken back is marked
as undone. The one exception is a new tool the server withdrew again: of
those the latest 256 are kept. Tools you have hidden with `enabledTools` or
`disabledTools` are neither reported nor accepted.

To accept, use the token the review printed: `deepcode mcp review <name>
--accept TOKEN`, or `/mcp accept <name> TOKEN` in the TUI, or **I have read
the changes** on the card. The token stands for what the server said when
the review was printed (for a schema too long to print, all of it), so if the
server has said something else in the meantime nothing is accepted and you
are shown what it says now. The TUI and the card offer to accept only when
they could show everything.

A server is told apart by its name, where it is configured (your settings, a
repository, a plugin) and the command or URL it runs, so pointing a name at
another command starts a new record. The worktrees of a repository share its
records. They are kept under `mcp/tool-baselines/` in your DeepCode home
(`~/.deepcode`, or `$DEEPCODE_HOME`), one file per server. Deleting a file is
safe: the next connection records that server again.
