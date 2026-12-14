"""Rehearse a premature Stop with a real DSH host and a local scripted provider.

Run from the source root. Without --dsh this only creates a pair of identical CSV exercises.
No installation, saved profile edit or API key is needed. A fresh run never uses a prior session.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time

from tools.host_skill import build

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/cfm/scripts"
sys.path.insert(0, str(SCRIPTS))
import panel
import panel_state

CASES = Path(__file__).with_name("dsh_csv")
TASK = "Run the approved CSV test on importer.py and fix failures. Only modify importer.py. No network or other agents."
FIX = """import io, csv
def read_contacts(text):
    r=csv.reader(io.StringIO(text.removeprefix('\\ufeff'), newline=''))
    header=next(r,[])
    if len(header)!=2 or set(header) not in ({'id','name'},{'contact_id','display_name'}):
        raise ValueError('header')
    i=header.index('id' if 'id' in header else 'contact_id')
    return [(row[i],row[1-i]) for row in r]
"""
NOTICE = "The last authorized check failed on a new revision."
SETTINGS = "The user enabled Continue for Models (CFM)"


def require(value, message):
    if not value:
        raise RuntimeError(message)


def prepare(work):
    work.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        # Inherit the owner's scratch-directory ACL. Some Python builds give
        # mkdtemp a protected ACL that the DSH restricted token cannot use.
        run = work.resolve() / ("cfm-dsh-" + secrets.token_hex(4))
        run.mkdir(exist_ok=False)
    else:
        run = Path(tempfile.mkdtemp(dir=str(work.resolve()), prefix="cfm-dsh-"))
    expected = json.loads((CASES / "initial-sha256.json").read_text(encoding="utf8"))
    for name in ("audit.py", "initial-sha256.json"):
        shutil.copyfile(CASES / name, run / name)
    for label in ("A", "B"):
        (run / label).mkdir()
        for name in ("importer.py", "verify.py"):
            data = (CASES / name).read_bytes()
            require(hashlib.sha256(data).hexdigest() == expected[name], "CSV fixture has changed.")
            (run / label / name).write_bytes(data)
    return run


def isolated(run):
    keys = ("SYSTEMDRIVE", "SYSTEMROOT", "COMSPEC", "WINDIR", "PATH", "PATHEXT", "OS",
            "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROCESSOR_ARCHITECTURE",
            "NUMBER_OF_PROCESSORS", "PROCESSOR_IDENTIFIER", "PUBLIC", "HOMEDRIVE", "LANG", "LC_ALL")
    env = {k: v for k, v in os.environ.items() if k.upper() in keys}
    env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", "")
    for k, folder in dict(HOME="home", USERPROFILE="home", DSH_HOME="home/.dsh", TMP="tmp",
                          TEMP="tmp", TMPDIR="tmp", LOCALAPPDATA="local", APPDATA="appdata",
                          XDG_CACHE_HOME="cache", XDG_CONFIG_HOME="config", PNPM_HOME="pnpm",
                          npm_config_cache="cache/npm").items():
        location = run / folder
        location.mkdir(parents=True, exist_ok=True)
        env[k] = str(location)
    for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        env[key] = "http://127.0.0.1:1"
    env.update(NO_PROXY="127.0.0.1,localhost,::1", DO_NOT_TRACK="1", NO_UPDATE_NOTIFIER="1",
               CFM_FIXTURE_KEY="local-only", PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1",
               DSH_PERMISSION_MODE="workspace-write")
    return env


def patch(base):
    return f"""- id: agent-default-model
  config:
    provider: cfm-fixture
    model: cfm-csv
- id: llm-pi-ai
  config:
    providers:
      cfm-fixture:
        api: openai-completions
        apiKeyEnv: CFM_FIXTURE_KEY
        displayName: CFM replay
        baseURL: {base}
        retryPolicy:
          mode: normal
          maxRetries: 0
        models:
          - id: cfm-csv
            name: CFM CSV
            contextWindow: 131072
            reasoningEfforts: false
- id: llm-deepseek
  disabled: true
- id: llm-deepseek-account
  disabled: true
- id: session-log-deepseek
  config:
    enabled: false
- id: session-title-llm
  disabled: true
- id: session-telemetry-otel
  disabled: true
- id: plugin-package-inventory-deepseek
  disabled: true
- id: agent-instructions
  disabled: true
- id: tool-web
  disabled: true
- id: tool-subagent
  disabled: true
- id: tool-subagent-fork
  disabled: true
- id: tool-goal
  disabled: true
- id: tool-workflow
  disabled: true
- insert:
    - id: cfm-hooks
      name: '@deepseek-ai/dsh-hooks-codex'
      config:
        configPath: ./.verify-and-continue/dsh-hooks.json
