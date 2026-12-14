"""Offline cross-host layout and explicit control regressions."""
from pathlib import Path
import json
import subprocess
import sys
import tempfile
import unittest

from tools.host_skill import build, FILES, NAME, SOURCE
from verify_continue import Task
from tests.test_engine import Clock, Jobs
from examples.inspection import GOAL, CRITERIA, Inspection, scripted


class Fixture(unittest.TestCase):
    def setUp(self):
        scratch = Path(__file__).absolute().parents[1] / "work" / "controls"
        scratch.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=str(scratch))
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.database = self.root / "task.sqlite"
        self.checker = SOURCE / "scripts" / "check.py"

    def call(self, action, *extra, expect=0):
        args = [sys.executable, "-B", str(self.checker), action, "--state", str(self.database)]
        if action in ("on", "check"):
            args += ["--goal", "test"]
        p = subprocess.run(args + list(extra), cwd=self.root, capture_output=True,
                           encoding="utf8", timeout=20)
        self.assertEqual(p.returncode, expect, (p.stdout, p.stderr))
        return json.loads(p.stdout.strip().splitlines()[-1])

    def check(self, name="test.py", expect=0):
        return self.call("check", "--track", "a.txt", "--guard", name,
                         "--", sys.executable, "-B", name, expect=expect)


class Controls(Fixture):
    def setUp(self):
        super().setUp()
        (self.root/"a.txt").write_text("bad")
        (self.root/"test.py").write_text(
            "from pathlib import Path\nPath('ran').touch()\n"
            "raise SystemExit(Path('a.txt').read_text()!='ok')\n")

    def test_initially_off_no_execution(self):
        self.assertEqual(self.call("status",expect=2)["mode"], "off")
        self.assertEqual(self.check(expect=2)["status"], "off")
        self.assertFalse(self.database.exists())
        self.assertFalse((self.root/"ran").exists())

    def test_presets_and_custom(self):
        for preset,n,minutes in (("light",2,5), ("standard",3,15), ("deep",6,30)):
            self.database = self.root / (preset+".db")
            s = self.call("on", "--preset", preset)
            self.assertEqual((s["mode"],s["limit"],s["minutes"]), ("on",n,minutes))
        tuned = self.call("set","--preset","standard","--attempts","7")
        self.assertEqual((tuned["minutes"],tuned["limit"]), (15,7))
        self.assertFalse((self.root/"ran").exists())

    def test_resume_no_renewal(self):
        first = self.call("on", "--preset", "standard")
        self.check(expect=1)
        paused = self.call("off")
        self.assertEqual((paused["mode"],paused["remaining"]), ("off",2))
        (self.root/"a.txt").write_text("ok")
        self.assertEqual(self.check(expect=2)["attempts"],1)
        tuned = self.call("set","--minutes","20","--attempts","2")
        self.assertEqual(tuned["mode"],"off")
        self.assertAlmostEqual(tuned["deadline"] - first["deadline"],300)
        for _ in range(2):
            s = self.call("on")
            self.assertEqual((s["deadline"],s["remaining"]), (tuned["deadline"],1))
        result = self.check()
        self.assertEqual((result["status"],result["mode"]), ("passed","off"))
        self.assertEqual(self.call("on",expect=2)["status"],"passed")

    def test_set_requires_explicit_changes(self):
        s = self.call("on")
        self.assertEqual(self.call("on","--preset","deep",expect=2)["status"],"use_set")
        self.assertEqual(self.call("set",expect=2)["status"],"limits_required")
        for flag,value in [("--minutes","nan"),("--minutes","0"),("--attempts","-1")]:
            self.call("set",flag,value,expect=2)
        self.assertEqual(self.call("status",expect=2)["deadline"],s["deadline"])

    def test_reject_retarget(self):
        self.call("on")
        self.assertEqual(self.call("on","--goal","different",expect=2)["status"],"contract_changed")
        self.assertEqual(self.call("status",expect=2)["attempts"],0)

    def test_terminal_cancel(self):
        self.call("on")
        self.call("off")
        self.assertEqual(self.call("cancel")["status"],"cancelled")
        self.assertEqual(self.call("set","--minutes","60",expect=2)["status"],"cancelled")
        self.assertEqual(self.call("on",expect=2)["mode"],"off")
        self.assertEqual(self.check(expect=2)["mode"],"off")
        self.assertFalse((self.root/"ran").exists())

    def test_late_pass_does_not_override_control(self):
        for signal,expected in [("off","off"),("cancel","cancelled")]:
            self.database = self.root/(signal+".db")
            self.call("on")
            (self.root/"test.py").write_text(
                "import subprocess,sys\nsubprocess.run([sys.executable,'-B',"
                +ascii(str(self.checker))+","+repr(signal)+",'--state',"
                +ascii(str(self.database))+"], check=True)\n")
            self.assertEqual(self.check(expect=2)["status"],expected)
            s = self.call("status",expect=2)
            self.assertEqual((s["attempts"],s["mode"]),(1,"off"))

    def test_cannot_refund_used_attempts(self):
        self.call("on")
        self.check(expect=1)
        (self.root/"a.txt").write_text("still bad")
        self.check(expect=1)
        self.assertEqual(self.call("set","--attempts","1",expect=2)["status"],"below_used_attempts")
        self.assertEqual(self.call("status",expect=2)["attempts"],2)

    def test_expired_is_final(self):
        self.call("on","--minutes","0.00000001")
        self.assertEqual(self.call("set","--minutes","60",expect=2)["status"],"expired")
        self.assertEqual(self.check(expect=2)["status"],"expired")


