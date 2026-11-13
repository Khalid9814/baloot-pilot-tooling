#!/bin/bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/landed_entry.py" "$0" "$@" ;;
esac
# Owner 2026-11-08 «اعتمد تقسيم 1647»: #1647 becomes part A (original fixture fix only); the protocol-schema module becomes part B.
set -euo pipefail
R=/home/khalid/work/baloot-platform; S=/home/khalid/work/baloot-autopilot3/baloot-state
H=$(git -C $R rev-parse refs/sup/pr1647)
D=$S/split-1647; mkdir -p $D/files
git -C $R diff origin/main...$H > $D/pr1647-full-$H.diff
for f in scripts/architecture-protocol-schema.mjs scripts/architecture-protocol-schema.test.mjs scripts/verify-platform-v2-architecture.mjs scripts/verify-platform-v2-architecture.test.mjs scripts/architecture-sidecar-fixture.mjs package.json; do
  mkdir -p "$D/files/$(dirname $f)"; git -C $R show "$H:$f" > "$D/files/$f"
done
echo "$H" > $D/SOURCE_HEAD
sha256sum $D/pr1647-full-$H.diff | tee $D/SHA256
ls -la $D $D/files/scripts
