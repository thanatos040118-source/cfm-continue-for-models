# Continue for Models (CFM)

**一个 ∞ 开关，让 Agent 在任务没做完时继续工作，在有证据表明完成时停下。**

[下载 v0.6.0 开关](https://github.com/thanatos040118-source/cfm-continue-for-models/releases/download/v0.6.0/cfm-skill-v0.6.0.zip) · [使用说明书](skills/cfm/references/panel.md) · [八种 Agent 接入指南](docs/hosts.md) · [English](README.en.md) · [MIT](LICENSE) · [兼容性反馈](https://github.com/thanatos040118-source/cfm-continue-for-models/issues/1)

**v0.6.0 新增**　[腾讯 WorkBuddy](docs/workbuddy.md) 可用项目 Skill 读取本地开关，桌面端仍需实机反馈。[DeepSeek Harness（DSH）](docs/dsh.md) 改进了 Windows 钩子超时，并附带无需模型账号的复现实验。两者都可从[多端安装包](https://github.com/thanatos040118-source/cfm-continue-for-models/releases/download/v0.6.0/cfm-hosts-v0.6.0.zip)开始。

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/dark.png">
  <img src="docs/images/switch.png" width="476" alt="CFM 的日常面板，项目和目标会话在上方，下方只有一个持续模式开关">
</picture>

比如你让 Agent 修复一个 CSV 导入器。它修好新表头，旧格式的回归测试却失败了。CFM 可以把失败记录交回同一任务，要求它继续修复，等旧格式和新格式都通过再收尾。重复提交相同的失败版本会被拦下。你可以随时暂停。

CFM 借鉴 [Codex 持续模式](https://learn.chatgpt.com/docs/long-running-work)的交互和任务推进方式。它提供本机面板、可移植 Skill 和 Python SDK。面板独立运行，保留客户端的模型、推理强度、审批和订阅设置。界面截图使用本地示例项目和模拟会话。

## 先看一次失败如何收尾

在 [DeepSeek Harness 实机记录](docs/dsh.md)里，同一个提前结束动作遇到两种结果。关掉 ∞，DSH 接受收尾。打开 ∞，DSH 收到新的验收失败，拦下一次收尾，等预设修复通过后结束。**续跑由固定回复验证。** 另一次在线 DeepSeek Flash 任务主动完成了两次验收，在线关组连接失败，无法比较成功率。

从[源码包](https://github.com/thanatos040118-source/cfm-continue-for-models/releases/download/v0.6.0/cfm-source-v0.6.0.zip)或本仓库根目录运行通用示例，无需模型账号。

```sh
python -B -X utf8 -m examples.persistent
```

看到 `status=passed proposals=2 submissions=2 lookups=2` 就跑通了。已安装 DSH 的用户可在同一源码目录中[复跑真实客户端的开关对照](docs/dsh.md)。

## 第一次使用

1. 准备带 SQLite 的 Python 3.9+，建议使用仍受支持的版本。Windows 图形目录选择器需要 Tk。只想先看开关，请完整解压[通用 Skill 包](https://github.com/thanatos040118-source/cfm-continue-for-models/releases/download/v0.6.0/cfm-skill-v0.6.0.zip)。安装到客户端时，按[接入指南](docs/hosts.md)从[多端包](https://github.com/thanatos040118-source/cfm-continue-for-models/releases/download/v0.6.0/cfm-hosts-v0.6.0.zip)选择一份。WorkBuddy 用 `A/cfm`，DSH 用 `B/cfm`。
2. Windows 将项目文件夹拖到 `cfm/打开持续模式.cmd` 上，或双击启动器。Windows 启动器需能找到 `pythonw.exe` 或 `pyw.exe`。打不开时在 `cfm` 目录运行 `python -I -B -X utf8 scripts/panel.py --root "项目目录"`。其他系统在 `cfm` 目录运行 `python3 -I -B -X utf8 scripts/panel.py --root "/path/to/project"`。
3. 使用 [WorkBuddy 项目 Skill](docs/workbuddy.md) 时，打开同一项目，点亮本地 ∞，在一个可信对话中选中 `cfm`，明确要求使用本项目的开关。若使用会话钩子，在「高级设置 → 接入 Agent」按[指南](docs/hosts.md)加载相应配置，重开项目，在目标对话发一条普通消息，再回面板选定并保存该对话。
4. **确认 ∞ 已点亮，再把任务发给目标对话。** 钩子显示「已返回设置」后，请核对验收次数和实际结果。其他仅本地的接入方式，可从高级设置复制接入说明，核对后与任务一起发送。

建议先在项目副本中使用已有测试。关闭 ∞ 会保留进度，阻止后续 CFM 检查和续跑请求。正在运行的模型请求或外部进程需要在原客户端单独停止。退出面板不会改变开关。**暂停期间继续计时**，超过当前窗口后只能新建任务。

## 哪些 Agent 可以用

| 宿主 | 当前接入方式 |
|---|---|
| Codex、Claude Code、Antigravity | 项目级钩子。提供设置，收到新的失败或未完成进展后可请求继续 |
| DeepSeek Harness（DSH） | 通过实验性 Codex 钩子桥接入，需手动加载 |
| [腾讯 WorkBuddy](docs/workbuddy.md) | 在项目中选择 `cfm` 后可读取点亮的 ∞。可选命令钩子按同一请求标识尝试续跑，桌面端待实测 |
| Hermes Agent、OpenClaw | 可选输入钩子或本机插件。任务由宿主自己的执行循环推进 |
| Stably AI Orca | 跟随实际工作树中的 Codex 或 Claude Code 执行端 |

八种宿主都提供 Skill 路线。目前有 [DSH 命令行实测](docs/dsh.md)。其他接入端的验证以本地脚本和合成事件为主。详见[验证范围与复验方法](docs/validation.md)。

用过其中一款，或希望增加其他 Agent？在[兼容性征集帖](https://github.com/thanatos040118-source/cfm-continue-for-models/issues/1)留一条评论即可。写上客户端和版本、系统、接入方式，以及做到哪一步。成功记录、失败复现和新接入都欢迎。请先移除私有路径、面板网址、日志和密钥。

## 什么时候继续，什么时候停

- **继续**　检查失败且有可行的修复，阶段通过后仍有剩余目标，或完成了一项可核对的中间成果。对支持的停止事件，每份新证据最多请求一次续跑。
- **暂停核对**　持续模式连续 6 次验收失败会暂停。若失败或手工进展已触发 3 次续跑，期间没有通过阶段验收，下一次同类请求会被拦下并暂停。重新开启需要用户确认，已用次数不清零。
- **等待**　外部任务尚未完成时，先保留原操作，再等待事件或时间到达。CFM 的等待本身不请求模型。自动接续需要宿主仍在运行或有外部调用方。
- **收尾**　最终验收通过、用户取消、达到上限或缺少权限。无自动测试的交付会显示「待人工确认」。遇到结果不明的外部操作，应先查证，避免重复提交。

<details>
<summary><strong>高级设置</strong>　持续、节省和自定义</summary>

| 方式 | 验收上限 | 时间 |
|---|---|---|
| 持续模式 | 无预设次数 | 24 小时滚动窗口，每经过 12 小时可随有效活动刷新 |
| 节省模式 | 2 次 | 共 5 分钟 |
| 自定义 | 1 至 999 次 | 共 1 至 1440 分钟 |

<img src="docs/images/advanced.png" width="440" alt="高级设置中的目标对话、执行方式和进度">

</details>

**验收次数不等于模型调用次数。** 持续执行可能增加用量。建议先设置平台侧上限。只信任自己审阅过的脚本和项目，保护本机路径与状态记录。参见[安全和隐私](SECURITY.md)。

## 下载与开发

| 文件 | 适合谁 |
|---|---|
| [cfm-skill-v0.6.0.zip](https://github.com/thanatos040118-source/cfm-continue-for-models/releases/download/v0.6.0/cfm-skill-v0.6.0.zip) | 先用开关，或安装通用 Skill |
| [cfm-hosts-v0.6.0.zip](https://github.com/thanatos040118-source/cfm-continue-for-models/releases/download/v0.6.0/cfm-hosts-v0.6.0.zip) | 按客户端选择 A、B 两种 Skill，内附安装指南 |
| [cfm-source-v0.6.0.zip](https://github.com/thanatos040118-source/cfm-continue-for-models/releases/download/v0.6.0/cfm-source-v0.6.0.zip) | 源码、SDK、演示、测试、说明与打包脚本 |
| [SHA-256 校验值](https://github.com/thanatos040118-source/cfm-continue-for-models/releases/download/v0.6.0/cfm-v0.6.0-SHA256SUMS.txt) | 核对以上三个下载文件 |

SDK 为 Codex、OpenAI Responses、Claude Messages、Gemini、DeepSeek 和兼容 Chat Completions 的接口提供请求或响应适配。开发者负责接入获授权的客户端。可自行填写模型 ID。

[实现原理](docs/design.md) · [接入模型](docs/adapters.md) · [SDK](docs/persistent-sdk.md) · [版本变更](CHANGELOG.md) · [参与开发](CONTRIBUTING.md)

如果它帮你复现并解决了一次任务提前结束的问题，欢迎点 Star 或[报告宿主版本和停止时发生的事](https://github.com/thanatos040118-source/cfm-continue-for-models/issues/1)。请移除账号信息、日志原文和本机路径。

独立开源项目，采用 [MIT 许可证](LICENSE)。允许商用、修改和再分发，请保留版权与许可声明。
