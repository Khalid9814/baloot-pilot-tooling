#!/usr/bin/env bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/sup/landed_entry.py" "$0" "$@" ;;
esac
# Owner 2026-11-02 ~20:55Z: tsc with an incremental cache (same errors as a full check, proven: a breaking change in
# publish.ts gave 4 errors in untouched files both cold and warm). Usage: tsc-cached.sh <name> <slot> -- <tsc args...>
# Cache per slot, keyed by node version + package-lock + every tsconfig*.json, so a dependency/config change starts cold.
set -u
name=$1; slot=${2:-x}; shift 2; [ "${1:-}" = "--" ] && shift
key=$( { node -v; cat package-lock.json tsconfig*.json 2>/dev/null; } | sha256sum | cut -c1-16 )
store=/home/khalid/work/baloot-cache/tsc/slot$slot/$key
mkdir -p .tsc-cache "$store"
[ -f "$store/$name.tsbuildinfo" ] && cp "$store/$name.tsbuildinfo" ".tsc-cache/$name.tsbuildinfo"
npx tsc "$@" --incremental --tsBuildInfoFile ".tsc-cache/$name.tsbuildinfo"; rc=$?
[ -f ".tsc-cache/$name.tsbuildinfo" ] && cp ".tsc-cache/$name.tsbuildinfo" "$store/$name.tsbuildinfo.tmp" && mv "$store/$name.tsbuildinfo.tmp" "$store/$name.tsbuildinfo"
# keep only the 2 newest keys per slot
ls -1dt /home/khalid/work/baloot-cache/tsc/slot$slot/*/ 2>/dev/null | tail -n +3 | xargs -r rm -rf
exit $rc
