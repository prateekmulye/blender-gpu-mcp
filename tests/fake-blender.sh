#!/usr/bin/env bash
# Stand-in for the Blender executable in CI/containers: runs the bridge script
# under the official `bpy` wheel (same Blender build, as a Python module).
set -euo pipefail
PY="${BPY_PYTHON:?set BPY_PYTHON to a python with the bpy wheel}"
if [[ "${1:-}" == "--version" ]]; then
  exec "$PY" -c 'import bpy; print("Blender", bpy.app.version_string)'
fi
script=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --python|-P) script="$2"; shift 2;;
    --) shift; break;;
    *) shift;;
  esac
done
# Real Blender has bpy loaded before the script runs, so `import bmesh` works first.
exec "$PY" -c 'import bpy, os, runpy, sys
script = sys.argv[1]
sys.argv = [script] + sys.argv[2:]
sys.path.insert(0, os.path.dirname(os.path.abspath(script)))
runpy.run_path(script, run_name="__main__")' "$script" -- "$@"
