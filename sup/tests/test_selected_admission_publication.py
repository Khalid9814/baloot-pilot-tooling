"""Real publication guard ignores unrelated history but refuses selected tampering."""
import argparse
import json
import os
from pathlib import Path
import subprocess
from unittest.mock import Mock, patch
from types import SimpleNamespace
from contextlib import ExitStack
from sup.tests import test_plan_enforcement as fixtures


class SelectedPublication(fixtures.Base):
    def test_live_publication_guard_uses_selected_evidence_and_relevant_state(self):
        PN=fixtures.PN;base=fixtures.BASE
        plan=dict(slices=[fixtures.sl('S',1)])
        path=self.root/'plan.json';path.write_text(json.dumps(plan))
        selected=self.root/'agreements/S';selected.mkdir(parents=True)
        (selected/'agreement.md').write_text('exact selected agreement')
        unrelated=self.root/'agreements/.rounds/U/old';unrelated.mkdir(parents=True)
        for n in range(500):(unrelated/str(n)).write_bytes(b'retained history')
        args=argparse.Namespace(state=str(self.state),repo=str(self.root),plan=str(path),
            completions=str(self.root/'completions'),receipt=str(self.root/'receipt'),
            agreements=str(self.root/'agreements'),prs_json=None,merged_json=None,
            merged_since=None,plan_obj=plan)
        def process(argv,**kwargs):
            out=base+'\n' if 'rev-parse' in argv else base+' refs/heads/main\n' if 'ls-remote' in argv else ''
            return subprocess.CompletedProcess(argv,0,out,'')
        reads=[];read=Path.read_bytes
        def observed(p):reads.append(p);return read(p)
        with patch.object(PN,'TASKS',self.root),patch.object(PN,'gh',return_value='[]'), \
             patch.object(PN,'fetch_all_merged',return_value=[]),patch.object(PN.subprocess,'run',side_effect=process), \
             patch('packet_agreement.check',return_value={'verified':'fixture'}) as verify, \
             patch.object(Path,'read_bytes',observed):
            env=PN.real_env(args)
            self.assertEqual(env.agreement(plan['slices'][0],self.root/'packet.md',base),{'verified':'fixture'})
            verify.assert_called_once()
            env.agreement_context['S']=(plan['slices'][0],base);env.selected_slice='S'
            (unrelated/'new').write_text('independent producer progress')
            env.revalidate()
            with env.publication():pass
            self.assertFalse(any(p.is_relative_to(unrelated) for p in reads))
            (selected/'agreement.md').write_text('selected authority tampered')
            with self.assertRaisesRegex(PN.Fatal,'selected agreement changed'):
                with env.publication():pass


