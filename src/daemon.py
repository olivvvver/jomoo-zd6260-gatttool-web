#!/usr/bin/env python3
"""九牧 ZD6260 远程控制守护服务

架构：
    浏览器/手机  ──HTTPS──>  本服务  ──gatttool(裸 HCI)──>  马桶 BLE

为什么不用 bleak/BlueZ：本机 USB 蓝牙是 CSR 4.0 仿制芯片，BlueZ 5.72 的
LE accept-list 路径失效，Device1.Connect() 静默超时。gatttool 走裸 HCI 正常。

启动（需要 root，gatttool 要开原始 HCI socket）：
    sudo python3 src/daemon.py

环境变量 / 命令行参数：
    --host        监听地址，默认 ::（IPv6 全地址，同时兼容 IPv4）
    --port        端口，默认 8443
    --token       访问令牌；不传则自动读取/生成 ~/.config/jomoo/token
    --cert/--key  TLS 证书；不给则自动生成自签证书
    --no-tls      关闭 TLS（仅局域网调试用）

安全设计：
    * 所有 /api/* 接口都要 Bearer token（页面首次输入后存 localStorage）
    * 第一版只开放「状态查看 + 小冲 + 停止」，翻盖/清洗类默认禁用
      （人不在现场时误触发有风险），要开请设 --allow-all
    * 状态缓存：连接失败时返回上次成功的状态 + 时间戳，不返回空白

API：
    GET  /api/health                 健康检查（不需要 token）
    GET  /api/state[?refresh=1]      读状态；refresh=1 强制连一次
    POST /api/action/<name>          下发动作，body 可带 {"confirm": true}
    GET  /api/actions                列出可用动作及是否已启用
"""

from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import socket
import ssl
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BASE = os.path.dirname(os.path.abspath(__file__))          # .../src
ROOT = os.path.dirname(BASE)                                # 仓库根
WEB_DIR = os.path.join(ROOT, "web")                         # 静态页面目录
sys.path.insert(0, BASE)

from protocol import (  # noqa: E402
    ACTION_NAMES, build_action, fmt_state, is_valid, parse_state,
    QUERY_FILTER, QUERY_STATE,
)

# 马桶 BLE MAC：必须由用户提供（--address 或 JOMOO_ADDR 环境变量）
# 不设默认值，避免把真实设备地址写进代码仓库
DEFAULT_ADDR = os.environ.get("JOMOO_ADDR", "")

HANDLE_FFE1 = "0x0013"
HANDLE_CCCD = "0x0014"
NOTIFY_RE = re.compile(r"Notification handle = 0x0013 value: ([0-9a-f ]+)")

# 第一版放行的动作：只读 + 小冲 + 停止。其余（翻盖/清洗/烘干）默认关闭。
SAFE_ACTIONS = {"stop", "flush_small"}

# 安全动作的中文名（给页面用）
ACTION_LABELS = {
    "stop": "停止", "flush_small": "小冲", "flush_large": "大冲",
    "cover_open": "开盖", "cover_close": "关盖", "cover_ring_open": "开盖开圈",
    "hip_wash": "臀洗", "woman_wash": "妇洗", "dry": "暖风",
    "defecation_wash": "助便洗", "nozzle_clean": "喷嘴清洁",
}

CACHE = {"state": None, "ts": None, "frames": [], "error": None, "lock": threading.Lock()}
BLE_LOCK = threading.Lock()   # 马桶同一时间只能被一个中心设备连接
CONFIG = {"allow_all": False, "address": DEFAULT_ADDR, "token": ""}

# 防爆破：同一来源 IP 连续认证失败 N 次即封禁一段时间
AUTH_FAIL = {}                # ip -> [失败次数, 首次失败时间, 封禁到期时间]
AUTH_FAIL_LOCK = threading.Lock()
AUTH_MAX_FAILS = 8
AUTH_FAIL_WINDOW = 600        # 10 分钟内累计
AUTH_BAN_SEC = 1800           # 封 30 分钟


def _ip_of(handler) -> str:
    return handler.client_address[0]


