#!/bin/bash
# lesson 44 self-check: gpush retries network errors only (counter in a file: git runs inside $(...) subshells)
A=$(readlink -f "${PILOT_TREE:-$(dirname "$(dirname "$(readlink -f "$0")")")}")
eval "$(sed -n '/^gpush() {/,/^}/p' "$A/sup/prep/publication.sh")"
# Lesson 346: gpush now runs the author self-check before pushing (owner SELFCHECK-APPROVE; audit8 batch 1); this test
# isolates the retry policy, so the self-check is a passing stub here (its own behaviour is tested in test_audit8_b1_prep.py).
author_selfcheck() { return 0; }; publication_gate() { return 0; }; published_head_matches() { return 0; }
# Lease fencing/publication are exercised in test_polish4_c1_execution.py.
# Run the fake git through the wrapper so these assertions still count pushes.
claim_fence() { return 0; }; lease_publish() { "$@"; }
sleep() { :; }; LOG=/dev/null; C=$(mktemp)
echo 0 > "$C"; git() { n=$(( $(cat "$C") + 1 )); echo $n > "$C"; if [ $n -lt 3 ]; then echo "fatal: unable to access 'https://github.com/x': Could not resolve host: github.com"; return 128; fi; return 0; }
gpush -q origin HEAD:x >/dev/null; r1=$?; c1=$(cat "$C")
echo 0 > "$C"; git() { n=$(( $(cat "$C") + 1 )); echo $n > "$C"; echo "! [remote rejected] HEAD -> x (pre-push hook declined) lefthook"; return 1; }
gpush -q origin HEAD:x >/dev/null; r2=$?; c2=$(cat "$C"); rm -f "$C"
[ "$r1" = 0 ] && [ "$c1" = 3 ] && [ "$r2" != 0 ] && [ "$c2" = 1 ] && echo "PASS gpush (network retried, ok on 3rd; hook rejection not retried)" || { echo "FAIL gpush r1=$r1 c1=$c1 r2=$r2 c2=$c2"; exit 1; }
