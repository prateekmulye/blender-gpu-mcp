#!/bin/bash
# Repeats the planetary addendum's experiments with its own scripts, unchanged.
# run.sh <unpacked Planetary_VFX_Tests> <blender-gpu-mcp binary> <new output folder>
# Needs BLENDER_PATH and Python with Pillow and NumPy. Run nothing else beside the last three: they are timed.
set -u
P=$(realpath "$1") MCP_BINARY=$(realpath "$2") O=$3
export MCP_BINARY BLENDER_PATH
mkdir "$O" || exit 1
O=$(realpath "$O")
t() { n=$1; shift; "$@" >"$O/$n.log" 2>&1; echo "$n exit $?"; }
t precision python3 -B "$P/precision/measure.py" "$O/curve"
t vertex python3 -B "$P/precision/vertex.py" "$O/vertex"
t cap python3 -B "$P/scale/check_cap.py" # exit 1 means the limit was ignored
t reporting python3 -B "$P/scale/check_reporting.py" "$O/reporting"
t reporting_audit "$BLENDER_PATH" -b --factory-startup --disable-autoexec --python-exit-code 1 -P "$P/scale/audit_belt.py" -- "$O/reporting"
t registry python3 -B "$P/registry/catalog.py" --probe "$MCP_BINARY" --out "$O/registry"
t routes python3 -B "$P/discovery.py"
t combined1000 python3 -B "$P/combined.py" "$O/combined1000" 1000
t still python3 -B "$P/flight.py" "$O/still" --width 320 --samples 2
t revision python3 -B "$P/revision.py" "$O/revision"
t million python3 -B "$P/combined.py" "$O/million" 1000000
t sampling python3 -B "$P/sampling/cycles_compare.py" "$O/sampling"
