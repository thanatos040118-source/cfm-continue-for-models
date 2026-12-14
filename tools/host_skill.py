"""Build one local project skill from reviewed files. Preview unless --apply is given."""
import argparse
import json
from pathlib import Path
import os
import stat
import sys

NAME = "cfm"
SOURCE = Path(__file__).absolute().parents[1] / "skills" / NAME
FILES = (
    "SKILL.md", "LICENSE", "agents/openai.yaml", "references/checker.md",
    "references/panel.md", "scripts/check.py", "scripts/panel.py",
    "scripts/panel_state.py", "scripts/prompt.py",
    "scripts/bridges.py", "scripts/workbuddy.py", "bridges/openclaw/index.mjs",
    "bridges/openclaw/openclaw.plugin.json", "bridges/openclaw/package.json",
    "scripts/vac_policy.py", "scripts/vac_runtime.py", "assets/panel.html",
    "assets/panel.css", "assets/panel.js", "打开持续模式.cmd",
)
# Host id -> project directory, host controls, invocation example.
HOSTS = {
    "codex": (".agents/skills", "openai-policy", "$"+NAME),
    "claude-code": (".claude/skills", "frontmatter", "/"+NAME),
    "antigravity": (".agents/skills", "instruction", "/"+NAME),
    "dsh": (".dsh/skills", "frontmatter", "/"+NAME),
    "workbuddy": (".codebuddy/skills", "instruction", "Select cfm in Skills"),
    "hermes": (".hermes/skills", "instruction", "/"+NAME),
    "openclaw": ("skills", "frontmatter", "/skill "+NAME),
    "gemini-cli": (".agents/skills", "instruction", NAME),
    "portable": (".agents/skills", "instruction", NAME),
}
VIA = ("codex", "claude-code")


def linked(path):
    # Also reject Windows junctions where pathlib.is_symlink() alone is insufficient.
    if not os.path.lexists(str(path)):
        return False
    return path.is_symlink() or bool(getattr(path.lstat(), "st_file_attributes", 0)
                                     & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 1024))


def build(host, root, via=None, apply=False):
    if (host == "orca" and via not in VIA) or (host != "orca" and via is not None):
        raise ValueError("only orca requires --via codex or --via claude-code")
    key = via or host
    folder, policy, invocation = HOSTS[key]
    root = Path(os.path.abspath(str(root)))
    if not root.is_dir():
        raise ValueError("choose an existing project or workspace root")
    if key == "hermes" and not (root/".git").exists():
        raise ValueError("Hermes project skills require a Git root and user trust")
    target = root / folder / NAME
    for path in (root, *[root / p for p in Path(folder).parents], root/folder, target):
        if linked(path):
            raise ValueError("linked destination")
    if key == "workbuddy":
        # Some desktop installations already use this alternative project layout.
        other = root/".workbuddy"
        for path in (other, other/"skills", other/"skills"/NAME):
            if linked(path):
                raise ValueError("linked WorkBuddy skill location")
        if (other/"skills"/NAME).exists():
            raise FileExistsError("WorkBuddy project already has .workbuddy/skills/cfm; use one copy")
    mirrors = ((".agents",) if key in ("dsh", "hermes") else
               (".dsh", ".hermes") if folder == ".agents/skills" else ())
    result_note = any((root/sub/"skills"/NAME).exists() for sub in mirrors)
    payload = {}
    for file in FILES:
        path = SOURCE/file
        if not path.is_file() or linked(path):
            raise ValueError("missing or linked skill asset")
        payload[file] = path.read_bytes()
    if policy == "frontmatter":
        text = payload["SKILL.md"].decode("utf8").replace("\r\n", "\n")
        if not text.startswith("---\n") or "disable-model-invocation:" in text:
            raise ValueError("unexpected skill header")
        payload["SKILL.md"] = text.replace("---\n", "---\ndisable-model-invocation: true\n"
                                          "user-invocable: true\n", 1).encode("utf8")
    result = dict(host=host, executor=key, policy=policy, directory=str(target),
                  invoke=invocation, installed=False, mode="off")
    if result_note:
        result["notice"] = "Shared and host-specific copies may overlap. Check discovery order."
    if host == "orca":
        result["picker"] = "Use / in Orca Chat and select the skill for this executor"
    if target.exists():
        if not target.is_dir():
            raise FileExistsError("destination occupied")
        # Do not traverse an existing copy, which might contain untrusted links.
        raise FileExistsError("destination exists; no files changed")
    if not apply:
        return result
    target.parent.mkdir(parents=True, exist_ok=True)
    # Claim a new directory exclusively. Write SKILL.md last so discovery never
    # sees an entry point with missing resources. Never overwrite user changes.
    target.mkdir()
    for name in sorted(payload, key=lambda n: n == "SKILL.md"):
        file = target/name
        file.parent.mkdir(parents=True,exist_ok=True)
        with file.open("xb") as out:
            out.write(payload[name])
    result["installed"] = True
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument("host", choices=sorted(HOSTS)+["orca"])
    p.add_argument("--via", choices=VIA)
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--apply", action="store_true")
    args = p.parse_args()
    try:
        print(json.dumps(build(**vars(args)), ensure_ascii=True))
    except (OSError, ValueError) as error:
        print(str(error), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
