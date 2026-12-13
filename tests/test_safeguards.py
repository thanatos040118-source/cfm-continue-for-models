"""Failure brakes, path identity and recovery after a host kills a check."""
import os
import subprocess
import sys
import time

from tests.test_native import Workspace, state, check, prompt, panel


class Brakes(Workspace):
    def test_distinct_failures_pause_without_erasing_budget(self):
        self.click("start")
        for i in range(6):
            self.out.write_text(str(i))
            self.assertEqual(self.verify(),("failed",1))
        s = self.snap()
        self.assertEqual((s["mode"],s["hold"],s["attempts"]),("off","repeated_failure",6))
        self.out.write_text("ok")
        self.assertEqual(self.verify(),("off",2))
        self.assertEqual(self.click("on")["attempts"],6)
        self.assertEqual(self.verify(),("passed",0))

    def test_unverified_receipt_loop_pauses_before_a_fourth_follow_up(self):
        self.bind()
        self.event()
        for i in range(4):
            self.assertEqual(self.cli("progress","--receipt","note-"+str(i)),("progress",0))
            response=self.event(kind="Stop",stop_hook_active=bool(i))
            self.assertEqual(response.get("decision"),"block" if i<3 else None)
        self.assertEqual(self.snap()["mode"],"off")
        self.assertEqual(self.snap()["hold"],"unverified")
        self.assertEqual(self.snap()["attempts"],0)
        self.click("on")
        self.event()
        self.assertEqual(self.cli("progress","--receipt","note-4"),("progress",0))
        self.assertEqual(self.event(kind="Stop")["decision"],"block")

    def test_verified_milestone_resets_failure_and_nudge_streaks(self):
        self.bind()
        self.event()
        for n in range(2):
            stage="step"+str(n)
            for i in range(3):
                self.out.write_text(str(n*5+i))
                self.assertEqual(self.verify("--stage",stage),("failed",1))
                self.assertEqual(self.event(kind="Stop")["decision"],"block")
            self.out.write_text("ok")
            self.assertEqual(self.verify("--stage",stage),("stage_passed",0))
            self.assertEqual(self.event(kind="Stop")["decision"],"block")
        self.assertEqual(self.verify(),("passed",0))
        self.assertEqual(self.snap()["attempts"],9)


class Contract(Workspace):
    def setUp(self):
        super().setUp()
        self.other=self.root/"other.txt"
        self.other.write_text("bad")
        self.test.write_text("from pathlib import Path\nraise SystemExit(Path('other.txt').read_text()!='ok')\n")
        self.click("start")

    def test_adding_an_actual_repair_file_without_changing_the_guard(self):
        self.assertEqual(self.verify(),("failed",1))
        self.other.write_text("ok")
        self.assertEqual(self.verify(),("unchanged_failure",2))
        self.assertEqual(self.verify("--track","other.txt"),("passed",0))
        self.out.write_text("changed")
        self.assertEqual(self.cli("status"),("stale",2))

    def test_existing_tracks_cannot_be_dropped_after_expansion(self):
        self.assertEqual(self.verify(),("failed",1))
        self.assertEqual(self.verify("--track","other.txt"),("failed",1))
        self.assertEqual(self.verify(),("contract_changed",2))
        self.assertEqual(self.snap()["attempts"],2)

    def test_expansion_never_allows_replacing_guards_or_commands(self):
        self.assertEqual(self.verify(),("failed",1))
        self.assertEqual(self.cli("check","--track","other.txt","--track","sample.txt",
                                  "--guard","test.py","--",sys.executable,"-V"),("contract_changed",2))
        self.test.write_text("raise SystemExit(0)")
        self.assertEqual(self.verify("--track","other.txt"),("contract_changed",2))
        self.assertEqual(self.snap()["attempts"],1)

    def test_stage_repair_can_expand_and_retains_added_files(self):
        self.assertEqual(self.verify("--stage","unit"),("failed",1))
        self.other.write_text("ok")
        self.assertEqual(self.verify("--stage","unit","--track","other.txt"),("stage_passed",0))
        self.other.write_text("changed")
        self.assertEqual(self.verify(),("recheck_stage",2))


class Diagnostics(Workspace):
    def test_dead_checker_cannot_be_restarted_automatically(self):
        s = self.click("start")
        # A completed harmless subprocess supplies a known, no longer live PID.
        with subprocess.Popen([sys.executable,"-I","-B","-c","pass"]) as proc:
            self.assertEqual(proc.wait(timeout=10),0)
            pid = proc.pid
        with state.open_task(self.root,s["uid"]) as db:
            record = check.last(db)
            record.update(used=1,status="running",worker_pid=pid,check_started=time.time())
            check.save(db,record)
        self.assertIs(self.snap()["worker_alive"],False)
        self.assertEqual(self.verify(),("running",2))
        self.assertEqual(self.snap()["attempts"],1)
        self.click("off")
        self.click("recover",confirmedStopped=True)
        self.assertEqual(self.snap()["mode"],"off")

    def test_case_alias_or_distinct_workspaces_on_actual_volume(self):
        child=self.root/"MixedCase"
        child.mkdir()
        other=self.root/"mixedcase"
        if not other.exists():
            other.mkdir()
        alias = os.path.samefile(child,other)
        controller=panel.WorkspacePanel(child)
        first=controller.snapshot()
        controller.handle(dict(action="start",key=first["key"],uid="",seq=0))
        task=controller.snapshot()
        with state.open_task(child,task["uid"]) as db:
            saved=check.last(db)
            self.assertEqual(check.goal_matches(saved,task["uid"],other),alias)
        self.assertEqual(prompt.fingerprint(child)==prompt.fingerprint(other),alias)
        self.assertNotEqual(prompt.fingerprint(child),prompt.fingerprint(self.root))
        if alias:
            self.assertEqual(panel.WorkspacePanel(other).snapshot()["uid"],task["uid"])
            prompt.configure(child,"codex",True)
            self.assertEqual(prompt.connection(other,"codex"),"configured")
        else:
            self.assertEqual(panel.WorkspacePanel(other).snapshot()["uid"],"")

    def test_same_letters_do_not_merge_two_distinct_files(self):
        from unittest.mock import patch
        child=self.root/"CaseOnly"
        child.mkdir()
        with patch.object(check.os.path,"samefile",return_value=False):
            self.assertNotEqual(check.path_key(child),check.path_key(self.root/"caseonly"))
            self.assertNotEqual(prompt.fingerprint(child),prompt.fingerprint(self.root/"caseonly"))

    def test_old_literal_path_goal_is_readable(self):
        s=self.click("start")
        with state.open_task(self.root,s["uid"]) as db:
            previous=check.last(db)
            previous["goal"]=check.sha(check.pack([str(self.root),s["uid"]]).encode())
            self.assertTrue(check.goal_matches(previous,s["uid"],self.root))
            self.assertFalse(check.goal_matches(previous,"another",self.root))

    def test_archived_hooks_are_kept_in_the_private_directory(self):
        self.click("connect",host="codex",confirmed=True)
        path = prompt.location(self.root,"codex")
        before=path.read_bytes()
        self.click("disconnect",host="codex",confirmed=True)
        self.assertFalse(path.exists())
        self.assertFalse(list(path.parent.glob("*.vac-off-*")))
        archived=list((state.directory(self.root)/"archive").glob("codex-*.vac-off-*"))
        self.assertEqual(len(archived),1)
        self.assertEqual(archived[0].read_bytes(),before)