def _banned(ip: str) -> int:
    """返回剩余封禁秒数，0 表示未封"""
    with AUTH_FAIL_LOCK:
        rec = AUTH_FAIL.get(ip)
        if not rec:
            return 0
        left = rec[2] - time.time()
        if left > 0:
            return int(left)
        if rec[2]:
            AUTH_FAIL.pop(ip, None)   # 封禁到期，清掉记录
        return 0


def _note_fail(ip: str) -> None:
    now = time.time()
    with AUTH_FAIL_LOCK:
        rec = AUTH_FAIL.get(ip)
        if not rec or now - rec[1] > AUTH_FAIL_WINDOW:
            AUTH_FAIL[ip] = [1, now, 0]
            return
        rec[0] += 1
        if rec[0] >= AUTH_MAX_FAILS:
            rec[2] = now + AUTH_BAN_SEC
            sys.stderr.write(f"[!] {ip} 认证失败 {rec[0]} 次，封禁 {AUTH_BAN_SEC}s\n")


def _note_ok(ip: str) -> None:
    with AUTH_FAIL_LOCK:
        AUTH_FAIL.pop(ip, None)



# --------------------------------------------------------------------- BLE
# 连接超时：信号弱时单次连接可能久等，但 45 秒的干等体验太差。
# 15 秒内连不上就快速失败，让上层重试或直接返回错误。
CONNECT_TIMEOUT = 12          # gatttool 整体超时（秒）
CONNECT_WAIT = 7              # connect 后等多少秒让连接建立（弱信号需要）
READ_WAIT = 3                 # 发查询后等通知帧的时间


def _run_gatttool(script: list[tuple[float, str]], total: float) -> str:
    lines = [f"echo {cmd!r}; sleep {wait}" for wait, cmd in script]
    full = (f"({'; '.join(lines)}) | timeout -k 1 {int(total)} "
            f"gatttool -b {CONFIG['address']} -I")
    try:
        # 外层只比内层多 2 秒；timeout -k 1 保证 gatttool 被强杀，
        # 不会卡在等 HCI 响应上白等
        proc = subprocess.run(["bash", "-c", full], capture_output=True,
                              text=True, timeout=total + 2)
        return proc.stdout + proc.stderr
    except subprocess.TimeoutExpired as e:
        # 外层超时：把已收到的输出返回，让上层按"连接失败"处理
        out = e.stdout or ""
        if isinstance(out, bytes):
            out = out.decode(errors="replace")
        err = e.stderr or ""
        if isinstance(err, bytes):
            err = err.decode(errors="replace")
        return out + err


def _frames_from(out: str) -> list[bytes]:
    seen, frames = set(), []
    for h in NOTIFY_RE.findall(out):
        b = bytes.fromhex(h.replace(" ", "").strip())
        if b.hex() not in seen:
            seen.add(b.hex())
            frames.append(b)
    return frames


def _ensure_connected(out: str) -> None:
    if "Connection successful" in out:
        return
    m = re.search(r"Error:.*", out)
    raise RuntimeError(m.group(0) if m else "连接失败（未返回错误信息）")


def read_state(wait: float = READ_WAIT, connect_wait: float = CONNECT_WAIT) -> tuple[list[bytes], dict]:
    script = [
        (connect_wait, "connect"),
        (1, f"char-write-req {HANDLE_CCCD} 0100"),
        (1, f"char-write-cmd {HANDLE_FFE1} {QUERY_STATE.hex()}"),
        (0.4, f"char-write-cmd {HANDLE_FFE1} {QUERY_FILTER.hex()}"),
        (wait, "exit"),
    ]
    # 总时长 = 各步 sleep 之和，但不超过 CONNECT_TIMEOUT
    natural = connect_wait + 1 + 1 + 0.4 + wait
    total = min(natural, CONNECT_TIMEOUT)
    out = _run_gatttool(script, total=total)
    _ensure_connected(out)
    frames = _frames_from(out)
    return frames, parse_state(frames)


