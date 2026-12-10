#!/usr/bin/env bash
# 打印马桶远程控制面板的当前访问地址（IPv6 前缀会变，用前跑一下）
set -u

PORT="${1:-8443}"
# 脚本在 tools/ 下，仓库根是上一层
DIR="$(dirname "$(dirname "$(readlink -f "$0")")")"

# 端口可能配置在 .env 里
if [ -f "$DIR/.env" ]; then
  ENV_PORT="$(grep -E '^JOMOO_PORT=' "$DIR/.env" 2>/dev/null | tail -1 | cut -d= -f2 | tr -d ' \r')"
  [ -n "${ENV_PORT:-}" ] && PORT="$ENV_PORT"
fi

TOKEN="$(cat "$DIR/config/token" 2>/dev/null | tr -d '\n')"
if [ -z "$TOKEN" ] && [ -f "$DIR/.env" ]; then
  TOKEN="$(grep -E '^JOMOO_TOKEN=' "$DIR/.env" 2>/dev/null | tail -1 | cut -d= -f2- | tr -d ' \r')"
fi

# 取稳定地址：排除 temporary / deprecated，优先 mngtmpaddr
ADDR="$(ip -6 addr show scope global 2>/dev/null \
        | grep -oP '(?<=inet6 )[0-9a-f:]+(?=/)' \
        | while read -r a; do
            line="$(ip -6 addr show | grep -A1 "inet6 $a/")"
            case "$line" in *temporary*|*deprecated*) continue;; esac
            echo "$a"
          done | head -1)"

echo "=== 面板地址 ==="
if [ -n "$ADDR" ]; then
  echo "  公网 IPv6: https://[$ADDR]:$PORT/"
else
  echo "  ⚠ 未找到全局 IPv6 地址，检查网络"
fi

LAN="$(ip -4 addr show scope global 2>/dev/null \
       | grep -oP '(?<=inet )192\.168\.[0-9.]+' | head -1)"
[ -n "$LAN" ] && echo "  局域网    : https://$LAN:$PORT/"

echo
echo "=== 访问令牌 ==="
echo "  ${TOKEN:-（未找到，首次启动后自动生成到 config/token）}"
echo
echo "=== 健康检查 ==="
[ -n "$ADDR" ] && echo "  curl -sk 'https://[$ADDR]:$PORT/api/health'"
echo
echo "提示：自签证书，手机首次打开会提示不安全，选择「继续前往」即可。"
echo "     令牌存在浏览器 localStorage，只需输入一次。"
