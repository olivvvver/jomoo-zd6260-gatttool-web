#!/usr/bin/env bash
# 启动九牧调试台：本地服务 + 带 Web Bluetooth 开关的 Chrome
#
# 为什么要这个脚本：
#   Linux 版 Chrome 默认**不启用** Web Bluetooth，navigator.bluetooth 是 undefined，
#   页面就会报「这个浏览器不支持 Web Bluetooth」。
#   必须加启动参数 --enable-features=WebBluetooth 才会出现这个 API。
#
# 注意：启动参数只对**新启动的 Chrome 进程**生效。
#      如果 Chrome 已经在跑，参数会被忽略 —— 请先把 Chrome 完全退出再执行本脚本。
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"

PORT=8000
URL="http://127.0.0.1:${PORT}/debug.html"

if ! curl -sf -o /dev/null "$URL"; then
  echo "→ 启动本地服务 127.0.0.1:${PORT}"
  setsid python3 debug_server.py >/tmp/jomoo-debug-server.log 2>&1 &
  for _ in $(seq 1 20); do
    curl -sf -o /dev/null "$URL" && break
    sleep 0.2
  done
fi

if ! curl -sf -o /dev/null "$URL"; then
  echo "服务没起来，看日志：/tmp/jomoo-debug-server.log" >&2
  exit 1
fi
echo "→ 服务就绪：$URL"

if pgrep -x chrome >/dev/null 2>&1 || pgrep -x google-chrome >/dev/null 2>&1; then
  echo "⚠ 检测到 Chrome 已在运行，--enable-features 不会生效。" >&2
  echo "  请先完全退出 Chrome（或在 chrome://quit 里退出），再重新执行本脚本。" >&2
  echo "  现在只是用普通方式打开页面，大概率仍会提示不支持。" >&2
fi

echo "→ 启动 Chrome（已启用 Web Bluetooth）"
exec google-chrome --enable-features=WebBluetooth "$URL"
