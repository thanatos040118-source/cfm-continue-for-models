"""Regression cases for long runs, explicit stops and text-only deliverables."""
import contextlib
import io
import threading
from concurrent.futures import ThreadPoolExecutor
import time
import unittest
from unittest import mock

from tests.test_native import Workspace, state, vac_runtime, check
from tests.test_protocols import Sandbox
from verify_continue import Task, Profile, agent, final_output


class Local(Workspace):
    def test_manual_receipt_is_not_a_pass_or_plaintext(self):
        s = self.click("start")
        token = "job-374-boundary:4"
        self.assertEqual(self.cli("progress","--receipt",token),("progress",0))
        self.assertEqual(self.cli("progress","--receipt",token),("no_progress",2))
        self.assertEqual(self.cli("finish","--receipt",token),("reported",0))
        self.assertEqual(self.cli("status"),("reported",2))
        path = state.db_path(self.root,s["uid"])
        self.assertNotIn(token.encode(),path.read_bytes())

    def test_reject_unsafe_manual_evidence(self):
        self.click("start")
        for bad in ("","a"*129," path ","../report","https://example.com","abc\n"):
            self.assertEqual(self.cli("progress","--receipt",bad)[1],2)
        self.assertEqual(self.snap()["progress"],0)

    def test_manual_note_cannot_cancel_test_failure(self):
        self.click("start")
        self.assertEqual(self.verify(),("failed",1))
        self.assertEqual(self.cli("finish","--receipt","x"),("failed",2))
        self.assertEqual(self.cli("progress","--receipt","x"),("failed",2))

    def test_progress_history_survives_reopen_without_snapshot_growth(self):
        s = self.click("start")
        for i in range(48):
            self.assertEqual(self.cli("progress","--receipt","evt-"+str(i)),("progress",0))
        with state.open_task(self.root,s["uid"]) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM proofs").fetchone()[0],48)
            smallest,largest=db.execute("SELECT min(length(body)),max(length(body)) FROM events").fetchone()
            self.assertLess(largest-smallest,180)
        self.assertEqual(self.cli("progress","--receipt","evt-0"),("no_progress",2))

    def test_failed_cycle_is_blocked_when_revisited(self):
        self.click("start")
        for body in ("bad-1","bad-2"):
            self.out.write_text(body)
            self.assertEqual(self.verify(),("failed",1))
        self.out.write_text("bad-1")
        self.assertEqual(self.verify(),("unchanged_failure",2))
        self.assertEqual(self.snap()["attempts"],2)

    def test_waiter_before_off_cannot_wake_after_fast_resume(self):
        s = self.click("start")
        self.cli("wait","--seconds","100","--detach")
        ticket = self.snap()["ticket"]
        self.click("off")
        self.click("on")
        with state.open_task(self.root,s["uid"]) as db, contextlib.redirect_stdout(io.StringIO()) as out:
            with mock.patch.object(time,"time",return_value=s["started"]+300):
                self.assertEqual(vac_runtime.listen(db,ticket,0),2)
                self.assertIn("wait_interrupted",out.getvalue())
                self.assertEqual(self.cli("wait"),("awakened",0))

    def test_interrupt_still_works_after_settings_change(self):
        self.bind()
        self.event()
        self.click("set",profile="custom",attempts=8,minutes=30)
        self.event(kind="Interrupt")
        self.assertEqual(self.snap()["mode"],"off")

    def test_literal_stop_wins_in_all_linked_hosts(self):
        for h in ("codex","claude","antigravity"):
            with self.subTest(host=h):
                self.bind(h)
                if h=="antigravity":
                    self.event(h,"PreInvocation",lastUserInput="Stop!")
                else:
                    self.event(h,prompt="停。")
                self.assertEqual(self.snap()["mode"],"off")
                self.click("cancel")


