"""Behavioral tests. Host events and time are synthetic. The SQLite state is real."""
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = Path(__file__).absolute().parents[1]
SCRIPTS = ROOT / "skills" / "cfm" / "scripts"
sys.path.insert(0,str(SCRIPTS))
import check
import panel
import panel_state as state
import prompt
import vac_runtime

DAY = 86400
HALF = 43200


class Workspace(unittest.TestCase):
    def setUp(self):
        temp = ROOT/"work"/"native-tests"
        temp.mkdir(parents=True,exist_ok=True)
        td = tempfile.TemporaryDirectory(dir=str(temp))
        self.addCleanup(td.cleanup)
        self.root = Path(td.name)
        self.addCleanup(os.chdir,Path.cwd())
        os.chdir(str(self.root))
        self.controller = panel.WorkspacePanel(self.root)
        self.out = self.root/"sample.txt"
        self.out.write_bytes(b"first")
        self.test = self.root/"test.py"
        self.test.write_text("from pathlib import Path\nraise SystemExit(Path('sample.txt').read_bytes()!=b'ok')\n")

    def snap(self):
        return self.controller.snapshot()

    def click(self,action,**values):
        s = self.snap()
        return self.controller.handle(dict(action=action,uid=s["uid"],key=s["key"],seq=s["seq"],**values))

    def bind(self,host="codex"):
        self.click("connect",host=host,confirmed=True)
        self.event(host,"SessionStart")
        owner = next(p["owner"] for p in self.snap()["peers"] if p["host"]==host)
        return self.click("start",owner=owner)

    def event(self,host="codex",kind="UserPromptSubmit",**kw):
        if host=="antigravity":
            event = dict(conversationId="main",rootConversationId="main",hookEventName=kind,
                         lastUserInput="do work",fullyIdle=True,continuationActive=False,
                         terminationReason="NO_TOOL_CALL")
        else:
            event = dict(session_id="main",hook_event_name=kind,prompt="do work",
                         turn_id="turn1",stop_hook_active=False)
        event["cwd"]=str(self.root)
        event.update(kw)
        return prompt.hook(event,host,prompt.fingerprint(self.root))

    def command(self,op,*params):
        uid = state.identity(self.root)
        argv = [str(SCRIPTS/"check.py"),op,"--state",str(state.db_path(self.root,uid))]
        if op not in ("status","cancel","off","set"):
            argv.extend(("--goal",uid))
        return argv+list(params)

    def cli(self,op,*params):
        with contextlib.redirect_stdout(io.StringIO()) as stream, \
             mock.patch.object(sys,"argv",self.command(op,*params)):
            code = check.main()
        data = json.loads(stream.getvalue().strip().splitlines()[-1])
        return data["status"],code

    def verify(self,*extra):
        return self.cli("check",*extra,"--track","sample.txt","--guard","test.py",
                        "--",sys.executable,"-B","test.py")

    def mark(self):
        return self.cli("progress","--track","sample.txt")


