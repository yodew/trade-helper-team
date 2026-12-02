#!/usr/bin/env bash
set -euo pipefail
target="$1"
version=0.171.0
case "$(uname -s):$(uname -m)" in
  Darwin:arm64)
    asset=codex-aarch64-apple-darwin
    sha=9414c8c967f110b11e8324c0cfa2b20f012094ef890110a561c92ee535a2681a
    ;;
  Linux:aarch64|Linux:arm64)
    asset=codex-aarch64-unknown-linux-musl
    sha=bcf50b836385e51bd2976ab2bbe92b1b08a1cbe37712eb8dbe378aa78d24871c
    ;;
  Linux:x86_64)
    asset=codex-x86_64-unknown-linux-musl
    sha=01baa2e47809f8597be5b2f8abd4e4dfe3fb5bcb6e504c2fbaaad97056c15e8d
    ;;
  *) printf '%s\n' '没有适用的 Codex 安装包' >&2; exit 2 ;;
esac
if [[ -x "$target" && "$("$target" --version)" == "codex-cli $version" ]]; then exit 0; fi
work_dir="$(mktemp -d)"
trap 'rm -rf "$work_dir"' EXIT
curl -fsSL --retry 3 --max-time 240 "https://github.com/openai/codex/releases/download/rust-v$version/$asset.tar.gz" -o "$work_dir/codex.tar.gz"
if command -v sha256sum >/dev/null; then
  printf '%s  %s\n' "$sha" "$work_dir/codex.tar.gz" | sha256sum -c -
else
  printf '%s  %s\n' "$sha" "$work_dir/codex.tar.gz" | shasum -a 256 -c -
fi
tar -xOf "$work_dir/codex.tar.gz" "$asset" >"$work_dir/codex"
chmod 0755 "$work_dir/codex"
[[ "$("$work_dir/codex" --version)" == "codex-cli $version" ]]
install -m 0755 "$work_dir/codex" "$target"