class StrictSelectedPublication(fixtures.Base):
    def strict_environment(self, backend):
        PN=fixtures.PN;base=fixtures.BASE
        row=fixtures.sl('S',1)
        from sup.tests import test_owner_ledger_chain as owner_fixture
        from plan_evidence import Provider
        seed=owner_fixture.OwnerChain();seed.setUp()
        plan=dict(slices=[row],execution_policy=dict(seed.plan['execution_policy'],completion_records=True,packet_agreement=True))
        ledger=self.root/'claude-ledger.md';ledger.write_text(seed.ledger)
        chain=self.root/'owner-answers.chain.tsv';chain.write_text(seed.text)
        checkpoint=self.root/'owner-answers.chain.tsv.checkpoint.json'
        owner_fixture.CHAIN.record_checkpoint(checkpoint,seed.rows[-1][3],'chat:strict-publication-fixture')
        path=self.root/'strict-plan.json';path.write_text(json.dumps(plan))
        selected=self.root/'agreements/S';selected.mkdir(parents=True)
        (selected/'agreement.md').write_text('selected verifier evidence')
        args=argparse.Namespace(state=str(self.state),repo=str(self.root),plan=str(path),
            completions=str(self.root/'completions'),receipt=str(self.root/'receipt'),
            agreements=str(self.root/'agreements'),prs_json=None,merged_json=None,
            merged_since=None,plan_obj=plan)
        provider=Provider(plan,self.state,self.root,merged=[],open_prs=[])
        provider.check_agreement=backend;provider.lock_decision=Mock()
        completion=SimpleNamespace(point_answer=Mock(),ready_for_owner=Mock(),freeze_exception=Mock(),
                                   deciding=Mock(return_value=None))
        def process(argv,**kwargs):
            out=base+'\n' if 'rev-parse' in argv else base+' refs/heads/main\n' if 'ls-remote' in argv else ''
            return subprocess.CompletedProcess(argv,0,out,'')
        stack=ExitStack();self.addCleanup(stack.close)
        stack.enter_context(patch.dict(os.environ,OWNER_CHAIN_CHECKPOINT=str(checkpoint)))
        for target,kwargs in (
            ('plan_evidence.Provider',dict(return_value=provider)),
            ('plan_completion.identity_ids',dict(return_value={'S'})),
            ('plan_completion.Completion',dict(return_value=completion)),
            ('plan_overlays.apply',dict(side_effect=lambda plan,*_:plan)),
            ('packet_agreement.check',dict(side_effect=AssertionError('strict mode must use Provider full verifier')))):
            stack.enter_context(patch(target,**kwargs))
        stack.enter_context(patch.object(PN,'TASKS',self.root))
        stack.enter_context(patch.object(PN,'gh',return_value='[]'))
        stack.enter_context(patch.object(PN,'fetch_all_merged',return_value=[]))
        stack.enter_context(patch.object(PN.subprocess,'run',side_effect=process))
        env=PN.real_env(args)
        self.assertIs(env.completion,completion)
        self.assertIs(provider.plan,plan)
        self.assertEqual(provider.owner.blocks(),[(r[1],json.loads(r[4])) for r in seed.rows])
        self.assertEqual(provider.inputs[str(ledger)],seed.ledger.encode())
        self.assertEqual(provider.inputs[str(chain)],seed.text.encode())
        from agreement_producer_parts.source_routes import KEY
        self.assertEqual(json.loads(provider.inputs[KEY])['plan'],str(path))
        return env,row,selected

    def test_strict_full_backend_is_pinned_and_publication_ignores_only_unrelated_history(self):
        backend=Mock(return_value=dict(verified='strict full backend'))
        env,row,selected=self.strict_environment(backend)
        packet=self.root/'packet.md'
        self.assertEqual(env.agreement(row,packet,fixtures.BASE),dict(verified='strict full backend'))
        backend.assert_called_once_with(row,packet,fixtures.BASE)
        self.assertIn('S',env.agreement_snapshots)
        self.assertIn('agreement.md',env.agreement_snapshots['S'])
        env.agreement_context['S']=(row,fixtures.BASE);env.selected_slice='S'
        unrelated=self.root/'agreements/.rounds/U/new';unrelated.mkdir(parents=True)
        for n in range(400):(unrelated/str(n)).write_bytes(b'independent producer progress')
        env.revalidate()
        with env.publication():pass
        (selected/'agreement.md').write_text('selected proof changed')
        with self.assertRaisesRegex(fixtures.PN.Fatal,'selected agreement changed'):
            with env.publication():pass
        backend.assert_called_once()  # freshness never replaces/relabels the verifier call

    def test_strict_wrapper_propagates_full_verifier_rejection(self):
        backend=Mock(side_effect=ValueError('strict full verifier rejects altered receipt'))
        env,row,selected=self.strict_environment(backend)
        with self.assertRaisesRegex(ValueError,'strict full verifier rejects'):
            env.agreement(row,self.root/'packet.md',fixtures.BASE)
        backend.assert_called_once_with(row,self.root/'packet.md',fixtures.BASE)

    def test_strict_wrapper_detects_change_during_full_verification(self):
        backend=Mock()
        env,row,selected=self.strict_environment(backend)
        def mutate(*args):
            (selected/'agreement.md').write_text('changed during full verifier')
            return dict(verified='must not escape publication guard')
        backend.side_effect=mutate
        with self.assertRaisesRegex(ValueError,'selected agreement changed'):
            env.agreement(row,self.root/'packet.md',fixtures.BASE)
        backend.assert_called_once()

    def test_missing_selected_directory_is_missing_and_does_not_call_backend(self):
        backend=Mock(side_effect=AssertionError('no evidence to verify'))
        env,row,selected=self.strict_environment(backend)
        (selected/'agreement.md').unlink();selected.rmdir()
        with self.assertRaises(FileNotFoundError):env.agreement(row,self.root/'packet.md',fixtures.BASE)
        backend.assert_not_called()
