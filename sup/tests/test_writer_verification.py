"""Offline exact-commit writer handoffs; gate and network boundaries are adapters."""
import json
import re
import shutil
from pathlib import Path
import unittest

from sup.tests.test_polish3_b1_prep import Prep, ROOT, function, section


class WriterVerification(Prep):
    def setUp(self):
        super().setUp()
        self.base = self.git('rev-parse', 'HEAD')
        (self.root/'work/repo').symlink_to(self.repo, target_is_directory=True)
        for name in ('nochange_preflight.py', 'primary_evidence.py', 'state_generation.py'):
            shutil.copyfile(ROOT/'sup'/name, self.root/'tools/sup'/name)
        shutil.copytree(ROOT/'sup/author_check_result', self.root/'tools/sup/author_check_result')
        shutil.copytree(ROOT/'sup/repair_projection', self.root/'tools/sup/repair_projection',dirs_exist_ok=True)
        shutil.copytree(
            ROOT/'sup/state_generation_parts',
            self.root/'tools/sup/state_generation_parts',
            dirs_exist_ok=True,
        )
        (self.root/'tools/sup/author_selfcheck.py').write_text(
            "import os,sys\nfrom pathlib import Path\n"
            "if sys.argv[1:2]==['--assemble']:sys.exit(0)\n"
            "with (Path(os.environ['CASE'])/'state/events').open('a') as f:f.write('writer-checks\\n')\n"
            "sys.exit(int(os.environ.get('CHECK_RC','0')))\n")
        (self.repo/'.autopilot/task-packet.md').write_text('EXPECTED_FILES: ["source"]\nSAFETY_CHECK: same repair\n')
        (self.root/'work/libadmit-frozen.md').write_text('NONE: fixture\n')
        (self.root/'work/libadmit-retrieved.md').write_text('NONE: fixture\n')
        (self.repo/'.autopilot/pr-body-current.md').write_text('body\n')
        (self.repo/'source').write_text('repair\n')
        self.git('commit', '-qam', 'writer repair')
        self.head = self.git('rev-parse', 'HEAD')
        self.verdict()
        (self.root/'state/fixcount-7').write_text('2\n')
        (self.root/'state/nochange-real-7').write_text('1\n')

    def verdict(self, **changes):
        obj = dict(verdict='NEEDS_SUPERVISOR', blocker='OUTSIDE_SANDBOX_VERIFICATION',
                   paths=['source'], reason='Only remaining verification needs the pilot lane.')
        obj.update(changes)
        (self.repo/'.autopilot/round-verdict.json').write_text(json.dumps(obj))

    def helpers(self):
        return '\n'.join(function(n) for n in (
            'fix_verdict', 'writer_verification_check', 'writer_verification_attempt', 'writer_verification_round',
            'writer_verification_release', 'writer_verification_resolved',
            'writer_verification_capture', 'writer_verification_alert',
            'writer_verification_candidates', 'writer_verification_restore', 'task_incident'))

    def run_round(self, mode='pass', check_rc='0', before='', after='', route=False):
        # The retained source repair was produced by a real leased writer.
        # Direct verifier fixtures already include that writer in their total
        # of two; the dispatch fixture starts with two prior rounds and reaches
        # three. Deterministic restore never reserves another writer.
        from sup.tests.repair_round_fixture import shell_initialize
        if not hasattr(self, '_fixture_writer_heads'):
            self._fixture_writer_heads=set()
            (self.root/'state/fixcount-7').write_text('2\n' if route else '1\n')
        initialize=shell_initialize(7).replace('sys.path.insert(0,sys.argv[1])',
                                               f'sys.path.insert(0,{str(ROOT)!r})')
        setup=(ROOT/'sup/prep/claims.sh').read_text()+'\n'+initialize
        head=self.git('rev-parse','HEAD')
        if 'writer_verification_restore' not in before and head not in self._fixture_writer_heads:
            (self.root/'work/fixture-writer.md').write_text('actual private writer reservation\n')
            setup+='\nREPAIR_GUIDANCE_SHA=-; ISOLATION_FLOW=prep-fix\nrepair_writer_reserve "$PWD" "$W/fixture-writer.md" || exit 91\nREPAIR_WRITER_UNCERTAIN=0 repair_round_complete 0 || exit 92\n'
            self._fixture_writer_heads.add(head)
        body = setup+'\n'+self.helpers()+r'''

FIX_START_HEAD=BASE; BALOOT_HOST=khalidWorks; cnt=$(cat "$S/fixcount-$fixpr")
claim_fence(){ :; }
setup_tree(){ :; }
lease_publish(){ "$@"; }
fix_escalate(){ echo "escalate $1" >> "$S/events"; }
wake_sup(){ echo "wake $*" >> "$S/events"; }
local_gate(){
  echo gate >> "$S/events"
  printf 'GATE IDENTITY head=%s\n### FAILED: actual test\nnot ok 1 - fixture assertion\n' "$(git rev-parse HEAD)" > "$W/gate.log"
  [ "$MODE" = pass ]
}
record_gate_pass(){ echo receipt >> "$S/events"; }
author_selfcheck(){ echo selfcheck >> "$S/events"; }
publication_gate(){ echo publication-gate >> "$S/events"; }
ensure_draft(){ echo draft >> "$S/events"; }
published_head_matches(){ echo published-head >> "$S/events"; }
git_push(){ echo push >> "$S/events"; }
lease_publish(){
  if [ "$1 $2" = 'git push' ]; then git_push
  else echo "lease $*" >> "$S/events"; fi
}
mark_prepared(){ echo prepared >> "$S/events"; }
gate_failed(){
  cp "$W/gate.log" "$S/evidence-$1.md"
  python3 "$D/sup/primary_evidence.py" seal "$S/evidence-$1.md" "$1" "$(git rev-parse HEAD)" fixture || return
  echo evidence >> "$S/events"
}
la_load_pr(){ LA_TC=TASK; }
owner_grant(){ echo 20; }
'''.replace('FIX_START_HEAD=BASE', 'FIX_START_HEAD='+self.base)
        body += '\n'+function('gpush')+'\n'+before+'\n'
        if route:
            body += r'''
_verdict=$(fix_verdict .autopilot/round-verdict.json); _legacy=""
_detail=$(cat .autopilot/round-verdict.json)
'''
            source = section('    case "$_verdict" in', '      MAIN_DEFECT|STALE)')
            body += source + '\n    esac\n'
        else:
            body += 'writer_verification_round\n'
        return self.sh(body+'\n'+after, MODE=mode, CHECK_RC=check_rc)

    def events(self):
        p = self.root/'state/events'
        return p.read_text() if p.exists() else ''

    def test_typed_blocker_runs_checks_gate_and_normal_push_on_pass(self):
        p = self.run_round(route=True)
        self.assertEqual(p.returncode, 0, p.stdout+p.stderr)
        ev = self.events()
        for event in ('writer-checks', 'gate', 'draft', 'selfcheck', 'publication-gate', 'push', 'published-head', 'prepared'):
            self.assertIn(event+'\n', ev)
        self.assertLess(ev.index('writer-checks'), ev.index('gate'))
        self.assertLess(ev.index('gate'), ev.index('push'))
        self.assertEqual((self.root/'state/fixcount-7').read_text(), '3\n') # prior two rounds + one writer
        self.assertEqual((self.root/'state/nochange-real-7').read_text(), '1\n')

    def test_failure_retains_commit_sealed_primary_evidence_and_no_nochange(self):
        p = self.run_round('fail', route=True)
        self.assertEqual(p.returncode, 0, p.stdout+p.stderr)
        ev = self.events()
        self.assertIn('evidence\n', ev)
        self.assertNotIn('push\n', ev)
        self.assertNotIn('prepared\n', ev)
        recoveries = list((self.root/'state').glob('task-incident-*'))
        self.assertEqual(len(recoveries), 1)
        recovery = recoveries[0]
        self.assertEqual((recovery/'verification-failed-head').read_text().strip(), self.head)
        self.assertTrue((recovery/'history.bundle').exists())
        self.assertTrue((recovery/'verification-evidence.md.identity.json').exists())
        p = self.sh(self.helpers()+'\nwriter_verification_candidates\n')
        self.assertIn('7 '+str(recovery), p.stdout, p.stderr)
        self.assertEqual((self.root/'state/nochange-real-7').read_text(), '1\n')

    def test_other_and_legacy_supervisor_verdicts_escalate(self):
        for blocker in (None, 'AUTHORITY', 'OUTSIDE_SANDBOX_VERIFICATION_AND_SCOPE'):
            with self.subTest(blocker=blocker):
                self.verdict(blocker=blocker)
                p = self.run_round(route=True)
                self.assertEqual(p.returncode, 0, p.stderr)
                self.assertIn('escalate NEEDS_SUPERVISOR', self.events())
                self.assertNotIn('gate\n', self.events())

    def test_out_of_scope_commits_dirty_tree_and_check_failure_refused(self):
        (self.repo/'outside').write_text('forbidden\n')
        self.git('add', 'outside'); self.git('commit', '-qm', 'outside scope')
        p = self.run_round()
        self.assertEqual(p.returncode, 1, p.stdout+p.stderr)
        self.assertIn('escalate SCOPE_UPDATE_REQUIRED', self.events())
        self.assertNotIn('gate\n', self.events())
        self.git('reset', '--hard', self.head)
        (self.repo/'source').write_text('uncommitted\n')
        self.assertEqual(self.run_round().returncode, 1)
        self.git('reset', '--hard', self.head)
        self.assertEqual(self.run_round(check_rc='1').returncode, 1)
        self.assertIn('deterministic writer checks failed', self.events())
        attempt = next((self.root/'state/writer-verification/7').glob('*.json'))
        self.assertEqual(json.loads(attempt.read_text())['status'], 'checks-failed')
        self.assertNotIn('gate\n', self.events())

    def test_hidden_out_of_scope_commit_is_refused_even_if_reverted(self):
        (self.repo/'outside').write_text('forbidden\n')
        self.git('add', 'outside'); self.git('commit', '-qm', 'outside scope')
        self.git('rm', 'outside'); self.git('commit', '-qm', 'remove outside')
        p = self.run_round()
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertNotIn('gate\n', self.events())

    def test_failed_gate_restores_commit_and_fresh_evidence_for_next_writer(self):
        self.run_round('fail')
        recovery = next((self.root/'state').glob('task-incident-*'))
        self.git('reset', '--hard', self.base)
        before = f'WRITER_RECOVERY={recovery}\nwriter_verification_restore || exit 27\necho next-writer >> "$S/events"\nexit 0\n'
        p = self.run_round(before=before)
        self.assertEqual(p.returncode, 0, p.stdout+p.stderr)
        self.assertIn('next-writer\n', self.events())
        self.assertEqual(self.git('rev-parse', 'HEAD'), self.head)
        self.assertFalse((recovery/'resolution').exists())
        self.assertTrue((self.root/'state'/('ESCALATE-task-'+recovery.name)).exists())

    def test_typed_incident_recovery_runs_gate_without_writer(self):
        self.run_round('fail')
        recovery = next((self.root/'state').glob('task-incident-*'))
        (recovery/'verification-failed-head').unlink()
        shutil.rmtree(self.root/'state/writer-verification')
        self.git('reset', '--hard', self.base)
        (self.root/'state/events').write_text('')
        before = f'WRITER_RECOVERY={recovery}\nwriter_verification_restore\nexit $?\n'
        p = self.run_round(before=before)
        self.assertEqual(p.returncode, 2, p.stdout+p.stderr)
        self.assertIn('push\n', self.events())
        self.assertTrue((recovery/'resolution').exists())

    def test_recovery_refuses_new_remote_commit_and_changed_admission(self):
        self.run_round('fail')
        recovery = next((self.root/'state').glob('task-incident-*'))
        self.git('reset', '--hard', self.base)
        (self.root/'work/libadmit-retrieved.md').write_text('different archive\n')
        p = self.run_round(before=f'WRITER_RECOVERY={recovery}\nwriter_verification_restore || exit 27\n')
        self.assertEqual(p.returncode, 27, p.stdout+p.stderr)
        self.assertFalse((recovery/'resolution').exists())


    def test_automatic_main_integration_allowed_but_resolution_edits_refused(self):
        writer = self.head
        self.git('checkout', '-qb', 'upstream', self.base)
        (self.repo/'upstream-only').write_text('main\n')
        self.git('add', 'upstream-only'); self.git('commit', '-qm', 'main advance')
        self.git('update-ref', 'refs/remotes/origin/main', 'HEAD')
        self.git('checkout', '-qb', 'repair', writer)
        self.git('merge', '--no-edit', 'upstream')
        p = self.run_round()
        self.assertEqual(p.returncode, 0, p.stdout+p.stderr)
        (self.repo/'upstream-only').write_text('smuggled resolution\n')
        self.git('add', 'upstream-only'); self.git('commit', '--amend', '--no-edit', '-q')
        (self.root/'state/events').write_text('')
        p = self.run_round()
        self.assertEqual(p.returncode, 1, p.stdout+p.stderr)
        self.assertIn('escalate SCOPE_UPDATE_REQUIRED', self.events())
        self.assertNotIn('gate\n', self.events())

    def test_rename_cannot_hide_out_of_scope_destination(self):
        self.git('mv', 'source', 'outside'); self.git('commit', '-qm', 'rename out of scope')
        p = self.run_round()
        self.assertEqual(p.returncode, 1, p.stdout+p.stderr)
        self.assertNotIn('gate\n', self.events())

    def test_next_repair_changed_verdict_failure_keeps_recoverable_custody(self):
        self.run_round('fail')
        recovery = next((self.root/'state').glob('task-incident-*'))
        (self.repo/'source').write_text('next repair\n')
        self.git('commit', '-qam', 'next repair')
        head = self.git('rev-parse', 'HEAD')
        self.verdict(verdict='CHANGED', blocker=None)
        p = self.run_round('fail', before=f'WRITER_RECOVERY={recovery}\n')
        self.assertEqual(p.returncode, 1, p.stdout+p.stderr)
        self.assertTrue((recovery/'resolution').exists())
        result = self.sh(self.helpers()+'\nwriter_verification_candidates\n')
        candidates = result.stdout.strip().splitlines()
        self.assertEqual(len(candidates), 1, result.stdout+result.stderr)
        new = Path(candidates[0].split(' ', 1)[1])
        self.assertNotEqual(new, recovery)
        self.assertEqual((new/'verification-failed-head').read_text().strip(), head)

    def second_repair(self):
        self.assertEqual(self.run_round('fail').returncode, 1)
        recovery = next((self.root/'state').glob('task-incident-*'))
        (self.repo/'source').write_text('second committed repair\n')
        self.git('commit', '-qam', 'second repair')
        self.verdict(verdict='CHANGED', blocker=None)
        return recovery, self.git('rev-parse', 'HEAD')

    def assert_second_repair_restored(self, check_rc='0', failure=''):
        old, head = self.second_repair()
        p = self.run_round(check_rc=check_rc, before=f'WRITER_RECOVERY={old}\n'+failure)
        self.assertEqual(p.returncode, 1, p.stdout+p.stderr)
        self.assertTrue((old/'resolution').is_file())
        selected = self.sh(self.helpers()+'\nwriter_verification_candidates\n')
        candidates = selected.stdout.strip().splitlines()
        self.assertEqual(len(candidates), 1, selected.stdout+selected.stderr)
        new = Path(candidates[0].split(' ', 1)[1])
        self.assertNotEqual(old, new)
        self.assertIn('head: '+head+'\n', (new/'incident').read_text())
        self.git('reset', '--hard', self.base)
        p = self.run_round(before=f'WRITER_RECOVERY={new}\nwriter_verification_restore\nexit $?\n')
        self.assertEqual(p.returncode, 2, p.stdout+p.stderr)
        self.assertEqual(self.git('rev-parse', 'HEAD'), head)
        self.assertNotEqual(head, self.head)

    def test_second_repair_author_failure_restores_new_head(self):
        self.assert_second_repair_restored(check_rc='1')

    def test_second_repair_collection_failure_restores_new_head(self):
        self.assert_second_repair_restored(failure='local_gate(){ echo unavailable > "$W/gate.log"; return 1; }\n')

    def test_second_repair_publication_failure_restores_new_head(self):
        self.assert_second_repair_restored(failure='git_push(){ return 1; }\n')

    def test_replacement_capture_failure_keeps_old_incident_active(self):
        old, head = self.second_repair()
        p = self.run_round(before=f'WRITER_RECOVERY={old}\nsync(){{ return 1; }}\n')
        self.assertEqual(p.returncode, 1, p.stdout+p.stderr)
        self.assertFalse((old/'resolution').exists())
        self.assertTrue((self.root/'state'/('ESCALATE-task-'+old.name)).is_file())
        self.assertNotIn('push\n', self.events())

    def test_terminal_failures_notify_supervisor_with_stable_attempt_key_and_reason(self):
        stages = {
            'checks-failed': ('1', ''),
            'head-moved': ('0', 'local_gate(){ git commit --allow-empty -qm moved; }\n'),
            'collection-failed': ('0', 'local_gate(){ echo unavailable > "$W/gate.log"; return 1; }\n'),
            'evidence-failed': ('0', 'local_gate(){ echo "### FAILED: test" > "$W/gate.log"; return 1; }; gate_failed(){ return 1; }\n'),
            'receipt-failed': ('0', 'record_gate_pass(){ return 1; }\n'),
            'publication-failed': ('0', 'git_push(){ return 1; }\n'),
        }
        for status, (check_rc, failure) in stages.items():
            with self.subTest(status=status):
                # Isolate each attempt while retaining the actual wake boundary.
                self.git('reset', '--hard', self.head)
                shutil.rmtree(self.root/'state/writer-verification', ignore_errors=True)
                for path in (self.root/'state').glob('task-incident-*'):
                    shutil.rmtree(path)
                for path in (self.root/'state').glob('ESCALATE-task-*'):
                    path.unlink()
                (self.root/'state/events').write_text('')
                p = self.run_round(check_rc=check_rc, before=failure)
                self.assertEqual(p.returncode, 1, p.stdout+p.stderr)
                wakes = [line for line in self.events().splitlines() if line.startswith('wake writer-verification-')]
                self.assertEqual(len(wakes), 1, self.events())
                self.assertIn('blocked ('+status+')', wakes[0])
                attempt = next((self.root/'state/writer-verification/7').glob('*.json'))
                self.assertIn('writer-verification-7-'+attempt.name, wakes[0])
                if status != 'head-moved':
                    recovery = next((self.root/'state').glob('task-incident-*'))
                    p = self.run_round(check_rc=check_rc, before=f'WRITER_RECOVERY={recovery}\n'+failure)
                    self.assertEqual(p.returncode, 1, p.stdout+p.stderr)
                    repeated = [line for line in self.events().splitlines() if line.startswith('wake writer-verification-')]
                    self.assertEqual(repeated, wakes*2) # same key/message: existing notifier deduplicates

    def test_selection_claims_typed_recovery_despite_its_old_escalated_label(self):
        self.run_round('fail')
        recovery = next((self.root/'state').glob('task-incident-*'))
        script = self.helpers()+r'''
ORDERED=""; DEDALL=""; BALOOT_HOST=khalidWorks
rb_waiting(){ return 1; }
claim_pr(){ echo "claimed $1"; }
gh(){ echo '["autopilot:needs-fix","autopilot:escalated"]'; }
'''
        script += section('# Recovery candidates still take the normal cross-host claim', '[ -n "$fixpr" ] && { echo $$')
        script += '\nprintf "selected=%s recovery=%s\\n" "$fixpr" "$WRITER_RECOVERY"\n'
        p = self.sh(script)
        self.assertEqual(p.returncode, 0, p.stdout+p.stderr)
        self.assertIn('claimed 7', p.stdout)
        self.assertIn('selected=7 recovery='+str(recovery), p.stdout)
        for filename in ('evidence-7.md','repair-notes-7.md'):
            (self.root/'state/ESCALATE-7').write_text(f'7 decision-needed {self.root}/state/{filename}\n')
            remote=script.replace('BALOOT_HOST=khalidWorks','BALOOT_HOST=sknana')
            remote='refresh_claim_state(){ :; };\n'+remote
            p=self.sh(remote)
            self.assertIn('selected=7 recovery='+str(recovery),p.stdout,p.stderr)
        script = script.replace('autopilot:escalated', 'autopilot:hold')
        p = self.sh(script)
        self.assertNotIn('claimed', p.stdout)

    def test_legacy_recovery_receipt_is_exact_and_unrelated_legacy_stays_closed(self):
        # Exact original verdict bytes are a one-time migration receipt.
        raw = ('{\n  "verdict": "NEEDS_SUPERVISOR",\n  "paths": [\n'
               '    "scripts/ci-parity-report-gates.lifecycle.test.mjs",\n'
               '    "scripts/ci-parity-report-gates.runner-support.mjs"\n  ],\n'
               '  "reason": "Committed the 30-second fixture readiness and teardown hang guards as 9dbc76e7. '
               'Focused lifecycle tests still failed in this sandbox because the lane-start marker was not produced within the hang guard; '
               'latest supervisor guidance requires outside-sandbox verification. '
               'The complete corrected PR body is in .autopilot/pr-body-update.md for the pilot. No push was performed."\n}\n')
        state = self.root/'state'
        recovery = state/'task-incident-slot6.rz41uq'
        (recovery/'logs').mkdir(parents=True)
        (recovery/'history.bundle').write_text('fixture; restoration independently verifies bundle')
        (recovery/'logs/round-verdict.json').write_text(raw)
        (recovery/'incident').write_text('reason: existing-pr-1726-NEEDS_SUPERVISOR\nhead: 9dbc76e796cdc47e2e6ea292a9e3207199386ee6\ncapture_rc: 0\n')
        marker = state/('ESCALATE-task-'+recovery.name)
        marker.write_text(f'TASK RECOVERY: existing-pr-1726-NEEDS_SUPERVISOR; recovery={recovery}; pr=1726\n')
        p = self.sh(self.helpers()+'\nwriter_verification_candidates\n')
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn('1726 '+str(recovery), p.stdout)
        (recovery/'logs/round-verdict.json').write_text(raw+' ')
        p = self.sh(self.helpers()+'\nwriter_verification_candidates\n')
        self.assertEqual(p.stdout, '')


    def test_real_gate_failure_producer_seals_retained_head(self):
        gate_source = (ROOT/'gate.sh').read_text()
        failure = re.search(r'^gate_failed\(\) \{.*?^\}', gate_source, re.M | re.S)[0]
        p = self.run_round('fail', before='gate_failures(){ cat "$1"; }\n'+failure)
        self.assertEqual(p.returncode, 1, p.stdout+p.stderr)
        recovery = next((self.root/'state').glob('task-incident-*'))
        receipt = json.loads((recovery/'verification-evidence.md.identity.json').read_text())
        self.assertEqual(receipt['head'], self.head)
        self.assertIn('not ok 1', (recovery/'verification-evidence.md').read_text())
        self.assertEqual((self.root/'state/fixcount-7').read_text(), '2\n')

    def test_migrated_legacy_gate_failure_is_recoverable_by_its_pilot_receipt(self):
        self.verdict(blocker=None) # Called only by the explicitly pinned legacy recovery.
        self.assertEqual(self.run_round('fail').returncode, 1)
        p = self.sh(self.helpers()+'\nwriter_verification_candidates\n')
        self.assertIn('7 '+str(self.root/'state/task-incident-'), p.stdout, p.stderr)

    def test_reverted_in_scope_commits_are_not_a_verification_handoff(self):
        (self.repo/'source').write_text('initial\n')
        self.git('commit', '-qam', 'revert writer repair')
        p = self.run_round()
        self.assertEqual(p.returncode, 1, p.stdout+p.stderr)
        self.assertNotIn('gate\n', self.events())


    def test_published_recovery_retries_handoff_against_original_custody_base(self):
        self.run_round('fail')
        recovery = next((self.root/'state').glob('task-incident-*'))
        (recovery/'verification-failed-head').unlink()
        shutil.rmtree(self.root/'state/writer-verification')
        self.git('update-ref', 'refs/remotes/origin/work', self.head)
        p = self.run_round(before=f'FIX_START_HEAD=$(git rev-parse origin/work)\nWRITER_RECOVERY={recovery}\nwriter_verification_restore\nexit $?\n')
        self.assertEqual(p.returncode, 2, p.stdout+p.stderr)
        self.assertTrue((recovery/'resolution').exists())

    def test_policy_escalation_blocks_automatic_incident_selection(self):
        self.run_round('fail')
        (self.root/'state/ESCALATE-7').write_text('7 nochange-owner stop\n')
        p = self.sh(self.helpers()+'\nwriter_verification_candidates\n')
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout, '')

    def test_failed_gate_next_writer_still_requires_owner_round_budget(self):
        self.run_round('fail')
        recovery = next((self.root/'state').glob('task-incident-*'))
        (self.root/'state/fix-round-limit').write_text('1\n')
        self.git('reset', '--hard', self.base)
        p = self.run_round(before=f'owner_grant(){{ return 1; }}\nWRITER_RECOVERY={recovery}\nwriter_verification_restore || exit 27\n')
        self.assertEqual(p.returncode, 27, p.stdout+p.stderr)
        self.assertFalse((recovery/'resolution').exists())


    def test_typed_failed_gate_custody_is_recoverable_on_either_host(self):
        self.run_round('fail')
        p = self.sh(self.helpers()+'\nBALOOT_HOST=sknana writer_verification_candidates\n')
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn('7 '+str(self.root/'state/task-incident-'), p.stdout)

    def test_identical_author_failure_survives_new_run_without_new_incident_or_charge(self):
        self.assertEqual(self.run_round(check_rc='1').returncode, 1)
        state = self.root/'state'
        recovery = next(state.glob('task-incident-*'))
        before = {p.name: p.read_bytes() for p in recovery.rglob('*') if p.is_file()}
        attempts = list((state/'writer-verification/7').glob('*.json'))
        self.assertEqual(len(attempts), 1)
        receipt = json.loads(attempts[0].read_text())
        self.assertEqual(receipt['status'], 'checks-failed')
        self.assertIn('writer-verification-checks.log', receipt['artifacts'])
        self.assertEqual(len(receipt['binding']['head']), 40)
        # A fresh process restores the actual retained bundle. The failed inputs
        # must not reach the checks, a model, publication or another incident.
        self.git('reset', '--hard', self.base)
        (state/'events').write_text('')
        p = self.run_round(before=f'WRITER_RECOVERY={recovery}\nwriter_verification_restore\nexit $?\n')
        self.assertEqual(p.returncode, 2, p.stdout+p.stderr)
        self.assertIn('identical verification attempt blocked', self.events())
        self.assertNotIn('writer-checks\n', self.events())
        self.assertNotIn('gate\n', self.events())
        self.assertNotIn('push\n', self.events())
        self.assertEqual(len(list(state.glob('task-incident-*'))), 1)
        self.assertEqual({p.name: p.read_bytes() for p in recovery.rglob('*') if p.is_file()}, before)
        self.assertEqual((state/'fixcount-7').read_text(), '2\n')
        self.assertEqual((state/'nochange-real-7').read_text(), '1\n')
        # A genuinely changed executable generation permits one new attempt.
        with (self.root/'tools/sup/author_selfcheck.py').open('a') as stream:
            stream.write('\n# reviewed generation change\n')
        p = self.run_round(before=f'WRITER_RECOVERY={recovery}\n')
        self.assertEqual(p.returncode, 0, p.stdout+p.stderr)
        self.assertIn('push\n', self.events())
        self.assertEqual(len(list((state/'writer-verification/7').glob('*.json'))), 2)

    def test_interrupted_attempt_blocks_reexecution_and_preserves_custody(self):
        # Emulate loss of the worker after its durable reservation and source
        # capture, before any terminal receipt. An interruption is not a PASS.
        p = self.run_round(before='local_gate(){ exit 91; }\n')
        self.assertEqual(p.returncode, 91, p.stdout+p.stderr)
        state = self.root/'state'
        recovery = next(state.glob('task-incident-*'))
        attempt = next((state/'writer-verification/7').glob('*.json'))
        self.assertEqual(json.loads(attempt.read_text())['status'], 'running')
        self.assertTrue((recovery/'history.bundle').is_file())
        (state/'events').write_text('')
        p = self.run_round(before=f'WRITER_RECOVERY={recovery}\n')
        self.assertEqual(p.returncode, 1, p.stdout+p.stderr)
        self.assertNotIn('gate\n', self.events())
        self.assertNotIn('push\n', self.events())
        self.assertEqual(len(list(state.glob('task-incident-*'))), 1)

    def test_typed_never_attempted_incident_is_selected_without_failed_gate_receipt(self):
        self.assertEqual(self.run_round(before='local_gate(){ exit 91; }\n').returncode, 91)
        recovery = next((self.root/'state').glob('task-incident-*'))
        self.assertFalse((recovery/'verification-failed-head').exists())
        p = self.sh(self.helpers()+'\nwriter_verification_candidates\n')
        self.assertIn('7 '+str(recovery), p.stdout, p.stderr)

    def test_transport_failure_retains_bundle_and_terminal_attempt_without_prepared(self):
        p = self.run_round(before='git_push(){ echo transport-refused; return 1; }\n')
        self.assertEqual(p.returncode, 1, p.stdout+p.stderr)
        state = self.root/'state'
        receipt = json.loads(next((state/'writer-verification/7').glob('*.json')).read_text())
        self.assertEqual(receipt['status'], 'publication-failed')
        recovery = next(state.glob('task-incident-*'))
        self.assertTrue((recovery/'history.bundle').is_file())
        self.assertTrue((state/('ESCALATE-task-'+recovery.name)).exists())
        self.assertNotIn('prepared\n', self.events())
        self.assertEqual((state/'fixcount-7').read_text(), '2\n')

    def test_real_restored_body_assembles_all_seven_frozen_entries_before_author_gate(self):
        import hashlib
        # Retain the seven/five shape demonstrated by the audit, using synthetic
        # APIs and real author discovery, Git history and restore/assembly code.
        frozen = ''.join(f'LIBRARY_ADMISSION: API {i} | Python@3 | pathlib | installed | source\n' for i in range(7))
        body = 'Repair narrative, checks and limitations remain verbatim.\n'+''.join(frozen.splitlines(True)[:5])
        for name in ('libadmit-frozen.md', 'libadmit-retrieved.md'):
            (self.root/'work'/name).write_text(frozen)
        (self.repo/'.autopilot/pr-body-update.md').write_text(body)
        capture = self.sh(self.helpers()+'\ntask_incident existing-pr-7-OUTSIDE_SANDBOX_VERIFICATION '+self.base+'\n')
        self.assertEqual(capture.returncode, 0, capture.stdout+capture.stderr)
        recovery = next((self.root/'state').glob('task-incident-*'))
        self.git('reset', '--hard', self.base)
        shutil.copy2(ROOT/'sup/author_selfcheck.py', self.root/'tools/sup/author_selfcheck.py')
        shutil.copytree(ROOT/'sup/repair_lifecycle', self.root/'tools/sup/repair_lifecycle', dirs_exist_ok=True)
        # The restored source has no package budget, so assembly must succeed
        # while the independent missing-budget rule still refuses publication.
        p = self.run_round(before=f'WRITER_RECOVERY={recovery}\nwriter_verification_restore\nexit $?\n')
        self.assertEqual(p.returncode, 2, p.stdout+p.stderr)
        self.assertEqual(self.git('rev-parse', 'HEAD'), self.head)
        assembled = (self.repo/'.autopilot/pr-body-update.md').read_text()
        self.assertTrue(assembled.startswith(body))
        self.assertIn(frozen, assembled)
        self.assertEqual((self.root/'work/libadmit-frozen.md').read_text(), frozen)
        self.assertNotIn('push\n', self.events())
        receipt = json.loads((self.root/'work/body-assembly.json').read_text())
        self.assertEqual(receipt['body_sha256'], hashlib.sha256(assembled.encode()).hexdigest())
        attempt = json.loads(next((self.root/'state/writer-verification/7').glob('*.json')).read_text())
        self.assertEqual(attempt['status'], 'checks-failed')
        log = (self.root/'work/writer-verification-checks.log').read_text()
        self.assertIn('no verify:*file-size* script found', log)
        self.assertNotIn('LIBRARY_ADMISSION missing or not repeated', log)


def load_tests(loader, tests, pattern):
    return unittest.TestSuite(WriterVerification(n) for n in WriterVerification.__dict__ if n.startswith('test_'))


if __name__ == '__main__':
    unittest.main()