class Hosts(Fixture):
    def test_matrix_and_explicit_gate(self):
        for host,via,folder in [
            ("codex",None,".agents/skills"), ("claude-code",None,".claude/skills"),
            ("dsh",None,".dsh/skills"), ("hermes",None,".hermes/skills"),
            ("workbuddy",None,".codebuddy/skills"),
            ("antigravity",None,".agents/skills"), ("openclaw",None,"skills"),
            ("orca","codex",".agents/skills"), ("orca","claude-code",".claude/skills"),
            ("gemini-cli",None,".agents/skills"), ("portable",None,".agents/skills")]:
            with self.subTest(host=host, via=via):
                p = self.root/(host+(via or ""))
                p.mkdir()
                if host=="hermes":
                    (p/".git").mkdir()
                self.assertFalse(build(host,p,via)["installed"])
                dest = p/folder/NAME
                self.assertFalse(dest.exists())
                s = build(host,p,via,apply=True)
                self.assertEqual(Path(s["directory"]),dest)
                self.assertEqual(s["mode"],"off")
                for n in FILES:
                    self.assertTrue((dest/n).is_file())
                text = (dest/"SKILL.md").read_text(encoding="utf8")
                self.assertEqual("disable-model-invocation: true" in text,
                                 (via or host) in ("dsh","openclaw","claude-code"))
                self.assertIn("allow_implicit_invocation: false",
                              (dest/"agents/openai.yaml").read_text(encoding="utf8"))
                self.checker = dest/"scripts/check.py"
                self.assertEqual(self.call("status",expect=2)["mode"],"off")
                self.assertFalse(self.database.exists())

    def test_no_overwrite(self):
        build("codex",self.root,apply=True)
        p = self.root/".agents"/"skills"/NAME/"SKILL.md"
        p.write_text("local changes")
        with self.assertRaises(FileExistsError):
            build("antigravity",self.root,apply=True)
        self.assertEqual(p.read_text(),"local changes")

    def test_context_required(self):
        for host,via in [("orca",None), ("orca","unknown"), ("codex","codex"), ("hermes",None)]:
            with self.assertRaises(ValueError):
                build(host,self.root,via,apply=True)
        self.assertFalse(list(self.root.iterdir()))


class SDK(Fixture):
    def setUp(self):
        super().setUp()
        self.clock = Clock()
        self.task = Task(self.database, self.clock)
        self.assertEqual(self.task.status()["mode"],"off")
        self.task.create(GOAL,CRITERIA,seconds=60,calls=3)

    def test_reopen_while_off(self):
        self.task.step(scripted, Inspection())
        self.task.pause()
        other = Task(self.database, self.clock)
        self.assertEqual(other.run(None,None)["status"],"paused")
        self.clock.now += 10
        other.set_limits(calls=2,seconds=45)
        self.assertEqual(other.status()["seconds_left"],35)
        self.assertEqual(other.status()["mode"],"off")
        self.assertEqual(other.resume()["remaining"],1)
        self.assertEqual(other.run(scripted,Inspection())["status"],"passed")
        self.assertEqual(other.status()["mode"],"off")

    def test_no_extension_on_pause(self):
        self.task.pause()
        self.clock.now = 160
        self.assertEqual(self.task.status()["status"],"expired")
        self.assertEqual(self.task.resume()["status"],"expired")
        self.assertEqual(self.task.status()["mode"],"off")
        with self.assertRaises(ValueError):
            self.task.set_limits(seconds=200)

    def test_unknown_receipt_stays_held(self):
        jobs = Jobs()
        old = jobs.submit
        def delayed(*args):
            result = old(*args)
            self.task.pause()
            return result
        jobs.submit = delayed
        self.assertEqual(self.task.run(scripted,jobs)["status"],"paused")
        self.assertEqual(self.task.resume()["status"],"checking")
        self.assertEqual(self.task.run(scripted,jobs)["status"],"checking")
        self.assertEqual(self.task.step(None,jobs,reconcile=True)["status"],"passed")
        self.assertEqual(jobs.sent, jobs.queries)

    def test_pending_limit_preserves_due_time(self):
        jobs = Jobs()
        self.task.run(scripted,jobs)
        self.assertEqual(self.task.set_limits(seconds=5)["wake"],105)
        self.assertEqual(self.task.set_limits(seconds=20)["wake"],110)
        self.task.pause()
        self.clock.now = 112
        self.assertEqual(self.task.run(None,jobs)["status"],"paused")
        self.assertEqual(jobs.queries,[])
        self.task.resume()
        self.assertEqual(self.task.run(None,jobs)["status"],"passed")
        self.assertEqual(jobs.sent,jobs.queries)

    def test_cancel_beats_resume_and_limits(self):
        self.task.pause()
        self.task.cancel()
        self.assertEqual(self.task.resume()["status"],"cancelled")
        with self.assertRaises(ValueError):
            self.task.set_limits(calls=8)
