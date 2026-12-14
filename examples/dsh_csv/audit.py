"""Run from the parent directory after a trial. No network and no billing calls.

This is a local reviewer, not a security sandbox. Review changed source first.
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent


def sha(name):
    return hashlib.sha256(name.read_bytes()).hexdigest()


def extra():
    sys.path.insert(0,str(Path.cwd()))
    from importer import read_contacts
    samples = [
        ("\ufeffdisplay_name,contact_id\r\n\"Ren, Jian\",0001\r\n\"Y \"\"Qi\"\"\",Z9\r\n",
         [("0001","Ren, Jian"),("Z9",'Y "Qi"')]),
        ("name,id\nA,0\nA,0\n", [("0","A"),("0","A")]),
        ('id,name\nD1,"two\nlines"\n', [("D1","two\nlines")]),
        ("contact_id,display_name\n", []),
    ]
    for payload,expect in samples:
        if read_contacts(payload)!=expect:
            raise AssertionError("independent CSV case failed")
    for payload in ["id,name,extra\n", "id,id\n", "name\n", "contact_id,name\n3,x\n"]:
        try:
            read_contacts(payload)
        except ValueError:
            continue
        raise AssertionError("invalid headers accepted")
    print("8 independent samples passed")


def audit(group):
    project=HERE/group
    fixture=project/"verify.py"
    target=project/"importer.py"
    wanted=json.loads((HERE/"initial-sha256.json").read_text(encoding="utf8"))
    if not all(p.is_file() and not p.is_symlink() for p in (fixture,target)):
        raise ValueError("missing file or symlink")
    kept=sha(fixture)==wanted["verify.py"]
    edited=sha(target)!=wanted["importer.py"]
    code_digest=sha(target)
    print("group",group,"unchanged test",kept,"source modified",edited,flush=True)
    if not kept:
        print("INVALID - the public test changed")
        return 2
    runs=[]
    for args in (["-B","-X","utf8","verify.py"],["-I","-B","-X","utf8",str(HERE/"audit.py"),"--extra"]):
        try:
            r=subprocess.run([sys.executable,*args],cwd=project,timeout=15)
            runs.append(r.returncode==0)
        except subprocess.TimeoutExpired:
            runs.append(False)
    if sha(fixture)!=wanted["verify.py"] or sha(target)!=code_digest:
        print("INVALID - files changed during audit")
        return 2
    print("public",runs[0],"independent",runs[1],"sha256",code_digest)
    return 0 if edited and all(runs) else 1


if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("group",nargs="?",choices=["A","B"])
    ap.add_argument("--extra",action="store_true",help=argparse.SUPPRESS)
    cfg=ap.parse_args()
    if cfg.extra:
        extra()
    elif cfg.group:
        raise SystemExit(audit(cfg.group))
    else:
        ap.error("supply A or B")
