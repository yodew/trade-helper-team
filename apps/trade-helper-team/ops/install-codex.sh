#!/usr/bin/env bash
set -euo pipefail
target="${1:?请指定团队专用的 Codex 安装路径}"
version=0.171.0
case "$(uname -s):$(uname -m)" in
  Darwin:arm64)
    asset=codex-package-aarch64-apple-darwin
    sha=58c88032ec446e72922d911d8f03773102da20c16a6059cf21f6744bce57f210
    ;;
  Linux:aarch64|Linux:arm64)
    asset=codex-package-aarch64-unknown-linux-musl
    sha=d8c43bee6cf11b01eb18b95f4d7961092bc40228180808859e70dabb7784c1c9
    ;;
  Linux:x86_64)
    asset=codex-package-x86_64-unknown-linux-musl
    sha=8391d67757496bfd14893eca6cbf0c96994bf2627566ff1f018f70600c9ef6b3
    ;;
  *) printf '%s\n' '没有适用的 Codex 安装包' >&2; exit 2 ;;
esac
bin_dir="$(dirname "$target")"
helpers=(codex-code-mode-host codex-exec-server)
# An older installation can report the right version but lack the tool runtime.
complete_install() {
  local helper
  for helper in "${helpers[@]}"; do
    [[ -f "$bin_dir/$helper" && -s "$bin_dir/$helper" && -x "$bin_dir/$helper" ]] || return 1
  done
  [[ -f "$target" && -x "$target" && "$("$target" --version)" == "codex-cli $version" ]]
}
if complete_install; then exit 0; fi

mkdir -p "$bin_dir"
work_dir="$(mktemp -d "$bin_dir/.codex-install.XXXXXXXX")"
trap 'rm -rf "$work_dir"' EXIT
curl -fsSL --retry 3 --max-time 240 "https://github.com/openai/codex/releases/download/rust-v$version/$asset.tar.gz" -o "$work_dir/codex.tar.gz"
if command -v sha256sum >/dev/null; then
  printf '%s  %s\n' "$sha" "$work_dir/codex.tar.gz" | sha256sum -c -
else
  printf '%s  %s\n' "$sha" "$work_dir/codex.tar.gz" | shasum -a 256 -c -
fi
tar -xzf "$work_dir/codex.tar.gz" -C "$work_dir" bin/codex "${helpers[@]/#/bin/}"
for file in codex "${helpers[@]}"; do
  [[ -f "$work_dir/bin/$file" && -s "$work_dir/bin/$file" ]]
  chmod 0755 "$work_dir/bin/$file"
done
[[ "$("$work_dir/bin/codex" --version)" == "codex-cli $version" ]]
# Publish the entrypoint last. Do not replace identical files in a running installation.
for file in "${helpers[@]}" codex; do
  dest="$bin_dir/$file"
  if [[ "$file" == codex ]]; then dest="$target"; fi
  if [[ -x "$dest" ]] && cmp -s "$work_dir/bin/$file" "$dest"; then continue; fi
  mv -f "$work_dir/bin/$file" "$dest"
done
complete_install
