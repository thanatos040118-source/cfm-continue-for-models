# Continue for Models · 八种 Agent 的接入方式

**CFM v0.6.0**　|　[开关使用说明](https://github.com/thanatos040118-source/cfm-continue-for-models/blob/v0.6.0/skills/cfm/references/panel.md)　|　[下载 v0.6.0](https://github.com/thanatos040118-source/cfm-continue-for-models/releases/tag/v0.6.0)

**新接入**　[WorkBuddy](https://github.com/thanatos040118-source/cfm-continue-for-models/blob/v0.6.0/docs/workbuddy.md) 用 `A/cfm`，桌面实际加载仍需确认。[DSH](https://github.com/thanatos040118-source/cfm-continue-for-models/blob/v0.6.0/docs/dsh.md) 用 `B/cfm`，Windows 旧配置需重新生成才能采用新的超时。欢迎[反馈兼容性或申请新适配](https://github.com/thanatos040118-source/cfm-continue-for-models/issues/1)。

想先试开关，可用多端包里的 `A/cfm` 或 `B/cfm`，两份的面板和脚本相同。Windows 双击「打开持续模式.cmd」或把项目文件夹拖到启动器上。其他系统在该目录运行 `python3 -I -B -X utf8 scripts/panel.py --root "/path/to/project"`。需要带 SQLite 的 Python 3.9+。图形选目录需 Tk。

先选项目和可信的客户端。启用连接后，在客户端重开项目，进入目标对话或发一条普通消息。回到高级设置，按最近活动时间和短标识选择对话并保存。日常只需点亮 **∞** 再发送任务。若不准备接入钩子，选「仅本地检查器」，打开后在高级设置里复制说明，核对后与任务一起发给能访问相同文件的 Agent。

## 1. 各端能做什么

| Agent | 开关如何送到会话 | 有新失败或未完成进展时 |
|---|---|---|
| [Codex](https://learn.chatgpt.com/docs/hooks) | 项目 `.codex/hooks.json`，用户输入时送达。已绑定且已接收的会话可在压缩或恢复时重取设置 | Stop 可请求继续，Interrupt 可暂停关联回合 |
| [Claude Code](https://code.claude.com/docs/en/hooks) | 项目 `.claude/settings.local.json`，用户输入时送达。支持会话压缩或恢复时重取设置 | Stop 可请求继续，需客户端允许钩子 |
| [Antigravity](https://antigravity.google/docs/hooks/) | 项目 `.agents/hooks.json`，用 PreInvocation 处理可识别的顶层对话 | 空闲且正常结束时可请求继续，收到 USER_CANCELED 则暂停 |
| [DeepSeek Harness（DSH）](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/experimental/hooks-codex/README.md) | 手动加载实验性的 Codex 事件桥，使用独立配置 | 事件标识吻合时可请求继续。依赖桥的事件语义 |
| [腾讯 WorkBuddy](https://www.codebuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Project) | 项目 Skill 读取本地开关。也可手动挂载实验性命令钩子 | 仅在输入和 Stop 共享 `generation_id` 时尝试一次。桌面加载与实际续跑待验证 |
| [Stably AI Orca](https://orca.dev/docs/agents/native-chat) | 按当前工作树中的 Codex 或 Claude Code 执行端选择 | 取决于执行端实际加载的钩子。Orca 没有单独的 CFM 续跑器 |
| [Hermes Agent](https://hermesagent.com/docs/user-guide/features/hooks) | 手动合并本机 shell hooks，pre_llm_call 时提供上下文 | 由当前 Agent 自己继续，CFM 不接管回合结束 |
| [OpenClaw](https://docs.openclaw.ai/plugins/hooks) | 可选本机插件在 before_prompt_build 传递设置，按工作区和会话限定范围 | 由当前 Agent 自己继续。收到匹配的 run_stopped 可暂停 |

**验证范围**　以上是代码接入层次。仓库提供离线事件回放、脚本调用与状态测试。正式客户端的信任流程、版本差异、额度、超时和实际模型是否遵守指令，需要在目标环境另测。建议一次只让一个执行器负责重试。启用宿主自带的持续模式时避免叠加另一个循环。

## 2. 四种手动加载的桥

从「高级设置 → 接入 Agent」为当前项目生成配置，点「查看」读取待合并片段。CFM 不自动编辑用户级配置，也不下载插件。生成配置只代表文件已准备好，仍需加载并选择目标会话。

### DSH

[Windows 实测与离线复现](https://github.com/thanatos040118-source/cfm-continue-for-models/blob/v0.6.0/docs/dsh.md) · 安装多端包时选 `B/cfm`，复制到项目的 `.dsh/skills/cfm`。

准备支持 `@deepseek-ai/dsh-hooks-codex` 的 DSH。在插件清单加入面板给出的片段，从项目根目录启动。挂载形式如下。

```yaml
- name: '@deepseek-ai/dsh-hooks-codex'
  config:
    configPath: ./.verify-and-continue/dsh-hooks.json
```

上面是插件列表内的条目。若使用命令行 `--patch`，改用以下增量文件，不要重复挂载。运行目录必须是生成连接的那个项目。

```yaml
- insert:
    - id: cfm-hooks
      name: '@deepseek-ai/dsh-hooks-codex'
      config:
        configPath: ./.verify-and-continue/dsh-hooks.json
```

Windows 版 DSH 启动沙箱和 PowerShell 可能超过 5 秒。v0.6.0 为新生成的 Windows DSH 钩子预留 45 秒。旧配置仍可识别。需要更新时，在旧任务结束后断开并重新生成，再重启客户端。

桥在进程启动时读取配置。CFM 不依赖其 `stop_hook_active` 记录重试次数，另用当前会话、回合与新证据序号去重。缺少回合标识时跳过续跑。不要把这个配置重复挂到别的事件桥。若环境不支持这项实验插件，建议使用 B。

### WorkBuddy

优先把本版 `A/cfm` 复制为项目的 `.codebuddy/skills/cfm`，打开其中的面板。点亮本地 ∞，在 WorkBuddy 中选中 `cfm` 并明确要求使用该项目开关。一次只在一个可信对话中使用。

选择绑定会话时，先确认 WorkBuddy 支持命令钩子。面板生成 `.verify-and-continue/workbuddy-hooks.json`。审阅后，只将对应条目合并到自己维护的本机插件 `hooks/hooks.json`。不建议将带本机路径的配置上传市场。新开项目后选择会话。没有本轮标识时仅返回设置。详见本版 Skill 内的 `references/panel.md`。不要从终端版 CodeBuddy 的配置位置推断桌面端已自动加载。

### Hermes

将 `.verify-and-continue/hermes-hooks.yaml` 中的条目合并到当前用户或当前 profile 的 `config.yaml` 内。已有 `hooks` 段请保留其他条目。重开交互终端，核准本工具对应的命令。使用 `hermes hooks list` 可核对。连接按项目目录、profile、平台和会话 ID 区分。只处理 cli、tui、desktop 的文本输入。切换 profile、变更实际工作目录或重置会话后重新核对绑定。

### OpenClaw

先审阅 `cfm/bridges/openclaw/index.mjs` 和插件清单。该可选插件适用于本机单用户环境。按[插件配置说明](https://docs.openclaw.ai/gateway/config-extensions)合并 `.verify-and-continue/openclaw-entry.json` 里的加载路径和 `cfm-local` 条目。保留其他插件和原有访问限制，不要整份覆盖。若管理员限制插件或会话访问，改用 B。

- 需要用户明确允许 `allowConversationAccess` 且允许[上下文注入](https://docs.openclaw.ai/plugins/hooks/prompt-and-session)。插件代码运行在宿主权限下。默认生成配置限定 `main` 和 `agent:main:main`。一个插件实例只绑定一个本机工作区。
- 需要宿主提供工作区、Agent、会话键、会话 ID 和运行 ID。插件只给 Python 传递标识摘要、工作目录及输入或停止标记。它跳过明确来自远程通道的事件、计划作业和标记为受污染的回合。宿主可能省略通道信息，请勿用于共享网关或对外收件的主会话。
- 重载后在目标会话发送一条普通消息。若会话未出现，请检查插件是否加载、实际工作区路径和宿主版本。不要为了测试而关闭宿主的安全限制。

## 3. 可单独使用的 Skill

从多端包选择 A 或 B，**只复制其中的 `cfm` 文件夹**。最终应该能看到 `目标目录/cfm/SKILL.md`。已有副本先核对版本与本地修改，避免两份同时生效。表中的手动入口用于首次选用 Skill 或在没有钩子时工作。

| 客户端 | 包 | 目标目录 | 可选的手动入口 |
|---|---|---|---|
| [Codex](https://learn.chatgpt.com/docs/build-skills) | A | 项目下 `.agents/skills/` | `$cfm` |
| [Claude Code](https://code.claude.com/docs/en/skills) | B | 项目下 `.claude/skills/` | `/cfm` |
| [Antigravity](https://antigravity.google/docs/skills/) | A | 项目下 `.agents/skills/` | App 或 CLI 用 `/cfm`，IDE 按版本选择 |
| [DSH](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/client/ui-skill/README.md) | B | 项目下 `.dsh/skills/` | `/cfm` 或斜线选择器 |
| [WorkBuddy](https://www.codebuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Skills-Market) | A | 项目下 `.codebuddy/skills/` | 在目标对话的技能选择器选 `cfm` |
| [Orca](https://orca.dev/docs/cli/skills) | 随执行端 | 实际工作树内 Codex 或 Claude Code 所需目录 | 在 Chat 里键入 `/` 并选择执行端的技能 |
| [Hermes](https://hermesagent.com/docs/user-guide/features/skills) | A | 受信任 Git 项目下 `.hermes/skills/` | `/cfm`，需先审阅并信任项目 |
| [OpenClaw](https://docs.openclaw.ai/tools/skills) | B | 该 Agent 工作区内 `skills/` | [`/skill cfm`](https://docs.openclaw.ai/tools/slash-commands) |

A 使用通用格式，Codex 的策略文件关闭隐式调用。B 增加 `disable-model-invocation: true` 与 `user-invocable: true`。宿主能否识别字段取决于版本。所有版本均要求用户明确开启。Codex 和 Antigravity 可共用 A。DSH 与 Hermes 也可能发现共享目录，请留一份合适的副本。Orca 同时开多份工作树时分开选择实际运行目录。

在技能选择器选中 CFM 后，可以直接用自然语言。

> 开启持续模式，修复 CSV 导入失败，保留旧格式。先运行已有测试，再修复并验收。不要改测试、部署或发布。

> 查看当前进度，先暂停。保留已完成工作。

宿主不支持 Skill 时，可在面板里使用仅本地方式。仅对话指引依赖 Agent 自觉执行。只有通过 CFM 检查器发起的验收受它的次数和时间约束。

## 4. 通过源码生成项目副本

在源码根目录运行其中一条，替换项目路径。默认预览，确认后追加 `--apply` 才会写入。工具只创建新的技能目录，不替用户审批、覆盖或合并配置。

```sh
python -B tools/host_skill.py codex --root "/path/to/project"
python -B tools/host_skill.py claude-code --root "/path/to/project"
python -B tools/host_skill.py antigravity --root "/path/to/project"
python -B tools/host_skill.py dsh --root "/path/to/project"
python -B tools/host_skill.py workbuddy --root "/path/to/project"
python -B tools/host_skill.py orca --via codex --root "/path/to/project"
python -B tools/host_skill.py orca --via claude-code --root "/path/to/project"
python -B tools/host_skill.py hermes --root "/path/to/project"
python -B tools/host_skill.py openclaw --root "/path/to/workspace"
```

另有 `portable` 与 `gemini-cli` 目录映射。安装后刷新技能列表或重新进入工作区。卸载时先关闭任务、卸下客户端中的手动片段、断开或归档 CFM 配置，再移动安装目录。旧版 Verify and Continue 用户请先在旧版断开原连接，并保留任务目录的备份。
