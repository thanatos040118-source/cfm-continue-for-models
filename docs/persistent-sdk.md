# Persistent execution in the Python SDK

[Model transport and receipt formats](adapters.md) · [Offline tests](../tests/test_persistent_sdk.py) · [Runnable demonstration](../examples/persistent.py)

Use one private SQLite file per task. Keep it separate from the optional Skill checker and panel. The host owns authorization, model calls, verification and any external actions. This loop does not select a provider's reasoning effort or install a background service.

## Try it offline

Run `python -B -X utf8 -m examples.persistent` from the checkout root with Python 3.9+ and SQLite to see a simulated queue. The following shorter variant uses synchronous verification. The example uses synthetic proposals and a local verifier. On a fresh file, the first proposal fails two checks and the second passes.

```python
from examples.inspection import GOAL, CRITERIA, Inspection, scripted
from verify_continue import Task, run_persistent

job = Task("work/importer.sqlite")
if job.status()["status"] == "new":
    job.create_persistent(GOAL, CRITERIA)
result = run_persistent(job, scripted, Inspection())
print(result["status"], result["calls"])  # passed 2
```

Open the same file again to resume or inspect it. A completed task stays complete. Use a fresh file for a new goal. For a transport you have authorized, replace `scripted` with `agent(profile, send)` as described in the [adapter guide](adapters.md). Enforce timeouts, quotas and pricing in `send`. Test fixtures cover the preset request shapes and a custom Chat Completions profile. No live model or billing behavior is implied.

## Choose limits before starting

- `job.create(goal, checks, seconds=180, calls=4)` retains fixed totals.
- `job.create_persistent(goal, checks, *, seconds=None, calls=None, stall_limit=3)` opts in. The default has no fixed total time or proposal count. Each action receives an absolute Unix deadline. A 24-hour window advances once to the current time when at least 12 hours have elapsed and work is reserved or a pending job is received. An active task can catch up after multiple missed intervals in one step. Reading state, premature polling and user controls never advance the window.
- Set `seconds` and `calls` to enforce total elapsed time from initial creation and total reserved model proposals. For example, `seconds=172800, calls=8` caps the task at two days and eight proposals. Use `job.set_limits(seconds=..., calls=...)` for explicit changes at a safe checkpoint. Renewals, pauses, amendments and crashes never refund proposals or reset hard limits. The last paid proposal can still pass verification.
- A repeated candidate blocks before another submission. With the default stall limit, three identical failures block even if the proposals differ. The counter starts at one for each newly seen failure report and advances when any previously seen report for that revision recurs. Recent digests in persistent snapshots are capped at 32 entries per category. A separate transactional index still rejects older duplicates. Use stable evidence in failed check details. Changing timestamps or request IDs can make duplicate failures look new. Choose explicit hard caps for unattended paid work.
- Only `passed` means success. A late response cannot extend the deadline it was given. If the effective deadline passes during a pause, the task expires. A live task offline beyond its rolling window can show zero seconds left until eligible work resumes.

## Wait for a job or an event

`job.step(propose, verifier)` performs at most one action. `job.run(propose, verifier)` returns at the next wait or stop. For a host that should also handle waits, use `run_persistent(job, propose, verifier, wait=...)`. Without a callback it sleeps in short slices and rechecks controls. The loop runs only while your process is calling it.

A pending receipt looks like `{"key": operation, "status": "pending", "after": 60}`. A positive delay schedules a lookup, capped at 12 hours and the effective deadline. Waiting consumes no model proposals. Only `verifier.lookup(operation, deadline)` checks a submitted job. An event signals readiness for a lookup and carries no verdict.

```python
from queue import Empty, Queue
from verify_continue import run_persistent

events = Queue()  # A trusted listener calls events.put(operation_id).

def wait_for_job(operation, seconds):
    try:
        return events.get(timeout=seconds)
    except Empty:
        return None

def drive(job, propose, verifier):
    return run_persistent(job, propose, verifier, wait=wait_for_job)
```

Route events per task. The callback should block until an event, control change or timeout. Return the exact operation ID to wake early, or `None` on timeout. An early `None`, an unrelated ID, a changed checkpoint or an early notification that still yields pending hands control back to the host. Re-enter when appropriate. Wake your callback on pause or cancellation for prompt control. For an existing scheduler, call `job.wake(operation_id, verifier, seq=snapshot["seq"])` directly. It performs at most one lookup. The optional sequence binds a notification to one waiting checkpoint. An obsolete ID or sequence does nothing.

## Steering and recovery

- `job.amend("keep existing labels", [])` clarifies a persistent goal. Supply new unique check names in the list to add requirements. Ready or proposed work receives a new revision. A waiting job retains its original ID until a matching, valid result settles it. The new revision then requires its own evidence, even when the old result passed. Paused tasks stay paused. During a model call or a submission, wait for a safe checkpoint or pause and resolve the outstanding operation first.
- `job.pause()`, `job.resume()` and `job.cancel()` control future work. The host stops any in-flight request separately. If a continuation was reserved before an interruption, reconcile it with the original collector. Automatic recovery never replays its reference. An interrupted `generating` reservation requires `job.recover_generation(seq, confirmed_stopped=True)` after confirming the old request stopped. The reservation remains charged.
- Resolve `checking` or `reconcile` only after determining the original worker has stopped. Use `job.step(propose, verifier, reconcile=True)` for a read-only lookup of the original operation. A missing, malformed or mismatched receipt never authorizes resubmission. The external verifier must support idempotent lookup.
- Keep checkpoints private. History can contain plaintext proposals and evidence. Keep a single retry owner and use an external scheduler only if the host needs one.

Run the focused offline suite with `python -B -X utf8 -m unittest tests.test_persistent_sdk -v`.