class Rolling(Workspace):
    def test_window_and_no_count_cap(self):
        one = self.click("start")
        self.assertEqual((one["profile"],one["remaining"],one["limit"]),("persistent",None,None))
        self.assertEqual(one["deadline"]-one["started"],DAY)
        self.assertEqual(one["refresh_after"]-one["started"],HALF)
        for i in range(5):
            self.out.write_text(str(i))
            self.assertEqual(self.verify(),("failed",1))
        self.out.write_text("1")
        self.assertEqual(self.verify(),("unchanged_failure",2))
        self.assertEqual(self.snap()["attempts"],5)
        self.out.write_text("ok")
        self.assertEqual(self.verify(),("passed",0))
        self.assertEqual(self.snap()["mode"],"off")

    def test_ui_reads_do_not_extend_but_one_work_item_refreshes_once(self):
        one = self.click("start")
        t = one["started"]
        with mock.patch.object(time,"time",return_value=t+HALF):
            self.assertEqual(self.snap()["deadline"],t+DAY)
            self.assertEqual(self.cli("status"),("ready",2))
            self.assertEqual(self.snap()["seq"],one["seq"])
            self.assertEqual(self.mark(),("progress",0))
            self.assertEqual(self.snap()["deadline"],t+HALF+DAY)
            self.assertEqual(self.mark(),("no_progress",2))
            self.assertEqual(self.snap()["renewals"],1)
        with mock.patch.object(time,"time",return_value=t+4*DAY):
            self.assertEqual(self.snap()["renewals"],1)
            self.out.write_text("new")
            self.assertEqual(self.mark(),("progress",0))
            self.assertEqual(self.snap()["renewals"],2)
            self.assertEqual(self.snap()["deadline"],t+5*DAY)

    def test_pause_cannot_revive_expired_task(self):
        one = self.click("start")
        self.click("off")
        with mock.patch.object(time,"time",return_value=one["started"]+DAY+1):
            self.assertEqual(self.snap()["status"],"expired")
            with self.assertRaises(state.PanelError):
                self.click("on")
            self.assertEqual(self.mark(),("expired",2))
            self.assertEqual(self.snap()["renewals"],0)

    def test_budget_preferences_are_per_project_and_versioned(self):
        self.assertFalse(state.directory(self.root).exists())
        opts = self.click("remember",rev=0,profile="economy")["defaults"]
        with self.assertRaises(state.PanelError):
            self.click("remember",rev=0,profile="persistent")
        s = self.click("start",**opts)
        self.assertEqual((s["limit"],s["minutes"]),(2,5))
        with mock.patch.object(time,"time",return_value=s["started"]+300):
            self.assertEqual(self.snap()["status"],"expired")
            self.assertEqual(self.mark(),("expired",2))
        other = self.root/"another"
        other.mkdir()
        self.assertEqual(panel.WorkspacePanel(other).snapshot()["defaults"]["profile"],"persistent")

    def test_hard_budget_can_only_change_explicitly(self):
        one = self.click("start",profile="custom",attempts=1,minutes=20)
        self.assertEqual(self.verify(),("failed",1))
        self.assertEqual(self.snap()["status"],"budget_reached")
        s = self.click("set",profile="persistent")
        self.assertEqual((s["mode"],s["remaining"],s["attempts"]),("off",None,1))
        s = self.click("on")
        self.assertEqual(s["started"],one["started"])
        self.assertEqual(self.verify(),("unchanged_failure",2))

    def test_stage_success_does_not_finish_and_stale_stage_must_be_rechecked(self):
        self.click("start")
        self.out.write_text("ok")
        self.assertEqual(self.verify("--stage","import"),("stage_passed",0))
        self.assertEqual(self.snap()["mode"],"on")
        self.assertEqual(self.verify("--stage","import"),("stage_passed",0))
        self.assertEqual(self.snap()["attempts"],1)
        self.out.write_text("broken")
        self.assertEqual(self.verify(),("recheck_stage",2))
        self.assertEqual(self.verify("--stage","import"),("failed",1))
        self.assertEqual(self.verify(),("recheck_stage",2))
        self.out.write_text("ok")
        self.assertEqual(self.verify("--stage","import"),("stage_passed",0))
        self.assertEqual(self.cli("finish","--track","sample.txt"),("final_check_required",2))
        self.assertEqual(self.verify(),("passed",0))

    def test_unverified_delivery_is_never_promoted_to_pass(self):
        self.click("start")
        self.assertEqual(self.mark(),("progress",0))
        self.assertEqual(self.cli("finish","--track","sample.txt"),("reported",0))
        self.assertEqual(self.cli("status"),("reported",2))
        self.assertEqual(self.snap()["mode"],"off")

    def test_failed_check_cannot_be_overridden_by_a_progress_note(self):
        self.click("start")
        self.verify()
        self.assertEqual(self.mark(),("failed",2))
        self.assertEqual(self.cli("finish","--track","sample.txt"),("failed",2))
        self.assertEqual(self.cli("hold"),("off",0))
        self.assertEqual(self.snap()["hold"],"needs_input")

    def test_old_records_are_finite_and_keep_consumed_budget(self):
        s = self.click("start",attempts=4,minutes=10)
        with state.open_task(self.root,s["uid"]) as db:
            rec = check.last(db)
            for key in ("anchor","profile","renewals"):
                rec.pop(key)
            rec.update(version=3,used=2)
            check.save(db,rec)
        s = self.snap()
        self.assertEqual((s["profile"],s["remaining"]),("custom",2))
        self.click("off")
        self.assertEqual(self.click("on")["remaining"],2)


