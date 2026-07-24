#!/bin/sh
set -eu

REPO_URL="${TRADE_HELPER_REPO_URL:-https://github.com/yodew/trade-helper.git}"
REF="${TRADE_HELPER_REF:-main}"
TRADE_HOME="${TRADE_HELPER_HOME:-$HOME/.trade-helper}"
SOURCE_DIR="${TRADE_HELPER_SOURCE_DIR:-$TRADE_HOME/source}"

if ! command -v git >/dev/null 2>&1; then
    printf '%s\n' "未找到 Git。请先安装 Git，然后重新运行 GitHub 安装命令。" >&2
    exit 10
fi

if [ -d "$SOURCE_DIR/.git" ]; then
    CURRENT_ORIGIN="$(git -C "$SOURCE_DIR" remote get-url origin 2>/dev/null || true)"
    if [ "$CURRENT_ORIGIN" != "$REPO_URL" ]; then
        printf '%s\n' "安装目录已关联其他仓库，为保护现有文件已停止。" >&2
        exit 11
    fi
    if [ -n "$(git -C "$SOURCE_DIR" status --porcelain 2>/dev/null)" ]; then
        printf '%s\n' "安装目录包含本地修改，为保护现有文件已停止。请先处理这些修改后重试。" >&2
        exit 15
    fi
elif [ -e "$SOURCE_DIR" ] && [ -n "$(find "$SOURCE_DIR" -mindepth 1 -maxdepth 1 -print -quit 2>/dev/null)" ]; then
    printf '%s\n' "安装目录已存在且不是 Trade Helper Git 仓库：$SOURCE_DIR" >&2
    exit 12
else
    mkdir -p "$SOURCE_DIR"
    git -C "$SOURCE_DIR" init
    git -C "$SOURCE_DIR" remote add origin "$REPO_URL"
fi

printf '%s\n' "正在从 GitHub 获取 Trade Helper：$REF" >&2
git -C "$SOURCE_DIR" fetch --depth 1 origin "$REF"
git -C "$SOURCE_DIR" checkout --detach FETCH_HEAD

PLUGIN_DIR="$SOURCE_DIR/plugins/trade-helper"
if [ ! -f "$PLUGIN_DIR/scripts/install.py" ]; then
    printf '%s\n' "GitHub 仓库内容不完整，缺少 Trade Helper 安装器。" >&2
    exit 13
fi

PYTHON="$(command -v python3 || command -v python || true)"
if [ -z "$PYTHON" ]; then
    printf '%s\n' "未找到 Python。当前版本需要 Python 启动安装器。" >&2
    exit 14
fi

cd "$PLUGIN_DIR"
exec "$PYTHON" scripts/install.py --install-missing "$@"
