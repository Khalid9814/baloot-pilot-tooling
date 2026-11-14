# Lesson 174 (GraphQL budget exhausted twice on 2026-11-10, cause unattributable): every gh call from the pilot (this script and
# the bash children it starts, via export -f) is counted in baloot-state/gh-calls.log as "epoch host caller sub1 sub2", so the
# budget can be attributed and reduced with evidence. Logging only; the call itself is unchanged.
gh() { timeout 120 bash -c '_gh_call "$@"' _ "$@"; }
. "$PREP_SOURCE_ROOT/sup/ghwrap.sh"
export -f gh; export GH_ROLE=${GH_ROLE:-prep${1:-}}
# Baloot autopilot preparation worker (slot $1). Prepares ONE draft PR at a time, in parallel with the merge slot:
# adopts an open PR (owner drafts first, then Dependabot) or implements the next roadmap item, makes it
# conflict-free and current with main, runs local checks, pushes, and labels it autopilot:prepared (still a draft).
# Only baloot.sh (the merge slot) turns a prepared draft into ready, runs CI to green, reviews and merges.
set -uo pipefail
# Baloot port: shadow by default; BALOOT2_SHADOW=0 is the explicit live-write opt-in.
BALOOT2_SHADOW=${BALOOT2_SHADOW:-1}
export BALOOT2_SHADOW
SLOT=${1:?slot}
R=Khalid9814/baloot-platform
D=/home/khalid/work/baloot-autopilot3
# Owner 2026-11-01 («ارفعها ل4», supervisor chat; earlier decision 2026-10-28 was two): maximum OPEN A1 slices (open PR or claim).
A1_CAP=4
S=$D/baloot-state
. "${PREP_SOURCE_ROOT:-$D}/sup/resource-lifetime.sh"
export PATH=${BALOOT_BIN_DIR:-/home/khalid/.npm-global/bin}:/usr/local/bin:/usr/bin:/bin
# Supervisor 2026-11-08 (root fix, #1659): Baloot tests need the Flutter/Dart SDK (186 *_test.dart, Analyzer AST verifiers);
# it is installed per host but was not on the slot PATH. Export it when present (sknana has its own path, skipped if absent).
for _fr in "${FLUTTER_ROOT:-/nonexistent}" "$HOME/development/flutter" "$HOME/flutter" /opt/flutter; do
  [ -x "$_fr/bin/flutter" ] && { export FLUTTER_ROOT="$_fr"; export PATH="$_fr/bin:$_fr/bin/cache/dart-sdk/bin:$PATH"; break; }
done
LOG=$D/baloot-log.txt
GOAL=1000
# Owner 2026-10-23: every writing run uses Luna; every review uses Sol.
MODEL=gpt-6-luna
REVIEW_MODEL=gpt-6.1-terra  # OWNER 2026-11-03: sol stopped, terra for all reviews
# Lesson 301 (2026-11-11 13:15-13:45Z): the P1-5 Git shim refused the pilot's own `git -c` clone options, so every clone failed (22x) and no slot could work. Disabled until the shim is qualified on real pilot flows (isolation is shadow; P1-5 matters only under enforce).
# source /home/khalid/work/baloot-autopilot3/sup/pilot-git.sh
# Root cause (2026-11-01): python runs inside run clones left scripts/__pycache__, which made readiness validators exit 1 in the merge-slot review.
export PYTHONDONTWRITEBYTECODE=1

