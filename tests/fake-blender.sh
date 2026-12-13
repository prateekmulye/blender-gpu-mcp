#!/usr/bin/env bash
# Stand-in for the Blender executable in CI/containers: runs the bridge script
# under the official `bpy` wheel (same Blender build, as a Python module).
set -euo pipefail
PY="${BPY_PYTHON:?set BPY_PYTHON to a python with the bpy wheel}"
if [[ "${1:-}" == "--version" ]]; then
  exec "$PY" -c 'import bpy; print("Blender", bpy.app.version_string)'
fi
script=""; rest=()
while [[ $# -gt 0 ]]; do
  case "$1" in
    --python|-P) script="$2"; shift 2;;
    --) shift; rest=("$@"); break;;
    *) shift;;
  esac
done
exec "$PY" "$script" -- "${rest[@]}"
