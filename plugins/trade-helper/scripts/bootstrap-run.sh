#!/bin/sh
# Start the installer with managed dependencies; status/dry-run never downloads.
set -eu
SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
TRADE_HOME=${TRADE_HELPER_HOME:-"$HOME/.trade-helper"}
case "$TRADE_HOME" in '~') TRADE_HOME=$HOME ;; '~/'*) TRADE_HOME="$HOME/${TRADE_HOME#??}" ;; esac
case "$TRADE_HOME" in /*) ;; *) TRADE_HOME="$(pwd)/$TRADE_HOME" ;; esac
export TRADE_HELPER_HOME="$TRADE_HOME"
ACTION=install
JSON=false
DRY=false
ALLOW=false
READ_ACTION=false
READ_CLIENT=false
CLIENTS=
INVALID=false
HELP=false
for ARG in "$@"; do
    if [ "$ARG" = --json ]; then JSON=true; fi
    if [ "$READ_ACTION" = true ]; then ACTION=$ARG; READ_ACTION=false; continue; fi
    if [ "$READ_CLIENT" = true ]; then
        case "$ARG" in codex|claude|qwen|kimi|cursor) ;; *) INVALID=true ;; esac
        if [ -n "$CLIENTS" ]; then CLIENTS="$CLIENTS,"; fi
        CLIENTS="$CLIENTS\"$ARG\""
        READ_CLIENT=false
        continue
    fi
    case "$ARG" in
        --action) READ_ACTION=true ;;
        --action=*) ACTION=${ARG#--action=} ;;
        --client) READ_CLIENT=true ;;
        --all) CLIENTS='"codex","claude","qwen","kimi","cursor"' ;;
        --json) JSON=true ;;
        --dry-run) DRY=true ;;
        --install-missing) ALLOW=true ;;
        --configure-email) ;;
        --help|-h) HELP=true ;;
        --client=*)
            CLIENT=${ARG#--client=}
            case "$CLIENT" in codex|claude|qwen|kimi|cursor) ;; *) INVALID=true ;; esac
            if [ -n "$CLIENTS" ]; then CLIENTS="$CLIENTS,"; fi
            CLIENTS="$CLIENTS\"$CLIENT\"" ;;
        *) INVALID=true ;;
    esac
done
VERSION=$(awk -F '"' '/^version = / {print $2;exit}' "$SCRIPT_DIR/../pyproject.toml")
case "$VERSION" in *[!0-9.]*|'') VERSION=unknown ;; esac
result() {
    if [ "$JSON" = true ]; then
        printf '{"status":"%s","version":"%s","clients":[%s],"runtime":{"status":"%s"},"registration":{},"verification":{"status":"%s","checks":{}},"warnings":[],"errors":%s,"next_action":"%s"}\n' "$1" "$VERSION" "$CLIENTS" "$2" "$3" "$4" "$5"
    else
        printf '%s\n' "$6"
    fi
}
failure() {
    result failed failed not_run "[{\"code\":\"$1\",\"message\":\"受管依赖不可用，未切换原运行环境。\",\"stage\":\"bootstrap\"}]" repair '受管依赖不可用；未切换原运行环境，请检查上方错误。'
    exit 1
}
case "$ACTION" in install|status|repair|update|uninstall) ;; *) INVALID=true ;; esac
if [ "$READ_ACTION" = true ] || [ "$READ_CLIENT" = true ]; then INVALID=true; fi
if [ "$HELP" = true ]; then
    printf '%s\n' '外贸助手受管引导：--action install|status|repair|update|uninstall --client codex|claude|qwen|kimi|cursor --install-missing --dry-run --json'
    exit 0
fi
if [ "$INVALID" = true ]; then
    CLIENTS=
    result failed not_checked not_run '[{"code":"INVALID_ARGUMENTS","message":"安装参数无效。","stage":"arguments"}]' retry '安装参数无效；未下载依赖或修改配置。'
    exit 2
fi
if [ "$DRY" = true ]; then
    result planned planned planned '[]' run_install '仅生成引导计划，未下载依赖或修改配置。'
    exit 0
fi
export UV_PYTHON_INSTALL_DIR="$TRADE_HOME/tools/python"
export UV_PYTHON_BIN_DIR="$TRADE_HOME/tools/bin"
export UV_CACHE_DIR="$TRADE_HOME/cache/uv"
export UV_MANAGED_PYTHON=true
export UV_PYTHON=3.12
unset UV_NO_MANAGED_PYTHON UV_PYTHON_DOWNLOADS_JSON_URL
UV="$TRADE_HOME/tools/uv/0.13.1/uv"
if [ "$ACTION" = status ] || [ "$ALLOW" = false ]; then
    PYTHON=
    if [ -f "$UV" ]; then
        PYTHON=$("$UV" --no-config --no-cache python find --managed-python --no-python-downloads --no-project 3.12 2>/dev/null || true)
    fi
    if [ -z "$PYTHON" ]; then
        for CANDIDATE in "$TRADE_HOME/runtime/bin/python3" "$TRADE_HOME/runtime/bin/python" "$TRADE_HOME"/runtimes/*/runtime/bin/python3; do
            if [ -f "$CANDIDATE" ]; then PYTHON=$CANDIDATE; break; fi
        done
    fi
    if [ -n "$PYTHON" ]; then
        if [ -f "$UV" ]; then export TRADE_HELPER_MANAGED_UV="$UV"; fi
        exec "$PYTHON" "$SCRIPT_DIR/install.py" "$@"
    fi
    if [ "$ACTION" = status ] && [ ! -e "$TRADE_HOME/runtime-state.json" ] && [ ! -d "$TRADE_HOME/runtime" ]; then
        result not_installed missing not_run '[]' run_install '外贸助手尚未安装；本次只读检查没有创建文件。'
        exit 0
    fi
    failure BOOTSTRAP_PYTHON_UNAVAILABLE
fi
if UV=$(sh "$SCRIPT_DIR/bootstrap-uv.sh"); then
    export TRADE_HELPER_MANAGED_UV="$UV"
else
    CODE=$?
    case "$CODE" in
        20) failure BOOTSTRAP_PLATFORM_UNSUPPORTED ;;
        21) failure BOOTSTRAP_METADATA_INVALID ;;
        22) failure BOOTSTRAP_HASH_TOOL_REQUIRED ;;
        23) failure BOOTSTRAP_CHECKSUM_MISMATCH ;;
        25) failure BOOTSTRAP_VERSION_MISMATCH ;;
        26) failure BOOTSTRAP_TARGET_CONFLICT ;;
        27) failure BOOTSTRAP_DOWNLOAD_FAILED ;;
        *) failure BOOTSTRAP_UV_FAILED ;;
    esac
fi
printf '%s\n' '正在准备受管 Python；不会安装到系统目录。' >&2
if ! "$UV" --no-config python install 3.12 --no-bin --no-registry --mirror https://registry.npmmirror.com/-/binary/python-build-standalone >&2; then
    if ! "$UV" --no-config python install 3.12 --no-bin --no-registry >&2; then failure BOOTSTRAP_PYTHON_FAILED; fi
fi
if PYTHON=$("$UV" --no-config python find --managed-python --no-project 3.12); then
    exec "$PYTHON" "$SCRIPT_DIR/install.py" "$@"
fi
failure BOOTSTRAP_PYTHON_UNAVAILABLE
