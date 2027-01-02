# DeepCode 中文使用指南

第一次使用时，跟着[安装](#安装)、[连接模型](#模型连接)和[第一个任务](#第一个任务)做一遍。
已经配置好模型的用户可以直接查看[恢复会话](#恢复会话)、[任务验收](#任务验收)或[常见问题](#常见问题)。

## 安装

### 运行要求

| 组件 | 要求 |
|---|---|
| 操作系统 | macOS、Linux、Windows |
| Python | 3.12 或更高，持续集成测试覆盖 3.12、3.13 和 3.14 |
| 工具 | Git 用于查看改动和管理工作树。Linux 的命令沙箱需要 bubblewrap（`bwrap`）。 |
| 模型 | 支持工具调用的模型，使用服务商的 API 密钥或本地 Ollama、vLLM 服务 |
| Web | 与 DeepCode 运行在同一台电脑上的现代浏览器 |
| Desktop | 需要从源码构建，另需 Node.js 22+、稳定版 Rust 和 [Tauri 2 平台依赖](https://v2.tauri.app/start/prerequisites/) |

### 安装命令

先安装 [uv](https://docs.astral.sh/uv/)。Windows 用户也可以运行
`winget install --id astral-sh.uv --exact`。如果只想使用桌面端，直接按[桌面端源码安装](#桌面端源码安装)操作。

```console
uv tool install --python 3.12 deepcode-hku
deepcode init
deepcode --version
```

看到版本号说明命令已经可用。初始化会创建 `~/.deepcode`，默认权限为 **Ask**。如果终端找不到 `deepcode`，
运行 `uv tool update-shell` 后重新打开终端。

## 模型连接

任选一种方式完成配置，连接可在各客户端共享。

### 网页端或桌面端

运行 `deepcode web` 打开网页端，或启动已构建的桌面端。打开 **设置 → 模型**，在 **AI 提供方** 中添加连接，保存并检查，
再到 **智能体模型** 里选择连接和模型。已有会话可以在输入框里切换模型。

![在设置中连接模型并选择智能体模型](https://raw.githubusercontent.com/HKUDS/DeepCode/main/assets/readme/settings-models.zh.png)

### 终端

下面用 OpenRouter 举例。单独运行第一条命令，在隐藏输入提示中填写密钥。

```console
deepcode provider set my-openrouter --template openrouter --api-key
```

连接保存后，获取模型列表。

```console
deepcode provider models my-openrouter --refresh
```

从输出中选一个模型，把下文的 `MODEL_ID` 换成它的完整 ID。
第一条命令检查连接，第二条额外测试流式响应和工具调用。测试会使用模型额度。

```console
deepcode provider test my-openrouter --model MODEL_ID
deepcode provider test my-openrouter --model MODEL_ID --agent
```

内置模板包括 OpenRouter、Requesty、Opper、Forge、Amazon Bedrock、Anthropic、
OpenAI、DeepSeek、Gemini、智谱 AI（Zhipu AI）、DashScope、MiniMax、Ollama、vLLM 和
AI API (aiapi.network)。
运行 `deepcode provider list` 查看连接状态。自定义连接支持 OpenAI Chat Completions、
OpenAI Responses 和 Anthropic Messages。更多示例见[模型与服务商](models.md)。

## 第一个任务

下面用一个全新的目录练习。目标是写一个 Python 函数，亲自验证三个测试，再从另一个客户端继续。
如果系统使用 `python3` 或 `py -3`，请把示例和提示词中的 `python` 换成对应命令。

### 创建项目

在终端创建一个空文件夹。已有同名目录时换个名字，避免影响已有文件。

```console
mkdir deepcode-demo
cd deepcode-demo
```

**终端用户**　在新目录里启动 DeepCode。将 `MODEL_ID` 替换为刚才测试过的模型 ID。

```console
deepcode --trust --connection my-openrouter --model MODEL_ID
```

**网页端或桌面端用户**　把新文件夹添加为项目，确认信任后新建会话，在输入框旁选择刚才配置的连接和模型。

> `--trust` 会记住你对这个目录的信任，并批准项目当时声明的钩子。打开已有项目时，
> 先用 `deepcode hooks status` 查看声明，确认可信再授权。项目已受信任时，直接运行 `deepcode` 即可。

### 让智能体修改代码

把下面的话发到 DeepCode 的对话框。

```text
创建 greeting.py，写一个 greet(name) 函数。去掉名字两端的空白后，返回
"Hello, <name>!"。去掉空白后名字为空时，抛出 ValueError。
用 Python 标准库 unittest 在 test_greeting.py 里写三个测试，分别覆盖
普通名字、前后带空格的名字和空字符串。运行 python -m unittest discover -v，
告诉我改了哪些文件、测试结果如何。
```

默认的 Ask 模式会在需要批准时显示操作内容。请先看清文件路径和命令。
终端里输入 `y` 仅允许这一次，`n` 拒绝，`a` 则在本次会话中允许审批卡片所示范围的操作。

### 自己验证

另开一个终端，进入同一个 `deepcode-demo` 目录，检查生成的两个文件，再运行测试。

```console
python -m unittest discover -v
```

确认三个测试都通过，最后一行应为 `OK`。如果显示 `Ran 0 tests`，先检查目录和测试文件名。
如果用例失败，把报错发回原会话，要求修复并重新测试。

如果你只想了解已有项目，可以先让 DeepCode 解释目录结构，找出测试命令，暂时不要修改文件。

## 恢复会话

会话会保存对话、工具调用和审批记录。一个回合包括你的指令、智能体执行的操作和回复。
目标（Goal）可以跨多个回合持续推进。

- 在终端对话框输入 `/rename 问候函数`，用 `/exit` 退出。下次从同一目录运行 `deepcode`，
  输入 `/resume`，选择“问候函数”。也可以在系统终端运行 `deepcode session search "问候函数"` 查找会话 ID。
- 网页端和桌面端在同一项目下选择这段会话。继续发送“追加一个只包含空格的名字的测试，再运行全部测试”，检查是否沿用原来的两个文件。
- `/model` 切换后续回合使用的模型。`/compact` 压缩较早的上下文。
  `/stop` 中断当前回合。要让持续任务也暂停，请用 `/goal pause`。

### 退回到某句话之前

在网页端或桌面端把鼠标移到你发过的一句话上，点旁边的 **↶**；要退回最近一句，也可以输入
`/rewind`。这句话和它之后的内容会收起来，DeepCode 之后改过的文件变回原样，这句话放回输入框，
改好就能重发。在发出新的内容、使用 `/compact` 或 `/clear` 之前，点输入框上方的**撤销**可以全部恢复。

退回之前会列出文件让你选。你自己或别的程序后来改过的文件会标出来，默认不选。

终端里输入 `/rewind`，先选退回到哪一句，再选文件要不要一起退回（全部或都不）。后来改过的文件保持原样，
退回后会列出来。`/rewind undo` 撤销最近一步。

- 会话文件夹里的文件都管，不管是直接编辑的还是命令改的，有没有 Git 都行。你自己的 Git
  仓库不会被动，提交也还在。
- 一轮开始时已被 Git 忽略的文件、`node_modules`、`.venv` 和 `venv` 文件夹、超过 10 MB 的文件、
  文件夹里的其他 Git 仓库，以及 DeepCode 读不了的内容都没有留底，保持现状。
- 文件夹特别大，或者就是你的主目录时不留底，只能退回对话，界面会说明。一次改了好几千个文件时也是这样。
- 装过的软件包、数据库和已经发出去的内容不会退回。在 Mac 上，只改大小写的重命名也不会退回。
- 留底放在 `~/.deepcode/file-history/`，保存 30 天，删除会话时一起删掉。同一个文件夹里别的会话
  也用到的内容，可能会多留一两天。
- 正在干活时要先停下，目标要先暂停。论文任务不能退回。

## 任务验收

在上面的练习会话中输入下面的目标。也可以在桌面端或网页端使用 Goal 面板。

```text
/goal 重构 greet 函数，保持已有行为不变。运行 python -m unittest discover -v，确保所有测试都通过。
```

1. 用 `/goal checks` 查看建议的检查项，核实命令后用 `/goal checks confirm` 确认。
2. 智能体报告完成时，DeepCode 会执行已确认的检查。如果命令失败，智能体会收到失败输出并继续修复。
3. 如果还需要逐条核对证据，可在设置的通用选项中启用独立审查。最后查看代码差异和测试结果。

![任务从提出完成到通过检查的过程](https://raw.githubusercontent.com/HKUDS/DeepCode/main/assets/readme/goal-loop.png)

可以给任务设置时间和令牌预算。遇到重复操作、无法推进或预算耗尽时，任务会停止。
用 `/goal edit` 修改目标，`/goal pause` 暂停，`/goal resume` 恢复。
服务重启后，普通进行中的目标会暂停，进度和检查清单仍保留。自动化和排队任务的规则见
[目标与自动化](goals-and-headless.md)。

## 选择客户端

| 客户端 | 命令 | 使用场景 |
|---|---|---|
| [终端](the-tui.md) | `deepcode` | 在当前项目里直接对话、运行工具和查看改动 |
| [Web](../WEB_CLIENT.md) | `deepcode web` | 在浏览器里查看文件、终端、差异和任务验收记录 |
| [Desktop](../../desktop/README.md) | `deepcode desktop` | 在桌面应用中使用同一工作台，需先从源码安装 |
| [无界面运行](../HEADLESS_AND_AUTOMATION.md) | `deepcode exec "<task>"` | 在脚本或 CI 里运行一个回合，`--json` 输出 NDJSON 事件。用 `deepcode loop "<goal>"` 运行持续任务。 |

`deepcode web --no-open` 只打印登录链接。链接只能用一次，60 秒后失效。

### 桌面端源码安装

目前 Releases 页面没有桌面端安装包。安装上面的构建依赖后，在终端里运行以下命令。
已有源码的用户可在仓库根目录从第三条开始。`--force` 会用本地源码替换现有的工具安装。

```console
git clone https://github.com/HKUDS/DeepCode.git
cd DeepCode
npm --prefix desktop ci
npm --prefix desktop run build:web
uv tool install --python 3.12 --force .
deepcode init
deepcode desktop
```

首次启动需要几分钟准备资源。运行期间请保持终端开启。
Windows 工具链及排错步骤见 [Desktop 指南](../../desktop/README.md)。

### 后台服务

启动客户端时，本地服务会按需启动。各客户端共用项目、会话、模型、技能、权限、目标和自动化配置。
关闭客户端后，后台会继续执行已接受的任务，遇到需要批准的操作会等待你处理。请保持电脑唤醒。

| 操作 | 命令 |
|---|---|
| 查看运行状态 | `deepcode service status` |
| 查看最近的日志 | `deepcode service logs --lines 100` |
| 等当前工作完成后停止服务 | `deepcode service stop --drain --timeout 60` |
| 登录时自动启动 | `deepcode service install --at-login` |

详见[后台服务](../SERVICE_RUNTIME.md)、[升级与备份](../UPGRADE_AND_RESTORE.md)和[故障排查](troubleshooting.md)。

## 安全与数据

- **本地存储**　设置、会话、状态和日志位于 `~/.deepcode` 或 `$DEEPCODE_HOME`。
  项目笔记位于 `<project>/.deepcode/memory/`。DeepCode 无需账户，不发送产品使用统计。
- **服务访问**　后台只监听 `127.0.0.1`，默认端口为 3081，被占用时会选择空闲端口。
  原生客户端使用私有令牌，网页端使用一次性链接登录。
- **项目信任**　智能体只能在你信任的目录中工作。项目配置只能收紧权限，不能选择完全访问、
  关闭沙箱或改变模型请求的去向。
- **操作权限**　Ask 在编辑或执行命令前征求批准，Shell 命令在系统沙箱中运行。
  Read only 拒绝修改，Full access 取消审批和沙箱。所有模式都应用 `deny` 规则。
- **仓库钩子**　信任项目时，会批准当前声明的钩子。声明变更后，先用 `deepcode hooks status` 核对，再通过 `deepcode hooks approve` 重新批准。
- **项目里的 MCP 服务器**　信任项目时，会允许它自己目录里当前声明的服务器。之后新加、改动的，或来自上级目录的，
  会先关着；在**扩展 → MCP** 里看清它要运行什么，再打开。Paper2Code 用的服务器（`tools.mcpServers`）只认你自己的设置，不认项目里的。
- **密钥**　连接密钥保存在仅当前用户可读的 `~/.deepcode/credentials.json`。
  客户端不会收到已保存的密钥，DeepCode 也不会将模型密钥注入 Shell 命令。
- **模型数据**　你指定的模型端点会收到系统提示、项目说明、工具定义、会话及工具结果，
  其中可能包含文件内容和命令输出。可用 `providers.egress` 限制目标主机。
  如需在本机处理模型请求，请选择本地模型。
- **联网与代理**　搜索和打开网页会使用 `HTTP_PROXY`、`HTTPS_PROXY` 中的代理，没有设置时使用 macOS 或
  Windows 的系统代理（只要设了任何 `*_PROXY` 变量，包括 `NO_PROXY`，就不再读系统代理），不支持 SOCKS。搜索词会先发给 DeepSeek（已配置密钥时）；没有密钥、失败或没有结果时，
  同样的词会依次发给 Exa、DuckDuckGo、Bing，直到有结果。不想让它搜索，可以在 `security.permissions` 里给 `web_search` 加一条 `deny`。
  代理软件给出假地址（`198.18.…`），或设了代理而本机查不到域名时，DeepCode 会向 Cloudflare（`1.1.1.1`）和阿里 DNS（`223.5.5.5`）查询真实地址，它们会看到域名，看不到完整网址。
  指向你内网的地址会被拒绝；走代理时，这项检查在请求发出前完成，代理之后自己查到的地址 DeepCode 看不到，查不出地址的域名也会直接交给代理，所以这时也要靠代理来挡。

详见[安全与数据](security.md)。报告漏洞请参阅[安全政策](../../SECURITY.md)。

## 宠物与多窗口

网页端和桌面端的页面上住着一只灯笼鱼：会话在干活、在等你、做完了还是出错了，
看它就知道。点它可以直接批准其他会话的请求；可以拖、可以扔、可以摸。

- **自定义宠物**：在**设置 → 宠物**里点“让 DeepCode 画一只”，说一句它的样子；
  也可以用自己的图片、SVG，或给 Codex 做的宠物包（zip）。`~/.codex/pets` 里的
  宠物会自动出现。
- **并排和多窗口**（浏览器）：把会话从侧边栏拖到页面右半边就能并排看；按住
  Command（Windows 和 Linux 是 Ctrl）点会话会在新窗口打开。每个会话有自己的
  地址，刷新后还在原来的会话。
- **会话提醒**（浏览器）：在**设置 → 通用**里打开后，会话需要你或做完时系统会通知。
- **外观**：**设置 → 外观**可以换主题、强调色、会话背景和新会话的问候语。

英文详细说明见 [Companion and windows](make-it-yours.md)。

## 项目规则与技能

| 你想保留什么 | 放在哪里 | 例子 |
|---|---|---|
| 团队共享的工程规范 | 项目根目录的 `AGENTS.md` | 提交前必须运行哪些测试 |
| 可以反复使用的操作流程 | `.agents/skills/<名称>/SKILL.md` | 如何整理发布说明 |
| 来自之前会话的项目决定 | `.deepcode/memory/` | 所有时间戳存为 UTC |

同一目录中，DeepCode 按 `AGENTS.md`、`DEEPCODE.md`、`CLAUDE.md` 的顺序选择第一份可用说明。
输入 `/skills` 查看技能，输入 `/skill 名称` 为下一条消息选用技能。个人技能可放在 `~/.agents/skills/`。

## 自动化任务

只需要运行一次时，在已经信任的目录使用 `deepcode exec`。例如下面的只读任务只要求说明测试结构。
请先替换模型 ID。

```console
deepcode exec "解释这个项目的测试结构，不要修改文件" --workspace . --connection my-openrouter --model MODEL_ID --access read-only
```

持续到达成目标为止的任务用 `deepcode loop`。定期执行的任务用 `deepcode automation`，
先创建暂停的计划，确认模型和权限，再手动运行一次并检查记录。启用计划后需保持电脑唤醒、后台服务运行。
自动化使用它自己会话里选的权限，没选就用你设置里的默认权限：Ask 会停下来等你批准，Read only 直接拒绝，
Full access 不再询问。以前建的自动化从下一次运行起也按这条规则；想让它继续先问你，打开它的会话，把权限选成 Ask。
`deepcode schedule` 则只在前台调度进程运行期间提交新任务。

[定时任务示例](goals-and-headless.md#persistent-interval-automations) · [命令行参考（中文）](../HEADLESS_AND_AUTOMATION.md#中文)

## 常见问题

| 现象 | 先做什么 |
|---|---|
| 找不到 `deepcode` | 运行 `uv tool update-shell`，重开终端，用 `deepcode --version` 验证。 |
| 模型能聊天但不能调用工具 | 在已配置连接上运行 `deepcode provider test my-openrouter --model MODEL_ID --agent`，检查是否有未通过或跳过的测试。 |
| 浏览器登录失败 | 运行 `deepcode service status`，然后运行 `deepcode web` 获取新链接。之前的链接不能重复使用。 |
| 任务看起来停住了 | 先看原会话和 `deepcode approvals list`，确认是否有审批等待处理。避免重复提交同一个任务。 |
| 从源码启动网页端却看不到页面 | 在仓库根目录运行 `npm --prefix desktop ci` 和 `npm --prefix desktop run build:web`，再按[网页端构建说明](../WEB_CLIENT.md#build-and-distribution)检查安装。 |

反馈问题时附上版本号、操作系统、复现命令和报错。请先去掉密钥、登录链接和项目私密内容。

## 更多用法

| 任务 | 参考文档 |
|---|---|
| 恢复会话、压缩上下文或设置上下文上限 | [会话管理](sessions.md) |
| 设置项目规则、记忆和可复用技能 | [Skills 与记忆](skills-and-memory.md) |
| 配置智能体预设、子代理和环境变量 | [配置](configuration.md) |
| 安装工具和接入 MCP 服务器 | [插件](../LOCAL_PLUGINS.md) · [MCP](../integrations/MCP.md) |
| 在桌面端或网页端用语音输入 | [语音输入](dictation.md) |
| 在定时任务或 CI 中运行 DeepCode | [无界面运行和自动化](../HEADLESS_AND_AUTOMATION.md) |
| 把论文或技术文档转成代码库 | [Paper2Code 中文指南](../paper2code.zh-CN.md) |

插件可以同时包含技能、命令和 MCP 服务器定义。在**扩展 → 插件**里可以搜索 Claude Code 和
Codex 的插件目录，也可以粘贴 GitHub 地址；安装前会列出它会加什么、会运行什么命令。
命令行用 `deepcode plugin search` 和 `deepcode plugin install`。需要密钥的 MCP
服务器，直接在**扩展 → MCP** 里填，填完会自动测试。DeepCode 支持 stdio、SSE 和
Streamable HTTP，可从内置目录选择服务器，并通过 OAuth 登录。
插件里的命令用 `/插件名:命令名` 启动，后面可以带参数，输入 `/` 就能找到。命令只是一段说明，
里面的脚本不会自动运行，也不会放宽权限。
运行 `deepcode mcp serve` 可以让其他客户端把 DeepCode 当作 MCP 服务器使用。
