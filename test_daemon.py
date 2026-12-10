#!/usr/bin/env python3
"""守护服务自测：同进程起服务 + 走 HTTPS 打各接口，跑完退出。

不依赖 systemd，也不受 shell 后台进程回收影响。
    sudo python3 test_daemon.py
"""
from __future__ import annotations

import json
import os
import socket
import ssl
import sys
import threading
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

PORT = 8445
TOKEN = "selftest-token"
os.environ["no_proxy"] = "*"          # 别让环境里的代理劫持本地请求

import jomoo_daemon as D  # noqa: E402


def main() -> None:
    if os.geteuid() != 0:
        sys.exit("需要 root")

    D.CONFIG["token"] = TOKEN
    D.CONFIG["address"] = D.DEFAULT_ADDR
    D.CONFIG["allow_all"] = False

    class S(D.ThreadingHTTPServer):
        address_family = socket.AF_INET6
        daemon_threads = True

        def server_bind(self):
            try:
                self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
            except OSError:
                pass
            super().server_bind()

    httpd = S(("::", PORT), D.Handler)
    D.ensure_cert(os.path.expanduser("~/.config/jomoo/cert.pem"),
                  os.path.expanduser("~/.config/jomoo/key.pem"))
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(os.path.expanduser("~/.config/jomoo/cert.pem"),
                        os.path.expanduser("~/.config/jomoo/key.pem"))
    httpd.socket = ctx.wrap_socket(httpd.socket, server_side=True)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    print(f"[服务已起] https://[::1]:{PORT}\n")

    ctx_c = ssl._create_unverified_context()
    base = f"https://[::1]:{PORT}"

    def call(path, method="GET", auth=True, body=None, timeout=50):
        req = urllib.request.Request(base + path, method=method)
        if auth:
            req.add_header("Authorization", f"Bearer {TOKEN}")
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            req.add_header("Content-Type", "application/json")
        t0 = time.time()
        try:
            with urllib.request.urlopen(req, data=data, context=ctx_c, timeout=timeout) as r:
                return r.status, json.loads(r.read() or b"{}"), time.time() - t0
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}"), time.time() - t0
        except Exception as e:      # noqa: BLE001
            return None, {"error": f"{type(e).__name__}: {e}"}, time.time() - t0

    ok = True

    st, body, dt = call("/api/health", auth=False, timeout=8)
    print(f"① health（免认证）      HTTP {st}  {dt:.2f}s  {body}")
    ok &= st == 200

    st, body, dt = call("/api/state", auth=False, timeout=8)
    print(f"② 无 token 访问 state   HTTP {st}  {body.get('error')}")
    ok &= st == 401

    st, body, dt = call("/api/state", timeout=60)
    if st == 200:
        s = body.get("state") or {}
        print(f"③ 带 token 读状态       HTTP {st}  {dt:.2f}s  ok={body['ok']} "
              f"stale={body['stale']} 更新={body['updated']}")
        print(f"   工作状态={s.get('work_mode')} 座温={s.get('seat_temp')} "
              f"水温={s.get('water_temp')} 着座={s.get('on_seat')} "
              f"盖板={s.get('cover_open')} 滤芯={s.get('filter_level')}")
        print(f"   收到帧：{', '.join(body.get('frames') or [])}")
    else:
        print(f"③ 带 token 读状态       HTTP {st}  {body}")
    ok &= st == 200

    st, body, dt = call("/api/actions", timeout=8)
    names = [a["name"] for a in body.get("actions", [])]
    print(f"④ 可用动作              HTTP {st}  {names}")
    ok &= st == 200

    st, body, dt = call("/api/action/cover_open", method="POST", timeout=8)
    print(f"⑤ 越权动作 cover_open   HTTP {st}  {body.get('error')}")
    ok &= st == 403

    # 静态页要绕过 call()（它会走 JSON 解析），单独请求
    try:
        with urllib.request.urlopen(base + "/", context=ctx_c, timeout=8) as r:
            body_raw = r.read()
            st = r.status
    except Exception as e:      # noqa: BLE001
        st, body_raw = None, b""
        print(f"   静态页异常：{e}")
    print(f"⑥ 首页 remote.html     HTTP {st}  {len(body_raw)} bytes")
    ok &= st == 200 and len(body_raw) > 1000

    print("\n" + ("全部通过 ✅" if ok else "有失败项 ❌"))
    httpd.shutdown()


if __name__ == "__main__":
    main()
