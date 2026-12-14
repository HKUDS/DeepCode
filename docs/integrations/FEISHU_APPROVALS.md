# Feishu approvals (community package)

DeepCode can pause a Turn and ask you to approve a tool call. The terminal,
Desktop and Web clients all show that prompt. To decide from your phone as
well, a community package forwards the prompt to Feishu as a card:

- [raymondginger2018-sudo/deepcode-feishu-approver](https://github.com/raymondginger2018-sudo/deepcode-feishu-approver)

The package is **not part of DeepCode** and the DeepCode team does not
maintain it.

## Before you install it

- **It can approve tool calls, and it could do more.** It connects to the
  DeepCode service on your machine the way the Desktop app does. A client on
  that connection can also start Turns, change settings, write files and open
  a terminal. The version below only lists Sessions and answers approvals.
- **Everyone on its allowlist can run commands here.** Whoever holds an
  allowlisted Feishu account, or its unlocked phone, can approve whatever the
  agent asks next.
- **Tool calls leave your machine.** Each card carries the tool's name and
  arguments to Feishu. If you send cards to a chat, everyone in the chat can
  read them.
- **The card does not show everything.** For a tool with a `command` argument
  it shows the command text and none of the other arguments. It does not say
  which Session or project is asking, or where a command will run. The text
  comes from the model and its formatting is not neutralised, so read the
  whole card.
- **We checked one version, without Feishu.** We read commit `fe1d387`
  (2026-12-05) and ran its bridge against a DeepCode service with the Feishu
  calls replaced. We have no Feishu tenant: we have not sent or clicked a real
  card, and setting up the Feishu app is not covered here. The install command
  is pinned to that commit, but not to the packages it depends on.

## What it does

From its source and that run:

- Sends a card for each approval DeepCode asks for, including the ones that
  were already waiting when it started. If a card cannot be sent, the approval
  keeps waiting and no new card is sent until the bridge reconnects or
  restarts.
- Offers **Approve once** and **Deny**. Allowing a tool for the rest of the
  Session is not offered; that stays a decision to make at the machine.
- Counts a click only from an `open_id` on the allowlist.
- Never decides by itself. An unanswered card leaves the approval waiting in
  DeepCode.
- Tries to update the card when you decide in another client, and reconnects
  when the DeepCode service restarts.

## Install

Install it into the Python environment DeepCode runs in (2.4.0 or later).
Anywhere else, pip adds a second copy of DeepCode next to it.

```console
pip install "git+https://github.com/raymondginger2018-sudo/deepcode-feishu-approver@fe1d3876c883b0610ef0a7bfaf8a4854e7b4b064"
```

Without the `@fe1d387…` part you get whatever the repository holds that day.

## Configure

Use a Feishu app made only for this bridge.

```console
export FEISHU_APP_ID=cli_xxx
export FEISHU_APP_SECRET=xxx
export FEISHU_OPEN_IDS=ou_xxx,ou_yyy
export DEEPCODE_BASH_SCRUB_ENV=1
```

- `FEISHU_OPEN_IDS` is the allowlist. The card goes to the first `open_id` in
  it, or to the first chat in `FEISHU_CHAT_IDS` when that is set, and any
  listed user who can see the card can decide.
- `DEEPCODE_BASH_SCRUB_ENV=1` keeps the app secret out of the agent's shell.
  The bridge starts the DeepCode service when it is not running, and that
  service passes its environment on to the commands the agent runs.
- `DEEPCODE_DATABASE` points at a database other than the default one.
- `FEISHU_APPROVER_LOG` names a log file. Without it a bridge started with
  `--detach` reports nothing, and nothing records which account decided.
- The bridge also reads a `.env` file from the folder it is installed in, or
  from any folder above that.

## Run

```console
deepcode-feishu-approver start --detach
deepcode-feishu-approver status
deepcode-feishu-approver stop
```

`start --detach` returns before the bridge has connected, so check `status`
afterwards. While the bridge runs it starts the DeepCode service again
whenever the service stops, so stop the bridge first.

Questions and bug reports about the package belong in
[its repository](https://github.com/raymondginger2018-sudo/deepcode-feishu-approver/issues).
The review that led to it is
[HKUDS/DeepCode#277](https://github.com/HKUDS/DeepCode/pull/277).
