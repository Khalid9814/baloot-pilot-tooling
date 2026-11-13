#!/bin/bash
# lesson 74: same blocker in differently-worded reviews -> same signature; different blocker -> different signature
A=$(readlink -f "${PILOT_TREE:-$(dirname "$(dirname "$(readlink -f "$0")")")}")
B="$A/sup/block-sig.py"; T=$(mktemp -d); trap 'rm -rf $T' EXIT
cat > $T/a <<'E'
VERDICT: BLOCK
| Required GitHub CI was unverified | **STILL OPEN** — the job [x](https://a/b) remains skipped. |
1. **Required CI remains unverified.** baloot-governance-ci.yml:76 runs it.
E
cat > $T/b <<'E'
VERDICT: BLOCK
| Required GitHub CI was unverified | **STILL OPEN** — still skipped on head 2ce8c4cf ([job](https://c/d)). |
1. **Required CI remains unverified.** The PR is still a draft; different wording here.
E
cat > $T/c <<'E'
VERDICT: BLOCK
1. **The chaos verifier fails at head on the real repo.** scripts/verify-api-runtime-chaos-regression.mjs:63
E
a=$(python3 $B $T/a); b=$(python3 $B $T/b); c=$(python3 $B $T/c); e=$(printf 'VERDICT: BLOCK\nno structured findings\n' > $T/e; python3 $B $T/e)
ok=0
[ -n "$a" ] && [ "$a" = "$b" ] && echo "PASS same blocker, different wording -> same sig ($a)" && ok=$((ok+1))
[ "$a" != "$c" ] && echo "PASS different blocker -> different sig ($c)" && ok=$((ok+1))
[ -z "$e" ] && echo "PASS unstructured review -> no sig (never escalates by accident)" && ok=$((ok+1))
[ $ok = 3 ]
