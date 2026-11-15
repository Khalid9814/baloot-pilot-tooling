"""Hosted real parent parser/scheduler/Scope CLI and exact full-proof catalogs."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from sup.tests.scope_journey_fixture import JourneyFixture, SUP
from sup.tests.scope_transaction_fixture import FixtureEffects
import plan_remedy as R


def entry():
    spec=importlib.util.spec_from_file_location('scope_parent_model_cli',SUP/'agreement-producer.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module


class ParentModelFixture(JourneyFixture):
    seed_models=dict(Codex='fake-Codex',Claude='fake-Claude')

    def setUp(self):
        original=FixtureEffects.__init__;models=dict(self.seed_models)
        def initialize(effect,*args,**kwargs):
            original(effect,*args,**kwargs);effect.models=models
        # Seed real full proofs with the exact requested model identities;
        # actual production Models and catalog matching remain unpatched.
        with patch.object(FixtureEffects,'__init__',initialize):super().setUp()

    def run_parent(self,*,scope=None,parent=None,flags=()):
        report=self.choose();module=entry();config=self.state/'parent-config.json'
        if parent is not None:config.write_text(json.dumps(parent))
        argv=[str(SUP/'agreement-producer.py'),'--next','1','--config',str(config),
              '--plan',str(self.a.plan),'--state',str(self.state),'--repo',str(self.f.root),
              '--completions',str(self.a.completions),'--ledger',str(self.a.ledger),'--chain',str(self.a.chain),
              '--agreements',str(self.f.root/'packet-agreements'),'--evidence-dir',str(self.f.root/'agreement-inputs'),
              '--base',self.f.base,'--plan-next-command-json','["fixture-chooser"]',
              '--scope-proof-catalog',str(self.a.scope_proof_catalog),*flags]
        if scope is not None:
            path=self.state/'scope-config.json';path.write_text(json.dumps(scope))
            argv+=['--scope-config',str(path)]
        def chooser(command,**kwargs):
            self.assertEqual(command,['fixture-chooser'])
            return SimpleNamespace(returncode=0,stdout=json.dumps(report),stderr='')
        now=int(time.time())
        (self.state/'load-level').write_text(f'LEVEL=green\nSLOTS=5\nVITEST_WORKERS=4\nUPDATED={now}\nSINCE=1\nGENERATION='+('a'*32)+'\nREASON=fixture\n')
        with patch.object(sys,'argv',argv),patch('subprocess.run',side_effect=chooser),\
                patch.object(R.subprocess,'check_output',return_value=self.f.base+'\n'),\
                patch.object(R,'run_child',side_effect=self.cli_transport),\
                patch('isolate_parts.scope_runner.invoke',side_effect=AssertionError('no live model fallback')) as invoke,\
                contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()):
            result=module.main()
        self.assertEqual(result,0);self.assertEqual(len(self.child_calls),1);self.assertEqual(self.cli_errors,[])
        invoke.assert_not_called()
        child=self.child_calls[0]
        for name,agent in (('--codex-model','Codex'),('--claude-model','Claude')):
            self.assertEqual(child[child.index(name)+1],self.seed_models[agent])
        action=json.loads((self.state/'plan-scope-actions/CHILD.json').read_bytes())
        self.assertEqual(action['status'],'installed');self.assertEqual(action['base'],self.f.base)
        self.assertEqual(self.packet.read_bytes(),self.original)
        self.assertEqual(self.calls,['discover','measure','review-codex','review-claude'])


class ScopeParentModelCli(ParentModelFixture):
    def test_scope_config_models_survive_omitted_actual_parent_flags(self):
        self.run_parent(scope=dict(codex_model='fake-Codex',claude_model='fake-Claude'))

    def test_partial_codex_flag_overrides_only_its_scope_setting(self):
        self.run_parent(scope=dict(codex_model='wrong',claude_model='fake-Claude'),flags=['--codex-model','fake-Codex'])

    def test_partial_equals_claude_flag_overrides_only_its_scope_setting(self):
        self.run_parent(scope=dict(codex_model='fake-Codex',claude_model='wrong'),flags=['--claude-model=fake-Claude'])

    def test_explicit_generic_parent_models_override_scope_configuration(self):
        self.run_parent(scope=dict(codex_model='wrong',claude_model='wrong'),
                        parent=dict(codex_model='fake-Codex',claude_model='fake-Claude'))

    def test_cli_model_overrides_parent_config_and_preserves_other_parent_model(self):
        self.run_parent(scope=dict(codex_model='wrong-scope',claude_model='wrong-scope'),
                        parent=dict(codex_model='wrong-parent',claude_model='fake-Claude'),
                        flags=['--codex-model=fake-Codex'])


class ScopeParentDefaultModels(ParentModelFixture):
    seed_models=dict(Codex='gpt-6-luna',Claude='sonnet')

    def test_explicit_defaults_are_real_overrides_even_when_equal_to_historical_defaults(self):
        self.run_parent(scope=dict(codex_model='configured-other',claude_model='configured-other'),
                        parent=dict(codex_model='parent-other',claude_model='parent-other'),
                        flags=['--codex-model=gpt-6-luna','--claude-model','sonnet'])

    def test_no_scope_or_parent_config_uses_historical_default_models(self):
        self.run_parent()

    def test_partial_scope_config_keeps_unspecified_historical_default(self):
        self.run_parent(scope=dict(codex_model='gpt-6-luna'))


class NormalProducerModelDefaults(unittest.TestCase):
    def test_actual_single_slice_parser_retains_defaults_and_explicit_parent_precedence(self):
        class StopAtConsumer(RuntimeError):pass
        cases=[({},[],('gpt-6-luna','sonnet')),
               ({'codex_model':'parent-C','claude_model':'parent-A'},[],('parent-C','parent-A')),
               ({'codex_model':'parent-C','claude_model':'parent-A'},
                ['--codex-model=gpt-6-luna'],('gpt-6-luna','parent-A'))]
        for parent,flags,expected in cases:
            with self.subTest(parent=parent,flags=flags),tempfile.TemporaryDirectory() as directory:
                root=Path(directory);config=root/'producer.json'
                if parent:config.write_text(json.dumps(parent))
                module=entry();observed=[]
                def consumer_options(args):
                    observed.append((args.codex_model,args.claude_model));raise StopAtConsumer()
                # Execute the actual parser/config/default branch and stop at
                # its first consumer; no agreement result or verifier is faked.
                with patch.object(sys,'argv',[str(SUP/'agreement-producer.py'),'--slice-id','S1',
                        '--state',str(root/'state'),'--config',str(config),*flags]),\
                        patch('agreement_producer_parts.input_context.options',side_effect=consumer_options),\
                        self.assertRaises(StopAtConsumer):module.main()
                self.assertEqual(observed,[expected])