class Waits(Workspace):
    def test_wait_bounds_match_single_sleep(self):
        self.click("start")
        for seconds in ("0","-1","nan","inf","0.00099","43201"):
            self.assertEqual(self.cli("wait","--seconds",seconds,"--detach")[1],2)
            self.assertEqual(self.snap()["phase"],"ready")
        self.assertEqual(self.cli("wait","--seconds","43200","--detach"),("resting",0))
        self.assertEqual(self.cli("wait","--seconds","1","--detach"),("already_waiting",2))
        self.assertEqual(self.verify(),("resting",2))

    def test_timer_recovery_after_multiple_windows(self):
        start = self.click("start")["started"]
        self.cli("wait","--seconds","30","--detach")
        with mock.patch.object(time,"time",return_value=start+3*DAY):
            self.assertEqual(self.snap()["phase"],"resting")
            self.assertEqual(self.snap()["renewals"],0)
            self.assertEqual(self.cli("wait"),("awakened",0))
            self.assertEqual(self.snap()["wake_reason"],"timer")
            self.assertEqual(self.snap()["renewals"],1)
            self.assertEqual(self.snap()["deadline"],start+4*DAY)

    def test_wrong_duplicate_late_and_paused_wakes(self):
        self.click("start")
        self.cli("wait","--seconds","60","--detach")
        t = self.snap()["ticket"]
        self.assertEqual(self.cli("wake","--ticket","nope")[1],2)
        self.click("off")
        self.assertEqual(self.cli("wake","--ticket",t),("off",2))
        self.click("on")
        self.assertEqual(self.cli("wake","--ticket",t),("awakened",0))
        self.assertEqual(self.cli("wake","--ticket",t),("unmatched_event",2))
        self.cli("wait","--seconds","30","--detach")
        self.assertNotEqual(self.snap()["ticket"],t)
        self.assertEqual(self.cli("wake","--ticket",t),("unmatched_event",2))
        self.click("cancel")
        self.assertEqual(self.cli("wake","--ticket",t),("cancelled",2))

    def test_real_waiter_releases_lock_and_exits_on_cancel_or_wake(self):
        self.click("start")
        for enabled in (True,False):
            with subprocess.Popen([sys.executable,"-I","-B"]+self.command("wait","--seconds","30"),
                                  stdout=subprocess.PIPE,stderr=subprocess.PIPE) as proc:
                try:
                    end = time.monotonic()+7
                    while self.snap()["phase"]!="resting" and time.monotonic()<end:
                        time.sleep(.03)
                    ticket = self.snap()["ticket"]
                    self.assertTrue(ticket)
                    if enabled:
                        self.click("wake",ticket=ticket)
                    else:
                        self.click("cancel")
                    body,err = proc.communicate(timeout=5)
                    self.assertEqual(proc.returncode,0 if enabled else 2,err)
                    self.assertEqual(json.loads(body)["status"],"awakened" if enabled else "cancelled")
                finally:
                    if proc.poll() is None:
                        proc.kill()

    def test_selected_input_interrupts_rest_without_an_inference_request(self):
        self.bind()
        self.event()
        self.cli("wait","--seconds","60","--detach")
        self.event(session_id="someone-else")
        self.assertEqual(self.snap()["phase"],"resting")
        self.event(prompt="clarification",turn_id="turn2")
        self.assertEqual((self.snap()["phase"],self.snap()["wake_reason"]),("ready","input"))

    def test_new_input_and_wait_do_not_extend_economy(self):
        self.click("start",profile="economy")
        original = self.snap()
        with mock.patch.object(time,"time",return_value=original["started"]+298):
            self.cli("wait","--seconds","60","--detach")
            self.assertEqual(self.snap()["wake_at"],original["deadline"])
        with mock.patch.object(time,"time",return_value=original["started"]+301):
            self.assertEqual(self.cli("wait"),("expired",2))
            self.assertEqual(self.snap()["renewals"],0)


