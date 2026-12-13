"""Run each request shape through the same independent local evaluator."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from verify_continue import PROFILES, Profile, Task, agent
from verify_continue.engine import encode
from examples.inspection import Inspection, CRITERIA, GOAL, scripted
from tests.test_protocols import envelope, Sandbox

CHECK = Path(__file__).absolute().parents[1]/"skills"/"cfm"/"scripts"/"check.py"


class Profiles(Sandbox):
    def test_matrix(self):
        self.assertEqual(len(PROFILES),12)
        for i,(name,profile) in enumerate(PROFILES.items()):
            with self.subTest(model=name):
                seen=[]
                def send(route,body,deadline):
                    self.assertEqual(route.model,name)
                    if route.protocol=="codex":
                        self.assertEqual(body["thread/start"]["model"],name)
                        text=body["turn/start"]["input"][0]["text"]
                    elif route.protocol=="gemini":
                        self.assertEqual(body["generationConfig"]["maxOutputTokens"],2048)
                        text=body["contents"][0]["parts"][0]["text"]
                    else:
                        self.assertEqual(body["model"],name)
                        text=body["messages"][0]["content"]
                    ctx=json.loads(text.split("\n",1)[1])
                    self.assertEqual(ctx["deadline"],deadline)
                    seen.append(ctx)
                    return envelope(route.protocol,encode(scripted(ctx)))
                job=Task(self.folder/(str(i)+".sqlite"))
                job.create(GOAL,CRITERIA,calls=2)
                result=job.run(agent(profile,send),Inspection())
                self.assertEqual(result["status"],"passed")
                self.assertEqual(len(seen),2)
                self.assertEqual(seen[0]["feedback"],{})
                self.assertEqual(set(seen[1]["feedback"]),{"旧格式","混合表"})

    def test_custom_and_clock(self):
        local=Profile("chat-completions","local-test")
        call=agent(local,lambda *a:envelope("deepseek",'{"candidate":{"ok":true}}'),clock=lambda:1)
        self.assertEqual(call({"deadline":2}),{"candidate":{"ok":True}})
        with self.assertRaises(TimeoutError):
            call({"deadline":1})
        with self.assertRaises(ValueError):
            Profile("missing","x")

    def test_no_implicit_fallback(self):
        calls=[]
        def reject(profile,body,deadline):
            calls.append(profile.model)
            raise PermissionError("quota")
        job=Task(self.folder/"denied.sqlite")
        job.create(GOAL,CRITERIA)
        result=job.run(agent(PROFILES["gemini-4-neon"],reject),Inspection())
        self.assertEqual(result["status"],"blocked")
        self.assertEqual(calls,["gemini-4-neon"])


class LocalChecker(Sandbox):
    def setUp(self):
        super().setUp()
        self.file=self.folder/"answer.txt"
        self.file.write_text("bad")
        self.test=self.folder/"verify.py"
        self.test.write_text('from pathlib import Path\n'
                             'print("executed")\n'
                             'raise SystemExit(Path("answer.txt").read_text()!="good")\n')
    def invoke(self,action="check",attempts=3):
        args=[sys.executable,"-B",str(CHECK),action,"--state","log.sqlite"]
        if action=="check":
            if not (self.folder/"log.sqlite").exists():
                subprocess.run([sys.executable,"-B",str(CHECK),"on","--state","log.sqlite",
                                "--goal","fix","--attempts",str(attempts)],
                               cwd=self.folder, capture_output=True,check=True,timeout=15)
            args+=["--track","answer.txt","--guard","verify.py","--goal","fix",
                   "--",sys.executable,"-B","verify.py"]
        r=subprocess.run(args,cwd=self.folder,capture_output=True,encoding="utf8",timeout=15)
        self.assertTrue(r.stdout,r.stderr)
        return json.loads(r.stdout.splitlines()[-1])["status"],r.returncode,"executed" in r.stdout

    def test_repair_and_stale(self):
        self.assertEqual(self.invoke(),("failed",1,True))
        self.assertEqual(self.invoke(),("unchanged_failure",2,False))
        self.file.write_text("good")
        self.assertEqual(self.invoke(),("passed",0,True))
        self.assertEqual(self.invoke(),("passed",0,False))
        self.file.write_text("bad")
        self.assertEqual(self.invoke("status"),("stale",2,False))

    def test_changed_validator(self):
        self.invoke()
        self.test.write_text('print("executed")\n')
        self.assertEqual(self.invoke(),("contract_changed",2,False))

    def test_cancel(self):
        self.invoke()
        self.invoke("cancel")
        self.file.write_text("good")
        self.assertEqual(self.invoke(),("cancelled",2,False))

    def test_budget(self):
        self.invoke(attempts=1)
        self.file.write_text("good")
        self.assertEqual(self.invoke(attempts=1),("budget_reached",2,False))

    def test_mutation_while_testing(self):
        self.test.write_text('from pathlib import Path\nPath("answer.txt").write_text("good")\n')
        self.assertEqual(self.invoke(),("changed_during_test",1,False))
