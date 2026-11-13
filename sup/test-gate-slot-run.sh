#!/bin/bash
# test: gate_slot_run.py gives a private TMPDIR and removes it on normal exit and on SIGTERM
G="${PILOT_TEST_TOOLS_ROOT:?explicit companion root required}/devtools/gate_slot_run.py"
out=$(python3 $G -- bash -c 'echo $TMPDIR; touch $TMPDIR/x; exit 3'); rc=$?
d=$(echo "$out" | tail -1)
[ "$rc" = 3 ] && [[ "$d" == /tmp/gate-tmp-* ]] && [ ! -e "$d" ] && echo "PASS normal exit (rc=3, $d removed)" || echo "FAIL normal rc=$rc d=$d exists=$([ -e "$d" ] && echo y)"
python3 $G -- bash -c 'echo $TMPDIR > /tmp/gsr-test-dir; sleep 60' & p=$!
sleep 2; d=$(cat /tmp/gsr-test-dir); kill -TERM $p; wait $p; rc=$?
[ ! -e "$d" ] && echo "PASS SIGTERM (rc=$rc, $d removed)" || echo "FAIL SIGTERM rc=$rc $d still exists"
rm -f /tmp/gsr-test-dir
