#!/usr/bin/env bash
# Verify a downloaded release against SHA256SUMS, then install blender-gpu-mcp.
#
#   scripts/install.sh DIR [--addon]
#
# DIR holds the release archive(s) and SHA256SUMS. Nothing is installed unless
# every file present matches its checksum. --addon also installs the GPU MCP
# Bridge add-on into Blender (only needed for live mode).
set -euo pipefail
DIR=${1:?usage: install.sh RELEASE_DIR [--addon]}
cd "$DIR"
[[ -f SHA256SUMS ]] || { echo "SHA256SUMS missing" >&2; exit 1; }
if command -v sha256sum >/dev/null; then sha256sum --check --ignore-missing SHA256SUMS
else shasum -a 256 --check --ignore-missing SHA256SUMS; fi

case "$(uname -s)" in Darwin) plat=macos-universal;; Linux) plat="linux-$(uname -m)";; *) echo "use the Windows zip by hand" >&2; exit 1;; esac
archive=$(ls blender-gpu-mcp-*-"$plat".tar.gz | head -1)
grep -q " ./$archive\$" SHA256SUMS || { echo "$archive is not listed in SHA256SUMS" >&2; exit 1; }
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
tar -C "$tmp" -xzf "$archive"
mkdir -p "$HOME/.local/bin"
install -m 0755 "$tmp"/blender-gpu-mcp-*/blender-gpu-mcp "$HOME/.local/bin/blender-gpu-mcp"
if [[ "$(uname -s)" == Darwin ]]; then xattr -d com.apple.quarantine "$HOME/.local/bin/blender-gpu-mcp" 2>/dev/null || true; fi
echo "Installed $HOME/.local/bin/blender-gpu-mcp ($("$HOME/.local/bin/blender-gpu-mcp" --version))"

if [[ "${2:-}" == "--addon" ]]; then
  zip=$(ls gpu_mcp_bridge-*.zip | head -1)
  grep -q " ./$zip\$" SHA256SUMS || { echo "$zip is not listed in SHA256SUMS" >&2; exit 1; }
  BL=${BLENDER_PATH:-/Applications/Blender.app/Contents/MacOS/Blender}
  "$BL" --background --factory-startup --command extension install-file --repo user_default --enable "$PWD/$zip"
  "$HOME/.local/bin/blender-gpu-mcp" token
fi
