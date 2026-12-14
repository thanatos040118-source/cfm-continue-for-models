"""Shared UI / hook state. A workspace has exactly one current task at a time."""
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
import math
import os
import re
import secrets
import sqlite3
import stat
import time

import check
import vac_runtime

DIR = ".verify-and-continue"
HOST_IDS = ("codex", "claude", "antigravity", "dsh", "workbuddy", "hermes", "openclaw")
END = check.FINAL | {"stale"}
ID = re.compile(r"[0-9a-f]{24}")


class PanelError(Exception):
    pass


def safe(path):
    """Do not traverse a linked task folder or a linked state file."""
    if os.path.lexists(str(path)):
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise PanelError("任务目录或记录为链接，请选择实际文件夹")
    return path


def workspace(root):
    path = safe(Path(os.path.abspath(str(root))))
    if not path.is_dir():
        raise PanelError("项目目录不可用")
    return path


def directory(root):
    return safe(workspace(root) / DIR)


def identity(root):
    base = directory(root)
    path = safe(base / "current")
    if not path.exists():
        return ""
    if not path.is_file() or path.stat().st_size > 32:
        raise PanelError("当前任务索引异常")
    value = path.read_text(encoding="ascii").strip()
    if not ID.fullmatch(value):
        raise PanelError("当前任务索引无效")
    return value


def db_path(root, uid):
    if not ID.fullmatch(uid):
        raise PanelError("任务标识无效")
    path = safe(directory(root) / (uid + ".sqlite"))
    for suffix in ("-wal", "-shm", "-journal"):
        safe(Path(str(path) + suffix))
    return path


def open_task(root, uid):
    path = db_path(root, uid)
    if not path.is_file():
        raise PanelError("记录已移走，请先恢复原任务")
    conn = sqlite3.connect(path.as_uri()+"?mode=rw", uri=True, timeout=3)
    conn.execute("PRAGMA trusted_schema=OFF")
    return closing(conn)


def validate(s, root, uid):
    bad = PanelError("任务记录与当前目录不匹配")
    if (not s or s.get("version") not in check.VERSIONS or not check.goal_matches(s,uid,root)
            or type(s.get("enabled")) is not bool or type(s.get("used")) is not int or s["used"]<0
            or s.get("status") not in END | {"ready","running","failed","check_error","interrupted","resting","progress"}
            or s.get("profile","custom") not in ("persistent","economy","custom")
            or not math.isfinite(s["deadline"]) or not math.isfinite(s["started"])):
        raise bad
    if check.rolling(s):
        if (s["limit"] is not None or not math.isfinite(s["anchor"]) or s["minutes"]!=1440
                or s["deadline"]!=s["anchor"]+check.WINDOW):
            raise bad
    elif type(s["limit"]) is not int or not 0<=s["used"]<=s["limit"]:
        raise bad
    return s


def prepare(root):
    base = directory(root)
    base.mkdir(exist_ok=True)
    marker = safe(base/".gitignore")
    if not marker.exists():
        try:
            with marker.open("x",encoding="ascii") as stream:
                stream.write("*\n")
        except FileExistsError:
            safe(marker)
    return base


def index_path(root):
    locker = safe(directory(root)/"panel.sqlite")
    for suffix in ("-wal", "-shm", "-journal"):
        safe(Path(str(locker)+suffix))
    return locker


def registry(root):
    conn = sqlite3.connect(str(index_path(root)), timeout=2)
    conn.execute("PRAGMA trusted_schema=OFF")
    return closing(conn)


def register(root,host,session,workbuddy_generation=""):
    """Only explicit hook configuration enables discovery. No text or raw session id."""
    if host not in HOST_IDS or not isinstance(session,str) or not session:
        raise PanelError("缺少会话标识")
    owner = check.sha((host+"\n"+session).encode())
    prepare(root)
    with registry(root) as db, db:
        if host=="workbuddy" and workbuddy_generation:
            # A replay after a new task starts must not wake it or replace its request.
            # Use the project registry, scoped to this client and session. Store no raw IDs.
            digest = check.sha((owner+"\n"+workbuddy_generation).encode())
            db.execute("CREATE TABLE IF NOT EXISTS workbuddy_requests(digest TEXT PRIMARY KEY)")
            if not db.execute("INSERT OR IGNORE INTO workbuddy_requests VALUES(?)",
                              (digest,)).rowcount:
                return None
        db.execute("CREATE TABLE IF NOT EXISTS peers(owner TEXT PRIMARY KEY, host TEXT, seen INTEGER)")
        now = int(time.time())
        db.execute("INSERT OR REPLACE INTO peers VALUES(?,?,?)",(owner,host,now))
        db.execute("DELETE FROM peers WHERE seen < ?",(now-86400,))
    return owner


