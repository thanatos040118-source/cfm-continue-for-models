"""Local task controls, durable waits and verification. No provider, shell or stored commands."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).absolute().parent))
if __name__ == "__main__":
    sys.modules["check"] = sys.modules[__name__]
from vac_policy import WINDOW, REFRESH, renew_at, indexed, index_proof

VERSIONS = (3, 4)
FAILURE_BRAKE = 6
UNVERIFIED_FOLLOW_LIMIT = 3
PRESETS = {"light": (2, 5), "standard": (3, 15), "deep": (6, 30)}
FINAL = {"reported", "passed", "cancelled", "expired", "changed_during_test"}


def pack(data):
    return json.dumps(data, sort_keys=True, ensure_ascii=False, allow_nan=False)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def path_key(value):
    # A POSIX host may be using a case-insensitive volume (macOS or a WSL mount).
    # Require actual file identity before accepting an alternate spelling.
    literal = str(Path(value).absolute())
    normalized = os.path.normcase(literal).lower()
    if normalized != literal:
        try:
            if os.path.samefile(literal,normalized):
                return normalized
        except OSError:
            pass
        # A case-sensitive ancestor can prevent lowercasing the entire path.
        parent, name = os.path.split(literal)
        leaf = os.path.join(parent,name.lower())
        if leaf != literal and leaf != normalized:
            try:
                if os.path.samefile(literal,leaf):
                    return leaf
            except OSError:
                pass
    return literal


def hashes(paths, previous=None):
    result = {}
    known = {path_key(p):p for p in (previous or {})}
    for value in paths:
        path = Path(value)
        if path.is_symlink() or not path.is_file():
            raise ValueError("tracked files must be regular files")
        h = hashlib.sha256()
        with path.open("rb") as f:
            for block in iter(lambda: f.read(65536), b""):
                h.update(block)
        name = known.get(path_key(path),str(path.absolute()))
        if name in result:
            raise ValueError("duplicate tracked file")
        result[name] = h.hexdigest()
    return result


def save(db, s, marker=None):
    # UNIQUE seq rejects stale writes, e.g. a result racing a user cancellation.
    s["seq"] += 1
    with db:
        db.execute("INSERT INTO events(seq,body) VALUES(?,?)", (s["seq"], pack(s)))
        index_proof(db,marker,s["seq"])


def last(db):
    row = db.execute("SELECT body FROM events ORDER BY seq DESC LIMIT 1").fetchone()
    return json.loads(row[0]) if row else None


def rolling(s):
    return s.get("profile") == "persistent"


def remaining(s):
    return None if s["limit"] is None else max(0, s["limit"]-s["used"])


def open_window(s, now):
    # The rolling window is guidance for a live task, not a hard timeout
    # on a dormant browser. A paused task never renews while paused.
    return (now < s["deadline"] or (rolling(s) and s["enabled"] and s["status"] not in FINAL))


def refresh(s, now=None):
    """Called only for work, selected input and a qualified wake. Reads are passive."""
    if not rolling(s) or not s["enabled"] or s["status"] in FINAL:
        return False
    anchor = s["anchor"]
    next_anchor = renew_at(anchor, time.time() if now is None else now)
    if next_anchor == anchor:
        return False
    s.update(anchor=next_anchor, deadline=next_anchor+WINDOW, renewals=s.get("renewals",0)+1)
    return True


def worker_alive(pid):
    """Advisory only. Never kill a worker or infer that its descendants have stopped."""
    if type(pid) is not int or pid<=0 or pid>0x7fffffff:
        return None
    if os.name=="nt":
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL("kernel32",use_last_error=True)
        kernel.OpenProcess.argtypes = (wintypes.DWORD,wintypes.BOOL,wintypes.DWORD)
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE,wintypes.DWORD)
        kernel.WaitForSingleObject.restype = wintypes.DWORD
        kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
        handle = kernel.OpenProcess(0x00100000,False,pid)  # SYNCHRONIZE only
        if not handle:
            return False if ctypes.get_last_error()==87 else None
        try:
            result = kernel.WaitForSingleObject(handle,0)
            return {0:False,0x102:True}.get(result)
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid,0)  # POSIX existence check, no signal delivered
        return True
    except ProcessLookupError:
        return False
    except OSError:
        return None


def summary(status, s=None):
    info = dict(mode="off",status=status)
    if not s:
        return info
    now = time.time()
    active = (s["enabled"] and s["status"] not in FINAL and open_window(s,now)
              and (remaining(s) != 0 or s["status"] == "running"))
    pending = s.get("pending") or {}
    info.update(seq=s["seq"],mode="on" if active else "off", attempts=s["used"], limit=s["limit"],
                remaining=remaining(s), started=s["started"], deadline=s["deadline"],
                seconds_left=max(0,int(s["deadline"]-now)), minutes=s["minutes"],
                revision=s["revision"], phase=s["status"],profile=s.get("profile","custom"),
                rolling=rolling(s), renewals=s.get("renewals",0),
                refresh_after=s["anchor"]+REFRESH if rolling(s) else None,
                wake_at=pending.get("due"),ticket=pending.get("ticket"),
                wake_reason=s.get("wake_reason"),stages=len(s.get("steps",{})),
                progress=s.get("progress",0),hold=s.get("hold"))
    info.update(consecutive_failures=s.get("consecutive_failures",0),
                unverified_nudges=s.get("unverified_nudges",0))
    if s["status"]=="running":
        info.update(worker_pid=s.get("worker_pid"),check_started=s.get("check_started"),
                    worker_alive=worker_alive(s.get("worker_pid")))
    if "exit_code" in s:
        info["exit_code"] = s["exit_code"]
    return info


def report(status, code, s=None):
    print(pack(summary(status,s)),flush=True)
    return code


def intact(record):
    try:
        return hashes(record["files"]) == record["files"] and hashes(record["guards"]) == record["guards"]
    except (ValueError,OSError):
        return False


def view(s, recheck=True):
    if recheck and s["status"] == "passed":
        if not intact(s) or not all(intact(x) for x in s.get("steps",{}).values()):
            return "stale"
    if s["status"] in FINAL:
        return s["status"]
    if not open_window(s,time.time()):
        return "expired"
    if not s["enabled"]:
        return "off"
    if s["status"] != "running" and remaining(s) == 0:
        return "budget_reached"
    return s["status"]


def budget(args, current):
    profile = getattr(args,"profile",None)
    preset, n, mins = args.preset, args.attempts, args.minutes
    if profile and preset:
        raise ValueError("use one preset or profile")
    if profile in ("persistent","economy"):
        if n is not None or mins is not None:
            raise ValueError("select custom to set totals")
        if profile == "persistent":
            return profile,None,WINDOW//60
        return profile,2,5
    if not profile and not preset and n is None and mins is None:
        if current:
            return current.get("profile","custom"),current["limit"],current["minutes"]
        return "persistent",None,WINDOW//60
    if profile == "custom" and (n is None or mins is None):
        raise ValueError("custom requires both totals")
    base = PRESETS["standard"]
    if current and not rolling(current):
        base = current["limit"],current["minutes"]
    default_n, default_m = PRESETS[preset] if preset else base
    if n is None:
        n = default_n
    if mins is None:
        mins = default_m
    if (type(n) is not int or n < 1 or type(mins) not in (float,int)
            or mins <= 0 or not math.isfinite(mins*60)):
        raise ValueError("positive finite limits required")
    return "custom",n,mins


def control(db, s, args, root=None, notify=report):
    action = args.action
    tuning = action in ("on","set") and any(
        getattr(args,k,None) is not None for k in ("profile","preset","attempts","minutes"))
    if not s:
        if action != "on":
            return notify("off",0 if action=="off" else 2)
        profile,n,mins = budget(args,None)
        now = time.time()
        s = dict(version=4,seq=0,control_seq=1,started=now,anchor=now,deadline=now+mins*60,
                 profile=profile,minutes=mins,limit=n,used=0,enabled=True,status="ready",
                 goal=sha(pack([path_key(root or Path.cwd()),args.goal]).encode()),
                 revision=None,signature=None,renewals=0)
        save(db,s)
        return notify("ready",0,s)
    if s.get("version") not in VERSIONS:
        return notify("incompatible_checkpoint",2)
    state = view(s,recheck=root is None)
    if action == "status":
        return notify(state,0 if state=="passed" else 2,s)
    if state in FINAL or state=="stale":
        return notify(state,0 if action=="off" else 2,s)
    if action == "cancel":
        s.update(enabled=False,status="cancelled",pending=None,follow=None)
    elif action == "off":
        if not s["enabled"]:
            return notify("off",0,s)
        s.update(enabled=False,follow=None,wait_epoch=s.get("wait_epoch",0)+1)
    elif action=="recover":
        if (s["status"]!="running" or s["enabled"] or args.seq!=s["seq"] or
                args.confirmed_stopped is not True or
                not goal_matches(s,args.goal,root)):
            return notify("recovery_refused",2,s)
        # The operator has reconciled the old worker. Resume is a separate action.
        s.update(status="interrupted",follow=None,hold="interrupted")
    elif s["status"]=="running":
        return notify("running",2,s)
    elif action=="on":
        if not goal_matches(s,args.goal,root):
            return notify("contract_changed",2,s)
        if tuning and budget(args,s) != (s.get("profile","custom"),s["limit"],s["minutes"]):
            return notify("use_set",2,s)
        if remaining(s)==0:
            return notify("budget_reached",2,s)
        if s["enabled"]:
            return notify(state,0,s)
        s.update(enabled=True,hold=None,follow=None,consecutive_failures=0,unverified_nudges=0)
    elif action=="set":
        if not tuning:
            return notify("limits_required",2,s)
        profile,n,mins = budget(args,s)
        if n is not None and n < s["used"]:
            return notify("below_used_attempts",2,s)
        if state=="budget_reached":
            s["enabled"] = False
        if profile=="persistent":
            # An explicit change to rolling preserves the task start and all charges.
            if not rolling(s):
                s["anchor"] = s["started"]
            s["deadline"] = s["anchor"]+WINDOW
            s["version"] = 4
        else:
            s["deadline"] = s["started"]+mins*60
        s.update(profile=profile,limit=n,minutes=mins)
        if not open_window(s,time.time()):
            s.update(status="expired",enabled=False,pending=None,follow=None)
    else:
        raise ValueError("unknown control")
    s["control_seq"] = s["seq"]+1
    save(db,s)
    return notify(view(s,recheck=root is None),0,s)


def goal_matches(s, goal, root=None):
    root = root or Path.cwd()
    choices = {path_key(root),str(root)}
    if os.name=="nt":
        choices.add(os.path.realpath(root))  # existing checkpoints used the literal spelling
    return any(s.get("goal")==sha(pack([folder,goal]).encode()) for folder in choices)


def check(db,s,args,command):
    if not s:
        return report("off",2)
    if s.get("version") not in VERSIONS:
        return report("incompatible_checkpoint",2)
    state = view(s)
    if state not in ("ready","progress","failed","check_error","interrupted","passed"):
        return report(state,2,s)
    if not goal_matches(s,args.goal):
        return report("contract_changed",2,s)
    stage = getattr(args,"stage",None)
    if stage is not None and not re.fullmatch("[A-Za-z0-9._-]{1,64}",stage):
        raise ValueError("bad checkpoint name")
    steps = s.get("steps",{})
    if stage is None and any(not x["passed"] or not intact(x) for x in steps.values()):
        return report("recheck_stage",2,s)
    if (state in ("failed","interrupted","check_error") and stage!=s.get("last_step")
            and (not stage or stage not in steps)):
        return report("finish_current_stage",2,s)
    record = steps.get(stage,{}) if stage else s
    files = hashes(args.track,record.get("files"))
    fixed = hashes(args.guard,record.get("guards"))
    paths = [args.state]+[Path(p) for p in list(files)+list(fixed)]
    stats = [(p.stat().st_dev,p.stat().st_ino) for p in paths]
    if len(stats)!=len(set(stats)):
        raise ValueError("state, artifacts and guards must be separate")
    sig = sha(pack([command,sorted(files),fixed]).encode())
    revision = sha(pack(files).encode())
    if record.get("signature") is not None and record["signature"]!=sig:
        # A fix can legitimately touch an additional source file. Keep every
        # previously bound file, the exact argv and the original guard digests.
        old = record.get("files",{})
        previous = sha(pack([command,sorted(old),fixed]).encode())
        if (state=="passed" or record.get("passed") or not set(old)<set(files) or
                record["signature"]!=previous):
            return report("contract_changed",2,s)
    if state=="passed":
        return report("passed" if not stage else "task_finished",0 if not stage else 2,s)
    proof = sha(pack([stage,sig,revision]).encode())
    if stage and record.get("passed") and record.get("revision")==revision:
        return report("stage_passed",0,s)
    if ((record.get("revision")==revision and state not in ("interrupted","check_error"))
            or proof in s.get("failed_keys",[]) or indexed(db,"failed",proof)):
        if s.get("follow"):
            s["follow"] = None
            save(db,s)
        return report("unchanged_failure",2,s)
    refresh(s)
    data = dict(revision=revision,files=files,guards=fixed,signature=sig)
    if stage:
        s.setdefault("steps",{})[stage] = dict(data,passed=False)
    else:
        s.update(data)
    s.update(status="running",last_step=stage,used=s["used"]+1,follow=None,
             worker_pid=os.getpid(),check_started=time.time())
    s.pop("exit_code",None)
    save(db,s)
    try:
        seconds = s["deadline"]-time.time()
        if seconds<=0:
            raise subprocess.TimeoutExpired(command,0)
        if last(db)["seq"]==s["seq"]:
            s["exit_code"] = subprocess.run(command,timeout=seconds,shell=False).returncode
            s["status"] = "passed" if s["exit_code"]==0 else "failed"
        if not intact(data) or (not stage and not all(intact(x) for x in steps.values())):
            s["status"] = "changed_during_test"
    except subprocess.TimeoutExpired:
        s["status"] = "expired"
    except (OSError,ValueError):
        s["status"] = "check_error"
    if time.time()>=s["deadline"]:
        s["status"] = "expired"
    db.execute("BEGIN IMMEDIATE")
    newer = last(db)
    if newer["seq"]!=s["seq"]:
        if newer["status"]=="running" and not newer["enabled"]:
            newer["status"] = "interrupted"
            save(db,newer)
        return report(view(newer),2,newer)
    s.pop("worker_pid",None)
    s.pop("check_started",None)
    marker = None
    if s["status"]=="failed":
        marker = ("failed",proof)
        s.update(follow="failure",follow_id=s["seq"]+1,
                 consecutive_failures=s.get("consecutive_failures",0)+1)
        if rolling(s) and s["consecutive_failures"]>=FAILURE_BRAKE:
            s.update(enabled=False,hold="repeated_failure",follow=None,control_seq=s["seq"]+1)
    if s["status"]=="passed":
        s.update(consecutive_failures=0,unverified_nudges=0)
    if stage and s["status"]=="passed":
        s["steps"][stage]["passed"] = True
        s.update(status="progress",progress=s.get("progress",0)+1,follow="stage",follow_id=s["seq"]+1)
    save(db,s,marker)
    if stage and s["status"]=="progress":
        return report("stage_passed",0,s)
    return report(s["status"],0 if s["status"]=="passed" else 1,s)


EXTRA = ("wait","wake","progress","finish","hold")


def run(args,command):
    path = args.state.absolute()
    if path.is_symlink() or (hasattr(args,"goal") and not args.goal.strip()):
        raise ValueError("bad path or goal")
    if bool(command) != (args.action == "check"):
        raise ValueError("supply a command only for check")
    if args.action!="on" and not path.is_file():
        return report("off",0 if args.action=="off" else 2)
    if args.action=="on":
        budget(args,None)
    fresh = not path.exists()
    if not fresh and path.stat().st_size==0:
        raise ValueError("empty file")
    db = sqlite3.connect(str(path),timeout=3)
    try:
        db.execute("PRAGMA trusted_schema=OFF")
        if fresh:
            with db:
                db.execute("CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY, body TEXT NOT NULL)")
        if args.action not in ("status","check"):
            db.execute("BEGIN IMMEDIATE")
        s = last(db)
        if args.action=="check":
            return check(db,s,args,command)
        if args.action in EXTRA:
            from vac_runtime import dispatch
            return dispatch(db,s,args)
        return control(db,s,args)
    finally:
        db.close()


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    sub = cli.add_subparsers(dest="action",required=True)
    for action in ("on","set","off","status","cancel","recover","check")+EXTRA:
        p = sub.add_parser(action,allow_abbrev=False)
        p.add_argument("--state",type=Path,required=True)
        if action=="recover":
            p.add_argument("--seq",type=int,required=True)
            p.add_argument("--confirmed-stopped",action="store_true",required=True)
        if action in ("on","check","recover")+EXTRA:
            p.add_argument("--goal",required=True)
        if action in ("on","set"):
            p.add_argument("--profile",choices=["persistent","economy","custom"])
            p.add_argument("--preset",choices=sorted(PRESETS))
            p.add_argument("--minutes",type=float)
            p.add_argument("--attempts",type=int)
        if action in ("progress","finish"):
            source = p.add_mutually_exclusive_group(required=True)
            source.add_argument("--track",action="append")
            source.add_argument("--receipt")
        if action=="check":
            p.add_argument("--track",action="append",required=True)
            p.add_argument("--guard",action="append",default=[])
            p.add_argument("--stage")
        if action=="wait":
            p.add_argument("--seconds",type=float)
            p.add_argument("--detach",action="store_true")
        if action=="wake":
            p.add_argument("--ticket",required=True)
    argv = sys.argv[1:]
    pos = argv.index("--") if "--" in argv else len(argv)
    args = cli.parse_args(argv[:pos])
    try:
        return run(args,argv[pos+1:])
    except sqlite3.IntegrityError:
        return report("newer_checkpoint",2)
    except (ValueError,KeyError,TypeError,OSError,sqlite3.Error,OverflowError):
        return report("invalid_input_or_checkpoint",2)


if __name__ == "__main__":
    sys.exit(main())
