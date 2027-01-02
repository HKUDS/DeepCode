# Save and resume your work

DeepCode saves your conversations so you can return to a task without explaining
it again. Each conversation belongs to a project folder and includes your
messages, DeepCode's replies, and its tool activity. DeepCode calls this a
**Session** in every interface.

## Resume

Open DeepCode in your project folder and enter:

```text
/resume
```

Choose a conversation from the list. To browse Sessions across projects, use
`/resume all`. In Desktop/Web, select a saved Session under its Project.

If you know the Session ID, you can open it directly from your terminal:

```console
deepcode --resume SESSION_ID
```

Replace `SESSION_ID` with the ID shown for your conversation. Read the latest
messages, then tell DeepCode what you want to do next.

If you remember a phrase but have lost the session ID, search from a shell.
Use a phrase from the title or transcript.

```console
deepcode session search "Greeting exercise"
```

Use the title and matching text to identify the right session, then copy
the ID at the start of the line. Add `--limit 5` for a shorter list or
`--json` for scripts.

If the conversation is still working on a Turn, for example one you started in
another terminal, the TUI shows what that Turn is doing now (the answer so far,
the thinking, a tool that is running or waiting for your approval) and follows
it to the end. Steps it finished before you joined are not shown again; the
latest messages printed above them give the context.

## Search saved Sessions

To find a Session by words you remember from its title or transcript, run:

```console
deepcode session search "Greeting exercise"
```

Each match shows the Session ID, last updated date, and title, plus a short
excerpt when available. Use the ID with `deepcode --resume SESSION_ID` as shown
above.

## Multiple clients, one Session

You can start a task in the TUI and open the same conversation in Desktop or Web.
On the same computer, use the same DeepCode version and configuration directory
so all three interfaces show your projects and history.

While DeepCode is working, send a message to adjust the current task. To save a
separate instruction for afterward, use `/queue` in the TUI:

```text
/queue When the current fix is finished, update the README example to match.
```

You can also handle an approval from another open interface. Closing a window
leaves running work in the background; use `/stop` or the stop button to interrupt
it. If you are using a [Goal](goals-and-headless.md), pause the Goal to prevent it
from continuing automatically.

After a connection problem, return to the conversation and check where the work
stopped before sending it again. See [Troubleshooting](troubleshooting.md).

## The same actions in each client

| What you want to do | Desktop / Web | TUI |
|---|---|---|
| Start a Session | **New Session** | `/new [title]` |
| Resume local history | Select it under the Project | `/resume` |
| Find history from every Project | Browse the project list | `/resume all` |
| Attach a file | Composer attachment (a model that takes pictures sees PNG, JPEG, GIF and WebP up to 3.75 MB) | `@path/to/file` |
| Change the next Turn's model | Composer model picker | `/model` |
| Adjust reasoning effort | Composer effort picker | `/effort` |
| Cap the Session's context window | Model picker context control | `/context` |
| Choose tool access | Composer access picker | `/permissions` |
| Pick an agent preset | Preset picker | `/preset` |
| Load Skills for the next Turn | Composer Skills control | `/skill <name>` |
| Create a reusable Skill | **Skills → Create Skill** | `$skill-creator` |
| Set or revise a durable Goal | Goal panel | `/goal` |
| Queue the next instruction | Composer while a Turn runs | `/queue <text>` |
| Stop the active Turn | Stop control | `/stop` |
| Re-run the last Turn | Retry control on the Turn | `/retry` |
| Go back to before a message | **↶** beside the message, or `/rewind` for the last one | `/rewind` |
| Compact a long conversation | `/compact` in the message box (also automatic) | `/compact` (also automatic) |
| Clear the context, keep the Session | `/clear` in the message box | `/clear` |
| Change transcript detail | Transcript detail menu | `/transcript` or `Ctrl+O` |
| Rename or delete a Session | Session menu | `/rename <title>` · `/delete <id>` |

