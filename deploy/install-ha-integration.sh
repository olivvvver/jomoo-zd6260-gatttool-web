#!/usr/bin/env bash
# 把集成复制进 Home Assistant 配置目录
# 用法: ./deploy/install-ha-integration.sh /opt/ha/config
set -e
CFG="${1:-}"
if [ -z "$CFG" ]; then
  echo "用法: $0 <HA 配置目录>"
  echo "常见: /usr/share/hassio/homeassistant | /config | /opt/ha/config | ~/.homeassistant"
  exit 1
fi
if [ ! -d "$CFG" ]; then
  echo "目录不存在: $CFG"
  exit 1
fi
# 脚本在 deploy/ 下，custom_components/ 在仓库根
ROOT="$(dirname "$(dirname "$(readlink -f "$0")")")"
SRC="$ROOT/custom_components/jomoo_zd6260_ble"
if [ ! -d "$SRC" ]; then
  echo "找不到集成源码: $SRC"
  exit 1
fi
DEST="$CFG/custom_components"
mkdir -p "$DEST"
rm -rf "$DEST/jomoo_zd6260_ble"
cp -r "$SRC" "$DEST/"
echo "已安装到 $DEST/jomoo_zd6260_ble"
echo
echo "接下来重启 HA："
echo "  Supervised/OS:  ha core restart"
echo "  Docker:         docker restart homeassistant"
echo "  网页:           设置 -> 系统 -> 重启"
