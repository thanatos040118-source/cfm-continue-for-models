# Continue for Models (CFM)

**One ∞ switch for persistent agent work.** Keep going while there is useful work, pause when a decision is missing, and distinguish verified results from a manual handoff.

[Download the v0.6.0 switch](https://github.com/thanatos040118-source/cfm-continue-for-models/releases/download/v0.6.0/cfm-skill-v0.6.0.zip) · [All downloads](https://github.com/thanatos040118-source/cfm-continue-for-models/releases/tag/v0.6.0) · [中文说明](README.md) · [MIT](LICENSE) · [Compatibility reports](https://github.com/thanatos040118-source/cfm-continue-for-models/issues/1)

**New in v0.6.0** · [Download the host archive](https://github.com/thanatos040118-source/cfm-continue-for-models/releases/download/v0.6.0/cfm-hosts-v0.6.0.zip) for Tencent WorkBuddy and DeepSeek Harness (DSH). WorkBuddy desktop behavior still needs field testing. The [source archive](https://github.com/thanatos040118-source/cfm-continue-for-models/releases/download/v0.6.0/cfm-source-v0.6.0.zip) includes a local DSH replay and Windows setup notes.

For [WorkBuddy](docs/workbuddy.md), copy `A/cfm` to `.codebuddy/skills/cfm` in your project. Enable ∞ in local checker mode, select `cfm` in WorkBuddy and ask it to use the project switch. Use one trusted conversation at a time. For [DSH](docs/dsh.md#english-summary), use `B/cfm` or preview installation from the extracted source directory with `python -B -X utf8 -m tools.host_skill dsh --root "/path/to/project"`. Add `--apply` after checking the destination.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/dark.png">
  <img src="docs/images/switch.png" width="476" alt="Local CFM switch bound to an example Codex session">
</picture>

Suppose an agent fixes a new CSV format but breaks an older one. CFM can send a fresh failing check back to the same task, reject a repeated attempt on identical files, and require an aggregate check before closing. An external build can be looked up by its original operation ID after a wait.

The local panel is inspired by [Persistent mode in Codex](https://learn.chatgpt.com/docs/long-running-work). CFM runs separately from the model picker. Your host retains control of model selection, reasoning effort, permissions, usage and whether to continue. The current panel labels are in Chinese.

## Try it without a model account

From the extracted source directory, run `python -B -X utf8 -m examples.persistent`. The local demo ends with `status=passed proposals=2 submissions=2 lookups=2`.

[Run the DSH comparison](docs/dsh.md#english-summary) from the current checkout. On Windows, DeepSeek Harness accepted one Stop block when the scripted client tried to finish after a failure. The separate live DeepSeek Flash run passed five public tests and eight holdout cases before its first Stop. The live control could not connect. This is one working integration with no paired performance estimate.

## Set up once

1. Extract the entire [Skill archive](https://github.com/thanatos040118-source/cfm-continue-for-models/releases/download/v0.6.0/cfm-skill-v0.6.0.zip) to a trusted, stable location. Use Python 3.9+ with SQLite, preferably a maintained release. The graphical folder picker needs Tk.
2. On Windows, drop your project folder onto **打开持续模式.cmd** or double-click the launcher. It looks for `pythonw.exe` or `pyw.exe`. If needed, run `python -I -B -X utf8 scripts/panel.py --root "PROJECT"` inside `cfm`. Elsewhere, from the extracted `cfm` folder run `python3 -I -B -X utf8 scripts/panel.py --root "/path/to/project"`.
3. Open **高级设置** (advanced settings) with the sliders icon. Check **工作项目** (workspace). Use **接入 Agent** (connect) to prepare a project hook or an optional bridge. Review the files, load them in your client, and reopen the workspace.
4. Send a harmless message in the intended session, then choose **目标对话** (target session) by recent activity and short hash. Click **保存设置** (save). Each project has one current task.
5. Turn on **∞**, then send the actual task. **已返回设置** means the hook returned settings to that session. Check the verification count and the resulting files to see what the agent actually did.

For a host without hooks, choose **仅本地检查器** (local checker only), enable ∞, open advanced settings and choose **复制接入说明** (copy instructions). Review the paths before pasting the text with the task. The agent needs access to the same interpreter, project and checker.

## Choose an integration

The [host archive](https://github.com/thanatos040118-source/cfm-continue-for-models/releases/download/v0.6.0/cfm-hosts-v0.6.0.zip) contains two versions of the Skill. Copy just the inner `cfm` folder. The panel also works directly from the extracted archive.

| Agent | Skill directory, relative to the workspace | Optional connection |
|---|---|---|
| Codex | A → `.agents/skills/` | Project hooks with evidence-based Stop requests |
| Claude Code | B → `.claude/skills/` | Project hooks with evidence-based Stop requests |
| Antigravity | A → `.agents/skills/` | Top-level invocation and idle Stop events |
| DeepSeek Harness | B → `.dsh/skills/` | Mount the [experimental Codex bridge](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/experimental/hooks-codex/README.md) using the generated snippet from the project root |
| Tencent WorkBuddy | A → `.codebuddy/skills/` | Project Skill reads an explicitly enabled local switch. Experimental command hooks need matching request IDs to ask for continuation. Desktop loading is unverified. |
| Stably AI Orca | Follow the active Codex or Claude Code executor | Use that executor's actual worktree and supported events |
| Hermes Agent | A → `.hermes/skills/` in a trusted Git project | Merge the generated [shell hook](https://hermesagent.com/docs/user-guide/features/hooks) entries into the active profile. Review each command. Local text sessions only |
| OpenClaw | B → `skills/` | Optional local [plugin hooks](https://docs.openclaw.ai/plugins/hooks). Review the included plugin and its requested conversation access before loading it in a private, single-user workspace |

For the four manual bridges, **生成配置** creates a local snippet and **查看** shows it. Merge it yourself without replacing other settings. Hermes and OpenClaw supply context and rely on the host to run the loop. The OpenClaw template targets the main local session of agent `main`. Avoid shared gateways. The panel never edits global settings or grants trust on your behalf.

## Control and stop

- **持续模式** (default when enabled) uses a 24-hour working window, eligible for renewal on activity after 12 hours. There is no fixed check count. Completing the task early is encouraged.
- **节省模式** (economy) allows two checks and five minutes total. **自定义** (custom) allows 1–999 checks and 1–1440 minutes. The first check counts. Pausing does not reset elapsed time. A verification is distinct from a model request. Enforce cost limits in your provider or host.
- Switching off pauses new CFM checks and follow-ups. The clock keeps running while paused. After expiry, create a new task. Terminate any in-flight processes at the source. **结束任务** permanently ends that task. **退出面板** only closes the panel. **立即唤醒** signals an existing wait. An active host or scheduler must be present to resume.
- The persistent checker pauses after six consecutive failed checks. After three Stop follow-ups based on failures or reported progress without a successful stage, CFM pauses before requesting another one of that kind. Inspect the work before turning it back on. Counts and evidence stay on record.
- Generated configuration files contain local paths. Keep them out of version control. Disconnected files are archived in `.verify-and-continue/archive/`.
- To remove a connection, close the task and undo any manually merged entries, then use **管理连接** to disconnect or archive the local configuration. Reload the client before moving the files. Keep local state private.

## Test without an account

Run from the [source archive](https://github.com/thanatos040118-source/cfm-continue-for-models/releases/download/v0.6.0/cfm-source-v0.6.0.zip) or a checkout.

```sh
python -B -X utf8 -m examples.persistent
python -B -X utf8 -m unittest discover -s tests
```

The demo finishes with `status=passed proposals=2 submissions=2 lookups=2`. The tests use synthetic provider and host events and real local state. Node.js enables an additional OpenClaw callback test. The home page image is a local fixture. [DSH evidence](docs/dsh.md) includes two Windows panel captures from one live task. Other hosts require separate checks.

[Python SDK](docs/persistent-sdk.md) · [Transport adapters](docs/adapters.md) · [Security and privacy](SECURITY.md) · [Contributing](CONTRIBUTING.md)

If this helped, a Star makes the project easier to find again. [Share a reproducible host result](https://github.com/thanatos040118-source/cfm-continue-for-models/issues/new) with your version, switch state and final check. Omit raw logs, local paths and account details.

[Tell us what works or request another agent](https://github.com/thanatos040118-source/cfm-continue-for-models/issues/1). Include the client and CFM versions, OS, connection method and last step you could confirm. Synthetic fixtures and small PRs are welcome. Keep access tokens, panel URLs, private paths and transcripts out of public posts.

Independent project, distributed under the [MIT license](LICENSE).
