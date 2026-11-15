from sup.tests.support.prep_source import read_prep
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
PREP = read_prep((ROOT / 'prep.sh'))
def section(start, end):
    if start not in PREP or end not in PREP:
        return ''
    return PREP[PREP.index(start):PREP.index(end)]

FUNCTIONS = section('fix_verdict() {', '\nexec 9>')
FLOW = section('    LA_NEW=""; _admission_retry=0', '    [ -n "$LA_TC" ] && [ -s "$W/libadmit-frozen.md" ]')
UNCLASSIFIED = section('  if [ -z "${_infra_only:-}" ] && [ -z "${_verdict:-}" ]', '  # Conflicts caused by main moving')


def verdict(name, paths=None, reason='because'):
    return json.dumps(dict(verdict=name, paths=paths or ['src/file'], reason=reason))


class FixRound(unittest.TestCase):
    def run_flow(self, outputs, records, *, banners=None, admission=True, dirty=False):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            (p / 'repo/.autopilot').mkdir(parents=True)
            (p / 'state').mkdir()
            (p / 'fix.md').write_text('prompt')
            (p / 'state/evidence-42.md').write_text('# original evidence\n')
            (p / 'state/fixcount-42').write_text('1\n')  # one adopted prior round plus this actual reserved writer
            for i, (out, record) in enumerate(zip(outputs, records), 1):
                if out is not None:
                    (p / f'out{i}').write_text(out)
                if record is not None:
                    (p / f'verdict{i}').write_text(record)
            script = '''
set -u
W=$TMPCASE; S=$W/state; D=$ROOT; fixpr=42; cnt=2; R=test; LA_REL=x; LA_SHA=123456789012; CODEX_RUN_RC=0; br=fix
cd "$W/repo"
log() { echo "$*" >> "$W/events"; }
gh() { echo "gh $*" >> "$W/events"; }
mirror_esc() { :; }; wake_sup() { :; }; mark_prepared() { echo prepared >> "$W/events"; }
la_get() { if [[ "$1" == by-pr/* ]]; then [ "$ADMISSION" = 1 ] && echo task; else echo original; fi; }
la_archive() { :; }
# F057/F058: explicit writer delta and pilot verification boundary fixtures.
# G017: missing admission leaves source unchanged; CHANGED models a real repair.
nochange_has_repair() { [ "$DIRTY" = 1 ] || [ "${_verdict:-}" = CHANGED ]; }
nochange_main_defect() { return 1; }
git() { [ "$1" != -C ] || shift 2; case "$1" in rev-parse) printf '%040d\n' 1;; status) :;; esac; }
codex_run() {
  if [ "$ISOLATION_FLOW" = prep-library ]; then
    echo phaseA >> "$W/events"
    if grep -qF '.autopilot/repair-notes.md' "$2" && [ -s .autopilot/repair-notes.md ]; then
      cat .autopilot/repair-notes.md >> "$W/phaseA-notes-read"
      if grep -qF 'LIBRARY_ADMISSION_MISSING: api | lib' .autopilot/repair-notes.md; then
        echo 'LIBRARY_ADMISSION: api | lib@1 | api | docs | src/file' >> .autopilot/task-libadmit.md
      fi
    fi
    echo unchanged > "$W/libadmit-fix.out"; return
  fi
  REPAIR_GUIDANCE_SHA=-
  repair_writer_reserve "$W/repo" "$2" || return
  n=$(cat "$W/n" 2>/dev/null || echo 0); n=$((n+1)); echo "$n" > "$W/n"
  CODEX_LOG_OFFSET=$(stat -c %s "$W/fix.out.log" 2>/dev/null || echo 0); CODEX_RUN_RC=0
  [ ! -f "$W/out$n" ] || cp "$W/out$n" "$W/fix.out"
  [ ! -f "$W/verdict$n" ] || cp "$W/verdict$n" .autopilot/round-verdict.json
  case ",$BANNERS," in *",$n,"*) echo 'session id: test' >> "$W/fix.out.log";; *) echo 'no session' >> "$W/fix.out.log";; esac
}
''' + (ROOT/'sup/prep/claims.sh').read_text() + '\n' + FUNCTIONS + '\n' + FLOW + '\necho continued verdict=${_verdict:-} >> "$W/events"\n'
            from sup.tests.repair_round_fixture import shell_initialize
            script = script.replace(FLOW, shell_initialize(42) + '\n' + FLOW, 1)
            env = dict(os.environ, TMPCASE=tmp, ROOT=str(ROOT), ADMISSION=str(int(admission)), DIRTY=str(int(dirty)), BANNERS=','.join(map(str, banners if banners is not None else range(1, len(outputs)+1))))
            proc = subprocess.run(['bash', '-c', script], env=env, text=True, capture_output=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            return {f: (p / f).read_text() if (p / f).exists() else '' for f in ['events', 'phaseA-notes-read', 'repo/.autopilot/task-libadmit.md', 'state/evidence-42.md', 'state/repair-notes-42.md', 'state/ESCALATE-42', 'state/fixcount-42']}

    def test_changed_continues_and_invalid_verdicts_stop(self):
        # F057 (b2-ledger): a mandatory valid verdict cannot be optional.
        r=self.run_flow(['done'],[verdict('CHANGED')])
        self.assertIn('continued verdict=CHANGED',r['events'])
        for record in [None,'{bad',verdict('BOGUS'),json.dumps(dict(verdict='CHANGED',paths=[1],reason='x'))]:
            with self.subTest(record=record):
                r=self.run_flow(['done'],[record])
                self.assertNotIn('continued',r['events'])
                self.assertIn('INVALID_VERDICT',r['state/repair-notes-42.md'])

    def test_supervisor_verdicts_escalate_with_details(self):
        for name in ['SCOPE_UPDATE_REQUIRED', 'NEEDS_SUPERVISOR', 'AUTHORITY']:
            with self.subTest(name=name):
                r = self.run_flow(['done'], [verdict(name)])
                self.assertIn(name, r['state/repair-notes-42.md']); self.assertIn('src/file', r['state/repair-notes-42.md'])
                self.assertIn('decision-needed', r['state/ESCALATE-42']); self.assertEqual(r['state/fixcount-42'], '2\n')

    def test_legacy_escalations(self):
        for out in ['STATE: SCOPE_UPDATE_REQUIRED\nreason', '**SCOPE_UPDATE_REQUIRED:** reason', 'STATE: DEPENDENCY_REQUEST']:
            with self.subTest(out=out):
                # F057: valid terminal verdict accompanies legacy explanatory output.
                self.assertIn('decision-needed', self.run_flow([out], [verdict('NEEDS_SUPERVISOR')])['state/ESCALATE-42'])

    def test_regate_verdicts(self):
        for name in ['MAIN_DEFECT', 'STALE']:
            with self.subTest(name=name):
                r = self.run_flow(['done'], [verdict(name)])
                # F058: writer MAIN_DEFECT/STALE claims need pilot proof.
                self.assertIn('unverified '+name,r['state/repair-notes-42.md'])
                self.assertIn('# original evidence',r['state/evidence-42.md'])
                self.assertIn('decision-needed',r['state/ESCALATE-42'])
                self.assertEqual(r['state/fixcount-42'], '2\n')

    def test_missing_admission_repeats_then_continues(self):
        for record, out in [(verdict('LIBRARY_ADMISSION_MISSING'), 'need'), (verdict('LIBRARY_ADMISSION_MISSING'), 'LIBRARY_ADMISSION_MISSING: api | lib')]:
            with self.subTest(record=record):
                r = self.run_flow([out, 'done'], [record, verdict('CHANGED')])
                self.assertEqual(r['events'].count('phaseA'), 2); self.assertIn('continued', r['events'])
                self.assertIn('PHASE A MUST ADMIT', r['state/repair-notes-42.md'])
                self.assertEqual(r['state/fixcount-42'], '2\n')
                self.assertEqual(r['state/evidence-42.md'], '# original evidence\n')

    def test_phase_a_reads_missing_request_and_appends_admission(self):
        request = 'LIBRARY_ADMISSION_MISSING: api | lib'
        r = self.run_flow([request, 'done'],
                          [verdict('LIBRARY_ADMISSION_MISSING'), verdict('CHANGED')])
        self.assertIn(request, r['phaseA-notes-read'])
        self.assertIn('LIBRARY_ADMISSION: api | lib@1', r['repo/.autopilot/task-libadmit.md'])
        self.assertIn('continued verdict=CHANGED', r['events'])
        self.assertEqual(r['state/evidence-42.md'], '# original evidence\n')
        self.assertEqual(r['state/ESCALATE-42'], '')

    def test_missing_admission_twice_or_no_archive_escalates(self):
        for admission in [True, False]:
            r = self.run_flow(['LIBRARY_ADMISSION_MISSING: api', 'LIBRARY_ADMISSION_MISSING: api'], [verdict('LIBRARY_ADMISSION_MISSING')]*2, admission=admission)
            self.assertIn('DEPENDENCY_REQUEST', r['state/repair-notes-42.md']); self.assertIn('decision-needed', r['state/ESCALATE-42'])
            self.assertEqual(r['state/fixcount-42'], '2\n')

    def test_G017_missing_admission_after_source_edit_preserves_repair(self):
        r=self.run_flow(['need'],[verdict('LIBRARY_ADMISSION_MISSING')],dirty=True)
        self.assertIn('ADMISSION_RETRY_DIRTY',r['state/repair-notes-42.md'])
        self.assertEqual(r['events'].count('phaseA'),1)
        self.assertNotIn('continued',r['events'])
        self.assertEqual(r['state/fixcount-42'],'2\n')

    def test_agent_did_not_run(self):
        for out, banners in [(None, [1]), ('', [1]), ('done', []), ('done', [2])]:
            with self.subTest(out=out, banners=banners):
                r = self.run_flow([out], [None], banners=banners)
                self.assertIn('fix agent did not run (INFRA, not counted)', r['events']); self.assertNotIn('continued', r['events'])
                self.assertEqual(r['state/fixcount-42'], '2\n')

    def test_unclassified_logging_uses_actual_shell(self):
        script = '''fixpr=42; cnt=2; br=branch; bodyupd=""; _verdict=""; _infra_only=""
log() { echo "$*"; }; git() { printf '%040d\n' 1; }
''' + UNCLASSIFIED
        p = subprocess.run(['bash', '-c', script], text=True, capture_output=True)
        self.assertEqual(p.returncode, 0); self.assertIn('NOCHANGE class=UNCLASSIFIED pr=42 round=3', p.stdout)

    def test_receipt_is_bound_to_run_and_log_segment(self):
        from sup.launch_accounting import session_ran
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp); log = p / 'log'; receipt = p / 'receipt.json'
            log.write_text(f'session id: old\nISOLATION mode=enforce run=abc evidence={p}\n')
            offset = len('session id: old\n')
            receipt.write_text(json.dumps(dict(mode='enforce', run_id='abc', launcher_complete=True, exit_code=0)))
            self.assertTrue(session_ran(log, offset, 0))
            self.assertFalse(session_ran(log, offset, 1))
            receipt.write_text(json.dumps(dict(mode='enforce', run_id='other', launcher_complete=True, exit_code=0)))
            self.assertFalse(session_ran(log, offset, 0))
            log.write_text('session id: old\nno session\n')
            self.assertFalse(session_ran(log, offset, 0))

if __name__ == '__main__':
    unittest.main()
