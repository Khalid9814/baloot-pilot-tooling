#!/bin/bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/sup/landed_entry.py" "$0" "$@" ;;
esac
# Review-model routing (owner 2026-10-30): sensitive PRs -> gpt-6.1-sol, everything else -> gpt-6.1-terra. Writers stay gpt-6-luna.
# Usage: route-model.sh <repo-dir>   prints the model name; reason goes to stderr. Fails safe: any doubt -> sol.
SOL=gpt-6.1-terra; TERRA=gpt-6.1-terra  # OWNER 2026-11-03 ~08:50Z: sol stopped completely (token cost); every review uses terra
repo=${1:?repo dir}
[ -f "$(dirname "$0")/ROUTE_FORCE_SOL" ] && { echo "forced by ROUTE_FORCE_SOL" >&2; echo $SOL; exit 0; }
git -C "$repo" rev-parse --git-dir > /dev/null 2>&1 || { echo "no repo" >&2; echo $SOL; exit 0; }
files=$(git -C "$repo" diff --name-only origin/main...HEAD 2>/dev/null) || { echo "diff failed" >&2; echo $SOL; exit 0; }
[ -n "$files" ] || { echo "no diff" >&2; echo $SOL; exit 0; }
# Sensitive paths: database schema/migrations, auth/OTP/permissions/identity, payments/refunds/webhooks, security scanning and
# suppressions, privacy/PDPL, CI workflows, dependency manifests/lockfiles, lint/git config, supervisor rules, admin proxy, secrets/crypto.
SENS='^apps/api/prisma/|^apps/api/src/(auth|platform|db|game|realtime|privacy)|^packages/(rule-engine|game-protocol|shared-types)/src/|^docs/rules/|^docs/agents/|(^|/)AGENTS\.md$|^CLAUDE\.md$|^\.codex/|^\.github/|^eslint\.config|(^|/)package-lock\.json$|^\.gitattributes$|(^|/)(auth|otp|identity|session)[-_./]|privacy|hidden|secret|crypto|^scripts/verify-'
# Test files, evidence and generated docs are not sensitive by name alone (a weak test is the reviewer's job, not a model-tier question).
# package.json is sensitive only when a dependency/override version line changed (a scripts-only edit is routine); lockfiles always are.
cand=$(echo "$files" | grep -vE '\.test\.[cm]?[tj]sx?$|/__tests__/|^server/tests/|/tests/|^test/|^delivery/evidence/|^docs/code-map/|^README\.md$|^package\.json$|^admin-web/package\.json$')
for pj in package.json admin-web/package.json; do
  echo "$files" | grep -qx "$pj" || continue
  if git -C "$repo" diff -U0 origin/main...HEAD -- "$pj" | grep -qE '^[-+][[:space:]]+"[^"]+":[[:space:]]+"[~^<>=]*[0-9]|^[-+][[:space:]]+"overrides"|^[-+][[:space:]]+"(dependencies|devDependencies)"'; then cand=$(printf '%s\n%s' "$cand" "$pj"); fi
done
hit=$(echo "$cand" | grep -E "$SENS" | head -3 | tr '\n' ' ')
if [ -n "$hit" ]; then echo "sensitive files: $hit" >&2; echo $SOL; exit 0; fi
title=$(cat "$repo/.autopilot/pr-title.txt" 2>/dev/null)
if echo "$title" | grep -qiE 'SEC-|SECURITY|PAYMENT|MOYASAR|REFUND|AUTH|OTP|PERMISSION|MIGRAT|PDPL|PRIVACY|INCIDENT'; then echo "sensitive title: $title" >&2; echo $SOL; exit 0; fi
# Large non-generated changes get the stronger reviewer too.
lines=$(git -C "$repo" diff --numstat origin/main...HEAD -- . ':!docs/code-map' ':!contracts' ':!README.md' ':!docs/roadmap' ':!delivery/evidence' ':!docs/architecture' 2>/dev/null | awk '{s+=$1+$2} END {print s+0}')
if [ "${lines:-0}" -gt 2500 ]; then echo "large change: $lines lines" >&2; echo $SOL; exit 0; fi
echo "routine ($lines lines)" >&2; echo $TERRA
