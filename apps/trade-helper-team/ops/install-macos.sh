#!/usr/bin/env bash
set -euo pipefail
app_dir="$1"
data_dir="$2"
host="$3"
bind_ip="${TRADE_HELPER_BIND_IP:?请从 install.sh 执行办公网络检查}"
restore_source="${4:-}"
account="$(id -un)"
scope="${TRADE_HELPER_LAUNCHD_SCOPE:-system}"
if [[ -s "$data_dir/launchd-scope" && "$(cat "$data_dir/launchd-scope")" != "$scope" ]]; then
  printf '%s\n' '请使用原部署的 launchd 服务范围，避免重复启动同一实例。' >&2
  exit 1
fi
case "$scope" in
  system)
    domain=system
    service_root=/Library/LaunchDaemons
    sudo -v
    ;;
  user)
    domain="gui/$(id -u)"
    service_root="$HOME/Library/LaunchAgents"
    mkdir -p "$service_root"
    ;;
  *) printf '%s\n' 'TRADE_HELPER_LAUNCHD_SCOPE 仅支持 system 或 user' >&2; exit 2 ;;
esac
if [[ "$scope" == user && -e /Library/LaunchDaemons/local.trade-helper-team.db.plist ]] ||
   [[ "$scope" == system && -e "$HOME/Library/LaunchAgents/local.trade-helper-team.db.plist" ]]; then
  printf '%s\n' '另一 launchd 服务范围已有团队版实例，请核对原安装。' >&2
  exit 1
fi
for role in db proxy web worker backup; do
  target="$service_root/local.trade-helper-team.$role.plist"
  if [[ -e "$target" && "$(plutil -extract WorkingDirectory raw "$target")" != "$data_dir/release/server" ]]; then
    printf '%s\n' "检测到其他实例的服务配置，请核对 $target" >&2
    exit 1
  fi
done
printf '%s\n' "$scope" >"$data_dir/launchd-scope"

manage_service() {
  if [[ "$scope" == system ]]; then
    sudo launchctl "$@"
  else
    launchctl "$@"
  fi
}

unload_service() {
  local job="$domain/local.trade-helper-team.$1"
  if manage_service print "$job" >/dev/null 2>&1; then
    manage_service bootout "$job"
    for _ in $(seq 1 35); do
      if ! manage_service print "$job" >/dev/null 2>&1; then return 0; fi
      sleep 1
    done
    printf '%s\n' "等待服务退出超时：$job" >&2
    return 1
  fi
}
bin="/opt/homebrew/bin"
[[ -x "$bin/brew" ]] || {
  printf '%s\n' '首次安装需预先安装 Apple Silicon Homebrew：https://brew.sh/' >&2
  exit 2
}
export PATH="$bin:$HOME/.local/bin:/usr/bin:/bin:/usr/sbin:/sbin:$PATH"
pg_bin="/opt/homebrew/opt/postgresql@16/bin"
dependencies=()
for tool in uv node pnpm; do
  if ! command -v "$tool" >/dev/null; then dependencies+=("$tool"); fi
