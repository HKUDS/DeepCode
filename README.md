<div align="center">

<p align="center">
  <img src="assets/logo.svg" width="120" height="120" alt="DeepCode" />
</p>

<div align="center">
<a href="https://trendshift.io/repositories/14665?utm_source=repository-badge&amp;utm_medium=badge&amp;utm_campaign=badge-repository-14665" target="_blank" rel="noopener noreferrer"><img src="https://trendshift.io/api/badge/repositories/14665" alt="HKUDS%2FDeepCode | Trendshift" width="250" height="55"/></a>
<a href="https://trendshift.io/repositories/14665?utm_source=trendshift-badge&amp;utm_medium=badge&amp;utm_campaign=badge-trendshift-14665" target="_blank" rel="noopener noreferrer"><img src="https://trendshift.io/api/badge/trendshift/repositories/14665/daily?language=Python" alt="HKUDS%2FDeepCode | Trendshift" width="250" height="55"/></a>
</div>

<a id="deepcode-open-agentic-coding"></a>

# DeepCode: Open Agentic&nbsp;Coding

An open-source coding agent that edits code, runs tests and resumes interrupted tasks.

<p align="center">
  <a href="#quick-start"><img alt="Quick Start — Get Started Now" src="https://img.shields.io/badge/Quick%20Start-Get%20Started%20Now-00d9ff?style=for-the-badge&logo=rocket&logoColor=white&labelColor=1a1a2e"></a>
  <a href="https://hkuds.github.io/DeepCode/" target="_blank"><img alt="Website — hkuds.github.io/DeepCode" src="https://img.shields.io/badge/Website-hkuds.github.io%2FDeepCode%20%E2%86%97-06B6D4?style=for-the-badge&labelColor=0B1116"></a>
  <a href="https://arxiv.org/abs/2512.07921"><img alt="Paper — arXiv" src="https://img.shields.io/badge/Paper-arXiv-orange?style=for-the-badge&logo=arxiv&logoColor=white&labelColor=1a1a2e"></a>
</p>

<p align="center">
  <a href="README.md"><img alt="English" src="https://img.shields.io/badge/English-00d4ff?style=for-the-badge&logo=readme&logoColor=white&labelColor=1a1a2e"></a>
  <a href="README_ZH.md"><img alt="中文" src="https://img.shields.io/badge/中文-00d4ff?style=for-the-badge&logo=readme&logoColor=white&labelColor=1a1a2e"></a>
</p>

<p align="center">
  <a href="https://github.com/HKUDS/DeepCode/stargazers"><img alt="GitHub stars" src="https://img.shields.io/github/stars/HKUDS/DeepCode?style=flat-square&logo=github&color=00d9ff&labelColor=1a1a2e"></a>
  <img alt="Python 3.12+" src="https://img.shields.io/badge/Python-3.12%2B-4ecdc4?style=flat-square&logo=python&logoColor=white&labelColor=1a1a2e">
  <a href="https://github.com/HKUDS/.github/blob/main/profile/README.md"><img alt="Feishu group" src="https://img.shields.io/badge/Feishu-Group-E9DBFC?style=flat-square&logo=feishu&logoColor=white"></a>
  <a href="https://github.com/HKUDS/.github/blob/main/profile/README.md"><img alt="WeChat group" src="https://img.shields.io/badge/WeChat-Group-C5EAB4?style=flat-square&logo=wechat&logoColor=white"></a>
  <!-- <a href="https://pypi.org/project/deepcode-hku/"><img src="https://img.shields.io/pypi/v/deepcode-hku.svg?style=for-the-badge&logo=pypi&logoColor=white&labelColor=1a1a2e&color=ff6b6b"></a> -->
</p>