def read_with_retry(retries: int = 1) -> tuple[list[bytes], dict]:
    """带重试的读取。单次已限 12 秒。
    关门/远距离时重试基本无效（12 秒连不上就是连不上），
    默认只试 1 次，快速失败让用户看到"过期"提示而不是干等。"""
    last = None
    for i in range(retries):
        try:
            return read_state()
        except Exception as e:      # noqa: BLE001
            last = e
            if i < retries - 1:
                time.sleep(0.8)
    raise last  # type: ignore[misc]


def send_action(name: str) -> dict:
    if name not in ACTION_NAMES:
        raise ValueError(f"未知动作：{name}")
    if not CONFIG["allow_all"] and name not in SAFE_ACTIONS:
        raise PermissionError(
            f"动作 {name} 未开放。第一版只允许：{', '.join(sorted(SAFE_ACTIONS))}。"
            "要开放全部请用 --allow-all 启动。")

    # 动作帧携带全量参数，必须先读一次真实状态，读不到就不发
    frames, state = read_with_retry()
    if "FA" not in (state.get("_seen") or set()) and "E2" not in (state.get("_seen") or set()):
        raise RuntimeError("没拿到参数快照（FA/E2），为安全起见不下发动作")

    order = ACTION_NAMES[name]
    frame = build_action(state, order)
    script = [
        (CONNECT_WAIT, "connect"),
        (1, f"char-write-req {HANDLE_CCCD} 0100"),
        (1, f"char-write-cmd {HANDLE_FFE1} {frame.hex()}"),
        (4, "exit"),
    ]
    out = _run_gatttool(script, total=CONNECT_TIMEOUT)
    _ensure_connected(out)
    got = _frames_from(out)
    echo = any(f[5] == order and f[3] == 0x21 and f[4] == 0x92 for f in got)
    after = parse_state(got)
    return {
        "ok": True,
        "action": name,
        "label": ACTION_LABELS.get(name, name),
        "frame": frame.hex(),
        "echo": echo,
        "frames": [f.hex() for f in got],
        "work_mode": after.get("work_mode"),
        "flushing": bool(after.get("flush_small") or after.get("flush_large")),
    }


def refresh_cache() -> dict:
    """连一次设备刷新缓存；失败则保留旧缓存并记录错误."""
    with BLE_LOCK:
        try:
            frames, state = read_with_retry()
            with CACHE["lock"]:
                CACHE.update(state=state, ts=time.time(), frames=[f.hex() for f in frames],
                             error=None)
        except Exception as e:      # noqa: BLE001
            with CACHE["lock"]:
                CACHE["error"] = f"{type(e).__name__}: {e}"
    return snapshot()


def snapshot() -> dict:
    with CACHE["lock"]:
        state = CACHE["state"]
        ts = CACHE["ts"]
        clean = None
        if state:
            clean = {k: v for k, v in state.items() if k != "_seen"}
            clean["seen"] = sorted(state.get("_seen") or [])
        return {
            "ok": state is not None,
            "stale": CACHE["error"] is not None,
            "error": CACHE["error"],
            "age_sec": round(time.time() - ts, 1) if ts else None,
            "updated": (time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts))
                        if ts else None),
            "frames": CACHE["frames"],
            "state": clean,
            "text": fmt_state(state) if state else None,
        }


# --------------------------------------------------------------------- 配置
def load_or_create_token(cfg_dir: str = None) -> str:
    """令牌持久化在证书同目录（容器内 /config，宿主机 ~/.config/jomoo）"""
    if cfg_dir is None:
        cfg_dir = os.path.expanduser("~/.config/jomoo")
    path = os.path.join(cfg_dir, "token")
    if os.path.exists(path):
        tok = open(path, encoding="utf-8").read().strip()
        if tok:
            return tok
    os.makedirs(cfg_dir, exist_ok=True)
    tok = secrets.token_urlsafe(24)
    with open(path, "w", encoding="utf-8") as f:
        f.write(tok + "\n")
    os.chmod(path, 0o600)
    return tok


