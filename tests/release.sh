#!/usr/bin/env bash
# Run with BLENDER_PATH=/path/to/blender bash tests/release.sh.
# Build real archives in a disposable copy. Never use the caller's Blender profile.
set -euo pipefail
cd "$(dirname "$0")/.."
work=$(mktemp -d "${TMPDIR:-/tmp}/bgmcp.XXXXXXXX")
trap 'rm -rf "$work"' EXIT
export CARGO_HOME=${CARGO_HOME:-$HOME/.cargo} RUSTUP_HOME=${RUSTUP_HOME:-$HOME/.rustup}
export SOURCE_DATE_EPOCH=$(date +%s)
cp -R addon scripts src crates skills agents build.rs Cargo.toml Cargo.lock README.md LICENSE SECURITY.md "$work/"
cd "$work"

profile() {
  HOME=$(mktemp -d "$work/home.XXXXXXXX")
  export HOME XDG_CONFIG_HOME="$HOME/config" XDG_CACHE_HOME="$HOME/cache"
  export BLENDER_USER_RESOURCES="$HOME/resources" BLENDER_USER_CONFIG="$HOME/prefs"
  export BLENDER_USER_EXTENSIONS="$HOME/extensions" BLENDER_USER_SCRIPTS="$HOME/scripts"
  export BLENDER_USER_DATAFILES="$HOME/datafiles"
  mkdir -p "$XDG_CONFIG_HOME" "$XDG_CACHE_HOME" "$BLENDER_USER_RESOURCES" "$BLENDER_USER_CONFIG" \
    "$BLENDER_USER_EXTENSIONS" "$BLENDER_USER_SCRIPTS" "$BLENDER_USER_DATAFILES"
  cli="$HOME/.local/bin/bevel"
  token="$XDG_CONFIG_HOME/bevel/token"
  if [[ $(uname -s) == Darwin ]]; then token="$HOME/Library/Application Support/bevel/token"; fi
}

reject() {
  local reason=$1
  shift
  if "$@" >log 2>&1; then cat log; echo "unexpected success: $*" >&2; exit 1; fi
  # Blender echoes the Python expression after any exception. Match the actual exception, not its source.
  grep -Fm1 "$reason" log || { cat log; exit 1; }
  [[ ! -e "$cli" && ! -e "$token" ]] || { echo "installer changed CLI or token on failure" >&2; exit 1; }
}

checksums() {
  if command -v sha256sum >/dev/null; then sha256sum "$@"; else shasum -a 256 "$@"; fi
}

profile
manifest=addon/gpu_mcp_bridge/blender_manifest.toml
cp "$manifest" original.toml
sed 's/^tagline = .*/tagline = "This tagline deliberately exceeds the maximum length of sixty-four characters"/' \
  original.toml > "$manifest"
