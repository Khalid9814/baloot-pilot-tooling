"""Offline prep evidence routing; execute the live shell seams and real seals."""
from sup.tests.support.prep_source import read_prep
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from sup.tests.repair_round_fixture import shell_initialize

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'sup'))
from primary_evidence import collection, seal, verify
import primary_evidence


def function(source, name):
    return re.search(r'^' + name + r'\(\) \{.*?^\}', source, re.M | re.S)[0]


class EvidenceCollection(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.state = self.root / 'state'
        self.state.mkdir()
        (self.root / 'run').mkdir()
        self.head = 'a' * 40
        self.ev = self.state / 'evidence-1726.md'
        self.ev.write_text('# Why PR needs the supervisor\nScope refused\n')
        (self.state / 'fixcount-1726').write_text('10\n')
        (self.state / 'guidance-1726.md').write_text('standing guidance\n')
        (self.state / 'pr-lifecycle-1726.json').write_text(json.dumps(dict(
            epoch=1, count=0, signature='', regate='', stopped=False, grant='')))
        self.prep = read_prep((ROOT / 'prep.sh'))

    def shell(self, body='', mode='fail', checkout=None, retired=False, *, claim_setup=''):
        # Only external gate execution and service/publication boundaries are
        # adapted. Preflight, accounting bypass, re-gate and gate producer are real.
        helpers = '\n'.join(function(self.prep, n) for n in (
            'nochange_job_evidence', 'primary_evidence_collection_failed',
            'primary_evidence_preflight', 'primary_evidence_regate',
            'nochange_regate', 'bail'))
        # The real preflight now reads central accounting even for metadata.
        # Supply its actual function closure and an explicit synthetic adopted
        # claim; never invent a round-view response or reset a retained ledger.
        helpers += '\n' + (ROOT / 'sup/prep/claims.sh').read_text()
        helpers += '\n' + shell_initialize(1726)
        helpers += '\n' + function((ROOT / 'gate.sh').read_text(), 'gate_failed')
        start = self.prep.index('\nif [ -n "$fixpr" ]', self.prep.index('[ -n "$fixpr" ] && rb_combine'))
        end = self.prep.index('# light-gate-sync remains', start)
        preflight = self.prep[start:end]
        start = self.prep.index('# Supervisor 2026-11-08 (deep review): decide escalation')
        checkpoints = self.prep[start:self.prep.index('\nadopt=""', start)]
        regate = next(line for line in self.prep.splitlines()
                      if 'then nochange_regate "$fixpr"; exit 0; fi' in line)
        script = '''set -uo pipefail
S=$CASE/state; W=$CASE/run; D=$ROOT; R=fixture/repo; fixpr=1726; adopt=""
export BALOOT_STATE="$S"
_evidence_head=$HEAD; EVIDENCE_RETIRED=$RETIRED
log() { echo "$*" >> "$S/events"; }
mirror_esc() { echo mirrored >> "$S/events"; }
wake_sup() { echo wake >> "$S/events"; }
resource_evidence_leases() { return 0; }
git() { echo "$CHECKOUT"; }
gh() {
  echo "gh $*" >> "$S/events"
  case "$*" in
    *"--json headRefOid"*) echo "$HEAD";;
    *"run view"*) echo 'not ok 1 - actual job assertion';;
  esac
}
gate_failures() { cat "$1"; }
local_gate() {
  echo gate >> "$S/events"
  case "$MODE" in
    fail) printf 'GATE IDENTITY head=%s\\n### FAILED: focused assertion\\nnot ok 1 - actual failure\\n' "$CHECKOUT" > "$W/gate.log"; return 1;;
    pass) printf 'GATE IDENTITY head=%s\\nall checks passed\\n' "$CHECKOUT" > "$W/gate.log"; return 0;;
    broken) return 7;;
  esac
}
record_gate_pass() { echo receipt >> "$S/events"; }
mark_prepared() {
  python3 "$D/sup/primary_evidence.py" verify "$S/evidence-$1.md" "$1" "$HEAD" || return 1
  echo prepared >> "$S/events"
}
''' + helpers + '\n' + claim_setup + '\n' + preflight + '\n' + checkpoints + '\n' + body + '\n' + regate + '''
python3 "$D/sup/primary_evidence.py" verify "$S/evidence-$fixpr.md" "$fixpr" "$HEAD" || exit 1
echo repair >> "$S/events"
'''
        env = dict(os.environ, CASE=str(self.root), ROOT=str(ROOT), HEAD=self.head,
                   CHECKOUT=checkout or self.head, MODE=mode, RETIRED=str(int(retired)))
        env.pop('GIT_DIR', None)
        env.pop('GIT_WORK_TREE', None)
        prior=json.loads((self.state/'pr-lifecycle-1726.json').read_text())
        ledger=prior.get('rounds')
        baseline=ledger['baseline'] if ledger is not None else int((self.state/'fixcount-1726').read_text())
        result = subprocess.run(['bash', '-c', script], env=env,
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.last_shell_stderr=result.stderr
        current=json.loads((self.state/'pr-lifecycle-1726.json').read_text())['rounds']
        self.assertEqual(current['baseline'],baseline)
        self.assertEqual(current['attempts'],[])
        self.assertEqual(current['credits'],[])
        if ledger is not None:self.assertEqual(current,ledger)
        return (self.state / 'events').read_text()

    def test_missing_protocol_stops_before_collection_without_charging_or_reset(self):
        events=self.shell(claim_setup='rm "$S/claimlock-1726/repair-protocol.json"')
        self.assertIn('protocol upgrade required',self.last_shell_stderr)
        self.assertNotIn('\ngate\n',events)
        self.assertNotIn('\nrepair\n',events)
        self.assertFalse((self.state/'primary-evidence-collection-1726.json').exists())
        self.assertEqual((self.state/'fixcount-1726').read_text(),'10\n')
        self.assertEqual((self.state/'guidance-1726.md').read_text(),'standing guidance\n')

    def record(self):
        return json.loads((self.state / 'primary-evidence-collection-1726.json').read_text())

    def test_unbound_history_collects_without_consuming_round_or_guidance(self):
        events = self.shell()
        self.assertIn('\ngate\n', events)
        self.assertNotIn('\nrepair\n', events)
        self.assertTrue(verify(self.ev, 1726, self.head))
        self.assertEqual(self.record()['status'], 'complete')
        self.assertEqual((self.state / 'fixcount-1726').read_text(), '10\n')
        self.assertEqual((self.state / 'guidance-1726.md').read_text(), 'standing guidance\n')
        self.assertEqual(json.loads((self.state / 'pr-lifecycle-1726.json').read_text())['count'], 0)
        self.assertFalse(list(self.state.glob('guidance-used-*')))

    def test_stale_head_collects_then_next_tick_accepts_fresh_evidence(self):
        # This is evidence routing with unused allowance, established before
        # the first adoption. The later projection write cannot reset a ledger.
        (self.state / 'fixcount-1726').write_text('0\n')
        seal(self.ev, 1726, 'b' * 40, 'old-run')
        self.shell()
        (self.state / 'fixcount-1726').write_text('0\n')
        (self.state / 'events').unlink()
        events = self.shell()
        self.assertNotIn('\ngate\n', events)
        self.assertIn('\nrepair\n', events)

    def test_fresh_bound_evidence_proceeds_without_collection(self):
        (self.state / 'fixcount-1726').write_text('0\n')
        seal(self.ev, 1726, self.head, 'review-batch')
        events = self.shell()
        self.assertIn('\nrepair\n', events)
        self.assertNotIn('\ngate\n', events)
        self.assertFalse((self.state / 'primary-evidence-collection-1726.json').exists())

    def test_collection_failure_escalates_once_with_exact_reason(self):
        self.shell(mode='broken')
        self.shell(mode='broken')
        events = (self.state / 'events').read_text()
        reason = f'local gate rc=7 without failure transcript (see {self.root}/run/gate.log)'
        self.assertEqual(self.record()['reason'], reason)
        self.assertIn(reason, (self.state / 'ESCALATE-1726').read_text())
        self.assertEqual(events.count('\nwake\n'), 1)
        self.assertEqual(events.count('--add-label autopilot:escalated'), 1)
        self.assertEqual(events.count('\ngate\n'), 1)
        self.assertEqual((self.state / 'fixcount-1726').read_text(), '10\n')

    def test_setup_failure_uses_same_single_escalation(self):
        self.shell(body='bail "npm ci failed: ENOSPC"')
        self.shell()
        self.assertEqual(self.record()['reason'], 'npm ci failed: ENOSPC')
        self.assertEqual((self.state / 'events').read_text().count('\nwake\n'), 1)

    def test_health_retry_allows_next_prep_tick_to_collect_without_round(self):
        self.shell(body='bail "npm ci failed: ENOSPC"')
        record=self.record()
        # Simulate an older tooling generation; the retry executes the real
        # installed generation in a subprocess, using the live prep functions.
        record['generation']='0'*64
        path=self.state/'primary-evidence-collection-1726.json'
        path.write_text(json.dumps(record))
        with patch.object(primary_evidence,'current_head',return_value=self.head), \
             patch.object(primary_evidence,'release_escalation') as release:
            self.assertEqual(primary_evidence.reconcile(self.state,1794528000),{})
            release.assert_called_once_with(1726)
        self.assertFalse((self.state/'ESCALATE-1726').exists())
        events=self.shell()
        self.assertIn('\ngate\n',events)
        self.assertTrue(verify(self.ev,1726,self.head))
        self.assertEqual(self.record()['status'],'complete')
        self.assertEqual((self.state/'fixcount-1726').read_text(),'10\n')
        self.assertEqual((self.state/'guidance-1726.md').read_text(),'standing guidance\n')

    def test_failure_record_without_escalation_recovers_publication(self):
        collection(self.ev, 1726, self.head, 'begin')
        collection(self.ev, 1726, self.head, 'fail', 'npm ci failed: ENOSPC')
        self.shell()
        self.assertIn('npm ci failed: ENOSPC', (self.state / 'ESCALATE-1726').read_text())
        self.assertEqual((self.state / 'events').read_text().count('\nwake\n'), 1)

    def test_producer_publication_failure_escalates(self):
        events = self.shell(body='gate_failed() { return 9; }')
        self.assertIn('gate evidence publication failed', self.record()['reason'])
        self.assertNotIn('\nrepair\n', events)

    def test_producer_cannot_hand_over_unbound_evidence(self):
        self.shell(body='gate_failed() { echo "unbound finding" > "$S/evidence-$1.md"; }')
        self.assertIn('collected evidence verification failed', self.record()['reason'])

    def test_interrupted_collection_is_bounded(self):
        collection(self.ev, 1726, self.head, 'begin')
        events = self.shell()
        self.assertNotIn('\ngate\n', events)
        self.assertIn('previous collection interrupted', self.record()['reason'])
        self.assertIn('\nwake\n', events)

    def test_continuation_epoch_permits_new_collection(self):
        collection(self.ev, 1726, self.head, 'begin')
        collection(self.ev, 1726, self.head, 'fail', 'old failure')
        lifecycle = self.state / 'pr-lifecycle-1726.json'
        row = json.loads(lifecycle.read_text())
        row['epoch'] = 2
        lifecycle.write_text(json.dumps(row))
        self.assertIn('\ngate\n', self.shell())
        self.assertEqual(self.record()['epoch'], 2)

    def test_passing_gate_binds_transcript_before_review(self):
        events = self.shell(mode='pass')
        self.assertTrue(verify(self.ev, 1726, self.head))
        self.assertIn('\nprepared\n', events)
        self.assertNotIn('\nrepair\n', events)

    def test_head_movement_escalates_before_running_gate(self):
        events = self.shell(checkout='c' * 40)
        self.assertNotIn('\ngate\n', events)
        self.assertIn('head moved before collection', self.record()['reason'])

    def test_retired_run_collects_even_when_identity_is_current(self):
        seal(self.ev, 1726, self.head, 'retired-run')
        self.assertIn('\ngate\n', self.shell(retired=True))

    def test_github_enrichment_preserves_verified_binding(self):
        (self.state / 'fixcount-1726').write_text('0\n')
        self.ev.write_text('# Why (checks, now)\n- job 123 contracts\n')
        seal(self.ev, 1726, self.head, 'github-run')
        events = self.shell()
        self.assertIn('actual job assertion', self.ev.read_text())
        self.assertTrue(verify(self.ev, 1726, self.head))
        self.assertIn('\nrepair\n', events)
        self.assertNotIn('\ngate\n', events)

    def test_verifier_still_rejects_missing_wrong_head_and_modified_bytes(self):
        with self.assertRaises(OSError):
            verify(self.ev, 1726, self.head)
        seal(self.ev, 1726, self.head, 'run')
        with self.assertRaises(ValueError):
            verify(self.ev, 1726, 'b' * 40)
        self.ev.write_text(self.ev.read_text() + 'supervisor history\n')
        with self.assertRaises(ValueError):
            verify(self.ev, 1726, self.head)


if __name__ == '__main__':
    unittest.main()
