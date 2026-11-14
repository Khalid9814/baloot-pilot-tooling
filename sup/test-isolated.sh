#!/bin/bash
# Kernel boundary. Candidate code is read-only; every child write is private.
set -euo pipefail
# Operator-specific paths are mandatory inputs; never discover an installed tree.
die() { echo "test isolation: $*" >&2; exit 125; }
directory() {
  [[ "$2" = /* ]] && [ -d "$2" ] || die "$1 must be an absolute existing directory"
  readlink -e -- "$2" || die "cannot resolve $1"
}
A=$(directory PILOT_TREE "${PILOT_TREE:-$(dirname "$(dirname "$(readlink -f "$0")")")}")
TOOLS=$(directory PILOT_TEST_TOOLS_ROOT "${PILOT_TEST_TOOLS_ROOT:?set PILOT_TEST_TOOLS_ROOT to the companion tree}")
CLI=$(directory PILOT_CODEX_INSTALL "${PILOT_CODEX_INSTALL:?set PILOT_CODEX_INSTALL to the pinned Codex package directory}")
NODE_ARGS=()
if [ -n "${PILOT_NODE_INSTALL:-}" ]; then
  NODE=$(directory PILOT_NODE_INSTALL "$PILOT_NODE_INSTALL")
  [ "$NODE" != / ] && [ "$NODE" != /tmp ] || die "PILOT_NODE_INSTALL must not cover the private tmpfs"
  NODE_ARGS=(--ro-bind "$NODE" "$NODE")
fi
HOST_HOME=$(directory PILOT_TEST_HOST_HOME "${PILOT_TEST_HOST_HOME:?set PILOT_TEST_HOST_HOME to the host home to mask}")
HOST_CONFIG=$(directory PILOT_TEST_HOST_CONFIG "${PILOT_TEST_HOST_CONFIG:?set PILOT_TEST_HOST_CONFIG to the host .config directory to mask}")
[ "$HOST_HOME" != / ] && [ ! -L "$HOST_HOME/.config" ] && [ "$HOST_CONFIG" = "$HOST_HOME/.config" ] \
  || die "PILOT_TEST_HOST_CONFIG must be the physical PILOT_TEST_HOST_HOME/.config directory"
for path in "$A" "$TOOLS" "$CLI" "${NODE:-$CLI}"; do
  [[ "$path/" != "$HOST_CONFIG/"* ]] || die "input tree would be hidden by host config mask: $path"
done
python3 - "$CLI" <<'PY' || die "invalid Codex package metadata"
import json, sys
from pathlib import Path
root = Path(sys.argv[1])
metadata = json.loads((root/'package.json').read_text())
if metadata.get('name') != '@openai/codex' or not metadata.get('version'):
    raise ValueError('expected a versioned @openai/codex package')
if not (root/'bin/codex.js').is_file():
    raise ValueError('Codex executable metadata missing')
PY
command -v bwrap >/dev/null || die "bubblewrap is required; run sup/ci/provision.sh"
# Do not let existing unittest host skips turn a namespace denial into success.
if ! bwrap --unshare-user --unshare-pid --ro-bind / / --dev /dev --proc /proc -- /bin/true; then
  die "unprivileged user namespaces are unavailable to bubblewrap; qualification cannot run (no skip or unsandboxed fallback)"
fi
if [ -n "${PILOT_TEST_LOG_DIR:-}" ]; then
  [[ "$PILOT_TEST_LOG_DIR" = /* ]] || die "PILOT_TEST_LOG_DIR must be absolute"
fi
T=$(mktemp -d /tmp/pilot-tests.XXXXXX)
# Logs survive failures when a caller explicitly selects an output directory.
trap 'rc=$?; if [ -n "${PILOT_TEST_LOG_DIR:-}" ]; then mkdir -p "$PILOT_TEST_LOG_DIR/runs"; cp -a "$T" "$PILOT_TEST_LOG_DIR/runs/"; if [ -f "$T/e2e-report.json" ]; then cp "$T/e2e-report.json" "$PILOT_TEST_LOG_DIR/"; fi; fi; rm -rf "$T"; exit "$rc"' EXIT
mkdir "$T/tmp" "$T/cache" "$T/home" "$T/state" "$T/empty"
# Supply read-only executable metadata and synthetic login files. No operator
# credentials or CLI configuration are read or mounted into a fixture.
mkdir -p "$T/home/.npm-global/lib/node_modules/@openai" "$T/home/.codex"
printf '{}\n' > "$T/home/.codex/auth.json"
: > "$T/home/.codex/config.toml"
GENERATION_ARGS=()
GENERATION_META="$(dirname "$A")/generation.json"
if [ -f "$GENERATION_META" ]; then
  GENERATION_ARGS=(--ro-bind "$GENERATION_META" "$GENERATION_META")
fi
bwrap --die-with-parent --unshare-user --unshare-pid --ro-bind / / --tmpfs /tmp --ro-bind "$A" "$A" --ro-bind "$TOOLS" "$TOOLS" \
  "${GENERATION_ARGS[@]}" \
  "${NODE_ARGS[@]}" \
  --bind "$T" "$T" --dev /dev --proc /proc --chdir "$A" \
  --ro-bind "$CLI" "$T/home/.npm-global/lib/node_modules/@openai/codex" \
  --tmpfs "$HOST_CONFIG" \
  --setenv HOME "$T/home" --setenv TMPDIR "$T/tmp" --unsetenv PYTHONPYCACHEPREFIX \
  --setenv PYTHONDONTWRITEBYTECODE 1 --unsetenv GIT_DIR --unsetenv GIT_WORK_TREE \
  --unsetenv GH_TOKEN --unsetenv GITHUB_TOKEN --unsetenv TELEGRAM_BOT_TOKEN \
  --unsetenv AP3_DEPLOYMENT --unsetenv AP3_TOOLING --unsetenv AP3_LANDED_GENERATION --unsetenv BALOOT_SNAPSHOT \
  --unsetenv PILOT_ROOT --unsetenv PILOT_REPO --unsetenv BALOOT_LOG --unsetenv BALOOT_CHECKS_CACHE \
  --unsetenv BALOOT_LOCK_ROOT \
  --unsetenv LEDGER --unsetenv OWNER_CHAIN --unsetenv OWNER_CHAIN_CHECKPOINT \
  --unsetenv OWNER_APPROVAL_STATE --unsetenv BALOOT_OWNER_LEDGER --unsetenv PILOT_EVIDENCE_TASKS \
  --setenv CODEX_HOME "$T/home/.codex" --setenv CLAUDE_CONFIG_DIR "$T/home/.claude" \
  --setenv PILOT_CODEX_INSTALL "$T/home/.npm-global/lib/node_modules/@openai/codex" \
  --setenv BALOOT_HOST khalidWorks \
  --setenv PILOT_TEST_ROOT "$T" --setenv PILOT_TREE "$A" --setenv BALOOT_STATE "$T/state" \
  --setenv PILOT_TEST_TOOLS_ROOT "$TOOLS" --setenv CODEX_TASKS_DEVTOOLS "$TOOLS/devtools" \
  --setenv PILOT_READONLY_ROOT "$A" \
  -- bash -c 'if touch "$PILOT_READONLY_ROOT/.test-outside-write-probe" 2>/dev/null; then echo "test write boundary failed" >&2; exit 125; fi; exec "$@"' _ "$@"
