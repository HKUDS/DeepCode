# DeepCode Headless and Automation

<p align="center">
  Run the same DeepCode Agent and Session runtime from scripts, CI, and scheduled workflows.
</p>

<p align="center">
  <a href="../README.md">← Project README</a> ·
  <a href="#english">English</a> · <a href="#中文">中文</a>
</p>

---

## English

Use `deepcode exec` for one task, `deepcode loop` for a Goal that may
require several turns, and `deepcode automation` to repeat work on a
schedule. These commands share projects, sessions, models, tools,
permissions and history with the terminal, Web and Desktop clients.

### Before you begin

Follow [Your first coding task](guide/getting-started.md) to install
DeepCode, initialize settings and test a model connection. Replace
`CONNECTION_ID`, `MODEL_ID` and other uppercase identifiers with your own
values. The command lists below are individual examples. Select the action
you need, especially when managing saved settings or deleting records.

In an existing repository, review the hooks before trusting the project.

```console
cd /path/to/your-project
deepcode hooks status
```

If you trust the folder and its current hook declarations, start a session
once and exit with `/exit`. Trust is remembered for that project. It does
not grant Full access.

```console
deepcode --trust --connection CONNECTION_ID --model MODEL_ID
```

Commands that omit the connection and model use the session or configured
defaults. Pass both flags explicitly for a new CI job. Run
`deepcode <command> --help` for the complete option list.

### Run one Turn without an interface

`deepcode exec` submits one durable coding Turn and streams its progress to the
terminal:

```console
deepcode exec "Fix the failing tests and explain the root cause"
```

The current directory becomes the workspace for a new Session. To continue an
existing canonical Session:

```console
deepcode exec "Now add a regression test" --resume SESSION_ID
```

Useful integration options:

```console
deepcode exec "Review this change" \
  --connection CONNECTION_ID \
  --model MODEL_ID \
  --effort high \
  --skill review-agent \
  --access read-only \
  --json
```

- `--json` emits newline-delimited JSON events for another process to consume.
- `--json-result` alone writes one result to stdout. With `--json`, the result
  follows the events. Look for `"type": "result"` at the top level and read
  `status` and `exitCode`. A completed Turn also includes `finalText`,
  `sessionId` and `turnId`. `finalText` can be null if there was no answer.
  An error before the Turn starts can omit these fields.
- `--transcript normal|verbose|summary` controls human-readable output only.
- `--skill` is repeatable and selects Skills for this Turn.
- `--resume` keeps the original Session and stored workspace unless an explicit
  `--workspace` override is supplied for this process.

In non-interactive **Ask** mode, an approval that cannot be answered is denied.
Use `--access read-only` for inspection. Use `--access full-access` only in a
workspace where unrestricted local execution is intentionally acceptable.

### Run a durable Goal headlessly

Create or steer a Goal in Web, Desktop or the terminal UI. Use
`deepcode loop` to do the same from a script.

```console
deepcode loop "Implement the requested feature and verify it"
```

Without a terminal, `loop` denies an approval in **Ask** mode like `exec` does,
and the Goal continues.

An optional test command tells the Agent what it must run before deciding
whether the Goal is complete, and DeepCode runs it itself, with the agent's
command rights, before it accepts the claim. `--check` adds more such commands:

```console
deepcode loop "Implement the requested feature" \
  --test-cmd "python -m pytest -q" --check "ruff check ."
```

Resume the same Goal and canonical Session after the process exits:

```console
deepcode loop --resume SESSION_ID
```

Connection, model, and Thinking overrides affect only the next Turn started by
the command. `--token-budget` and `--time-budget MINUTES` are optional; omit
them for an unbudgeted Goal.

### Automation management

The Desktop Automation workspace is the recommended interface for creating and
reviewing Automations. The commands below expose the same service to scripts.
The Project must already be trusted.

Create a manual Automation:

