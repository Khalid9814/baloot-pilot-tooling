#!/bin/bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/landed_entry.py" "$0" "$@" ;;
esac
# Supervisor diagnostic (read-only for the PR): run the required CI command of #1675 at its exact head on khalidWorks.
set -u
H=5553decc75535da287321fbc59bd220c9c728361
W=/home/khalid/work/baloot-autopilot3/baloot-runs/sup-diag-1675
OUT=/home/khalid/work/baloot-autopilot3/baloot-state/diag-1675-vt.log
rm -rf "$W"; mkdir -p "$W"
{
  echo "start $(date -u +%FT%TZ) head=$H"
  git -C /home/khalid/work/baloot-platform fetch -q origin pull/1675/head || exit 3
  git -C /home/khalid/work/baloot-platform worktree add -q --detach "$W/repo" "$H" || exit 4
  cd "$W/repo"
  echo "HEAD=$(git rev-parse HEAD)"
  export npm_config_cache="$W/npm-cache"
  npm ci --no-audit --no-fund > "$W/npm-ci.log" 2>&1; echo "npm ci exit=$?"
  grep -n '"test:verifier-targets"' package.json | cut -c1-300
  start=$(date +%s)
  timeout 3600 npm run test:verifier-targets > "$W/vt.log" 2>&1; rc=$?
  echo "test:verifier-targets exit=$rc seconds=$(( $(date +%s) - start ))"
  tail -n 40 "$W/vt.log"
  grep -nE 'FAIL|not ok|✖|Error:' "$W/vt.log" | head -30
  echo "end $(date -u +%FT%TZ)"
} > "$OUT" 2>&1
git -C /home/khalid/work/baloot-platform worktree remove --force "$W/repo" 2>/dev/null
