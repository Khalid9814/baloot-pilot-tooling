#!/bin/bash
# Kernel-enforced test boundary: every write must stay in this invocation's temp dir.
set -euo pipefail
T=$(mktemp -d /tmp/pilot-tests.XXXXXX)
trap 'rm -rf "$T"' EXIT
mkdir "$T/tmp" "$T/cache"
# Assert the boundary itself before executing tests, including their subprocesses.
A=$(dirname "$(dirname "$(readlink -f "$0")")")
bwrap --ro-bind / / --tmpfs /tmp --ro-bind "$A" "$A" --bind "$T" "$T" --dev /dev --proc /proc \
  --setenv TMPDIR "$T/tmp" --setenv PYTHONPYCACHEPREFIX "$T/cache" \
  --unsetenv PYTHONDONTWRITEBYTECODE --setenv PILOT_TEST_ROOT "$T" \
  --setenv PILOT_READONLY_ROOT "$A" \
  -- bash -c 'if touch "$PILOT_READONLY_ROOT/.test-outside-write-probe" 2>/dev/null; then echo "test write boundary failed" >&2; exit 125; fi; exec "$@"' _ "$@"
