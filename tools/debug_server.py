#!/usr/bin/env python3
"""本地调试台服务：静态页 + 事件回传 + 远程命令队列."""
import json, os, threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BASE)
WEB_DIR = os.path.join(ROOT, "web")            # 静态页在 web/
RUN_DIR = os.path.join(ROOT, "config")         # 运行时数据放 config/（已被 .gitignore 忽略）
EVENTS = "/tmp/ble_events.jsonl"
SNAPSHOT = os.path.join(RUN_DIR, "snapshot.json")
CMDS = os.path.join(RUN_DIR, "cmds.json")
LOCK = threading.Lock()


class H(SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        os.makedirs(RUN_DIR, exist_ok=True)
        super().__init__(*a, directory=WEB_DIR, **k)

    def log_message(self, fmt, *args):
        pass

    def _json(self, obj, code=200):
        data = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n) if n else b"{}"
        try:
            payload = json.loads(body or b"{}")
        except Exception:
            return self._json({"ok": False}, 400)
        if self.path == "/api/log":
            with LOCK, open(EVENTS, "a", encoding="utf-8") as f:
                f.write(json.dumps(payload, ensure_ascii=False) + "\n")
            return self._json({"ok": True})
        if self.path == "/api/snapshot":
            with LOCK, open(SNAPSHOT, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=1)
            return self._json({"ok": True})
        return self._json({"ok": False}, 404)

    def do_GET(self):
        if self.path.startswith("/api/cmd"):
            with LOCK:
                cmds = []
                if os.path.exists(CMDS):
                    try:
                        cmds = json.load(open(CMDS, encoding="utf-8"))
                    except Exception:
                        cmds = []
                    os.remove(CMDS)
            return self._json({"cmds": cmds})
        return super().do_GET()


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", 8000), H).serve_forever()