```console
deepcode automation create "Security review" \
  --workspace . \
  --prompt "Review the current repository for security regressions." \
  --schedule manual
```

Create an interval Automation:

```console
deepcode automation create "Repository caretaker" \
  --workspace . \
  --prompt "Repair failing tests and verify the result." \
  --schedule interval \
  --interval-seconds 3600
```

Manage definitions and Run history:

| Action | Command |
|---|---|
| List schedules | `deepcode automation list --workspace .` |
| Edit instructions | `deepcode automation update AUTOMATION_ID --prompt "Updated instruction"` |
| Enable future runs | `deepcode automation enable AUTOMATION_ID` |
| Pause future runs | `deepcode automation disable AUTOMATION_ID` |
| Run once | `deepcode automation run AUTOMATION_ID` |
| Read run history | `deepcode automation runs AUTOMATION_ID --limit 100 --offset 0` |
| Retire the schedule | `deepcode automation delete AUTOMATION_ID` |

`automation run` accepts `--request-id <key>` as an idempotency key when a
caller may retry the same request. Deleting an Automation retires its
definition while retaining its durable Run history. Interval schedules execute
while the background service is running, including with all clients closed; disabling an
interval does not remove the **Run now** path.

Add `--json` to Automation commands for machine-readable output. List and Run
history responses are paged and expose the next offset when more results exist.

### Connection and model management

Desktop users normally manage connections under **Settings → Models → AI providers**.
The equivalent administrative commands are:

| Action | Command |
|---|---|
| List connections | `deepcode provider list` |
| Add a connection | `deepcode provider set CONNECTION_ID --template openrouter --api-key` |
| Refresh the catalog | `deepcode provider models CONNECTION_ID --refresh` |
| Test discovery | `deepcode provider test CONNECTION_ID` |
| Test inference | `deepcode provider test CONNECTION_ID --model MODEL_ID` |
| Remove the connection | `deepcode provider remove CONNECTION_ID` |

`--api-key` prompts without echoing the secret. Use an environment variable
instead of the credential store when a CI platform manages secrets:

```console
deepcode provider set work-openrouter \
  --template openrouter \
  --api-key-env OPENROUTER_API_KEY
```

On a workstation you can keep a key in the operating system keychain instead.
Install the optional `keyring` package, set `DEEPCODE_KEYRING=1`, and store the
key under the service `deepcode` with the connection id as the user name:

```console
python -m pip install keyring
keyring set deepcode work-openrouter
```

DeepCode reads the keychain only when the credential store has no key for that
connection, and never writes to it; `--api-key` still saves to the credential
store. Any keychain error falls back to the next source instead of failing.

Connect an OpenAI-compatible gateway:

```console
deepcode provider set company-gateway \
  --template custom \
  --adapter openai_compat \
  --api-base https://llm.example.com/v1 \
  --catalog openai \
  --api-key
```

Catalog checks do not send repository content. Supplying `--model` to
`provider test` adds a minimal real inference check. Add `--json` for
machine-readable results.

### Skill management

DeepCode writes new Skills to the canonical Agent Skills locations and keeps
legacy directories as read-only compatibility inputs:

```text
.agents/skills/          project Skills (canonical)
~/.agents/skills/        user Skills (canonical)
.deepcode/skills/        legacy DeepCode compatibility
.claude/skills/          Claude compatibility
~/.deepcode/skills/      legacy user compatibility
~/.claude/skills/        Claude user compatibility
```

Inspect and manage the catalog:

| Action | Command |
|---|---|
| List Skills | `deepcode skill list` |
| Inspect a Skill | `deepcode skill show SKILL_ID_OR_NAME` |
| Import a Skill | `deepcode skill import ./my-skill --scope project` |
| Enable | `deepcode skill enable SKILL_ID --scope project` |
| Disable | `deepcode skill disable SKILL_ID --scope project` |
| Remove | `deepcode skill remove SKILL_ID` |
| Reload | `deepcode skill reload` |

