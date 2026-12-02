#!/usr/bin/env bash
set -euo pipefail

if [[ $# -lt 2 || $# -gt 3 ]]; then
  printf '%s\n' '用法：start-codex-app-server.sh ws://IP:PORT 隔离工作目录 [WebSocket令牌文件]' >&2
  exit 2
fi

listen="$1"
work_dir="$(cd "$2" && pwd -P)"
binary="$(realpath "$(command -v codex)")"
profile="$(python3 -c '
import json
import sys

work, binary = (json.dumps(path, ensure_ascii=False) for path in sys.argv[1:])
profile = "permissions.trade_helper_assistant={filesystem={"
profile += json.dumps(":minimal") + "=" + json.dumps("read") + ","
profile += work + "=" + json.dumps("read") + "," + binary + "=" + json.dumps("read")
print(profile + "},network={enabled=false}}")
' "$work_dir" "$binary")"
auth=()
if [[ $# -eq 3 ]]; then
  auth=(--ws-auth capability-token --ws-token-file "$(realpath "$3")")
elif [[ ! "$listen" =~ ^ws://(127\.0\.0\.1|\[::1\]):[0-9]+$ ]]; then
  printf '%s\n' '非回环地址须配置 WebSocket 令牌，并通过可信的 TLS 入口访问。' >&2
  exit 2
fi
cd "$work_dir"
exec "$binary" app-server --listen "$listen" \
  -c 'default_permissions="trade_helper_assistant"' -c "$profile" ${auth[@]+"${auth[@]}"}