reject "$manifest" scripts/release.sh
cp original.toml "$manifest"
# Force a packaging error independent of source validation.
ZIPOPT='-x gpu_mcp_bridge/blender_manifest.toml' reject 'no manifest' scripts/release.sh
scripts/release.sh
dist=$(dirname dist/*/SHA256SUMS)
zip=$(basename "$dist"/*.zip)
mkdir partial
cp "$dist"/*.tar.gz "$dist/SHA256SUMS" partial/

profile
reject "$zip missing" scripts/install.sh partial --addon
profile
scripts/install.sh partial
[[ -x "$cli" && ! -e "$token" ]]

# Clients set up before the rename start the old command: it must run the new program.
[[ ! -e "$HOME/.local/bin/blender-gpu-mcp" ]] || { echo "a new install made the old command" >&2; exit 1; }
printf '#!/bin/sh\necho old\n' > "$HOME/.local/bin/blender-gpu-mcp"
chmod +x "$HOME/.local/bin/blender-gpu-mcp"
scripts/install.sh partial
[[ "$("$HOME/.local/bin/blender-gpu-mcp" --version)" == "$("$cli" --version)" ]] || { echo "the old command does not start bevel" >&2; exit 1; }

profile
cp "$dist/$zip" partial/
grep 'zip' "$dist/SHA256SUMS" > partial/SHA256SUMS
reject 'not listed' scripts/install.sh partial --addon
profile
grep 'tar.gz' "$dist/SHA256SUMS" > partial/SHA256SUMS
reject 'not listed' scripts/install.sh partial --addon
profile
cp "$dist/SHA256SUMS" partial/
printf 'corrupt' >> "partial/$zip"
reject "$zip" scripts/install.sh partial --addon

# A valid, checksummed ZIP can still contain the wrong add-on version.
reject_version() {
  profile
  (cd addon && zip -qrX "../partial/$zip" gpu_mcp_bridge)
  (cd partial && checksums ./*.tar.gz ./*.zip > SHA256SUMS)
  reject 'ValueError: Add-on id or version mismatch' scripts/install.sh partial --addon
  [[ ! -e "$BLENDER_USER_EXTENSIONS/user_default/gpu_mcp_bridge" ]]
}
sed 's/^version = .*/version = "999.0.0"/' original.toml > "$manifest"
reject 'Add-on version must match' scripts/release.sh
reject_version
cp original.toml "$manifest"
sed 's/^VERSION = .*/VERSION = "999.0.0"/' addon/gpu_mcp_bridge/__init__.py > stale.py
mv stale.py addon/gpu_mcp_bridge/__init__.py
reject 'Add-on version must match' scripts/release.sh
reject_version

profile
archive=$(basename "$dist"/*.tar.gz)
name=${archive%.tar.gz}
renamed=${name/$(basename "$dist")/999.0.0}
mkdir mismatch
tar -C mismatch -xzf "$dist/$archive"
# Release users need the same screenplay CLI as source-checkout users.
[[ -f "mismatch/$name/scripts/screenplay.py" ]] || { echo "Archive is missing scripts/screenplay.py" >&2; exit 1; }
cmp scripts/screenplay.py "mismatch/$name/scripts/screenplay.py"
(cd mismatch && mv "$name" "$renamed" && tar -czf "$renamed.tar.gz" "$renamed" && checksums ./*.tar.gz > SHA256SUMS)
reject 'Binary version mismatch' scripts/install.sh mismatch

profile
cp "$dist/$archive" mismatch/
(cd mismatch && checksums ./*.tar.gz > SHA256SUMS)
reject 'Expected one' scripts/install.sh mismatch

profile
# Blender can return success even when it cannot replace its preferences file.
mkdir "$BLENDER_USER_CONFIG/userpref.blend"
reject 'RuntimeError: Bevel Bridge not enabled' scripts/install.sh "$dist" --addon

profile
scripts/install.sh "$dist" --addon
[[ -x "$cli" && -s "$token" ]]
BL=${BLENDER_PATH:-blender}
if [[ $(uname -s) == Darwin ]]; then BL=${BLENDER_PATH:-/Applications/Blender.app/Contents/MacOS/Blender}; fi
"$BL" --background --python-exit-code 1 \
  --python-expr 'import bpy, addon_utils
name = "bl_ext.user_default.gpu_mcp_bridge"
assert name in bpy.context.preferences.addons and addon_utils.check(name) == (True, True)'

# Enabling the bridge with factory settings can silently overwrite unrelated preferences.
profile
"$BL" --background --factory-startup --python-exit-code 1 --python-expr 'import bpy
prefs = bpy.context.preferences
prefs.edit.undo_steps = 73
prefs.filepaths.save_version = 4
assert "FINISHED" in bpy.ops.wm.save_userpref()'
for step in install reinstall; do
  scripts/install.sh "$dist" --addon
  "$BL" --background --python-exit-code 1 --python-expr 'import bpy, addon_utils, sys
prefs = bpy.context.preferences
saved = (prefs.edit.undo_steps, prefs.filepaths.save_version)
print(sys.argv[-1], "undo_steps and save_version", saved)
assert saved == (73, 4), f"preferences changed after {sys.argv[-1]}: {saved}"
assert addon_utils.check("bl_ext.user_default.gpu_mcp_bridge") == (True, True)' -- "$step"
done
echo "release and isolated installation checks passed"