[![Watch DeepCode 2.5 on YouTube — Expanding the Boundaries of Creation (1:34)](assets/readme/deepcode-2.5.jpg)](https://youtu.be/TQ77G5EGuGs)

</div>

<a id="whats-new"></a>

## 📰 News

- **2027-01-02** 🛡️ **DeepCode v2.5.1 — security fixes, a new look, plugins and pictures**
  - **Please update.** This version fixes several security problems, some of them serious. Run `uv tool upgrade deepcode-hku`, or `pip install -U deepcode-hku` if you use pip, then `deepcode service restart`.
  - **Everything since v2.5.0.** The new look, plugins made for Claude Code and Codex, going back to before a message, web access behind a proxy, pictures, and eleven fixes by contributors.
  - **No way back without a snapshot.** An older DeepCode cannot open the updated database. [Make a snapshot first](docs/UPGRADE_AND_RESTORE.md) if you may want to return.

- **2027-01-01** 🌐 **Web access behind a proxy, pictures and plugin commands**
  - **Search and pages work behind a proxy app.** DeepCode refused the stand-in addresses that many proxy apps give out, so web search and every page failed. It now finds the real address, and follows your proxy settings. Search needs no key.
  - **The model can look at pictures.** Ask about a PNG, JPEG, GIF or WebP file in the project, or attach one. A model that takes no pictures says so instead of guessing, and on OpenRouter the model picker marks those that do.
  - **Plugin commands.** Start a command of a Claude Code or Codex plugin with `/plugin:command`. Your access setting applies to what it does. ([Plugins](docs/LOCAL_PLUGINS.md))
  - **Changed MCP servers wait for you.** When an update of a trusted project adds or changes an MCP server, it stays off until you have seen what it runs and turned it on. ([Security](docs/guide/security.md))

- **2026-12-31** ⏪ **Go back, work side by side, and a companion**
  - **Go back to before a message.** Choose **↶** beside a message you sent, or enter `/rewind`. The conversation and the files changed since then go back, and your text returns to the message box. You pick the files first, and until you send anything else, **Undo** reverses it. ([How it works](docs/guide/sessions.md#go-back-to-before-a-message))
  - **Two Sessions side by side.** In the browser, drag a Session to the right half of the page, or open it in its own window. A dot marks the ones that finished while you were elsewhere.
  - **A companion that helps.** A lanternfish shows how your Sessions are doing and lets you answer an approval without opening its Session. Have DeepCode draw your own, or bring a pet made for Codex. ([Companion and windows](docs/guide/make-it-yours.md))

<details>
<summary>Earlier news</summary>

- **2026-12-30** 🧩 **Plugins made for Claude Code and Codex** — Search both catalogs in **Extensions → Plugins**, or paste a GitHub address. Before you install, DeepCode shows the Skills inside and every command the plugin's MCP servers would run. Keys for MCP servers can now be typed on the page, and the server is tested as soon as you save them. DeepCode uses a plugin's Skills and MCP servers, not its commands, agents or hooks. ([Plugins](docs/LOCAL_PLUGINS.md))

- **2026-12-29** 🎨 **A new look for Desktop and Web** — Quiet light and dark themes, with one blue from the logo. Approvals ask a plain question and show the change or the command itself. Each step takes one line, Skills, plugins and MCP share one page, and it all fits in a narrow window.

- **2026-12-28** ⏳ **Scripts that no longer hang** — In Ask mode, `deepcode loop` run from a script stopped at the first step that needed your approval and waited forever. It now denies that step, tells you so and carries on with the Goal. ([#445](https://github.com/HKUDS/DeepCode/pull/445))

- **2026-12-27** 📏 **The real context size of your vLLM server** — DeepCode did not read the size vLLM reports and assumed a much larger one, so a long Session could run past the limit. When it gets the model list from your server, it now uses the size given there. ([#446](https://github.com/HKUDS/DeepCode/pull/446))

- **2026-12-26** 📄 **Edits that leave line endings alone** — On macOS and Linux, changing one line of a file with Windows line endings rewrote every other line too, so the whole file showed up in the diff. Now only the lines you asked to change are different. ([#442](https://github.com/HKUDS/DeepCode/pull/442))

- **2026-12-25** 🎯 **No guessing which line to edit** — When the text to replace was in a file twice, DeepCode could pick one of them on its own and lose its indentation. It now asks the model for more surrounding text, so the edit lands in the right place. ([#441](https://github.com/HKUDS/DeepCode/pull/441))

- **2026-12-24** 🔑 **Claude works on a fresh install again** — A new install gets version 2 of the `anthropic` package, which rejected the way DeepCode passed your API key, so every request to Claude failed before it was sent. DeepCode now passes only the key, and requests go out as before. ([#443](https://github.com/HKUDS/DeepCode/pull/443))

- **2026-12-23** 🧩 **Skills reach Claude on OpenRouter** — With a Claude model on OpenRouter, Requesty or Opper, the Skill you picked could be left out of the request. DeepCode now sends it along with your message. ([#415](https://github.com/HKUDS/DeepCode/pull/415))

- **2026-12-22** ✂️ **Edits that do not swallow a line** — When the model asked to replace two lines that had another line between them, DeepCode could delete that line without a word. It now refuses the edit, so the model has to read the file again. ([#407](https://github.com/HKUDS/DeepCode/pull/407))

- **2026-12-21** 🔧 **Tool calls that keep their arguments** — Some services that use the OpenAI Responses API send a tool's arguments only while streaming. DeepCode now matches them to the right call, so the tool no longer runs with empty arguments. ([#406](https://github.com/HKUDS/DeepCode/pull/406))

- **2026-12-20** 🧹 **Cleaner resumed Sessions** — When you resume a Session, DeepCode's internal reminders no longer show up as messages you sent. ([#418](https://github.com/HKUDS/DeepCode/pull/418))

- **2026-12-19** 🔎 **Faster search around locked folders** — When some folders cannot be opened, `grep` keeps using ripgrep instead of a slow scan that ignored `.gitignore`. ([#419](https://github.com/HKUDS/DeepCode/pull/419))

- **2026-12-18** 🧠 **Claude reasoning across tool calls** — DeepCode now sends Claude's encrypted reasoning back with the next request. Leaving it out could make the request after a tool call fail with a 400 error. ([#413](https://github.com/HKUDS/DeepCode/pull/413))

- **2026-12-17** 🎬 **[DeepCode 2.5 on YouTube](https://youtu.be/TQ77G5EGuGs)** — Follow three projects from prompt to working app. Explore a castle in 3D, find a planet’s signal in Kepler data and turn a sketch into a simulated drawing machine.

- **2026-12-16** 🧭 **Website and documentation refresh** — The [DeepCode website](https://hkuds.github.io/DeepCode/) now supports English and Chinese. The [English](docs/guide/getting-started.md) and [Chinese](docs/guide/zh.md) guides walk you through installation, model setup and your first coding task.

- **2026-12-15** 📬 **DeepCode v2.5.0 — Feishu approvals and tool permissions**
  - **Approve from your phone.** A [community package](docs/integrations/FEISHU_APPROVALS.md) forwards tool requests to Feishu as interactive cards.
  - **Control which tools can run.** [Agent presets](docs/guide/configuration.md#agent-presets) that exclude `bash` now also exclude `code`, `bash_output` and `bash_kill`.

- **2026-12-14** 🗃️ **Memory categories and workflow previews** — Tag notes by kind, [preview the order of workflow steps](docs/guide/goals-and-headless.md#preview-workflow-files) without running them, or enable step-by-step prompts.

- **2026-12-10** 🛂 **Project permissions and MCP changes** — Project settings can only tighten permissions. DeepCode warns you when an MCP server changes its tool definitions.

- **2026-12-05** 🔭 **Search and CLI tools** — Search the web, edit notebooks, run commands in the background and use richer `grep` options. The CLI also supports session search and approvals.

- **2026-12-03** 🧪 **Policy tests** — Command policy files that test their own rules, and sub-agents kept to their parent's tools

- **2026-12-01** ⌨️ **Desktop typing** — A Desktop composer that no longer measures itself on every keystroke

- **2026-11-29** 🪪 **MCP fingerprints** — MCP tool schemas are fingerprinted, and hook output can no longer flood the context

- **2026-11-26** ⏳ **Slow model calls no longer abort Paper2Code**

- **2026-11-23** 🩺 **Connection checks** — `deepcode mcp test --all`, clearer guidance when a command is blocked, and a leaner Python package

- **2026-11-17** 🧵 **Conversation continuity** — Your own words survive compaction, a malformed tool call no longer stalls a session, links to protected files are caught, and new README figures

- **2026-11-16** 🏷️ **DeepCode v2.4.0** — With community fixes, GPT-5 and o-series models work with the default settings, `file:` URLs are checked against protected paths, and memory tidy-up keeps every topic link

- **2026-11-02** 🎯 **Goal verification** — DeepCode runs confirmed checks and supports independent review, time limits and automatic stops.

- **2026-10-31** 📖 **Long task readability** — Long tasks read better on the Web, a calmer Web and Desktop interface, and a terminal UI that wraps Chinese text

- **2026-10-29** 🗂️ **Context and files** — Lighter compaction, checked Goal completion, folder browsing on the Web, and clearer approvals

- **2026-10-28** 🚦 **Tool permissions** — Agent presets that remove tools, file tools that ask before writing hooks, and unpinned MCP packages flagged

- **2026-10-21** 🔕 **A quiet Windows service, a separate code font, and community fixes**

- **2026-10-14** 🌏 **Chinese localization** — Sessions that keep their history, a tighter sandbox, and the Desktop and Web apps in Chinese

- **2026-10-13** 🌊 **Streaming and sign-in** — Smoother streaming, a self-managing background service, and safer Web sign-in

- **2026-10-12** 📑 **DeepCode v2.3.1** — Markdown answers in the TUI, a Windows service that stays up, `/compact` for coding sessions, and community fixes

- **2026-10-10** ✍️ **Terminal drafts** — The terminal shows each answer once, preserves drafts across keystrokes and waits for the right time to run `/compact`.

- **2026-09-28** 🎙️ **DeepCode v2.3.0** — voice dictation, Opper and Bedrock, Desktop polish, and opt-in hardening

- **2026-09-09** 🛰️ **TUI, Desktop, and Web share one local background service**

- **2026-09-06** 🗜️ **DeepCode v2.2.0** — Session context-window caps, compaction that leaves a memory, and a fully localized Desktop

- **2026-09-03** 🏁 **Desktop catalog** — A fix for a catalog race, an honest command screen, GLM-5.2, and two dependency bumps

- **2026-08-28** 🗝️ **Plugin credentials** — Community fixes add plugin credential warnings and expand Chinese language support in Desktop.

- **2026-08-25** 🚧 **Command executors close two bypasses**

- **2026-08-23** 🤝 **Five repaired contributions land together**

- **2026-08-19** 🪟 **Sessions that survive resume, compaction, and a second window**

- **2026-08-18** 🎭 **Steadier context handling in the runtime, and the TUI gets a face**

- **2026-08-17** 🔎 **Fixes from a review pass over the new settings and TUI work**

- **2026-08-16** 🎛️ **The TUI answers every bare command with a selector**

- **2026-08-15** ⚙️ **Model settings** — A new settings dialog supports declared models and safer configuration.

- **2026-08-14** 🪢 **Subagent runtime, compaction, and one-way persistence**

- **2026-08-13** 🎨 **Desktop typography, themes, and native controls**

- **2026-08-12** 🗄️ **MCP catalog** — Reviewed upstream core Skills, a managed MCP catalog, OAuth, and real connection checks

- **2026-08-10** 📦 **Generic MCP runtime and portable local Plugins**

- **2026-08-09** 📜 **Skills now have a real runtime contract**

- **2026-08-07** 💭 **Thinking controls, more providers, and a Desktop you can tune**

- **2026-08-04** 🧳 **Skills that work wherever you do**

- **2026-08-03** 🎉 **DeepCode v2.0 is here**

- **2026-07-31** ⚓ **One execution model across CLI and Desktop**

- **2026-07-21** 📌 **Durable Goals and safe Session lifecycle**

- **2026-07-20** 🎚️ **Session-level model control and shared Skills**

- **2026-07-17** ⏪ **Durable Session navigation and replay**

- **2026-07-10** 🔀 **Loop Engineering and parallel agents**

- **2026-07-08** 💾 **General coding agent, durable Sessions, and memory**

- **2026-07-04** 🧱 **Agent Harness foundation**

- Earlier history: [legacy README](docs/archive/README_LEGACY_2026-07-20.md)

</details>

[Full changelog](CHANGELOG.md)

<a id="what-deep-means-in-deepcode"></a>

## Why DeepCode

Give DeepCode a **Goal** when a change takes more than one turn. For example,
ask it to make an inventory module match a specification and add a test for every rule.

1. **Check the result.** Confirm the checks you want to run. When the agent
   reports completion, DeepCode runs them and sends failures back for another
   attempt. An optional independent reviewer checks the evidence for each requirement.
2. **Keep the task on track.** Your original instructions survive context
   compaction. Set a time or token budget, revise the Goal or pause it. DeepCode
   stops if work stalls or repeats.
3. **Continue in another client.** Start in the terminal and review the diff
   in your browser. The local service keeps the session, approvals and checklist.
   After a service restart, resume a paused Goal with `/goal resume`.

In a separate inventory task, DeepCode fixed two bugs and added tests. [See how an independent reviewer checked each rule against the results](https://raw.githubusercontent.com/HKUDS/DeepCode/main/assets/readme/web-ui.png).

### Architecture and the four meanings of “Deep”

<p align="center">
  <img src="https://raw.githubusercontent.com/HKUDS/DeepCode/main/assets/readme/overview.png" alt="The DeepCode framework: the TUI, Desktop, Web and scripts talk to one local service. Highlighted is what DeepCode adds: completion verified by checks DeepCode runs and an optional independent reviewer, context that keeps your words with automatic stops, and Goals kept across restarts. Self-evolution is planned." width="1080" />
</p>

| Area | What DeepCode does |
|---|---|
| **Deep Context** | Reads project structure, instructions, Skills, session history and memory. |
| **Deep Execution** | Searches files, applies patches and runs commands while you follow the work. |
| **Deep Verification** | Checks tests, builds, diagnostics, diffs and artifacts against the task. |
| **Deep Continuity** | Keeps decisions, tool calls and evidence across clients, directories and model switches. |

Learning new Skills and memory from verified runs is planned. It has not shipped.

<a id="requirements-and-platforms"></a>

## Quick start

On macOS, Linux or Windows, start with [uv](https://docs.astral.sh/uv/),
Git and a model that supports tool calls. Linux needs `bubblewrap` for the
command sandbox. See [platform requirements](docs/guide/getting-started.md#requirements).

**1. Install and initialize DeepCode.**

```console
uv tool install --python 3.12 deepcode-hku
deepcode init
```

Initialization creates `~/.deepcode` and sets access to **Ask**. If your terminal
cannot find `deepcode`, run `uv tool update-shell` and reopen it.

<a id="models-and-providers"></a>

**2. Connect a model.** This example uses OpenRouter. You can also use a
[local model or another provider](docs/guide/models.md).

```console
deepcode provider set my-openrouter --template openrouter --api-key
deepcode provider models my-openrouter --refresh
```

Enter your API key at the hidden prompt. Replace `MODEL_ID` below with a full
ID from the list. In Web or Desktop you can also use **Settings → Models**.

**3. Test the connection and open a project you trust.**

```console
deepcode provider test my-openrouter --model MODEL_ID
cd /path/to/your-project
deepcode --trust --connection my-openrouter --model MODEL_ID
```

Trust is remembered per project. Next time, run `deepcode` in the project
directory. Use `/model` to switch models. Try this first request.

```text
Explain how this project is organized and how to run its tests.
Do not change any files yet.
```

[User guide](docs/guide/README.md) · [Your first coding task](docs/guide/getting-started.md) · [Troubleshooting](docs/guide/troubleshooting.md)

<a id="choosing-a-client"></a>
<a id="desktop"></a>
<a id="the-background-service"></a>

## Core features

### Choose a client

All four share projects, sessions, models, Skills, permissions, Goals and automations.

| Client | Command | When to use it |
|---|---|---|
| [Terminal](docs/guide/the-tui.md) | `deepcode` | Work in the current repository. |
| [Web](docs/WEB_CLIENT.md) | `deepcode web` | Review files, diffs, tests and Goals in a browser. |
| [Desktop](desktop/README.md#run-from-source) | `deepcode desktop` | Use the native workbench. Build from source first. |
| [Scripts and CI](docs/HEADLESS_AND_AUTOMATION.md) | `deepcode exec "<task>"` | Run one turn, or use `deepcode loop "<goal>"` for a longer task. |

The [local service](docs/SERVICE_RUNTIME.md) starts on demand. Accepted work
continues when you close a client, provided the computer stays awake.
Pending approvals wait for you.

<a id="documentation"></a>

### Work with your repository

- **Long tasks.** Use `/goal` in the terminal or the Goal panel in Web and
  Desktop. [Confirm checks](docs/guide/goals-and-headless.md#check-completion-claims),
  [schedule recurring work](docs/guide/goals-and-headless.md#persistent-interval-automations)
  or [resume and compact sessions](docs/guide/sessions.md).
- **Project knowledge.** Set conventions in `AGENTS.md` or `CLAUDE.md`.
  Reuse [Skills and memory](docs/guide/skills-and-memory.md) across tasks.
  Eight bundled Skills include a Skill creator.
- **Tools and agents.** Connect [MCP servers](docs/integrations/MCP.md),
  install [plugins](docs/LOCAL_PLUGINS.md), including those made for Claude Code
  and Codex, and use [agent presets](docs/guide/configuration.md#agent-presets)
  to limit tools. Sub-agents can work in separate Git worktrees.
- **Models and input.** Choose from 14 [provider templates](docs/guide/models.md),
  a custom endpoint or a local model. Adjust reasoning per session or
  [dictate prompts](docs/guide/dictation.md) in Web and Desktop.

### Security and data

**Ask** requests approval for edits and commands and runs shell commands in a
sandbox. **Read only** blocks changes. **Full access** removes approvals and
the sandbox. Review repository hooks before approving them.

DeepCode stores sessions locally and sends no product analytics. Your chosen
model endpoint receives prompts and tool results, which can include source
code and command output. Use a local model for local inference.

[Security and data](docs/guide/security.md) · [Backups and upgrades](docs/UPGRADE_AND_RESTORE.md) · [All guides](docs/guide/README.md)

<a id="research-origin"></a>
<a id="live-demonstrations"></a>

## Research

DeepCode began with **Paper2Code**, a multi-agent workflow that turns papers
and technical documents into code. In Desktop or Web, open a project and
enter `/paper` to try it.

The [original study](https://arxiv.org/abs/2512.07921) reported **75.9%** on
the human-expert subset of [PaperBench](https://openai.com/index/paperbench/),
compared with the best reported human baseline of **72.4%**.

[Paper2Code guide](docs/paper2code.md) · [Benchmark results](docs/paper2code.md#research-results) · [Three early demos](docs/paper2code.md#earlier-demonstrations)

### PaperBench results

<p align="center">
  <img src="https://raw.githubusercontent.com/HKUDS/DeepCode/main/assets/result_main02.jpg" alt="DeepCode PaperBench results" width="920" />
</p>

<a id="contributing"></a>
<a id="support"></a>

## Community

[Report an issue](https://github.com/HKUDS/DeepCode/issues) · [Contribute](CONTRIBUTING.md) · [Report a vulnerability privately](SECURITY.md) · [Feishu and WeChat](https://github.com/HKUDS/.github/blob/main/profile/README.md)

People who starred DeepCode list these affiliations on their public GitHub profiles.

<p align="center">
  <a href="https://github.com/HKUDS/DeepCode/blob/main/assets/readme/stargazer-orgs.png"><img src="https://raw.githubusercontent.com/HKUDS/DeepCode/main/assets/readme/stargazer-orgs.png" width="900" alt="DeepCode was starred by people affiliated with the companies, universities and research institutes shown here." /></a>
</p>

<a id="contributors"></a>

### Contributors and acknowledgments

Thank you to everyone who reported an issue, joined a discussion or opened a
pull request. The [full contributor list](CONTRIBUTORS.md) includes pull
requests from before the v2.0 rebuild that may be missing from the graph.

<p align="center">
  <a href="https://github.com/HKUDS/DeepCode/graphs/contributors">
    <img src="https://contrib.rocks/image?repo=HKUDS/DeepCode&max=999" alt="DeepCode contributors" />
  </a>
</p>

### Star history

<p align="center">
  <a href="https://star-history.com/#HKUDS/DeepCode&Date">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/svg?repos=HKUDS/DeepCode&type=Date&theme=dark" />
      <source media="(prefers-color-scheme: light)" srcset="https://api.star-history.com/svg?repos=HKUDS/DeepCode&type=Date" />
      <img src="https://api.star-history.com/svg?repos=HKUDS/DeepCode&type=Date" alt="DeepCode Star History chart" width="900" />
    </picture>
  </a>
</p>

<div align="center">

<p>
  <a href="#quick-start"><img src="https://img.shields.io/badge/🚀_Get_Started-00d4ff?style=for-the-badge&logo=rocket&logoColor=white" alt="Get started" /></a>
  <a href="https://github.com/HKUDS/DeepCode"><img src="https://img.shields.io/badge/🏛️_View_on_GitHub-00d4ff?style=for-the-badge&logo=github&logoColor=white" alt="View DeepCode on GitHub" /></a>
  <a href="https://github.com/HKUDS/DeepCode/stargazers"><img src="https://img.shields.io/badge/⭐_Star_Project-00d4ff?style=for-the-badge&logo=star&logoColor=white" alt="Star DeepCode" /></a>
</p>

</div>

<a id="citation"></a>
<a id="license"></a>

## Citation and license

### Cite DeepCode (BibTeX)

```bibtex
@misc{li2025deepcodeopenagenticcoding,
  title         = {DeepCode: Open Agentic Coding},
  author        = {Zongwei Li and Zhonghang Li and Zirui Guo and Xubin Ren and Chao Huang},
  year          = {2025},
  eprint        = {2512.07921},
  archivePrefix = {arXiv},
  primaryClass  = {cs.SE},
  url           = {https://arxiv.org/abs/2512.07921}
}
```

<div align="center">

<a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-4ecdc4?style=for-the-badge&logo=opensourceinitiative&logoColor=white" alt="MIT License" /></a>

DeepCode is available under the [MIT License](LICENSE).<br/>
Copyright © 2025 Data Intelligence Lab at The University of Hong Kong.

</div>