Use `--workspace <path>` before the Skill subcommand when its project-level
catalog should be resolved from a directory other than the current one. A Skill
can guide an Agent Turn, but it cannot grant permissions or bypass trust,
approvals, or tool policy.

### Plugin management

Plugins contribute Skills to the same catalog, and may contribute
session-scoped MCP servers; installing and listing start no process. Standalone project and user Skills
continue to work without a Plugin and retain precedence over same-named Plugin
Skills:

| Action | Command |
|---|---|
| List plugins | `deepcode plugin list` |
| Search the Claude Code and Codex catalogs | `deepcode plugin search WORDS` |
| Install from GitHub or a catalog | `deepcode plugin install owner/repo --yes`, `deepcode plugin install codex:linear --yes` |
| Get the newest version | `deepcode plugin update PLUGIN_ID --yes` |
| Use a folder of your own | `deepcode plugin add ./my-plugin` |
| Disable | `deepcode plugin disable PLUGIN_ID` |
| Enable | `deepcode plugin enable PLUGIN_ID` |
| Remove without confirmation | `deepcode plugin remove PLUGIN_ID --yes` |

Removing an installed Plugin deletes DeepCode's copy. A folder of your own stays
where it is. See [Plugins](LOCAL_PLUGINS.md) for the formats and the security
contract.

### Generic MCP clients

Coding-agent MCP configuration uses the top-level `mcpServers` object, separate
from the historical Paper2Code `tools.mcpServers` settings:

| Action | Command |
|---|---|
| List servers | `deepcode mcp list` |
| Register a local server | `deepcode mcp add local-tools --approval writes --command python3 server.py` |
| Remove the server | `deepcode mcp remove local-tools` |

`mcp list` flags each server that is disabled, is missing a required
environment variable, or is handed a stored credential, and ends with a one-line
count of enabled servers that still expose every tool or add no MCP approval
gate (`auto` or `approve`).

Place `--command` last because the remaining values are passed to the stdio
server. Use `--workspace <path> --scope project --trust` for an explicitly
trusted project layer. Bind stored user credentials with
`--credential-env NAME=connection-id`; raw sensitive environment and header
values are rejected. Desktop's **MCP** workspace uses the same service and
configuration files. See [OpenSpace with DeepCode](integrations/OPENSPACE.md)
for a real MCP-plus-Skills integration.

### Session administration

Find a session with `deepcode session search "part of the title"`. Review
pending actions with `deepcode approvals list`. For approval decisions, inspect
the complete request in the originating session.

Archive and delete sessions from Desktop whenever possible. For administrative
scripts, permanent deletion requires an exact Session ID:

```console
deepcode session delete SESSION_ID
```

Add `--yes` to skip the interactive confirmation or `--json` for a structured
result. DeepCode refuses deletion while a Session has active work, is open in
another CLI, owns a managed worktree, or belongs to an Automation. Repository
files are never deleted by Session deletion.

### Scripting contract

- By default, `deepcode exec` waits for the Turn and exits 0 only if it completes
  successfully.
- With `--detach`, exit 0 means the service accepted the task. The Turn can
  still be running. Save `threadId` and `turnId` from the JSON receipt to
  identify it later. Even with `--json-result`, a successful submission returns
  this receipt without waiting for a final result.
- `deepcode loop` exits successfully only when the Goal is complete.
- JSON output is intended for machines; human transcripts are presentation,
  not a stable parsing format.
- Project trust and access presets are separate. `--trust` never implies
  `--access full-access`.
- CLI, Desktop, and headless commands write to the same canonical Session
  history under `~/.deepcode/sessions/`.

---

## 中文

单次任务使用 `deepcode exec`，需要多轮执行的目标使用 `deepcode loop`，
定时任务使用 `deepcode automation`。这些命令与终端、网页端和桌面端共享
项目、会话、模型、工具、权限和历史记录。