Archiving hides a Session without deleting its history; bring it back in
**Settings → Archived**. Permanent deletion
removes the Session records but never your repository files.

## Go back to before a message

Point at a message you sent in Desktop/Web and choose **↶**, or enter `/rewind`
for the last one. The message and everything after it are put away, the files
DeepCode changed since then change back, and the text returns to the message box
so you can put it differently and send it again. Until you send something new or
use `/compact` or `/clear`, **Undo** above the message box brings all of it back.

Before anything happens you see the list of files and choose which go back.
Files you or another program changed later are marked and are not chosen for you.

In the TUI, `/rewind` asks which message, then whether the files go back too, all
of them or none. Files changed later stay as they are and are named afterwards.
`/rewind undo` brings the last step back.

What it can and cannot bring back:

- It covers the files in the Session's folder, whether DeepCode edited them or a
  command did, with or without Git. Your own Git repository is not touched, and
  commits stay.
- What Git ignores when a Turn begins is not recorded. Nor are `node_modules`,
  `.venv` and `venv` folders, files over 10 MB, other Git repositories inside the
  folder and what DeepCode may not read. All of these stay as they are.
- In a very large folder, or when the folder is your home directory, nothing is
  recorded. Going back then changes the conversation only, and DeepCode says so.
  The same goes for a list of many thousand changed files.
- Installed packages, databases and anything sent out do not go back. On a Mac,
  neither does a rename that changes only upper and lower case.
- Records are kept for 30 days in `~/.deepcode/file-history/`. Deleting a Session
  deletes its records. File contents another Session in the same folder shared
  with it can stay on disk for a day or two longer.
- It waits for the work to be done: stop the running Turn and pause a Goal first.
  A Paper2Code run cannot be taken back.

## Long conversations: `/compact`

When a conversation becomes long, use `/compact` to summarize its older messages
and make room for more work. DeepCode keeps the recent messages and tool results,
and saves the summary for the next time you open the conversation.

Summarizing is a model request and can take a while. A message sent to the
conversation in the meantime, for example from another window, starts when the
summary is done. If there is nothing worth compacting yet, DeepCode says so and
leaves the conversation unchanged.

DeepCode also compacts automatically as the conversation approaches the model's
context limit. To use a smaller limit, see [context settings](models.md#context-window-cap).

## Housekeeping

Give conversations descriptive names so they are easy to find:

```text
/rename Fix flaky auth tests
```

Use `/new` to start another task. If you changed the model, reasoning effort,
or context cap in this conversation with `/model`, `/effort`, or `/context`, the
new conversation keeps the current model and those settings; otherwise it
follows your default settings, as a new task in Desktop or Web does. Use
`/clear` when you want to keep the current Session but clear its conversation
context.

To remove a saved conversation, use `/delete SESSION_ID` or the delete action in
Desktop/Web. This permanently removes its records while keeping your project
files. Finish or stop its active work before deleting it.

A Session made with **Fork** works in its own copy of the project folder, with
the changes you had not committed yet. This needs a project folder that is the
top of a Git repository with at least one commit; without one the fork works in
the same folder, and DeepCode says so. Deleting a fork in Desktop/Web also
deletes its copy, with every change you did not commit there. Its commits stay
on the branch `deepcode/<session>`.

## Storage and recovery

DeepCode normally stores your conversation files in `~/.deepcode/sessions/` and
its task, approval, and Automation data in `~/.deepcode/state/deepcode.sqlite3`.
Large tool outputs may also be stored in your project's `.deepcode/tool-results/`
directory. Keep these files when backing up work you want to resume. An output
that no Session has used for 90 days is removed.

For a consistent backup or to recover an earlier installation, follow the
[backup and restore guide](../UPGRADE_AND_RESTORE.md). Back up your project files
separately. Keep the database during troubleshooting: conversation files alone
cannot restore all of its saved information.