def peers(root):
    if not index_path(root).is_file():
        return []
    with registry(root) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='peers'").fetchone():
            return []
        rows = db.execute("SELECT owner, host, seen FROM peers WHERE seen >= ? ORDER BY seen DESC LIMIT 32",
                          (int(time.time())-86400,)).fetchall()
        return [dict(owner=o,host=h,seen=t) for o,h,t in rows
                if re.fullmatch("[0-9a-f]{64}",o) and h in HOST_IDS and type(t) is int]


def selected(root, owner):
    if owner == "":
        return ""
    for item in peers(root):
        if item["owner"]==owner:
            return item["host"]
    raise PanelError("对话已过期，请在目标对话中发一条普通消息并重新选择")


def context(db):
    row = db.execute("SELECT host,owner,received FROM panel_owner WHERE slot=1").fetchone()
    if row and row[0] in HOST_IDS and re.fullmatch("[0-9a-f]{64}",row[1]):
        return row[0],row[1],bool(row[2])
    return "","",False


def info(root):
    root = workspace(root)
    uid = identity(root)
    if not uid:
        return dict(uid="", seq=0, status="new", mode="off", attempts=0, limit=None, profile="persistent", rolling=True,
                    minutes=1440, deadline=None, seconds_left=None, host="",owner="",received=False, terminal=False,
                    phase="new", remaining=None)
    with open_task(root, uid) as db:
        s = validate(check.last(db), root, uid)
        host, owner, received = context(db)
        workbuddy = ""
        if host=="workbuddy" and received:
            # Show what CFM actually knows without exposing a session or request key.
            entry = db.execute("SELECT turn,floor,handled FROM delivery WHERE slot=1").fetchone()
            if entry:
                workbuddy = ("context_only" if not entry[0] else
                             "requested" if entry[2]>entry[1] else "identified")
    # Show the last recorded result. Do not read arbitrary artifact paths just to paint a switch.
    status = check.view(s, recheck=False)
    data = check.summary(status, s)
    data.update(uid=uid, seq=s["seq"], host=host,owner=owner,received=received, terminal=status in END)
    if workbuddy and data["mode"]=="on" and not data["terminal"]:
        data["workbuddy_delivery"] = workbuddy
    return data


def settings(payload):
    profile = payload.get("profile")
    n, mins = payload.get("attempts"),payload.get("minutes")
    if profile is None:
        profile = "persistent" if "attempts" not in payload and "minutes" not in payload else "custom"
    if profile in ("persistent","economy") and n is None and mins is None:
        return profile,None,None
    if (profile!="custom" or type(n) is not int or type(mins) is not int or
            not 1<=n<=999 or not 1<=mins<=1440):
        raise PanelError("自定义范围为 1 至 999 次、1 至 1440 分钟，均为整数")
    return profile,n,mins


def read_options(db=None):
    default = dict(profile="persistent",attempts=None,minutes=None,owner="",rev=0)
    if db is None or not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='options'").fetchone():
        return default
    row = db.execute("SELECT profile,attempts,minutes,owner,rev FROM options WHERE slot=1").fetchone()
    if not row:
        return default
    result = dict(zip(("profile","attempts","minutes","owner","rev"),row))
    settings(result)
    if (result["owner"] and not re.fullmatch("[0-9a-f]{64}",result["owner"])) or type(result["rev"]) is not int:
        raise PanelError("项目设置异常")
    return result


def preferences(root):
    if not index_path(root).is_file():
        return read_options()
    with registry(root) as db:
        return read_options(db)


def remember(root,expected,payload):
    profile,n,mins = settings(payload)
    owner = payload.get("owner","")
    selected(root,owner)
    prepare(root)
    with registry(root) as db,db:
        db.execute("BEGIN IMMEDIATE")
        now = info(root)
        rev = read_options(db)["rev"]
        if (expected!=(now["uid"],now["seq"]) or (now["uid"] and not now["terminal"])
                or type(payload.get("rev")) is not int or payload["rev"]!=rev):
            raise PanelError("项目设置已变更，请重新打开高级设置")
        db.execute("CREATE TABLE IF NOT EXISTS options(slot INTEGER PRIMARY KEY,profile TEXT,"
                   "attempts INTEGER,minutes INTEGER,owner TEXT,rev INTEGER)")
        db.execute("INSERT OR REPLACE INTO options VALUES(1,?,?,?,?,?)",(profile,n,mins,owner,rev+1))


