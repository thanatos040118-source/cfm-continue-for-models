# 在腾讯 WorkBuddy 里使用 CFM · v0.6.0

**先用项目 Skill。** 适用于能访问同一项目和 Python 的 WorkBuddy 桌面端。已用本地面板、检查器和合成事件验证。尚未在 WorkBuddy 桌面客户端确认技能加载、模型执行和自动继续。

## 首次安装

1. 解压[通用 Skill 包](https://github.com/thanatos040118-source/cfm-continue-for-models/releases/download/v0.6.0/cfm-skill-v0.6.0.zip)或取[多端包](https://github.com/thanatos040118-source/cfm-continue-for-models/releases/download/v0.6.0/cfm-hosts-v0.6.0.zip)中的 `A/cfm`。也可以使用源码里的 `skills/cfm`。把整个 `cfm` 文件夹复制到项目的 `.codebuddy/skills/`。最后应能看到 `.codebuddy/skills/cfm/SKILL.md` 和 `.codebuddy/skills/cfm/scripts/workbuddy.py`。只保留一份。已有副本先检查本地改动。
2. 在 WorkBuddy 打开**该项目根目录**，审阅工作区信任提示。在技能选择器确认有 `cfm`。此路径见[腾讯的项目级代码开发配置](https://www.codebuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Project)。
3. 准备带 SQLite 的 Python 3.9+。Windows 双击项目内 `cfm` 目录的「打开持续模式.cmd」。其他系统在项目根运行 `python3 -I -B -X utf8 .codebuddy/skills/cfm/scripts/panel.py`。核对面板顶端的项目名称。首次使用时目标为「仅本地检查器」。

也可在源码根用安装器预览。确认路径后，在同一命令末尾加 `--apply` 才会写入。安装器遇到同名副本会退出。

```sh
python -B -X utf8 tools/host_skill.py workbuddy --root "/path/to/project"
```

## 日常使用

点亮 **∞**，在目标对话选中 `cfm`，说清要做的任务。例如在有现成验收脚本的测试项目中发送下面这句话。

> 用本项目已开启的 CFM 开关，修复金额校验。运行已有的 verify.py 验收，不要改测试。通过后停下，说明修改和结果。

项目 Skill 会读取当前开关和既有任务。它不能接手已绑定某个会话的任务，也不会替你打开开关。**仅本地方式不识别对话身份**，请只在一个可信对话中使用。执行中查看面板的验收次数。关闭 ∞ 可阻止后续 CFM 检查。已开始的请求需在客户端单独停止。只读任务、没有验收或没有实际修复时，不能把“已开启”当成完成证据。

如果你选择 WorkBuddy 的[添加技能 → 上传技能](https://www.codebuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Skills-Market)，使用只含一个 `cfm/` 目录的 Skill ZIP。此方式按应用的用户级设置管理。避免与项目副本重复安装。应用管理的副本无法从项目布局读取本地开关，请在解压出的 CFM 面板选好项目，打开「仅本地检查器」，点亮 ∞ 后从「高级设置 → 复制接入说明」取出本次设置，核对路径后与任务一同发送。不能访问同一项目或解释器时只能使用文字指引。

## 可选的会话接入（实验）

<img src="images/workbuddy-on.png" width="465" alt="使用合成 WorkBuddy 会话的本地 CFM 面板，已返回设置">

图中是本地 CFM 面板和合成会话。只有桌面版本**支持并获准使用命令钩子**时，才需要下面的设置。腾讯的[桌面插件说明](https://www.codebuddy.cn/docs/workbuddy/Plugins)列出 Hook 类别。具体事件格式参考 [CodeBuddy CLI 文档](https://www.codebuddy.cn/docs/cli/hooks)及社区记录的[输入事件](https://github.com/EverMind-AI/SkillCorpus/blob/main/skillcorpus_plugin/plugin-workbuddy/README.md)和[停止事件](https://github.com/renky1025/agent-skills#33-workbuddy-context-handoff-hook-based-context-handoff-gate-for-the-desktop-runtime)。不同版本、企业策略和客户端可能有差异。

1. 先结束旧任务。进入「高级设置 → 接入 Agent → WorkBuddy（实验）→ 生成配置 → 查看」。CFM 只在当前项目保存 `.verify-and-continue/workbuddy-hooks.json` 及本地收据。文件含本机路径，不要提交到 Git 或上传市场。
2. 如果已有自己维护、仅供本机使用的可信插件，可将片段中三个事件的条目分别加入插件 `hooks/hooks.json` 的同名数组。保留原配置，避免重复加载。审阅每条命令，按宿主流程启用插件、重开项目。Windows 命令按 Git Bash 格式生成。CFM 不会替你修改全局设置或信任选项。无法确认加载位置或组织不允许时，请用项目 Skill。
3. 打开目标对话。会话出现后，按最近活动时间和短标识选择并保存。点亮 ∞，再发送任务。不要同时使用其他自动重试器。

| 看到的状态 | 可以确认什么 |
|---|---|
| 已生成配置，找不到会话 | 只确认片段已保存。检查当前项目路径、插件加载、权限和客户端版本 |
| 已返回设置 | CFM 已向选中的会话返回指令。查看实际验收次数确认是否执行 |
| 高级设置提示缺少本轮标识 | 仅提供上下文，本轮不会主动阻止收尾 |
| 高级设置提示已请求续跑 | CFM 已返回一次继续请求。是否实际继续需在对话中核对 |
| 上次验收通过 · 已关闭 | 本地最终检查已通过。结论限于实际检查过的内容 |

**事件边界**　`UserPromptSubmit` 与 `Stop` 需要同一项目、主会话及相同的非空 `generation_id`。没有标识的输入仍可收到设置，不用其他 ID 猜测。Stop 事件省略工作目录时，仅接受在已绑定项目根目录实际启动的命令。需 `stop_hook_active` 明确为假、出现新证据且开关和限制允许，CFM 才返回一次 `{"continue":false,"reason":"…"}`。明确的子代理、错误、中断、后台工作、过期标识或重复事件不会触发继续。识别到相同会话的恢复或压缩事件时，仅可重取之前送达的控制信息。

CFM 按项目和会话保存请求标识的摘要，已登记的输入跨任务重发也不会接管新任务。首次收到的事件若缺少时序信息，无法仅凭随机标识推定先后。避免同一会话同时发送多项任务。

缺少标识的输入不会延长计时、唤醒等待或切换本地开关。识别到停词时，CFM 告知 Agent 停止并暂时禁止旧请求继续。请同时在面板关闭 ∞，已经运行的外部操作要在相应客户端停止。

**移除**　先关 ∞。使用钩子时，先在宿主移除自己加入的条目，重载后在 CFM 归档该配置。项目 Skill 可以单独移到项目外保留。应用上传的副本在应用内管理。任务记录保存在项目的 `.verify-and-continue/`，请保护本地隐私。

## 帮忙验证

可从源码根执行以下离线测试。它们不登录账号，不向模型提交任务。

```sh
python -B -X utf8 -m unittest tests.test_workbuddy -v
```

欢迎在 [GitHub 兼容性征集帖](https://github.com/thanatos040118-source/cfm-continue-for-models/issues/1) 留下系统、WorkBuddy 版本、个人版或企业版、接入方式和做到哪一步。分开标注“看到技能”“收到设置”“实际验收”“请求续跑”“客户端继续”和“最终通过”。不必为反馈付费测试。请勿贴原始事件、聊天、面板网址、路径、密钥或完整配置。