done
if [[ ! -x "$pg_bin/postgres" ]]; then dependencies+=(postgresql@16); fi
if [[ ! -x "$bin/caddy" ]]; then dependencies+=(caddy); fi
if (( ${#dependencies[@]} )); then
  HOMEBREW_NO_AUTO_UPDATE=1 brew install "${dependencies[@]}"
fi
mkdir -p "$data_dir"/{postgres,socket,logs,caddy,release,services,bin}
platform=Darwin
source "$app_dir/ops/deployment-preflight.sh"
release="${TRADE_HELPER_RELEASE:?请从 install.sh 执行版本检查}"
backup_dir="${TRADE_HELPER_BACKUP_DIR:?Set the backup directory}"
registry_dir="$HOME/.config/trade-helper-team"
server="$data_dir/release/server"
source "$app_dir/ops/upgrade-state.sh"
load_upgrade_state
previous=""
if [[ -s "$data_dir/release-version" ]]; then
  previous="$(cat "$data_dir/release-version")"
  export TRADE_HELPER_DATABASE_URL
  TRADE_HELPER_DATABASE_URL="$("$server/.venv/bin/python" -c 'from urllib.parse import quote; import sys; print("postgresql+psycopg:///" + quote(sys.argv[1]) + "?host=" + quote(sys.argv[2],safe=""))' "$account" "$data_dir/socket")"
fi
if [[ -n "$previous" ]]; then
  check_backup_volume
  identity="$(cd "$server" && "$server/.venv/bin/python" -c "$identity_probe")"
  bind_database "$identity"
  if [[ -z "$backup_name" ]] && { [[ "$previous" != "$release" ]] ||
    ! (cd "$server" && "$server/.venv/bin/python" -c 'from trade_helper_team.operations import readiness; readiness()'); }; then
    previous_queue="$(cd "$server" && "$server/.venv/bin/python" -m trade_helper_team.queue_control status)"
    save_upgrade_state "$previous_queue"
  fi
  if [[ -n "$backup_name" ]]; then
    export TRADE_HELPER_RESOURCE_DIR="$data_dir/resources"
    export TRADE_HELPER_MAIL_KEY_FILE="$data_dir/keys/mail.key"
    snapshot_operation() {
      check_backup_volume
      (cd "$server" && PATH="$pg_bin:$PATH" "$server/.venv/bin/python" -c "$backup_program" "$@")
    }
    (cd "$server" && "$server/.venv/bin/python" -m trade_helper_team.queue_control pause)
    for role in backup proxy web worker; do
      unload_service "$role"
    done
    if [[ ! -e "$backup_dir/$backup_name" && ! -f "$upgrade_state.verified" ]]; then
      snapshot_operation create "$backup_dir/$backup_name" --offline
    fi
    snapshot_operation verify-upgrade "$backup_dir/$backup_name"
    mark_backup_verified
    printf '%s\n' "升级前备份：$backup_dir/$backup_name"
  fi
fi

exclude=(--exclude='._*' --exclude=.DS_Store --exclude='.env*' --exclude=tests --exclude=node_modules --exclude=dist)
rsync -a "${exclude[@]}" --exclude=.venv --exclude=__pycache__ --exclude='.*_cache' "$app_dir/server/" "$data_dir/release/server/"
rsync -a "${exclude[@]}" --exclude=test-results "$app_dir/web/" "$data_dir/release/web/"
(
  cd "$data_dir/release/web"
  pnpm install --frozen-lockfile
  pnpm build
)
(
  cd "$data_dir/release/server"
  uv sync --locked --python 3.12 --no-dev
)
if [[ ! -f "$data_dir/postgres/PG_VERSION" ]]; then
  [[ -s "$data_dir/initializing" && ! -e "$data_dir/release-version" &&
     ! -e "$data_dir/database-identity" && ! -e "$registry_dir/database-identity" ]] ||
    die '原 PostgreSQL 数据缺失，安装已停止。'
  "$pg_bin/initdb" --encoding=UTF8 --no-locale --auth-local=peer --auth-host=scram-sha-256 -D "$data_dir/postgres"
fi
server="$data_dir/release/server"
export TRADE_HELPER_DATABASE_URL
TRADE_HELPER_DATABASE_URL="$("$server/.venv/bin/python" -c 'from urllib.parse import quote; import sys; print("postgresql+psycopg:///" + quote(sys.argv[1]) + "?host=" + quote(sys.argv[2],safe=""))' "$account" "$data_dir/socket")"
export TRADE_HELPER_RESOURCE_DIR="$data_dir/resources"
export TRADE_HELPER_MAIL_KEY_FILE="$data_dir/keys/mail.key"
export TRADE_HELPER_FRONTEND_DIR="$data_dir/release/web/dist"
cat >"$data_dir/services/Caddyfile.template" <<'CADDY'
{
	admin __ADMIN_SOCKET__
	auto_https disable_redirects
	skip_install_trust
	default_sni __HOST__
}
https://__HOST__:8443 {
	bind __BIND_IP__
	tls internal
	@outside not remote_ip private_ranges
	respond @outside 403
	reverse_proxy 127.0.0.1:18080
}
https://localhost:8443 {
	bind 127.0.0.1
	tls internal
	reverse_proxy 127.0.0.1:18080
}
CADDY
"$server/.venv/bin/python" - "$account" "$data_dir" "$pg_bin" "$scope" "$host" "$bind_ip" <<'PY'
import os
import plistlib
import sys
from pathlib import Path
account, raw, pg_bin, scope, host, bind_ip = sys.argv[1:]
root = Path(raw)
server = root / "release/server"
python = str(server / ".venv/bin/python")
previous_worker = root / "services/local.trade-helper-team.worker.plist"
previous_env = {}
if previous_worker.is_file():
    with previous_worker.open("rb") as stream:
        previous_env = plistlib.load(stream).get("EnvironmentVariables", {})
runtime = {}
for setting in (
    "DATABASE_URL", "RESOURCE_DIR", "MAIL_KEY_FILE", "FRONTEND_DIR",
    "BACKUP_DIR", "BACKUP_REQUIRE_MOUNT", "DISK_WARNING_PERCENT",
    "DISK_CRITICAL_PERCENT", "CODEX_URL", "CODEX_MODEL", "CODEX_TOKEN_FILE",
):
    key = "TRADE_HELPER_" + setting
    if key in os.environ or key in previous_env:
        runtime[key] = os.environ.get(key, previous_env.get(key))
runtime["PATH"] = f"{pg_bin}:/opt/homebrew/bin:/usr/bin:/bin"
# launchd does not inherit a terminal locale. On macOS a locale lookup can
# start a thread, which aborts PostgreSQL startup.
environments = {
    "db": {"LC_ALL": "en_US.UTF-8"},
    "proxy": {"XDG_DATA_HOME": str(root / "caddy"), "XDG_CONFIG_HOME": str(root / "services")},
    "web": {**runtime, "TRADE_HELPER_HOST": host, "TRADE_HELPER_BIND_IP": bind_ip, "TRADE_HELPER_HTTPS_PORT": "8443",
            "TRADE_HELPER_PROXY_CONFIG": str(root / "services/Caddyfile")},
    "worker": runtime,
    "backup": {
        "PATH": runtime["PATH"],
        "TRADE_HELPER_DATABASE_URL": runtime["TRADE_HELPER_DATABASE_URL"],
        "TRADE_HELPER_MAIL_KEY_FILE": runtime["TRADE_HELPER_MAIL_KEY_FILE"],
        "TRADE_HELPER_RESOURCE_DIR": runtime["TRADE_HELPER_RESOURCE_DIR"],
        "TRADE_HELPER_DAILY_DIR": str(Path(runtime["TRADE_HELPER_BACKUP_DIR"]) / "daily"),
    },
}
commands = {
    "db": [f"{pg_bin}/postgres", "-D", str(root / "postgres"), "-k", str(root / "socket"), "-h", ""],
    "web": [python, "-m", "uvicorn", "trade_helper_team.main:app", "--host", "127.0.0.1", "--port", "18080"],
    "worker": [python, "-m", "trade_helper_team.supervisor"],
    "backup": [python, "-m", "trade_helper_team.daily_backup", "--watch"],
    "proxy": [python, "-m", "trade_helper_team.lan", "--proxy", str(root)],
}
for role, argv in commands.items():
    label = f"local.trade-helper-team.{role}"
    with (root / "services" / f"{label}.plist").open("wb") as stream:
        plistlib.dump({
            "Label": label, "ProgramArguments": argv,
            **({"UserName": account} if scope == "system" else {}),
            "WorkingDirectory": str(server), "RunAtLoad": True, "KeepAlive": True,
            "EnvironmentVariables": environments[role],
            "StandardOutPath": str(root / "logs" / f"{role}.log"),
            "StandardErrorPath": str(root / "logs" / f"{role}.error.log"),
        }, stream)
PY
load_service() {
  local label="local.trade-helper-team.$1"
  local target="$service_root/$label.plist"
  plutil -lint "$data_dir/services/$label.plist" >/dev/null
  if [[ "$1" == db ]] && cmp -s "$data_dir/services/$label.plist" "$target" &&
     manage_service print "$domain/$label" >/dev/null 2>&1 &&
     "$pg_bin/pg_isready" -h "$data_dir/socket" -d postgres >/dev/null; then
    return 0
  fi
  unload_service "$1"
  if [[ "$scope" == system ]]; then
    sudo install -m 0644 -o root -g wheel "$data_dir/services/$label.plist" "$target"
  else
    install -m 0600 "$data_dir/services/$label.plist" "$target"
  fi
  # bootout may return while launchd is still removing the previous job.
  for _ in $(seq 1 20); do
    if manage_service bootstrap "$domain" "$target"; then return 0; fi
    sleep 1
  done
  printf '%s\n' "无法注册 ${label}，请检查 $target 与系统日志" >&2
  return 1
}
load_service db
db_ready=0
for _ in $(seq 1 60); do
  if "$pg_bin/pg_isready" -h "$data_dir/socket" -d postgres >/dev/null; then db_ready=1; break; fi
  sleep 1
done
[[ "$db_ready" == 1 ]] || die "PostgreSQL 未就绪，请查看 $data_dir/logs/db.error.log"
databases="$("$pg_bin/psql" -h "$data_dir/socket" -d postgres -Atc 'SELECT datname FROM pg_database')"
if ! grep -Fqx "$account" <<<"$databases"; then
  [[ -s "$data_dir/initializing" && ! -e "$data_dir/release-version" &&
     ! -e "$data_dir/database-identity" && ! -e "$registry_dir/database-identity" ]] ||
    die "原数据库缺失：$account"
  "$pg_bin/createdb" -h "$data_dir/socket" "$account"
fi
identity="$(cd "$server" && "$server/.venv/bin/python" -c "$identity_probe")"
bind_database "$identity"
check_backup_volume
if [[ -n "$restore_source" ]]; then
  if [[ ! -f "$data_dir/restore-completed" ]]; then
    (cd "$server" && PATH="$pg_bin:$PATH" "$server/.venv/bin/python" -m trade_helper_team.backup \
      restore "$restore_source" --offline --confirm-empty-target)
    printf '%s\n' "$identity" >"$data_dir/restore-completed"
  fi
  [[ "$(cat "$data_dir/restore-completed")" == "$identity" ]] ||
    die '恢复目标数据库身份不符。'
fi
(cd "$server" && "$server/.venv/bin/alembic" upgrade head)
started_at="$(date +%s)"
load_service web
load_service worker
load_service proxy
# Restore existing local workloads once the service is healthy. The separate
# office-network check below must still succeed for installation to pass.
ca="$data_dir/caddy/caddy/pki/authorities/local/root.crt"
ready=0
for _ in $(seq 1 30); do
  if curl -fsS --connect-timeout 3 --max-time 8 --noproxy '*' --cacert "$ca" \
      --resolve "localhost:8443:127.0.0.1" "https://localhost:8443/api/v1/health/ready?workers=true&since=$started_at" >/dev/null 2>&1; then
    ready=1
    break
  fi
  sleep 1
done
[[ "$ready" == 1 ]] || { printf '%s\n' "服务未就绪，请查看 $data_dir/logs" >&2; exit 1; }
(cd "$server" && PATH="$pg_bin:$PATH" TRADE_HELPER_DAILY_DIR="$backup_dir/daily" \
  "$server/.venv/bin/python" -c 'from trade_helper_team.daily_backup import check_configuration; check_configuration()')
load_service backup
manage_service print "$domain/local.trade-helper-team.backup" >/dev/null
if [[ "${previous_queue:-}" == running ]]; then
  (cd "$server" && "$server/.venv/bin/python" -m trade_helper_team.queue_control resume)
fi
finish_upgrade
printf '%s\n' "根证书 $ca"
openssl x509 -in "$ca" -noout -fingerprint -sha256
printf '%s\n' "正在验证办公网入口 https://$host:8443/login 。如 macOS 提示 caddy 接受传入连接，请核对并允许。"
for endpoint in 'api/v1/health/ready?workers=true' login; do
  if ! curl -fsS --connect-timeout 10 --max-time 15 --retry 1 --noproxy '*' --cacert "$ca" \
      --resolve "$host:8443:$bind_ip" "https://$host:8443/$endpoint" >/dev/null; then
    printf '%s\n' "局域网验收未通过。本机服务已运行。请检查 $bind_ip:8443、macOS 防火墙中的 caddy 入站权限和证书，修复后复验。" >&2
    exit 1
  fi
done
printf '%s\n' "访问 https://$host:8443/login" "请在其他办公网设备信任该根证书后验证登录。"
if [[ -n "$restore_source" ]]; then
  printf '%s\n' '恢复完成。投递已暂停，请复核旧账户、客户、附件和待核实邮件。'
elif [[ -z "$previous" ]]; then
  printf '%s\n' "首次设置 https://$host:8443/setup"
  if [[ -t 1 ]]; then
    (cd "$server" && "$server/.venv/bin/python" -m trade_helper_team.admin_setup) || true
  fi
fi
