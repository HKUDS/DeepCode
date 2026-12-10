# Feishu approvals

DeepCode can pause a Turn and ask you to approve a tool call. The terminal,
Desktop and Web clients all show that prompt. If you want to decide from your
phone as well, a standalone community package can forward the prompt to Feishu:

- Source and install instructions:
  [raymondginger2018-sudo/deepcode-feishu-approver](https://github.com/raymondginger2018-sudo/deepcode-feishu-approver)

The package is **not bundled with DeepCode** and is not maintained by the
core team. It talks to the local App Server over the same authenticated RPC
as the desktop client, so it needs no public IP and makes no changes to
DeepCode.

## What it does

- Listens for `approval.requested` and sends an interactive Feishu card to an
  allowlisted `open_id` (or a chat).
- Offers **Approve once** and **Deny**. A session-wide approval is not offered
  remotely; it is a decision to make at the machine that owns the session.
- Writes the click back through `approval/respond`, so the durable approval
  transition is the same one the TUI and Desktop use.
- Reconnects when the App Server restarts, and closes a stale card when the
  approval is resolved in another client.
- Never auto-resolves an unanswered card. If the card cannot be delivered, the
  approval stays pending in DeepCode; the bridge does not invent a deny.

## Install

```console
pip install git+https://github.com/raymondginger2018-sudo/deepcode-feishu-approver
```

## Configure

```console
export FEISHU_APP_ID=cli_xxx
export FEISHU_APP_SECRET=xxx
export FEISHU_OPEN_IDS=ou_xxx,ou_yyy
```

`FEISHU_OPEN_IDS` is an allowlist: a click from any other `open_id` is
ignored. `FEISHU_CHAT_IDS` optionally pushes to a group instead of DMs, and
`DEEPCODE_DATABASE` points at a non-default App Server database.

## Run

```console
deepcode-feishu-approver start --detach
deepcode-feishu-approver status
deepcode-feishu-approver stop
```

See the package README for the security notes and the review history in
[HKUDS/DeepCode#277](https://github.com/HKUDS/DeepCode/pull/277).
