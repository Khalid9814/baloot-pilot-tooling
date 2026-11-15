"""A1-18 regressions: explicit sources, first refresh and ancestor authority."""
import copy
import importlib.util
import json
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from sup.tests import test_issue02_effective_inputs as effective_fixture
import agreement_inputs as ai
import agreement_producer as producer
import agreement_sources as sources
from agreement_producer_parts import input_context
from plan_evidence import Provider
from plan_owner import CHAIN
from plan_records import sha


class CurrentInputContext(unittest.TestCase):
    def setUp(self):
        self.e = effective_fixture.EffectiveInputs(); self.e.setUp(); self.addCleanup(self.e.doCleanups)
        self.f = self.e.f

    def test_later_root_adoption_revocation_cannot_authorize_effective_child_inputs(self):
        revoked='- 2026-11-12T00:00:05Z OWNER chat PLAN-APPROVAL v53 Question: «Retire PLAN-APPROVAL v53?» Answer verbatim: «no»'
        self.e.ledger(self.e.extra+[revoked])
        with self.assertRaisesRegex(ValueError,'superseded'):
            self.e.generate()
        self.assertFalse((self.f.root/'agreement-inputs/CHILD.json').exists())

    def explicit(self):
        e, f = self.e, self.f; directory = f.root/'explicit'; directory.mkdir()
        paths = dict(plan=f.root/sources.V53_FILE, completions=directory/'records.tsv',
                     ledger=directory/'owner.md', chain=directory/'answers.tsv')
        for key, original in (('completions', 'plan-completions.tsv'), ('ledger', 'claude-ledger.md'), ('chain', 'owner-answers.chain.tsv')):
            paths[key].write_bytes((f.root/original).read_bytes())
            (f.root/original).write_text('unapproved default source\n')
        checkpoint = directory/'answers.checkpoint.json'
        checkpoint.write_bytes((f.root/'owner-answers.chain.tsv.checkpoint.json').read_bytes())
        env = patch.dict(os.environ, {'OWNER_CHAIN_CHECKPOINT': str(checkpoint)})
        env.start(); self.addCleanup(env.stop)
        return paths, checkpoint

    def comment_adapter(self, argv, **kwargs):
        self.assertEqual(argv, ['fixture-comment'])
        number = json.loads(kwargs['input'])['comment_id']
        url = 'https://github.com/Khalid9814/baloot-platform/issues/1527#issuecomment-'+str(number)
        record = dict(issue_url='https://api.github.com/repos/Khalid9814/baloot-platform/issues/1527',
                      id=number,html_url=url,updated_at='2026-11-12T00:00:00Z',user=dict(login='fixture'),
                      body=self.e.artifacts[url].decode())
        return SimpleNamespace(returncode=0, stdout=json.dumps(record), stderr='')

    def test_explicit_sources_and_comment_adapter_are_used_and_recorded(self):
        paths, checkpoint = self.explicit()
        context = dict(paths, comment_command_json='["fixture-comment"]')
        with patch.object(input_context.subprocess, 'run', side_effect=self.comment_adapter) as command:
            self.assertEqual(self.e.generate(context=context)['status'], 'created')
            self.assertGreater(command.call_count, 0)
            plan = dict(self.f.plan, _source_sha256=self.f.digest)
            p = input_context.bind(Provider(plan, self.e.state, self.f.root, merged=[], open_prs=[]),
                                   self.f.root, context=context)
            p.owner.block(ai.APPROVAL); p.read(next(iter(self.e.artifacts)))
        for path in (paths['ledger'], paths['chain'], checkpoint):
            self.assertEqual(p.inputs[str(path)], path.read_bytes())
        self.assertIn('github:issues/comments/1', p.inputs)
        self.assertNotIn('unapproved default source', json.dumps(self.e.saved()))

    def test_supplied_owner_cannot_be_replaced_by_different_explicit_owner_bytes(self):
        current = self.e.owner
        paths, _ = self.explicit()
        with self.assertRaisesRegex(ValueError, 'current owner source differs'):
            self.e.generate(context=paths, owner=current)
        self.assertFalse((self.f.root/'agreement-inputs/CHILD.json').exists())

    def test_supplied_owner_checkpoint_cannot_be_silently_replaced(self):
        self.e.owner.expected_head = lambda: '0'*64
        with self.assertRaisesRegex(ValueError, 'current owner checkpoint differs'):
            self.e.generate(owner=self.e.owner)
        self.assertFalse((self.f.root/'agreement-inputs/CHILD.json').exists())

    def test_direct_cli_bootstraps_absent_child_inputs_with_explicit_adapters(self):
        self.e.child.update(status='TODO'); self.e.seal()
        paths, _ = self.explicit(); captured = []
        spec = importlib.util.spec_from_file_location('effective_input_cli', Path(ai.__file__).with_name('agreement-producer.py'))
        cli = importlib.util.module_from_spec(spec); spec.loader.exec_module(cli)
        report = dict(result='AGREEMENT_REPORT', packet_requests=[dict(slice_id='CHILD', request='AGREEMENT')])
        def run(argv, **kwargs):
            if argv == ['fixture-choose']:
                return SimpleNamespace(returncode=0, stdout=json.dumps(report), stderr='')
            return self.comment_adapter(argv, **kwargs)
        def git_output(argv, **kwargs):
            self.assertIn('show', argv)
            raw = self.f.git(self.f.root, *argv[argv.index('show'):])
            return raw.decode() if kwargs.get('text') else raw
        def make_producer(state, agreements, base, owner_source, primary_source, *args, **kwargs):
            def produce(slice_, evidence, **unused):
                captured.append(producer.build_inputs(slice_, evidence, base, owner_source, primary_source))
                return dict(status='agreed')
            return SimpleNamespace(produce=produce)
        argv = ['agreement-producer.py', '--slice-id', 'CHILD', '--plan', str(paths['plan']),
                '--ledger', str(paths['ledger']), '--chain', str(paths['chain']), '--completions', str(paths['completions']),
                '--repo', str(self.f.root), '--state', str(self.e.state), '--base', self.f.base,
                '--evidence-dir', str(self.f.root/'agreement-inputs'), '--agreements', str(self.f.root/'agreements'),
                '--config', str(self.f.root/'no-config'), '--comment-command-json', '["fixture-comment"]',
                '--plan-next-command-json', '["fixture-choose"]']
        with patch.object(cli.sys, 'argv', argv), patch.object(cli.subprocess, 'run', side_effect=run), \
                patch.object(cli.subprocess, 'check_output', side_effect=git_output), \
                patch.object(cli, 'git_command', side_effect=lambda args: ['git', *args]) as git_boundary, \
                patch.object(cli, 'Producer', side_effect=make_producer), patch.object(Provider, 'queue_tasks', return_value={}):
            self.assertEqual(cli.main(), 0)
        git_boundary.assert_any_call(['-C', str(self.f.root), 'show', self.f.base+':AGENTS.md'])
        self.assertEqual(len(captured), 1)
        self.assertEqual(captured[0]['objective_intent'], self.e.child['objective'])
        self.assertTrue((self.f.root/'agreement-inputs/CHILD.json').is_file())

    def amendment(self):
        f, e = self.f, self.e
        f.row['kind'] = 'PR'
        f.plan['slices'] += [dict(slice_id='PRE', order=2, kind='CHECK', objective='Prerequisite'),
                             dict(slice_id='OWN', order=3, kind='OWNER', objective='Owner deferral')]
        f.plan['deferral_sets'] = {'OWN': dict(deferred=['PRE'], edges_cut_by_owner_mini_replan=[['S1', 'PRE']])}
        f.save_plan(); e.seal()
        payload = dict(kind='DEFERRAL_AMENDMENT', source_sha256=f.digest, owner='OWN', edges=[['S1', 'PRE']],
                       acceptance={'S1': dict(before=f.row['acceptance'], after='Reviewed replacement acceptance')},
                       author=dict(agent='supervisor', instance='amendment author'))
        ref = e.reviewed(payload, 'plan-amendments', 'OWN')
        question = 'Approve deferral amendment OWN sha256='+ref['evidence_sha256']+'?'
        block = '- 2026-11-12T00:00:03Z OWNER chat OWN Question: «'+question+'» Answer verbatim: «yes»'
        e.ledger(e.extra+[block])
        e.wrapper['owner'] = dict(evidence_url='ledger:2026-11-12T00:00:03Z', evidence_sha256=sha(block.encode()))
        e.wrapper_path.write_text(json.dumps(e.wrapper))
        (f.root/'plan-completions.tsv').write_text('')
        return ref, question

    def first_refresh(self, revoked):
        ref, question = self.amendment()
        self.e.generate(sid='S1')  # absent-only publication, not refresh=True
        path = self.f.root/'agreement-inputs/S1.json'
        value = json.loads(path.read_text()); value['open_questions'].append('Human addition remains')
        path.write_text(json.dumps(value)); previous = path.read_bytes()
        if revoked:
            self.e.ledger(self.e.extra+['- 2026-11-12T00:00:04Z OWNER chat OWN Question: «'+question+'» Answer verbatim: «no»'])
        else: self.e.wrapper_path.unlink()
        result = self.e.generate(sid='S1', refresh=True)
        self.assertEqual(Path(result['archive']).read_bytes(), previous)
        value = json.loads(path.read_text())
        self.assertIn('Human addition remains', value['open_questions'])
        self.assertNotIn('Reviewed replacement acceptance', path.read_text())
        self.assertFalse(any(row['source'] == ref['evidence_url'] for row in value['primary_evidence']))
        self.assertFalse(any(question in row.get('verbatim', '') for row in value['owner_instructions']))

    def test_first_human_addition_does_not_revive_removed_projection(self): self.first_refresh(False)

    def test_first_human_addition_does_not_revive_revoked_projection(self): self.first_refresh(True)

    def test_pure_split_carries_ancestor_amendment_and_plan_scope_authority(self):
        ref, question = self.amendment(); e, f = self.e, self.f
        scope_question = 'Approve plan scope for S1 EXPECTED_FILES: ["docs/approved.md"]?'
        scope_block = '- 2026-11-12T00:00:04Z OWNER chat PLAN-SCOPE S1 Question: «'+scope_question+'» Answer verbatim: «yes»'
        e.ledger(e.extra+[scope_block])
        parent = e.chosen('S1')
        child = dict(copy.deepcopy(parent), slice_id='SPLIT', order=1.001, expected_files=['docs/approved.md'])
        receipt = dict(kind='PURE_SPLIT', author={'role':'supervisor'}, parent='S1', objective=parent['objective'],
                       children=[child], assents=[dict(agent=x, assent='AGREE') for x in ('Claude', 'Codex')])
        source = e.save(9, receipt)
        proposal = dict(parent='S1', objective=parent['objective'], children=[child],
                        supervisor_receipt=dict(url=source['evidence_url'], sha256=source['evidence_sha256']))
        directory = e.state/'plan-splits'; directory.mkdir()
        (directory/'SPLIT.json').write_text(json.dumps(proposal))
        e.generate(sid='SPLIT')
        path = f.root/'agreement-inputs/SPLIT.json'; manifest = json.loads(path.read_text())
        self.assertIn(ref['evidence_url'], {r['source'] for r in manifest['primary_evidence']})
        self.assertTrue(any(question in r.get('verbatim', '') for r in manifest['owner_instructions']))
        self.assertTrue(any(scope_question in r.get('verbatim', '') for r in manifest['owner_instructions']))
        previous = path.read_bytes()
        e.ledger(e.extra+['- 2026-11-12T00:00:05Z OWNER chat PLAN-SCOPE S1 Question: «'+scope_question+'» Answer verbatim: «no»'])
        with self.assertRaises(ValueError): e.generate(sid='SPLIT', refresh=True)
        self.assertEqual(path.read_bytes(), previous)


if __name__ == '__main__': unittest.main()
