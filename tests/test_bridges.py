"""Exercise optional bridges with synthetic host callbacks only."""
import os
from unittest import mock
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import unittest

from tests.test_native import Workspace, SCRIPTS, state, prompt


class Bridges(Workspace):
    def test_configuration_requires_explicit_user_mount(self):
        for host in ("dsh","hermes","openclaw"):
            with self.subTest(host=host):
                with self.assertRaises(state.PanelError):
                    self.click("setup",host=host)
                self.click("connect",host=host,confirmed=True)
                self.assertEqual(self.snap()["peers"],[])
                self.assertTrue(self.click("setup",host=host)["text"])
                config=prompt.location(self.root,host)
                self.assertEqual(config.parent.name,".verify-and-continue")
                self.click("disconnect",host=host,confirmed=True)
                self.assertFalse(config.exists())
                self.assertEqual(len(list((config.parent/"archive").glob(host+"-"+config.name+".vac-off-*"))),1)
        self.assertFalse((self.root/".codex").exists())
        self.assertFalse((self.root/".hermes").exists())
        self.assertFalse((self.root/".openclaw").exists())

    def test_dsh_windows_budget_only_affects_dsh(self):
        self.assertEqual(prompt.DSH_HOOK_TIMEOUT,45 if os.name == "nt" else 5)
        with mock.patch.object(prompt,"DSH_HOOK_TIMEOUT",45):
            self.click("connect",host="dsh",confirmed=True)
            data=json.loads(prompt.location(self.root,"dsh").read_bytes())
            for name in ("SessionStart","UserPromptSubmit","Stop"):
                self.assertEqual(data["hooks"][name][0]["hooks"][0]["timeout"],45)
            self.assertEqual(prompt.spec(self.root,"codex")["hooks"]["Stop"][0]["hooks"][0]["timeout"],5)
            self.assertEqual(prompt.spec(self.root,"claude")["hooks"]["Stop"][0]["hooks"][0]["timeout"],5)
            self.assertEqual(prompt.connection(self.root,"dsh"),"configured")

    def test_dsh_existing_receipt_must_still_match_exact_command_and_timeout(self):
        with mock.patch.object(prompt,"DSH_HOOK_TIMEOUT",5):
            self.click("connect",host="dsh",confirmed=True)
        path=prompt.location(self.root,"dsh")
        original=path.read_bytes()
        with mock.patch.object(prompt,"DSH_HOOK_TIMEOUT",45):
            self.assertEqual(prompt.connection(self.root,"dsh"),"configured")
            self.event("dsh","SessionStart")
            self.assertEqual(len(self.snap()["peers"]),1)
            self.assertEqual(path.read_bytes(),original)
            changed=original.replace(b'"timeout": 5',b'"timeout": 99')
            self.assertNotEqual(original,changed)
            path.write_bytes(changed)
            self.assertEqual(prompt.connection(self.root,"dsh"),"occupied")
            prompt.receipt(self.root,"dsh").write_bytes(hashlib.sha256(changed).hexdigest().encode())
            self.assertEqual(prompt.connection(self.root,"dsh"),"outdated")
            changed=original.replace(b'prompt.py',b'foreign.py')
            path.write_bytes(changed)
            prompt.receipt(self.root,"dsh").write_bytes(hashlib.sha256(changed).hexdigest().encode())
            self.assertEqual(prompt.connection(self.root,"dsh"),"outdated")
            self.click("disconnect",host="dsh",confirmed=True)
            self.click("connect",host="dsh",confirmed=True)
            self.assertIn(b'"timeout": 45',path.read_bytes())

    def test_dsh_session_and_turn_must_match(self):
        self.bind("dsh")
        snippet=self.click("setup",host="dsh")["text"]
        self.assertIn("@deepseek-ai/dsh-hooks-codex",snippet)
        self.assertIn(".verify-and-continue/dsh-hooks.json",snippet)
        config=json.loads(prompt.location(self.root,"dsh").read_bytes())
        self.assertEqual(set(config["hooks"]),{"SessionStart","UserPromptSubmit","Stop"})
        self.assertEqual(self.event("dsh",turn_id=None),{})
        data=self.event("dsh",turn_id="2",transcript_path=None,permission_mode="default")
        self.assertIn("additionalContext",data["hookSpecificOutput"])
        self.mark()
        self.assertEqual(self.event("dsh","Stop",turn_id="1"),{})
        self.assertEqual(self.event("dsh","Stop",turn_id="2")["decision"],"block")
        self.assertEqual(self.event("dsh","Stop",turn_id="2"),{})

    def hermes(self,session="example",profile="default",platform="cli",text="any question",**extra):
        event=dict(cwd=str(self.root),session_id=session,profile=profile,hook_event_name="pre_llm_call",
                   extra=dict(user_message=text,platform=platform,**extra))
        return prompt.hook(event,"hermes",prompt.fingerprint(self.root))

    def test_hermes_local_profiles_and_stop(self):
        self.click("connect",host="hermes",confirmed=True)
        y=self.click("setup",host="hermes")["text"]
        self.assertTrue(y.startswith("hooks:\n  on_session_start:"))
        self.assertIn("  pre_llm_call:",y)
        for channel in ("telegram","discord","",None):
            self.assertEqual(self.hermes(platform=channel),{})
        self.assertEqual(self.hermes(is_subagent=True),{})
        self.assertEqual(self.snap()["peers"],[])
        self.assertEqual(self.hermes(),{})
        owner=self.snap()["peers"][0]["owner"]
        s=self.click("start",owner=owner)
        self.assertEqual(self.hermes(profile="another-profile"),{})
        self.assertEqual(self.hermes(session="sibling"),{})
        self.assertEqual(self.hermes(text=[{"type":"image"}]),{})
        output=self.hermes(text="question not for forwarding")["context"]
        self.assertIn(s["uid"],output)
        self.assertNotIn("question not for forwarding",output)
        self.assertEqual(self.event("hermes","Stop"),{})
        self.hermes(text="stop")
        self.assertEqual(self.snap()["mode"],"off")
        self.click("disconnect",host="hermes",confirmed=True)
        self.assertEqual(self.hermes(),{})

    def test_openclaw_config_targets_only_the_selected_project(self):
        self.click("connect",host="openclaw",confirmed=True)
        config=json.loads(self.click("setup",host="openclaw")["text"])["plugins"]
        self.assertEqual(len(config["load"]["paths"]),1)
        base=Path(config["load"]["paths"][0])
        self.assertEqual(base,SCRIPTS.parent/"bridges"/"openclaw")
        manifest=json.loads((base/"openclaw.plugin.json").read_bytes())
        pkg=json.loads((base/"package.json").read_bytes())
        entry=config["entries"][manifest["id"]]
        self.assertEqual(entry["hooks"],{"allowConversationAccess":True})
        self.assertTrue(entry["enabled"])
        self.assertEqual(set(entry["config"]),set(manifest["configSchema"]["required"]))
        self.assertEqual(entry["config"]["root"],str(self.root))
        self.assertTrue((base/pkg["openclaw"]["extensions"][0]).is_file())

    @unittest.skipUnless(shutil.which("node"),"optional OpenClaw probe requires Node.js")
    def test_openclaw_context_and_linked_run_stop_with_node(self):
        self.click("connect",host="openclaw",confirmed=True)
        config=json.loads(self.click("setup",host="openclaw")["text"])["plugins"]
        def call(mode):
            subprocess.run([shutil.which("node"),str(Path(__file__).with_name("openclaw-probe.mjs")),mode],
                           input=json.dumps(config),text=True,cwd=self.root,timeout=25,check=True)
        call("filters")
        self.assertFalse(self.snap()["peers"])
        call("discover")
        owner=self.snap()["peers"][0]["owner"]
        token=hashlib.sha256(b'["main","agent:main:main","sample"]').hexdigest()
        self.assertEqual(owner,hashlib.sha256(("openclaw\n"+token).encode()).hexdigest())
        self.click("start",owner=owner)
        call("active")
        self.assertTrue(self.snap()["received"])
        self.assertEqual(self.snap()["mode"],"on")
        call("stop")
        self.assertEqual(self.snap()["mode"],"off")
        self.assertEqual(self.snap()["hold"],"interrupt")
        self.click("disconnect",host="openclaw",confirmed=True)
        call("discover")


if __name__=="__main__":
    unittest.main()
