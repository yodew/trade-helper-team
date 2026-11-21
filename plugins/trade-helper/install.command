#!/bin/sh
set -eu
cd "$(dirname "$0")"
if sh scripts/bootstrap-run.sh --install-missing; then
  INSTALL_EXIT_CODE=0
else
  INSTALL_EXIT_CODE=$?
  printf '%s\n' "外贸助手安装或验收失败，请保留上方错误信息。"
  printf '%s' "按回车键关闭……"
  read _ || true
  exit "$INSTALL_EXIT_CODE"
fi
printf '%s' "安装完成，按回车键关闭……"
read _
