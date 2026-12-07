#!/usr/bin/env bash
set -euo pipefail

app_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
platform="$(uname -s)"
host="${TRADE_HELPER_HOST:-}"
bind_ip="${TRADE_HELPER_BIND_IP:-}"
data_dir="${TRADE_HELPER_DATA_DIR:-$HOME/.trade-helper-team}"
data_dir="$(mkdir -p "$data_dir" && cd "$data_dir" && pwd)"
backup_dir="${TRADE_HELPER_BACKUP_DIR:-$data_dir/backups}"
backup_dir="$(mkdir -p "$backup_dir" && cd "$backup_dir" && pwd)"
for directory in "$data_dir" "$backup_dir"; do
  if [[ "$directory" == *$'\n'* || "$directory" == *'$'* || "$directory" == *'#'* ]]; then
    printf '%s\n' '路径不能包含换行、美元符号或 # 字符' >&2
    exit 2
  fi
done
release="${TRADE_HELPER_RELEASE:-0.1.0}"
if [[ -s "$data_dir/release-version" && "$release" == "$(cat "$data_dir/release-version")" && "$release" =~ -[0-9a-f]{32}$ ]]; then
  release="${release%-*}"
fi
release="$(bash "$app_dir/ops/release-id.sh" "$release")"
export TRADE_HELPER_BACKUP_DIR="$backup_dir" TRADE_HELPER_RELEASE="$release"
if [[ -z "$host" ]]; then
  read -r -p '团队 HTTPS 主机名（员工设备须能解析）: ' host
fi
[[ "$host" =~ ^[A-Za-z0-9][A-Za-z0-9.-]{0,252}$ ]] || { printf '%s\n' '主机名格式无效' >&2; exit 2; }
case "$platform" in
  Linux)
    . /etc/os-release
    [[ "${ID:-}" == ubuntu ]] || { printf '%s\n' '当前支持 Ubuntu' >&2; exit 2; }
    if [[ -z "$bind_ip" ]]; then
      read -r -p '服务器的办公内网 IPv4 地址: ' bind_ip
    fi
    [[ "$bind_ip" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ && "$bind_ip" != 0.0.0.0 ]] || {
      printf '%s\n' '请指定主机的具体内网 IPv4 地址' >&2; exit 2;
    }
    ;;
  Darwin)
    [[ "$(uname -m)" == arm64 && "$(id -u)" != 0 ]] || {
      printf '%s\n' '请由 Apple Silicon Mac 上的部署账户运行，安装器将按需调用 sudo' >&2; exit 2;
    }
    ;;
  *) printf '%s\n' '当前支持 Ubuntu 和 Apple Silicon macOS' >&2; exit 2 ;;
esac
printf '%s\n' "平台 $platform" "数据目录 $data_dir" "主机名 $host"
umask 077
mkdir -p "$data_dir"/{keys,resources}
if [[ ! -f "$data_dir/keys/mail.key" ]]; then
  openssl rand -base64 32 >"$data_dir/keys/mail.key"
fi

if [[ "$platform" == Darwin ]]; then
  exec "$app_dir/ops/install-macos.sh" "$app_dir" "$data_dir" "$host"
fi

if ! command -v docker >/dev/null || ! docker compose version >/dev/null 2>&1; then
  read -r -p '安装 Ubuntu Docker 与 Compose 依赖？[y/N] ' consent
  [[ "$consent" == [yY] ]] || exit 2
  sudo apt-get update
  sudo apt-get install -y docker.io docker-compose-v2
fi
sudo systemctl enable --now docker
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
for key in TRADE_HELPER_CODEX_URL TRADE_HELPER_CODEX_TOKEN_FILE TRADE_HELPER_CODEX_MODEL; do
  if [[ "${!key+x}" == x ]]; then
    value="${!key}"
    if [[ "$value" == *$'\n'* || "$value" == *$'\r'* || "$value" == *"'"* || "$value" == *'\' ]]; then
      printf '%s\n' "连接配置 $key 含有不支持的字符" >&2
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
  if [[ -z "$backup_name" ]] && { [[ "$previous" != "$release" ]] ||
    ! old_maintenance -c 'from trade_helper_team.operations import readiness; readiness()'; }; then
    previous_queue="$(old_maintenance -m trade_helper_team.queue_control status)"
    save_upgrade_state "$previous_queue"
  fi
  if [[ -n "$backup_name" && ! -d "$backup_dir/$backup_name" ]]; then
    old_maintenance -m trade_helper_team.queue_control pause
    TRADE_HELPER_RELEASE="$previous" "${compose[@]}" stop proxy web worker
    old_maintenance -m trade_helper_team.backup create "/backups/$backup_name" --offline
    printf '%s\n' "升级前备份：$backup_dir/$backup_name"
  fi
fi
"${compose[@]}" up -d --build
ready=0
ca="$data_dir/team-root.crt"
for _ in $(seq 1 60); do
  if "${compose[@]}" exec -T proxy cat /data/caddy/pki/authorities/local/root.crt >"$ca.new" 2>/dev/null &&
    curl -fsS --noproxy '*' --connect-timeout 3 --cacert "$ca.new" --resolve "$host:443:$bind_ip"       "https://$host/api/v1/health/ready" >/dev/null; then
    mv "$ca.new" "$ca"
    ready=1
    break
  fi
  sleep 2
done
[[ "$ready" == 1 ]] || { "${compose[@]}" ps; printf '%s\n' 'HTTPS 或数据库未就绪，请查看 Compose 日志' >&2; exit 1; }
if [[ "${previous_queue:-}" == running ]]; then
  "${compose[@]}" exec -T web python -m trade_helper_team.queue_control resume
fi
sed '/^TRADE_HELPER_RELEASE=/d' "$env_file" >"$env_file.new"
printf 'TRADE_HELPER_RELEASE=%s\n' "$release" >>"$env_file.new"
mv "$env_file.new" "$env_file"
finish_upgrade
printf '%s\n' "访问 https://$host/setup" "根证书 $ca"
if [[ -t 1 ]]; then
  "${compose[@]}" exec web python -m trade_helper_team.admin_setup || true
fi
printf '%s\n' "邮箱和 Codex 助手需使用实际账号单独配置。"
