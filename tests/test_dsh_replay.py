"""Local proof scenarios. Never discover or launch an installed DSH in the test suite."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock
from urllib.request import Request, ProxyHandler, build_opener

from examples import dsh_replay as replay


class Replay(unittest.TestCase):
    def setUp(self):
        path = Path(__file__).resolve().parents[1] / "work/dsh-tests"
        path.mkdir(parents=True, exist_ok=True)
        folder = tempfile.TemporaryDirectory(dir=str(path))
        self.addCleanup(folder.cleanup)
        self.top = Path(folder.name)
        self.run = replay.prepare(self.top)

    def test_prepare_never_reuses_a_run(self):
        new = replay.prepare(self.top)
        self.assertNotEqual(new, self.run)
        for name in ("importer.py", "verify.py"):
            self.assertEqual((self.run / "A" / name).read_bytes(), (self.run / "B" / name).read_bytes())
        self.assertFalse((self.run / "A/.verify-and-continue").exists())
        self.assertEqual(sorted(p.name for p in (self.run / "A").iterdir()), ["importer.py", "verify.py"])

    def test_clean_home_drops_ambient_credentials_and_routes(self):
        with mock.patch.dict(os.environ, {"DEEPSEEK_API_KEY": "fake-value", "OPENAI_API_KEY": "fake-value",
                                         "DSH_HOME": "outside", "DEEPSEEK_BASE_URL": "outside"}):
            env = replay.isolated(self.run)
        for name in ("DEEPSEEK_API_KEY", "OPENAI_API_KEY", "DEEPSEEK_BASE_URL"):
            self.assertNotIn(name, env)
        self.assertEqual(Path(env["DSH_HOME"]), self.run / "home/.dsh")
        self.assertEqual(env["DSH_PERMISSION_MODE"], "workspace-write")
        self.assertEqual(env["HTTPS_PROXY"],"http://127.0.0.1:1")

    def test_provider_must_be_dedicated_and_loopback(self):
        local = "http://127.0.0.1:4455/a223/v1"
        cfg = replay.patch(local).replace("- insert:\n    - id: cfm-hooks", "- id: cfm-hooks")
        replay.verify_route(cfg, local)
        for text in ("provider: cfm-fixture", "disabled: true", "enabled: false",
                     "CFM_FIXTURE_KEY", "dsh-hooks-codex", "dsh-hooks.json"):
            with self.subTest(text=text), self.assertRaises(RuntimeError):
                replay.verify_route(cfg.replace(text, "unexpected"), local)
        remote = "https://example.invalid/v1"
        with self.assertRaises(RuntimeError):
            replay.verify_route(cfg.replace(local, remote), remote)

    def test_repair_requires_a_fresh_user_context_after_the_first_stop(self):
        script = replay.Script(self.run / "A", None, False)
        script.actor = "ready"
        self.assertIn(b"verify.py", script([]))
        self.assertIn(b"REVIEW_REQUESTED", script([]))
        self.assertNotIn(b"file_path", script([{"role":"user", "content":replay.NOTICE}]))
        enabled = replay.Script(self.run / "B", None, True)
        enabled.actor = "ready"
        enabled.steps = [(True,False)] * 2
        data = [{"role":"user","content":replay.SETTINGS+" "+replay.NOTICE}]
        self.assertIn(b"file_path", enabled(data))
        self.assertIn(b"write", enabled(data))
        self.assertNotIn(b"file_path", replay.Script(self.run / "A", None, False)([]))

    def test_fixture_returns_a_local_stream(self):
        with replay.fixture(lambda messages: replay.stream(1, "LOCAL_TEST")) as base:
            req = Request(base + "/chat/completions", data=json.dumps({"model":"cfm-csv","messages":[]}).encode())
            with build_opener(ProxyHandler({})).open(req, timeout=5) as reply:
                stream = reply.read()
                self.assertIn(b"LOCAL_TEST", stream)
                self.assertTrue(stream.endswith(b"[DONE]\n\n"))


if __name__ == "__main__":
    unittest.main()
