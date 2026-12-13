"""Durable, one-task-per-file host for a proposal-only agent. Python 3.9+, stdlib."""
import hashlib
import json
import sqlite3
import sys
import time
import uuid
from contextlib import closing
from pathlib import Path

from .vac_policy import WINDOW, REFRESH, MAX_SLEEP, renew_at, indexed, index_proof


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(encode(value).encode("utf8")).hexdigest()


def detached(value):
    return json.loads(encode(value))


class Conflict(Exception):
    """Another caller already advanced this snapshot."""


def _requirements(items):
    if (not isinstance(items, (list, tuple)) or not items or
            not all(type(x) is str and x.strip() for x in items) or len(set(items)) != len(items)):
        raise ValueError("unique, non-empty check names required")
    return list(items)


def _duration(value):
    return type(value) in (float, int) and 0 < value <= sys.float_info.max


def _window_deadline(s):
    end = s["anchor"] + WINDOW
    return end if s["hard_deadline"] is None else min(end, s["hard_deadline"])


def _hard_stop(s, now):
    end = s.get("hard_deadline", s["deadline"])
    return end is not None and now >= end


def _refresh(s, now):
    # Only used inside the next work reservation or on receipt of a pending job.
    # The change commits in the same CAS as that work. Reads never write a tick.
    if s.get("persistent"):
        s["anchor"] = renew_at(s["anchor"], now, REFRESH)
        s["deadline"] = _window_deadline(s)


