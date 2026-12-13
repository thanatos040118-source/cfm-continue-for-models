# CFM 本地检查器

优先用[面板](panel.md)开启。下列命令适合开发者、接入脚本和只使用 Skill 的宿主。请从项目根目录调用同一份可信的 `scripts/check.py`。用已选项目和任务的真实路径替换示例中的占位符。不要把接入说明当成程序执行。

## 使用现有开关

从 CFM 已返回的设置中取得 `python`、`checker`、`project`、`state`、`goal_key`。切到 `project`，把路径作为独立参数传递。面板已创建任务时跳过 `on`。下面以一个已经存在的 CSV 项目为例。

```sh
python -I -B -X utf8 "CFM/scripts/check.py" status --state "STATE"
python -I -B -X utf8 "CFM/scripts/check.py" check --state "STATE" --goal "GOAL_KEY" --stage csv --track importer.py --guard tests/test_import.py -- python -B -m unittest tests.test_import
python -I -B -X utf8 "CFM/scripts/check.py" check --state "STATE" --goal "GOAL_KEY" --track importer.py --guard tests/test_import.py -- python -B -m unittest discover
```

- 读取最后一行 JSON。测试自身可在前面输出日志。状态查询只有 `passed` 返回退出码 0，其他状态包括正在工作通常返回 2。不要把一次查询的非零退出码误当作任务失败。
- 首次真正执行的验收就计一次。同一阶段的命令和防改文件摘要保持不变。若失败后发现实际修复涉及其他文件，可在下次验收保留全部原有 `--track`，再增加 `--track 修复文件`。成功后按新集合复核。不能删掉原有文件或替换测试。可重复传 `--track` 和 `--guard`。把所有影响验收的文件列全。不要让状态文件、测试和产物指向同一文件。检查器用当前用户权限执行传入的程序，请自行审核程序及依赖。
- 阶段名称为 1 至 64 个英文字母、数字、点、下划线或短横线。同一名称固定一项检查。阶段通过只代表这一阶段。最终验收前须重新检查变化的阶段。测试运行时被跟踪内容改变会终止本轮，需查明原因。
- `failed` 表示已运行且失败，保留失败依据再修复。`unchanged_failure` 拒绝相同失败版本，包括先改动再回退。`check_error` 表示没能正确执行，先查程序路径和环境。`contract_changed` 要求核对约定，不能把替换测试当作通过。
- `status` 会复查已通过记录对应的文件，若变化则返回 `stale`。面板只展示上次记录，交付前请查一次最新状态。结果只能证明所列文件和实际检查覆盖的范围。

## 无自动化测试的任务

```sh
python -I -B -X utf8 "CFM/scripts/check.py" progress --state "STATE" --goal "GOAL_KEY" --track draft.md
python -I -B -X utf8 "CFM/scripts/check.py" finish --state "STATE" --goal "GOAL_KEY" --track report.md
```

`progress` 只在确有后续工作且成果已变化时调用。`finish` 记为 `reported` 并关闭，等待用户人工确认。已开始自动化验收的任务仍需完成最终验收。没有本地文件时，两个命令均可用 `--receipt job-12-revision-3` 替代文件。只填真实、非敏感的外部回执编号，最多 128 个 ASCII 字符，以字母或数字开头，其他字符限 `._:-`。记录中保存编号摘要。编号存在与内容真实性由调用方核验，重复进展不触发续跑。

## 等待和人工介入

```sh
python -I -B -X utf8 "CFM/scripts/check.py" wait --state "STATE" --goal "GOAL_KEY" --seconds 60
python -I -B -X utf8 "CFM/scripts/check.py" wait --state "STATE" --goal "GOAL_KEY"
python -I -B -X utf8 "CFM/scripts/check.py" hold --state "STATE" --goal "GOAL_KEY"
```

第一条在前台等待，单次 0.001 至 43200 秒，受任务时间限制。第二条只用于原等待进程已中断、状态仍为 `resting` 时接续。可给第一条加 `--detach` 保存等待并返回票据。可信宿主在事件到达后可执行 `wake --state STATE --goal GOAL_KEY --ticket TICKET`。旧票据、重复票据、串任务票据均无效。日程到点仍需有前台等待进程或外部调用方。请保护状态文件，票据用于关联，不能替代权限校验。

持续模式连续 6 次验收失败后自动关闭，`hold` 为 `repeated_failure`。失败或未验证进展已触发 3 次 Stop 续跑后，下一次同类请求会暂停并记录 `unverified`。阶段通过或用户恢复后重新计算连续次数。不要自动重开。

`running` 状态可能包含 `worker_pid`、`check_started` 和 `worker_alive`。最后一项为 `false` 表示本机检查器进程已经退出，`null` 表示状态未知。进程号可能复用，子进程和外部系统仍需单独核实。

缺少授权、回执不明或需要用户决定时用 `hold` 暂停。关闭后可能还有进程正在运行。只有本人已确认原进程结束、外部结果查明而状态仍卡在 `running` 时，先关闭开关，选高级设置中的「检查已停止」。CLI 等价操作为 `recover --state STATE --goal GOAL_KEY --seq SEQ --confirmed-stopped`，SEQ 取自关闭后的最新查询。恢复后保持关闭，次数不退，必须另行开启。Agent 不应自行确认。

## 无面板时的独立控制

下列为用户明确授权的独立任务示例。不要对已绑定的面板任务另建状态。请使用可写的私有目录并排除版本控制。

```sh
python -I -B -X utf8 "CFM/scripts/check.py" on --state "job.sqlite" --goal "csv-regression"
python -I -B -X utf8 "CFM/scripts/check.py" set --state "job.sqlite" --profile economy
python -I -B -X utf8 "CFM/scripts/check.py" set --state "job.sqlite" --profile custom --attempts 4 --minutes 20
python -I -B -X utf8 "CFM/scripts/check.py" off --state "job.sqlite"
python -I -B -X utf8 "CFM/scripts/check.py" on --state "job.sqlite" --goal "csv-regression"
python -I -B -X utf8 "CFM/scripts/check.py" cancel --state "job.sqlite"
```

`set` 改总量，自首次开启起算。切回持续模式需要用户明确选择 `--profile persistent`。保留旧版 `--preset light|standard|deep` 作为兼容入口，分别为 2 次 / 5 分钟、3 次 / 15 分钟和 6 次 / 30 分钟。新建时默认使用持续模式，旧任务按已有记录执行。验收通过、到期或取消后请为下一任务另建文件。
