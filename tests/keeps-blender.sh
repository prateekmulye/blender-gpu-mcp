#!/usr/bin/env bash
# Starts the real Blender with tests/keeps.py loaded first, so a normal
# test run also asks every setter for one setting at a time. See that file.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
args=()
for a in "$@"; do
  [[ "$a" == "--python" && "$*" == *headless.py* ]] && args+=(--python "$here/keeps.py")
  args+=("$a")
done
exec "${TRACED_BLENDER:?set TRACED_BLENDER to Blender}" "${args[@]}"
