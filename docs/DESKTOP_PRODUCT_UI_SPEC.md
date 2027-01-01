# DeepCode Desktop Product UI Specification

Status: active implementation contract
Updated: 2026-07-29

## Product thesis

DeepCode Desktop is a local command center for developers supervising long-running
agents across repositories. Its primary job is not to expose every backend event.
It must make three things immediately clear:

1. Which project and Session am I in?
2. What is the agent doing, and does it need me?
3. What changed, and how do I review or continue?

The Desktop and CLI share the Agent kernel and canonical SessionStore, while their
client lifecycles remain independent. UI work must never introduce a second
Desktop-only Session identity.

## Information architecture

```text
Desktop
├── Threads
│   ├── New thread
│   ├── Search all Sessions
│   └── Projects
│       └── Sessions grouped by recency
├── Automations
├── Extensions: Skills, Plugins, MCP
└── Settings: general, appearance, models, presets, archived, about

Thread workspace
├── Header: project / branch / trust / runtime
├── Conversation: user, assistant, plans, tools, approvals, completion
├── Composer: prompt, mode, model, permission, attachments
└── Review panel (closed by default)
    ├── Changes
    ├── Files
    ├── Terminal
    ├── Tests
    ├── Artifacts
    └── Details
```

## Visual direction

The visual language is “local execution instrument”: white and cool neutral
surfaces, strong readable type, thin lines instead of filled blocks, near-black
buttons, and one blue from the logo for focus and activity. It should feel
closer to a focused coding/writing tool than an observability dashboard, and
must provide a complete system-dark variant rather than a light theme with
patched dark components.

### Color tokens

Values live in `desktop/src/styles/tokens.css`; this lists what they are for.

- `--surface-canvas` — `#ffffff` / dark `#17191b`: main reading surface.
- `--surface-sidebar` — `#f6f7f8` / dark `#1c1f21`: navigation and projects.
- `--text-primary` — `#17191c` / dark `#e9ebec`: primary text, decisive actions.
- `--text-secondary` — `#4b5258` / dark `#b0b7bc`: secondary context.
- `--signal` — `#086a9f` / dark `#4db8ea`: links, activity, and focus.
- `--success` — `#1a7047` / dark `#5cc491`: completed and verified work.
- `--attention` — `#8c5300` / dark `#e2a240`: approval and trust boundaries.
- `--danger` — `#b23627` / dark `#ef8372`: failure and destructive actions.

### Type

- Interface and conversation: system UI (`-apple-system`, `BlinkMacSystemFont`).
- Large empty-state/product headings: `Avenir Next` when available, then the
  platform display/system stack; never a downloaded web font.
- Code, paths, metadata: `SFMono-Regular` / `ui-monospace`.
- No decorative display font. Personality comes from proportion, rhythm, and
  the coding-specific information hierarchy.

### Layout

- Sidebar: 248 px, 228 px on smaller windows, a drawer on a phone.
- Conversation: centered, maximum readable width 820 px.
- Inspector: closed unless requested; from 370 px, a third of a wide window.
- Composer: visually attached to the conversation, not to the application edge.
- At narrow widths the Inspector becomes an overlay, never disappears without a
  reachable replacement.

### Signature element

Each Session has a small “thread beacon” in navigation and header. It communicates
idle, running, waiting, failed, or complete using shape and motion, not a wall of
status labels. This is the single expressive element; the rest of the UI stays
quiet.

## Interaction rules

- Selecting a Session from another project changes project context atomically.
- Search covers Sessions across all recorded workspace directories.
- The recorded workspace origin is always visible before cross-directory resume.
- Inspector opens from a concrete action: review changes, inspect a tool, open a
  file, run a test, or open the terminal.
- Tool calls are compact by default. Assistant answers and approvals receive the
  strongest hierarchy.
- Empty states provide one next action and do not show irrelevant panels.
- Runtime, trust, and recovery errors explain both the cause and the next action.
- Hooks remain an advanced runtime capability and are not presented as a
  user-invoked Skill. A future Desktop surface belongs under Settings and must
  expose exact-definition trust before it can enable command Hooks.
- MCP servers are managed under Extensions, with their real connection,
  authentication and tool state.
- Automations are Project-scoped definitions, not detached chat prompts. Every
  card links to its canonical Goal Thread; Run history shows durable status and
  reason, while detailed tools, approvals, evidence, and continuation remain
  in that Thread.
- Desktop reports whether a scheduler runtime is active. It must not imply that
  an interval will execute while every compatible DeepCode runtime is closed.
- Removing an Automation is distinct from deleting its Session. The definition
  is retired while its Thread and Run history remain available.
- Keyboard focus is visible. Reduced motion is respected.

## Code ownership

```text
App.tsx                       composition only
app/workspaceState.ts         durable protocol projection
app/useWorkspaceController.ts RPC orchestration
app/useDesktopUi.ts           local navigation/panel preferences
features/navigation/          projects, Session search, primary destinations
features/thread/              header, conversation, composer
features/inspector/           review/workbench surfaces
features/settings/            models, permissions, diagnostics
features/extensions/          Skills management
features/automations/         schedules and review queue
styles/                       tokens and global reset only
```

Feature components own their styles through colocated CSS modules. New global
feature selectors must not be added to the legacy `styles/app.css`; that file is
removed as the workbench migration completes.

## Quality gates

- No component should combine protocol loading, navigation state, and rendering.
- No fake management data: Skills, Goals, and Automations appear only when a
  complete product path exists. A writable configuration record alone is not
  enough to expose a runtime capability.
- Desktop tests cover cross-project Session selection, search, replay, approval,
  Inspector accessibility, and error/recovery states.
- Visual checks cover empty, populated, running, waiting approval, failed, and
  narrow-window states.
- Dark-sensitive renderers (Prism and Monaco) follow
  `prefers-color-scheme`; their theme choice has an automated subscription
  regression test.
- Monaco and xterm load only when their surfaces open.
- CLI entry files and canonical Session semantics remain under the P6 review gate.
