# Production directory and database checks shared by both installers.
die() {
  printf '%s\n' "$*" >&2
  exit 1
}

persistent_path() {
  case "$1/" in
    /tmp/*|/private/tmp/*|/var/tmp/*|/private/var/tmp/*|/var/folders/*|/private/var/folders/*|/run/*|/var/run/*|/dev/shm/*|*/Library/Caches/*)
      die "生产数据和备份禁止放在临时目录：$1" ;;
  esac
}

existing_cluster() {
  local cluster="$data_dir/postgres"
  [[ ! -L "$cluster" && ! -L "$data_dir/keys" ]] ||
    die 'PostgreSQL 数据和密钥目录必须是实际目录。'
  if [[ "$platform" == Linux ]]; then
    sudo sh -c 'test -s "$1/PG_VERSION" && test -s "$1/global/pg_control" &&
      test -d "$1/base" && test -d "$1/pg_wal"' sh "$cluster" ||
      die "已有实例的 PostgreSQL 数据目录缺失或不可读：$cluster"
  else
    [[ -s "$cluster/PG_VERSION" && -s "$cluster/global/pg_control" &&
       -d "$cluster/base" && -d "$cluster/pg_wal" ]] ||
      die "已有实例的 PostgreSQL 数据目录缺失或不可读：$cluster"
  fi
  [[ -d "$data_dir/resources" && ! -L "$data_dir/resources" &&
     -s "$data_dir/keys/mail.key" && ! -L "$data_dir/keys/mail.key" ]] ||
    die "已有实例的 PostgreSQL、资源目录或邮件密钥缺失，请找回原数据或从备份恢复。"
  [[ "$platform" != Linux || -s "$data_dir/compose.env" ]] ||
    die "已有实例缺少 compose.env，请恢复原部署配置。"
}

check_backup_volume() {
  local data_device backup_device
  if [[ "$platform" == Darwin ]]; then
    data_device="$(stat -f '%d' "$data_dir")"
    backup_device="$(stat -f '%d' "$backup_dir")"
  else
    data_device="$(stat -c '%d' "$data_dir")"
    backup_device="$(stat -c '%d' "$backup_dir")"
    case "$(stat -f -c '%T' "$data_dir") $(stat -f -c '%T' "$backup_dir")" in
      *tmpfs*|*ramfs*) die '生产数据和备份必须位于持久存储。' ;;
    esac
  fi
  [[ "$data_device" != "$backup_device" && -w "$backup_dir" ]] ||
    die "备份目录必须位于已挂载、可写且与数据目录不同的卷：$backup_dir"
}

check_installation() {
  local recorded
  persistent_path "$data_dir"
  persistent_path "$backup_dir"
  case "$backup_dir/" in "$data_dir/"*) die '备份目录不能放在生产数据目录内。' ;; esac
  case "$data_dir/" in "$backup_dir/"*) die '生产数据目录不能放在备份目录内。' ;; esac
  check_backup_volume
  if [[ -f "$registry_dir/installation" ]]; then
    recorded="$(cat "$registry_dir/installation")"
    [[ "$recorded" == "$data_dir" ]] ||
      die "此部署账号已绑定数据目录 $recorded，请用该目录升级。"
    [[ -s "$data_dir/release-version" || -s "$data_dir/initializing" ]] ||
      die "已绑定的数据目录缺少部署记录，请检查挂载或恢复备份：$data_dir"
  fi
  if [[ -s "$data_dir/release-version" ]]; then
    [[ "$init_new" == 0 ]] || die '已有部署，请去掉 --init-new 后升级。'
    existing_cluster
  elif [[ "$init_new" != 1 ]]; then
    die "没有找到原部署版本。请提供原数据目录。全新部署请显式使用 --init-new。"
  elif [[ -s "$data_dir/initializing" ]]; then
    [[ "$(cat "$data_dir/initializing")" == "$data_dir" ]] ||
      die '此目录包含另一个实例的首次部署记录。'
  elif [[ -n "$(find "$data_dir" -mindepth 1 -maxdepth 1 -print -quit)" ]]; then
    die "首次安装只接受空目录。此目录包含现有数据：$data_dir"
  fi
}

begin_installation() {
  mkdir -p "$registry_dir"
  if ! mkdir "$registry_dir/install.lock" 2>/dev/null; then
    die "存在安装或升级锁：$registry_dir/install.lock。请先确认上一次安装已经结束。"
  fi
  trap 'rmdir "$registry_dir/install.lock"' EXIT
  check_installation
  if [[ ! -s "$data_dir/release-version" && ! -s "$data_dir/initializing" ]]; then
    printf '%s\n' "$data_dir" >"$data_dir/initializing"
  fi
  printf '%s\n' "$data_dir" >"$registry_dir/installation.new"
  mv "$registry_dir/installation.new" "$registry_dir/installation"
}

# Executed with the installed application's database configuration, including on upgrade.
identity_probe='
from sqlalchemy import text
from trade_helper_team.database import database
with database().connect() as connection:
    print(connection.execute(text("""
        SELECT system_identifier::text || chr(58) || oid::text
        FROM pg_control_system(), pg_database WHERE datname=current_database()
    """)).scalar_one())
'

bind_database() {
  local identity="$1" key_digest fingerprint file
  [[ "$identity" =~ ^[0-9]+:[0-9]+$ ]] || die '无法核对原数据库身份。'
  if command -v sha256sum >/dev/null; then
    key_digest="$(sha256sum <"$data_dir/keys/mail.key")"
  else
    key_digest="$(shasum -a 256 <"$data_dir/keys/mail.key")"
  fi
  fingerprint="$identity ${key_digest%% *}"
  for file in "$data_dir/database-identity" "$registry_dir/database-identity"; do
    if [[ -e "$file" ]]; then
      [[ "$(cat "$file")" == "$fingerprint" ]] ||
        die '数据库身份或邮件密钥与原实例不符，请核对数据卷并恢复原配置。'
    fi
  done
  for file in "$data_dir/database-identity" "$registry_dir/database-identity"; do
    if [[ ! -e "$file" ]]; then
      printf '%s\n' "$fingerprint" >"$file.new"
      mv "$file.new" "$file"
    fi
  done
}
