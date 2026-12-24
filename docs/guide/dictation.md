# Voice dictation

In Web and Desktop you can record a short message and edit the transcript
before sending it. Dictation is off until you add a `dictation` block to your
**user** configuration. Project settings cannot choose where recordings go.

## Choose a transcription method

| Method | What runs | Where the recording goes |
|---|---|---|
| Local command | `parakeet-mlx` on a supported Mac | A private temporary directory on this computer |
| HTTP server | A service with an OpenAI-compatible transcription API | The configured endpoint, which may be local or remote |

Pick **one** example below. Merge its `dictation` block into
`~/.deepcode/deepcode_config.json`, keeping your other settings. If you set
`DEEPCODE_HOME`, use the file under that directory.

## Local command

Install `parakeet-mlx` in an environment that the background service can
access. Check that the executable is on its `PATH`. A shell and a service
started at login can have different search paths.

```console
pip install parakeet-mlx
parakeet-mlx --help
```

```json
{
  "dictation": {
    "endpoint": "local",
    "model": "mlx-community/parakeet-tdt-0.6b-v3"
  }
}
```

DeepCode starts a separate process for each clip and reads its JSON output.
No transcription server is needed. Allow extra time for the first model load.

## HTTP server

If you already run a compatible server, use its model ID and API base URL.
For example, to start a local server with `mlx-audio` on a compatible machine,
run these commands in a separate Python environment and keep the server running.

```console
pip install mlx-audio
mlx_audio.server --host 127.0.0.1 --port 8000
```

```json
{
  "dictation": {
    "endpoint": "http://127.0.0.1:8000/v1",
    "model": "mlx-community/parakeet-tdt-0.6b-v3",
    "maxAudioSeconds": 120,
    "timeoutSeconds": 60
  }
}
```

DeepCode appends `/audio/transcriptions` to the base URL. A remote endpoint
receives the audio. Review the host before recording and use HTTPS for a
remote service. The [model egress policy](configuration.md#model-egress)
also applies to HTTP transcription requests.

## Test a short recording

1. Reopen Web or Desktop and look for the microphone beside the message box.
   Allow microphone access when prompted.
2. Record a short phrase. Stop recording to transcribe it. The text appears
   at the cursor in your draft. Review and edit it before sending.
3. To discard a recording before transcription, press `Esc` or use the
   discard control while recording.

If the button is missing, check the user configuration and microphone
permissions. Use a secure browser context such as the loopback address
opened by `deepcode web`. If transcription fails, check the executable or
server address and try a shorter clip. Each decoded clip is limited to
512 KiB even when the duration limit is higher.

## Configuration reference

| Field | Default | Meaning |
|---|---|---|
| `endpoint` | Required | `local` or an HTTP(S) base URL without credentials, a query or a fragment. |
| `model` | Required | Transcription model ID. |
| `language` | `null` | Optional language hint such as `en` or `pt`. Omit it for automatic detection where supported. |
| `apiKeyEnv` | `null` | Environment variable name for an HTTP bearer token. The service must be able to read it. |
| `maxAudioSeconds` | `120` | Integer duration limit, 1–600 seconds. |
| `timeoutSeconds` | `60` | Time allowed for transcription, greater than zero and at most 600 seconds. |
