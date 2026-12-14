"""Optional, user-installed host bridges. No automatic edits of any global config."""
import json
import os
from pathlib import Path
import shlex
import subprocess

SCRIPTS = Path(__file__).absolute().parent
EXTRAS = {"dsh":".verify-and-continue/dsh-hooks.json",
          "workbuddy":".verify-and-continue/workbuddy-hooks.json",
          "hermes":".verify-and-continue/hermes-hooks.yaml",
          "openclaw":".verify-and-continue/openclaw-entry.json"}


def workbuddy_event(event):
    """Conservative subset of the desktop command-hook protocol. No transcript lookup."""
    kind = event.get("hook_event_name")
    if kind not in ("SessionStart", "UserPromptSubmit", "Stop"):
        return {}
    client = event.get("client", "WorkBuddy")
    if not isinstance(client, str) or client.casefold() != "workbuddy":
        return {}
    if any(event.get(k) for k in ("is_subagent", "parent_session_id", "parent_agent_id",
                                  "subagent_type", "is_interrupt", "interrupted", "cancelled",
                                  "canceled", "error", "is_remote")):
        return {}
    session = event.get("session_id")
    generation = event.get("generation_id", "")
    if (not isinstance(session, str) or not session.strip() or len(session) > 1024 or
            not isinstance(generation, str) or len(generation) > 1024 or
            ("generation_id" in event and not generation.strip())):
        return {}
    if kind == "UserPromptSubmit":
        if not isinstance(event.get("prompt"), str) or not event["prompt"].strip():
            return {}
    if kind == "Stop":
        # A session alone cannot correlate a late Stop with the current request.
        if (not generation or event.get("stop_hook_active") is not False or
                event.get("stop_reason") not in (None, "", "end_turn") or
                event.get("permission_mode") == "plan"):
            return {}
        if "cwd" not in event:
            # The documented Stop example omits cwd. The caller still checks the
            # project fingerprint, local receipt, selected session and generation.
            return dict(event, cwd=os.getcwd())
    return event


def hermes(program,argv):
    parts = [program]+argv
    command = subprocess.list2cmdline(parts) if os.name=="nt" else " ".join(shlex.quote(x) for x in parts)
    return {"hooks":{e:[{"command":command,"timeout":5}] for e in ("on_session_start","pre_llm_call")}}


def hermes_yaml(config):
    lines = ["hooks:"]
    for event,rows in config["hooks"].items():
        lines.append("  "+event+":")
        for row in rows:
            lines.append("    - command: "+json.dumps(row["command"],ensure_ascii=True))
            lines.append("      timeout: 5")
    return ("\n".join(lines)+"\n").encode("utf8")


def openclaw(root,program,binding):
    plugin = SCRIPTS.parent/"bridges"/"openclaw"
    entry = dict(enabled=True, hooks={"allowConversationAccess":True},
                 config=dict(root=str(root), python=program, binding=binding,
                             agentId="main", sessionKey="agent:main:main"))
    return dict(plugins=dict(load=dict(paths=[str(plugin)]),entries={"cfm-local":entry}))


def hermes_event(event):
    # Exclude remote or unattributed sessions and never persist the input.
    extra = event.get("extra")
    kind,session = event.get("hook_event_name"),event.get("session_id")
    profile = event.get("profile")
    if (kind not in ("on_session_start","pre_llm_call") or not isinstance(extra,dict)
            or extra.get("platform") not in ("cli","tui","desktop") or extra.get("parent_session_id")
            or extra.get("is_subagent") or not isinstance(profile,str) or not profile
            or not isinstance(session,str) or not session):
        return {}
    message = extra.get("user_message")
    if not isinstance(message,str):
        message = ""
    return dict(session_id=json.dumps([profile,extra["platform"],session],separators=(",",":")),
                hook_event_name="SessionStart" if kind=="on_session_start" else "UserPromptSubmit",
                cwd=event.get("cwd"),prompt=message)