class EventOwnership(Workspace):
    def test_follow_up_from_a_different_loop_is_not_adopted(self):
        self.bind()
        self.event()
        self.mark()
        self.assertEqual(self.event(kind="Stop")["decision"],"block")
        self.event(turn_id="turn2")
        self.out.write_text("a different milestone")
        self.mark()
        self.assertEqual(self.event(kind="Stop",turn_id="turn2",stop_hook_active=True),{})
        self.assertEqual(self.event(kind="Stop",turn_id="turn2")["decision"],"block")

    def test_wake_result_is_consumed_by_one_listener(self):
        s = self.click("start")
        self.cli("wait","--seconds","30","--detach")
        ticket = self.snap()["ticket"]
        self.click("wake",ticket=ticket)
        results = []
        for _ in range(2):
            with state.open_task(self.root,s["uid"]) as db, contextlib.redirect_stdout(io.StringIO()):
                results.append(vac_runtime.listen(db,ticket,0))
        self.assertEqual(results,[0,2])

    def test_two_live_waiters_get_one_delivery(self):
        s = self.click("start")
        self.cli("wait","--seconds","60","--detach")
        ticket = self.snap()["ticket"]
        ready = threading.Barrier(3,timeout=8)
        def rejoin():
            with state.open_task(self.root,s["uid"]) as db:
                ready.wait()
                return vac_runtime.listen(db,ticket,0)
        with ThreadPoolExecutor(max_workers=2) as pool, contextlib.redirect_stdout(io.StringIO()):
            workers = [pool.submit(rejoin) for _ in range(2)]
            ready.wait()
            self.click("wake",ticket=ticket)
            self.assertEqual(sorted(f.result(timeout=5) for f in workers),[0,2])

    def test_timer_is_consumed_by_one_listener(self):
        s = self.click("start")
        self.cli("wait","--seconds","30","--detach")
        ticket = self.snap()["ticket"]
        results = []
        for _ in range(2):
            with state.open_task(self.root,s["uid"]) as db, contextlib.redirect_stdout(io.StringIO()):
                with mock.patch.object(time,"time",return_value=s["started"]+40):
                    results.append(vac_runtime.listen(db,ticket,0))
        self.assertEqual(results,[0,2])


class Restore(Workspace):
    def test_compact_and_resume_restore_only_delivered_binding(self):
        for h in ("codex","claude"):
            self.bind(h)
            self.assertEqual(self.event(h,"SessionStart",source="compact"),{})
            self.event(h,prompt="private text, not in the response")
            self.mark()
            s = self.snap()
            for source in ("startup","clear","fork"):
                self.assertEqual(self.event(h,"SessionStart",source=source),{})
            for source in ("compact","resume"):
                self.assertEqual(self.event(h,"SessionStart",source=source,session_id="different"),{})
                with mock.patch.object(time,"time",return_value=s["started"]+50000):
                    r = self.event(h,"SessionStart",source=source)["hookSpecificOutput"]
                    self.assertEqual(r["hookEventName"],"SessionStart")
                    self.assertIn(s["uid"],r["additionalContext"])
                    self.assertIn('"completed_milestones": 1',r["additionalContext"])
                    self.assertNotIn("private text",r["additionalContext"])
                    self.assertEqual(self.snap()["seq"],s["seq"])
            self.assertEqual(self.event(h,"Stop")["decision"],"block")
            self.click("off")
            r = self.event(h,"SessionStart",source="resume")["hookSpecificOutput"]["additionalContext"]
            self.assertNotIn(s["uid"],r)
            self.assertIn("is off",r)
            self.click("cancel")

    def test_compaction_does_not_wake_a_pending_job(self):
        self.bind()
        self.event()
        self.cli("wait","--seconds","60","--detach")
        before = self.snap()
        r = self.event(kind="SessionStart",source="compact")["hookSpecificOutput"]["additionalContext"]
        self.assertIn('"phase": "resting"',r)
        self.assertNotIn(before["ticket"],r)
        self.assertEqual(self.snap()["ticket"],before["ticket"])

    def test_antigravity_new_input_discards_earlier_follow_up(self):
        self.bind("antigravity")
        self.event("antigravity","PreInvocation",invocationNum=0)
        self.mark()
        self.event("antigravity","PreInvocation",invocationNum=0,lastUserInput="another task")
        self.assertEqual(self.event("antigravity","Stop"),{})

    def abandoned(self):
        first = self.click("start")
        with state.open_task(self.root,first["uid"]) as db:
            rec = check.last(db)
            rec.update(status="running",used=1)
            check.save(db,rec)

    def test_recovery_requires_disabled_exact_record_and_confirmation(self):
        self.abandoned()
        with self.assertRaises(state.PanelError):
            self.click("recover",confirmedStopped=True)
        off = self.click("off")
        with self.assertRaises(state.PanelError):
            self.click("recover",confirmedStopped=False)
        with self.assertRaises(state.PanelError):
            self.controller.handle(dict(action="recover",uid=off["uid"],key=off["key"],seq=off["seq"]-1,
                                        confirmedStopped=True))
        saved = self.click("recover",confirmedStopped=True)
        self.assertEqual((saved["phase"],saved["mode"],saved["attempts"]),("interrupted","off",1))
        self.assertEqual(self.click("on")["attempts"],1)
        self.out.write_text("ok")
        self.assertEqual(self.verify(),("passed",0))
        self.assertEqual(self.snap()["attempts"],2)

    def test_explicit_recovery_cli_does_not_run_any_test(self):
        self.abandoned()
        off = self.click("off")
        self.assertEqual(self.cli("recover","--seq",str(off["seq"]-1),"--confirmed-stopped"),("recovery_refused",2))
        self.assertEqual(self.cli("recover","--seq",str(off["seq"]),"--confirmed-stopped"),("off",0))
        self.assertEqual(self.snap()["attempts"],1)


