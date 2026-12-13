# Adapting a model or an Agent

The Python SDK places an independent verifier between a proposal and success. A prepared model request contains a task snapshot. The host owns transport, timeouts, approvals, cost accounting and external tools. For a ready-made client switch, start with the [Agent guide](hosts.md). For the state machine, read [persistent execution](persistent-sdk.md).

## Minimal transport

```python
from verify_continue import Profile, Task, agent, run_persistent
from examples.inspection import GOAL, CRITERIA, Inspection, instruction

def importer(send, model_id, file):
    job = Task(file)
    if job.status()["status"] == "new":
        job.create_persistent(GOAL, CRITERIA, seconds=600, calls=4)
    model = Profile("responses", model_id)
    propose = agent(model, send, render=instruction)
    return run_persistent(job, propose, Inspection())
```

Implement `send(profile, body, deadline)` with an authorized client. Return the decoded final response as a dictionary and enforce the absolute Unix deadline. The example render function assumes a text-only task and a fixed schema. Use a production prompt that matches your actual verifier. Supply your own model ID. If the model, service plan or protocol is unavailable, report that result. CFM makes no automatic provider switch.

| Profile protocol | Outgoing data and accepted response |
|---|---|
| [`codex`](https://developers.openai.com/codex/app-server/) | Thread and turn templates. A trusted collector supplies the thread ID, constrains tools, waits for completion and emits `{"status":"completed","phase":"final_answer","text":"…"}`. The caller enforces output limits. |
| [`responses`](https://developers.openai.com/api/reference/resources/responses/methods/create) | Model, text input, maximum output tokens, JSON object format and `store: false`. Requires model support. Accept one assistant message with one output text item and optional reasoning items. The adapter ignores reasoning content. Use a stricter application schema if required. |
| [`claude`](https://platform.claude.com/docs/en/api/messages/create) | Messages API body, one final assistant text block and a normal end of turn. |
| [`gemini`](https://ai.google.dev/api/generate-content) | generateContent body, JSON response MIME type and one STOP candidate. Supply `profile.model` to the client. |
| [`deepseek`](https://api-docs.deepseek.com/api/create-chat-completion/) | JSON mode, a single assistant choice ending in stop. |
| `chat-completions` | Generic compatible chat endpoint. The host supplies any provider-specific fields. Uses the same strict final message reader as DeepSeek. |

These are non-streaming subsets. Aggregate streams in the host before parsing. A [preset](../verify_continue/adapters.py) is a request example. Access, model existence and quota depend on the deployment. The SDK ships without network clients, keys or provider discovery. The twelve preset IDs are exercised using [synthetic responses](../tests/test_integration.py). Additional protocol and long-run tests are in [test_long_runs.py](../tests/test_long_runs.py).

## Continue a partial turn

Some runtimes distinguish a completed transport from a completed answer. An optional **host-normalized** event can express that distinction.

```json
{"status":"completed","end_turn":false,"continuation_id":"non-secret-opaque-reference"}
```

Pass `agent(profile, send, resume=resume)` for this path. The host must settle tools, associate the reference with the original provider and turn, and keep any sensitive provider tokens outside the checkpoint. Implement `resume(profile, reference, deadline)` to finish that same turn. The continuation consumes a new reservation. A replayed reference, missing callback, unresolved tool call or hard limit stops the path. A draft is never sent to the verifier. Model-generated JSON cannot request continuation. See [the collector tests](../tests/test_continuation.py).

Use a normalized event only when you own this collector. It is a CFM integration contract and is separate from the wire format of any service.

## Verifier contract

The proposal is exactly `{"candidate":{...}}` or `{"blocked":"specific missing input"}`. Treat all values as data. Validate the candidate against an allowlist before any effect. Restrict agent tools separately. A JSON parser cannot enforce tool permissions.

`verifier.submit(key, candidate, checks, deadline)` receives an idempotency key bound to a task, revision and candidate. Return a matching key with every required check, a boolean and useful evidence.

```json
{"key":"original-key","status":"checked","checks":{"roundtrip":{"pass":false,"detail":"Missing legacy column"}}}
```

A pending job returns `{"key":"original-key","status":"pending","after":15}`. Store the external operation securely and implement `verifier.lookup(key, deadline)` as a read-only lookup. A denial returns `{"key":"original-key","status":"denied"}`. Unknown results require reconciliation. Never assume an interrupted submission failed and submit it again.

Keep each project under one retry owner. Hold an exclusive task file per user goal. Do not point the SDK at a panel database. The SDK saves plaintext proposals and evidence. Provide appropriate file permissions and retention.
