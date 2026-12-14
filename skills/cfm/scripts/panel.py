"""Local-only task switch. No model client, arbitrary command endpoint or directory listing."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
import sqlite3
import sys
import threading
import time
import webbrowser

SCRIPTS = Path(__file__).absolute().parent
sys.path.insert(0,str(SCRIPTS))
from panel_state import PanelError, change, info, workspace, peers, preferences
from prompt import HOSTS, configure, connection, fingerprint, instructions

ASSETS = SCRIPTS.parent/"assets"
PAGE = {"/":("panel.html","text/html"),"/panel.css":("panel.css","text/css"),
        "/panel.js":("panel.js","text/javascript")}


def initial_root():
    # Auto-detect only the layouts created by the documented install helper.
    skill = SCRIPTS.parent
    if skill.parent.name != "skills":
        return None
    parent = skill.parent.parent
    return parent.parent if parent.name in (".agents",".dsh",".claude",".hermes",".codebuddy") else None


def pick():
    try:
        from tkinter import Tk, filedialog
        app = Tk()
        app.withdraw()
        try:
            app.attributes("-topmost", True)
            return filedialog.askdirectory(parent=app, title="选择要控制的项目", mustexist=True)
        finally:
            app.destroy()
    except Exception as error:
        raise PanelError("无法使用文件夹选择器。请将项目文件夹拖到启动器上，或使用带 Tk 的 Python。") from error


class WorkspacePanel:
    def __init__(self, root=None, picker=pick):
        self.root = workspace(root) if root else None
        self.picker = picker
        self.lock = threading.Lock()

    def snapshot(self):
        if not self.root:
            return dict(project=None,key="",name="",connections={})
        out = info(self.root)
        configs = {h:connection(self.root,h) for h in HOSTS}
        out.update(defaults=preferences(self.root),project=str(self.root), key=fingerprint(self.root),checker=str(SCRIPTS/"check.py"),
                   name=self.root.name or str(self.root),
                   connections=configs, peers=[p for p in peers(self.root) if configs.get(p["host"])=="configured"])
        return out

    def handle(self, data):
        with self.lock:
            action = data.get("action")
            if action=="choose":
                folder = self.picker()
                if folder:
                    new = workspace(folder)
                    info(new)
                    self.root = new
            elif action!="status":
                if self.root is None or data.get("key") != fingerprint(self.root):
                    raise PanelError("项目已切换，请核对当前项目")
                if action=="handoff":
                    snap = self.snapshot()
                    if (data.get("uid")!=snap["uid"] or snap["mode"]!="on" or snap["owner"]
                            or snap["seq"]!=data.get("seq")):
                        raise PanelError("任务已变更，请重新确认开关")
                    return {"text":instructions(self.root,snap["uid"],snap)}
                if action=="setup":
                    host = data.get("host")
                    if host not in ("dsh","hermes","openclaw","workbuddy") or connection(self.root,host)!="configured":
                        raise PanelError("请先生成项目配置")
                    if host=="dsh":
                        return {"text":"- name: '@deepseek-ai/dsh-hooks-codex'\n  config:\n    configPath: ./.verify-and-continue/dsh-hooks.json"}
                    from prompt import content
                    return {"text":content(self.root,host).decode("utf8")}
                if action in ("connect","disconnect"):
                    if data.get("host") not in HOSTS or data.get("confirmed") is not True:
                        raise PanelError("请先确认连接设置")
                    configure(self.root, data["host"], action=="connect")
                else:
                    if data.get("action") in ("on","start","remember","set") and data.get("owner"):
                        if not any(p["owner"]==data["owner"] for p in self.snapshot()["peers"]):
                            raise PanelError("请选择仍连接的会话")
                    change(self.root, data)
            return self.snapshot()


class LocalPanel(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def __init__(self, panel):
        super().__init__(("127.0.0.1",0), Handler)
        self.panel = panel
        self.token = secrets.token_urlsafe(32)
        self.host = "127.0.0.1:"+str(self.server_address[1])
        self.origin = "http://"+self.host
        self.last_seen = time.monotonic()
        self.done = threading.Event()
        self.timeout = 1

    def serve_local(self, idle=300):
        while not self.done.is_set() and time.monotonic()-self.last_seen < idle:
            self.handle_request()


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(6)

    def log_message(self, *args):
        pass

    def reply(self, code, data, mime="application/json"):
        raw = data if isinstance(data,bytes) else json.dumps(data).encode("utf8")
        self.send_response(code)
        self.send_header("Content-Type",mime+"; charset=utf-8")
        self.send_header("Content-Length",str(len(raw)))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("X-Frame-Options","DENY")
        self.send_header("Referrer-Policy","no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; style-src 'self'; script-src 'self'; "
                         "img-src 'self' data:; connect-src 'self'; base-uri 'none'; "
                         "frame-ancestors 'none'; form-action 'none'")
        self.end_headers()
        try:
            self.wfile.write(raw)
        except OSError:
            pass

    def do_GET(self):
        if self.headers.get("Host") != self.server.host or self.path not in PAGE:
            return self.reply(404,{})
        file, mime = PAGE[self.path]
        self.reply(200,(ASSETS/file).read_bytes(),mime)

    def do_POST(self):
        app = self.server
        if (self.path!="/state" or self.headers.get("Host")!=app.host or
                self.headers.get("Origin")!=app.origin or
                self.headers.get_content_type()!="application/json" or
                not secrets.compare_digest(self.headers.get("X-VAC","").encode(),app.token.encode())):
            return self.reply(403, {})
        try:
            size = int(self.headers.get("Content-Length","0"))
            if not 0 < size <= 4096 or self.headers.get("Transfer-Encoding"):
                return self.reply(400,{})
            data = json.loads(self.rfile.read(size))
            if not isinstance(data,dict) or not isinstance(data.get("action"),str):
                return self.reply(400,{})
            app.last_seen = time.monotonic()
            if data["action"]=="quit":
                self.reply(200, {"closed":True})
                app.done.set()
                return
            self.reply(200, app.panel.handle(data))
        except PanelError as error:
            self.reply(409, {"error":str(error)})
        except (ValueError, KeyError, OSError, TypeError, OverflowError, RecursionError, sqlite3.Error):
            self.reply(409, {"error":"无法更新。请检查项目路径、写入权限和任务记录，刷新后重试。"})


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--root",type=Path)
    cli.add_argument("--no-browser",action="store_true")
    args = cli.parse_args()
    with LocalPanel(WorkspacePanel(args.root or initial_root())) as local:
        url = local.origin+"/#"+local.token
        if args.no_browser:
            print(url,flush=True)
        elif not webbrowser.open(url):
            raise RuntimeError("无法打开默认浏览器")
        local.serve_local()


if __name__=="__main__":
    try:
        main()
    except (OSError,RuntimeError,PanelError) as error:
        if sys.platform != "win32" or sys.stderr is not None:
            raise
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, "无法启动持续模式面板。\n"+str(error),"Continue for Models (CFM)",16)
