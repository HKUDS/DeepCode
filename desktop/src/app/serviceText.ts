/**
 * The service words its refusals in English. These are the ones a person
 * meets in normal use, in Chinese; every other sentence stays as it is.
 *
 * Both runtimes pass each error through `serviceText` as they raise it, so
 * the pages show `error.message` as before. A `{name}` stands for whatever
 * the service puts there. serviceText.test.ts fails when a sentence here is
 * no longer in the source that writes it.
 */

import i18n from "i18next";

const TRUST_FIRST = "先信任这个项目的文件夹，才能这样做。";
const BUSY = "这个会话正在做另一轮，做完或停下后再试。";
const SESSION_GONE = "这个会话已经不在了。";
const SKILL_GONE = "找不到这个技能，它可能被移走或删除了。";
const FOLDER_GONE = "找不到这个会话的文件夹，它可能被移走或删除了：{path}";

/** What the model libraries say themselves; it is not in our source. */
export const LIBRARY_TEXT: Record<string, string> = {
  "Connection error.": "连接不上模型服务器。",
  "Request timed out.": "模型服务器没有及时回答。",
};

export const SERVICE_TEXT: Record<string, string> = {
  // Sessions
  "This Session is currently running a turn in {holder}. Wait for it to finish there, or continue in that window.":
    "这个会话正在 {holder} 里做一轮。等那边做完，或者到那个窗口里继续。",
  "thread already has an active Turn: {turn}": BUSY,
  "thread already has an active turn: {turn}": BUSY,
  "thread already has an active workflow": BUSY,
  "expected active Turn {expected}, actual active Turn is {actual}":
    "你说的那一轮已经结束了。",
  "thread has no active Turn: {thread}": "现在没有正在做的一轮。",
  "Turn did not stop within {seconds} seconds": "过了 {seconds} 秒还没停下来，请再试一次。",
  // Going back to before a message
  "DeepCode is still working in this Session. Stop it first.":
    "这个会话还在干活，先停下来再退回。",
  "This Session's Goal is still being worked on. Pause it first.":
    "这个会话的目标还在进行，先暂停它再退回。",
  "This Session is being taken back to an earlier message.":
    "这个会话正在退回，稍等一下。",
  "Another Session is working in this folder. Wait until it is done, or leave the files as they are.":
    "另一个会话正在这个文件夹里干活。等它做完，或者不勾选文件，只退回对话。",
  "Files changed since this was opened. Look at them again.":
    "文件刚刚又变了，请重新看一下再退回。",
  "The files could not be taken back, so nothing was changed.":
    "文件没能退回，所以什么都没有动。",
  "{path} cannot be changed back: something else is in its place, or its folder cannot be written. Nothing was changed.":
    "{path} 变不回去：它的位置被别的东西占了，或者所在的文件夹不能写入。什么都没有动。",
  "The files could not be brought back, so nothing was changed.":
    "文件没能恢复，所以什么都没有动。",
  "Going back failed half way, and these files are not as they were: {paths}":
    "退回到一半失败了，这些文件和之前不一样了：{paths}",
  "Something new was said since this was opened. Look at it again.":
    "打开之后又有了新的对话，请重新看一下再退回。",
  "DeepCode is still busy with this Session. Try again in a moment.":
    "DeepCode 还在处理这个会话，稍等一下再试。",
  "The conversation has gone on since, so this can no longer be undone.":
    "之后又聊了新的内容，这次退回撤销不了了。",
  "A Paper2Code run cannot be taken back.": "论文任务不能退回。",
  // Paper2Code runs
  "Choose a PDF, Markdown, DOCX, HTML or text file":
    "请选一个 PDF、Markdown、DOCX、HTML 或文本文件。",
  "input '{path}': unsupported extension '{ending}'. Allowed: {endings}":
    "论文转代码读不了 {ending} 文件。请选 PDF、Markdown、DOCX、HTML 或文本文件。",
  "workflow URL must use HTTP or HTTPS": "网址要以 http:// 或 https:// 开头。",
  "Paper2Code needs MCP servers that are not configured: {names}. Add them under tools > mcpServers in {path}, for example:":
    "论文转代码还缺这些 MCP 服务器：{names}。请把它们加到 {path} 的 tools > mcpServers 里，例如：",
  "Code planning exhausted {count} attempts without producing a usable plan":
    "试了 {count} 次，模型都没给出能用的计划。请重试，或者换一个模型。",
  "The code is written, but its tests did not pass.": "代码写完了，但测试没有通过。",
  "No tests were found that show the code works.": "没有找到能证明代码可用的测试。",
  "The run stopped before the code was finished. Files written: {done}, still missing: {missing}.":
    "代码还没写完，运行就停下了。写好 {done} 个文件，还差 {missing} 个。",
  "Paper2Code writes files and runs commands, which Read only does not allow: choose another default access in Settings, or another access for this Session.":
    "论文转代码要写文件、运行命令，“只读”权限下不能用：请在“设置”里改默认权限，或者给这个会话换一个权限。",
  "workflow interrupted by application restart": "DeepCode 重启时，这次运行中断了。",
  "workflow interrupted after its worker crashed": "DeepCode 意外退出，这次运行中断了。",
  "This message's place in the conversation was not found.":
    "在会话文件里找不到这句话的位置，没法退回。",
  "cannot start a turn in an archived thread": "这个会话已归档，先恢复它再继续。",
  "cannot start a workflow in an archived thread": "这个会话已归档，先恢复它再继续。",
  "thread not found: {thread}": SESSION_GONE,
  "session not found: {thread}": SESSION_GONE,
  "Stop the active or queued Turn before archiving this Session.":
    "先停下正在做或排队的那一轮，再归档这个会话。",
  "Stop the active or queued Turn before deleting this Session.":
    "先停下正在做或排队的那一轮，再删除这个会话。",
  "Stop the active workflow before deleting this Session.":
    "先停下正在做的论文任务，再删除这个会话。",
  "Remove the Automation attached to this Session first.":
    "有一个自动化在用这个会话，先删除那个自动化。",
  "Pause or finish the active Goal before deleting this Session.":
    "先暂停或完成当前目标，再删除这个会话。",
  "This Session has its own copy of the folder. Remove it in Review, under Changes, before deleting the Session.":
    "这个会话有自己的工作树。先在审查面板的“变更”里移除它，再删除会话。",
  "This Session is still used by a terminal, the CLI, a test run, or a change to its worktree. Close it or let it finish, then try again.":
    "终端、命令行、测试或工作树操作还在用这个会话。先关掉或等它结束，再试一次。",
  "This Session has an incomplete deletion record. Run DeepCode diagnostics before modifying it.":
    "这个会话上次没有删干净。先运行 DeepCode 诊断，再改动它。",
  "This Session already has messages; start a new Session to use a different agent preset.":
    "这个会话已经有消息了。要用别的智能体预设，请新建会话。",
  "This Session's file is on disk but can't be read right now (it may be locked, still syncing, or damaged). Nothing was deleted.":
    "这个会话的文件还在，但现在读不出来（可能被占用、正在同步或已损坏）。没有删除任何东西。",
  "DeepCode has not loaded this Session since it started. Send a message first; after that it can be compacted.":
    "DeepCode 启动后还没有载入这个会话。先发一条消息，然后就能压缩上文。",
  "This conversation is still too short to compact.": "对话还太短，不用压缩。",
  "Compaction could not produce a useful summary. The conversation is unchanged.":
    "没能写出有用的摘要，对话没有变。",
  "Compaction would not shrink the conversation. The conversation is unchanged.":
    "压缩后不会变短，所以对话没有变。",
  "Compaction is unavailable while a Turn is active.": "这一轮做完之前，不能压缩上文。",
  "Compaction is unavailable while DeepCode is shutting down.":
    "DeepCode 正在关闭，现在不能压缩上文。",
  "cannot clear context while a Turn is active": "这一轮做完之前，不能清空上文。",
  "input may contain at most {count} characters": "一条消息最多 {count} 个字符。",
  "Turn input mailbox is full": "补充的话太多了，等 DeepCode 读完再说。",
  "a turn may select at most {count} Skills": "一次最多选 {count} 个技能。",
  "This folder has no {file}": "这个文件夹里没有 {file}。",
  "a managed Skill named {name} already exists": "已经有一个叫 {name} 的技能了。",
  "Skill not found: {skill}": SKILL_GONE,
  "Skill is no longer available: {skill}": SKILL_GONE,
  "Skill is disabled: {name}": "技能 {name} 已停用。",
  "Skill is invalid: {name}: {reason}": "技能 {name} 用不了：{reason}",
  "Skill source must not be a symlink": "这个文件夹是符号链接，请选它指向的那个文件夹。",
  "Skill imports may not contain symlinks: {path}":
    "这个文件夹里有符号链接，不能导入：{path}",
  "Skill import exceeds {count} files": "这个文件夹里的文件太多，最多 {count} 个。",
  "Skill resource exceeds {count} bytes: {file}": "文件 {file} 太大，最多 {count} 字节。",
  "Skill import exceeds {count} total bytes": "这个文件夹太大，最多 {count} 字节。",
  "Skill catalog is limited to {count} entries; remaining directories were not loaded":
    "最多读取 {count} 个技能，其余的文件夹没有读。",
  "{source} Skill provider returned an invalid resource: {reason}":
    "这个技能读不了：{reason}",
  "{path}: SKILL.md exceeds {count} bytes": "{path}：SKILL.md 超过了 {count} 字节。",
  "{path}: SKILL.md must open with a YAML frontmatter block":
    "{path}：SKILL.md 开头要有一段 YAML，用两行 --- 包起来。",
  "{path}: invalid YAML frontmatter: {reason}":
    "{path}：SKILL.md 开头的 YAML 写错了：{reason}",
  "{path}: frontmatter must be a mapping":
    "{path}：SKILL.md 开头的 YAML 要写成“名称: 内容”。",
  "{path}: Skill {name} needs a description": "{path}：技能 {name} 缺少 description（说明）。",
  "{path}: description exceeds {count} characters":
    "{path}：description（说明）超过了 {count} 个字符。",
  "{path}: Skill {name} has no instructions": "{path}：技能 {name} 没有正文。",
  "{path}: Skill name must be 1-80 characters": "{path}：技能名称要有 1 到 80 个字符。",
  "{path}: Skill name may contain letters, numbers, '.', '_' and '-'":
    "{path}：技能名称只能用字母、数字、“.”、“_”和“-”。",
  "{path}: allowed-tools must be a list or CSV":
    "{path}：allowed-tools 要写成列表，或用逗号隔开。",
  "{path}: allowed-tools exceeds {count} entries":
    "{path}：allowed-tools 最多写 {count} 项。",
  "{path}: ignored allowed-tools entry {entry}":
    "{path}：没有用上 allowed-tools 里的 {entry}。",
  "{path}: allowed-tools entry {entry} allows all of {tool}; argument patterns are not enforced":
    "{path}：allowed-tools 里的 {entry} 会放行整个 {tool}，括号里的限制不起作用。",
  // Those of a plugin keep to a stricter standard.
  "{path}: Agent Skill name must be a string": "{path}：技能名称必须是文字。",
  "{path}: Agent Skill name must be 1-64 lowercase letters, numbers, or hyphens without leading, trailing, or consecutive hyphens":
    "{path}：技能名称只能用小写字母、数字和单个短横线，不能以短横线开头或结尾，最多 64 个字符。",
  "{path}: Agent Skill name {name} must match directory {folder}":
    "{path}：技能名称 {name} 要和文件夹名 {folder} 一样。",
  "{path}: Agent Skill description must be a non-empty string":
    "{path}：技能缺少 description（说明）。",
  "{path}: Agent Skill description exceeds {count} characters":
    "{path}：description（说明）超过了 {count} 个字符。",
  "{path}: Agent Skill compatibility must be a 1-{count} character string":
    "{path}：compatibility 要是 1 到 {count} 个字符的文字。",
  "{path}: Agent Skill license must be a string": "{path}：license 必须是文字。",
  "{path}: Agent Skill metadata must map strings to strings":
    "{path}：metadata 里的名称和内容都必须是文字。",
  "{path}: Agent Skill allowed-tools must be a space-delimited string":
    "{path}：allowed-tools 要写成一行，用空格隔开。",
  "{path}: Agent Skill allowed-tools cannot be empty when declared":
    "{path}：写了 allowed-tools 就不能留空。",

  // Projects and folders
  "project not found: {project}": "这个项目已经不在列表里了。",
  "project path does not exist: {path}": "找不到项目文件夹，它可能被移走或删除了：{path}",
  "project path is not a directory: {path}": "这不是文件夹：{path}",
  "project path must be a directory": "请选择一个文件夹。",
  "thread workspace does not exist: {path}": FOLDER_GONE,
  "workspace path does not exist: {path}": FOLDER_GONE,
  "workspace no longer exists": "找不到这个会话的文件夹，它可能被移走或删除了。",
  "worktree no longer exists": "找不到这个会话的工作树，它可能被移走或删除了。",
  "folder does not exist: {path}": "没有这个文件夹：{path}",
  "folder cannot be read: {path}": "这个文件夹读不了：{path}",
  "folder path must be absolute: {path}": "请填写完整的文件夹路径：{path}",
  "not a folder: {path}": "这不是文件夹：{path}",
  "A Session in this project is still at work. Stop it first, then remove the project from the list.":
    "这个项目里还有会话在做事。先停下它，再把项目从列表移除。",
  "An automation in this project still runs on a schedule. Pause it first, then remove the project from the list.":
    "这个项目里还有按时运行的自动化。先暂停它，再把项目从列表移除。",
  "project must be trusted for this operation": TRUST_FIRST,
  "project must be trusted for worktree changes": TRUST_FIRST,
  "project must be trusted before agent execution": TRUST_FIRST,
  "project must be trusted before an automation can be created": TRUST_FIRST,
  "project must be trusted before an automation is enabled": TRUST_FIRST,
  "project must be trusted before its settings can be changed": TRUST_FIRST,
  "project must be trusted before its MCP config can be changed": TRUST_FIRST,
  "project must be trusted before project Skill changes": TRUST_FIRST,

  // Worktrees, files and tests
  "worktree has uncommitted changes; force must be explicit": "工作树里有还没提交的改动。",
  "cannot change worktree while a Turn is active": "这一轮做完之前，不能改动工作树。",
  "worktree isolation requires the opened Project to be the Git root":
    "只有项目文件夹是 Git 仓库的最上层时，才能用独立工作树。",
  "worktree could not be set up: {reason}": "没能建好工作树：{reason}",
  "This repository has no commit yet. Make a first commit, then try again.":
    "这个仓库还没有提交过。先提交一次，再试。",
  "This Session's folder is being removed. Open the terminal again when that is done.":
    "正在移除这个会话的工作树，等它结束后再打开终端。",
  "This Session works in the project folder again, but its own folder could not be deleted completely. Delete what is left of it yourself: {path}":
    "这个会话已经回到项目文件夹里工作，但它的工作树没能全部删掉。请自己删除剩下的部分：{path}",
  "The Git repository of this Session's own folder was moved or deleted, so DeepCode cannot tell what in the folder was not committed. Put it back first: {path}":
    "这个工作树所属的 Git 仓库被移走或删除了，DeepCode 没法判断里面还有哪些改动没提交。请先把仓库放回原处：{path}",
  "project folder does not exist: {path}": "找不到项目文件夹，它可能被移走或删除了：{path}",
  "owned worktree no longer exists": "这个工作树已经不在了。",
  "file changed since it was read": "你打开之后，这个文件又被改过。",
  "file changed while the edit was being saved": "保存的时候，这个文件又被改过。",
  "expected file no longer exists": "这个文件已经不在了。",
  "the selected change changed since it was reviewed": "你看过之后，这处变更又变了。",
  "the selected change no longer exists": "这处变更已经不在了。",
  "cannot edit a file while the thread turn is active": "这一轮做完之前，不能编辑文件。",
  "cannot discard changes while the thread Turn is active":
    "这一轮做完之前，不能丢弃变更。",
  "file not found: {path}": "找不到文件：{path}",
  "binary file cannot be displayed as text: {path}": "这不是文本文件，没法显示：{path}",
  "file is not valid UTF-8 text: {path}": "这个文件不是 UTF-8 文本，没法显示：{path}",
  "desktop edits are limited to {count} bytes": "这里只能编辑 {count} 字节以内的文件。",
  "This folder is not managed by Git.": "这个文件夹没有用 Git 管理。",
  "Git command timed out": "Git 没有及时做完，请再试一次。",
  "Git output exceeds the configured limit": "改动的文件太多，Git 列不完。",
  "tests are already running in this folder": "这个文件夹里已经在跑测试了。",
  "cannot run verification while a Turn is active": "这一轮做完之前，不能跑测试。",
  "terminal could not start: {reason}": "终端没能打开：{reason}",
  "maximum terminal session count reached": "开着的终端太多了，先关掉一个。",
  "terminal is no longer writable": "这个终端已经关闭。",
  "Remove files you no longer need from {folder} before adding more (64 MiB in all)":
    "上传的文件合计最多 64 MiB。先从 {folder} 里删掉不再需要的，再加新的。",

  // Settings
  "the configuration changed since it was read — reload settings and retry":
    "没有保存：设置刚刚在别处有变动，请再试一次。",
  "Invalid JSON in {path}: {reason}": "{path} 的 JSON 写错了：{reason}",
  "Invalid setting in {path}: {reason}": "{path} 里有一项设置不对：{reason}",
  "Top-level of {path} must be a JSON object (got {type})":
    "{path} 的最外层必须是一个 JSON 对象。",
  "Full access and turning the sandbox off are user-scoped only: a project's config file belongs to its repository":
    "完全访问和关闭沙箱只能存到你自己的设置里：项目的配置文件属于它的仓库。",
  "a project's default access cannot be less strict than your own: change the default in your user settings":
    "项目的默认权限不能比你自己的更宽。请改你自己的默认权限。",

  // Model providers
  "Could not match a configured provider for model '{model}'. Configure a connection in Desktop Settings or with `deepcode provider set`.":
    "没有接好的提供方能用模型“{model}”。请到“设置 > 模型”里接一个。",
  "No model configured for phase '{phase}'": "还没有选模型。请到“设置 > 模型”里选一个。",
  "Unknown LLM connection '{name}'": "提供方“{name}”已经不在了。请换一个。",
  "LLM connection '{name}' is disabled": "提供方“{name}”已关闭。请打开它，或换一个。",
  "LLM connection '{name}' has no credential. Sign in with `deepcode provider login {id}`.":
    "提供方“{name}”还没有登录。请到“设置 > 模型”里登录。",
  "LLM connection '{name}' has no key or no address. Save a key with `deepcode provider set {id} --api-key`, and the address with `--api-base` if it is your own. Those in a project's deepcode_config.json are not used.":
    "提供方“{name}”还没有填密钥或地址。请到“设置 > 模型”里填上；写在项目 deepcode_config.json 里的不会被使用。",
  "LLM connection '{name}' changed after this Turn was accepted. Retry with the current Session selection.":
    "这一轮开始之后，提供方“{name}”的设置变了。请重试。",
  "connection id must use 1-64 lowercase letters, numbers, '.', '_' or '-'":
    "内部编号只能用小写字母、数字、“.”、“_”和“-”，最多 64 个字符。",
  "Enter the API key to try it with an unsaved base URL; the saved key is only sent to the saved base URL":
    "地址改过还没保存，要试就得重新填密钥：存好的密钥只会发给存好的地址。",
  "Use provider login for OAuth connections, or select API-key authentication":
    "用账号登录的提供方不需要填密钥。要用密钥，请改用密钥认证。",
  "Anthropic Messages requires an API key": "Anthropic 协议需要密钥。",
  "The selected model is declared not to support image input": "选的模型看不了图片。",
  "Could not connect to the server ({reason})": "连接不上服务器（{reason}）。",
  "The key or a header holds a character that cannot be sent":
    "密钥或请求头里有不能发送的字符，比如换行。",
  "The address must start with http:// or https://": "地址要以 http:// 或 https:// 开头。",
  "The server did not answer in time": "服务器没有及时回答。",
  "The server did not accept the key, or needs one (HTTP {status})":
    "服务器不接受这个密钥，或者需要一个密钥（HTTP {status}）。",
  "HTTP {status} from model catalog": "读取模型列表时服务器返回 HTTP {status}。",
  "The server answered with something other than a model list":
    "服务器回答的不是模型列表。",
  "provider returned an empty model catalog": "提供方给出的模型列表是空的。",
  "No API credential is configured": "还没有填密钥。",
  "This connection is turned off": "这个提供方已关闭。",
  "The provider rejected the API credential": "提供方不接受这个密钥。",
  "The credential does not have access to this model": "这个密钥不能用这个模型。",
  "The endpoint or selected model was not found": "地址不对，或者没有这个模型。",
  "The model verification request timed out": "模型没有及时回答。",
  "The provider reported a rate, quota, or balance limit":
    "提供方说请求太频繁、额度用完或余额不足。",
  "The provider is temporarily unavailable": "提供方暂时不可用。",
  "DeepCode could not connect to the model endpoint": "连接不上模型服务器。",
  "The provider rejected the model verification request": "提供方拒绝了这次检查请求。",
  // The steps of a check stand side by side, so also those that went well.
  "Credential resolved from the configured environment variable": "密钥来自环境变量。",
  "Credential loaded from DeepCode private storage": "用的是保存好的密钥。",
  "Credential loaded from legacy DeepCode configuration": "用的是旧配置文件里的密钥。",
  "This connection does not require a credential": "不需要密钥。",
  "No key is saved, so none was sent": "没有保存密钥，这次没带密钥去试。",
  "Unsaved credential supplied for this verification only":
    "只在这次检查里用刚填的密钥，还没有保存。",
  "Credential bound to the signed-in OpenRouter account": "用的是登录的 OpenRouter 账号。",
  "Discovered {count} models": "找到 {count} 个模型。",
  "Manual model list; no catalog request was sent": "模型是自己填的，没有去查列表。",
  "The provider model catalog could not be verified": "没能读到提供方的模型列表。",
  "Not checked": "没有检查。",
  "Choose a model to run a minimal verification request": "选一个模型才能检查。",
  "The provider accepted a real inference request": "模型回答了一次真实的请求。",
  "Model declared without tool calling; Agent compatibility cannot be established":
    "模型标明不支持调用工具，没法确认它能不能干活。",
  "Tool calling is disabled": "没有开启调用工具。",
  "Text stream checked": "检查了逐字输出。",
  "Expected one completed tool call": "模型没有像要求的那样调用一次工具。",
  "The tool call name, ID or arguments were invalid": "模型调用工具时，名称、编号或参数不对。",
  "One valid tool call executed by the local verification function":
    "模型正确调用了一次测试工具。",
  "The model did not consume and reproduce the tool result": "模型没有用上工具给它的结果。",
  "The model consumed the tool result with production reasoning-history serialization":
    "模型用上了工具给它的结果。",
  "Text deltas received": "文字是一点点送来的。",
  "No text deltas received": "文字没有一点点送来。",
  "Provider reasoning deltas observed and history accepted": "收到了推理内容，带着它也能继续。",
  "No reasoning deltas observed; reasoning remains unverified":
    "没有收到推理内容，还不能确定它会不会推理。",
  "Image input is not explicitly declared": "没有标明能看图片，所以没有检查。",
  "Image request accepted; visual understanding is not evaluated":
    "模型收下了带图片的请求；看得懂多少没有检查。",
  "Compatibility verification exceeded its 90 second budget": "检查超过 90 秒，没有做完。",
  "Compatibility verification could not be completed": "检查没能做完。",
  "An earlier stage did not complete": "有一步没通过，所以这一步没有做。",
  "Error calling LLM: {reason}": "调用模型失败：{reason}",
  "Sorry, I encountered an error calling the AI model.": "调用模型时出错了。",
  "Chat stream ended before its terminal event": "回答还没说完，连接就断了。",
  "Responses stream ended before its terminal event": "回答还没说完，连接就断了。",
  "timed out after {seconds}s": "等了 {seconds} 秒没有回答",
  "stream stalled for more than {seconds} seconds": "超过 {seconds} 秒没有新内容",
  "Hint: this is a local model endpoint. Check that the local server is reachable at {url}, and if you are using a proxy/tunnel, make sure it can reach your local Ollama/vLLM service instead of routing localhost through the remote host.":
    "提示：这是本机的模型服务。请确认 {url} 能访问；如果开了代理，请让本机地址不走代理。",
  "Unknown or expired provider login": "这次登录已过期，请重新登录。",
  "Provider authorization could not be completed": "登录没能完成，请再试一次。",
  "The provider rejected or could not complete authorization": "登录没能完成，请再试一次。",
  "The provider returned an invalid authorization response": "登录没能完成，请再试一次。",
  "The provider returned no verifiable account identity": "登录没能完成：提供方没有说明是哪个账号。",
  "This login was cancelled or superseded": "这次登录已取消，或被另一次登录取代。",
  "A different account was selected. Disconnect the existing account before switching.":
    "选了另一个账号。要换账号，请先退出现在的账号。",

  // MCP servers
  "The hidden value of {place} cannot be kept here. Type it again.":
    "隐藏的值（{place}）没法原样保留，请重新填写。",
  "The URL holds {hidden} in place of a hidden value. Type the whole URL.":
    "地址里的 {hidden} 代替了隐藏的内容，请填写完整地址。",
  "invalid MCP server configuration: {reason}": "MCP 服务器的设置不对：{reason}",
  "MCP server name must be 1-80 letters, numbers, dots, dashes, or underscores":
    "MCP 服务器的名称只能用字母、数字、点、短横线和下划线，最多 80 个字符。",
  "HTTP MCP server url must use http or https": "地址必须以 http 或 https 开头。",
  "This MCP server is new or was changed. Look at what it runs now in the list of MCP servers, then turn it on there or by the ID it shows.":
    "这个 MCP 服务器是新加的，或者刚被改过。先在 MCP 服务器列表里看清它现在会运行什么，再在那里打开，或者用列表里给出的 ID 打开。",
  "MCP server is already configured: {name}": "已经有这个 MCP 服务器了：{name}",
  "unknown MCP server: {name}": "没有这个 MCP 服务器：{name}",
  "Environment variable {name} required by MCP server {server} is not set":
    "MCP 服务器“{server}”需要环境变量 {name}，但它还没有设置。",
  "The value for {name} is not a usable key": "{name} 的值不能当作密钥用。",
  "Keys are kept for your own servers and plugins, not for a project's servers. Set the variable in the environment instead":
    "DeepCode 只为你自己的服务器和插件保存密钥，不为项目的服务器保存。请改用环境变量。",
  "MCP authorization timed out": "等登录等得太久了，请再试一次。",
  "MCP authorization cancelled": "登录已取消。",

  // Plugins
  "Could not download from {url}: {reason}": "没能从 {url} 下载：{reason}",
  "Git is needed to download plugins": "下载插件需要先装好 Git。",
  "The download took too long. Try again": "下载太久了，请再试一次。",
  "There is no plugin here. A plugin has a plugin.json, .claude-plugin/plugin.json or .codex-plugin/plugin.json":
    "这里没有插件。插件里要有 plugin.json、.claude-plugin/plugin.json 或 .codex-plugin/plugin.json。",
  "There is no plugin catalog at this address": "这个地址没有插件目录。",
  "The plugin catalog lists no plugins": "这个插件目录是空的。",
  "Enter owner/repo or an https:// address without a password in it":
    "请填写“所有者/仓库”，或不带密码的 https:// 地址。",
  "Enter the address of a GitHub repository": "请填写 GitHub 仓库的地址。",
  "Not a branch, tag or commit: {value}": "没有这个分支、标签或提交：{value}",
  "Not a folder in the repository: {value}": "仓库里没有这个文件夹：{value}",
  "The repository has no folder {path}": "仓库里没有这个文件夹：{path}",
  "This catalog has no plugin named {name}": "这个目录里没有叫“{name}”的插件。",
  "The catalog this plugin came from was removed": "这个插件来自的目录已经移除了。",
  "The catalog no longer offers this plugin": "目录里已经没有这个插件了。",
  "This preview has expired. Open the plugin again": "预览已过期，请重新打开这个插件。",
  "This is too large for a plugin. Point at the plugin's own folder":
    "这里的内容太大，不像是一个插件。请指到插件自己的文件夹。",
  "Another plugin named {name} is already added from {path}":
    "已经从 {path} 加过一个叫“{name}”的插件了。",
  "Plugin is already registered: {name}": "已经加过这个插件了：{name}",
  "Plugin directory is already registered: {path}": "已经加过这个文件夹了：{path}",
  "This folder has no plugin.json": "这个文件夹里没有 plugin.json。",

  // Automations and Goals
  "This automation is at work. Stop it first, or wait until it is done.":
    "这个自动化正在做事。先停下它，或者等它做完。",
  "automation changed concurrently; refresh and retry":
    "这个自动化刚刚在别处改过，请刷新后再试。",
  "automation name must be at most {count} characters": "自动化的名称最多 {count} 个字符。",
  "automation prompt must be at most {count} characters": "自动化要做的事最多写 {count} 个字符。",
  "The Automation was durably created, but its Session is not ready yet. Refresh or reopen DeepCode; do not retry Create.":
    "自动化已经建好，但它的会话还没准备好。请刷新或重新打开 DeepCode，不要重复新建。",
  "Goal objective may contain at most {count} characters": "目标最多 {count} 个字符。",
  "Goal no longer exists": "这个目标已经不在了。",
  "Stopped: the last {count} automatic Turns did no work. Resume the Goal to keep working.":
    "已停下：最近 {count} 轮自动继续都没做任何事。恢复目标就会接着做。",
  "Stopped: the last {count} automatic Turns had no step that succeeded. Resume the Goal to keep working.":
    "已停下：最近 {count} 轮自动继续没有一步成功。恢复目标就会接着做。",
  "Stopped after {count} automatic continuations without a Goal decision; resume the Goal to keep working.":
    "已停下：自动继续了 {count} 轮，智能体一直没说目标有没有达成。恢复目标就会接着做。",
  "The plan was not changed: {reason}": "计划没有改成，还是原来那份：{reason}",
  "missing required sections: {names}": "缺少必需的部分：{names}",
  "YAML issue: {reason}": "YAML 写错了：{reason}",
  "Maximum modification rounds reached ({count}); approve, replace manually, or cancel.":
    "计划最多改 {count} 次，已经到上限了。请同意这份计划，或者取消。",
  "missing YAML frontmatter block": "文件开头要有一段 YAML，用两行 --- 包起来。",
  "invalid YAML frontmatter: {reason}": "文件开头的 YAML 写错了：{reason}",
  "frontmatter must be a mapping": "文件开头的 YAML 要写成“名称: 内容”。",
  "Invalid plugin.json: {reason}": "plugin.json 写错了：{reason}",

  // Voice
  "Voice input is not configured. Add a dictation block with the Parakeet endpoint to your DeepCode config.":
    "语音输入还没有设置。请在 DeepCode 的配置文件里加上 dictation 一段，填好 Parakeet 的地址。",
  "Voice input could not be transcribed. Check that the dictation endpoint is running, then try again.":
    "没能把语音转成文字。请确认语音服务在运行，再试一次。",

  // Companions
  "A new pet needs a picture": "新宠物需要一张图片。",
  "The picture is larger than 20 MB": "图片超过了 20 MB。",
  "Its picture is larger than 20 MB": "它的图片超过了 20 MB。",
  "Its picture must be a PNG, WebP or plain SVG file":
    "它的图片必须是 PNG、WebP 或普通的 SVG 文件。",
  "This pack cannot be read": "这个宠物包读不了。",
  "This pack holds no pet picture": "这个宠物包里没有宠物图片。",

  // The connection to the service
  "DeepCode needs to upgrade its local database, which an older DeepCode still has open. Close other DeepCode windows, run `deepcode service restart`, then try again.":
    "DeepCode 要升级本地数据库，但旧版 DeepCode 还开着它。请先关掉其他 DeepCode 窗口，运行 `deepcode service restart`，再试一次。",
  "The DeepCode service did not answer within {seconds}s; it may be busy. Try again in a moment.":
    "DeepCode 服务 {seconds} 秒内没有回答，可能正忙。请稍后再试。",
  "The DeepCode service did not confirm this request within {seconds}s; it may still complete. Check the current state before retrying.":
    "DeepCode 服务 {seconds} 秒内没有确认这次操作，它可能还会做完。重试前请先看看现在的情况。",
  "Service response was lost. Reconnect and inspect the current state before retrying.":
    "没收到服务的回答。请重新连接，看看现在的情况再决定要不要重试。",
  "Service disconnected; request was not sent": "没有连上服务，请求没有发出。",
  "Too many pending service requests": "同时发出的请求太多，等前面的完成再试。",
  "Request exceeds the service message limit": "一次发送的内容太多，请分几次发送。",
  "internal error": "DeepCode 内部出错了，详情在服务的日志里。",
  "Connection lost; the service may still be running": "连接已断开，服务可能仍在运行。",
  "Not connected; the request was not sent": "没有连上服务，请求没有发出。",
  "Too many pending requests": "同时发出的请求太多，等前面的完成再试。",
  "The response timed out; the task may still be running":
    "等待回应超时，任务可能仍在运行。",
  "{method} may have been applied. Reconnect and inspect its state before trying again.":
    "上一个操作可能已经生效。请重新连接，看看现在的情况再决定要不要重试。",

  // How a test run went. Last, since "{label} timed out" also fits others above.
  "{label} passed": "{label} 通过",
  "{label} timed out": "{label} 超时",
  "{label} failed with exit code {code}": "{label} 没通过，退出码 {code}",
};

const SENTENCES = Object.entries({ ...LIBRARY_TEXT, ...SERVICE_TEXT }).map(
  ([english, chinese]) =>
    [
      new RegExp(
        `^${english
          .replace(/[\\^$.*+?()[\]|]/g, "\\$&")
          .replace(/\{(\w+)\}/g, "(?<$1>.+?)")}$`,
      ),
      chinese,
    ] as const,
);

/** A sentence of the service in the language of the interface. */
export function serviceText(message: string): string {
  if (i18n.language !== "zh-CN") return message;
  return message
    .split("\n")
    .map((line) => {
      for (const [sentence, chinese] of SENTENCES) {
        const found = sentence.exec(line);
        if (found) {
          return chinese.replace(/\{(\w+)\}/g, (_, name: string) =>
            // It may hold the reason, a sentence of its own.
            serviceText(found.groups?.[name] ?? ""),
          );
        }
      }
      return line;
    })
    .join("\n");
}
