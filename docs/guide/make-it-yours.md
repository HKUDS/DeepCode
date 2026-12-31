# Companion and windows

These belong to the [browser client](../WEB_CLIENT.md) and Desktop. What needs
the browser is marked.

## The companion

A lanternfish lives on the page. Its lamp and movements show how your Sessions
are doing: busy, waiting for you, finished, or stopped on an error. Click it to
see which Sessions want you, and to answer an approval without leaving the page
you are on. You can carry it, throw it, or move it with the arrow keys; **Back to
its usual place** in its card puts it back on the message box or in the corner.

**Settings → Companion** has its name, colour, size and accessories, and
**None** to hide it. To use one of your own:

- **Draw one…** starts a message for the built-in `pet-maker` Skill. Say what it
  should look like, for example "a sleepy red panda with a scarf". DeepCode draws
  an SVG with a pose for each state and adds it.
- **Bring a picture or pack…** takes a PNG, JPEG, WebP or SVG, or a pet pack
  made for Codex (`.zip`). A photo floats in a bubble.

Pets installed for Codex in `~/.codex/pets` are listed too, read-only. Your own
are in `~/.deepcode/pets/<name>/`: a `pet.json` and one picture, in the same
layout, so a pet with a Codex sheet (8 columns of 192 × 208 cells, 9 or 11 rows)
works in both. Only add pictures you have the right to use.

## Several Sessions at once

Each Session has its own address, so a reload, a bookmark or a second window
opens the Session you had there. In the browser:

- Drag a Session from the sidebar to the right half of the page to see it beside
  the open one. Alt-click does the same.
- Ctrl-click (Command-click on a Mac) opens it in a new window.
- A dot marks a Session that finished while you were elsewhere, and the window
  title counts the ones waiting for you.
- **Settings → General → Tell me about Sessions** shows a system notice when a
  Session needs you or is done. Only one window tells you, and none while you are
  looking at DeepCode.

Sessions in the same folder take turns, so they never edit a file at the same
time. Use **Fork** to work on something in parallel in its own Git worktree.

## The look of the page

**Settings → Appearance** has the themes, an accent colour, a background for the
conversation (a drawn deep sea or a picture of yours) and the greeting of a new Session.
They are kept in this browser; the picture is never sent anywhere.
