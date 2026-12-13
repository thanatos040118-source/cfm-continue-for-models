# Changelog

## 0.5.0 · Continue for Models (CFM)

First public CFM release. The earlier local prototype used the name Verify and Continue.

- One ∞ switch, off by default. Project preferences, economy mode and custom totals are in advanced settings.
- New persistent tasks use a rolling 24-hour window, eligible for renewal after 12 hours of activity. No default attempt limit. Explicit totals and user stops take precedence.
- Stage checks, aggregate verification, manual delivery, resumable waits, evidence deduplication and controlled recovery after interruption.
- Project integrations for Codex, Claude Code and Antigravity. Optional DSH, Hermes and OpenClaw bridges. Orca follows its executor.
- Python SDK support for durable waits, live amendments at safe checkpoints, operation lookup and opt-in collector continuations. A Responses adapter joins the existing transport formats.

### Upgrading a local prototype

Finish or pause the old task first. Disconnect its hooks using the original copy and retain a backup of the old private state folder. Keep the working directory intact. Replace the Skill discovery entry with `cfm`, reconnect once, then select the intended conversation. Do not leave both retry loops active.

The panel keeps the `.verify-and-continue` directory for existing records. Older supported version 3 finite records retain their totals. A legacy connection may need to be archived and recreated. The SDK import path remains `verify_continue`. The fixed-budget `Task.create` API is still available. Use `create_persistent` to opt into the new policy.
