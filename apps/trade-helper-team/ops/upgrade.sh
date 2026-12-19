#!/usr/bin/env bash
# Upgrade a registered production instance only. Never forward installation options.
set -euo pipefail
[[ $# == 1 && ( "$1" == --check || "$1" == --apply ) ]] || {
  printf '%s\n' '用法：bash ops/upgrade.sh --check 或 bash ops/upgrade.sh --apply' >&2
  exit 2
}
app_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
source "$app_dir/ops/deployment-preflight.sh"
registry_dir="$HOME/.config/trade-helper-team"
[[ -s "$registry_dir/installation" && -s "$registry_dir/database-identity" ]] ||
  die '找不到原部署登记。请核对部署账号并按升级手册查找原实例。'
[[ ! -e "$registry_dir/install.lock" ]] || die '存在安装锁，请核对上次操作。'
data_dir="$(cat "$registry_dir/installation")"
[[ "$data_dir" == /* && -d "$data_dir" && "$data_dir" == "$(cd "$data_dir" && pwd -P)" &&
   -s "$data_dir/release-version" && -s "$data_dir/backup-directory" ]] || die '原数据目录或版本、备份登记缺失。'
backup_dir="$(cat "$data_dir/backup-directory")"
[[ "$backup_dir" == /* && -d "$backup_dir" && "$backup_dir" == "$(cd "$backup_dir" && pwd -P)" ]] ||
  die '原备份目录不可用。'
[[ "${TRADE_HELPER_DATA_DIR:-$data_dir}" == "$data_dir" && "${TRADE_HELPER_BACKUP_DIR:-$backup_dir}" == "$backup_dir" ]] ||
  die '当前环境与原数据或备份目录不一致。'
cmp -s "$registry_dir/database-identity" "$data_dir/database-identity" || die '原数据库身份登记不一致。'
platform="$(uname -s)"
init_new=0
restore_source=""
check_installation
previous="$(cat "$data_dir/release-version")"
release="$(bash "$app_dir/ops/release-id.sh")"
check_upgrade_version "$previous" "$release"
source "$app_dir/ops/upgrade-state.sh"
load_upgrade_state
[[ ! -e "$upgrade_state.verified" || -n "$backup_name" ]] || die '升级记录不完整，请保留现场。'
export TRADE_HELPER_DATA_DIR="$data_dir" TRADE_HELPER_BACKUP_DIR="$backup_dir"
# Inherit the registered network and assistant configuration, not a developer shell's overrides.
unset TRADE_HELPER_RELEASE TRADE_HELPER_HOST TRADE_HELPER_BIND_IP TRADE_HELPER_CODEX_URL \
  TRADE_HELPER_CODEX_MODEL TRADE_HELPER_CODEX_TOKEN_FILE TRADE_HELPER_DB_PASSWORD \
  TRADE_HELPER_DISK_CRITICAL_PERCENT TRADE_HELPER_DISK_WARNING_PERCENT
case "$platform" in
  Darwin)
    scope="$(cat "$data_dir/launchd-scope")"
    [[ ( "$scope" == system || "$scope" == user ) && "${TRADE_HELPER_LAUNCHD_SCOPE:-$scope}" == "$scope" ]] ||
      die '原 launchd 范围不一致。'
    export TRADE_HELPER_LAUNCHD_SCOPE="$scope"
    db=(/opt/homebrew/opt/postgresql@16/bin/psql -h "$data_dir/socket" -d "$(id -un)" -U "$(id -un)")
    ;;
  Linux)
    docker_command=(docker)
    if ! docker info >/dev/null 2>&1; then docker_command=(sudo docker); fi
    db=("${docker_command[@]}" compose --project-name trade-helper-team --env-file "$data_dir/compose.env"
        -f "$app_dir/ops/compose.yaml" exec -T db psql -U trade_helper -d trade_helper)
    ;;
  *) die '仅支持 Apple Silicon macOS 和 Ubuntu。' ;;
esac
baseline() {
  local identity
  identity="$("${db[@]}" -XAt -v ON_ERROR_STOP=1 -c "SELECT system_identifier::text || ':' || oid::text
    FROM pg_control_system(), pg_database WHERE datname=current_database()")"
  # Both identity files must already exist. Unlike initial installation, never register a new identity.
  [[ -s "$registry_dir/database-identity" && -s "$data_dir/database-identity" ]] || die '原身份登记丢失。'
  verify_database "$identity"
  "${db[@]}" -X -v ON_ERROR_STOP=1 -f - <"$app_dir/ops/upgrade-check.sql"
}
printf '%s\n' "已安装 $previous" "目标 $release" "数据 $data_dir" "备份 $backup_dir"
baseline
if [[ "$1" == --check ]]; then exit 0; fi
if [[ "$release" == "$previous" && ! -e "$upgrade_state" ]]; then
  printf '%s\n' '已安装相同发布包，无需升级。'
  exit 0
fi
"$app_dir/install.sh"
[[ "$(cat "$data_dir/release-version")" == "$release" && ! -e "$upgrade_state" && ! -e "$upgrade_state.verified" ]] ||
  die '升级尚未完成，请保留现场并核对升级状态。'
baseline
printf '%s\n' '安装器执行完成，请按升级手册比对业务基准和队列状态、核验自动备份及原账号。'
