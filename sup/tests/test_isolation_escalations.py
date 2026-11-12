"""Isolation closure needs real sealed proof; no model, network or live writes."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
import health_invariants as health
import isolation_escalations as escalation
from isolation_audit import access_events, seal, sha, verify
from isolation_policy import digest

OLD = '20261112T195401Z-0397d7a04b14'
NEW = '20261112T203857Z-6e95601f35e5'
REASON = 'actual access escaped the declared sandbox surface'


class IsolationEscalations(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.state = self.root/'state'
        (self.state/'isolation').mkdir(parents=True)
        self.path = self.state/('ESCALATE-isolation-'+OLD)
        self.path.write_text('Isolation failed closed; no unsandboxed retry.\n'+REASON+'\n')
        self.config = dict(profile='position', position_agent='Codex', cwd='/fixture',
            run_id=OLD, position=dict(base='a'*40, inputs_sha256='b'*64),
            sources={'isolation_audit.py': '0'*64}, skeleton_dirs=[], login=[],
            mounts=[dict(kind='ro-bind', source='/marker', target='/run/iso-agent-start')])
        self.evidence(OLD, self.config, failed=True)

    def evidence(self, run, config, failed=False, mode='prove'):
        directory = self.state/'isolation'/run
        directory.mkdir(exist_ok=True)
        config = dict(config, run_id=run)
        (directory/'config.json').write_text(json.dumps(config))
        (directory/'trace.123').write_text(
            '1.000 openat(AT_FDCWD, "/run/iso-agent-start", O_RDONLY) = 3</run/iso-agent-start>\n'
            '2.000 +++ exited with 0 +++\n')
        events, complete = access_events(directory, config, mode)
        (directory/'access.json').write_text(json.dumps(events))
        (directory/'commands.json').write_text(json.dumps(dict(version=1, agent_failed=False,
            commands=[dict(exit_code=0, status='completed')])))
        rows = [dict(seq=1, event='start'), dict(seq=2, event='complete', ok=True)]
        (directory/'proxy.jsonl').write_text(''.join(json.dumps(dict(row, run_id=run,
            config_hash=digest(config)))+'\n' for row in rows))
        seal(directory, config, run, mode, 125 if failed else 0,
             False if failed else complete, REASON if failed else None)
        return directory

    def later(self, **changes):
        config = dict(self.config, sources={'isolation_audit.py': sha(SUP/'isolation_audit.py')})
        config.update(changes)
        return self.evidence(NEW, config)

    def test_health_tick_closes_superseded_with_verified_evidence_and_logs_it_once(self):
        later = self.later()
        verify(later)  # the fixture goes through the production verifier
        health.plan_alerts(self.state, self.root/'missing-plan')
        self.assertFalse(self.path.exists())
        handled = list(self.state.glob(self.path.name+'.handled-superseded-*'))
        self.assertEqual(len(handled), 1)
        self.assertIn(REASON, handled[0].read_text())
        log = (self.root/'baloot-log.txt').read_text()
        self.assertIn('evidence='+str(later), log)
        self.assertEqual(escalation.reconcile(self.state, 1794528000), {})
        self.assertEqual((self.root/'baloot-log.txt').read_text(), log)

    def test_unproven_refusal_kept(self):
        self.assertEqual(escalation.reconcile(self.state, 1794528000), {})
        self.assertTrue(self.path.is_file())
        self.assertFalse((self.root/'baloot-log.txt').exists())

    def test_non_isolation_escalations_untouched(self):
        self.later()
        paths = [self.state/'ESCALATE-agreement-OWNER-INDEX-DOC', self.state/'ESCALATE-123',
                 self.state/'ESCALATE', self.state/'ESCALATE-isolation-unknown']
        for path in paths:
            path.write_text('unrelated cause\n')
        escalation.reconcile(self.state, 1794528000)
        for path in paths:
            self.assertEqual(path.read_text(), 'unrelated cause\n')

    def test_different_inputs_profile_agent_revision_or_code_cannot_supersede(self):
        for change in [dict(profile='task'), dict(position_agent='Claude'),
                       dict(position=dict(base='c'*40, inputs_sha256='b'*64)),
                       dict(position=dict(base='a'*40, inputs_sha256='c'*64)),
                       dict(position=dict(self.config['position'], round=2, revision_sha256='d'*64)),
                       dict(sources=self.config['sources'])]:
            with self.subTest(change=change):
                self.later(**change)
                self.assertIsNone(escalation.resolution(self.state, self.path))
                self.assertTrue(self.path.exists())

    def test_older_run_cannot_supersede(self):
        later = self.later()
        config = json.loads((later/'config.json').read_text())
        self.evidence('20261112T180000Z-0123456789ab', config)
        # Remove the genuine later proof, leaving only a newer-code earlier run.
        (later/'receipt.json').unlink()
        self.assertIsNone(escalation.resolution(self.state, self.path))

    def test_tampered_incomplete_shadow_and_failed_proofs_cannot_close(self):
        for kind in ('tampered', 'incomplete', 'shadow', 'failed'):
            with self.subTest(kind=kind):
                later = self.later()
                config = json.loads((later/'config.json').read_text())
                if kind == 'tampered':
                    (later/'trace.123').write_text('altered trace\n')
                elif kind == 'incomplete':
                    seal(later, config, NEW, 'prove', 0, False)
                elif kind == 'shadow':
                    seal(later, config, NEW, 'shadow', 0, True)
                else:
                    seal(later, config, NEW, 'prove', 125, True)
                escalation.reconcile(self.state, 1794528000)
                self.assertTrue(self.path.exists())

    def test_tampered_original_or_unrelated_cause_stays_open(self):
        self.later()
        self.path.write_text('different failure\n')
        self.assertIsNone(escalation.resolution(self.state, self.path))
        self.path.write_text('Isolation failed closed; no unsandboxed retry.\n'+REASON+'\n')
        (self.state/'isolation'/OLD/'config.json').write_text('{}')
        alerts = escalation.reconcile(self.state, 1794528000)
        self.assertIn('isolation-escalation-proof', alerts)
        self.assertTrue(self.path.exists())

    def test_exact_run_currently_verifies_can_close_without_new_run(self):
        self.evidence(OLD, self.config)
        escalation.reconcile(self.state, 1794528000)
        self.assertFalse(self.path.exists())
        self.assertTrue((self.state/(self.path.name+'.handled-reverified-20261113T000000Z')).exists())

    def test_log_failure_preserves_escalation(self):
        self.later()
        (self.root/'baloot-log.txt').mkdir()
        alerts = escalation.reconcile(self.state, 1794528000)
        self.assertIn('isolation-escalation-proof', alerts)
        self.assertTrue(self.path.exists())


if __name__ == '__main__':
    unittest.main()
