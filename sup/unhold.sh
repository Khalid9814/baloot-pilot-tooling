#!/bin/bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/landed_entry.py" "$0" "$@" ;;
esac
# Lesson 155: the ONLY way the supervisor lifts autopilot:hold. Removing hold alone can leave a PR with no state label (the merge slot
# strips "prepared" when it frees itself for a held PR) and no slot ever picks it again. Usage: sup/unhold.sh <pr> [prepared|needs-fix]
set -euo pipefail
pr=$1; st=${2:-prepared}; R=Khalid9814/baloot-platform; S=/home/khalid/work/baloot-autopilot3/baloot-state
[[ "$pr" =~ ^[0-9]+$ ]] || { echo "PR must be numeric" >&2; exit 2; }
case "$st" in prepared|needs-fix) ;; *) echo "destination must be prepared or needs-fix" >&2; exit 2;; esac
# Lesson 183 (#1706 13:16Z: sknana claimed the PR 20 s after release, before the periodic sync carried the new evidence, and ran a
# counted fix round on stale evidence): when evidence/guidance for the PR changed in the last 10 min, run ap3-sync and wait for
# SYNC-VERIFY OK (max 150 s) BEFORE releasing; no confirmation -> the PR stays held.
# Every release names the exact authoritative PR snapshot, even when mtimes
# are old or equal. A generic success token cannot authorize label mutation.
expected_generation=$(python3 "${S%/baloot-state}/sup/code_generation.py" --source "${S%/baloot-state}/.." | python3 -c 'import json,sys;print(json.load(sys.stdin)["generation"])') || exit 3
revision=$(python3 "${S%/baloot-state}/sup/state_generation.py" revision "$S" "$pr") || exit 3
escalation_revision=$(python3 "${S%/baloot-state}/sup/state_generation.py" escalation-revision "$S" "$pr") || exit 3
c=$(mktemp "$S/.sync-release.XXXXXX")
trap 'rm -f "$c.out" "$c"' EXIT
python3 - "$S/sync-result.json" "$pr" "$revision" "$expected_generation" <<'CURRENT_SYNC' > "$c.out" || true
import json,sys
from pathlib import Path
sys.path.insert(0,str(Path(sys.argv[1]).parent.parent/'sup'))
from sync_result import success,CLOCK_SKEW_SECONDS,MAX_AGE_SECONDS
try:
    row=json.loads(Path(sys.argv[1]).read_text())
    if success(row,sys.argv[4],sys.argv[3],sys.argv[2]):print('SYNC-RESULT: '+json.dumps(row))
except (OSError,ValueError,KeyError,TypeError):pass
CURRENT_SYNC
if [ ! -s "$c.out" ]; then
  rm -f "$c" "$c.out"
  c=/home/khalid/work/codex-tasks/sknana-cmd/u$(date +%s%N)
  trap - EXIT
printf 'ap3-sync %s %s %s\n' "$pr" "$revision" "$expected_generation" > "$c.cmd"
for _ in $(seq 1 30); do
  if [ -s "$c.out" ]; then
    if python3 - "$c.out" "$pr" "$revision" "${S%/baloot-state}/sup" "$expected_generation" <<'SYNC_EXACT'
import json,sys
from pathlib import Path
sys.path.insert(0,sys.argv[4])
from sync_result import success,CLOCK_SKEW_SECONDS,MAX_AGE_SECONDS
rows=[json.loads(line[len('SYNC-RESULT: '):]) for line in Path(sys.argv[1]).read_text().splitlines() if line.startswith('SYNC-RESULT: ')]
if len(rows)!=1:sys.exit(1)
row=rows[0]
sys.exit(0 if success(row,sys.argv[5],sys.argv[3],sys.argv[2]) else 1)
SYNC_EXACT
    then break; fi
  fi
  sleep 5
done
[ -s "$c.out" ] && grep -q '^SYNC-RESULT: ' "$c.out" || { echo "sync exact snapshot unavailable; PR #$pr stays held" >&2; exit 3; }
fi
# Verify again after acquiring both release locks below.