### 开始之前

先按[中文使用指南](guide/zh.md)安装、初始化并测试模型连接。请将
`CONNECTION_ID`、`MODEL_ID` 等大写占位符替换为实际值。下面的管理命令按操作分别列出，
请按需选择，尤其注意删除配置或记录的命令。

在已有项目中，先查看项目声明的钩子。

```console
cd /path/to/your-project
deepcode hooks status
```

确认目录和钩子可信后，运行下面的命令，进入会话后用 `/exit` 退出。
系统会记住该项目的信任状态。这一步不会授予完全访问权限。

```console
deepcode --trust --connection CONNECTION_ID --model MODEL_ID
```

省略连接和模型时，命令使用会话设置或默认配置。新建 CI 任务时建议显式指定两项参数。
运行 `deepcode <命令> --help` 可查看完整选项。

### 无界面运行一个 Turn

`deepcode exec` 会提交一个持久 Coding Turn，并把进度输出到终端：

```console
deepcode exec "修复失败的测试，并解释根本原因"
```

当前目录会成为新 Session 的 workspace。继续已有规范 Session：

```console
deepcode exec "现在补充一个回归测试" --resume SESSION_ID
```

脚本集成常用参数：

```console
deepcode exec "检查本次修改" \
  --connection CONNECTION_ID \
  --model MODEL_ID \
  --effort high \
  --skill review-agent \
  --access read-only \
  --json
```

- `--json` 输出供其他程序消费的 NDJSON 事件。
- 单独使用 `--json-result` 时，标准输出只有一个结果对象。与 `--json` 同用时，
  结果排在事件流的最后。查找顶层带有 `"type": "result"` 的对象，读取
  `status` 和 `exitCode`。成功完成的 Turn 还会返回 `finalText`、`sessionId`
  和 `turnId`。没有答复时，`finalText` 可能为 null。如果在 Turn 开始前出错，
  这些字段可能缺失。
- `--transcript normal|verbose|summary` 只控制人类可读展示。
- `--skill` 可以重复传入，为本 Turn 选择多个 Skills。
- `--resume` 保留原 Session 与记录的 workspace；只有显式传入
  `--workspace` 才会为本进程临时覆盖执行目录。

无交互的 **Ask** 模式无法回答审批时会拒绝该工具调用。只读检查请使用
`--access read-only`。只有明确接受本地无限制执行风险时才使用
`--access full-access`。

### 无界面运行持久 Goal

网页端、桌面端和终端都可以创建或调整目标。在脚本中使用 `deepcode loop`。

```console
deepcode loop "实现指定功能并完成验证"
```

没有终端时，`loop` 与 `exec` 一样，会在 **Ask** 模式下拒绝审批请求，目标会继续执行。

可选的测试命令会要求 Agent 在判断完成之前运行它；DeepCode 接受完成声明之前
也会以 Agent 自己的命令权限运行一次。`--check` 可以再加更多这样的命令：

```console
deepcode loop "实现指定功能" \
  --test-cmd "python -m pytest -q" --check "ruff check ."
```

进程退出后继续同一个 Goal 与规范 Session：

```console
deepcode loop --resume SESSION_ID
```

连接、模型和 Thinking 覆盖只影响该命令启动的下一个 Turn。
`--token-budget` 和 `--time-budget 分钟数` 都是可选项；都不传入就是无预算 Goal。

### Automation 管理

建议在 Desktop 的 Automation 工作区创建和检查 Automation。以下命令把相同
服务提供给脚本；目标 Project 必须已经完成 trust。

创建手动 Automation：

```console
deepcode automation create "安全审查" \
  --workspace . \
  --prompt "检查当前仓库是否存在安全回归。" \
  --schedule manual
```

创建定时 Automation：

```console
deepcode automation create "仓库维护" \
  --workspace . \
  --prompt "修复失败的测试并验证结果。" \
  --schedule interval \
  --interval-seconds 3600
```

