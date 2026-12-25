# Session failure fixture: example-failure

Captured from a failed DeepCode Session. The trace is redacted and
truncated; review it before committing.

- **Failure:** `bash` returned `exit 1`
- **Model / mode:** `deepseek-flash` / `code`
- **Context fingerprint:** `6a7f98800d7a74a8`
- **Steps:** 3

## Replay

Load `example-failure.json` and feed each assistant `tool_calls` entry to the same
tool registry in order. The failing call should still produce the recorded
signature; a changed signature is the regression signal.

What the trace does not carry: the project files the command ran against,
and the real paths. `<workspace>` and `<home>` are placeholders and other
paths are replaced, so a command such as `cd <workspace> && pytest` cannot
run as written; place it in a project of your own first. Read the recorded
arguments as the shape of the failing call, not as a runnable script.

## Review before committing

- No credentials, tokens, emails, private paths, or customer data.
- Tool arguments are still meaningful enough to reproduce the failure.
- Fixtures are written outside the repository by default; read the JSON
  first, then copy it into `tests/fixtures/session_failures` yourself.
- If the trace contains anything you cannot share, keep it local and do not
  add it to the repository.
