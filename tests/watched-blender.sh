#!/usr/bin/env bash
# Starts the real Blender with a watcher from tests/ loaded first (WATCHED_BY),
# so a normal test run also records what that watcher looks for.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
args=()
for a in "$@"; do
  [[ "$a" == "--python" && "$*" == *headless.py* ]] && args+=(--python "$here/${WATCHED_BY:?}")
  args+=("$a")
done
exec "${TRACED_BLENDER:?set TRACED_BLENDER to Blender}" "${args[@]}"
