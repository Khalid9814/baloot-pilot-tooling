"""Exercise generated owner questions through the actual chained parser offline."""
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
SUP=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SUP))
from sup.tests import test_owner_ledger_chain as chain_fixture
from sup.tests import test_github_ask as github_fixture


class Questions(unittest.TestCase):
    def verify(self,kind,head,question,answer='yes',diff='0'*64):
        fixture=chain_fixture.OwnerChain();fixture.setUp()
        stamp='2026-11-12T01:00:00Z'
        header=f'- {stamp} OWNER chat {kind} pr=#7 head={head}'
        if kind=='GITHUB-APPROVAL': header+=f' diff={diff}'
        ledger=fixture.ledger+header+f' Question: «{question}» Answer verbatim: «{answer}»\n'
        spec=importlib.util.spec_from_file_location('b6_chain',SUP/'owner-ledger-chain.py')
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'ledger').write_text(ledger);(root/'plan').write_text(json.dumps(fixture.plan))
            rows=module.inventory(ledger,fixture.plan)
            (root/'chain').write_text(module.encode(rows))
            module.record_checkpoint(root/'chain.checkpoint.json',rows[-1][3],'chat:offline-question-fixture')
            args=['--merge','7',head,stamp] if kind=='MERGE-APPROVAL' else ['7',head,diff,stamp]
            return subprocess.run(['bash',str(SUP/'ledger-approval-check.sh'),*args],env=dict(os.environ,
                LEDGER=str(root/'ledger'),OWNER_CHAIN=str(root/'chain'),OWNER_CHAIN_PLAN=str(root/'plan')),
                capture_output=True,text=True)

    def test_G122_actual_owner_merge_question_is_accepted_with_real_chain(self):
        spec=importlib.util.spec_from_file_location('b6_asker',SUP/'owner-ask.py')
        asker=importlib.util.module_from_spec(spec);spec.loader.exec_module(asker)
        row=dict(number=7,head='a'*40,owner_merge=True,up_to_date=True,green=True,review_pass=True)
        blocks=[]
        def reserve(*args,**kwargs):kwargs['publish']({})
        with tempfile.TemporaryDirectory() as tmp, patch('enforce_plan.load',return_value=None), \
             patch.object(asker,'collect',return_value=[row]),patch.object(asker,'Requests') as requests, \
             patch.object(asker,'publish_question',side_effect=lambda outbox,block,*a,**k:blocks.append(block)), \
             patch.object(sys,'argv',['owner-ask','--state',tmp,'--plan',tmp+'/plan']):
            requests.return_value.reserve.side_effect=reserve
            self.assertEqual(asker.main(),0)
        question=re.search('Question: «([^»]+)»',blocks[0])[1]
        result=self.verify('MERGE-APPROVAL',row['head'],question)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertNotEqual(self.verify('MERGE-APPROVAL',row['head'],question,'no').returncode,0)

    def test_G125_legal_git_paths_and_renames_produce_canonical_positive_question(self):
        fixture=github_fixture.GithubAsk();fixture.setUp();self.addCleanup(fixture.tearDown)
        repo=Path(fixture.d)/'w'
        old='.github/workflows/new.yml';new='.github/workflows/CI Test عربية\tname.yml'
        fixture.g('git','mv',old,new,cwd=repo)
        fixture.g('git','commit','-qm','rename',cwd=repo)
        fixture.g('git','push','-q','origin','HEAD:refs/pull/7/head',cwd=repo)
        fixture.head=fixture.g('git','rev-parse','HEAD',cwd=repo);fixture.write_stubs()
        state=Path(fixture.d)/'state'
        (state/'sup-reviewed').write_text(f'7 {fixture.head} pid https://github.com/Khalid9814/baloot-platform/pull/7#issuecomment-8 8 2026-11-11T00:00:00Z\n')
        with patch.dict(os.environ,DRYRUN='1'):
            result=fixture.run_ask()
        self.assertEqual(result.returncode,0,result.stderr)
        question=re.search('Question to ask: «([^»]+)»',result.stdout)[1]
        diff=re.search('diff sha256 ([a-f0-9]{64})',result.stdout)[1]
        accepted=self.verify('GITHUB-APPROVAL',fixture.head,question,diff=diff)
        self.assertEqual(accepted.returncode,0,accepted.stderr)
        self.assertIn(json.dumps(new+' (+2/-0)',ensure_ascii=True),result.stdout)
        self.assertIn('.github/workflows/ci.yml (+1/-0)',result.stdout)
        self.assertNotEqual(self.verify('GITHUB-APPROVAL',fixture.head,question,'no',diff).returncode,0)

    def test_G119_late_findings_need_both_agents_before_pass(self):
        policy=(SUP.parent/'autoreview/cloud/system.md').read_text()
        convergence=policy.split('6c. CONVERGENCE RULE',1)[1].split('\n7.',1)[0]
        self.assertIn('ACCEPTED_NONBLOCKING_P2 CANDIDATE',convergence)
        self.assertIn('both agents',convergence)
        self.assertIn('exact-head',convergence)
        self.assertNotIn('and do not block',convergence)