管理定义与 Run 历史：

| 操作 | 命令 |
|---|---|
| 列出计划 | `deepcode automation list --workspace .` |
| 修改指令 | `deepcode automation update AUTOMATION_ID --prompt "更新后的指令"` |
| 启用计划 | `deepcode automation enable AUTOMATION_ID` |
| 暂停计划 | `deepcode automation disable AUTOMATION_ID` |
| 手动执行一次 | `deepcode automation run AUTOMATION_ID` |
| 查看执行记录 | `deepcode automation runs AUTOMATION_ID --limit 100 --offset 0` |
| 移除计划 | `deepcode automation delete AUTOMATION_ID` |

调用方可能重试同一请求时，`automation run` 可以传入
`--request-id <幂等键>`。删除 Automation 只会退役定义，持久 Run 历史仍然
保留。定时任务需要电脑保持唤醒且后台服务持续运行。关闭客户端后计划仍然有效。
暂停定时计划后仍可手动选择 **Run now**。

Automation 命令可以添加 `--json` 获取机器可读输出。定义和 Run 历史使用分页，
仍有结果时会返回下一页 offset。

### 连接与模型管理

Desktop 用户通常在 **设置 → 模型 → AI 提供方** 中管理连接。对应的管理命令为：

| 操作 | 命令 |
|---|---|
| 列出连接 | `deepcode provider list` |
| 添加连接 | `deepcode provider set CONNECTION_ID --template openrouter --api-key` |
| 刷新模型列表 | `deepcode provider models CONNECTION_ID --refresh` |
| 测试模型发现 | `deepcode provider test CONNECTION_ID` |
| 测试模型推理 | `deepcode provider test CONNECTION_ID --model MODEL_ID` |
| 移除连接 | `deepcode provider remove CONNECTION_ID` |

`--api-key` 会以不回显方式输入密钥。由 CI 平台管理密钥时，可以改用环境变量：

```console
deepcode provider set work-openrouter \
  --template openrouter \
  --api-key-env OPENROUTER_API_KEY
```

在个人电脑上，也可以把密钥放在操作系统钥匙串里。安装可选的 `keyring` 包，设置
`DEEPCODE_KEYRING=1`，再以 `deepcode` 为服务名、连接 ID 为用户名保存密钥：

```console
python -m pip install keyring
keyring set deepcode work-openrouter
```

只有凭据存储里没有该连接的密钥时，DeepCode 才会读取钥匙串，而且从不写入钥匙串；
`--api-key` 仍然保存到凭据存储。钥匙串出错时会回退到下一个来源，不会导致失败。

接入 OpenAI-compatible 网关：

```console
deepcode provider set company-gateway \
  --template custom \
  --adapter openai_compat \
  --api-base https://llm.example.com/v1 \
  --catalog openai \
  --api-key
```

Catalog 检查不会发送仓库内容。为 `provider test` 指定 `--model` 后会增加一次
极小的真实推理检查。添加 `--json` 可以获得机器可读结果。

### Skills 管理

DeepCode 将新 Skill 写入标准 Agent Skills 目录，并把旧目录作为只读兼容来源：

```text
.agents/skills/          项目级 Skills（标准目录）
~/.agents/skills/        用户级 Skills（标准目录）
.deepcode/skills/        旧 DeepCode 兼容目录
.claude/skills/          Claude 兼容目录
~/.deepcode/skills/      旧用户级 DeepCode 兼容目录
~/.claude/skills/        用户级 Claude 兼容目录
```

检查和管理目录：

| 操作 | 命令 |
|---|---|
| 列出技能 | `deepcode skill list` |
| 查看技能 | `deepcode skill show SKILL_ID_OR_NAME` |
| 导入技能 | `deepcode skill import ./my-skill --scope project` |
| 启用 | `deepcode skill enable SKILL_ID --scope project` |
| 停用 | `deepcode skill disable SKILL_ID --scope project` |
| 移除 | `deepcode skill remove SKILL_ID` |
| 重新加载 | `deepcode skill reload` |

