# Your first coding task

You will create a Python function, check it with three tests and reopen the
conversation. Use a new folder so you can inspect every file DeepCode creates.

Choose **Terminal** or **Web** and follow that path throughout. Desktop uses
the Web steps after you [build the native app](../../desktop/README.md#run-from-source).
Already connected a model? [Open the project](#3--open-a-project-folder).

## Requirements

- **Computer.** macOS, Linux or Windows. On Linux, install bubblewrap
  (`bwrap`) for the command sandbox. Web needs a current browser on the same machine.
- **Tools.** Install [uv](https://docs.astral.sh/uv/) and Git. The app requires
  Python 3.12 or later. CI covers 3.12, 3.13 and 3.14. For the exercise, check
  that `python --version` works in your terminal. If your command is `python3`
  or `py -3`, use it in the prompt and tests below.
- **Model.** Choose a model with tool support. The example uses an OpenRouter
  key. Model tests and conversations can incur provider charges. You can also
  [connect a local server](models.md#explicit-protocols-and-local-services).

Only Desktop needs Node.js 22+, stable Rust and the
[Tauri 2 prerequisites](https://v2.tauri.app/start/prerequisites/).

## 1 · Install DeepCode

On Windows you can install uv with `winget install --id astral-sh.uv --exact`.
In a terminal, install the tool and initialize your settings.

```console
uv tool install --python 3.12 deepcode-hku
deepcode init
deepcode --version
```

Look for a version number. If the shell cannot find `deepcode`, run
`uv tool update-shell`, reopen the terminal and retry the last two commands.
Initialization creates `~/.deepcode/deepcode_config.json` with **Ask** access.
You still need to connect a model.

## 2 · Connect a model

### Terminal

Run this command on its own. Enter your key at the hidden prompt.

```console
deepcode provider set my-openrouter --template openrouter --api-key
```

List the models available to this connection.

```console
deepcode provider models my-openrouter --refresh
```

Replace `MODEL_ID` with a complete ID from the list, including the provider
prefix if shown. Use that same ID throughout the exercise.

```console
deepcode provider test my-openrouter --model MODEL_ID
```

Look for a successful response. If the model can chat but cannot use tools,
[check tool support](models.md#configure-a-connection) before continuing.

### Web or Desktop

1. Run `deepcode web` in your terminal, or open your Desktop build.
2. Open **Settings → Models**. Under **AI providers**, choose **Add provider**,
   select OpenRouter and enter your key.
3. Choose **Save and check**. Under **Agent model**, select the connection
   and a model, then choose **Save and verify model**.

If you set up a connection in the terminal, you can select it here too.
See the [settings screenshot and other providers](models.md).

## 3 · Open a project folder

Create an empty folder. Pick another name if `deepcode-demo` already exists.

```console
mkdir deepcode-demo
cd deepcode-demo
```

**Terminal.** From that folder, run the command below with your model ID.

```console
deepcode --trust --connection my-openrouter --model MODEL_ID
```

**Web or Desktop.** Add the new folder as a project, confirm trust and
choose **New Session**. Check the connection and model beside the message box.
In the terminal, `/model` opens the same choice.

> Trust is stored per project and also approves its current hook declarations.
> Before trusting an existing repository, review its hooks with
> `deepcode hooks status`. [How trust works](security.md#project-trust)

## 4 · Ask DeepCode to write the function

Paste the following into the DeepCode conversation, not the shell.

```text
Create greeting.py with a greet(name) function. Strip surrounding whitespace
and return "Hello, <name>!". Raise ValueError if the stripped name is empty.
Create test_greeting.py using Python's standard-library unittest to cover a
normal name, surrounding whitespace, and an empty name. Use no external
dependencies. Run python -m unittest discover -v and summarize the changes
and test results.
```

Review each proposed change or command. The terminal offers three responses.
Web and Desktop show the same choices as buttons.

| Key | Effect |
|---|---|
| `y` | Allow this action once. |
| `a` | Allow the scope named on the card for this session, such as the same command or edits within the workspace. |
| `n` | Deny this action. |

You can clarify a requirement while DeepCode works. To interrupt the current
turn, press `Esc` at an empty terminal prompt or use the stop button.

## 5 · Review the code and run the tests

Open `greeting.py` and `test_greeting.py`. Check that `greet(" Ada ")` returns
`"Hello, Ada!"` and that the tests expect a `ValueError` for an empty name.

In a second terminal, enter the same demo folder and run the tests yourself.

```console
python -m unittest discover -v
```

Look for the three cases and a final `OK`. If you see **Ran 0 tests**, check
the folder and the test filename. If a test fails, paste the failure into
the conversation and ask DeepCode to fix it.

Try a follow-up that tests a boundary case.

```text
Add a test for a name containing only spaces. Run the tests again and fix
anything needed so that this also raises ValueError.
```

## 6 · Come back to the conversation

In the terminal UI, name this session.

```text
/rename Greeting exercise
```

Use `/exit` or `Ctrl+D` to close the client. Run `deepcode` again in the
same folder, enter `/resume` and choose **Greeting exercise**. If you know
the session ID, you can also run `deepcode --resume SESSION_ID`.

In Web or Desktop, choose the conversation under the project. You should
see the same messages and test results. Closing a client leaves accepted
work running in the local service. Use `/stop` or the stop button to stop
a turn. Pause an active Goal separately with `/goal pause`.

## Try next

- [Continue the exercise as a Goal](goals-and-headless.md) and set a check.
- [Explore the terminal](the-tui.md) to attach files, load Skills and queue tasks.
- [Manage conversations](sessions.md) and recover work after a disconnect.
- [Add project instructions](skills-and-memory.md) to share conventions.
- [Troubleshoot](troubleshooting.md) if the client or model stops responding.
