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
fail() { echo "$*" >&2; exit 1; }
[[ $# == 1 || ( $# == 2 && $2 == --addon ) ]] || fail "usage: install.sh RELEASE_DIR [--addon]"
cd "$DIR"
[[ -f SHA256SUMS ]] || fail "SHA256SUMS missing"
if command -v sha256sum >/dev/null; then sha=(sha256sum); else sha=(shasum -a 256); fi
"${sha[@]}" --check --ignore-missing SHA256SUMS

# --ignore-missing permits downloads for one platform. Require each requested file by exact name and digest.
verify() {
  local entry
  [[ -f "$1" ]] || fail "$1 missing"
  entry=$("${sha[@]}" "./$1")
  grep -Fxq "$entry" SHA256SUMS || fail "$1 not listed with its checksum in SHA256SUMS"
}

case "$(uname -s)" in Darwin) plat=macos-universal;; Linux) plat="linux-$(uname -m)";; *) echo "use the Windows zip by hand" >&2; exit 1;; esac
archives=(blender-gpu-mcp-*-"$plat".tar.gz)
[[ ${#archives[@]} == 1 && -f ${archives[0]} ]] || fail "Expected one $plat archive"
archive=${archives[0]}
version=${archive#blender-gpu-mcp-}
version=${version%-$plat.tar.gz}
verify "$archive"
if [[ ${2:-} == --addon ]]; then
  zip=gpu_mcp_bridge-$version.zip
  verify "$zip"
  BL=${BLENDER_PATH:-blender}
  if [[ $(uname -s) == Darwin ]]; then BL=${BLENDER_PATH:-/Applications/Blender.app/Contents/MacOS/Blender}; fi
  BGMCP_VERSION="$version" "$BL" --background --factory-startup --python-exit-code 1 --python-expr '
import os, sys, tomllib, zipfile
with zipfile.ZipFile(sys.argv[-1]) as archive:
    manifest = tomllib.loads(archive.read("gpu_mcp_bridge/blender_manifest.toml").decode())
    version = os.environ["BGMCP_VERSION"]
    module = archive.read("gpu_mcp_bridge/__init__.py").decode().splitlines()
    if (manifest["id"] != "gpu_mcp_bridge" or manifest["version"] != version
            or f"VERSION = \"{version}\"" not in module):
        raise ValueError("Add-on id or version mismatch")
' --command extension validate "$PWD/$zip"
fi

tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
member=${archive%.tar.gz}/blender-gpu-mcp
tar -C "$tmp" -xzf "$archive" "$member"
binary="$tmp/$member"
[[ -f "$binary" && ! -L "$binary" ]] || fail "Missing binary in $archive"
if [[ $(uname -s) == Darwin ]]; then xattr -d com.apple.quarantine "$binary" 2>/dev/null || true; fi
reported=$("$binary" --version)
[[ "$reported" == "blender-gpu-mcp $version" ]] || fail "Binary version mismatch: $reported"

if [[ ${2:-} == --addon ]]; then
  # Load existing preferences when saving. Blender may return zero even if saving failed.
  "$BL" --background --command extension install-file --repo user_default --enable "$PWD/$zip"
  "$BL" --background --python-exit-code 1 --python-expr '
import addon_utils, sys
name = "bl_ext.user_default.gpu_mcp_bridge"
if addon_utils.check(name) != (True, True) or sys.modules[name].VERSION != sys.argv[-1]:
    raise RuntimeError("GPU MCP Bridge not enabled at the requested version after restart. Check Blender preferences.")
' -- "$version"
fi

mkdir -p "$HOME/.local/bin"
install -m 0755 "$binary" "$HOME/.local/bin/blender-gpu-mcp"
echo "Installed $HOME/.local/bin/blender-gpu-mcp ($reported)"

if [[ "${2:-}" == "--addon" ]]; then
  "$HOME/.local/bin/blender-gpu-mcp" token
fi
