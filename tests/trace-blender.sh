#!/usr/bin/env bash
# Starts the real Blender with tests/trace_effects.py loaded first, so a normal
# test run also writes down what every tool changed. See that file.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
args=()
for a in "$@"; do
  [[ "$a" == "--python" && "$*" == *headless.py* ]] && args+=(--python "$here/trace_effects.py")
  args+=("$a")
done
exec "${TRACED_BLENDER:?set TRACED_BLENDER to Blender}" "${args[@]}"
