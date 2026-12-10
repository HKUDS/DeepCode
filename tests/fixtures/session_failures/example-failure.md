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

## Review before committing

- No credentials, tokens, emails, private paths, or customer data.
- Tool arguments are still meaningful enough to reproduce the failure.
- If the trace contains anything you cannot share, keep it local and do not
  add it to the repository.
