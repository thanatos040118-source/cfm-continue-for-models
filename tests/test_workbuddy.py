"""Synthetic WorkBuddy messages, real project, generated command and checker. No client login."""
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import unittest
from unittest import mock

from tests.test_native import Workspace, panel, prompt, state
from tools.host_skill import build, FILES

HOST = "workbuddy"
GEN = "f5311d5535ea4b5189976b2046a3cd27"


class WorkBuddy(Workspace):
    def send(self, kind="UserPromptSubmit", **fields):
        event = dict(hook_event_name=kind, cwd=str(self.root), session_id="main",
                     permission_mode="default", generation_id=GEN)
        if kind == "UserPromptSubmit":
            event["prompt"] = "synthetic user input"
        if kind == "Stop":
            event["stop_hook_active"] = False
        event.update(fields)
        return prompt.hook(event, HOST, prompt.fingerprint(self.root))

    def read_switch(self, project=None, cwd=None):
        script = (project or self.root)/".codebuddy/skills/cfm/scripts/workbuddy.py"
        command = [sys.executable, "-I", "-B", "-X", "utf8", str(script)]
        proc = subprocess.run(command, cwd=cwd or self.root, capture_output=True, timeout=10)
        self.assertFalse(proc.stderr)
        result = json.loads(proc.stdout)
        self.assertEqual(proc.returncode, 0 if result["mode"] == "on" else 2)
        return result

    def test_explicit_project_skill_reads_only_an_enabled_local_task(self):
        build(HOST, self.root, apply=True)
        self.assertEqual(self.read_switch(), {"mode": "off"})
        self.assertFalse((self.root/".verify-and-continue").exists())
        task = self.click("start", profile="economy")
        settings = self.read_switch()
        self.assertEqual(settings["goal_key"], task["uid"])
        self.assertEqual(settings["profile"], "economy")
        self.assertEqual(settings["attempts_left"], 2)
        self.assertEqual(Path(settings["project"]), self.root)
        self.assertEqual(Path(settings["state"]), state.db_path(self.root, task["uid"]))
        self.assertEqual(self.snap()["seq"], task["seq"])
        self.assertFalse(self.snap()["received"])
        self.assertEqual(self.snap()["peers"], [])
        self.assertEqual(self.read_switch(cwd=self.root.parent), {"mode": "off"})
        self.click("off")
        self.assertEqual(self.read_switch(), {"mode": "off"})
        self.click("on")
        self.out.write_bytes(b"ok")
        self.assertEqual(self.verify(), ("passed", 0))
        self.assertEqual(self.read_switch(), {"mode": "off"})

    def test_local_skill_never_takes_a_hook_bound_task(self):
        build(HOST, self.root, apply=True)
        self.bind(HOST)
        self.assertEqual(self.read_switch(), {"mode": "off"})
        self.assertIn("hookSpecificOutput", self.send())
        self.assertEqual(self.read_switch(), {"mode": "off"})

    def test_duplicate_input_never_wakes_an_existing_wait(self):
        self.bind(HOST)
        self.send(client="workbuddy")
        self.assertEqual(self.snap()["workbuddy_delivery"], "identified")
        self.cli("wait", "--seconds", "120", "--detach")
        original = self.snap()
        self.assertEqual(original["phase"], "resting")
        self.send(client="WorkBuddy")
        self.assertEqual(self.snap()["phase"], "resting")
        self.assertEqual(self.snap()["seq"], original["seq"])
        self.send(generation_id="user-followup")
        self.assertNotEqual(self.snap()["phase"], "resting")

    def test_project_registry_blocks_replays_across_tasks(self):
        old = self.bind(HOST)
        self.send()
        self.click("cancel")
        new = self.click("start", owner=old["owner"])
        self.assertNotEqual(new["uid"], old["uid"])
        self.assertEqual(self.send(), {})
        self.assertFalse(self.snap()["received"])
        self.send(generation_id="next")
        self.cli("wait", "--seconds", "120", "--detach")
        before = self.snap()
        self.assertEqual(self.send(), {})
        self.assertEqual(self.snap()["phase"], "resting")
        self.assertEqual(self.snap()["seq"], before["seq"])
        self.click("wake", ticket=before["ticket"])
        self.mark()
        self.assertEqual(self.send("Stop"), {})
        self.assertIs(self.send("Stop", generation_id="next")["continue"], False)

    def test_input_seen_before_binding_cannot_deliver_after_start(self):
        self.click("connect", host=HOST, confirmed=True)
        self.assertEqual(self.send(), {})
        self.click("start", owner=self.snap()["peers"][0]["owner"])
        self.assertEqual(self.send(), {})
        self.assertFalse(self.snap()["received"])
        self.assertIn("hookSpecificOutput", self.send(generation_id="fresh"))

    def test_unkeyed_replay_cannot_renew_or_flip_switch(self):
        task = self.bind(HOST)
        self.send()
        self.mark()
        event = dict(cwd=str(self.root), session_id="main", hook_event_name="UserPromptSubmit",
                     prompt="停止任务")
        key = prompt.fingerprint(self.root)
        before = self.snap()
        for _ in range(2):
            text = prompt.hook(event, HOST, key)["hookSpecificOutput"]["additionalContext"]
            self.assertIn("Stop now", text)
            self.assertNotIn(task["uid"], text)
            self.assertEqual(self.snap()["mode"], "on")
            self.assertFalse(self.snap()["received"])
        self.assertEqual(self.send("Stop"), {})
        self.assertEqual(self.send("SessionStart", source="resume"), {})
        event["prompt"] = "ordinary input"
        with mock.patch("time.time", return_value=task["refresh_after"]+10):
            self.assertIn("hookSpecificOutput", prompt.hook(event, HOST, key))
            self.assertEqual(self.snap()["seq"], before["seq"])
            self.assertEqual(self.snap()["renewals"], 0)
            self.send(generation_id="fresh")
            self.assertEqual(self.snap()["renewals"], 1)

    def test_late_input_cannot_reclaim_a_different_turn(self):
        self.bind(HOST)
        self.send()
        self.mark()
        self.assertIs(self.send("Stop")["continue"], False)
        self.send(generation_id="next")
        self.cli("wait", "--seconds", "120", "--detach")
        before = self.snap()
        self.assertEqual(self.send(), {})
        self.assertEqual(self.snap()["phase"], "resting")
        self.assertEqual(self.snap()["seq"], before["seq"])
        self.click("wake", ticket=before["ticket"])
        self.out.write_bytes(b"next evidence")
        self.mark()
        self.assertEqual(self.send("Stop"), {})
        self.assertIs(self.send("Stop", generation_id="next")["continue"], False)

    def test_unkeyed_input_may_receive_context_but_never_wakes_a_wait(self):
        self.bind(HOST)
        self.send()
        self.cli("wait", "--seconds", "120", "--detach")
        event = dict(cwd=str(self.root), session_id="main", hook_event_name="UserPromptSubmit",
                     prompt="synthetic input")
        reply = prompt.hook(event, HOST, prompt.fingerprint(self.root))
        self.assertIn("hookSpecificOutput", reply)
        self.assertEqual(self.snap()["phase"], "resting")
        self.assertEqual(self.snap()["workbuddy_delivery"], "context_only")

    def test_explicit_client_id_and_duplicate_submission(self):
        self.bind(HOST)
        self.assertEqual(self.send(client="CodeBuddy"), {})
        self.assertEqual(self.send(client="WorkBuddy", is_remote=True), {})
        self.assertIn("hookSpecificOutput", self.send(client="WorkBuddy"))
        self.mark()
        self.send(client="WorkBuddy")
        self.assertEqual(self.send("Stop", client="CodeBuddy"), {})
        self.assertIs(self.send("Stop", client="WorkBuddy")["continue"], False)
        self.send(client="WorkBuddy")
        self.out.write_bytes(b"revised")
        self.mark()
        self.assertEqual(self.send("Stop", client="WorkBuddy"), {})

    def test_project_skill_is_explicit_and_off(self):
        dest = self.root/".codebuddy/skills/cfm"
        preview = build(HOST, self.root)
        self.assertEqual(Path(preview["directory"]), dest)
        self.assertFalse(preview["installed"])
        self.assertFalse(dest.parent.exists())
        result = build(HOST, self.root, apply=True)
        self.assertEqual(result["mode"], "off")
        self.assertEqual({p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file()}, set(FILES))
        with mock.patch.object(panel, "SCRIPTS", dest/"scripts"):
            self.assertEqual(panel.initial_root(), self.root)
        self.assertFalse((self.root/".workbuddy").exists())
        self.assertFalse((self.root/".verify-and-continue").exists())
        skill = dest/"SKILL.md"
        skill.write_bytes(b"keep my edits")
        with self.assertRaises(FileExistsError):
            build(HOST, self.root, apply=True)
        self.assertEqual(skill.read_bytes(), b"keep my edits")

    def test_no_second_copy_in_a_legacy_project(self):
        other = self.root/".workbuddy/skills/cfm"
        other.mkdir(parents=True)
        (other/"SKILL.md").write_bytes(b"keep this")
        with self.assertRaises(FileExistsError):
            build(HOST, self.root, apply=True)
        self.assertFalse((self.root/".codebuddy").exists())
        self.assertEqual((other/"SKILL.md").read_bytes(), b"keep this")

    def test_manual_configuration_and_disconnect(self):
        existing = self.root/".codebuddy/settings.local.json"
        existing.parent.mkdir()
        existing.write_bytes(b'{"hooks":{"other":[]}}')
        for action in ("setup", "connect"):
            with self.assertRaises(state.PanelError):
                self.click(action, host=HOST)
        self.click("connect", host=HOST, confirmed=True)
        path = prompt.location(self.root, HOST)
        self.assertEqual(path, self.root/".verify-and-continue/workbuddy-hooks.json")
        setup = self.click("setup", host=HOST)["text"]
        self.assertEqual(setup.encode("utf8"), path.read_bytes())
        hooks = json.loads(setup)["hooks"]
        self.assertEqual(set(hooks), {"SessionStart", "UserPromptSubmit", "Stop"})
        for event in hooks.values():
            handler = event[0]["hooks"][0]
            self.assertEqual(handler["type"], "command")
            self.assertGreaterEqual(handler["timeout"], 5)
            self.assertIn(prompt.fingerprint(self.root), handler["command"])
        self.assertEqual(self.snap()["peers"], [])
        self.send("SessionStart")
        self.assertEqual(len(self.snap()["peers"]), 1)
        self.click("disconnect", host=HOST, confirmed=True)
        self.assertEqual(self.snap()["peers"], [])
        self.assertEqual(self.send(), {})
        self.assertFalse(path.exists())
        self.assertEqual(len(list((path.parent/"archive").glob("workbuddy-*"))), 1)
        self.assertEqual(existing.read_bytes(), b'{"hooks":{"other":[]}}')
        self.assertFalse((self.root/".workbuddy").exists())

    def test_unknown_or_modified_configuration_stays_untouched(self):
        self.bind(HOST)
        path = prompt.location(self.root, HOST)
        path.write_bytes(b'{"hooks":{}}')
        self.assertEqual(self.snap()["connections"][HOST], "occupied")
        self.assertEqual(self.send(), {})
        for action in ("connect", "disconnect", "setup"):
            with self.assertRaises(state.PanelError):
                self.click(action, host=HOST, confirmed=True)
        self.assertEqual(path.read_bytes(), b'{"hooks":{}}')

    def test_without_generation_id_context_only_and_no_id_substitution(self):
        self.bind(HOST)
        payload = dict(cwd=str(self.root), session_id="main", hook_event_name="UserPromptSubmit",
                       prompt="synthetic private text", turn_id=GEN, trace_id=GEN, message_id=GEN)
        reply = prompt.hook(payload, HOST, prompt.fingerprint(self.root))
        self.assertIn("additionalContext", reply["hookSpecificOutput"])
        self.assertEqual(self.snap()["workbuddy_delivery"], "context_only")
        self.mark()
        payload.update(hook_event_name="Stop", stop_hook_active=False)
        self.assertEqual(prompt.hook(payload, HOST, prompt.fingerprint(self.root)), {})
        self.assertEqual(self.send("Stop"), {})

    def test_context_is_private_and_does_not_cross_sessions_or_projects(self):
        bound = self.bind(HOST)
        for fields in (dict(session_id="other"), dict(session_id=" "), dict(cwd=str(self.root.parent)),
                       dict(cwd="."), dict(agent_id="child"), dict(subagent_id="x"),
                       dict(is_subagent=True), dict(parent_session_id="parent"), dict(agent_type="worker"),
                       dict(generation_id=5), dict(generation_id=" "), dict(prompt=[])):
            with self.subTest(fields=fields):
                self.assertEqual(self.send(**fields), {})
        self.assertFalse(self.snap()["received"])
        reply = self.send(prompt="SYNTHETIC-PRIVATE-PROMPT", transcript_path="SYNTHETIC-TRANSCRIPT")
        context = reply["hookSpecificOutput"]
        self.assertEqual(context["hookEventName"], "UserPromptSubmit")
        self.assertIn(bound["uid"], context["additionalContext"])
        self.assertNotIn("SYNTHETIC-", json.dumps(reply))
        for file in (self.root/".verify-and-continue").rglob("*"):
            if file.is_file():
                for sensitive in (GEN.encode(), b"SYNTHETIC-"):
                    self.assertNotIn(sensitive, file.read_bytes())

    def test_stop_only_for_bound_fresh_generation(self):
        self.bind(HOST)
        self.send()
        self.assertEqual(self.send("Stop"), {})
        self.assertEqual(self.verify(), ("failed", 1))
        for fields in (dict(session_id="sibling"), dict(phase="cancelled", cancelled=True),
                       dict(cwd=""), dict(cwd=str(self.root.parent)), dict(is_interrupt=True),
                       dict(parent_session_id="fork"), dict(is_subagent=True), dict(error="aborted"),
                       dict(stop_reason="cancelled"), dict(background_tasks=["one"]),
                       dict(generation_id="new"), dict(generation_id=None),
                       dict(stop_hook_active=None), dict(stop_hook_active=0), dict(stop_hook_active=True)):
            with self.subTest(fields=fields):
                self.assertEqual(self.send("Stop", **fields), {})
        self.assertEqual(self.send("SubagentStop"), {})
        self.assertEqual(self.send("StopFailure"), {})
        result = self.send("Stop")
        self.assertEqual(set(result), {"continue", "reason"})
        self.assertIs(result["continue"], False)
        self.assertIn("failed", result["reason"])
        self.assertEqual(self.snap()["workbuddy_delivery"], "requested")
        self.assertEqual(self.send("Stop"), {})
        self.out.write_bytes(b"ok")
        self.assertEqual(self.verify(), ("passed", 0))
        self.assertEqual(self.send("Stop"), {})

    def test_stop_lacks_cwd_only_when_process_matches_bound_project(self):
        self.bind(HOST)
        self.send()
        self.mark()
        event = dict(hook_event_name="Stop", session_id="main", generation_id=GEN, stop_hook_active=False)
        expected = prompt.fingerprint(self.root)
        os.chdir(str(self.root.parent))
        self.assertEqual(prompt.hook(event, HOST, expected), {})
        os.chdir(str(self.root))
        self.assertIs(prompt.hook(event, HOST, expected)["continue"], False)
        self.assertEqual(prompt.hook(event, HOST, expected), {})

    def test_new_request_resets_evidence_floor_and_suppresses_recursive_stops(self):
        self.bind(HOST)
        self.send()
        self.mark()
        self.send(generation_id="next")
        self.assertEqual(self.send("Stop"), {})
        self.assertEqual(self.send("Stop", generation_id="next"), {})
        self.out.write_bytes(b"revision 2")
        self.mark()
        self.assertIs(self.send("Stop", generation_id="next")["continue"], False)
        self.out.write_bytes(b"revision 3")
        self.mark()
        self.assertEqual(self.send("Stop", generation_id="next", stop_hook_active=True), {})
        self.assertEqual(self.send("Stop", generation_id="next"), {})

    def test_resume_and_explicit_stop_respect_binding(self):
        self.bind(HOST)
        self.assertEqual(self.send("SessionStart", source="resume"), {})
        self.send()
        self.mark()
        self.assertEqual(self.send("SessionStart", source="startup"), {})
        self.assertEqual(self.send("SessionStart", source="resume", session_id="new"), {})
        self.assertIn("Restoring", self.send("SessionStart", source="compact")["hookSpecificOutput"]["additionalContext"])
        self.send(prompt="停止任务。", generation_id="pause")
        self.assertEqual(self.snap()["mode"], "off")
        self.assertEqual(self.send("Stop"), {})
        self.assertEqual(self.send("Stop", generation_id="pause"), {})

    def test_panel_off_invalidates_old_callback(self):
        self.bind(HOST)
        self.send()
        self.mark()
        self.click("off")
        self.assertEqual(self.send("Stop"), {})
        self.assertEqual(self.send(), {})
        self.assertIn("off", self.send(generation_id="after-off")["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(self.send(), {})

    def test_generated_command_executes_from_installed_skill(self):
        project = self.root/"项目 with spaces"
        project.mkdir()
        installed = Path(build(HOST, project, apply=True)["directory"])
        scripts = installed/"scripts"
        with mock.patch.object(prompt, "SCRIPTS", scripts):
            prompt.configure(project, HOST, True)
            config = json.loads(prompt.location(project, HOST).read_bytes())
            handler = config["hooks"]["UserPromptSubmit"][0]["hooks"][0]
            argv = shlex.split(handler["command"])
            self.assertEqual(Path(argv[5]), scripts/"prompt.py")
            def deliver(body):
                result = subprocess.run(argv, cwd=project, input=body, capture_output=True,
                                        check=True, timeout=handler["timeout"])
                self.assertFalse(result.stderr)
                return json.loads(result.stdout)
            self.assertEqual(deliver(b"untrusted, malformed input"), {})
            self.assertFalse(state.peers(project))
            event = dict(cwd=str(project), session_id="private", hook_event_name="UserPromptSubmit",
                         prompt="register", generation_id=GEN)
            self.assertEqual(deliver(json.dumps(event).encode()), {})
            self.assertEqual(state.peers(project)[0]["host"], HOST)
            self.assertFalse(state.identity(project))


if __name__ == "__main__":
    unittest.main()
