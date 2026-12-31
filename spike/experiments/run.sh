#!/bin/bash
# run.sh CANDIDATE SCRIPT  (candidate: oracle hw hook)
W=$HOME/w; b=base; [ $1 = hook ] && b=spyc; [ $1 = rec -o $1 = stepi ] && b=hook
export SRC=$W/cpython OUT=$W/bench/out/$1.$2 PYTHONHASHSEED=0; mkdir -p $W/bench/out
printf '%-7s' $1; timeout ${T:-60} gdb -q -nx -batch -x $W/bench/$1.py --args $W/py-$b/bin/python3.15 $W/ex/$2.py 2>&1 | grep -E 'RESULT|Error|error|Traceback' | grep -v SIGTERM || echo "$2 TIMEOUT/none"