如果需要从当前目录以外的位置解析项目级 Skills，请把
`--workspace <路径>` 放在 Skill 子命令之前。Skill 可以指导 Agent，但不能授予
权限，也不能绕过 trust、审批或工具策略。

### Plugin 管理

Plugin 通过同一份 Skill 目录贡献能力，还可以贡献会话级 MCP server；安装和查看
Plugin 时不会启动进程：

| 操作 | 命令 |
|---|---|
| 列出插件 | `deepcode plugin list` |
| 搜索 Claude Code 和 Codex 的目录 | `deepcode plugin search 关键词` |
| 从 GitHub 或目录安装 | `deepcode plugin install owner/repo --yes`、`deepcode plugin install codex:linear --yes` |
| 更新到最新版本 | `deepcode plugin update PLUGIN_ID --yes` |
| 使用自己的文件夹 | `deepcode plugin add ./my-plugin` |
| 停用 | `deepcode plugin disable PLUGIN_ID` |
| 启用 | `deepcode plugin enable PLUGIN_ID` |
| 跳过确认并移除 | `deepcode plugin remove PLUGIN_ID --yes` |

移除已安装的 Plugin 会删掉 DeepCode 下载的那份；你自己的文件夹不会动。格式与安全
边界见 [Plugins](LOCAL_PLUGINS.md)。

### 通用 MCP client

Coding Agent 使用顶层 `mcpServers`，与历史 Paper2Code 的
`tools.mcpServers` 完全分开：

| 操作 | 命令 |
|---|---|
| 列出服务器 | `deepcode mcp list` |
| 注册本地服务器 | `deepcode mcp add local-tools --approval writes --command python3 server.py` |
| 移除服务器 | `deepcode mcp remove local-tools` |

`mcp list` 会标出已停用、缺少必需环境变量或被传入已存凭据的 server，并在末尾
用一行统计仍然暴露全部工具、或没有额外 MCP 审批关口（`auto` 或 `approve`）的
已启用 server 数量。

`--command` 之后的参数会原样传给 stdio server，因此应放在最后。用户凭据用
`--credential-env NAME=connection-id` 绑定，不要把 secret 写进 JSON。Desktop
的 **MCP** 页面使用同一服务。OpenSpace 示例见
[OpenSpace with DeepCode](integrations/OPENSPACE.md)。

### Session 管理

用 `deepcode session search "标题中的文字"` 查找会话，
用 `deepcode approvals list` 列出待处理请求。请先在原会话核对完整请求，再做决定。

优先在桌面端归档或删除会话。管理脚本永久删除 Session 时必须
提供完整 ID：

```console
deepcode session delete SESSION_ID
```

添加 `--yes` 可以跳过交互确认，添加 `--json` 可以获得结构化结果。如果
Session 正在运行、被另一个 CLI 打开、拥有托管 worktree，或属于 Automation，
DeepCode 会拒绝删除。删除 Session 永远不会删除项目文件。

### 脚本契约

- 默认情况下，`deepcode exec` 等待 Turn 结束，只有成功完成才返回退出码 0。
- 使用 `--detach` 时，退出码 0 只表示服务已接收任务，Turn 可能仍在运行。
  保存 JSON 回执中的 `threadId` 和 `turnId`，方便之后查找任务。
  即使同时指定 `--json-result`，提交成功后也会直接返回回执，无需等待最终结果。
- `deepcode loop` 仅在 Goal 完成时返回成功退出码。
- JSON 输出供程序解析；人类可读 transcript 不是稳定的机器协议。
- Project trust 与权限档位相互独立，`--trust` 不代表
  `--access full-access`。
- CLI、Desktop 和无界面命令都写入 `~/.deepcode/sessions/` 下的同一份规范
  Session 历史。