# Share both the local selector lock and the cross-host claim mutex. A remote
# claimant cannot appear between the worker check and the label replacement.
exec 8> "${S%/baloot-state}/.prep-claim.lock"; flock -w 30 8 || { echo 'prep claim lock timeout; release deferred' >&2; exit 3; }
exec 7> "$S/.claimlock.mutex"; flock -w 30 7 || { echo 'claim mutex timeout; release deferred' >&2; exit 3; }
# Reconcile positively dead central custody under both release locks. Unknown
# identities and unproved remote liveness retain their hold for the next attempt.
python3 - "$S" "$pr" "${S%/baloot-state}/sup" <<'CUSTODY' || exit 3
import sys
sys.path.insert(0,sys.argv[3])
from claim_identity import custody_observation,retire_observed
observed=custody_observation(sys.argv[1],sys.argv[2])
if observed['present'] and retire_observed(sys.argv[1],sys.argv[2],observed) is None:
    print('active-or-unknown-custody; release deferred; retry with fresh identity/death proof',file=sys.stderr)
    sys.exit(1)
CUSTODY
if [ -e "$S/claimlock-$pr" ] || [ -s "$S/working-$pr" ] ||
   grep -qx "$pr" "$S/sknana-working.txt" 2>/dev/null; then
  echo "PR #$pr has a worker/claim; release refused" >&2; exit 3
fi
python3 - "$S" "$pr" "${S%/baloot-state}/sup" "${3:-}" "${4:-}" "${5:-}" "${6:-}" "${7:-continue}" <<'CONTINUE' || exit 3
import hashlib,json,re,sys
from pathlib import Path
sys.path.insert(0,sys.argv[3])
from pr_lifecycle import apply_locked,load,release_record,release_incident
state,pr=Path(sys.argv[1]),sys.argv[2]
pending=release_record(state,int(pr))
if sys.argv[4]:
    operation=sys.argv[8]
    expected=dict(grant=sys.argv[4],epoch=int(sys.argv[5]) if operation=='continue' else '',
                  handled=sys.argv[6],escalation_sha256=sys.argv[7],operation=operation)
    if (not pending or pending.get('phase')!='prepared' or
            any(pending.get(k)!=v for k,v in expected.items()) or
            not release_incident(state,int(pr),pending) or
            not re.fullmatch(r'ESCALATE-'+re.escape(pr)+r'\.handled-telegram-(?:[0-9]+|ledger-[0-9]+)',sys.argv[6]) or
            (state/sys.argv[6]).exists() or (state/sys.argv[6]).is_symlink()):
        raise ValueError('owner release binding changed; release deferred')
    if operation=='continue':
        row=load(state,int(pr))
        if row['stopped'] or row['grant']!=sys.argv[4] or row['epoch']!=expected['epoch']:
            raise ValueError('continuation release binding changed; release deferred')
    elif operation!='scope':raise ValueError('invalid owner release operation')
    marker=state/f'owner-{operation}-{pr}'
    receipt=state/'owner-grants'/f'{operation}-{pr}-{sys.argv[4]}.json'
    if (marker.is_symlink() or receipt.parent.is_symlink() or receipt.is_symlink() or
            not receipt.is_file() or marker.read_bytes()!=receipt.read_bytes()):
        raise ValueError('owner release grant changed; release deferred')
else:
    # An I3/supervisor call without the bound operation cannot become a second
    # releaser, even if it observed stale labels/handled files before the lock.
    if pending and pending.get('phase') in ('prepared','mutating','verified'):
        raise ValueError('owner release is pending; unbound release refused')
