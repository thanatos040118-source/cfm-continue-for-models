"""The public packages must include only declared files and be reproducible."""
import hashlib
import json
import re
from pathlib import Path
import tempfile
import unittest
import zipfile

from tools.package_release import ROOT, SOURCE, VERSION, FILES, release, relative


class Distribution(unittest.TestCase):
    def setUp(self):
        tmp = ROOT/"work"/"package-tests"
        tmp.mkdir(parents=True,exist_ok=True)
        folder = tempfile.TemporaryDirectory(dir=str(tmp))
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def test_manifest_and_two_independent_builds(self):
        a,b = self.root/"one",self.root/"two"
        self.assertEqual(release(a),release(b))
        self.assertEqual(len(list(a.iterdir())),4)
        for f in a.iterdir():
            self.assertEqual(f.read_bytes(),(b/f.name).read_bytes())
        for line in (a/("cfm-v"+VERSION+"-SHA256SUMS.txt")).read_text().splitlines():
            digest,name=line.split()
            self.assertEqual(hashlib.sha256((a/name).read_bytes()).hexdigest(),digest)
        for role in ("hosts","source","skill"):
            with zipfile.ZipFile(a/("cfm-"+role+"-v"+VERSION+".zip")) as z:
                self.assertIsNone(z.testzip())
                if role=="source":
                    self.assertEqual(set(z.namelist()),{"cfm-"+VERSION+"/"+entry for entry in SOURCE})
                else:
                    self.assertEqual(len(z.namelist()),len(FILES) if role=="skill" else 2*len(FILES)+1)
                if role=="hosts":
                    self.assertIn(b"disable-model-invocation: true",z.read("B/cfm/SKILL.md"))
                    self.assertNotIn(b"disable-model-invocation:",z.read("A/cfm/SKILL.md"))
                self.assertFalse(any(".sqlite" in n or "/work/" in n or "/.git/" in n for n in z.namelist()))

    def test_packaged_versions_and_download_links(self):
        for name in ("openclaw.plugin.json", "package.json"):
            file = ROOT / "skills/cfm/bridges/openclaw" / name
            self.assertEqual(json.loads(file.read_text(encoding="utf8"))["version"], VERSION)
        if not re.fullmatch(r"[0-9]+[.][0-9]+[.][0-9]+", VERSION):
            return
        for path in ("docs/hosts.md", "docs/workbuddy.md", "skills/cfm/references/panel.md"):
            self.assertIn(VERSION, (ROOT / path).read_text(encoding="utf8"))
        for path in ("README.md", "README.en.md"):
            text = (ROOT / path).read_text(encoding="utf8")
            for part in ("skill", "hosts", "source"):
                link = f"/releases/download/v{VERSION}/cfm-{part}-v{VERSION}.zip"
                self.assertIn(link, text, path)
            self.assertNotIn(VERSION + ".dev", text)

    def test_install_examples_use_positional_host(self):
        for host, module in (("dsh", "-m tools.host_skill"), ("workbuddy", "tools/host_skill.py")):
            guide = (ROOT / "docs" / (host + ".md")).read_text(encoding="utf8")
            self.assertIn(f"{module} {host} --root ", guide)
            self.assertNotIn(f"--host {host}", guide)

    def test_existing_output_never_overwritten(self):
        original=self.root/"keep"
        original.write_bytes(b"preserve")
        with self.assertRaises(ValueError):
            release(self.root)
        self.assertEqual(original.read_bytes(),b"preserve")

    def test_reject_nonportable_names(self):
        for n in ("../secret","/tmp/name","a/../b","a//b","X:/test","a\\b","x:stream",".",""):
            with self.assertRaises(ValueError):
                relative(n)


if __name__=="__main__":
    unittest.main()
