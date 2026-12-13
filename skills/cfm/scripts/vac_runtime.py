"""Cooperative, resumable waits and progress records. No model call or background service."""
import os
import re
import secrets
import time

import check
from vac_policy import MAX_SLEEP


def park(s,seconds,now):
    if type(seconds) not in (int,float) or not .001 <= seconds <= MAX_SLEEP:
        raise ValueError("one wait must be 1ms to 12h")
    if s["status"] not in ("ready","progress","failed") or check.summary(check.view(s),s)["mode"]!="on":
        raise ValueError("not ready to wait")
    check.refresh(s,now)
    pending = dict(ticket=secrets.token_hex(16),due=min(now+seconds,s["deadline"]),
                   previous=s["status"],started=now)
    s.update(status="resting",pending=pending,wake_reason=None,follow=None)
    return pending["ticket"]


def release(s,ticket,reason,now):
    pending = s.get("pending") or {}
    if (s.get("status")!="resting" or not s["enabled"] or not ticket or
            pending.get("ticket")!=ticket or not check.open_window(s,now)):
        return False
    if reason=="timer" and now<pending["due"]:
        return False
    check.refresh(s,now)
    s.update(status=pending["previous"],pending=None,last_ticket=ticket,
             wake_reason=reason,follow=None)
    return True


def listen(db,ticket,epoch):
    """A foreground tool call sleeps locally. Do not hold a lock while sleeping."""
    db.rollback()
    while True:
        s = check.last(db)
        state = check.view(s,recheck=False)
        if s.get("wait_epoch",0)!=epoch:
            return check.report("wait_interrupted",2,s)
        if state!="resting" or (s.get("pending") or {}).get("ticket")!=ticket:
            if s.get("last_ticket")==ticket and state in ("ready","failed","progress"):
                # Multiple processes can be rejoining after an uncertain disconnect.
                # Consume the current result under a write lock, once per ticket.
                db.execute("BEGIN IMMEDIATE")
                s = check.last(db)
                state = check.view(s,recheck=False)
                if (s.get("wait_epoch",0)!=epoch or s.get("last_ticket")!=ticket or
                        s.get("delivered_ticket")==ticket or state not in ("ready","failed","progress")):
                    db.rollback()
                    return check.report("wait_interrupted",2,s)
                s["delivered_ticket"] = ticket
                check.save(db,s)
                return check.report("awakened",0,s)
            return check.report(state,2,s)
        delay = min(s["pending"]["due"],s["deadline"])-time.time()
        if delay>0:
            time.sleep(min(.5,delay))
            continue
        db.execute("BEGIN IMMEDIATE")
        s = check.last(db)
        if s.get("wait_epoch",0)==epoch and release(s,ticket,"timer",time.time()):
            s["delivered_ticket"] = ticket
            check.save(db,s)
            return check.report("awakened",0,s)
        db.rollback()


def dispatch(db,s,args):
    if not s or s.get("version") not in check.VERSIONS or not check.goal_matches(s,args.goal):
        return check.report("contract_changed",2)
    state = check.view(s)
    if state not in ("ready","failed","progress","resting","check_error","interrupted"):
        return check.report(state,2,s)
    if args.action=="hold":
        s.update(enabled=False,hold="needs_input",control_seq=s["seq"]+1,follow=None,wait_epoch=s.get("wait_epoch",0)+1)
        check.save(db,s)
        return check.report("off",0,s)
    if args.action=="wake":
        if release(s,args.ticket,"event",time.time()):
            check.save(db,s)
            return check.report("awakened",0,s)
        return check.report("unmatched_event",2,s)
    if args.action=="wait":
        if state=="resting":
            if args.seconds is not None:
                return check.report("already_waiting",2,s)
            ticket = s["pending"]["ticket"]
        else:
            ticket = park(s,args.seconds,time.time())
            check.save(db,s)
        if args.detach:
            return check.report("resting",0,s)
        return listen(db,ticket,s.get("wait_epoch",0))
    if state not in ("ready","progress") or any(not item["passed"] for item in s.get("steps",{}).values()):
        return check.report(state,2,s)
    if args.track and any(os.path.samefile(p,args.state) for p in args.track):
        raise ValueError("do not use task state as evidence")
    if args.action=="finish" and (s["used"] or s.get("steps")):
        return check.report("final_check_required",2,s)
    if args.track:
        files = check.hashes(args.track)
        stamp = check.sha(check.pack(files).encode())
    else:
        # A reference is a manual claim, never a stand-in for test results.
        if not isinstance(args.receipt,str) or not re.fullmatch("[A-Za-z0-9][A-Za-z0-9._:-]{0,127}",args.receipt):
            raise ValueError("use a non-secret external receipt ID")
        stamp = check.sha(("receipt:"+args.receipt).encode("ascii"))
    if args.action=="finish":
        # An artifact handoff is not an independent pass.
        s.update(enabled=False,status="reported",delivery=stamp,follow=None)
        check.save(db,s)
        return check.report("reported",0,s)
    if stamp in s.get("milestones",[]) or check.indexed(db,"progress",stamp):
        if s.get("follow"):
            s["follow"] = None
            check.save(db,s)
        return check.report("no_progress",2,s)
    check.refresh(s)
    s.update(status="progress",progress=s.get("progress",0)+1,follow="progress",follow_id=s["seq"]+1)
    check.save(db,s,("progress",stamp))
    return check.report("progress",0,s)
