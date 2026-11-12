#!/bin/bash
# Lesson 201 (2026-11-10, #1710): fix rounds spent on a PILOT environment defect that the supervisor confirmed and fixed at the
# root (missing Prisma generate, stale sknana conductor) are not PR rounds; they must not consume the PR's 5-round split budget.
# Lesson 208 (2026-11-10, #1710 round 4 after lesson 206): crediting rounds is not enough. The PR's evidence still described the
# env failure as a real test failure, so the next round ran Codex on a defect that no longer existed, made no change, and
# escalated (lesson 92). After an ENV root fix, the evidence is replaced by a re-gate marker ('checks-infra'), so the next
# claim re-runs the local gate on the current head without a Codex round. Fresh gate output then becomes the evidence.
# Usage: sup/env-credit.sh <pr> <rounds> "<lesson/reason>"   (supervisor only; every credit is logged)
set -euo pipefail
pr=${1:?pr}; n=${2:?rounds}; why=${3:?reason}
[[ "$pr" =~ ^[0-9]+$ && "$n" =~ ^[1-9]$ ]] || { echo "bad args" >&2; exit 2; }
S=/home/khalid/work/baloot-autopilot3/baloot-state; f="$S/fixcount-$pr"
# Share the central claim mutex. A round retains its claim for its whole
# lifetime on either host; do not edit its cached count/evidence underneath it.
exec 7>"$S/.claimlock.mutex"
flock -w 30 7 || { echo "claim accounting busy; credit deferred" >&2; exit 1; }
if [ -e "$S/claimlock-$pr" ] || [ -e "$S/working-$pr" ] || grep -qx "$pr" "$S/sknana-working.txt" 2>/dev/null; then
  echo "PR #$pr has an active or unresolved worker; credit deferred" >&2; exit 1
fi
# Preserve archived incidents. Credit resumes only after a later chained owner
# answer explicitly continues that incident; marker presence is not authority.
python3 - "$S" "$pr" /home/khalid/work/baloot-autopilot3/sup <<'PY_CONTINUE' || exit 1
import os, re, sys
from pathlib import Path
state, pr, sup = sys.argv[1:]
state = Path(state)
stops = [p for p in state.glob('ESCALATE-'+pr+'*')
         if p.name in ('ESCALATE-'+pr,) or p.name.startswith(('ESCALATE-'+pr+'.', 'ESCALATE-'+pr+'-'))]
stops = [p for p in stops if p.is_file() and re.search(r'\bnochange-owner\b',p.read_text())]
counters = []
for name in ('nochange-count-', 'nochange-real-'):
    path = state/(name+pr)
    if path.is_file():
        value = path.read_text().strip()
        if not re.fullmatch(r'[0-9]+', value):sys.exit('no-change boundary unreadable; no credit')
        if int(value) >= 2:counters.append(path)
if not stops and not counters:sys.exit(0)
try:
    if not stops or any(p.name == 'ESCALATE-'+pr for p in stops):
        raise ValueError('active or unidentified no-change stop')
    marker = state/('owner-continue-'+pr)
    rounds = marker.read_text().strip()
    if not re.fullmatch(r'[1-9][0-9]*', rounds):raise ValueError('continuation round missing')
    sys.path.insert(0, sup)
    from plan_owner import Owner, CHAIN, PAIR, AFFIRM
    from plan_records import sha, utc
    ledger = Path(os.environ.get('LEDGER','/home/khalid/work/codex-tasks/claude-ledger.md'))
    chain = Path(os.environ.get('OWNER_CHAIN','/home/khalid/work/codex-tasks/owner-answers.chain.tsv'))
    owner = Owner({}, ledger.read_text, chain.read_text)
    blocks = owner.blocks()
    continued = []
    for stop in stops:
        digest = sha(stop.read_bytes()); sid = 'CONTINUE-'+pr+'-'+digest
        prefix = f'Continue #{pr} after nochange-owner incident sha256={digest} at round '
        candidates = []
        for span, block in blocks:
            pair = PAIR.fullmatch(block)
            if not pair:continue
            match = re.fullmatch(re.escape(prefix)+r'([1-9][0-9]*)\?',pair[2])
            if not match or int(match[1]) > int(rounds):continue
            stamp = CHAIN.OWNER.match(block)[1]
            if utc(stamp) <= stop.stat().st_mtime or marker.stat().st_mtime <= stop.stat().st_mtime:continue
            candidates.append((int(span.split('-')[0]),stamp,span,block,pair[2]))
        if not candidates:raise ValueError('no chained continuation for incident '+digest)
        # Inspect the latest applicable candidate, not an earlier affirmative
        # that Owner.answer correctly refuses as superseded by its renewal.
        _,stamp,span,block,question = max(candidates)
        verifier = Owner(dict(slices=[dict(slice_id=sid,question_en=question)]),ledger.read_text,chain.read_text)
        answer = verifier.answer(sid,dict(evidence_url='ledger:'+stamp+'#L'+span.split('-')[0],evidence_sha256=sha(block.encode())))
        if answer['answer'] not in AFFIRM:raise ValueError('continuation is not affirmative')
        continued.append(utc(stamp))
    if counters and max(p.stat().st_mtime for p in counters) >= max(continued):
        raise ValueError('new no-change boundary after continuation')
except (OSError, ValueError, KeyError, TypeError) as error:
    sys.exit('owner no-change stop unresolved; no credit: '+str(error))
PY_CONTINUE
counts=$(python3 - "$f" "$n" <<'PY_COUNTER'
import re
import sys
from pathlib import Path
path = Path(sys.argv[1])
try:
    raw = path.read_text().strip() if path.exists() else '0'
    if not re.fullmatch(r'[0-9]{1,10}', raw):
        raise ValueError('expected bounded nonnegative decimal')
    old = int(raw, 10)
    if old > 2147483647:raise ValueError('counter exceeds supported range')
    print(old, max(0, old-int(sys.argv[2], 10)))
except (OSError, ValueError) as error:
    sys.exit('invalid fix counter; no credit: '+str(error))
PY_COUNTER
) || exit 1
read -r old new <<< "$counts"
printf '%s\n' "$new" > "$f.tmp" && mv "$f.tmp" "$f"
ev="$S/evidence-$pr.md"; [ -s "$ev" ] && cp "$ev" "$S/evidence-$pr.pre-envfix-$(date -u +%m%d%H%M).md"
printf '# Why PR #%s left the queue (checks-infra: pilot environment defect fixed at the root by the supervisor; re-gate this head)\nSupervisor %s: %s\nThe previous evidence described a pilot environment failure, not a PR defect. Re-run the local gate on the current head; if it fails, its fresh output is the evidence for the next round.\n' "$pr" "$(date -u +%FT%TZ)" "$why" > "$ev.tmp" && mv "$ev.tmp" "$ev"
rm -f "$S/nochange-real-$pr"
echo "$(date -u +%FT%TZ) [supervisor] PR #$pr: $n env round(s) credited back ($old -> $new) and evidence set to re-gate: $why" | tee -a /home/khalid/work/baloot-autopilot3/baloot-log.txt
