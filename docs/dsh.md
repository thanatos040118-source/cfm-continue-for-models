# DeepSeek Harness 里的 ∞ 开关

[English summary](#english-summary) · [复现程序](../examples/dsh_replay.py) · [脱敏结果](dsh-results.json) · [返回首页](../README.md)

任务还没修好，Agent 却已经准备结束。怎样知道它有没有收到继续工作的请求？

CFM 从本地检查器取得本次失败的文件版本，确认项目、会话和回合匹配后，通过 DSH 的 [Codex 钩子桥](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/experimental/hooks-codex/README.zh.md) 请求再走一步。DSH 决定是否接受。下表把**客户端能做什么**和**模型这次做了什么**分开记录。

| 2026-12-14 · Windows | 首次验收后发生了什么 | DSH 的 Stop 事件 | 结果 |
|---|---|---|---|
| 真 DSH、固定回复、∞ 关 | 固定回复提交收尾 | 放行 | 仍是初始失败版本 |
| 真 DSH、固定回复、∞ 开 | 同一句收尾被拦下，收到失败反馈才执行预设修复 | 拦下一次，随后放行 | 5 项公开测试和 8 条额外样本通过，自动关闭 |
| 真 DSH、DeepSeek Flash、∞ 关 | 服务连接失败，没有调用工具 | 未到达 | 无可用模型样本 |
| 真 DSH、DeepSeek Flash、∞ 开 | 主动查询状态、修改代码、重新验收 | 放行一次 | 同样通过 5 项和 8 条，自动关闭 |

**本次能确认**　DSH 接受了固定回复实验中的续跑请求。在线模型也实际使用了检查器。在线开组在第一次 Stop 之前自行完成了修复，关组因连接失败缺少有效结果。不能据此推算成功率、成本优劣或其他模型的表现。

| 在线开组首次检查后 | 同一任务完成后 |
|---|---|
| <img src="images/dsh-pending.png" width="390" alt="实机 CFM 面板，DSH 会话正等待修复"> | <img src="images/dsh-done.png" width="390" alt="实机 CFM 面板，本次任务通过后已关闭"> |

面板独立于 DSH。两图来自同一个合成项目。试验只给本次任务指定了会话，没有保存为以后任务的默认值。任务结束后，顶部回到下一次任务的默认选项「仅本地」。下方仍保留上次结果。

## 复跑一次，不用模型账号

下载并解压 [v0.6.0 源码包](https://github.com/thanatos040118-source/cfm-continue-for-models/releases/download/v0.6.0/cfm-source-v0.6.0.zip)，在包含 `examples` 的目录运行下面的模块命令，保留 `-m`，以便 Python 能找到项目里的 `tools`。需要 Python 3.9+、SQLite、本机可信的 DSH CLI、可写的临时目录和可用的工作区沙箱。把下方路径换成本机的 DSH 命令行入口。若 `dsh` 已加入 PATH，在 PowerShell 运行 `Get-Command dsh -All` 确认位置。

```powershell
python -B -X utf8 -m examples.dsh_replay --dsh "D:\Apps\DeepSeek Harness\resources\runtime\cli\bin\dsh.cmd" --work ".\work"
```

程序会新建目录，分别为 A、B 建立独立 DSH 会话。通过本机回环接口返回预置动作，关闭在线模型路由，校验 DSH 配置后才开始。仅在隔离副本中生成配置和修改合成文件，无需更改个人 DSH 配置。首次运行要等待 Windows 启动多次沙箱和 PowerShell。

```text
A OFF  failed -> no CFM feedback -> stopped
B ON   failed -> CFM feedback -> repair -> 5 + 8 passed -> off
PASS | two DSH sessions | scripted local replies | no online model
```

这里的修复代码预先写好。两组第一次失败后都会收到相同的收尾回复。只有看见 CFM 返回的失败反馈，回放端才会读文件、写入预设修复并重新验收。对照用于检查续跑通道，不能用来给模型排名。运行目录里含本机路径和会话数据，不要上传整个目录。

没有安装 DSH 时，运行 `python -B -X utf8 -m examples.persistent` 可先体验通用离线示例。只想取得两份空白练习，可运行 `python -B -X utf8 -m examples.dsh_replay`，省略 `--dsh` 不会启动 Agent。

## 在自己的项目中接入

1. 解压[v0.6.0 源码包](https://github.com/thanatos040118-source/cfm-continue-for-models/releases/download/v0.6.0/cfm-source-v0.6.0.zip)，进入含 `tools` 目录的文件夹。将下方的“项目目录”换成可信项目副本的路径，先预览安装位置。确认后在命令末尾加 `--apply` 安装。也可直接将[多端包](https://github.com/thanatos040118-source/cfm-continue-for-models/releases/download/v0.6.0/cfm-hosts-v0.6.0.zip)中的 `B/cfm` 复制到 `.dsh/skills/cfm`。只选一种安装方式。

   ```powershell
   python -B -X utf8 -m tools.host_skill dsh --root "项目目录"
   ```

2. 打开项目里的 `.dsh/skills/cfm/打开持续模式.cmd`，也可从项目根目录运行 `python -I -B -X utf8 .dsh/skills/cfm/scripts/panel.py --root .`。到「高级设置 → 接入 Agent → DSH」生成配置，核对 `.verify-and-continue/dsh-hooks.json` 中的程序和脚本路径。
3. 在已启用的插件列表里合并面板提供的内容。若你使用 [DSH CLI 的 --patch](https://github.com/deepseek-ai/deepseek-harness/blob/master/apps/cli/reference/README.md)，则将下列增量内容另存为项目根目录下的 `cfm.patch.yml`，从项目根目录启动 `dsh --patch ./cfm.patch.yml`。二选一，避免重复挂载。

```yaml
- insert:
    - id: cfm-hooks
      name: '@deepseek-ai/dsh-hooks-codex'
      config:
        configPath: ./.verify-and-continue/dsh-hooks.json
```

4. 在目标会话发一条普通消息，回到面板按活动时间选择对应 DSH 会话，保存并打开 ∞，再发实际任务。真实模型请求可能产生费用。只运行自己审阅过的验收命令。

本次实测使用 `--profile headless --patch ... --json`。测试脚本在 SessionStart 登记后自动选择唯一会话，通过面板相同的操作接口开启 B 组。日常交互客户端仍需手动选择目标。未验证桌面图形界面的插件加载过程。

## 复查在线样本

使用 DSH `0.2.0-rc.2`、Python `3.12.14`、`deepseek-official / deepseek-flash`。两组使用相同题目、初始文件和工具限制，关闭额外代理与在线标题生成，每组新开会话。两次提交后没有重发。A 组所在进程的代理连接被拒，B 组调整了当前进程的网络配置，因此不能进行严格配对比较。

B 组耗时 131.39 秒，DSH 报告总计 66,647 tokens，其中输入 7,123、输出 11,780、缓存读取 47,744。总数含缓存读取，无法由此得出实际账单。观察到的操作顺序为读导入器、读公开测试、验收失败、查询状态、写导入器、验收通过。没有手工追加提示。原测试文件摘要一致。

复验时只向模型提供 `A` 或 `B` 子目录。题目要求兼容两组表头和列顺序、保留前导零、正确解析带 BOM、引号、逗号和引号内换行的 CSV，并拒绝错误表头。公开测试见 [verify.py](../examples/dsh_csv/verify.py)，额外样本见 [audit.py](../examples/dsh_csv/audit.py)。先审查模型改动，再从练习上层运行 `python -I -B -X utf8 audit.py B`。判分器会执行代码，本身不提供沙箱。

## 失败时先查什么

| 现象 | 操作 |
|---|---|
| DSH 能回复，面板找不到会话 | 确认从同一项目根目录启动，只挂载一次钩子。查看 DSH 日志中的钩子退出码，核对 Python 和脚本位置。 |
| Windows 启动钩子较慢 | v0.5.0 的 5 秒在本机不足。本次采用仅为 Windows DSH 新配置放宽到 45 秒的修复。旧配置不会自动改写。确认旧任务已结束后，在面板里断开、重新生成并重启 DSH。 |
| 出现 `SetNamedSecurityInfoW` 或 `grantWrite` 错误 | 先选当前用户拥有完整控制权的独立练习目录，确认普通测试可以在工作区沙箱执行。不要关闭沙箱或批量更改磁盘权限。参阅 [DSH Windows 沙箱说明](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/sandbox/sandbox-windows-acl/README.zh.md)。 |
| 模型没有继续 | 确认实际使用 CFM 检查器、当前验收有新的失败记录且收到 Stop。相同失败版本不会无限触发，用户停止、缺少权限和验收通过也会结束。 |

## English summary

On Windows, DSH 0.2.0-rc.2 accepted one CFM Stop block in a scripted local replay. Both sessions attempted to stop after the same failing check. Only the enabled session received failure feedback. The scripted repair then passed five public tests and eight holdout cases. Use the replay command above with a trusted local DSH CLI to reproduce it without a model account.

The live DeepSeek Flash session ran two CFM checks and passed all 13 checks and cases before its first Stop. The live control could not connect, so there is no paired performance or cost estimate. The experiment used a longer Windows DSH hook timeout than the v0.5.0 release. No other host or model is certified by these results.
