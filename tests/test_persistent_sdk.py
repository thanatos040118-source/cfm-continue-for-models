"""Synthetic receipts and a fake Unix clock. No network, accounts or real waits."""
import json
from unittest.mock import patch

from tests.test_engine import Clock, Jobs, evidence
from tests.test_protocols import Sandbox, envelope
from verify_continue import PROFILES, Profile, Task, agent, run_persistent
from verify_continue.engine import encode
from verify_continue.vac_policy import MAX_SLEEP, REFRESH, WINDOW


def propose(ctx):
    return {"candidate": {"revision": ctx["revision"], "number": ctx["proposal"]}}


class Pending(Jobs):
    def __init__(self, delay=10):
        super().__init__()
        self.delay = delay

    def submit(self, key, candidate, checks, deadline):
        super().submit(key, candidate, checks, deadline)
        return {"key": key, "status": "pending", "after": self.delay}


class Persistent(Sandbox):
    def setUp(self):
        super().setUp()
        self.clock = Clock()
        self.jobs = Pending()

    def opened(self, name="persistent"):
        return Task(self.folder / name, self.clock)

    def task(self, name="persistent", **limits):
        task = self.opened(name)
        task.create_persistent("import records", ["new"], **limits)
        return task

    def timeout(self, operation, seconds):
        self.clock.now += seconds

    def test_explicit_opt_in_and_legacy_defaults(self):
        t = self.opened()
        old = t.create("finite", ["ok"])
        self.assertEqual((old["deadline"], old["remaining"]), (280, 4))
        with self.assertRaises(ValueError):
            run_persistent(t, None, None)
        self.assertEqual(t.read(), old)
        for bad in ({"calls": 0}, {"calls": True}, {"seconds": float("nan")},
                    {"seconds": True}, {"seconds": 0}, {"stall_limit": 1}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.task("invalid", **bad)
        self.assertFalse(self.opened("invalid").path.exists())

    def test_rolling_boundary_and_offline_catch_up_once(self):
        self.assertEqual((WINDOW, REFRESH, MAX_SLEEP), (86400, 43200, 43200))
        task = self.task()
        initial = task.read()
        self.assertEqual((initial["deadline"], initial["remaining"]), (86500, None))
        self.clock.now += REFRESH - 1
        self.assertEqual(task.step(propose, None)["anchor"], 100)
        self.clock.now += 1
        before = task.read()
        self.assertEqual(task.status()["deadline"], 86500)
        self.assertEqual(task.read(), before)
        waiting = task.step(None, self.jobs)
        self.assertEqual(waiting["anchor"], self.clock.now)
        self.assertEqual(waiting["deadline"], self.clock.now + WINDOW)
        self.clock.now += 9 * WINDOW
        other = self.opened()
        self.assertEqual(other.status()["seconds_left"], 0)
        self.assertEqual(other.read(), waiting)
        self.assertEqual(other.wake("wrong", self.jobs), waiting)
        final = other.run(None, self.jobs)
        self.assertEqual((final["seq"], final["status"]), (waiting["seq"]+2, "passed"))
        self.assertEqual(final["deadline"], self.clock.now+WINDOW)
        self.assertEqual(self.jobs.queries, self.jobs.sent)
        self.clock.now += 4 * WINDOW
        self.assertEqual(other.step(None, None), final)
        self.assertEqual(other.wake(final["operation"], None), final)

    def test_no_renewal_on_poll_controls_or_pause(self):
        t = self.task()
        self.clock.now += REFRESH
        self.assertEqual(t.set_limits(calls=6)["anchor"], 100)
        self.assertEqual(t.amend("support old", ["old"])["anchor"], 100)
        self.assertEqual(t.pause()["anchor"], 100)
        self.assertEqual(t.step(None, None)["status"], "paused")
        self.assertEqual(t.resume()["anchor"], 100)
        first = t.step(propose, None)
        self.assertEqual(first["deadline"], self.clock.now + WINDOW)
        t.pause()
        change = t.amend("also mixed", ["mixed"])
        self.assertEqual((change["status"], change["resume_status"]), ("paused", "ready"))
        self.clock.now += WINDOW
        self.assertEqual(t.status()["status"], "expired")
        self.assertEqual(t.read(), change)
        expired = t.resume()
        self.assertEqual((expired["status"], expired["reason"]), ("expired", "window_elapsed"))
        self.assertEqual(t.run(None, None), expired)

    def test_active_reopen_respects_user_time_and_call_caps(self):
        t = self.task(seconds=2*WINDOW, calls=1)
        self.clock.now += WINDOW+1
        first = t.step(propose, None)
        self.assertEqual((first["anchor"], first["deadline"]), (self.clock.now, 100+2*WINDOW))
        self.assertEqual(first["remaining"], 0)
        wait = t.run(None, self.jobs)
        self.assertEqual(wait["status"], "waiting")
        self.jobs.last = evidence(wait["operation"], ["new"], False)
        end = t.wake(wait["operation"], self.jobs)
        self.assertEqual((end["status"], end["calls"]), ("exhausted", 1))
        self.clock.now += WINDOW
        self.assertEqual(t.run(None, None), end)
        capped = self.task("time", seconds=WINDOW)
        original = capped.read()
        self.clock.now += WINDOW
        stop = capped.step(None, None)
        self.assertEqual((stop["status"], stop["calls"], stop["anchor"]),
                         ("expired", 0, original["anchor"]))

    def test_user_total_from_original_start_and_wait_cutoff(self):
        task = self.task()
        self.clock.now += REFRESH
        task.run(propose, self.jobs)
        tuned = task.set_limits(seconds=REFRESH+5, calls=1)
        self.assertEqual(tuned["hard_deadline"], self.clock.now+5)
        self.assertEqual(tuned["wake"], self.clock.now+5)
        self.assertEqual(task.set_limits(seconds=REFRESH+50)["wake"], self.clock.now+10)
        task.set_limits(seconds=REFRESH+5)
        final = run_persistent(task, None, self.jobs, wait=self.timeout)
        self.assertEqual((final["status"], final["calls"]), ("expired", 1))
        self.assertFalse(self.jobs.queries)

    def test_distinct_failure_evidence_can_go_beyond_four_calls(self):
        t = self.task()
        seen = []

        def submit(key, value, checks, deadline):
            n = value["number"]
            seen.append(n)
            record = evidence(key, checks, n == 7)
            record["checks"]["new"]["detail"] = "stage {}".format(n)
            return record

        self.jobs.submit = submit
        final = run_persistent(t, propose, self.jobs)
        self.assertEqual((final["status"], final["remaining"]), ("passed", None))
        self.assertEqual(seen, list(range(1, 8)))

    def test_duplicate_candidate_and_repeated_evidence_stop(self):
        self.jobs.submit = lambda key, value, checks, deadline: evidence(key, checks, False)
        duplicate = self.task().run(lambda ctx: {"candidate": {}}, self.jobs)
        self.assertEqual((duplicate["calls"], duplicate["reason"]), (2, "repeated_candidate"))
        t = self.task("stall")
        final = run_persistent(t, propose, self.jobs)
        self.assertEqual((final["status"], final["reason"], final["calls"]),
                         ("blocked", "repeated_failure", 3))
        self.clock.now += WINDOW
        self.assertEqual(t.run(None, None), final)

    def test_not_due_or_stale_notifications_do_nothing(self):
        t = self.task()
        self.clock.now += REFRESH - 5
        pending = t.run(propose, self.jobs)
        self.clock.now += 5
        self.assertEqual(t.step(None, self.jobs), pending)
        self.assertEqual(t.wake("stale", self.jobs), pending)
        self.assertEqual(t.wake(pending["operation"], self.jobs, seq=pending["seq"]-1), pending)
        self.assertEqual(self.jobs.queries, [])
        result = t.wake(pending["operation"], self.jobs, seq=pending["seq"])
        self.assertEqual((result["status"], result["anchor"]), ("passed", self.clock.now))
        self.assertEqual(t.wake(pending["operation"], self.jobs), result)
        self.assertEqual(self.jobs.sent, self.jobs.queries)

    def test_runner_timeout_and_repeated_pending_jobs(self):
        t = self.task()
        jobs = Pending(9*WINDOW)
        waits = []
        count = [0]

        def lookup(key, deadline):
            jobs.queries.append(key)
            count[0] += 1
            if count[0] == 1:
                return {"key": key, "status": "pending", "after": 99999}
            return jobs.last

        def timeout(operation, seconds):
            waits.append((operation, seconds))
            self.clock.now += seconds

        jobs.lookup = lookup
        final = run_persistent(t, propose, jobs, wait=timeout)
        self.assertEqual((final["status"], final["calls"]), ("passed", 1))
        self.assertEqual(waits, [(final["operation"], 43200)]*2)
        self.assertEqual(jobs.queries, jobs.sent*2)
        self.assertEqual(final["anchor"], self.clock.now)

    def test_runner_early_event_and_spurious_wakeup(self):
        t = self.task()
        pending = t.run(propose, self.jobs)
        for signal in (None, "unrelated"):
            same = run_persistent(t, None, self.jobs, wait=lambda key, seconds: signal)
            self.assertEqual(same, pending)
        self.assertFalse(self.jobs.queries)
        self.jobs.last = {"key": pending["operation"], "status": "pending", "after": 30}
        once = run_persistent(t, None, self.jobs, wait=lambda key, seconds: key)
        self.assertEqual((once["status"], once["wake"]), ("waiting", 130))
        self.assertEqual(self.jobs.queries, self.jobs.sent)
        self.jobs.last = evidence(pending["operation"], ["new"])
        done = run_persistent(t, None, self.jobs, wait=lambda key, seconds: key)
        self.assertEqual((done["status"], self.clock.now), ("passed", 100))
        self.assertEqual(self.jobs.queries, self.jobs.sent*2)

    def test_default_sleeper_uses_clock_and_honors_pause(self):
        task = self.task()
        with patch("verify_continue.runner.time.sleep", side_effect=lambda delay: task.pause()):
            state = run_persistent(task, propose, self.jobs)
        self.assertEqual(state["status"], "paused")
        self.assertEqual(task.wake(state["operation"], self.jobs), state)
        self.assertFalse(self.jobs.queries)
        task.resume()
        with patch("verify_continue.runner.time.sleep",
                   side_effect=lambda delay: self.timeout(None, delay)):
            self.assertEqual(run_persistent(task, None, self.jobs)["status"], "passed")

    def test_cancel_during_wait_and_pause_during_lookup(self):
        for action in ("cancel", "pause"):
            with self.subTest(action=action):
                task = self.task(action)

                def control(key, delay):
                    getattr(self.opened(action), action)()
                    return key

                state = run_persistent(task, propose, self.jobs, wait=control)
                self.assertEqual(state["status"], "cancelled" if action == "cancel" else "paused")
                self.assertEqual(task.wake(state["operation"], self.jobs), state)
        self.assertFalse(self.jobs.queries)
        task.resume()
        original = self.jobs.lookup

        def interrupted(*args):
            task.pause()
            return original(*args)

        self.jobs.lookup = interrupted
        self.assertEqual(task.wake(state["operation"], self.jobs)["status"], "paused")
        self.assertEqual(task.resume()["status"], "checking")
        self.jobs.lookup = original
        self.assertEqual(task.run(None, self.jobs)["status"], "checking")
        self.assertEqual(task.step(None, self.jobs, reconcile=True)["status"], "passed")
        self.assertEqual(len(self.jobs.sent), 2)
        self.assertEqual(self.jobs.queries, [state["operation"]]*2)

    def test_amendments_during_wait_keep_old_operation_and_require_new_checks(self):
        task = self.task()
        pending = task.run(propose, self.jobs)
        changed = task.amend("support old", ["old"])
        self.assertEqual(changed["operation"], pending["operation"])
        task.pause()
        self.assertEqual(task.amend("also mixed", ["mixed"])["status"], "paused")
        task.resume()
        self.assertTrue(task.status()["amendment_pending"])
        revised = task.wake(pending["operation"], self.jobs)
        self.assertEqual((revised["status"], revised["revision"], revised["calls"]), ("ready", 3, 1))
        self.assertEqual(revised["checks"], ["new", "old", "mixed"])
        self.assertIn("support old\nalso mixed", revised["goal"])
        self.assertFalse(task.status()["amendment_pending"])
        self.assertEqual(task.wake(pending["operation"], None), revised)
        final = run_persistent(task, propose, self.jobs, wait=self.timeout)
        self.assertEqual((final["status"], final["calls"]), ("passed", 2))
        self.assertEqual(self.jobs.sent, self.jobs.queries)
        self.assertEqual(len(set(self.jobs.sent)), 2)

    def test_amendment_cannot_refund_last_proposal(self):
        task = self.task(calls=1)
        pending = task.run(propose, self.jobs)
        task.amend("include old", ["old"])
        out = task.wake(pending["operation"], self.jobs)
        self.assertEqual((out["status"], out["remaining"], out["calls"]), ("exhausted", 0, 1))

    def test_abandoned_proposal_requires_explicit_confirmation(self):
        def crash(ctx):
            raise SystemExit(9)

        task = self.task()
        with self.assertRaises(SystemExit):
            task.run(crash, self.jobs)
        reserved = task.read()
        self.clock.now += 3*WINDOW
        self.assertEqual(run_persistent(task, None, None), reserved)
        with self.assertRaises(ValueError):
            task.recover_generation(reserved["seq"], confirmed_stopped=False)
        ready = task.recover_generation(reserved["seq"], confirmed_stopped=True)
        self.assertEqual((ready["status"], ready["anchor"]), ("ready", 100))
        final = run_persistent(task, propose, self.jobs, wait=self.timeout)
        self.assertEqual((final["status"], final["calls"]), ("passed", 2))

    def test_unknown_submit_is_never_replayed(self):
        task = self.task()
        submit = self.jobs.submit

        def lose_receipt(*args):
            submit(*args)
            raise TimeoutError

        self.jobs.submit = lose_receipt
        held = task.run(propose, self.jobs)
        self.assertEqual(held["status"], "reconcile")
        self.clock.now += 4*WINDOW
        self.assertEqual(task.wake(held["operation"], self.jobs), held)
        self.assertEqual(run_persistent(self.opened(), None, self.jobs), held)
        final = task.step(None, self.jobs, reconcile=True)
        self.assertEqual(final["status"], "passed")
        self.assertEqual(self.jobs.sent, self.jobs.queries)
        self.assertEqual(len(self.jobs.sent), 1)

    def test_late_proposal_and_invalid_wait_are_not_retried(self):
        def late(ctx):
            self.clock.now = ctx["deadline"]
            return propose(ctx)

        late_result = self.task().run(late, self.jobs)
        self.assertEqual(late_result["reason"], "window_elapsed")
        self.assertFalse(self.jobs.sent)
        for i, delay in enumerate((False, -1, 0, 1e-30, "2")):
            with self.subTest(delay=delay):
                invalid = self.task(str(i)).run(propose, Pending(delay))
                self.assertEqual((invalid["status"], invalid["reason"]), ("reconcile", "invalid_wait"))

    def test_all_profiles_share_the_same_evidence_contract(self):
        profiles = list(PROFILES.values()) + [Profile("chat-completions", "local")]
        for index, profile in enumerate(profiles):
            with self.subTest(profile=profile):
                task = self.task(str(index))
                contexts = []

                def send(route, body, deadline):
                    if route.protocol == "codex":
                        text = body["turn/start"]["input"][0]["text"]
                    elif route.protocol == "gemini":
                        text = body["contents"][0]["parts"][0]["text"]
                    else:
                        text = body["messages"][0]["content"]
                    contexts.append(json.loads(text.split("\n", 1)[1]))
                    codec = "deepseek" if route.protocol == "chat-completions" else route.protocol
                    return envelope(codec, encode(propose(contexts[-1])))

                self.jobs.submit = lambda key, value, checks, limit: evidence(
                    key, checks, value["number"] == 2)
                result = task.run(agent(profile, send, clock=self.clock), self.jobs)
                self.assertEqual(result["status"], "passed")
                self.assertEqual([ctx["proposal"] for ctx in contexts], [1, 2])
                self.assertTrue(contexts[0]["persistent"])
                self.assertIsNone(contexts[0]["remaining"])
                self.assertEqual(contexts[1]["feedback"], {"new": "test result"})

    def test_repeated_recovery_requests_cannot_submit_or_generate(self):
        task = self.task()
        before = task.read()
        self.assertEqual(task.step(propose, self.jobs, reconcile=True), before)
        proposal = task.step(propose, self.jobs)
        self.assertEqual(task.step(propose, self.jobs, reconcile=True), proposal)
        self.assertFalse(self.jobs.sent)

    def test_goal_clarification_keeps_prior_failure_evidence(self):
        task = self.task()
        state = task.run(propose, self.jobs)
        task.amend("keep the existing labels", [])
        self.jobs.last = evidence(state["operation"], ["new"], False)
        updated = task.wake(state["operation"], self.jobs)
        self.assertEqual(updated["status"], "ready")
        self.assertEqual(updated["feedback"], {"new": "test result"})
        self.assertEqual(updated["checks"], ["new"])
        self.assertEqual(updated["revision"], 2)
        self.assertIn("keep the existing labels", updated["goal"])