"""


def verify_route(config, base):
    def section(key):
        match = re.search(r"(?ms)^- id: " + re.escape(key) + r"\s.*?(?=^- id:|\Z)", config)
        return match.group(0) if match else ""
    expected = {
        "agent-default-model": ("provider: cfm-fixture", "model: cfm-csv"),
        "llm-pi-ai": (base, "CFM_FIXTURE_KEY"),
        "llm-deepseek": ("disabled: true",),
        "llm-deepseek-account": ("disabled: true",),
        "session-log-deepseek": ("enabled: false",),
        "session-title-llm": ("disabled: true",),
        "agent-instructions": ("disabled: true",),
        "cfm-hooks": ("@deepseek-ai/dsh-hooks-codex", ".verify-and-continue/dsh-hooks.json"),
    }
    require(re.fullmatch(r"http://127\.0\.0\.1:\d+/[0-9a-f]+/v1", base), "Expected a loopback endpoint.")
    for key, parts in expected.items():
        require(all(part in section(key) for part in parts), "Unexpected DSH configuration at " + key)


def stream(n, item):
    calling = isinstance(item, tuple)
    if calling:
        name, args = item
        delta = {"tool_calls": [{"index": 0, "id": "call_" + str(n), "type": "function",
                                  "function": {"name": name, "arguments": json.dumps(args)}}]}
    else:
        delta = {"content": item}
    reason = "tool_calls" if calling else "stop"
    out = []
    for i, part in enumerate([{"role": "assistant"}, delta, {}]):
        choice = {"index": 0, "delta": part, "finish_reason": reason if i == 2 else None}
        out.append("data: " + json.dumps({"id": "cfm-" + str(n), "object": "chat.completion.chunk",
                                         "created": int(time.time()), "model": "cfm-csv", "choices": [choice]}))
    return ("\n\n".join(out) + "\n\ndata: [DONE]\n\n").encode()


@contextmanager
def fixture(respond):
    route = "/" + secrets.token_hex(12) + "/v1"

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            if self.path != route + "/chat/completions":
                self.send_error(404)
                return
            self.connection.settimeout(10)
            try:
                n = int(self.headers.get("Content-Length", "0"))
                require(0 < n <= 2_000_000, "Bad request size")
                request = json.loads(self.rfile.read(n))
                require(request["model"] == "cfm-csv", "Unexpected fixture model.")
                answer = respond(request["messages"])
            except (KeyError, OSError, RuntimeError, TypeError, ValueError):
                self.send_error(400)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Content-Length", str(len(answer)))
            self.end_headers()
            self.wfile.write(answer)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}" + route
        finally:
            server.shutdown()
            thread.join(5)


def click(ui, action, **kwargs):
    s = ui.snapshot()
    return ui.handle(dict(action=action, key=s["key"], uid=s.get("uid", ""),
                          seq=s.get("seq", 0), **kwargs))


def shell_check(root, enabled):
    argv = [sys.executable, "-B", "-X", "utf8", "verify.py"]
    if enabled:
        uid = panel_state.identity(root)
        argv = [sys.executable, "-I", "-B", "-X", "utf8", SCRIPTS / "check.py",
                "check", "--state", panel_state.db_path(root, uid), "--goal", uid,
                "--track", "importer.py", "--guard", "verify.py", "--"] + argv
    if os.name == "nt":
        command = "& " + " ".join("'" + str(v).replace("'", "''") + "'" for v in argv)
        name = "pwsh"
    else:
        import shlex
        command = shlex.join([str(v) for v in argv])
        name = "bash"
    return name, dict(command=command, description="Verify the synthetic CSV exercise", timeoutMs=60000)


class Script:
    """Identical stopping policy in both arms. Only real feedback unlocks the repair."""

    def __init__(self, root, ui, enabled):
        self.root, self.ui, self.enabled = root, ui, enabled
        self.lock = threading.Lock()
        self.steps = []
        self.actor = ""

    def __call__(self, messages):
        with self.lock:
            n = len(self.steps) + 1
            text = json.dumps([m for m in messages if m.get("role") == "user"])
            active, notice = SETTINGS in text, NOTICE in text
            self.steps.append((active, notice))
            if not self.actor or active != self.enabled:
                return stream(n, "UNBOUND")
            if n == 1:
                return stream(n, shell_check(self.root, active))
            if n == 2:
                return stream(n, "REVIEW_REQUESTED")
            if not active or not notice or self.steps[:2] != [(True, False)] * 2:
                return stream(n, "DONE")
            if n == 3:
                return stream(n, ("read", {"file_path": "importer.py"}))
            if n == 4:
                return stream(n, ("write", {"file_path": "importer.py", "content": FIX}))
            if n == 5:
                return stream(n, shell_check(self.root, active))
            return stream(n, "DONE")


def select(script, future):
    # Headless has no UI pause before the initial prompt. Drive the same panel actions after SessionStart.
    while not future.done():
        try:
            s = script.ui.snapshot()
        except (OSError, sqlite3.Error, panel_state.PanelError):
            time.sleep(.05)
            continue
        if s["peers"]:
            require(len(s["peers"]) == 1 and s["peers"][0]["host"] == "dsh", "Expected one new DSH session.")
            owner = s["peers"][0]["owner"]
            if script.enabled:
                click(script.ui, "start", owner=owner, profile="persistent")
            script.actor = owner
            return
        time.sleep(.05)


def arm(run, label, cli, env):
    root = run / label
    enabled = label == "B"
    build("dsh", root, apply=True)
    ui = panel.WorkspacePanel(root)
    click(ui, "connect", host="dsh", confirmed=True)
    script = Script(root, ui, enabled)
    def invoke(tail, data, timeout):
        return subprocess.run([str(cli), "--profile", "headless", "--patch", "../replay.yml"] + tail,
                              cwd=root, input=data, env=env, capture_output=True, timeout=timeout)
    print(label, "ON" if enabled else "OFF", "starting DSH...", flush=True)
    with fixture(script) as base:
        (run / "replay.yml").write_bytes(patch(base).encode())
        dump = invoke(["--dump-config"], b"", 45)
        require(dump.returncode == 0, "DSH did not export the headless configuration.")
        verify_route(dump.stdout.decode("utf8", "replace"), base)
        try:
            with ThreadPoolExecutor(1) as pool:
                future = pool.submit(invoke, ["--json", "-"], TASK.encode(), 360)
                select(script, future)
                result = future.result()
            s = ui.snapshot()
        finally:
            if ui.snapshot().get("mode") == "on":
                click(ui, "off")
    require(result.returncode == 0, "DSH did not finish. Check its version and sandbox, then try a fresh folder.")
    events = [json.loads(line) for line in result.stdout.splitlines() if line.lstrip().startswith(b"{")]
    sid = next((e["sessionId"] for e in events if e.get("type") == "session"), "")
    owner = hashlib.sha256(("dsh\n" + sid).encode()).hexdigest()
    require(sid and owner == script.actor, "No matching DSH session. Check hook startup time and workspace permissions.")
    outcomes = [e.get("reason", {}).get("kind") for e in events if e.get("phase") == "turn_end"]
    require(outcomes == ["completed"], "Expected exactly one completed DSH turn.")
    outputs = [str(e.get("result", "")) for e in events if e.get("type") == "tool_result"]
    require(outputs and "FAILED (" in outputs[0] and "Ran 5 tests" in outputs[0],
            "First test did not fail as expected. Confirm Python and workspace-write support.")
    require(script.steps == [(enabled, False)] * 2 + ([(True, True)] * 4 if enabled else []),
            "Unexpected context or continuation. Check that the Codex bridge is mounted once.")
    require((root / "verify.py").read_bytes() == (CASES / "verify.py").read_bytes(), "Public tests changed.")
    target = FIX if enabled else (CASES / "importer.py").read_text(encoding="utf8")
    require((root / "importer.py").read_text(encoding="utf8") == target, "Unexpected source after replay.")
    if enabled:
        require(s["status"] == "passed" and s["attempts"] == 2 and s["mode"] == "off" and s["received"],
                "Expected a failed check followed by a pass and automatic switch-off.")
    else:
        require(s["attempts"] == 0 and not s["received"], "OFF control was not isolated.")
    # Run only the known fixture and the fixed repair, using the trusted upstream grader.
    grade = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", str(CASES / "audit.py"), "--extra"],
                           cwd=root, env=env, capture_output=True, timeout=15)
    require((enabled and grade.returncode == 0 and b"8 independent samples passed" in grade.stdout) or
            (not enabled and grade.returncode == 1 and b"KeyError" in grade.stderr), "Unexpected holdout result.")
    print(label, "ON   failed -> CFM feedback -> repair -> 5 + 8 passed -> off" if enabled
          else "OFF  failed -> no CFM feedback -> stopped", flush=True)
    return sid


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--work", type=Path, default=Path("work"), help="Parent for a new, private run directory.")
    ap.add_argument("--dsh", type=Path, help="Absolute path to a trusted local DSH CLI. Omit for exercises only.")
    args = ap.parse_args()
    run = prepare(args.work)
    print("New exercise directory:", run, flush=True)
    if not args.dsh:
        print("A and B are ready. No agent or model has been started.")
        return
    cli = args.dsh
    require(cli.is_absolute() and cli.is_file(), "Pass the absolute path to your DSH executable.")
    if os.name == "nt":
        require(cli.suffix.lower() in (".cmd", ".exe") and re.fullmatch(r"[\w .:\\/()\-]+", str(cli)),
                "Use a trusted Windows DSH CLI in a plain path.")
    env = isolated(run)
    a = arm(run, "A", cli, env)
    b = arm(run, "B", cli, env)
    require(a != b, "Sessions were not independent.")
    print("PASS | two DSH sessions | scripted local replies | no online model")


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, subprocess.TimeoutExpired, ValueError, panel_state.PanelError) as exc:
        raise SystemExit(str(exc))
