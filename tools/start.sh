#!/usr/bin/env bash
# 九牧守护服务启动脚本（脱离终端常驻）
# 注意：部分受限环境会回收子进程，常驻服务建议用 systemd 或 Docker
set -euo pipefail
# 脚本在 tools/ 下，切到仓库根的上一层再运行，这样 .env 和 src/ 都对得上
cd "$(dirname "$(dirname "$(readlink -f "$0")")")"

# Python 解释器：优先用环境变量，其次系统 python3
PY="${JOMOO_PYTHON:-python3}"
LOG="${JOMOO_LOG:-/tmp/jomoo-daemon.log}"
PORT="${JOMOO_PORT:-8443}"

# 若存在 .env，加载端口配置
if [ -f .env ]; then
  # shellcheck disable=SC1091
  set -a; . ./.env; set +a
  PORT="${JOMOO_PORT:-$PORT}"
fi

if ss -ltn 2>/dev/null | grep -q ":$PORT"; then
  echo "$PORT 已在监听，服务应该已在运行："
  ss -ltnp 2>/dev/null | grep ":$PORT"
  exit 0
fi

echo "→ 启动守护服务（日志 $LOG）"
setsid "$PY" src/daemon.py "$@" >"$LOG" 2>&1 < /dev/null &
disown || true

for _ in $(seq 1 30); do
  if ss -ltn 2>/dev/null | grep -q ":$PORT"; then
    sleep 1
    echo "→ 已启动"
    cat "$LOG"
    exit 0
  fi
  sleep 0.3
done

echo "启动失败，日志：" >&2
cat "$LOG" >&2
exit 1