def ensure_cert(cert: str, key: str) -> None:
    if os.path.exists(cert) and os.path.exists(key):
        return
    os.makedirs(os.path.dirname(cert), exist_ok=True)
    subprocess.run([
        "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
        "-keyout", key, "-out", cert, "-days", "3650",
        "-subj", "/CN=jomoo-toilet",
        "-addext", "subjectAltName=DNS:localhost,IP:127.0.0.1,IP:::1",
    ], check=True, capture_output=True)
    os.chmod(key, 0o600)


# --------------------------------------------------------------------- HTTP
def _json_default(o):
    """兜底：set / bytes / 其他不可序列化对象"""
    if isinstance(o, (set, frozenset)):
        return sorted(o)
    if isinstance(o, (bytes, bytearray)):
        return o.hex()
    return str(o)


class Handler(BaseHTTPRequestHandler):
    server_version = "JomooDaemon/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        sys.stderr.write("[%s] %s\n" % (time.strftime("%H:%M:%S"), fmt % args))

    # -- 工具 --
    def _send(self, code: int, obj: dict) -> None:
        data = json.dumps(obj, ensure_ascii=False, default=_json_default).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.end_headers()
        self.wfile.write(data)

    def _authed(self) -> bool:
        ip = _ip_of(self)
        auth = self.headers.get("Authorization", "")
        tok = auth[7:] if auth.startswith("Bearer ") else ""
        ok = bool(tok) and secrets.compare_digest(tok, CONFIG["token"])
        if ok:
            _note_ok(ip)
        else:
            _note_fail(ip)
        return ok

    def _gate(self) -> bool:
        """认证闸门：已封禁直接回 429，认证失败回 401。返回 True 表示放行。"""
        left = _banned(_ip_of(self))
        if left:
            self._send(429, {"ok": False,
                             "error": f"认证失败次数过多，请 {left // 60 + 1} 分钟后再试"})
            return False
        if not self._authed():
            self._send(401, {"ok": False, "error": "需要访问令牌"})
            return False
        return True

    def _serve_static(self) -> None:
        name = self.path.split("?")[0].lstrip("/") or "remote.html"
        # debug.html 是 Web Bluetooth 调试页，只在本地调试时用，远程面板不放它
        allowed = {"remote.html", "debug.html", "protocol.js"}
        if name not in allowed:
            self._send(404, {"ok": False, "error": "not found"})
            return
        path = os.path.join(WEB_DIR, name)
        if not os.path.exists(path):
            self._send(404, {"ok": False, "error": f"missing {name}"})
            return
        ctype = "text/html; charset=utf-8" if name.endswith(".html") else \
                "application/javascript; charset=utf-8"
        data = open(path, "rb").read()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    # -- 路由 --
    def do_OPTIONS(self):
        self._send(204, {})

    def do_GET(self):
        path = self.path.split("?")[0]
        if path in ("/", "/remote.html", "/debug.html", "/protocol.js"):
            return self._serve_static()
        if path == "/api/health":
            return self._send(200, {"ok": True, "service": "jomoo", "address": CONFIG["address"]})
        if not self._gate():
            return
        if path == "/api/state":
            refresh = "refresh=1" in self.path
            if refresh:
                return self._send(200, refresh_cache())
            snap = snapshot()
            if not snap["ok"] or snap["stale"]:
                snap = refresh_cache()
            return self._send(200, snap)
        if path == "/api/actions":
            allowed = ACTION_NAMES if CONFIG["allow_all"] else SAFE_ACTIONS
            return self._send(200, {"ok": True, "allow_all": CONFIG["allow_all"],
                                    "actions": [{"name": n, "label": ACTION_LABELS.get(n, n)}
                                                for n in sorted(allowed)]})
        return self._send(404, {"ok": False, "error": "not found"})

    def do_POST(self):
        path = self.path.split("?")[0]
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n) if n else b"{}"
        try:
            payload = json.loads(body or b"{}")
        except Exception:               # noqa: BLE001
            payload = {}

        if not self._gate():
            return

        if path.startswith("/api/action/"):
            name = path.rsplit("/", 1)[-1]
            try:
                with BLE_LOCK:
                    res = send_action(name)
                # 动作后再刷一次状态，让页面立刻看到结果
                threading.Thread(target=refresh_cache, daemon=True).start()
                return self._send(200, res)
            except PermissionError as e:
                return self._send(403, {"ok": False, "error": str(e)})
            except ValueError as e:
                return self._send(400, {"ok": False, "error": str(e)})
            except Exception as e:      # noqa: BLE001
                return self._send(502, {"ok": False, "error": f"{type(e).__name__}: {e}"})
        return self._send(404, {"ok": False, "error": "not found"})


