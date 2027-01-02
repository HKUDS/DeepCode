<div align="center">

<p align="center">
  <img src="assets/logo.svg" width="120" height="120" alt="DeepCode" />
</p>

<div align="center">
<a href="https://trendshift.io/repositories/14665?utm_source=repository-badge&amp;utm_medium=badge&amp;utm_campaign=badge-repository-14665" target="_blank" rel="noopener noreferrer"><img src="https://trendshift.io/api/badge/repositories/14665" alt="HKUDS%2FDeepCode | Trendshift" width="250" height="55"/></a>
<a href="https://trendshift.io/repositories/14665?utm_source=trendshift-badge&amp;utm_medium=badge&amp;utm_campaign=badge-trendshift-14665" target="_blank" rel="noopener noreferrer"><img src="https://trendshift.io/api/badge/trendshift/repositories/14665/daily?language=Python" alt="HKUDS%2FDeepCode | Trendshift" width="250" height="55"/></a>
</div>

<a id="deepcode-开源智能体编程"></a>

# DeepCode 编程智能体

开源，支持本地和云端模型。<br>
在项目里改代码、跑测试，中断后也能继续。

<p align="center">
  <a href="#快速开始"><img alt="快速开始 — 立即开始" src="https://img.shields.io/badge/快速开始-立即开始-00d9ff?style=for-the-badge&logo=rocket&logoColor=white&labelColor=1a1a2e"></a>
  <a href="https://hkuds.github.io/DeepCode/" target="_blank"><img alt="官网 — hkuds.github.io/DeepCode" src="https://img.shields.io/badge/%E5%AE%98%E7%BD%91-hkuds.github.io%2FDeepCode%20%E2%86%97-06B6D4?style=for-the-badge&labelColor=0B1116"></a>
</p>

<p align="center">
  <a href="README.md"><img alt="English" src="https://img.shields.io/badge/English-00d4ff?style=for-the-badge&logo=readme&logoColor=white&labelColor=1a1a2e"></a>
  <a href="README_ZH.md"><img alt="中文" src="https://img.shields.io/badge/中文-00d4ff?style=for-the-badge&logo=readme&logoColor=white&labelColor=1a1a2e"></a>
</p>

<p align="center">
  <a href="https://github.com/HKUDS/DeepCode/stargazers"><img alt="GitHub stars" src="https://img.shields.io/github/stars/HKUDS/DeepCode?style=flat-square&logo=github&color=00d9ff&labelColor=1a1a2e"></a>
  <img alt="Python 3.12+" src="https://img.shields.io/badge/Python-3.12%2B-4ecdc4?style=flat-square&logo=python&logoColor=white&labelColor=1a1a2e">
  <a href="https://pypi.org/project/deepcode-hku/"><img alt="PyPI" src="https://img.shields.io/pypi/v/deepcode-hku.svg?style=flat-square&logo=pypi&logoColor=white&labelColor=1a1a2e&color=ff6b6b"></a>
  <a href="https://discord.gg/yF2MmDJyGJ"><img alt="Discord 社区" src="https://img.shields.io/badge/Discord-社区-7289da?style=flat-square&logo=discord&logoColor=white&labelColor=1a1a2e"></a>
  <a href="https://github.com/HKUDS/DeepCode/issues/11"><img alt="微信群组" src="https://img.shields.io/badge/微信-群组-07c160?style=flat-square&logo=wechat&logoColor=white&labelColor=1a1a2e"></a>
</p>