def create(root, previous, payload):
    profile,attempts,minutes = settings(payload)
    owner = payload.get("owner","")
    host = selected(root,owner)
    base = prepare(root)
    with registry(root) as lock, lock:
        lock.execute("BEGIN IMMEDIATE")
        if "rev" in payload:
            opts = read_options(lock)
            if (payload["rev"]!=opts["rev"] or (profile,attempts,minutes)!=settings(opts)
                    or owner!=opts["owner"]):
                raise PanelError("新任务设置已变更，请重新确认")
        now = info(root)
        if previous != (now["uid"], now["seq"]) or (now["uid"] and not now["terminal"]):
            raise PanelError("任务已变更，请刷新后再试")
        uid = secrets.token_hex(12)
        path = db_path(root, uid)
        with path.open("xb"):
            pass
        with open_task(root,uid) as db:
            db.execute("CREATE TABLE events(seq INTEGER PRIMARY KEY, body TEXT NOT NULL)")
            db.execute("CREATE TABLE panel_owner(slot INTEGER PRIMARY KEY, host TEXT, owner TEXT, received INTEGER)")
            if host:
                db.execute("INSERT INTO panel_owner VALUES(1,?,?,0)", (host,owner))
            args = SimpleNamespace(action="on",goal=uid,preset=None,profile=profile,minutes=minutes,attempts=attempts)
            check.control(db, None, args, root=root, notify=respond)
        tmp = safe(base / (uid + ".tmp"))
        with tmp.open("x",encoding="ascii") as out:
            out.write(uid)
        os.replace(str(tmp), str(safe(base/"current")))


def respond(state, code, s=None):
    if code:
        messages = {"below_used_attempts":"次数不能少于已经使用的次数",
                    "budget_reached":"次数已用完，可调整总次数",
                    "running":"本次检查仍在收尾，请稍后再试",
                    "contract_changed":"项目或任务已改变",
                    "expired":"任务已到期，请新建任务"}
        raise PanelError(messages.get(state,"当前状态不允许这项操作"))
    return state


def change(root, payload):
    root = workspace(root)
    op = payload.get("action")
    current = info(root)
    expected = payload.get("uid"), payload.get("seq")
    stopping = op in ("off","cancel")
    if (type(expected[1]) is not int or expected[0] != current["uid"]
            or (not stopping and expected[1] != current["seq"])):
        raise PanelError("另一处已更新任务，请确认最新状态")
    if op=="remember":
        remember(root,expected,payload)
    elif op=="start":
        create(root, expected, payload)
    elif op in ("on","off","cancel","set","wake","recover") and current["uid"] and (stopping or not current["terminal"]):
        uid = current["uid"]
        profile,n,minutes = settings(payload) if op=="set" else (None,None,None)
        with open_task(root, uid) as db:
            db.execute("BEGIN IMMEDIATE")
            s = validate(check.last(db),root,uid)
            # Re-read under the write lock. Keep the stop button effective even
            # when the checker finished since the last browser poll.
            progress_only = stopping and s.get("control_seq", s["seq"]) <= expected[1] < s["seq"]
            if identity(root) != uid or (s["seq"] != expected[1] and not progress_only):
                raise PanelError("另一处已更新任务，请确认最新状态")
            if stopping and check.view(s,recheck=False) in END:
                db.rollback()
                return info(root)
            if op=="wake":
                if not vac_runtime.release(s,payload.get("ticket"),"operator",time.time()):
                    raise PanelError("等待已改变或任务已关闭")
                check.save(db,s)
                return info(root)
            effective_n, effective_m = (2,5) if profile=="economy" else (n,minutes)
            if op=="set" and effective_n is not None and (effective_n < s["used"]
                    or s["started"]+effective_m*60 <= time.time()):
                raise PanelError("上限不能低于已用次数，时长必须大于已经过去的时间")
            if op in ("on","set") and "owner" in payload and payload["owner"] != current["owner"]:
                if current["owner"] or s["used"] or s["status"]!="ready":
                    raise PanelError("任务已绑定。如需更换对话，请先结束任务，再新建任务")
                if current["mode"] != "off" or s["status"] == "running":
                    raise PanelError("请先关闭当前任务并等待本次检查结束")
                host = selected(root,payload["owner"])
                db.execute("DELETE FROM panel_owner")
                if host:
                    db.execute("INSERT INTO panel_owner VALUES(1,?,?,0)", (host,payload["owner"]))
                # Commit the target in the same transaction as the control.
                s["enabled"] = False
            if op in ("on","set") and (op=="set" or not s["enabled"]):
                db.execute("UPDATE panel_owner SET received=0 WHERE slot=1")
            args = SimpleNamespace(action=op,goal=uid,preset=None,profile=profile,minutes=minutes,attempts=n,
                                   seq=expected[1],confirmed_stopped=payload.get("confirmedStopped"))
            check.control(db, s, args, root=root, notify=respond)
    else:
        raise PanelError("请先选择一个可用任务")
    return info(root)