class Provider(Sandbox):
    def event(self):
        return dict(status="completed", output=[dict(type="reasoning"),
            dict(type="message",role="assistant",status="completed",
                 content=[dict(type="output_text",text='{"candidate":{"title":"ok"}}')])])

    def test_responses_request_and_message(self):
        route = Profile("responses","example-model")
        def send(profile,body,deadline):
            self.assertEqual(profile,route)
            self.assertIs(body["store"],False)
            self.assertEqual(body["max_output_tokens"],1024)
            self.assertEqual(body["text"]["format"]["type"],"json_object")
            self.assertNotIn("tools",body)
            return self.event()
        self.assertEqual(agent(route,send,max_output=1024,clock=lambda:1)({"deadline":9}),
                         {"candidate":{"title":"ok"}})

    def test_ambiguous_incomplete_or_tool_outputs_fail(self):
        for update in ({"tool_calls":[{}]},{"status":"incomplete"},{"incomplete_details":{"reason":"limit"}},
                       {"end_turn":False},{"output":[]},{"output":[{"type":"function_call"}]},
                       {"output":self.event()["output"]*2}):
            with self.assertRaises(ValueError):
                final_output("responses",dict(self.event(),**update))
        for patch in ({"phase":"commentary"},{"status":"in_progress"},{"role":"user"},
                      {"content":[{"type":"refusal","text":"{}"}]}):
            event = self.event()
            event["output"][1].update(patch)
            with self.assertRaises(ValueError):
                final_output("responses",event)

    def test_reject_tool_and_final_codex_mix(self):
        with self.assertRaises(ValueError):
            final_output("codex",dict(status="completed",phase="final_answer",
                         tool_calls=[{}],text='{"candidate":{}}'))

    def test_checkpoint_index_catches_early_cursor_after_recent_buffer(self):
        t = Task(self.folder/"job.db")
        t.create_persistent("write",["ok"])
        for i in range(35):
            s = t.step(lambda ctx:{"continue_from":"x-"+str(i)},None)
            self.assertEqual(s["status"],"ready")
        self.assertEqual(len(s["continuation_keys"]),32)
        self.assertEqual(Task(t.path).step(lambda ctx:{"continue_from":"x-0"},None)["reason"],
                         "repeated_continuation")

    def test_long_runs_keep_earlier_candidates_bound_to_revision(self):
        class Verifier:
            def submit(self,op,value,checks,deadline):
                evidence = {"ok":{"pass":False,"detail":str(value["round"])}}
                return {"status":"checked","key":op,"checks":evidence}
        t = Task(self.folder/"job.db")
        t.create_persistent("write",["ok"])
        v = Verifier()
        for i in range(36):
            draft = lambda ctx:{"candidate":{"round":i}}
            self.assertEqual(t.step(draft,v)["status"],"proposed")
            self.assertEqual(t.step(draft,v)["status"],"ready")
        self.assertEqual(len(t.read()["tried"]),32)
        self.assertEqual(len(t.read()["failures"]),32)
        t.amend("a new constraint",[])
        self.assertEqual(t.step(lambda ctx:{"candidate":{"round":0}},v)["status"],"proposed")


if __name__=="__main__":
    unittest.main()