[![在 YouTube 观看 DeepCode 2.5 发布短片（1 分 34 秒，英文字幕）](assets/readme/deepcode-2.5.jpg)](https://youtu.be/TQ77G5EGuGs)

</div>

<a id="最近更新"></a>

## 📰 新闻

- **2027-01-02** 🛡️ **DeepCode v2.5.1 发布 · 安全修复、新界面、插件和看图片**
  - **请尽快更新。** 这一版修好了多个安全问题，其中有几个比较严重。运行 `uv tool upgrade deepcode-hku`；用 pip 安装的运行 `pip install -U deepcode-hku`。然后执行一次 `deepcode service restart`。
  - **v2.5.0 之后的改动都在里面。** 新界面、能装 Claude Code 和 Codex 的插件、退回到某句话之前、开着代理也能上网、能看图片，还有贡献者的 11 个修复。
  - **想留退路请先做快照。** 更新后的数据库，旧版 DeepCode 打不开。可能想退回旧版的话，[先做一份快照](docs/UPGRADE_AND_RESTORE.md)。

- **2027-01-01** 🌐 **开着代理也能上网、能看图片、插件命令能用**
  - **开着代理软件也能搜索和打开网页。** 很多代理软件会给网址一个临时的假地址，DeepCode 以前会拒绝，搜索和网页全都打不开。现在会查出真实地址，也会使用你设置的代理。搜索不用密钥。
  - **模型能看图片了。** 直接问项目里的 PNG、JPEG、GIF、WebP 图片，或者附加一张。看不了图片的模型会直说，不会乱猜；用 OpenRouter 时，模型选单会标出哪些能看图。
  - **插件里的命令能用了。** 用 `/插件名:命令名` 启动 Claude Code 或 Codex 插件里的命令，权限设置照常生效。([插件](docs/LOCAL_PLUGINS.md))
  - **MCP 服务器变了先等你点头。** 已信任的项目更新后，新加或改动的 MCP 服务器会先关着，你看清它要运行什么再打开。([安全说明](docs/guide/security.md))

- **2026-12-31** ⏪ **能退回、能并排，还多了一只宠物**
  - **退回到这句话之前。** 点你发过的话旁边的 **↶**，或输入 `/rewind`，对话和之后改过的文件会一起退回，那句话也会放回输入框，改一改就能重发。退回前先选文件；退错了，在发出新内容之前都能撤销。([用法](docs/guide/zh.md#退回到某句话之前))
  - **两个会话并排看。** 在浏览器里把会话拖到页面右半边就能并排，也可以单独开一个窗口。你不在时做完的会话会标上圆点。
  - **会帮忙的宠物。** 一只灯笼鱼会告诉你各个会话的进展，点开它就能处理审批，不用打开那个会话。可以让 DeepCode 给你画一只，也可以用给 Codex 做的宠物。([宠物与多窗口](docs/guide/zh.md#宠物与多窗口))

<details>
<summary>更早的新闻</summary>

- **2026-12-30** 🧩 **能装 Claude Code 和 Codex 的插件** — 在**扩展 → 插件**里搜索两家的插件目录，或直接粘贴 GitHub 地址。安装前会列出里面的技能，以及插件的 MCP 服务器会运行的每条命令。MCP 密钥现在可以直接在页面上填，保存后马上自动测试。插件里能用的是技能和 MCP 服务器，命令、子智能体和钩子不会用到。([插件](docs/LOCAL_PLUGINS.md))

- **2026-12-29** 🎨 **桌面端和网页端换新界面** — 浅色和深色两套主题都更素净，配一种取自标志的蓝色。审批时直接问你要不要做，并摆出具体改动或命令。每个步骤只占一行，技能、插件和 MCP 合到一页，窄窗口里也放得下。

- **2026-12-28** ⏳ **脚本里运行不再卡住** — 在 Ask 模式下，用脚本运行 `deepcode loop` 时，遇到第一个需要你批准的步骤就会停下，一直等下去。现在会拒绝这一步并告诉你，然后继续完成目标。([#445](https://github.com/HKUDS/DeepCode/pull/445))

- **2026-12-27** 📏 **按 vLLM 服务的实际上下文长度来用** — DeepCode 以前不读 vLLM 报告的上下文长度，会按大得多的数来估计，长会话可能因此超出上限。现在从服务读取模型列表时，会直接使用其中给出的长度。([#446](https://github.com/HKUDS/DeepCode/pull/446))

- **2026-12-26** 📄 **改一行就只动一行** — 在 macOS 和 Linux 上修改使用 Windows 换行符的文件时，哪怕只改一行，其他行的换行符也会被一起改掉，对比时整个文件都显示有改动。现在只有要改的那几行会变。([#442](https://github.com/HKUDS/DeepCode/pull/442))

- **2026-12-25** 🎯 **不再猜该改哪一行** — 要替换的内容在文件里出现两次时，DeepCode 可能会自己挑一处来改，还会弄丢那一行的缩进。现在会让模型多给一些上下文，改到正确的位置。([#441](https://github.com/HKUDS/DeepCode/pull/441))

- **2026-12-24** 🔑 **新安装也能正常使用 Claude** — 新安装会装上 2.x 版的 `anthropic` 包，它不接受 DeepCode 传入 API 密钥的方式，每次请求 Claude 都还没发出就失败了。现在 DeepCode 只传密钥本身，请求和以前一样发出。([#443](https://github.com/HKUDS/DeepCode/pull/443))

- **2026-12-23** 🧩 **OpenRouter 上的 Claude 也能收到 Skill** — 通过 OpenRouter、Requesty 或 Opper 使用 Claude 时，你选的 Skill 可能没有随请求发出。现在它会和你的消息一起发给模型。([#415](https://github.com/HKUDS/DeepCode/pull/415))

- **2026-12-22** ✂️ **改代码不再误删中间的行** — 模型要替换的两行之间如果还隔着一行，DeepCode 可能会把那一行悄悄删掉。现在会拒绝这次修改，让模型重新核对文件。([#407](https://github.com/HKUDS/DeepCode/pull/407))

- **2026-12-21** 🔧 **工具调用不再丢参数** — 有些使用 OpenAI Responses 接口的服务只在流式输出中发送工具参数。DeepCode 现在能把参数对应到正确的工具调用，工具不会再收到空参数。([#406](https://github.com/HKUDS/DeepCode/pull/406))

- **2026-12-20** 🧹 **恢复会话更干净** — 恢复会话时，DeepCode 的内部提醒不再显示成你发过的消息。([#418](https://github.com/HKUDS/DeepCode/pull/418))

- **2026-12-19** 🔎 **遇到打不开的文件夹，搜索依然很快** — 有文件夹打不开时，`grep` 继续使用 ripgrep，不再退回会忽略 `.gitignore` 的慢速扫描。([#419](https://github.com/HKUDS/DeepCode/pull/419))

- **2026-12-18** 🧠 **Claude 的思考内容跨工具调用保留** — DeepCode 现在会把 Claude 加密的思考内容随下一次请求发回。以前漏发时，工具调用后的下一次请求可能报 400 错误。([#413](https://github.com/HKUDS/DeepCode/pull/413))

- **2026-12-17** 🎬 **[DeepCode 2.5 发布短片上线](https://youtu.be/TQ77G5EGuGs)** — 从提出需求到实际操作，看 DeepCode 如何搭建三维古堡漫游应用、从开普勒数据中找出系外行星的信号，再让模拟绘图机画出手绘曲线。

- **2026-12-16** 🧭 **官网与文档改版** — [DeepCode 官网](https://hkuds.github.io/DeepCode/)新增中文首页。[中文指南](docs/guide/zh.md)和[英文教程](docs/guide/getting-started.md)带你安装 DeepCode、连接模型并完成第一个编程任务。

- **2026-12-15** 📬 **DeepCode v2.5.0 发布 · 飞书审批与工具权限**
  - **手机审批** — [社区集成](docs/integrations/FEISHU_APPROVALS.md)会把工具调用请求发送到飞书，你可以直接在卡片上审批。
  - **工具权限** — [智能体预设](docs/guide/configuration.md#agent-presets)禁用 `bash` 时，也会禁用 `code`、`bash_output` 和 `bash_kill`。

- **2026-12-14** 🗃️ **记忆分类与工作流预览** — 可以给记忆笔记分类，开启分步提示，还能[预览工作流的执行顺序](docs/guide/goals-and-headless.md#preview-workflow-files)，预览时不会运行任何步骤。

- **2026-12-10** 🛂 **项目权限与 MCP 变更提醒** — 项目配置只能收紧权限。MCP 服务器更改工具定义时，DeepCode 会提醒你。

- **2026-12-05** 🔭 **搜索与命令行工具** — 支持联网搜索、编辑 Notebook、在后台运行命令和更多 `grep` 选项。还可以在命令行搜索会话、处理审批。

- **2026-12-03** 🧪 **命令规则文件加载时自测规则，子智能体的工具不超出父级范围**

- **2026-12-01** ⌨️ **桌面端输入框不再每敲一个字就重新测量高度**

- **2026-11-29** 🪪 **记录 MCP 工具定义的指纹，Hook 输出不再撑满上下文**

- **2026-11-26** ⏳ **模型响应慢不再中断 Paper2Code**

- **2026-11-23** 🩺 **连接诊断** — `deepcode mcp test --all`、命令被拦下时提示更清楚、Python 包更精简

- **2026-11-17** 🧵 **长会话连续性** — 长会话压缩后保留你的原话、格式有误的工具调用不再卡住会话、识别通过链接指向受保护文件的命令、新的 README 框架图

- **2026-11-16** 🏷️ **DeepCode v2.4.0** — 社区修复后，GPT-5 与 o 系列模型在默认设置下可用、`file:` 链接按受保护路径检查、整理记忆不再丢主题链接

- **2026-11-02** 🎯 **目标验收** — DeepCode 自行运行你确认的检查，支持独立审查、时间上限和自动停止。

- **2026-10-31** 📖 **长任务阅读体验** — Web 端长任务更好读、Web 与 Desktop 界面更精致、终端界面中文按字换行

- **2026-10-29** 🗂️ **上下文与文件浏览** — 更轻的上下文压缩、Goal 完成前先检查、Web 端可浏览文件夹、审批更清楚

- **2026-10-28** 🚦 **工具权限** — Agent 预设可以去掉工具、文件工具写 hook 前先询问、标出没有固定版本的 MCP 包

- **2026-10-21** 🔕 **Windows 后台服务** — Windows 后台服务不再弹窗、代码可单独设字体，以及社区修复

- **2026-10-14** 🌏 **中文界面** — 会话保住历史、沙箱更严，Desktop 与 Web 有了中文界面

- **2026-10-13** 🌊 **流式输出更顺、后台服务自我管理、Web 登录更安全**

- **2026-10-12** 📑 **DeepCode v2.3.1** — TUI 边输出边渲染 Markdown、Windows 后台服务不再自行退出、`/compact` 能压缩写代码的会话，以及社区修复

- **2026-10-10** ✍️ **终端草稿** — 回答只显示一次，按键不丢草稿，`/compact` 不再提前执行。

- **2026-09-28** 🎙️ **DeepCode v2.3.0** — 语音输入、Opper 与 Bedrock、Desktop 细节打磨，以及可选的安全加固

- **2026-09-09** 🛰️ **TUI、Desktop 与 Web 共用一个本地后台**

- **2026-09-06** 🗜️ **DeepCode v2.2.0** — Session 上下文窗口上限、会留下记忆的压缩，以及完整本地化的 Desktop

- **2026-09-03** 🏁 **桌面端目录** — 修复目录竞态、改进命令筛查、GLM-5.2 与两项依赖升级

- **2026-08-28** 🗝️ **插件凭据警告与更完整的简体中文桌面界面**

- **2026-08-25** 🚧 **命令执行器堵上两个绕过**

- **2026-08-23** 🤝 **五个经修复的贡献一起落地**

- **2026-08-19** 🪟 **经得住恢复、压缩与第二个窗口的 Session**

- **2026-08-18** 🎭 **运行时的上下文处理更稳，TUI 有了面孔**

- **2026-08-17** 🔎 **对新设置与 TUI 工作的一轮审查修复**

- **2026-08-16** 🎛️ **TUI 对每个裸命令都给出选择器**

- **2026-08-15** ⚙️ **新的设置对话框、声明式模型与更安全的配置**

- **2026-08-14** 🪢 **子代理运行时、压缩与单向持久化**

- **2026-08-13** 🎨 **Desktop 的排版、主题与原生控件**

- **2026-08-12** 🗄️ **MCP 目录** — 经审查的上游核心 Skills、MCP 模板目录、OAuth 与真实连接测试

- **2026-08-10** 📦 **通用 MCP 运行时与可移植的本地 Plugins**

- **2026-08-09** 📜 **Skills 有了真正的运行时契约**

- **2026-08-07** 💭 **思考强度控制、更多模型服务商、可调的 Desktop**

- **2026-08-04** 🧳 **让 Skills 在每一种工作方式中保持一致**

- **2026-08-03** 🎉 **DeepCode v2.0 正式发布**

- **2026-07-31** ⚓ **CLI 与 Desktop 共用统一执行模型**

- **2026-07-21** 📌 **持久化 Goals 与安全的 Session 生命周期**

- **2026-07-20** 🎚️ **Session 级模型控制与共享 Skills**

- **2026-07-17** ⏪ **持久化 Session 导航与回放**

- **2026-07-10** 🔀 **Loop Engineering 与并行 Agent**

- **2026-07-08** 💾 **会话与记忆** — 通用 Coding Agent、持久化 Sessions 与记忆

- **2026-07-04** 🧱 **Agent Harness 基础**

- 更早的历史：[旧版 README](docs/archive/README_ZH_LEGACY_2026-07-20.md)

</details>

[完整更新记录](CHANGELOG_ZH.md)

<a id="deepcode-中的-deep"></a>

## 为什么选 DeepCode

遇到需要多轮修改的任务，可以给 DeepCode 设一个目标（Goal）。例如，让库存模块符合规格说明，并为每条规则补上测试。

1. **用检查结果验收。** 你先确认检查清单。智能体报告完成时，DeepCode 会运行检查，把失败结果交回智能体继续修复。你还可以开启独立审查，逐条核对证据。
2. **长任务也能随时调整。** 压缩上下文时保留你的原话。你可以设置时间或令牌预算、中途修改目标或暂停任务。任务停滞或反复执行相同操作时，DeepCode 会停下来。
3. **换个窗口接着做。** 在终端开始，在浏览器里查看改动。会话、审批和检查清单都保存在本地。服务重启后，用 `/goal resume` 恢复暂停的目标。

另一个库存项目中，DeepCode 修复了两个缺陷并补齐测试。[查看独立审查逐条核对需求和证据的验收报告](https://raw.githubusercontent.com/HKUDS/DeepCode/main/assets/readme/web-ui.zh.png)。

### 架构与 DeepCode 的四种“深度”

<p align="center">
  <img src="https://raw.githubusercontent.com/HKUDS/DeepCode/main/assets/readme/overview.png" alt="DeepCode 框架：TUI、桌面、网页和脚本连到同一个本地服务。高亮的是 DeepCode 新增的部分：由 DeepCode 亲自运行检查、可选独立审查来验证完成；保留你原话的上下文和自动停止；跨重启保留的 Goal。自进化在规划中。" width="1080" />
</p>

| 维度 | DeepCode 如何工作 |
|---|---|
| **Deep Context** | 结合项目结构、工程规则、技能、会话历史和记忆理解任务。 |
| **Deep Execution** | 搜索文件、应用补丁、运行命令，展示每一步的执行过程。 |
| **Deep Verification** | 用测试、构建、诊断、代码差异和任务产物核验结果。 |
| **Deep Continuity** | 保留决策、工具记录和证据，换目录、客户端或模型后仍可继续。 |

从已验证的任务中自动学习并生成记忆和技能的能力仍在规划中，尚未发布。

<a id="运行要求与支持平台"></a>

## 快速开始

支持 macOS、Linux 和 Windows。准备好 [uv](https://docs.astral.sh/uv/)、Git 和支持工具调用的模型。
Linux 的命令沙箱还需要 `bubblewrap`。详见[运行要求](docs/guide/zh.md#运行要求)。

**1. 安装并初始化 DeepCode**

```console
uv tool install --python 3.12 deepcode-hku
deepcode init
```

初始化会创建 `~/.deepcode`，默认权限为 **Ask**。如果终端找不到 `deepcode`，
运行 `uv tool update-shell` 后重新打开终端。

<a id="模型与服务商"></a>

**2. 连接模型**

下面以 OpenRouter 为例，也可以使用[本地模型或其他服务商](docs/guide/zh.md#模型连接)。

```console
deepcode provider set my-openrouter --template openrouter --api-key
deepcode provider models my-openrouter --refresh
```

根据提示输入密钥，输入时不会回显。从列表中选一个模型，把下文的 `MODEL_ID` 换成它的完整 ID。
使用网页端或桌面端时，也可以在 **设置 → 模型** 中完成配置。

**3. 测试连接，打开你信任的项目**

```console
deepcode provider test my-openrouter --model MODEL_ID
cd /path/to/your-project
deepcode --trust --connection my-openrouter --model MODEL_ID
```

每个项目只需信任一次。以后进入项目目录直接运行 `deepcode`，用 `/model` 切换模型。
可以先请它熟悉项目。

```text
请解释这个项目的目录结构，找出运行测试的命令。
先不要修改任何文件。
```

[中文使用指南](docs/guide/zh.md) · [第一个任务](docs/guide/zh.md#第一个任务) · [故障排查](docs/guide/troubleshooting.md)

## 核心功能

<a id="desktop"></a>
<a id="后台服务"></a>

### 选择客户端

四种入口共用项目、会话、模型、技能、权限、目标和自动化配置。

| 客户端 | 启动命令 | 适用场景 |
|---|---|---|
| [终端](docs/guide/the-tui.md) | `deepcode` | 在当前代码库里工作。 |
| [Web](docs/WEB_CLIENT.md) | `deepcode web` | 在浏览器里查看文件、代码差异、测试和目标。 |
| [Desktop](docs/guide/zh.md#桌面端源码安装) | `deepcode desktop` | 使用原生工作台，目前需从源码构建。 |
| [脚本与 CI](docs/HEADLESS_AND_AUTOMATION.md) | `deepcode exec "<task>"` | 执行单次任务，持续任务用 `deepcode loop "<goal>"`。 |

[本地后台服务](docs/guide/zh.md#后台服务)按需启动。关闭客户端后，只要电脑保持唤醒，
已接受的任务就会继续运行，需要审批的操作会等待你处理。

<a id="文档"></a>

### 在项目中工作

- **长任务**　在终端用 `/goal`，或在桌面端和网页端使用 Goal 面板。[设置验收条件](docs/guide/zh.md#任务验收)、[定时运行](docs/guide/goals-and-headless.md#persistent-interval-automations)，或[恢复会话和压缩上下文](docs/guide/sessions.md)。
- **项目知识**　在 `AGENTS.md` 或 `CLAUDE.md` 中写下项目规范，用[技能和记忆](docs/guide/skills-and-memory.md)复用经验。内置 8 个技能，包括技能创建器。
- **工具和智能体**　接入 [MCP 服务器](docs/integrations/MCP.md)、安装[插件](docs/LOCAL_PLUGINS.md)（Claude Code 和 Codex 的也能装），用[智能体预设](docs/guide/configuration.md#agent-presets)限制工具。子代理可在独立的 Git 工作树中工作。
- **模型与输入**　可选 14 个[服务商模板](docs/guide/zh.md#模型连接)、自定义端点或本地模型。每个会话可单独调节推理强度，桌面端和网页端还支持[语音输入](docs/guide/dictation.md)。

### 安全与数据

**Ask** 在编辑和执行命令前请求批准，Shell 命令在沙箱中运行。**Read only** 拒绝修改。
**Full access** 取消审批和沙箱。请先审阅仓库声明的钩子，再决定是否批准。

会话保存在本机，DeepCode 不发送产品使用统计。你选择的模型端点会收到提示词和工具结果，
其中可能包含源码和命令输出。如需在本机推理，请选择本地模型。

[安全与数据](docs/guide/zh.md#安全与数据) · [升级与备份](docs/UPGRADE_AND_RESTORE.md) · [中文使用指南](docs/guide/zh.md)

<a id="研究起源"></a>
<a id="live-demonstrations"></a>

## 研究与论文复现

DeepCode 起源于 **Paper2Code**，一个把论文和技术文档转化为代码库的多智能体工作流。
在桌面端或网页端打开项目，输入 `/paper` 即可体验。

[原论文](https://arxiv.org/abs/2512.07921)报告的 [PaperBench](https://openai.com/index/paperbench/)
人类专家子集得分为 **75.9%**，同一研究中最佳人类基线为 **72.4%**。

[Paper2Code 中文指南](docs/paper2code.zh-CN.md) · [研究结果](docs/paper2code.zh-CN.md#研究结果) · [三个早期演示](docs/paper2code.zh-CN.md#早期演示)

### PaperBench 结果对比

<p align="center">
  <img src="https://raw.githubusercontent.com/HKUDS/DeepCode/main/assets/result_main02.jpg" alt="DeepCode PaperBench 结果" width="920" />
</p>

<a id="参与贡献"></a>
<a id="支持"></a>

## 社区

[反馈问题](https://github.com/HKUDS/DeepCode/issues) · [参与贡献](CONTRIBUTING.md) · [私下报告安全漏洞](SECURITY.md) · [飞书与微信](https://github.com/HKUDS/.github/blob/main/profile/README.md) · [微信群](https://github.com/HKUDS/DeepCode/issues/11) · [Discord](https://discord.gg/yF2MmDJyGJ)

以下机构来自为 DeepCode 点过 Star 的用户在 GitHub 公开资料中填写的单位。

<p align="center">
  <a href="https://github.com/HKUDS/DeepCode/blob/main/assets/readme/stargazer-orgs.png"><img src="https://raw.githubusercontent.com/HKUDS/DeepCode/main/assets/readme/stargazer-orgs.png" width="900" alt="为 DeepCode 点过 Star 的用户来自这些公司、高校和研究机构" /></a>
</p>

<a id="contributors"></a>

### 贡献者与致谢

感谢每一位反馈问题、参与讨论或提交代码的社区成员。[完整贡献者名单](CONTRIBUTORS.md)
也包含 v2.0 重构之前提交过 PR、因而可能没有出现在下图中的贡献者。

<p align="center">
  <a href="https://github.com/HKUDS/DeepCode/graphs/contributors">
    <img src="https://contrib.rocks/image?repo=HKUDS/DeepCode&max=999" alt="DeepCode contributors" />
  </a>
</p>

<a id="star-history"></a>

### 星标历史

<p align="center">
  <a href="https://star-history.com/#HKUDS/DeepCode&Date">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/svg?repos=HKUDS/DeepCode&type=Date&theme=dark" />
      <source media="(prefers-color-scheme: light)" srcset="https://api.star-history.com/svg?repos=HKUDS/DeepCode&type=Date" />
      <img src="https://api.star-history.com/svg?repos=HKUDS/DeepCode&type=Date" alt="DeepCode 星标历史图" width="900" />
    </picture>
  </a>
</p>

<div align="center">

<p>
  <a href="#快速开始"><img src="https://img.shields.io/badge/🚀_立即开始-00d4ff?style=for-the-badge&logo=rocket&logoColor=white" alt="立即开始" /></a>
  <a href="https://github.com/HKUDS/DeepCode"><img src="https://img.shields.io/badge/🏛️_在_GitHub_查看-00d4ff?style=for-the-badge&logo=github&logoColor=white" alt="在 GitHub 查看 DeepCode" /></a>
  <a href="https://github.com/HKUDS/DeepCode/stargazers"><img src="https://img.shields.io/badge/⭐_Star_项目-00d4ff?style=for-the-badge&logo=star&logoColor=white" alt="Star DeepCode" /></a>
</p>

</div>

<a id="citation"></a>
<a id="license"></a>

## 引用与许可证

### 引用 DeepCode（BibTeX）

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

DeepCode 采用 [MIT License](LICENSE)。<br/>
版权所有 © 2025 香港大学数据智能实验室。

</div>
