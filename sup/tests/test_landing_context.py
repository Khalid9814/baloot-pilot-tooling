"""Supervisor qualification anchors must replace inherited candidate context."""
import json
import os
import subprocess
import unittest
from unittest.mock import patch
from sup.tests import test_landing as fixture

land=fixture.land


class QualificationContext(unittest.TestCase):
    setUp=fixture.Landing.setUp
    cleanup=fixture.Landing.cleanup
    git=fixture.Landing.git
    commit=fixture.Landing.commit

    def test_explicit_context_reaches_both_gates_and_retained_evidence(self):
        evidence=self.root/'evidence'
        path=evidence/'private/e2e-report.json'
        observed=[]
        def execute(command,**kwargs):
            observed.append(kwargs['env'])
            if 'e2e/run.sh' in str(command):
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_text(json.dumps(fixture.report(self.stage)))
            return subprocess.CompletedProcess(command,0)
        with patch.dict(os.environ,{'TRUSTED_PR_BASE':'candidate-selected',
                                   'PILOT_SIZE_GIT_ROOT':str(self.stage)}), \
             patch.object(land,'check_companions'), \
             patch.object(land.subprocess,'run',side_effect=execute):
            land.qualify(self.stage,evidence,{},source_root=self.tree,trusted_base=self.base)
        self.assertEqual(len(observed),2)
        for env in observed:
            self.assertEqual(env['TRUSTED_PR_BASE'],self.base)
            self.assertEqual(env['PILOT_SIZE_GIT_ROOT'],str(self.tree.resolve()))
        self.assertEqual(json.loads((evidence/'qualification-context.json').read_text()),
                         dict(TRUSTED_PR_BASE=self.base,PILOT_SIZE_GIT_ROOT=str(self.tree.resolve())))

    def test_missing_or_symbolic_anchor_fails_before_candidate_execution(self):
        with patch.object(land,'check_companions') as smoke:
            with self.assertRaises(TypeError):land.qualify(self.stage,self.root/'logs',{})
            for base in ('','HEAD','main','f'*39,None):
                with self.subTest(base=base),self.assertRaisesRegex(ValueError,'trusted base'):
                    land.qualify(self.stage,self.root/'logs',{},source_root=self.tree,trusted_base=base)
            smoke.assert_not_called()

    def test_frozen_candidate_cannot_supply_source_git(self):
        (self.stage/'.git').mkdir()
        with patch.object(land,'check_companions') as smoke:
            with self.assertRaisesRegex(ValueError,'supervisor source'):
                land.qualify(self.stage,self.root/'logs',{},source_root=self.stage,trusted_base=self.base)
            smoke.assert_not_called()
