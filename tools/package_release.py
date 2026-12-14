"""Build the three release archives from an explicit allowlist using only the stdlib."""
import argparse
import hashlib
import io
from pathlib import Path, PurePosixPath
import tempfile
import zipfile

from .host_skill import FILES, NAME, build, linked
from verify_continue import __version__ as VERSION

ROOT = Path(__file__).absolute().parents[1]
SOURCE = (
    ".gitignore", ".gitattributes", "LICENSE", "pyproject.toml", "README.md", "README.en.md",
    "CHANGELOG.md", "CONTRIBUTING.md", "SECURITY.md",
    "docs/adapters.md", "docs/hosts.md", "docs/persistent-sdk.md", "docs/design.md", "docs/validation.md",
    "docs/workbuddy.md", "docs/images/workbuddy-on.png",
    "docs/images/switch.png", "docs/images/dark.png", "docs/images/advanced.png",
    "docs/dsh.md", "docs/dsh-results.json", "docs/images/dsh-pending.png", "docs/images/dsh-done.png",
    "examples/dsh_replay.py", "examples/dsh_csv/importer.py", "examples/dsh_csv/verify.py",
    "examples/dsh_csv/audit.py", "examples/dsh_csv/initial-sha256.json", "tests/test_dsh_replay.py",

    "examples/__init__.py", "examples/inspection.py", "examples/persistent.py",
    "tools/__init__.py", "tools/host_skill.py", "tools/package_release.py",
    "verify_continue/__init__.py", "verify_continue/adapters.py", "verify_continue/engine.py",
    "verify_continue/protocols.py", "verify_continue/runner.py", "verify_continue/vac_policy.py",
    "tests/__init__.py", "tests/test_controls.py", "tests/test_engine.py", "tests/test_integration.py",
    "tests/test_native.py", "tests/test_panel.py", "tests/test_protocols.py",
    "tests/test_persistent_sdk.py", "tests/test_continuation.py", "tests/test_long_runs.py",
    "tests/test_bridges.py", "tests/openclaw-probe.mjs", "tests/test_package.py",
    "tests/test_safeguards.py",
    "tests/test_workbuddy.py",
) + tuple("skills/"+NAME+"/"+name for name in FILES)


def relative(name):
    p = PurePosixPath(name)
    if (p.is_absolute() or p.as_posix()!=name or p.as_posix()=="." or
            ".." in p.parts or "\\" in name or ":" in name or "\x00" in name):
        raise ValueError("invalid distribution path")
    return p


def sources():
    data = {}
    for name in SOURCE:
        file = ROOT
        for part in relative(name).parts:
            file = file/part
            if linked(file):
                raise ValueError("linked source: "+name)
        if name in data or not file.is_file():
            raise ValueError("missing or duplicate source: "+name)
        data[name] = file.read_bytes()
    for first,second in (("LICENSE","LICENSE"),("verify_continue/vac_policy.py","scripts/vac_policy.py")):
        if data[first]!=data["skills/"+NAME+"/"+second]:
            raise ValueError("mismatched runtime files: "+first)
    if ('version = "'+VERSION+'"').encode() not in data["pyproject.toml"]:
        raise ValueError("inconsistent version")
    return data


def archive(files):
    buf = io.BytesIO()
    # A fixed timestamp, mode and uncompressed entries keep bytes independent of zlib.
    with zipfile.ZipFile(buf,"w") as z:
        for name,body in sorted(files.items()):
            relative(name)
            item = zipfile.ZipInfo(name,(2026,12,14,0,0,0))
            item.create_system = 3
            item.external_attr = 0o100644 << 16
            z.writestr(item,body)
    with zipfile.ZipFile(buf) as z:
        if (z.testzip() or len(files)!=len(z.namelist()) or
                any(z.read(n)!=b for n,b in files.items())):
            raise RuntimeError("archive read-back mismatch")
    return buf.getvalue()


def release(out):
    data = sources()
    out = Path(out).absolute()
    if linked(out) or (out.exists() and (not out.is_dir() or any(out.iterdir()))):
        raise ValueError("choose a new or empty output directory")
    out.mkdir(parents=True,exist_ok=True)
    group = NAME+"-"+VERSION+"/"
    source = {group+name:b for name,b in data.items()}
    skill = {NAME+"/"+name:data["skills/"+NAME+"/"+name] for name in FILES}
    hosts = {"INSTALL.md":data["docs/hosts.md"]}
    with tempfile.TemporaryDirectory(dir=str(out)) as tmp:
        for sub,host in (("A","codex"),("B","claude-code")):
            project = Path(tmp)/sub
            project.mkdir()
            installed = Path(build(host,project,apply=True)["directory"])
            for name in FILES:
                body = (installed/name).read_bytes()
                if (sub=="A" or name!="SKILL.md") and body!=skill[NAME+"/"+name]:
                    raise ValueError("unexpected variant: "+name)
                hosts[sub+"/"+NAME+"/"+name] = body
    hashes = []
    for role,data in (("source",source),("skill",skill),("hosts",hosts)):
        payload = archive(data)
        name = NAME+"-"+role+"-v"+VERSION+".zip"
        with (out/name).open("xb") as f:
            f.write(payload)
        hashes.append(hashlib.sha256(payload).hexdigest()+"  "+name)
    with (out/(NAME+"-v"+VERSION+"-SHA256SUMS.txt")).open("xb") as f:
        f.write(("\n".join(hashes)+"\n").encode("ascii"))
    return hashes


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,default=Path("dist")/("cfm-"+VERSION))
    print("\n".join(release(parser.parse_args().out)))