class Events(Workspace):
    def test_only_fresh_evidence_once_per_associated_turn(self):
        self.bind()
        self.event()
        self.assertEqual(self.event(kind="Stop"),{})
        self.verify()
        for bad in ({"turn_id":"other"},{"session_id":"other"},{"stop_hook_active":True},
                    {"agent_id":"child"},{"stop_hook_active":None}):
            self.assertEqual(self.event(kind="Stop",**bad),{})
        self.assertEqual(self.event(kind="Stop")["decision"],"block")
        self.assertEqual(self.event(kind="Stop"),{})
        self.out.write_text("next")
        self.verify()
        self.assertEqual(self.event(kind="Stop",stop_hook_active=True)["decision"],"block")
        self.assertEqual(self.event(kind="Stop",stop_hook_active=True),{})

    def test_interruption_overrides_pending_failure(self):
        self.bind()
        self.event()
        self.verify()
        self.event(kind="Interrupt",turn_id="other")
        self.assertEqual(self.snap()["mode"],"on")
        self.event(kind="Interrupt")
        self.assertEqual(self.snap()["mode"],"off")
        self.assertEqual(self.event(kind="Stop"),{})
        self.assertEqual(self.snap()["attempts"],1)

    def test_later_question_and_user_stop(self):
        self.bind("claude")
        self.event("claude")
        self.mark()
        self.event("claude",prompt="What did you try?")
        self.assertEqual(self.event("claude","Stop"),{})
        self.out.write_text("next")
        self.mark()
        self.assertEqual(self.event("claude","Stop",background_tasks=["other"]),{})
        self.assertEqual(self.event("claude","Stop")["decision"],"block")
        self.event("claude",prompt="关闭持续模式")
        self.assertEqual(self.snap()["mode"],"off")
        self.assertEqual(self.event("claude","Stop"),{})

    def test_antigravity_refuses_error_and_user_cancel(self):
        self.bind("antigravity")
        self.event("antigravity","PreInvocation")
        self.mark()
        for bad in (dict(error="bad"),dict(terminationReason="MAX_TOKEN_BUDGET_EXCEEDED"),
                    dict(fullyIdle=False),dict(rootConversationId="not-me")):
            self.assertEqual(self.event("antigravity","Stop",**bad),{})
        self.assertEqual(self.event("antigravity","Stop")["decision"],"continue")
        self.event("antigravity","Stop",terminationReason="USER_CANCELED")
        self.assertEqual(self.snap()["mode"],"off")

    def test_exhaustion_and_hold_are_respected(self):
        self.bind()
        self.event()
        self.click("set",profile="custom",attempts=1,minutes=10)
        self.event()
        self.verify()
        self.assertEqual(self.event(kind="Stop"),{})
        self.assertEqual(self.snap()["status"],"budget_reached")

    def test_manual_handoff_contains_paths_but_no_prompts(self):
        self.click("start")
        body = self.click("handoff")["text"]
        self.assertIn("wait --seconds",body)
        self.assertIn(str(state.identity(self.root)),body)
        self.assertIn('"attempts_left": null',body)
        self.click("off")
        with self.assertRaises(state.PanelError):
            self.click("handoff")


if __name__=="__main__":
    unittest.main()