def main() -> None:
    ap = argparse.ArgumentParser(description="九牧 ZD6260 远程控制守护服务")
    ap.add_argument("--host", default="::", help="监听地址，默认 :: （IPv6 + IPv4 双栈）")
    ap.add_argument("--port", type=int, default=8443)
    ap.add_argument("--token", default=os.environ.get("JOMOO_TOKEN") or None,
                    help="访问令牌；不传则读 JOMOO_TOKEN 或自动生成")
    ap.add_argument("--address", default=DEFAULT_ADDR, help="马桶 BLE MAC")
    ap.add_argument("--cert", default=os.path.expanduser("~/.config/jomoo/cert.pem"))
    ap.add_argument("--key", default=os.path.expanduser("~/.config/jomoo/key.pem"))
    ap.add_argument("--no-tls", action="store_true", help="关闭 TLS（仅局域网调试）")
    ap.add_argument("--allow-all", action="store_true",
                    default=os.environ.get("JOMOO_ALLOW_ALL") == "1",
                    help="开放全部动作（含翻盖/清洗，谨慎）")
    args = ap.parse_args()

    if os.geteuid() != 0:
        sys.exit("需要 root 权限（gatttool 要开原始 HCI socket）：\n"
                 f"  sudo {sys.executable} {os.path.abspath(__file__)}")

    if not args.address:
        sys.exit(
            "缺少马桶 BLE MAC 地址。请用以下任一方式提供：\n"
            "  --address A4:C1:38:XX:XX:XX\n"
            "  或设置环境变量 JOMOO_ADDR=A4:C1:38:XX:XX:XX\n"
            "  （MAC 可用 `hcitool lescan` 或手机 App「nRF Connect」扫出）")

    CONFIG["address"] = args.address
    CONFIG["allow_all"] = args.allow_all
    # 令牌与证书放同一目录，保证容器重启后令牌不变
    cfg_dir = os.path.dirname(os.path.abspath(args.cert))
    CONFIG["token"] = args.token or load_or_create_token(cfg_dir)

    ThreadingHTTPServer.allow_reuse_address = True

    class DualStack(ThreadingHTTPServer):
        """IPv6 双栈：监听 :: 同时接受 IPv4（::ffff:x.x.x.x）连接."""
        address_family = socket.AF_INET6
        daemon_threads = True

        def server_bind(self):
            try:
                self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
            except OSError:
                pass
            super().server_bind()

    if ":" in args.host:
        server_cls = DualStack
    else:
        server_cls = ThreadingHTTPServer

    try:
        httpd = server_cls((args.host, args.port), Handler)
    except OSError as e:
        sys.exit(f"监听 {args.host}:{args.port} 失败：{e}\n"
                 "端口被占用？用 --port 换一个。")

    scheme = "http"
    if not args.no_tls:
        ensure_cert(args.cert, args.key)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(args.cert, args.key)
        httpd.socket = ctx.wrap_socket(httpd.socket, server_side=True)
        scheme = "https"

    print(f"九牧守护服务已启动：{scheme}://{args.host}:{args.port}")
    print(f"  马桶 MAC : {CONFIG['address']}")
    print(f"  访问令牌 : {CONFIG['token']}")
    print(f"  动作范围 : {'全部' if CONFIG['allow_all'] else '仅 ' + ', '.join(sorted(SAFE_ACTIONS))}")
    print("  本机自检 : curl -k -H 'Authorization: Bearer <token>' "
          f"{scheme}://127.0.0.1:{args.port}/api/state")
    sys.stdout.flush()

    # 启动时先刷一次，让页面打开就有数据
    threading.Thread(target=refresh_cache, daemon=True).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")


if __name__ == "__main__":
    main()
