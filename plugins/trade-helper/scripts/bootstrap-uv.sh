#!/bin/sh
# Download only a pinned, checksum-verified uv into this plugin's managed directory.
set -eu
umask 077
SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
TRADE_HOME=${TRADE_HELPER_HOME:-"$HOME/.trade-helper"}
case "$TRADE_HOME" in '~') TRADE_HOME=$HOME ;; '~/'*) TRADE_HOME="$HOME/${TRADE_HOME#??}" ;; esac
case "$TRADE_HOME" in /*) ;; *) TRADE_HOME="$(pwd)/$TRADE_HOME" ;; esac
export TRADE_HELPER_HOME="$TRADE_HOME"
VERSION=0.13.1
TARGET_DIR="$TRADE_HOME/tools/uv/$VERSION"
TARGET="$TARGET_DIR/uv"
if [ -f "$TARGET" ] && [ ! -L "$TARGET" ] && "$TARGET" --version 2>/dev/null | awk '$1=="uv" && $2=="0.13.1" {ok=1} END{exit !ok}'; then
    printf '%s\n' "$TARGET"
    exit 0
fi
PLATFORM="$(uname -s)-$(uname -m)"
ROW=$(awk -F '\t' -v platform="$PLATFORM" '$1==platform {print $2 " " $3}' "$SCRIPT_DIR/bootstrap-assets.tsv")
if [ -z "$ROW" ]; then
    printf '%s\n' 'BOOTSTRAP_PLATFORM_UNSUPPORTED: 当前系统架构没有已校验的引导包。' >&2
    exit 20
fi
ASSET=${ROW%% *}
EXPECTED=${ROW#* }
case "$ASSET" in uv-*.tar.gz) ;; *) exit 21 ;; esac
case "$EXPECTED" in *[!a-f0-9]*|'') exit 21 ;; esac
if [ "${#EXPECTED}" -ne 64 ]; then exit 21; fi
mkdir -p "$TRADE_HOME/tools/uv"
STAGING=$(mktemp -d "$TRADE_HOME/tools/uv/.download.XXXXXX")
trap 'rm -rf "$STAGING"' 0
trap 'exit 130' HUP INT TERM
ARCHIVE="$STAGING/uv.tar.gz"
if [ -n "${TRADE_HELPER_BOOTSTRAP_ARCHIVE:-}" ]; then
    cp "$TRADE_HELPER_BOOTSTRAP_ARCHIVE" "$ARCHIVE"
else
    printf '%s\n' '正在下载受管 uv；不会修改系统 PATH 或 shell 配置。' >&2
    if ! curl --fail --location --silent --show-error --proto '=https' --tlsv1.2 --connect-timeout 15 --max-time 180 \
        "https://github.com/astral-sh/uv/releases/download/$VERSION/$ASSET" -o "$ARCHIVE"; then
        printf '%s\n' 'BOOTSTRAP_DOWNLOAD_FAILED: 引导包下载失败。' >&2
        exit 27
    fi
fi
if command -v shasum >/dev/null 2>&1; then
    ACTUAL=$(shasum -a 256 "$ARCHIVE" | awk '{print $1}')
elif command -v sha256sum >/dev/null 2>&1; then
    ACTUAL=$(sha256sum "$ARCHIVE" | awk '{print $1}')
else
    printf '%s\n' 'BOOTSTRAP_HASH_TOOL_REQUIRED: 缺少 SHA-256 校验工具，未执行下载内容。' >&2
    exit 22
fi
if [ "$ACTUAL" != "$EXPECTED" ]; then
    printf '%s\n' 'BOOTSTRAP_CHECKSUM_MISMATCH: 引导包校验失败，未执行下载内容。' >&2
    exit 23
fi
ROOT=${ASSET%.tar.gz}
tar -xzf "$ARCHIVE" -C "$STAGING" "$ROOT/uv"
CANDIDATE="$STAGING/$ROOT/uv"
if [ ! -f "$CANDIDATE" ] || [ -L "$CANDIDATE" ]; then exit 24; fi
chmod 700 "$CANDIDATE"
if ! "$CANDIDATE" --version | awk '$1=="uv" && $2=="0.13.1" {ok=1} END{exit !ok}'; then
    printf '%s\n' 'BOOTSTRAP_VERSION_MISMATCH: 引导器版本不匹配，未替换原环境。' >&2
    exit 25
fi
mkdir -p "$TARGET_DIR"
if [ -d "$TARGET" ] || [ -L "$TARGET" ]; then
    printf '%s\n' 'BOOTSTRAP_TARGET_CONFLICT: 已保留与受管工具路径冲突的内容。' >&2
    exit 26
fi
mv "$CANDIDATE" "$TARGET"
printf '%s\n' "$TARGET"
