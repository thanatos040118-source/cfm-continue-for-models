"""Synchronous host loop. No scheduler, event subscription or thread is installed."""
import time

from .vac_policy import MAX_SLEEP


def run_persistent(task, agent, verifier, *, wait=None):
    """Drive an opted-in task. wait(operation, seconds) returns an ID or None.

    An early None, unrelated notification or changed checkpoint returns control
    to the host. A notification only authorizes lookup of the exact pending job.
    """
    if not task.read().get("persistent"):
        raise ValueError("create a persistent task first")
    while True:
        state = task.run(agent, verifier)
        if state["status"] != "waiting":
            return state
        operation = state["operation"]
        delay = min(MAX_SLEEP, state["wake"] - task.clock())
        if delay <= 0:
            continue
        if wait is None:
            # Bound control latency for a separate process pausing the task.
            time.sleep(min(delay, 5))
            continue
        event = wait(operation, delay)
        latest = task.read()
        if latest["seq"] != state["seq"]:
            return latest
        if event is None:
            if task.clock() < state["wake"]:
                return latest
            continue
        if not isinstance(event, str) or event != operation:
            return latest
        result = task.wake(operation, verifier, seq=state["seq"])
        # A premature notification may be level-triggered. Yield if the
        # service still says pending instead of spinning on the same signal.
        if result["status"] != "ready":
            return result
