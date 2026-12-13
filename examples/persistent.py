"""Run an entirely offline repair -> wait -> lookup -> verification demonstration."""
from pathlib import Path
import tempfile
import time

from verify_continue import Task, run_persistent
from .inspection import GOAL, CRITERIA, Inspection, scripted


class LocalQueue:
    """Hold a synthetic receipt. No client, network, or remote job is created."""

    def __init__(self):
        self.receipts = {}
        self.lookups = 0

    def submit(self, key, candidate, checks, deadline):
        if key in self.receipts:
            raise RuntimeError("duplicate submission")
        self.receipts[key] = Inspection().submit(key,candidate,checks,deadline)
        return {"key":key,"status":"pending","after":30}

    def lookup(self, key, deadline):
        self.lookups += 1
        return self.receipts[key]

    def notification(self, key, seconds):
        # An actual listener would block for a notification or timeout.
        if key not in self.receipts:
            time.sleep(seconds)
            return None
        return key


def demo():
    base = Path("work")
    base.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=str(base)) as tmp:
        queue = LocalQueue()
        job = Task(Path(tmp)/"demo.sqlite")
        job.create_persistent(GOAL,CRITERIA)
        final = run_persistent(job,scripted,queue,wait=queue.notification)
        for step in job.history():
            details = ", ".join(step["feedback"])
            print("{:>2}  {:10} {:18} {}".format(step["seq"],step["status"],step["reason"],details))
        print("status={} proposals={} submissions={} lookups={}".format(
            final["status"],final["calls"],len(queue.receipts),queue.lookups))
        return 0 if (final["status"],final["calls"],len(queue.receipts),queue.lookups)==("passed",2,2,2) else 1


if __name__=="__main__":
    raise SystemExit(demo())
