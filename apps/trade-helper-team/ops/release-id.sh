#!/usr/bin/env bash
set -euo pipefail
app_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
release="$(cat "$app_dir/server/trade_helper_team/VERSION")"
[[ "$release" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || exit 2
digest=(shasum -a 256)
if command -v sha256sum >/dev/null; then digest=(sha256sum); fi
[[ "$release" =~ ^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$ ]] || exit 2
# Bind the deployment identity to the shipped source, including migration files.
release_hash="$(cd "$app_dir" && {
  find server/trade_helper_team server/migrations web/src ops -type f ! -path '*/__pycache__/*' ! -name '.DS_Store' ! -name '._*' ! -name '*.md'
  printf '%s\n' install.sh .dockerignore server/{alembic.ini,pyproject.toml,uv.lock} web/{index.html,package.json,pnpm-lock.yaml,tsconfig.json,vite.config.ts}
} | LC_ALL=C sort | while IFS= read -r source; do
  "${digest[@]}" "$source" || exit 1
done | "${digest[@]}")"
printf '%s-%s\n' "$release" "${release_hash:0:32}"
