"""Hosted integration: measurement -> input refresh -> producer/chooser replay.

Requires the separately reviewed A1-18 and measurement-source resolver changes.
Only model/Git transports are fakes; owner chain, overlays, input generator and
content-addressed source resolution use their real verification paths.
"""
import copy
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from sup.tests import test_issue02_effective_inputs as inputs_fixture
from sup.tests import scope_authority_fixture as canonical_fixture
from sup.tests.scope_transaction_fixture import FixtureEffects
import agreement_inputs as ai
import agreement_producer as producer
import agreement_sources as sources
from plan_evidence import Provider
from plan_scope import effective_expected_files
from scope_production import contract as c
from scope_production.producer import produce


class ScopeMeasurementInputs(unittest.TestCase):
    def setUp(self):
        self.authority=canonical_fixture.AuthorityFixture();self.authority.setUp();self.addCleanup(self.authority.doCleanups)
        self.e=self.authority.e;self.f=self.authority.f
        self.f.row.update(kind='PR',status='TODO',expected_files=['docs/original.md'],
            expected_files_open=['the implementation detector test'],packet_state='TO_WRITE',depends_on=[])
        self.f.save_plan();self.e.ledger([])
        (self.f.root/'plan-completions.tsv').unlink()
        self.f.files.update({'docs/original.md':'Existing scope proof.\n',
                             'docs/source.md':'Fixture workload cause requires an implementation detector test.\n'})
        self.plan=self.authority.plan();self.p=self.authority.provider(self.plan);self.calls=[]
        produce(self.plan,self.f.row,self.p,self.f.base,FixtureEffects(self.p,self.model))
        self.row=next(r for r in self.authority.plan()['slices'] if r['slice_id']=='S1')
        self.wrapper=json.loads((self.e.state/'plan-scopes/S1.json').read_bytes())
        self.ref=self.wrapper['proposal']
        self.artifact=self.e.state/'plan-scope-artifacts'/(self.ref['evidence_sha256']+'.json')
        self.primary=self.authority.primary(self.p,'S1')

    def model(self, agent, stage, request):
        self.calls.append(stage)
        if stage == 'discover': answer = dict(inspect=['docs/source.md'])
        elif stage == 'measure':
            answer = dict(expected_files=['apps/api/trace.spec.ts', 'docs/original.md'], new_paths=['apps/api/trace.spec.ts'],
                          coverage=[dict(index=0, entry=request['open_entries'][0], paths=['apps/api/trace.spec.ts'],
                              reason='Source-backed detector test for the unchanged workload objective',
                              citations=[dict(path='docs/source.md', sha256=c.sha(self.f.files['docs/source.md'].encode()),
                                              quote='implementation detector test')])])
        else: answer = dict(outcome='PASS', findings=[], reason='Compared exact source objective and all open entries to detector scope')
        return dict(identity=dict(agent=agent, model='fixture-'+agent, instance=stage), answer=answer)

    def test_generate_refresh_and_build_inputs_preserve_hash_bound_measurement(self):
        self.e.generate(sid='S1')
        path = self.f.root/'agreement-inputs/S1.json'
        manifest = json.loads(path.read_bytes())
        refs = {r['source'] for r in manifest['primary_evidence'] if r['source'].startswith('scope-artifact:')}
        self.assertEqual(refs, {r['evidence_url'] for r in [self.ref, *self.wrapper['reviews']]})
        built = producer.build_inputs(self.row, manifest, self.f.base, self.e.owner.block, self.primary)
        self.assertEqual(built['objective_intent'], self.f.row['objective'])
        self.assertEqual(self.p.inputs[str(self.artifact)], self.artifact.read_bytes())
        self.e.generate(sid='S1', refresh=True)
        refreshed = json.loads(path.read_bytes())
        producer.build_inputs(self.row, refreshed, self.f.base, self.e.owner.block, self.primary)
        self.assertEqual(refs, {r['source'] for r in refreshed['primary_evidence'] if r['source'].startswith('scope-artifact:')})
        self.assertEqual((self.f.root/sources.V53_FILE).read_bytes(), self.f.raw)
        self.assertEqual(self.calls, ['discover', 'measure', 'review-codex', 'review-claude'])

    def test_input_generation_refuses_base_drift_and_changed_artifact_bytes(self):
        def changed_base(repo, *args):
            if args == ('rev-parse', 'c'*40+'^{commit}'): return ('c'*40+'\n').encode()
            return self.f.git(repo, *args)
        self.assertEqual(self.row['scope_measurement']['base'], self.f.base)
        with patch.object(ai, 'git', side_effect=changed_base), self.assertRaisesRegex(ValueError, 'measured base differs'):
            ai.generate('S1', tasks=self.f.root, repo=self.f.root, base='c'*40, state=self.e.state)
        self.e.generate(sid='S1')
        path = self.f.root/'agreement-inputs/S1.json'; original = path.read_bytes()
        self.artifact.write_bytes(self.artifact.read_bytes()+b' ')
        with self.assertRaises(ValueError): self.e.generate(sid='S1', refresh=True)
        self.assertEqual(path.read_bytes(), original)
        with self.assertRaisesRegex(ValueError, 'hash differ'): self.primary(self.ref['evidence_url'])

    def test_chooser_scope_primary_source_reads_captured_bytes_without_live_artifact(self):
        import plan_agreement
        from plan_audit import Replay
        root = self.e.state/'agreements'; directory = root/'S1'; directory.mkdir(parents=True)
        producer.write_doc(directory/'agreement.md', dict(plan_scope=effective_expected_files(self.row, self.e.owner, base=self.f.base)))
        packet = self.e.state/'packet.md'; packet.write_text('Fixture sealed packet bytes\n')
        self.p.agreement_directory = lambda: root
        expected = self.artifact.read_bytes()
        def verify(*args, **kwargs):
            self.assertEqual(kwargs['primary_source'](self.ref['evidence_url']), expected.decode())
            return dict(scope_source='verified')
        with patch('packet_agreement.check', side_effect=verify):
            result = plan_agreement.check(self.p, self.row, packet, self.f.base)
        self.assertEqual(result, dict(scope_source='verified'))
        captured = copy.deepcopy(self.p.inputs)
        self.assertEqual(captured[str(self.artifact)], expected)
        # Actual replay file() reads sealed snapshots; no live artifact path can
        # satisfy this second check after the source has been removed.
        self.artifact.unlink()
        captured.update(plan=self.f.raw,merged=b'[]',open=b'[]')
        snapshots=SimpleNamespace(items=captured,read=lambda key:captured[key])
        replay=Replay(snapshots,dict(state=str(self.e.state),repo=str(self.f.root)))
        from plan_evidence_parts.sources import SourcesMethods
        import plan_evidence
        replay.read=lambda url:SourcesMethods.read(replay,url,_module_context=vars(plan_evidence))
        replay.agreement_directory = lambda: root
        with patch('packet_agreement.check', side_effect=verify), \
                patch.object(sources,'read_regular',side_effect=AssertionError('Replay must not read live task sources')):
            self.assertEqual(plan_agreement.check(replay, self.row, packet, self.f.base), result)
        self.assertEqual(replay.inputs[str(self.artifact)], expected)


if __name__ == '__main__': unittest.main()