class Task:
    """Trusted host owns task, clock, adapters and database. Agent only returns JSON."""

    def __init__(self, path, clock=time.time):
        self.path = Path(path).absolute()
        self.clock = clock

    def create(self, goal, checks, seconds=180, calls=4):
        """Create a finite task with the original fixed totals."""
        return self._create(goal, checks, seconds, calls, persistent=False)

    def create_persistent(self, goal, checks, *, seconds=None, calls=None, stall_limit=3):
        """Opt in to rolling work. Optional totals are hard caps from first creation."""
        if type(stall_limit) is not int or stall_limit < 2:
            raise ValueError("stall_limit must be an integer >= 2")
        return self._create(goal, checks, seconds, calls, persistent=True,
                            stall_limit=stall_limit)

    def _create(self, goal, checks, seconds, calls, *, persistent, stall_limit=None):
        if (not isinstance(goal, str) or not goal.strip()
                or ((calls is not None or not persistent) and
                    (type(calls) is not int or calls < 1))
                or ((seconds is not None or not persistent) and not _duration(seconds))):
            raise ValueError("invalid goal or budget")
        checks = _requirements(checks)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(str(self.path))) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS log (seq INTEGER PRIMARY KEY, snapshot TEXT NOT NULL)")
        start = self.clock()
        s = dict(started=start, run=uuid.uuid4().hex, seq=0, goal=goal, checks=checks, revision=1,
                 deadline=None if seconds is None else start+seconds,
                 remaining=calls, calls=0, tried=[],
                 candidate=None, operation=None, feedback={}, receipt=None, wake=None)
        if persistent:
            s.update(persistent=True, anchor=start, hard_deadline=s["deadline"],
                     stall_limit=stall_limit, failures=[], stalled=0)
            s["deadline"] = _window_deadline(s)
        return self._save(s, "ready", "created")

    def history(self):
        if not self.path.is_file():
            raise FileNotFoundError(self.path)
        with closing(sqlite3.connect(str(self.path))) as db:
            return [json.loads(r[0]) for r in db.execute("SELECT snapshot FROM log ORDER BY seq")]

    def read(self):
        if not self.path.is_file():
            raise FileNotFoundError(self.path)
        with closing(sqlite3.connect(str(self.path))) as db:
            r = db.execute("SELECT snapshot FROM log ORDER BY seq DESC LIMIT 1").fetchone()
            if r is None:
                raise ValueError("empty checkpoint")
            return json.loads(r[0])

    def _seen(self, s, field, value):
        if value in s.get(field,()):
            return True
        if not s.get("persistent"):
            return False
        with closing(sqlite3.connect(str(self.path))) as db:
            return indexed(db, self._scope(s, field), value)

    @staticmethod
    def _scope(s, field):
        revision = 0 if field=="continuation_keys" else s["revision"]
        return field+":"+str(revision)

    def _save(self, s, status, reason, *, _marker=None, **fields):
        # Unique sequence is a compare-and-swap. Commit before any model or tool invocation.
        snap = dict(s, **fields)
        snap.update(seq=s["seq"]+1, status=status, reason=reason, at=self.clock())
        marker = None
        if _marker and s.get("persistent"):
            field,value = _marker
            # Keep recent digests at hand without copying the whole run on every step.
            snap[field] = snap[field][-32:]
            marker = (self._scope(s,field),value)
        with closing(sqlite3.connect(str(self.path))) as db, db:
            try:
                db.execute("INSERT INTO log VALUES (?, ?)", (snap["seq"], encode(snap)))
                index_proof(db,marker,snap["seq"])
            except sqlite3.IntegrityError as exc:
                raise Conflict("stale event") from exc
        return detached(snap)

    def status(self):
        """Read controls, never start work or mutate a checkpoint."""
        if not self.path.exists():
            return {"mode":"off", "status":"new"}
        s = self.read()
        state = s["status"]
        live = state in ("ready", "proposed", "waiting", "generating", "checking", "reconcile")
        now = self.clock()
        if ((live and _hard_stop(s, now)) or
                (state == "paused" and now >= s["deadline"])):
            state, live = "expired", False
        result = dict(mode="on" if live else "off", status=state, calls=s["calls"],
                      remaining=s["remaining"], deadline=s["deadline"],
                      seconds_left=max(0, s["deadline"]-now), wake=s["wake"])
        if s.get("persistent"):
            result.update(persistent=True, anchor=s["anchor"], hard_deadline=s["hard_deadline"],
                          operation=s["operation"], amendment_pending=bool(s.get("amendment")))
        return result

    def pause(self):
        """Suspend this task. Interrupted effects stay reserved for explicit recovery."""
        while True:
            s = self.read()
            if s["status"] not in ("ready","proposed","waiting","generating","checking","reconcile"):
                return s
            try:
                if self.clock() >= s["deadline"]:
                    return self._expired(s)
                return self._save(s, "paused", "operator_paused", resume_status=s["status"])
            except Conflict:
                continue

    def resume(self):
        s = self.read()
        if s["status"] != "paused":
            return s
        if self.clock() >= s["deadline"]:
            return self._expired(s)
        return self._save(s, s["resume_status"], "operator_resumed", resume_status=None)

    def set_limits(self, *, seconds=None, calls=None):
        """Explicit user changes only. Limits are totals from the original start."""
        s = self.read()
        active = s["resume_status"] if s["status"] == "paused" else s["status"]
        if active not in ("ready", "proposed", "waiting") or (seconds is None and calls is None):
            raise ValueError("no editable limit")
        if (_hard_stop(s, self.clock()) or
                (s["status"] == "paused" and self.clock() >= s["deadline"])):
            return self._expired(s)
        if calls is not None:
            if type(calls) is not int or calls < max(1, s["calls"]):
                raise ValueError("cannot erase used calls")
            s["remaining"] = calls - s["calls"]
        if seconds is not None:
            if not _duration(seconds):
                raise ValueError("invalid time limit")
            if "started" not in s:
                raise ValueError("no original start on this legacy checkpoint")
            s["deadline"] = s["started"] + seconds
            if s.get("persistent"):
                s["hard_deadline"] = s["deadline"]
                s["deadline"] = _window_deadline(s)
            if _hard_stop(s, self.clock()):
                return self._expired(s)
            if s["wake"] is not None:
                s["wake"] = min(s["deadline"], s.get("next_lookup", s["wake"]))
        if active == "ready" and s["remaining"] == 0:
            return self._save(s, "exhausted", "call_limit", resume_status=None)
        return self._save(s, s["status"], "limits_updated")

    def cancel(self):
        while True:
            s = self.read()
            if s["status"] in ("passed", "cancelled", "expired", "exhausted", "blocked"):
                return s
            try:
                return self._save(s, "cancelled", "operator_cancelled", wake=None)
            except Conflict:
                continue

    def amend(self, extra_goal, extra_checks):
        """Queue changes behind pending work or apply at a safe point. Keep all charges."""
        s = self.read()
        active = s["status"]
        if s.get("persistent") and active == "paused":
            active = s["resume_status"]
        if (active not in ("ready", "proposed") and
                not (s.get("persistent") and active == "waiting")):
            raise ValueError("not at an editable checkpoint")
        now = self.clock()
        if _hard_stop(s, now) or (s["status"] == "paused" and now >= s["deadline"]):
            raise ValueError("not at an editable checkpoint")
        if not isinstance(extra_goal, str) or not extra_goal.strip():
            raise ValueError("missing constraint")
        base = s.get("amendment") or s
        checks = base["checks"]
        if not (s.get("persistent") and isinstance(extra_checks, (list, tuple)) and not extra_checks):
            checks = _requirements(checks + _requirements(extra_checks))
        update = dict(goal=base["goal"]+"\n"+extra_goal, checks=checks,
                      revision=base["revision"]+1)
        if active == "waiting":
            return self._save(s, s["status"], "requirements_queued", amendment=update)
        return self._apply_amendment(s, update)

    def _apply_amendment(self, s, update, *, feedback=None):
        s.update(update, tried=[], feedback=feedback or {}, receipt=None, operation=None, wake=None)
        if s.get("persistent"):
            s.update(amendment=None, failures=[], stalled=0, next_lookup=None, continuation=None)
            if s["remaining"] == 0:
                return self._save(s, "exhausted", "call_limit", resume_status=None)
            if s["status"] == "paused":
                return self._save(s, "paused", "requirements_changed", resume_status="ready")
        return self._save(s, "ready", "requirements_changed")

    def _expired(self, s):
        reason = "hard_deadline" if _hard_stop(s, self.clock()) else "window_elapsed"
        return self._save(s, "expired", reason, wake=None)

    def recover_generation(self, seq, *, confirmed_stopped):
        """Operator verified that an abandoned proposal call is no longer running."""
        s = self.read()
        if s["status"] != "generating" or s["seq"] != seq or confirmed_stopped is not True:
            raise ValueError("need the exact abandoned call and operator confirmation")
        if _hard_stop(s, self.clock()):
            return self._expired(s)
        return self._save(s, "exhausted" if s["remaining"] == 0 else "ready", "lost_call_not_refunded")

    def _propose(self, s, agent):
        if s["remaining"] == 0:
            return self._save(s, "exhausted", "call_limit")
        _refresh(s, self.clock())
        # Reserve every transport call. A lost continuation is never blindly sent twice.
        continuation = s.pop("continuation", None)
        s = self._save(s, "generating", "call_reserved", calls=s["calls"]+1,
                       remaining=None if s["remaining"] is None else s["remaining"]-1)
        if self.clock() >= s["deadline"]:
            return self._expired(s)
        if self.read()["seq"] != s["seq"]:
            return self.read()
        context = {k:s[k] for k in ("goal","revision","checks","deadline","remaining",
                                    "candidate","feedback")}
        context["now"] = self.clock()
        if continuation is not None:
            context["continuation"] = continuation
        if s.get("persistent"):
            context.update(persistent=True, hard_deadline=s["hard_deadline"],
                           proposal=s["calls"], stalled=s["stalled"])
        try:
            output = detached(agent(detached(context)))
            if not isinstance(output, dict):
                raise ValueError("object required")
        except Exception as e:
            if self.clock() >= s["deadline"]:
                return self._expired(s)
            return self._save(s, "blocked", "agent_error/"+type(e).__name__)
        if self.clock() >= s["deadline"]:
            return self._expired(s)
        if set(output)=={"blocked"} and isinstance(output["blocked"], str):
            return self._save(s, "blocked", "missing_input", feedback={"agent":output["blocked"]})
        if set(output)=={"continue_from"} and s.get("persistent"):
            cursor = output["continue_from"]
            if type(cursor) is not str or not cursor.strip() or len(cursor)>512:
                return self._save(s,"blocked","invalid_continuation")
            seen = s.get("continuation_keys",[])
            if self._seen(s,"continuation_keys",digest(cursor)):
                return self._save(s,"blocked","repeated_continuation")
            if s["remaining"]==0:
                return self._save(s,"exhausted","call_limit")
            return self._save(s,"ready","host_requested_continuation",
                              continuation=cursor,continuation_keys=seen+[digest(cursor)],
                              _marker=("continuation_keys",digest(cursor)))
        if set(output) != {"candidate"} or not isinstance(output["candidate"], dict):
            return self._save(s, "blocked", "unsupported_action")
        v = output["candidate"]
        fingerprint = digest(v)
        if self._seen(s,"tried",fingerprint):
            return self._save(s, "blocked", "repeated_candidate")
        key = "{}:{}:{}".format(s["run"],s["revision"],fingerprint)
        return self._save(s, "proposed", "candidate_received", candidate=v, operation=key,
                          tried=s["tried"]+[fingerprint], receipt=None, feedback={},
                          _marker=("tried",fingerprint))

    def _settle(self, s, receipt):
        if self.clock() >= s["deadline"]:
            return self._expired(s)
        if not isinstance(receipt, dict) or receipt.get("key") != s["operation"]:
            return self._save(s, "reconcile", "unmatched_receipt", wake=None)
        if receipt.get("status") == "pending":
            pause = receipt.get("after")
            if not _duration(pause) or (not s.get("persistent") and pause > 86400):
                return self._save(s, "reconcile", "invalid_wait", wake=None)
            now = self.clock()
            if s.get("persistent"):
                pause = min(pause, MAX_SLEEP)
            due = now + pause
            if due <= now:
                return self._save(s, "reconcile", "invalid_wait", wake=None)
            _refresh(s, now)
            return self._save(s, "waiting", "external_job", receipt=receipt,
                              next_lookup=due, wake=min(s["deadline"],due))
        if receipt.get("status") == "denied":
            return self._save(s, "blocked", "permission_required", wake=None, receipt=receipt)
        rows = receipt.get("checks")
        if (receipt.get("status") != "checked" or not isinstance(rows, dict)
                or set(rows) != set(s["checks"]) or
                any(not isinstance(v, dict) or type(v.get("pass")) is not bool
                    or type(v.get("detail")) is not str or not v["detail"].strip()
                    for v in rows.values())):
            return self._save(s, "reconcile", "invalid_evidence", wake=None)
        failed = {k:v["detail"] for k,v in rows.items() if not v["pass"]}
        if s.get("amendment"):
            # A result for the old revision can settle the job, never the new goal.
            s["prior_receipt"] = receipt
            return self._apply_amendment(s, s["amendment"], feedback=failed)
        if not failed:
            return self._save(s, "passed", "all_verified", receipt=receipt, wake=None)
        marker = None
        if s.get("persistent"):
            evidence = digest(failed)
            if self._seen(s,"failures",evidence):
                s["stalled"] += 1
            else:
                marker = ("failures",evidence)
                s["failures"].append(evidence)
                s["stalled"] = 1
            if s["stalled"] >= s["stall_limit"] and s["remaining"] != 0:
                return self._save(s, "blocked", "repeated_failure", feedback=failed,
                                  receipt=receipt, wake=None)
        return self._save(s, "exhausted" if s["remaining"] == 0 else "ready",
                          "checks_failed", feedback=failed, receipt=receipt, wake=None, _marker=marker)

    def step(self, agent, verifier, reconcile=False):
        """At most one effect. Reconciliation is an explicit read-only lookup."""
        return self._advance(agent, verifier, reconcile)

    def wake(self, operation, verifier, *, seq=None):
        """An operation-specific notification permits only a pending job lookup."""
        if not isinstance(operation, str) or not operation:
            raise ValueError("operation ID required")
        return self._advance(None, verifier, False, event=operation, seq=seq)

    def _advance(self, agent, verifier, reconcile, *, event=None, seq=None):
        try:
            s = self.read()
            mode = s["status"]
            if event is not None and (not s.get("persistent") or mode != "waiting" or
                                      s["operation"] != event or
                                      (seq is not None and s["seq"] != seq)):
                return s
            if mode == "paused" and self.clock() >= s["deadline"]:
                return self._expired(s)
            if mode not in ("ready","proposed","waiting","checking","generating","reconcile"):
                return s
            now = self.clock()
            if _hard_stop(s, now):
                return self._expired(s)
            if s.get("persistent") and reconcile and mode in ("ready", "proposed"):
                # A delayed recovery request cannot reserve another proposal or submission.
                return s
            if mode == "ready":
                return self._propose(s, agent)
            if mode == "generating":
                # A crash after reserving a call is ambiguous. No automatic second charge.
                return s
            if mode == "waiting" and event is None and now < s["wake"]:
                return s
            if mode in ("checking","reconcile") and not reconcile:
                return s
            submit = mode == "proposed"
            _refresh(s, now)
            s = self._save(s, "checking", "submit_intent" if submit else "lookup_intent", wake=None)
            if self.clock() >= s["deadline"]:
                return self._expired(s)
            if self.read()["seq"] != s["seq"]:
                return self.read()
            try:
                if submit:
                    reply = verifier.submit(s["operation"], detached(s["candidate"]),
                                            list(s["checks"]), s["deadline"])
                else:
                    reply = verifier.lookup(s["operation"], s["deadline"])
                receipt = detached(reply)
            except Exception as e:
                return self._save(s, "reconcile", "unknown_result/"+type(e).__name__)
            return self._settle(s, receipt)
        except Conflict:
            return self.read()

    def run(self, agent, verifier):
        """Run to a wait point or stop. An external scheduler may call again after wake."""
        while True:
            s = self.step(agent, verifier)
            if s["status"] not in ("ready","proposed"):
                return s
