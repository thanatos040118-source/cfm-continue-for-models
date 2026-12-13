"""No transport is opened. end_turn belongs to the trusted collector, never to model text."""
import json
from pathlib import Path
import tempfile
import unittest

from verify_continue import PROFILES, Task, agent, final_output


def event(cursor="resume-1"):
    return {"status":"completed","phase":"final_answer","text":'{"candidate":{"draft":true}}',
            "end_turn":False,"continuation_id":cursor}


class EndTurn(unittest.TestCase):
    def setUp(self):
        root=Path(__file__).absolute().parents[1]/"work"/"collector"
        root.mkdir(parents=True,exist_ok=True)
        d=tempfile.TemporaryDirectory(dir=str(root))
        self.addCleanup(d.cleanup)
        self.path=Path(d.name)/"task.sqlite"
        self.task=Task(self.path)
        self.task.create_persistent("finish a report",["ready"])
        self.profile=PROFILES["gpt-6.2-sol"]
        self.sent=[]
        self.resumed=[]
        self.checked=[]

    def send(self,profile,body,deadline):
        self.sent.append(body)
        return event()

    def resume(self,profile,cursor,deadline):
        self.resumed.append(cursor)
        return {"status":"completed","phase":"final_answer",
                "text":json.dumps({"candidate":{"final":True}}),"end_turn":True}

    def submit(self,key,proposal,checks,deadline):
        self.checked.append(proposal)
        return dict(status="checked",key=key,checks={"ready":{"pass":True,"detail":"ok"}})

    def test_reopen_and_resume_same_turn_without_submitting_draft(self):
        a=agent(self.profile,self.send,resume=self.resume)
        first=self.task.step(a,self)
        self.assertEqual(first["reason"],"host_requested_continuation")
        self.assertEqual(self.checked,[])
        t=Task(self.path)
        t.pause()
        self.assertEqual(t.run(a,self)["status"],"paused")
        t.resume()
        result=t.run(a,self)
        self.assertEqual((result["status"],result["calls"]),("passed",2))
        self.assertEqual(self.checked,[{"final":True}])
        self.assertEqual(len(self.sent),1)
        self.assertEqual(self.resumed,["resume-1"])

    def test_no_continuation_callback_fails_closed(self):
        with self.assertRaises(ValueError):
            final_output("codex",event())
        self.assertEqual(self.task.run(agent(self.profile,self.send),self)["status"],"blocked")
        self.assertFalse(self.checked)

    def test_repeated_continuation_id_stops(self):
        def resume(profile,cursor,deadline):
            return event()
        result=self.task.run(agent(self.profile,self.send,resume=resume),self)
        self.assertEqual((result["calls"],result["reason"]),(2,"repeated_continuation"))
        self.assertFalse(self.checked)

    def test_explicit_hard_call_limit_wins(self):
        self.task.set_limits(calls=1)
        result=self.task.run(agent(self.profile,self.send,resume=self.resume),self)
        self.assertEqual(result["status"],"exhausted")
        self.assertFalse(self.resumed)
        self.assertFalse(self.checked)

    def test_never_take_a_control_signal_from_model_text(self):
        def bad(profile,body,deadline):
            return {"status":"completed","phase":"final_answer","text":'{"continue_from":"not-a-cursor"}'}
        result=self.task.run(agent(self.profile,bad,resume=self.resume),self)
        self.assertEqual(result["status"],"blocked")
        self.assertFalse(self.resumed)

    def test_no_resume_with_pending_tools(self):
        def bad(profile,body,deadline):
            return dict(event(),tool_calls=[{"pending":True}])
        result=self.task.run(agent(self.profile,bad,resume=self.resume),self)
        self.assertEqual(result["status"],"blocked")
        self.assertFalse(self.resumed)


if __name__=="__main__":
    unittest.main()
