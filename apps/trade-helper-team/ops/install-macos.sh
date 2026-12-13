#!/usr/bin/env bash
set -euo pipefail
app_dir="$1"
data_dir="$2"
host="$3"
uid="$(id -u)"
account="$(id -un)"
bin="/opt/homebrew/bin"
[[ -x "$bin/brew" ]] || {
  printf '%s\n' '首次安装需预先安装 Apple Silicon Homebrew：https://brew.sh/' >&2
  exit 2
}
export PATH="$bin:/usr/bin:/bin:/usr/sbin:/sbin"
HOMEBREW_NO_AUTO_UPDATE=1 brew install uv node postgresql@16 caddy
if ! command -v pnpm >/dev/null; then HOMEBREW_NO_AUTO_UPDATE=1 brew install pnpm; fi
pg_bin="/opt/homebrew/opt/postgresql@16/bin"
mkdir -p "$data_dir"/{postgres,socket,logs,caddy,release,services,bin}
platform=Darwin
source "$app_dir/ops/deployment-preflight.sh"
release="${TRADE_HELPER_RELEASE:-0.1.0}"
backup_dir="${TRADE_HELPER_BACKUP_DIR:?Set the mounted backup directory}"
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
    for role in proxy web worker; do
      if sudo launchctl print "system/local.trade-helper-team.$role" >/dev/null 2>&1; then
        sudo launchctl bootout "system/local.trade-helper-team.$role"
      fi
    done
    if [[ ! -e "$backup_dir/$backup_name" && ! -f "$upgrade_state.verified" ]]; then
      snapshot_operation create "$backup_dir/$backup_name" --offline
    fi
    snapshot_operation verify-upgrade "$backup_dir/$backup_name"
    mark_backup_verified
    printf '%s\n' "升级前备份：$backup_dir/$backup_name"
  fi
fi

rsync -a --exclude='._*' --exclude=.DS_Store --exclude=.venv --exclude=node_modules --exclude=dist --exclude=__pycache__   "$app_dir/server/" "$data_dir/release/server/"
rsync -a --exclude='._*' --exclude=.DS_Store --exclude=node_modules --exclude=dist --exclude=test-results   "$app_dir/web/" "$data_dir/release/web/"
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
export TRADE_HELPER_CODEX_URL="${TRADE_HELPER_CODEX_URL:-}"
export TRADE_HELPER_CODEX_MODEL="${TRADE_HELPER_CODEX_MODEL:-}"
export TRADE_HELPER_CODEX_TOKEN_FILE="${TRADE_HELPER_CODEX_TOKEN_FILE:-}"
cat >"$data_dir/services/Caddyfile" <<CADDY
{
  auto_https disable_redirects
  skip_install_trust
}
https://$host:8443 {
  tls internal
  reverse_proxy 127.0.0.1:18080
}
CADDY
"$server/.venv/bin/python" - "$account" "$data_dir" "$pg_bin" <<'PY'
import os
import plistlib
import sys
from pathlib import Path
account, raw, pg_bin = sys.argv[1:]
root = Path(raw)
server = root / "release/server"
python = str(server / ".venv/bin/python")
runtime = {key: value for key, value in os.environ.items() if key.startswith("TRADE_HELPER_")}
runtime["PATH"] = f"{pg_bin}:/opt/homebrew/bin:/usr/bin:/bin"
commands = {
    "db": [f"{pg_bin}/postgres", "-D", str(root / "postgres"), "-k", str(root / "socket"), "-h", ""],
    "web": [python, "-m", "uvicorn", "trade_helper_team.main:app", "--host", "127.0.0.1", "--port", "18080"],
    "worker": [python, "-m", "trade_helper_team.supervisor"],
    "proxy": ["/opt/homebrew/bin/caddy", "run", "--config", str(root / "services/Caddyfile")],
}
for role, argv in commands.items():
    label = f"local.trade-helper-team.{role}"
    with (root / "services" / f"{label}.plist").open("wb") as stream:
        plistlib.dump({
            "Label": label, "ProgramArguments": argv, "UserName": account,
            "WorkingDirectory": str(server), "RunAtLoad": True, "KeepAlive": True,
            "EnvironmentVariables": runtime | {"XDG_DATA_HOME": str(root / "caddy")},
            "StandardOutPath": str(root / "logs" / f"{role}.log"),
            "StandardErrorPath": str(root / "logs" / f"{role}.error.log"),
        }, stream)
PY
load_service() {
  local label="local.trade-helper-team.$1"
  local target="/Library/LaunchDaemons/$label.plist"
  if sudo launchctl print "system/$label" >/dev/null 2>&1; then
    sudo launchctl bootout "system/$label"
  fi
  sudo install -m 0644 -o root -g wheel "$data_dir/services/$label.plist" "$target"
  # bootout may return while launchd is still removing the previous job.
  for _ in $(seq 1 20); do
    if sudo launchctl bootstrap system "$target"; then return 0; fi
    sleep 1
  done
  printf '%s\n' "无法注册 $label，请检查 $target 与系统日志" >&2
  return 1
}
load_service db
for _ in $(seq 1 60); do
  if "$pg_bin/pg_isready" -h "$data_dir/socket" -d postgres >/dev/null; then break; fi
  sleep 1
done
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
(cd "$server" && "$server/.venv/bin/alembic" upgrade head)
started_at="$(date +%s)"
load_service web
load_service worker
load_service proxy
ready=0
for _ in $(seq 1 30); do
  if curl -fsS --connect-timeout 3 --noproxy '*' --cacert "$data_dir/caddy/caddy/pki/authorities/local/root.crt" \
      --resolve "$host:8443:127.0.0.1" "https://$host:8443/api/v1/health/ready?workers=true&since=$started_at" >/dev/null 2>&1; then
    ready=1
    break
  fi
  sleep 1
done
[[ "$ready" == 1 ]] || { printf '%s\n' "服务未就绪，请查看 $data_dir/logs" >&2; exit 1; }
if [[ "${previous_queue:-}" == running ]]; then
  (cd "$server" && "$server/.venv/bin/python" -m trade_helper_team.queue_control resume)
fi
finish_upgrade
printf '%s\n' "访问 https://$host:8443/login" "根证书 $data_dir/caddy/caddy/pki/authorities/local/root.crt"
if [[ -z "$previous" ]]; then
  printf '%s\n' "首次设置 https://$host:8443/setup"
  if [[ -t 1 ]]; then
    (cd "$server" && "$server/.venv/bin/python" -m trade_helper_team.admin_setup) || true
  fi
fi