def claim(root,uid,host,session,kind="input",turn="",active=False):
    """Deliver only to the selected top-level session. One nudge per new piece of evidence."""
    if host not in HOST_IDS or not isinstance(session,str) or not session or not isinstance(turn,str):
        return None
    owner = check.sha((host+"\n"+session).encode())
    turn_hash = check.sha(turn.encode()) if turn else ""
    with open_task(workspace(root),uid) as db,db:
        db.execute("BEGIN IMMEDIATE")
        if identity(root)!=uid:
            return None
        s = validate(check.last(db),root,uid)
        who,prior,received = context(db)
        if who!=host or prior!=owner:
            return None
        if kind=="restore":
            # Deliver context to an existing binding without re-arming or waking it.
            return check.summary(check.view(s,recheck=False),s) if received else None
        db.execute("CREATE TABLE IF NOT EXISTS delivery(slot INTEGER PRIMARY KEY,turn TEXT,"
                   "floor INTEGER,handled INTEGER,nudges INTEGER)")
        entry = db.execute("SELECT turn,floor,handled,nudges FROM delivery WHERE slot=1").fetchone()
        result = check.summary(check.view(s,recheck=False),s)
        if kind in ("stop","interrupt"):
            if not entry or (host in ("codex","dsh","openclaw") and entry[0] and entry[0]!=turn_hash):
                return None
            # WorkBuddy's optional generation_id is the only request key we trust.
            # Allow at most one Stop reply per delivered request, even on duplicates.
            if host=="workbuddy" and (not turn_hash or entry[0]!=turn_hash or active
                                       or entry[2]>entry[1]):
                return None
            if kind=="interrupt":
                if result["mode"]=="on":
                    s.update(enabled=False,control_seq=s["seq"]+1,follow=None,hold="interrupt",
                             wait_epoch=s.get("wait_epoch",0)+1)
                    check.save(db,s)
                return None
            if not received:
                return None
            signal = s.get("follow")
            stamp = s.get("follow_id",0)
            if (result["mode"]!="on" or signal not in ("failure","stage","progress")
                    or result["status"] not in ("failed","progress")
                    or stamp<=max(entry[1],entry[2]) or (active and entry[2]<=entry[1])
                    or (s["limit"] is not None and entry[3]>=s["limit"])):
                return None
            unverified = signal in ("failure","progress")
            if unverified and s.get("unverified_nudges",0)>=check.UNVERIFIED_FOLLOW_LIMIT:
                s.update(enabled=False,control_seq=s["seq"]+1,hold="unverified",follow=None)
                check.save(db,s)
                return None
            db.execute("UPDATE delivery SET handled=?,nudges=nudges+1 WHERE slot=1",(stamp,))
            if unverified:
                s["unverified_nudges"] = s.get("unverified_nudges",0)+1
            if check.refresh(s) or unverified:
                check.save(db,s)
                result = check.summary(check.view(s,recheck=False),s)
            result["follow"] = signal
            return result
        context_only = host=="workbuddy" and not turn_hash
        if kind=="pause" and result["mode"]=="on":
            db.execute("UPDATE panel_owner SET received=0 WHERE slot=1")
            if context_only:
                # Disarm the prior Stop, but a replayable message cannot change the switch.
                return result
            s.update(enabled=False,control_seq=s["seq"]+1,follow=None,hold="user",
                     wait_epoch=s.get("wait_epoch",0)+1)
            check.save(db,s)
            return check.summary("off",s)
        if result["mode"]=="off":
            if not received:
                return None
            db.execute("UPDATE panel_owner SET received=0 WHERE slot=1")
            return result
        changed = False
        if s["status"]=="resting" and host!="antigravity" and not context_only:
            changed = vac_runtime.release(s,s["pending"]["ticket"],"input",time.time())
        # Do not race a live checker. A PreInvocation can repeat for every tool.
        if s["status"] not in ("running","resting") and not context_only:
            changed = check.refresh(s) or changed
        if host=="antigravity" and received and not changed:
            if entry and kind=="new_request":
                db.execute("UPDATE delivery SET floor=? WHERE slot=1",(s["seq"],))
            return None
        if not entry:
            db.execute("INSERT INTO delivery VALUES(1,?,?,0,0)",(turn_hash,s["seq"]))
        elif host!="antigravity" or not received:
            db.execute("UPDATE delivery SET turn=?,floor=? WHERE slot=1",(turn_hash,s["seq"]))
        if not received:
            db.execute("UPDATE panel_owner SET received=1 WHERE slot=1")
        if changed:
            check.save(db,s)
        return check.summary(check.view(s,recheck=False),s)
