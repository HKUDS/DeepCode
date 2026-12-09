"""Server notification names implemented in P1."""

THREAD_UPDATED = "thread.updated"
THREAD_DELETED = "thread.deleted"
# Streamed text, live only: offsets instead of a durable sequence.
ITEM_DELTA = "item.delta"
SERVER_WARNING = "server.warning"
TERMINAL_OUTPUT = "terminal.output"
TERMINAL_EXIT = "terminal.exit"
SKILLS_CHANGED = "skills.changed"
PLUGINS_CHANGED = "plugins.changed"
MCP_CHANGED = "mcp.changed"
SETTINGS_CHANGED = "settings.changed"
PROJECTS_CHANGED = "projects.changed"
# Live bash subprocesses owned by a Turn.
PROCESS_STARTED = "process.started"
PROCESS_OUTPUT = "process.output"
PROCESS_UPDATED = "process.updated"
PROCESS_EXITED = "process.exited"
