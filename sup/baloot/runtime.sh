# Lesson 174 (GraphQL budget exhausted twice on 2026-11-10, cause unattributable): every gh call from the pilot (this script and
# the bash children it starts, via export -f) is counted in baloot-state/gh-calls.log as "epoch host caller sub1 sub2", so the
# budget can be attributed and reduced with evidence. Logging only; the call itself is unchanged.
gh() { _gh_call "$@"; }
. "$BALOOT_SOURCE_ROOT/sup/ghwrap.sh"
export -f gh; export GH_ROLE=${GH_ROLE:-merge}; export GH_NOCACHE=1  # lesson 177: merge decisions always read fresh
# Aqar autopilot on Khalid9814/baloot-platform: Codex picks the next roadmap item, implements it, opens a PR,
# fixes failing checks (never closes its PR), reviews, and merges when every required check is green. Stops after GOAL merges.
# Codex runs on the local ChatGPT login (subscription). One PR at a time. Called by a systemd user timer.
set -uo pipefail
# Baloot port: shadow by default; BALOOT2_SHADOW=0 is the explicit live-write opt-in.
BALOOT2_SHADOW=${BALOOT2_SHADOW:-1}
export BALOOT2_SHADOW
R=Khalid9814/baloot-platform
D=/home/khalid/work/baloot-autopilot3
S=$D/baloot-state            # state: current, merged count, attempts
# Supervisor 2026-11-08 (root fix, #1659): Baloot tests need the Flutter/Dart SDK (186 *_test.dart, Analyzer AST verifiers);
# it is installed per host but was not on the slot PATH. Export it when present (sknana has its own path, skipped if absent).
export PATH=/home/khalid/.npm-global/bin:/usr/local/bin:/usr/bin:/bin
for _fr in "$HOME/development/flutter" "$HOME/flutter" /opt/flutter; do
  [ -x "$_fr/bin/flutter" ] && { export FLUTTER_ROOT="$_fr"; export PATH="$_fr/bin:$_fr/bin/cache/dart-sdk/bin:$PATH"; break; }
done
mkdir -p "$S" "$D/baloot-runs"
# Disk hygiene (owner 2026-10-23): every 30 min drop the clones of finished runs (their logs stay).
if [ -z "$(find "$S/.last-clean" -mmin -30 2>/dev/null)" ]; then touch "$S/.last-clean"; systemd-run --user --collect --unit="baloot-clean-runs-$(date +%s)" /usr/bin/python3 -B "$D/sup/run-landed.py" clean-runs.sh > /dev/null 2>&1 || true; fi
LOG=$D/baloot-log.txt
GOAL=1000
MAX_FIX=4
# Owner 2026-10-23: reviews (merge-slot review, review-thread checks) use Sol; writing runs use Luna.
MODEL=gpt-6.1-terra  # OWNER 2026-11-03: sol stopped, terra for all reviews
WRITER_MODEL=gpt-6-luna
# Supervisor 2026-11-07 (root fix: the Aqar list never appears on Baloot, so #1676 waited forever on all-green CI).
# AGENTS: discover the required checks from the live ruleset of main every run; fail closed (wait) if it cannot be read.
REQUIRED=$(gh api "repos/$R/rules/branches/main" --jq '[.[] | select(.type=="required_status_checks") | .parameters.required_status_checks[]] | unique_by([.context,.integration_id])' 2>/dev/null)
# deep review 2026-11-08: an error body (JSON or HTML) is not a ruleset; validate the shape, keep the fail-closed sentinel
printf '%s\n' "$REQUIRED" | python3 -c 'import json,sys; sys.path.insert(0,sys.argv[1]); from required_checks import valid; sys.exit(0 if valid(json.load(sys.stdin)) else 1)' "$D/sup" > /dev/null 2>&1 || REQUIRED='["__ruleset_unreadable__"]'
# Lesson 301 (2026-11-11 13:15-13:45Z): the P1-5 Git shim refused the pilot's own `git -c` clone options, so every clone failed (22x) and no slot could work. Disabled until the shim is qualified on real pilot flows (isolation is shadow; P1-5 matters only under enforce).
# source /home/khalid/work/baloot-autopilot3/sup/pilot-git.sh
# Root cause (2026-11-01): python runs inside run clones left scripts/__pycache__, which made readiness validators exit 1 in the merge-slot review.
export PYTHONDONTWRITEBYTECODE=1
log() { echo "$(date -u +%FT%TZ) $*" >> "$LOG"; }
SHADOW_LOG=$LOG; export SHADOW_LOG
. "$BALOOT_SOURCE_ROOT/sup/shadow.sh"
. "$BALOOT_SOURCE_ROOT/threads.sh"
. "$BALOOT_SOURCE_ROOT/premerge.sh"
. "$BALOOT_SOURCE_ROOT/mergegate.sh"
