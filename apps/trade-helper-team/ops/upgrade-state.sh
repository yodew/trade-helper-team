# Shared by the Ubuntu and macOS installers. Call only in the target data directory.
upgrade_state="$data_dir/upgrade-state"
previous_queue=""
backup_name=""
backup_program="$(cat "$app_dir/server/trade_helper_team/backup.py")"
backup_program="__package__ = 'trade_helper_team'
$backup_program"

load_upgrade_state() {
  [[ -f "$upgrade_state" ]] || return 0
  local target snapshot_root
  {
    read -r target
    read -r previous_queue
    read -r backup_name
    read -r snapshot_root
  } <"$upgrade_state"
  if [[ "$target" != "$release" || "$snapshot_root" != "$backup_dir" || ! "$previous_queue" =~ ^(paused|running)$ ||
        ! "$backup_name" =~ ^[0-9]{8}T[0-9]{6}Z-[a-zA-Z0-9]+-before-upgrade$ ]]; then
    printf '%s\n' "存在未完成的升级。请使用原目标发布包继续，或在恢复备份后处理 ${upgrade_state}。" >&2
    exit 1
  fi
  if [[ -f "$upgrade_state.verified" && "$(cat "$upgrade_state.verified")" != "$backup_name" ]]; then
    die '升级前快照记录不一致，请保留现场并核对备份。'
  fi
}

save_upgrade_state() {
  previous_queue="$1"
  backup_name="$(date -u +%Y%m%dT%H%M%SZ)-$$-before-upgrade"
  printf '%s\n' "$release" "$previous_queue" "$backup_name" "$backup_dir" >"$upgrade_state.new"
  mv "$upgrade_state.new" "$upgrade_state"
  sync
}

mark_backup_verified() {
  printf '%s\n' "$backup_name" >"$upgrade_state.verified.new"
  mv "$upgrade_state.verified.new" "$upgrade_state.verified"
  sync
}

finish_upgrade() {
  check_backup_volume
  printf '%s\n' "$backup_dir" >"$data_dir/backup-directory.new"
  mv "$data_dir/backup-directory.new" "$data_dir/backup-directory"
  if [[ "$backup_device_mode" == external ]]; then
    touch "$data_dir/backup-external"
  else
    rm -f "$data_dir/backup-external"
  fi
  printf '%s\n' "$release" >"$data_dir/release-version.new"
  mv "$data_dir/release-version.new" "$data_dir/release-version"
  rm -f "$upgrade_state" "$upgrade_state.verified" "$data_dir/initializing"
}