apply_locked(sys.argv[1],int(pr),'check')
CONTINUE
[ "$(python3 "${S%/baloot-state}/sup/state_generation.py" revision "$S" "$pr")" = "$revision" ] || { echo 'PR state changed during sync; release deferred' >&2; exit 3; }
[ "$(python3 "${S%/baloot-state}/sup/state_generation.py" escalation-revision "$S" "$pr")" = "$escalation_revision" ] || { echo 'PR state changed during sync; release deferred' >&2; exit 3; }
python3 - "$c.out" "$pr" "$revision" "${S%/baloot-state}/sup" "$expected_generation" <<'SYNC_FINAL' || exit 3
import json,math,re,sys,time
from pathlib import Path
sys.path.insert(0,sys.argv[4])
from sync_result import success,CLOCK_SKEW_SECONDS,MAX_AGE_SECONDS
try:
    rows=[json.loads(l[len('SYNC-RESULT: '):]) for l in Path(sys.argv[1]).read_text().splitlines() if l.startswith('SYNC-RESULT: ')]
    if len(rows)!=1:raise ValueError('expected exactly one SYNC-RESULT')
    row=rows[0]
    if success(row,sys.argv[5],sys.argv[3],sys.argv[2]):sys.exit(0)
    # Only hashes, a finite age and protocol status enter stderr. Do not echo
    # command output, receipt reason text or arbitrary malformed field values.
    def digest(value):return value if isinstance(value,str) and re.fullmatch('[0-9a-f]{64}',value) else '<invalid>'
    row=row if isinstance(row,dict) else {}
    observed=row.get('observed');age=time.time()-observed if type(observed) in (int,float) else float('nan')
    revisions=row.get('pr_revisions');revisions=revisions if isinstance(revisions,dict) else {}
    status=row.get('status');status=status if status in ('ok','failed') else '<invalid>'
    print(f'sync exact snapshot refused for PR #{sys.argv[2]}: status={status}; '
          f'age_seconds={round(age,3) if math.isfinite(age) else "<invalid>"} (required {-CLOCK_SKEW_SECONDS}..{MAX_AGE_SECONDS+CLOCK_SKEW_SECONDS}); '
          f'expected_generation={sys.argv[5]}; received_generation={digest(row.get("code_generation"))}; '
          f'expected_revision={sys.argv[3]}; received_revision={digest(revisions.get(sys.argv[2]))}; release deferred',file=sys.stderr)
except (OSError,ValueError,KeyError,TypeError,AttributeError):
    print('sync exact snapshot unavailable or malformed; release deferred',file=sys.stderr)
sys.exit(1)
SYNC_FINAL
labels=(--remove-label autopilot:hold --remove-label autopilot:escalated)
for state in prepared needs-fix preparing ready; do
  [ "$state" = "$st" ] || labels+=(--remove-label "autopilot:$state")
done
# Exit 3 is reserved for pre-mutation deferral. Any GitHub failure after this
# boundary is uncertain and must never be automatically replayed by the poller.
# Persist the external mutation boundary under both locks. After this write,
# errors and process death require read-only reconciliation; never another edit.
if [ -n "${3:-}" ]; then
labels_before=$(gh pr view "$pr" -R "$R" --json labels) || exit 3
python3 - "$S" "$pr" "${S%/baloot-state}/sup" "$labels_before" <<'MUTATING' || exit 3
import json,sys
sys.path.insert(0,sys.argv[3])
from pr_lifecycle import release_record,save_release
row=release_record(sys.argv[1],int(sys.argv[2]))
if not row or row['phase']!='prepared':raise ValueError('release phase differs')
labels=json.loads(sys.argv[4])['labels']
if not isinstance(labels,list) or any(not isinstance(v,dict) or not isinstance(v.get('name'),str) for v in labels):
    raise ValueError('invalid label snapshot')
row.update(phase='mutating',labels_before=sorted({v['name'] for v in labels}))
save_release(sys.argv[1],int(sys.argv[2]),row)
MUTATING
fi
gh pr edit "$pr" -R "$R" "${labels[@]}" --add-label "autopilot:$st" > /dev/null || exit 1
if [ -n "${3:-}" ]; then
  labels_json=$(gh pr view "$pr" -R "$R" --json labels) || exit 1
  python3 - "$S" "$pr" "${S%/baloot-state}/sup" "$st" "$labels_json" <<'VERIFIED' || exit 1
import json,sys
sys.path.insert(0,sys.argv[3])
from pr_lifecycle import release_record,save_release,finish_release_locked
names={label['name'] for label in json.loads(sys.argv[5])['labels']}
if {'autopilot:hold','autopilot:escalated'} & names or 'autopilot:'+sys.argv[4] not in names:
    raise ValueError('release labels not confirmed')
row=release_record(sys.argv[1],int(sys.argv[2]));row['phase']='verified'
save_release(sys.argv[1],int(sys.argv[2]),row)
finish_release_locked(sys.argv[1],int(sys.argv[2]),row)
VERIFIED
else
  gh pr view "$pr" -R "$R" --json labels --jq '[.labels[].name] | join(",")' || exit 1
fi
