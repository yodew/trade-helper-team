#!/usr/bin/env bash
set -euo pipefail

app_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
platform="$(uname -s)"
init_new=0
restore_source=""
restore_key=""
if [[ "${1:-}" == --init-new ]]; then
  init_new=1
  shift
elif [[ "${1:-}" == --restore-from && $# == 3 && "$platform" == Darwin ]]; then
  restore_source="$(cd "$2" && pwd -P)"
  restore_key="$3"
  [[ -s "$restore_source/manifest.json" && ! -L "$restore_source/manifest.json" &&
     -f "$restore_key" && -s "$restore_key" && ! -L "$restore_key" ]] ||
    { printf '%s\n' '需要完整的快照和原邮箱密钥。' >&2; exit 2; }
  python3 - "$restore_source/manifest.json" "$restore_key" <<'PY'
import hashlib
import json
import sys
from pathlib import Path
manifest = json.loads(Path(sys.argv[1]).read_bytes())
if manifest.get("version") != 2 or manifest.get("key_sha256") != hashlib.sha256(Path(sys.argv[2]).read_bytes()).hexdigest():
    sys.exit("请使用已核验的 v2 快照和原邮箱密钥。")
PY
  shift 3
fi
[[ $# == 0 ]] || { printf '%s\n' '用法：./install.sh [--init-new | --restore-from 快照目录 原邮箱密钥路径 (macOS)]' >&2; exit 2; }
data_dir="${TRADE_HELPER_DATA_DIR:-$HOME/.trade-helper-team}"
backup_dir="${TRADE_HELPER_BACKUP_DIR:-}"
registry_dir="$HOME/.config/trade-helper-team"
source "$app_dir/ops/deployment-preflight.sh"
umask 077
if [[ -z "$backup_dir" ]]; then
  if [[ -s "$data_dir/backup-directory" ]]; then
    backup_dir="$(cat "$data_dir/backup-directory")"
  elif [[ "$init_new" == 1 && ! -e "$data_dir/release-version" && ! -e "$registry_dir/database-identity" ]]; then
    backup_dir="$HOME/.trade-helper-team-backups"
    mkdir -p "$backup_dir"
  fi
fi
[[ "$backup_dir" == /* && -d "$backup_dir" ]] ||
  die '请将 TRADE_HELPER_BACKUP_DIR 指向现有的持久化备份目录。'
[[ "$data_dir" == /* ]] || die '请提供绝对数据路径。'
backup_dir="$(cd "$backup_dir" && pwd -P)"
if [[ -n "$restore_source" ]]; then
  [[ "$restore_source" == "$backup_dir/"* && -n "${TRADE_HELPER_DATA_DIR:-}" ]] ||
    die '请显式选择独立空目标，并使用备份目录内的快照。'
fi
if [[ ! -d "$data_dir" ]]; then
  [[ "$init_new" == 1 || -n "$restore_source" ]] || die "找不到原数据目录：$data_dir"
  persistent_path "$data_dir"
  case "$data_dir/" in "$backup_dir/"*) die '生产数据目录不能放在备份目录内。' ;; esac
  mkdir -p "$data_dir"
fi
data_dir="$(cd "$data_dir" && pwd -P)"
for directory in "$data_dir" "$backup_dir"; do
  if [[ "$directory" == *$'\n'* || "$directory" == *'$'* || "$directory" == *'#'* ]]; then
    die '路径不能包含换行、美元符号或 # 字符'
  fi
done
release="${TRADE_HELPER_RELEASE:-0.1.0}"
if [[ -s "$data_dir/release-version" && "$release" == "$(cat "$data_dir/release-version")" && "$release" =~ -[0-9a-f]{32}$ ]]; then
  release="${release%-*}"
fi
release="$(bash "$app_dir/ops/release-id.sh" "$release")"
export TRADE_HELPER_BACKUP_DIR="$backup_dir" TRADE_HELPER_RELEASE="$release"
case "$platform" in
  Linux)
    . /etc/os-release
    [[ "${ID:-}" == ubuntu ]] || { printf '%s\n' '当前支持 Ubuntu' >&2; exit 2; }
    ;;
  Darwin)
    [[ "$(uname -m)" == arm64 && "$(id -u)" != 0 ]] || {
      printf '%s\n' '请由 Apple Silicon Mac 上的部署账户运行，安装器将按需调用 sudo' >&2; exit 2;
    }
    ;;
  *) printf '%s\n' '当前支持 Ubuntu 和 Apple Silicon macOS' >&2; exit 2 ;;
esac
endpoint="$(python3 "$app_dir/server/trade_helper_team/lan.py" "$data_dir")"
read -r host bind_ip <<<"$endpoint"
export TRADE_HELPER_HOST="$host" TRADE_HELPER_BIND_IP="$bind_ip"
begin_installation
printf '%s\n' "平台 $platform" "数据目录 $data_dir" "主机名 $host" "办公网监听 $bind_ip"
umask 077
daily_dir="$backup_dir/daily"
[[ ! -L "$daily_dir" && ! -e "$daily_dir/manifest.json" && ! -e "$daily_dir/database.dump" ]] ||
  die '自动备份目录不能是符号链接或已有快照。'
mkdir -p "$daily_dir"
[[ -w "$daily_dir" && -x "$daily_dir" ]] || die '自动备份目录不可写。'
printf '%s\n' "每日在线备份 ${daily_dir}（北京时间 03:00，保留最近 14 个成功备份日）"
mkdir -p "$data_dir"/{keys,resources}
if [[ ! -s "$data_dir/keys/mail.key" ]]; then
  [[ ( "$init_new" == 1 || -n "$restore_source" ) && ! -e "$data_dir/postgres" && ! -e "$data_dir/database-identity" &&
     ! -e "$registry_dir/database-identity" && ! -L "$data_dir/keys/mail.key" ]] ||
    die '原邮件密钥缺失，请恢复原密钥。'
  if [[ -n "$restore_source" ]]; then
    install -m 0600 "$restore_key" "$data_dir/keys/mail.key.new"
  else
    openssl rand -base64 32 >"$data_dir/keys/mail.key.new"
  fi
  mv "$data_dir/keys/mail.key.new" "$data_dir/keys/mail.key"
fi

if [[ "$platform" == Darwin ]]; then
  "$app_dir/ops/install-macos.sh" "$app_dir" "$data_dir" "$host" "$restore_source"
  exit
fi

if ! command -v docker >/dev/null || ! docker compose version >/dev/null 2>&1; then
  read -r -p '安装 Ubuntu Docker 与 Compose 依赖？[y/N] ' consent
  [[ "$consent" == [yY] ]] || exit 2
  sudo apt-get update
  sudo apt-get install -y docker.io docker-compose-v2
fi
sudo systemctl enable --now docker
mkdir -p "$data_dir"/{postgres,database-guard}
if [[ "$init_new" == 1 && ! -s "$data_dir/database-identity" && ! -s "$registry_dir/database-identity" ]]; then
  touch "$data_dir/database-guard/allow-initialization"
else
  rm -f "$data_dir/database-guard/allow-initialization"
fi
docker_command=(docker)
if ! docker info >/dev/null 2>&1; then docker_command=(sudo --preserve-env=TRADE_HELPER_RELEASE docker); fi
env_file="$data_dir/compose.env"
if [[ ! -f "$env_file" ]]; then
  {
    printf 'TRADE_HELPER_DB_PASSWORD=%s\n' "$(openssl rand -hex 24)"
    printf 'TRADE_HELPER_UID=%s\nTRADE_HELPER_GID=%s\n' "$(id -u)" "$(id -g)"
  } >"$env_file"
fi
for key in TRADE_HELPER_HOST TRADE_HELPER_BIND_IP TRADE_HELPER_DATA_DIR TRADE_HELPER_BACKUP_DIR; do
  sed "/^$key=/d" "$env_file" >"$env_file.new"
  mv "$env_file.new" "$env_file"
done
printf 'TRADE_HELPER_HOST=%s\nTRADE_HELPER_BIND_IP=%s\nTRADE_HELPER_DATA_DIR=%s\nTRADE_HELPER_BACKUP_DIR=%s\n' "$host" "$bind_ip" "$data_dir" "$backup_dir" >>"$env_file"
for key in TRADE_HELPER_CODEX_URL TRADE_HELPER_CODEX_TOKEN_FILE TRADE_HELPER_CODEX_MODEL TRADE_HELPER_DISK_WARNING_PERCENT TRADE_HELPER_DISK_CRITICAL_PERCENT; do
  if [[ "${!key+x}" == x ]]; then
    value="${!key}"
    if [[ "$value" == *$'\n'* || "$value" == *$'\r'* || "$value" == *"'"* || "$value" == *'\' ]]; then
      printf '%s\n' "配置 $key 含有不支持的字符" >&2
      exit 2
    fi
    sed "/^$key=/d" "$env_file" >"$env_file.new"
    printf "%s='%s'\n" "$key" "$value" >>"$env_file.new"
    mv "$env_file.new" "$env_file"
  fi
done
compose=("${docker_command[@]}" compose --project-name trade-helper-team --env-file "$env_file" -f "$app_dir/ops/compose.yaml")
source "$app_dir/ops/upgrade-state.sh"
load_upgrade_state
previous=""
if [[ -s "$data_dir/release-version" ]]; then previous="$(cat "$data_dir/release-version")"; fi
if [[ -n "$previous" ]]; then
  old_maintenance() {
    TRADE_HELPER_RELEASE="$previous" "${compose[@]}" run -T --rm --no-deps maintenance python "$@"
  }
  check_backup_volume
  identity="$(old_maintenance -c "$identity_probe")"
  bind_database "$identity"
  if [[ -z "$backup_name" ]] && { [[ "$previous" != "$release" ]] ||
    ! old_maintenance -c 'from trade_helper_team.operations import readiness; readiness()'; }; then
    previous_queue="$(old_maintenance -m trade_helper_team.queue_control status)"
    save_upgrade_state "$previous_queue"
  fi
  if [[ -n "$backup_name" ]]; then
    verify_upgrade_backup() {
      check_backup_volume
      old_maintenance -c "$backup_program" "$@" "/backups/$backup_name"
    }
    old_maintenance -m trade_helper_team.queue_control pause
    TRADE_HELPER_RELEASE="$previous" "${compose[@]}" stop backup proxy web worker
    if [[ ! -e "$backup_dir/$backup_name" && ! -f "$upgrade_state.verified" ]]; then
      check_backup_volume
      old_maintenance -c "$backup_program" create "/backups/$backup_name" --offline
    fi
    verify_upgrade_backup verify-upgrade
    mark_backup_verified
    printf '%s\n' "升级前备份：$backup_dir/$backup_name"
  fi
fi
check_backup_volume
"${compose[@]}" up -d --wait db
identity="$("${compose[@]}" exec -T db psql -XAt -U trade_helper -d trade_helper -c \
  "SELECT system_identifier::text || ':' || oid::text FROM pg_control_system(), pg_database WHERE datname=current_database()")"
bind_database "$identity"
rm -f "$data_dir/database-guard/allow-initialization"
started_at="$(date +%s)"
"${compose[@]}" up -d --build
ready=0
ca="$data_dir/team-root.crt"
for _ in $(seq 1 60); do
  if "${compose[@]}" exec -T proxy cat /data/caddy/pki/authorities/local/root.crt >"$ca.new" 2>/dev/null &&
    curl -fsS --noproxy '*' --connect-timeout 3 --cacert "$ca.new" --resolve "$host:443:$bind_ip" "https://$host/api/v1/health/ready?workers=true&since=$started_at" >/dev/null &&
    curl -fsS --noproxy '*' --connect-timeout 3 --cacert "$ca.new" --resolve "$host:443:$bind_ip" "https://$host/login" >/dev/null; then
    mv "$ca.new" "$ca"
    ready=1
    break
  fi
  sleep 2
done
[[ "$ready" == 1 ]] || { "${compose[@]}" ps; printf '%s\n' 'HTTPS 或数据库未就绪，请查看 Compose 日志' >&2; exit 1; }
"${compose[@]}" exec -T backup python -c 'from trade_helper_team.daily_backup import check_configuration; check_configuration()'
identity="$("${compose[@]}" exec -T web python -c "$identity_probe")"
bind_database "$identity"
if [[ "${previous_queue:-}" == running ]]; then
  "${compose[@]}" exec -T web python -m trade_helper_team.queue_control resume
fi
sed '/^TRADE_HELPER_RELEASE=/d' "$env_file" >"$env_file.new"
printf 'TRADE_HELPER_RELEASE=%s\n' "$release" >>"$env_file.new"
mv "$env_file.new" "$env_file"
finish_upgrade
printf '%s\n' "访问 https://$host/login" "根证书 $ca" "请在其他办公网设备信任该根证书后验证登录。"
openssl x509 -in "$ca" -noout -fingerprint -sha256
if [[ "$init_new" == 1 ]]; then
  printf '%s\n' "首次设置 https://$host/setup"
  if [[ -t 1 ]]; then
    "${compose[@]}" exec web python -m trade_helper_team.admin_setup || true
  fi
fi
printf '%s\n' "邮箱和 Codex 助手需使用实际账号单独配置。"
