"""Read one enabled, unbound WorkBuddy project switch. Never create or resume a task."""
import json
import os
from pathlib import Path
import sqlite3
import sys

SCRIPTS = Path(__file__).absolute().parent
sys.path.insert(0, str(SCRIPTS))
from panel_state import PanelError, info, safe, workspace
from prompt import bounds


def local_settings():
    """Only a project-installed Skill running in that project's root can use this path."""
    root = workspace(os.getcwd())
    target = root
    for part in (".codebuddy", "skills", "cfm", "scripts"):
        target = safe(target / part)
    if target != SCRIPTS:
        return None
    task = info(root)
    if task["mode"] != "on" or task["owner"] or task["terminal"] or not task["uid"]:
        return None
    # The same binding as a manual handoff. The checker rechecks the mode and goal
    # on each invocation. Do not register a peer or mark hook delivery here.
    return dict(mode="on", **json.loads(bounds(root, task["uid"], task)))


if __name__ == "__main__":
    data = None
    try:
        if len(sys.argv) == 1:
            data = local_settings()
    except (OSError, ValueError, TypeError, KeyError, sqlite3.Error, PanelError, OverflowError):
        pass
    print(json.dumps(data or {"mode": "off"}, ensure_ascii=True))
    sys.exit(0 if data else 2)
