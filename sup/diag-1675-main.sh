#!/bin/bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/landed_entry.py" "$0" "$@" ;;
esac
# Supervisor diagnostic: does the failing lifecycle test also fail on origin/main (pre-existing) or only on #1675's head?
set -u
OUT=/home/khalid/work/baloot-autopilot3/baloot-state/diag-1675-main.log
R=/home/khalid/work/baloot-platform
T=scripts/ci-parity-report-gates.lifecycle.test.mjs
{
for ref in origin/main 5553decc75535da287321fbc59bd220c9c728361; do
  W=/home/khalid/work/baloot-autopilot3/baloot-runs/sup-diag-life-$(echo $ref | tr '/' '-' | cut -c1-12)
  rm -rf "$W"; mkdir -p "$W"
  git -C $R fetch -q origin main
  git -C $R worktree add -q --detach "$W/repo" "$ref" || continue
  cd "$W/repo"
  echo "== $ref $(git rev-parse --short HEAD) $(date -u +%T)"
  [ -f "$T" ] || { echo "test file absent on this ref"; cd /; git -C $R worktree remove --force "$W/repo"; continue; }
  export npm_config_cache="$W/npm-cache"
  npm ci --no-audit --no-fund > "$W/npm-ci.log" 2>&1; echo "npm ci exit=$?"
  timeout 1200 node --test "$T" > "$W/t.log" 2>&1; echo "lifecycle exit=$?"
  grep -aE '^(✖|✔|ℹ (tests|pass|fail))' "$W/t.log" | head -20
  grep -aoE 'exit 86\)' "$W/t.log" | head -1
  cd /; git -C $R worktree remove --force "$W/repo"
done
echo "end $(date -u +%T)"
} > "$OUT" 2>&1
