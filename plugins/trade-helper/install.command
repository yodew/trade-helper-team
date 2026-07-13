#!/bin/sh
set -eu
cd "$(dirname "$0")"
PYTHON="$(command -v python3 || command -v python || true)"
if [ -z "$PYTHON" ]; then
  printf '%s\n' "未找到 Python。请先安装 Python 3.8 或更高版本，然后重新双击本文件。"
  printf '%s' "按回车键关闭……"
  read _
  exit 1
fi
"$PYTHON" scripts/install.py --install-missing --configure-email
printf '%s' "安装完成，按回车键关闭……"
read _
