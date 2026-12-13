"""The public packages must include only declared files and be reproducible."""
import hashlib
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
