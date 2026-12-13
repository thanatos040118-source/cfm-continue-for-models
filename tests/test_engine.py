import copy
from pathlib import Path
import tempfile
import threading
import unittest

from verify_continue.engine import Conflict, Task
from examples.inspection import GOAL, CRITERIA, Inspection, extract, scripted


class Clock:
    now = 100
    def __call__(self):
        return self.now


def evidence(key, tests, ok=True):
    return {"key":key,"status":"checked",
            "checks":{t:{"pass":ok,"detail":"test result"} for t in tests}}


class Jobs:
    def __init__(self):
        self.sent = []
        self.queries = []
        self.last = None

    def submit(self, key, candidate, checks, deadline):
        self.sent.append(key)
        self.last = evidence(key,checks)
        return {"key":key,"status":"pending","after":10}

    def lookup(self, key, deadline):
        self.queries.append(key)
        return self.last


class Checks(unittest.TestCase):
    def _scratch(self):
        folder = Path(__file__).absolute().parents[1]/"work"/"continuity"/"tests"
        folder.mkdir(parents=True,exist_ok=True)
        return folder

    def setUp(self):
        td = tempfile.TemporaryDirectory(dir=str(self._scratch()))
        self.addCleanup(td.cleanup)
        self.folder = Path(td.name)
        self.clock = Clock()
        self.task = Task(self.folder/"task.sqlite", self.clock)
        self.task.create(GOAL,CRITERIA,seconds=60,calls=3)
        self.v = Inspection()
        self.jobs = Jobs()

    def reopened(self):
        return Task(self.task.path, self.clock)

    def test_bad_inputs_must_fail(self):
        good = scripted({"feedback":{"bad":1}})["candidate"]
        for field in list(good):
            bad = copy.deepcopy(good)
            bad[field] = [bad[field][0]]
            result = self.v.submit("x",bad,CRITERIA,200)["checks"]
            self.assertFalse(result["旧格式"]["pass"])
        for invalid in ({},dict(good,设备编号="设备ID"),dict(good,采样时间=["设备ID"])):
            with self.assertRaises(ValueError):
                extract({},invalid)
        bad = dict(good,轴承温度=["环境温度"])
        self.assertFalse(self.v.submit("x",bad,CRITERIA,200)["checks"]["新格式"]["pass"])

    def test_fresh_then_repair(self):
        self.assertEqual(self.task.step(scripted,self.v)["status"],"proposed")
        other = self.reopened()
        failed = other.step(scripted,self.v)
        self.assertEqual(set(failed["feedback"]),{"混合表","旧格式"})
        final = other.run(scripted,self.v)
        self.assertEqual((final["status"],final["calls"]),("passed",2))
        self.assertNotEqual(failed["operation"],final["operation"])
        self.assertEqual(final,self.task.run(None,None))

    def test_unsampled_alias_rejected(self):
        v = scripted({"feedback":{"bad":1}})["candidate"]
        v["设备编号"].append("unverified")
        self.assertFalse(self.v.submit("x",v,CRITERIA,200)["checks"]["新格式"]["pass"])

    def test_strict_receipts(self):
        for problem in ("wrong_id","missing","false_str","empty_detail","missing_result","extra"):
            with self.subTest(problem):
                t = Task(self.folder/problem, self.clock)
                t.create("check", ["a"])
                def submit(key,candidate,checks,deadline):
                    r = evidence(key,checks)
                    if problem=="wrong_id": r["key"]+="!"
                    if problem=="missing": r["checks"]={}
                    if problem=="false_str": r["checks"]["a"]["pass"]="false"
                    if problem=="empty_detail": r["checks"]["a"]["detail"]=" "
                    if problem=="missing_result": r.pop("status")
                    if problem=="extra": r["checks"]["b"]=r["checks"]["a"]
                    return r
                self.jobs.submit=submit
                self.assertEqual(t.run(scripted,self.jobs)["status"],"reconcile")

    def test_replay_of_old_failure_cannot_pass(self):
        self.task.step(scripted,self.v)
        old = self.task.step(scripted,self.v)
        self.jobs.submit = lambda *args: evidence(old["operation"],CRITERIA)
        self.assertEqual(self.task.run(scripted,self.jobs)["status"],"reconcile")

    def test_no_change_stops(self):
        same = lambda ctx: scripted({"feedback":{}})
        final = self.task.run(same,self.v)
        self.assertEqual((final["reason"],final["calls"]),("repeated_candidate",2))

    def test_limit_no_extra_inference(self):
        t = Task(self.folder/"one",self.clock)
        t.create(GOAL,CRITERIA,calls=1)
        end = t.run(scripted,self.v)
        self.assertEqual((end["status"],end["calls"]),("exhausted",1))
        self.assertEqual(t.step(None,None),end)

    def test_last_allowed_candidate_can_pass(self):
        t = Task(self.folder/"one",self.clock)
        t.create(GOAL,CRITERIA,calls=2)
        self.assertEqual(t.run(scripted,self.v)["status"],"passed")

    def test_deadline_before_first_request(self):
        self.clock.now=160
        s = self.task.run(None,None)
        self.assertEqual((s["status"],s["calls"]),("expired",0))

    def test_late_agent_no_submission(self):
        def late(ctx):
            self.clock.now=161
            return scripted(ctx)
        self.assertEqual(self.task.run(late,self.jobs)["status"],"expired")
        self.assertEqual(self.jobs.sent,[])

    def test_late_receipt(self):
        def late(k,v,checks,deadline):
            self.clock.now=deadline+1
            return evidence(k,checks)
        self.jobs.submit=late
        self.assertEqual(self.task.run(scripted,self.jobs)["status"],"expired")

    def test_wait_does_not_spin(self):
        start=self.task.run(scripted,self.jobs)
        self.assertEqual((start["status"],start["wake"]),("waiting",110))
        for _ in range(5):
            self.assertEqual(self.reopened().run(None,self.jobs),start)
        self.assertFalse(self.jobs.queries)
        self.clock.now=110
        end=self.reopened().run(None,self.jobs)
        self.assertEqual((end["status"],end["calls"]),("passed",1))
        self.assertEqual(self.jobs.sent,self.jobs.queries)

    def test_wait_never_past_deadline(self):
        self.clock.now=159
        self.assertEqual(self.task.run(scripted,self.jobs)["wake"],160)
        self.clock.now=160
        self.assertEqual(self.task.step(None,self.jobs)["status"],"expired")
        self.assertFalse(self.jobs.queries)

    def test_cancel_pending(self):
        self.task.run(scripted,self.jobs)
        self.reopened().cancel()
        self.clock.now=120
        self.assertEqual(self.task.step(None,self.jobs,reconcile=True)["status"],"cancelled")
        self.assertFalse(self.jobs.queries)

    def test_cancel_during_model(self):
        def agent(ctx):
            self.reopened().cancel()
            return scripted(ctx)
        self.assertEqual(self.task.run(agent,self.jobs)["status"],"cancelled")
        self.assertFalse(self.jobs.sent)

    def test_cancel_late_write(self):
        def submit(key,*args):
            self.reopened().cancel()
            return evidence(key,CRITERIA)
        self.jobs.submit=submit
        self.assertEqual(self.task.run(scripted,self.jobs)["status"],"cancelled")

    def test_reconcile_after_process_loss(self):
        submit=self.jobs.submit
        def interrupted(*args):
            submit(*args)
            raise SystemExit(12)
        self.jobs.submit=interrupted
        with self.assertRaises(SystemExit):
            self.task.run(scripted,self.jobs)
        other=self.reopened()
        self.assertEqual(other.run(None,self.jobs)["status"],"checking")
        s=other.step(None,self.jobs,reconcile=True)
        self.assertEqual((s["status"],s["calls"]),("passed",1))
        self.assertEqual(self.jobs.sent,[s["operation"]])
        self.assertEqual(self.jobs.sent,self.jobs.queries)

    def test_unknown_external_state_not_repeated(self):
        def broken(key,*a):
            self.jobs.sent.append(key)
            raise TimeoutError("not persisted in checkpoint")
        self.jobs.submit=broken
        self.assertEqual(self.task.run(scripted,self.jobs)["status"],"reconcile")
        for _ in range(3):
            self.assertEqual(self.task.step(None,self.jobs,reconcile=True)["status"],"reconcile")
        self.assertEqual(len(self.jobs.sent),1)

    def test_budget_debited_before_model_loss(self):
        def loss(ctx):
            raise SystemExit
        with self.assertRaises(SystemExit):
            self.task.run(loss,self.jobs)
        s=self.reopened().run(None,None)
        self.assertEqual((s["status"],s["calls"],s["remaining"]),("generating",1,2))
        with self.assertRaises(ValueError):
            self.task.recover_generation(s["seq"],confirmed_stopped=False)
        with self.assertRaises(ValueError):
            self.task.recover_generation(s["seq"]-1,confirmed_stopped=True)
        self.task.recover_generation(s["seq"],confirmed_stopped=True)
        final=self.reopened().run(scripted,self.v)
        self.assertEqual((final["calls"],final["remaining"],final["status"]),(3,0,"passed"))

    def test_deny_unsupported_actions(self):
        for i, action in enumerate(({"passed":True},{"action":"publish"},{"candidate":{},"tool":"cmd"})):
            t=Task(self.folder/str(i),self.clock)
            t.create(GOAL,CRITERIA)
            self.assertEqual(t.run(lambda ctx:action,self.jobs)["reason"],"unsupported_action")
        self.assertFalse(self.jobs.sent)

    def test_permission_barrier(self):
        self.jobs.submit=lambda k,*a: {"key":k,"status":"denied"}
        self.assertEqual(self.task.run(scripted,self.jobs)["reason"],"permission_required")

    def test_missing_input(self):
        end=self.task.run(lambda ctx:{"blocked":"缺少来源"},self.jobs)
        self.assertEqual((end["status"],end["reason"]),("blocked","missing_input"))
        self.assertFalse(self.jobs.sent)

    def test_constraint_changed_before_submission(self):
        first=self.task.step(scripted,self.v)
        changed=self.task.amend("额外要求",["附加项"])
        self.assertIn(GOAL,changed["goal"])
        self.assertEqual(changed["checks"],CRITERIA+["附加项"])
        self.assertEqual((changed["remaining"],changed["deadline"]),(2,160))
        second=self.task.step(scripted,self.jobs)
        self.assertNotEqual(first["operation"],second["operation"])
        self.jobs.submit=lambda k,*a:evidence(k,CRITERIA)
        self.assertEqual(self.task.step(None,self.jobs)["status"],"reconcile")

    def test_two_workers_one_model_call(self):
        gate=threading.Barrier(2,timeout=5)
        calls=[]
        def agent(ctx):
            calls.append(1)
            gate.wait()
            gate.wait()
            return scripted(ctx)
        th=threading.Thread(target=self.task.step,args=(agent,self.jobs))
        th.start()
        gate.wait()
        self.assertEqual(self.reopened().step(None,self.jobs)["status"],"generating")
        gate.wait()
        th.join(5)
        self.assertEqual((calls,self.task.read()["status"]),([1],"proposed"))

    def test_duplicate_task_or_stale_write(self):
        snap=self.task.read()
        with self.assertRaises(Conflict):
            self.reopened().create("conflict",["x"])
        self.task.step(scripted,self.v)
        with self.assertRaises(Conflict):
            self.task._save(snap,"passed","stale")

    def test_empty_checks_invalid(self):
        with self.assertRaises(ValueError):
            Task(self.folder/"blank").create("x",[])


if __name__=="__main__":
    unittest.main(verbosity=2)
