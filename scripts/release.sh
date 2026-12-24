#!/usr/bin/env bash
# Build release archives and a SHA256SUMS file into dist/.
#
#   BLENDER_PATH=/path/to/blender scripts/release.sh   # this machine's platform
#   On macOS this builds a universal binary (Apple Silicon + Intel) with lipo.
#
# Builds use --locked so the dependency set is exactly Cargo.lock.
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ -d tests/proof ]]; then python3 scripts/proof.py check --fresh; fi   # the recorded runs are of this exact code
VERSION=$(sed -n 's/^version = "\(.*\)"/\1/p' Cargo.toml | head -1)
BL=${BLENDER_PATH:-blender}
if [[ $(uname -s) == Darwin ]]; then BL=${BLENDER_PATH:-/Applications/Blender.app/Contents/MacOS/Blender}; fi
"$BL" --background --factory-startup --command extension validate addon/gpu_mcp_bridge
grep -Fxq "version = \"$VERSION\"" addon/gpu_mcp_bridge/blender_manifest.toml \
  && grep -Fxq "VERSION = \"$VERSION\"" addon/gpu_mcp_bridge/__init__.py \
  || { echo "Add-on version must match Cargo.toml ($VERSION)" >&2; exit 1; }
DIST=dist/$VERSION
rm -rf "$DIST" && mkdir -p "$DIST"
export SOURCE_DATE_EPOCH=${SOURCE_DATE_EPOCH:-$(git log -1 --format=%ct 2>/dev/null || date +%s)}

package() { # name binary
  local name=$1 bin=$2 stage
  stage=$(mktemp -d)
  mkdir -p "$stage/$name/scripts"
  cp "$bin" README.md LICENSE SECURITY.md "$stage/$name/"
  cp scripts/screenplay.py "$stage/$name/scripts/"
  tar -C "$stage" --sort=name --owner=0 --group=0 --numeric-owner --mtime="@$SOURCE_DATE_EPOCH" \
    -czf "$DIST/$name.tar.gz" "$name" 2>/dev/null \
    || tar -C "$stage" -czf "$DIST/$name.tar.gz" "$name"   # BSD tar on macOS
  rm -rf "$stage"
}

case "$(uname -s)" in
  Darwin)
    rustup target add aarch64-apple-darwin x86_64-apple-darwin >/dev/null
    cargo build --release --locked --target aarch64-apple-darwin
    cargo build --release --locked --target x86_64-apple-darwin
    mkdir -p target/universal
    lipo -create -output target/universal/blender-gpu-mcp \
      target/aarch64-apple-darwin/release/blender-gpu-mcp target/x86_64-apple-darwin/release/blender-gpu-mcp
    lipo -info target/universal/blender-gpu-mcp
    package "blender-gpu-mcp-$VERSION-macos-universal" target/universal/blender-gpu-mcp
    ;;
  Linux)
    cargo build --release --locked
    package "blender-gpu-mcp-$VERSION-linux-$(uname -m)" target/release/blender-gpu-mcp
    ;;
  MINGW*|MSYS*|CYGWIN*)
    cargo build --release --locked
    package "blender-gpu-mcp-$VERSION-windows-x86_64" target/release/blender-gpu-mcp.exe
    ;;
esac

# The Blender add-on (live mode) is plain Python: no native code inside.
( cd addon && zip -qrX "../$DIST/gpu_mcp_bridge-$VERSION.zip" gpu_mcp_bridge -x '*/__pycache__/*' )
"$BL" --background --factory-startup --command extension validate "$DIST/gpu_mcp_bridge-$VERSION.zip"

( cd "$DIST" && if command -v sha256sum >/dev/null; then sha256sum ./*.tar.gz ./*.zip; else shasum -a 256 ./*.tar.gz ./*.zip; fi ) > "$DIST/SHA256SUMS"
cat "$DIST/SHA256SUMS"
echo "Release files in $DIST"
