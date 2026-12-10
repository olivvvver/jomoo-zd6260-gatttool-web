#!/usr/bin/env bash
# 简化 ESPHome 调用：固定用项目内的 venv，并把临时目录挪出 10MB 的 /tmp
#
# 为什么需要它：
#   1. esphome 装在 ~/.workbuddy/binaries/python/envs/default，不在 PATH 里
#   2. 本机 /tmp 是 10MB 的 tmpfs，编译下载工具链会写满，报错却很误导
#      （"Failed to build 'crcmod'" / "Errno 28 设备上没有空间"）
#
# 用法（在 esp/ 目录执行）：
#   ./tools/esphome.sh version
#   ./tools/esphome.sh config jomoo-proxy.yaml
#   ./tools/esphome.sh run    jomoo-proxy.yaml --device /dev/ttyUSB0   # 首次 USB 刷
#   ./tools/esphome.sh run    jomoo-proxy.yaml                          # 之后走 OTA
#   ./tools/esphome.sh logs   jomoo-proxy.yaml
set -euo pipefail

ROOT="$(dirname "$(dirname "$(readlink -f "$0")")")"
ESPHOME="${ESPHOME_BIN:-$HOME/.workbuddy/binaries/python/envs/default/bin/esphome}"

if [ ! -x "$ESPHOME" ]; then
  echo "找不到 esphome：$ESPHOME" >&2
  echo "先装（注意 TMPDIR）：" >&2
  echo "  mkdir -p /var/tmp/pip-build" >&2
  echo "  TMPDIR=/var/tmp/pip-build pip install --no-cache-dir esphome" >&2
  exit 1
fi

# /tmp 是 10MB tmpfs，编译和下载工具链会写满，必须换到大盘
export TMPDIR="${TMPDIR:-/var/tmp/pip-build}"
mkdir -p "$TMPDIR"

cd "$ROOT"
exec "$ESPHOME" "$@"
