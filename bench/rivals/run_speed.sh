#!/bin/bash
# One product at a time, order rotated each session. Raw rows per session in $R.
H=$(cd "$(dirname "$0")" && pwd); B=${BLENDER_PATH:-/opt/blender53/blender}; R=${1:?results folder}; mkdir -p $R; chmod 777 $R
P=(ours_c341b40 el4cteo frugal melihbozkurt10 djeada ours_80999d7 frugal_python control)
go(){ local s=$1 n=$2 r=$3; for i in ${!P[@]}; do k=${P[$(((i+s*3)%8))]}; o=$R/$k.n$n.s$s.json
 if [ $k = control ]; then timeout 300 sandbox $B -b --factory-startup -P $H/control.py -- $n $r $o >$o.log 2>&1
 else timeout 400 sandbox python3 $H/speed.py $k $n $r $o >$o.log 2>&1; fi; echo "$(date +%T) s$s n$n $k exit $? $(grep -a median $o.log | tr '\n' '|')"; done; }
go 0 100 7; go 1 100 7; go 2 100 7; go 0 500 5; go 1 1000 5; echo ALLDONE
