# Teach DeepCode how you work

Choose where to keep information based on when DeepCode needs it. All three
options use files you can review and edit.

| What you want to keep | Where it belongs | Example |
|---|---|---|
| A shared convention | `AGENTS.md` in the repository | Run the test suite before submitting changes. |
| A reusable procedure | `.agents/skills/<name>/SKILL.md` | Prepare release notes from a list of commits. |
| A decision from a previous session | `.deepcode/memory/` in the project | Store timestamps in UTC. |

Project instructions and memory can be sent to your selected model. Keep
secrets out of these files. See [what the provider receives](security.md#what-is-sent-to-model-providers).

## Project instructions — `AGENTS.md`

Create an `AGENTS.md` in your project root. Write down the information you would
give a new contributor: how to run tests, where key code lives, and which
conventions to follow. For example, adapt this to your project:

```markdown
# Working in this repository

- Application code lives in src/; tests live in tests/.
- Run python -m unittest discover -s tests -v after changing Python code.
- Follow the existing formatting and naming conventions.
- Update the README when changing a user-facing command.
```

DeepCode reads project instructions when you start a Session. For a package with
its own conventions, add another `AGENTS.md` inside that package. Instructions
closer to your working directory take precedence when they conflict.

| Where to put instructions | When to use it |
|---|---|
| `<repo>/AGENTS.md` | Conventions for everyone working in this project |
| `<repo>/packages/app/AGENTS.md` | Rules specific to one package |
| `~/.deepcode/AGENTS.md` | Your personal preferences across projects |

If a directory already has `DEEPCODE.md` or `CLAUDE.md`, DeepCode can read that
instead. Within one directory, it uses the first available file in this order:
`AGENTS.md`, `DEEPCODE.md`, `CLAUDE.md`.

## Skills — reusable playbooks

A Skill gives DeepCode instructions for a particular kind of task, such as a code
review or release checklist. To see which Skills you have, enter:

```text
/skills
```

Choose a name from the list and load it for your next message:

```text
/skill SKILL_NAME
```

Replace `SKILL_NAME` with the installed name, then describe your task. You can
also include the Skill directly in a message:

```text
$SKILL_NAME review the changes on this branch
```

Select the Skill again when you want to use it on another Turn.

To create one, ask the bundled Skill Creator for help:

```text
$skill-creator Create a Skill for our release checklist. Include the steps
for running tests, updating the changelog, and checking the release version.
```

Review the generated instructions and adjust them for your project. A Skill is
a folder containing `SKILL.md` and, optionally, supporting scripts or references.
Put it in the location that matches how you want to share it:

| Location | Available to |
|---|---|
| `<repo>/.agents/skills/` | This project; commit it to share with contributors |
| `~/.agents/skills/` | Your projects on this computer |

DeepCode also reads `.deepcode/skills/` and `.claude/skills/`. When importing a
Skill from another agent, check that any tools or scripts it names are available
here. Use `deepcode skill list` to inspect Skills from your shell and
`deepcode skill --help` for import and management commands.

Skills guide the work; your project trust and tool permissions still apply.

## Memory — keep project notes

Ask DeepCode to remember a decision you want available in future conversations:

```text
Remember that this project uses UTC for stored timestamps and converts to
local time only when displaying them. Save this in the project memory.
```

Check the saved note after DeepCode writes it. Project memory lives in
`<workspace>/.deepcode/memory/`; `MEMORY.md` is the index loaded into new Sessions,
and other files can hold longer notes. You can edit these files to correct or
remove information as your project changes. The folder has to be a real folder
of the project: DeepCode does not read or write memory through a link to
another folder, and does not write a note that is a link out of it.

A note can say what kind it is: `profile`, `preference`, `fact`, `task` or
`interest`. DeepCode keeps the kind as the note's first line,
`<!-- memory-kind: fact -->`, and shows it next to the note's name when it lists
its memory. The line is optional; to add or change it by hand, write it in
exactly that form. `MEMORY.md` is the index and has no kind.

For a rule every contributor should follow, put it in `AGENTS.md`. For a
repeatable task, create a Skill. Use memory for the project decisions and context
you want to carry into later work.

## Plugins — add a collection of Skills

A Plugin packages Skills, commands and MCP servers together. Open **Extensions →
Plugins** to search the Claude Code and Codex catalogs or paste a GitHub address,
and see what a Plugin adds and runs before you install it. On the command line,
use `deepcode plugin search` and `deepcode plugin install`. For a folder of your
own, use `deepcode plugin add /path/to/plugin`. The Skills appear in the same
catalog, and a command starts with `/plugin:command`. See [Plugins](../LOCAL_PLUGINS.md).
