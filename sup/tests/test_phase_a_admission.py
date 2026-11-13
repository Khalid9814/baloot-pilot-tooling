"""Phase A accepts existing coverage without inventing a repair verdict."""
import hashlib
import json
from pathlib import Path
import unittest

from sup.tests.test_polish3_b1_prep import Prep, function, section


class PhaseA(Prep):
    def setUp(self):
        super().setUp()
        self.admission = self.repo/'.autopilot/TASK-libadmit.md'
        self.admission.write_text('LIBRARY_ADMISSION: events | Python@3.12 | json.loads | installed docs | source\n')
        self.original = self.admission.read_bytes()
        (self.root/'archive/TASK').mkdir(parents=True)
        (self.root/'archive/by-pr').mkdir()
        (self.root/'archive/TASK/latest.md').write_bytes(self.original)
        (self.root/'archive/by-pr/7').write_text('TASK\n')
        (self.root/'work/fix.md').write_text('Repair source. Commit your work.\nMANDATORY: end this round by writing .autopilot/round-verdict.json as JSON\n')
        (self.root/'state/evidence-7.md').write_text('Repair source\n')

    def run_writer(self, mode='unchanged', round_phase=False, after=''):
        functions = '\n'.join(function(n) for n in (
            'phase_a_identity', 'la_get', 'writer_admission_before',
            'writer_admission_recover', 'writer_admission_after'))
        script = functions + r'''
LA_TC=TASK; LA_ARCH="$CASE/archive"; LA_NEW=""; ISOLATION_FLOW=prep-fix
claim_fence(){ :; }
la_archive(){
  [ "$MODE" != archive-fail ] || return 1
  cp ".autopilot/$LA_TC-libadmit.md" "$LA_ARCH/$LA_TC/latest.md"
  [ "$MODE" != archive-tamper ] || echo tampered >> "$LA_ARCH/$LA_TC/latest.md"
  echo archived >> "$W/events"
}
nochange_verdict_round(){ echo CHARGED >> "$W/round-charges"; return 92; }
fix_escalate(){ echo "STOP $*"; exit 0; }
codex_run(){
  [ "$ISOLATION_FLOW" = prep-library ] || return 91
  if [ "$2" = "$W/libadmit-fix.md" ]; then
    echo 'existing admission covers round' > "$3"
    return
  fi
  python3 - "$3" "$MODE" <<'RECEIPT'
import hashlib, json, sys
from pathlib import Path
path = Path('.autopilot/TASK-libadmit.md')
mode = sys.argv[2]
if mode in ('append', 'archive-fail', 'archive-tamper'):
    with path.open('ab') as stream:
        stream.write(b'LIBRARY_ADMISSION: parsing | Python@3.12 | json.load | installed docs | source\n')
if mode == 'missing':
    Path(sys.argv[1]).write_text('LIBRARY_ADMISSION_MISSING: required API\n')
elif mode == 'dependency':
    Path(sys.argv[1]).write_text('STATE: DEPENDENCY_REQUEST\n')
else:
    receipt = dict(verdict='ADMITTED', paths=[str(path)] if mode in ('append', 'archive-fail', 'archive-tamper') else [],
                   admission_sha256=hashlib.sha256(path.read_bytes()).hexdigest(), reason='Existing entries cover writer')
    if mode.startswith('verdict-'): receipt['verdict'] = mode[len('verdict-'):]
    if mode == 'bad-sha': receipt['admission_sha256'] = '0'*64
    if mode == 'bad-paths': receipt['paths'] = ['.autopilot/round-verdict.json']
    if mode == 'old-contract':
        Path('.autopilot/round-verdict.json').write_text(json.dumps(dict(verdict='CHANGED', paths=['.autopilot/round-verdict.json'], reason='no missing admission')))
    Path(sys.argv[1]).write_text(json.dumps(receipt))
RECEIPT
}
'''
        if round_phase:
            script += section('    LA_TC=$(la_get "by-pr/$fixpr")', '    rm -f .autopilot/round-verdict.json "$W/fix.out"')
        script += '''
writer_admission_before "$CASE/repo" "$W/fix.md" || exit 23
echo WRITER
writer_admission_after || exit 24
''' + after
        return self.sh(script, MODE=mode)

    def test_no_new_admission_round_reaches_writer_with_archived_sha(self):
        p = self.run_writer(round_phase=True)
        self.assertEqual(p.returncode, 0, p.stderr+p.stdout)
        self.assertIn('WRITER', p.stdout)
        self.assertEqual(self.admission.read_bytes(), self.original)
        receipt = json.loads((self.root/'work/writer-admission.out').read_text())
        self.assertEqual(receipt['verdict'], 'ADMITTED')
        self.assertEqual(receipt['paths'], [])
        self.assertEqual(receipt['admission_sha256'], hashlib.sha256(self.original).hexdigest())
        self.assertFalse((self.root/'work/events').exists(), 'unchanged admission must reuse its archive')
        self.assertFalse((self.repo/'.autopilot/round-verdict.json').exists())
        prompt = (self.root/'work/writer-admission.md').read_text()
        self.assertNotIn('MANDATORY: end this round', prompt)
        self.assertIn('No other file edits, including round-verdict.json', prompt)

    def test_missing_admission_and_unavailable_dependency_stop_writer(self):
        for mode in ('missing', 'dependency', 'bad-sha', 'bad-paths'):
            with self.subTest(mode=mode):
                p = self.run_writer(mode)
                self.assertEqual(p.returncode, 23, p.stdout+p.stderr)
                self.assertNotIn('WRITER', p.stdout)

    def test_archive_mismatch_stops_unchanged_admission(self):
        (self.root/'archive/TASK/latest.md').write_text('other admission\n')
        p = self.run_writer()
        self.assertEqual(p.returncode, 23, p.stdout+p.stderr)
        self.assertNotIn('WRITER', p.stdout)

    def test_archive_failure_or_changed_archive_prevents_writer_without_round_charge(self):
        for mode in ('archive-fail', 'archive-tamper'):
            with self.subTest(mode=mode):
                self.admission.write_bytes(self.original)
                (self.root/'archive/TASK/latest.md').write_bytes(self.original)
                p = self.run_writer(mode)
                self.assertEqual(p.returncode, 23, p.stdout+p.stderr)
                self.assertNotIn('WRITER', p.stdout)
                self.assertFalse((self.root/'work/round-charges').exists())

    def test_implementation_verdicts_never_authorize_admission_or_charge_round(self):
        for verdict in ('CHANGED', 'MAIN_DEFECT', 'STALE', 'LIBRARY_ADMISSION_MISSING'):
            with self.subTest(verdict=verdict):
                p = self.run_writer('verdict-'+verdict)
                self.assertEqual(p.returncode, 23, p.stdout+p.stderr)
                self.assertNotIn('WRITER', p.stdout)
                self.assertFalse((self.root/'work/round-charges').exists())

    def test_append_archived_before_writer_and_frozen_mutation_stops(self):
        p = self.run_writer('append', after='echo changed >> .autopilot/TASK-libadmit.md\nwriter_admission_after || exit 24\n')
        self.assertEqual(p.returncode, 24, p.stdout+p.stderr)
        self.assertIn('WRITER', p.stdout)
        self.assertEqual((self.root/'work/events').read_text(), 'archived\n')
        self.assertEqual((self.root/'archive/TASK/latest.md').read_bytes(), (self.root/'work/libadmit-frozen.md').read_bytes())

    def test_old_verdict_write_still_fails_phase_a_purity(self):
        p = self.run_writer('old-contract')
        self.assertEqual(p.returncode, 23, p.stdout+p.stderr)
        self.assertNotIn('WRITER', p.stdout)

    def incident(self, name='task-incident-slot6.fixture', pr='7', dirty=False):
        recovery = self.root/'state'/name
        (recovery/'logs').mkdir(parents=True)
        marker = self.root/'state'/('ESCALATE-task-'+name)
        marker.write_text(f'TASK RECOVERY: admission-before-writer; recovery={recovery}; pr={pr}\n')
        (recovery/'incident').write_text('reason: admission-before-writer\ncapture_rc: 0\n')
        for path in ('work.patch', 'index.patch', 'untracked.list'):
            (recovery/path).write_text('repair bytes' if dirty else '')
        for path in ('TASK-libadmit.md', 'libadmit-frozen.md', 'writer-admission-before.md'):
            (recovery/'logs'/path).write_bytes(self.original)
        (recovery/'logs/round-verdict.json').write_text(json.dumps(dict(verdict='CHANGED', paths=['.autopilot/round-verdict.json'])))
        return recovery, marker

    def test_pilot_resolves_matching_metadata_incident_after_fresh_admission(self):
        recovery, marker = self.incident()
        original = marker.read_bytes()
        p = self.run_writer(round_phase=True)
        self.assertEqual(p.returncode, 0, p.stdout+p.stderr)
        self.assertFalse(marker.exists())
        self.assertEqual(marker.with_name(marker.name+'.handled-admission-contract').read_bytes(), original)
        self.assertIn(hashlib.sha256(self.original).hexdigest(), (recovery/'resolution').read_text())
        self.assertEqual((recovery/'writer-admission-receipt.json').read_bytes(), (self.root/'work/writer-admission.out').read_bytes())
        self.assertTrue((recovery/'logs/round-verdict.json').exists())

    def test_pilot_retains_incident_when_admission_missing(self):
        recovery, marker = self.incident()
        p = self.run_writer('missing')
        self.assertEqual(p.returncode, 23, p.stdout+p.stderr)
        self.assertTrue(marker.exists())
        self.assertFalse((recovery/'resolution').exists())

    def test_pilot_keeps_other_pr_dirty_or_different_admission_incidents(self):
        incidents = [self.incident('task-incident-slot6.other', pr='8'),
                     self.incident('task-incident-slot6.dirty', dirty=True),
                     self.incident('task-incident-slot6.old')]
        (incidents[-1][0]/'logs/TASK-libadmit.md').write_text('older bytes')
        p = self.run_writer()
        self.assertEqual(p.returncode, 0, p.stdout+p.stderr)
        for recovery, marker in incidents:
            self.assertTrue(marker.exists())
            self.assertFalse((recovery/'resolution').exists())

    def test_verdict_only_path_is_never_changed(self):
        verdict = self.repo/'.autopilot/round-verdict.json'
        for paths, expected in [(['.autopilot/round-verdict.json'], ''),
                                (['./.autopilot/round-verdict.json'], ''),
                                (['source', '.autopilot/round-verdict.json'], 'CHANGED')]:
            with self.subTest(paths=paths):
                verdict.write_text(json.dumps(dict(verdict='CHANGED', paths=paths, reason='fixture')))
                p = self.sh(function('fix_verdict')+'\nfix_verdict .autopilot/round-verdict.json\n')
                self.assertEqual(p.returncode, 0, p.stderr)
                self.assertEqual(p.stdout.strip(), expected)


def load_tests(loader, tests, pattern):
    return unittest.TestSuite(PhaseA(name) for name in PhaseA.__dict__ if name.startswith('test_'))


if __name__ == '__main__':
    unittest.main()
