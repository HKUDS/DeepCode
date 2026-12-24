# Models and providers

A **connection** saves how to reach a provider. A **model ID** selects one
model on that connection. You can keep a cloud connection and a local one
and switch between them in the same conversation.

## Supported providers

DeepCode includes templates for OpenRouter, Requesty, Opper, Forge, Amazon
Bedrock, Anthropic, OpenAI, DeepSeek, Gemini, Zhipu AI, DashScope, MiniMax,
Ollama and vLLM. Run `deepcode provider list` to see which are ready.

For a different provider, choose **Custom** and select the API your endpoint
supports (OpenAI Chat Completions, OpenAI Responses or Anthropic Messages).
See [Explicit protocols and local services](#explicit-protocols-and-local-services)
for an example.

## Configure a connection

In Desktop or Web, open **Settings → Models**. Under **AI providers**, choose
**Add provider**. Fill in your provider and API key, then click **Save and check**.

![Model connections in DeepCode settings](https://raw.githubusercontent.com/HKUDS/DeepCode/main/assets/readme/settings-models.png)

In a terminal, create an OpenRouter connection named `my-openrouter`. Run
the following command on its own so you can enter the key at the prompt.

```console
deepcode provider set my-openrouter --template openrouter --api-key
```

After the command finishes, fetch the available model IDs and check that
your new connection appears in the list.

```console
deepcode provider models my-openrouter --refresh
deepcode provider list
```

Your key stays hidden as you type. If you keep
the key in an environment variable, use `--api-key-env NAME` instead, replacing
`NAME` with the variable's name. Your saved connections are available across
projects on this computer. DeepCode stores saved keys in
[`~/.deepcode/credentials.json`](security.md#where-your-data-lives).

Replace `MODEL_ID` with an exact ID in this connection's catalog:

```console
deepcode provider test my-openrouter --model MODEL_ID
```

This sends a short request to check that the model responds. Desktop/Web offer
the same check through **Save and verify model**.

For API Route, choose **API Route** in Desktop/Web or add a connection from the
terminal. It uses the OpenAI-compatible endpoint at
`https://global.api-route.com/v1`:

```console
deepcode provider set my-api-route --template api_route --api-key-env API_ROUTE_API_KEY
deepcode provider models my-api-route --refresh
deepcode provider test my-api-route --model MODEL_ID
```

Set `API_ROUTE_API_KEY` in your environment and replace `MODEL_ID` with an exact
ID returned by the catalog refresh. See the [API Route quickstart](https://www.api-route.com/docs/quickstart)
for key setup.

When trying a new model server, you can also check streaming and tool calls:

```console
deepcode provider test my-openrouter --model MODEL_ID --agent
```

This asks the model to use a small local test tool. It makes up to three
model requests and uses provider quota. No shell commands or file edits
are involved. A skipped check leaves that capability untested.

If a connection appears as ready but the test fails, check the model ID
and endpoint. A ready connection alone does not prove a model can respond.
See [connection troubleshooting](troubleshooting.md#the-wrong-model-is-selected-or-the-model-fails).

## Select a model, then switch future Turns

Use `/model` to open the TUI picker or specify both connection and model:

```text
/model my-openrouter MODEL_ID
```

At launch, use `deepcode --connection my-openrouter --model MODEL_ID` with your
workspace/trust options. Desktop/Web use the composer model picker. Configuring
or testing a connection does not select it for every Session.

You can switch models and keep the conversation. The new selection applies to
messages you send afterward; work already running or queued keeps the model it
started with.

## Explicit protocols and local services

If you use a local server or custom gateway, set its address and API protocol.
Choose `openai_chat`, `openai_responses`, or `anthropic_messages` to match the
API your server provides. For standard providers, the template's `auto` setting
usually handles this for you.

When you explicitly select `openai_responses`, your server must support the
Responses API; DeepCode will keep using that protocol if a request fails.

For a local OpenAI Chat-compatible service without authentication, replace
`LOCAL_MODEL_ID` and the example endpoint with your deployment's values:

```console
deepcode provider set local-vllm --template vllm --api-base http://127.0.0.1:8000/v1 --protocol openai_chat --auth none --catalog manual --model LOCAL_MODEL_ID
deepcode provider test local-vllm --model LOCAL_MODEL_ID --agent
```

Use `--auth none` only when that endpoint does not require authentication. For
an authenticated gateway, use `--auth api_key` with `--api-key` or
`--api-key-env`. For additional gateway settings or OpenRouter browser login,
see the [Provider configuration reference](../PROVIDER_CONNECTIONS.md).

### Amazon Bedrock

Bedrock's OpenAI-compatible endpoint is region-specific. Supply its
`/openai/v1` base URL and expose an Amazon Bedrock API key through the standard
`AWS_BEARER_TOKEN_BEDROCK` environment variable:

```console
deepcode provider set work-bedrock --template bedrock \
  --api-base https://bedrock-runtime.us-east-1.amazonaws.com/openai/v1 \
  --api-key-env AWS_BEARER_TOKEN_BEDROCK
deepcode provider models work-bedrock --refresh
deepcode provider test work-bedrock --model us.anthropic.claude-sonnet-4-6
```

Replace `us-east-1` with the Region that serves your account and choose a model
ID returned by the refresh command. Bedrock may return an in-Region ID such as
`anthropic.claude-sonnet-4-6`, a geography-scoped ID such as
`us.anthropic.claude-sonnet-4-6` or `eu.anthropic.claude-sonnet-4-6`, or a
`global.` ID depending on model and Region.

This first integration sends the configured value as a bearer token through
Bedrock's OpenAI-compatible Chat Completions API. It does **not** implement AWS
SigV4 signing, IAM role/profile discovery, SSO, or the native Converse API.

## Declared models and capacities

If your server's model is missing from the list, add it manually. You can also
set its context window and output limit to match your deployment.

Open `~/.deepcode/deepcode_config.json` and add the following connection under
`providers.profiles`, keeping your other settings:

```json
{
  "local-vllm": {
    "template": "vllm",
    "apiBase": "http://127.0.0.1:8000/v1",
    "protocol": "openai_chat",
    "auth": "none",
    "modelCatalog": "manual",
    "manualModels": [
      {
        "id": "LOCAL_MODEL_ID",
        "contextWindow": 65536,
        "maxOutputTokens": 4096
      }
    ]
  }
}
```

Replace `LOCAL_MODEL_ID` with your server's model ID and the example limits
with those supported by your deployment. Use these settings to tell DeepCode
how much context and output the model can handle.

## Reasoning effort

For models that offer reasoning levels, use `/effort` to choose how much thinking
to request. For example, if your model supports `high`:

```text
/effort high
```

Use a level offered for the selected model; `/effort auto` leaves the choice to
the provider, and `/effort off` disables extended thinking where supported.
Choose from the levels shown for your model. Use `Ctrl+O` separately when you
want to change how much activity the TUI displays.

## Context window cap

To keep conversations within a smaller context budget, set a cap such as `64k`.
Use `auto` to return to the model's known window:

```text
/context 64k
/context auto
```

The first narrows the Session's context budget; the second follows the selected
model's known window. The cap must leave room for the generation limit and cannot
expand the model's declared/catalog window. Desktop/Web expose the same setting
in the model picker. A smaller budget can trigger compaction sooner.

## Usage and troubleshooting

After a response, the footer shows elapsed time and token usage when your
provider reports it. Check your provider's billing page for charges. If a model
fails to connect or use tools, follow [Troubleshooting](troubleshooting.md).
