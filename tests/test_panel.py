"""Offline exercises for the local switch. No authenticated host or model required."""
import contextlib
import http.client
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest import mock

BASE = Path(__file__).absolute().parents[1]
SCRIPTS = BASE / "skills" / "cfm" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import panel
import panel_state as state
import check
import prompt


class PanelTest(unittest.TestCase):
    def setUp(self):
        temp = BASE / "work" / "panel-tests"
        temp.mkdir(parents=True, exist_ok=True)
        work = tempfile.TemporaryDirectory(dir=str(temp))
        self.addCleanup(work.cleanup)
        self.root = Path(work.name) / "sample project 测试"
        self.root.mkdir()
        self.ui = panel.WorkspacePanel(self.root)

    def act(self, action, **kwargs):
        now = self.ui.snapshot()
        return self.ui.handle(dict(action=action, key=now["key"], uid=now["uid"],
                                   seq=now["seq"], **kwargs))

    def start(self, owner=""):
        return self.act("start", attempts=3, minutes=15, owner=owner)

    def connect(self, host="codex"):
        self.act("connect", host=host, confirmed=True)

    def event(self, session, host="codex", **extra):
        event = dict(cwd=str(self.root), hook_event_name="UserPromptSubmit",
                     session_id=session, prompt="private-prompt-68df945d")
        if host == "antigravity":
            event = dict(cwd=str(self.root), hookEventName="PreInvocation",
                         conversationId=session, rootConversationId=session,
                         lastUserInput="private-prompt-68df945d")
        event.update(extra)
        return prompt.hook(event, host, prompt.fingerprint(self.root))

    def test_loading_or_cancelling_picker_has_no_effect(self):
        self.assertEqual(self.ui.snapshot()["mode"], "off")
        self.assertFalse(state.directory(self.root).exists())
        empty = panel.WorkspacePanel(picker=lambda:"")
        self.assertIsNone(empty.handle({"action":"choose"})["project"])
        with self.assertRaises(state.PanelError):
            empty.handle({"action":"start","attempts":1,"minutes":1})
        self.assertFalse(state.directory(self.root).exists())

    def test_no_absolute_project_path_accepted_from_the_browser(self):
        other = self.root.parent
        ui = panel.WorkspacePanel(picker=lambda:str(self.root))
        selected = ui.handle({"action":"choose", "path":str(other)})
        self.assertEqual(selected["project"], str(self.root))
        with self.assertRaises(state.PanelError):
            ui.handle({"action":"start", "key":prompt.fingerprint(other),"uid":"","seq":0})
        self.assertFalse(state.directory(self.root).exists())

    def test_pause_resume_and_tuning_retain_start(self):
        one = self.start()
        self.assertEqual(one["mode"],"on")
        paused = self.act("off")
        self.assertEqual(paused["mode"],"off")
        data = self.act("set", attempts=5, minutes=30)
        self.assertEqual(data["mode"],"off")
        resumed = self.act("on")
        self.assertEqual(resumed["deadline"], one["deadline"]+900)
        self.assertEqual(resumed["uid"], one["uid"])
        self.assertEqual(resumed["remaining"], 5)
        self.assertEqual(panel.WorkspacePanel(self.root).snapshot()["mode"],"on")

    def test_stale_window_cannot_undo_an_off(self):
        old = self.start()
        self.act("off")
        with self.assertRaises(state.PanelError):
            self.ui.handle(dict(action="on", uid=old["uid"],seq=old["seq"],key=old["key"]))
        self.assertEqual(self.ui.snapshot()["mode"],"off")

    def test_stop_survives_progress_between_paint_and_click(self):
        for action in ("off","cancel"):
            old = self.start()
            (self.root/"sample").write_bytes(b"sample")
            command = [sys.executable,"-I","-B",str(SCRIPTS/"check.py"),"check",
                       "--state",str(state.db_path(self.root,old["uid"])),"--goal",old["uid"],
                       "--track","sample","--",sys.executable,"-c","raise SystemExit(1)"]
            proc = subprocess.run(command,capture_output=True,cwd=str(self.root),timeout=15)
            self.assertEqual(proc.returncode,1,proc.stderr)
            self.assertEqual(json.loads(proc.stdout)["status"],"failed")
            # Browser could have seen the previous ready or running record.
            seq = old["seq"] + int(action=="off")
            stopped = self.ui.handle(dict(action=action,uid=old["uid"],key=old["key"],seq=seq))
            self.assertEqual((stopped["mode"],stopped["attempts"]),("off",1))
            if action=="off":
                self.assertEqual(self.act("on")["remaining"],2)
                self.act("cancel")
            else:
                self.assertEqual(stopped["status"],"cancelled")

    def test_stale_stop_does_not_override_user_settings_or_a_different_task(self):
        old = self.start()
        self.act("set",attempts=4,minutes=15)
        request = dict(action="off",uid=old["uid"],key=old["key"],seq=old["seq"])
        with self.assertRaises(state.PanelError):
            self.ui.handle(request)
        request["action"] = "cancel"
        self.act("off")
        self.act("on")
        with self.assertRaises(state.PanelError):
            self.ui.handle(request)
        self.act("cancel")
        new = self.start()
        with self.assertRaises(state.PanelError):
            self.ui.handle(request)
        self.assertEqual(self.ui.snapshot()["uid"],new["uid"])
        self.assertEqual(self.ui.snapshot()["mode"],"on")

    def test_bad_budgets_do_not_create_task(self):
        for n,m in [(0,1),(1000,2),(True,4),(1,0),(1,1441),("2",10),(3,1.2)]:
            with self.assertRaises(state.PanelError):
                self.act("start",attempts=n,minutes=m)
        self.assertFalse(state.directory(self.root).exists())

    def test_expiration_and_cancel_are_terminal(self):
        old = self.start()
        with mock.patch.object(state.time, "time", return_value=old["deadline"]+1):
            self.assertEqual(self.ui.snapshot()["status"], "expired")
            with self.assertRaises(state.PanelError):
                self.act("on")
            new = self.start()
            self.assertNotEqual(old["uid"],new["uid"])
        self.assertEqual(self.act("cancel")["status"],"cancelled")
        with self.assertRaises(state.PanelError):
            self.act("on")

    def test_corrupt_current_pointer_fails_closed(self):
        base = state.prepare(self.root)
        (base/"current").write_text("../other",encoding="ascii")
        with self.assertRaises(state.PanelError):
            self.ui.snapshot()

    def test_no_other_conversation_can_claim_and_resume_requires_same_owner(self):
        self.connect()
        self.event("expected-session-14",hook_event_name="SessionStart")
        owner = self.ui.snapshot()["peers"][0]["owner"]
        self.start(owner)
        self.assertEqual(self.event("unrelated-session"),{})
        self.assertFalse(self.ui.snapshot()["received"])
        result = self.event("expected-session-14")["hookSpecificOutput"]
        self.assertEqual(result["hookEventName"],"UserPromptSubmit")
        self.assertIn(state.identity(self.root),result["additionalContext"])
        self.assertTrue(self.ui.snapshot()["received"])
        self.act("off")
        self.assertIn("is off",self.event("expected-session-14")["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(self.event("expected-session-14"),{})
        with self.assertRaises(state.PanelError):
            self.act("on",owner="")
        self.act("on",owner=owner)
        self.assertFalse(self.ui.snapshot()["received"])
        self.assertIn("hookSpecificOutput",self.event("expected-session-14"))
        for file in state.directory(self.root).iterdir():
            data = file.read_bytes()
            self.assertNotIn(b"expected-session-14",data)
            self.assertNotIn(b"private-prompt-68df945d",data)
        self.assertNotIn("private-prompt",result["additionalContext"])

    def test_unauthorized_event_shapes_and_local_only_mode(self):
        self.connect()
        self.start()
        self.assertEqual(self.event("s",agent_id="child"),{})
        self.assertEqual(self.event("s",agent_type="child"),{})
        self.assertEqual(self.event("s",cwd=str(self.root.parent)),{})
        self.assertEqual(self.event("s",hook_event_name="Stop"),{})
        self.assertEqual(self.ui.snapshot()["peers"],[])
        self.assertEqual(self.event("s"),{})
        self.assertFalse(self.ui.snapshot()["owner"])
        self.assertFalse(self.ui.snapshot()["received"])

    def test_antigravity_injects_only_on_transition_and_only_top_level(self):
        self.connect("antigravity")
        hook = json.loads((self.root/".agents/hooks.json").read_text(encoding="utf8"))["cfm"]
        self.assertEqual(set(hook),{"SessionStart","PreInvocation","Stop"})
        self.assertEqual(hook["PreInvocation"][0]["type"],"command")
        self.assertEqual(self.event("worker","antigravity",rootConversationId="main"),{})
        self.assertEqual(self.event("worker","antigravity",rootConversationId=None),{})
        self.assertEqual(self.ui.snapshot()["peers"],[])
        self.event("main","antigravity",hookEventName="SessionStart")
        owner = self.ui.snapshot()["peers"][0]["owner"]
        self.start(owner)
        def once():
            return self.event("main","antigravity")
        def read():
            return once()["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn("enabled",read())
        self.assertEqual(once(),{})
        self.act("off")
        self.assertIn("is off",read())
        self.assertEqual(once(),{})
        self.act("on",owner=owner)
        self.assertIn("enabled",read())

    def test_confirmed_configuration_only_and_no_overwrite(self):
        with self.assertRaises(state.PanelError):
            self.act("connect",host="claude",confirmed=False)
        p = self.root/".claude/settings.local.json"
        self.assertFalse(p.exists())
        p.parent.mkdir()
        p.write_bytes(b"{}")
        self.assertEqual(self.ui.snapshot()["connections"]["claude"],"occupied")
        for action in ("connect","disconnect"):
            with self.assertRaises(state.PanelError):
                self.act(action,host="claude",confirmed=True)
        self.assertEqual(p.read_bytes(),b"{}")

    def test_modified_connection_is_owned_by_user(self):
        self.connect()
        path = self.root/".codex/hooks.json"
        body = path.read_bytes()+b"\n"
        path.write_bytes(body)
        self.assertEqual(prompt.connection(self.root,"codex"),"occupied")
        with self.assertRaises(state.PanelError):
            self.act("disconnect",host="codex",confirmed=True)
        self.assertEqual(path.read_bytes(),body)

    def test_moved_python_can_archive_original_configuration(self):
        self.connect()
        path = self.root/".codex/hooks.json"
        body = path.read_bytes()
        with mock.patch.object(prompt,"python_path",return_value=Path("other-python.exe")):
            self.assertEqual(prompt.connection(self.root,"codex"),"outdated")
            self.act("disconnect",host="codex",confirmed=True)
        self.assertFalse(path.exists())
        self.assertEqual(next((self.root/".verify-and-continue"/"archive").glob("codex-hooks.json.vac-off-*")).read_bytes(),body)

    def test_real_hook_process_uses_only_selected_synthetic_event(self):
        self.connect("claude")
        config = json.loads((self.root/".claude/settings.local.json").read_text(encoding="utf8"))
        handler = config["hooks"]["UserPromptSubmit"][0]["hooks"][0]
        self.assertEqual(handler["command"],str(prompt.python_path()))
        self.assertIn("-I",handler["args"])
        def send(session):
            event = dict(hook_event_name="UserPromptSubmit",session_id=session,
                         prompt="sample",cwd=str(self.root))
            proc = subprocess.run([handler["command"]]+handler["args"],capture_output=True,
                                  input=json.dumps(event).encode(),cwd=str(self.root),timeout=10)
            self.assertEqual(proc.returncode,0,proc.stderr)
            return json.loads(proc.stdout)
        self.assertEqual(send("one"),{})
        self.start(self.ui.snapshot()["peers"][0]["owner"])
        self.assertEqual(send("two"),{})
        self.assertIn("hookSpecificOutput",send("one"))

    def test_inflight_success_cannot_reverse_off_or_cancellation(self):
        before = Path.cwd()
        self.addCleanup(os.chdir, before)
        os.chdir(str(self.root))
        artifact = self.root/"artifact"
        artifact.write_bytes(b"ok")
        for operation, expected in (("off","interrupted"),("cancel","cancelled")):
            old = self.start()
            args = SimpleNamespace(track=[artifact],guard=[],goal=old["uid"],
                                   state=state.db_path(self.root,old["uid"]))
            with state.open_task(self.root,old["uid"]) as db:
                original_last = check.last
                finished = []
                locks = []
                def child(*a,**kw):
                    self.assertFalse(db.in_transaction)
                    self.assertEqual(self.ui.snapshot()["phase"],"running")
                    self.act(operation)
                    finished.append(True)
                    return SimpleNamespace(returncode=0)
                def audit(conn):
                    if conn is db and finished:
                        locks.append(conn.in_transaction)
                    return original_last(conn)
                with mock.patch.object(check.subprocess,"run",side_effect=child), \
                     mock.patch.object(check,"last",side_effect=audit), \
                     contextlib.redirect_stdout(io.StringIO()):
                    self.assertNotEqual(check.check(db,check.last(db),args,["fake-test"]),0)
                self.assertEqual(locks,[True])
            result = self.ui.snapshot()
            self.assertEqual((result["phase"],result["mode"],result["attempts"]),(expected,"off",1))
            if operation == "off":
                self.assertEqual(self.act("on")["remaining"],2)
                self.act("cancel")

    def test_loopback_origin_token_and_shutdown(self):
        with panel.LocalPanel(self.ui) as server:
            self.assertEqual(server.server_address[0],"127.0.0.1")
            thread = threading.Thread(target=server.serve_local,daemon=True)
            thread.start()
            try:
                def send(action, **override):
                    h = {"X-VAC":server.token,"Origin":server.origin,"Content-Type":"application/json"}
                    h.update(override)
                    conn = http.client.HTTPConnection(server.host,timeout=5)
                    try:
                        conn.request("POST","/state",json.dumps({"action":action}),headers=h)
                        res = conn.getresponse()
                        self.assertEqual(res.getheader("Cache-Control"),"no-store")
                        return res.status,json.loads(res.read())
                    finally:
                        conn.close()
                for bad in ({"X-VAC":"missing"},{"Origin":"null"},{"Host":"invalid"}):
                    self.assertEqual(send("quit",**bad)[0],403)
                    self.assertFalse(server.done.is_set())
                self.assertEqual(send("status")[1]["mode"],"off")
                self.assertEqual(send("quit"),(200,{"closed":True}))
            finally:
                server.done.set()
                thread.join(4)
                self.assertFalse(thread.is_alive())


if __name__ == "__main__":
    unittest.main()
