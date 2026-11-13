#!/bin/bash
# Kernel boundary. Candidate code is read-only; every child write is private.
set -euo pipefail
A=$(readlink -f "${PILOT_TREE:-$(dirname "$(dirname "$(readlink -f "$0")")")}")
TOOLS=$(readlink -f "${PILOT_TEST_TOOLS_ROOT:?set PILOT_TEST_TOOLS_ROOT to the companion tree}")
T=$(mktemp -d /tmp/pilot-tests.XXXXXX)
# Logs survive failures when a caller explicitly selects an output directory.
trap 'rc=$?; if [ -n "${PILOT_TEST_LOG_DIR:-}" ]; then mkdir -p "$PILOT_TEST_LOG_DIR/runs"; cp -a "$T" "$PILOT_TEST_LOG_DIR/runs/"; if [ -f "$T/e2e-report.json" ]; then cp "$T/e2e-report.json" "$PILOT_TEST_LOG_DIR/"; fi; fi; rm -rf "$T"; exit "$rc"' EXIT
mkdir "$T/tmp" "$T/cache" "$T/home" "$T/state" "$T/empty"
# Supply read-only executable metadata and synthetic login files. No operator
# credentials or CLI configuration are read or mounted into a fixture.
mkdir -p "$T/home/.npm-global/lib/node_modules/@openai" "$T/home/.codex"
printf '{}\n' > "$T/home/.codex/auth.json"
: > "$T/home/.codex/config.toml"
CLI=${PILOT_CODEX_INSTALL:-/home/khalid/.npm-global/lib/node_modules/@openai/codex}
test -d "$CLI" || { echo "missing test CLI metadata: $CLI" >&2; exit 1; }
GENERATION_ARGS=()
GENERATION_META="$(dirname "$A")/generation.json"
if [ -f "$GENERATION_META" ]; then
  GENERATION_ARGS=(--ro-bind "$GENERATION_META" "$GENERATION_META")
fi
bwrap --die-with-parent --unshare-pid --ro-bind / / --tmpfs /tmp --ro-bind "$A" "$A" --ro-bind "$TOOLS" "$TOOLS" \
  "${GENERATION_ARGS[@]}" \
  --bind "$T" "$T" --dev /dev --proc /proc --chdir "$A" \
  --ro-bind "$CLI" "$T/home/.npm-global/lib/node_modules/@openai/codex" \
  --tmpfs /home/khalid/.config \
  --setenv HOME "$T/home" --setenv TMPDIR "$T/tmp" --setenv PYTHONPYCACHEPREFIX "$T/cache" \
  --unsetenv PYTHONDONTWRITEBYTECODE --unsetenv GIT_DIR --unsetenv GIT_WORK_TREE \
  --unsetenv GH_TOKEN --unsetenv GITHUB_TOKEN --unsetenv TELEGRAM_BOT_TOKEN \
  --unsetenv AP3_DEPLOYMENT --unsetenv AP3_TOOLING --unsetenv AP3_LANDED_GENERATION --unsetenv BALOOT_SNAPSHOT \
  --unsetenv PILOT_ROOT --unsetenv PILOT_REPO --unsetenv BALOOT_LOG --unsetenv BALOOT_CHECKS_CACHE \
  --unsetenv BALOOT_LOCK_ROOT \
  --unsetenv LEDGER --unsetenv OWNER_CHAIN --unsetenv OWNER_CHAIN_CHECKPOINT \
  --unsetenv OWNER_APPROVAL_STATE --unsetenv BALOOT_OWNER_LEDGER --unsetenv PILOT_EVIDENCE_TASKS \
  --setenv CODEX_HOME "$T/home/.codex" --setenv CLAUDE_CONFIG_DIR "$T/home/.claude" \
  --setenv BALOOT_HOST khalidWorks \
  --setenv PILOT_TEST_ROOT "$T" --setenv PILOT_TREE "$A" --setenv BALOOT_STATE "$T/state" \
  --setenv PILOT_TEST_TOOLS_ROOT "$TOOLS" --setenv CODEX_TASKS_DEVTOOLS "$TOOLS/devtools" \
  --setenv PILOT_READONLY_ROOT "$A" \
  -- bash -c 'if touch "$PILOT_READONLY_ROOT/.test-outside-write-probe" 2>/dev/null; then echo "test write boundary failed" >&2; exit 125; fi; exec "$@"' _ "$@"
