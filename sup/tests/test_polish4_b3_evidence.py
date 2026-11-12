"""B3 evidence regressions; actual Git/chain readers, no remote mutation."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
import merge_record as m
from plan_owner import Owner
from sup.tests import owner_fixture


class Evidence(unittest.TestCase):
    def test_G051_pinned_blob_provider_uses_explicit_repository(self):
        with tempfile.TemporaryDirectory() as td:
            repo=Path(td); (repo/'agreement.json').write_text('{"agreement":true}\n')
            def git(*args):
                return subprocess.check_output(['git','-C',str(repo),*args],text=True).strip()
            git('init','-q'); git('add','.')
            git('-c','user.name=Fixture','-c','user.email=f@example.invalid','commit','-qm','fixture')
            head=git('rev-parse','HEAD')
            p=m.provider(repo)
            url=f'https://github.com/{m.REPO}/blob/{head}/agreement.json'
            self.assertEqual(p.read(url), b'{"agreement":true}\n')
            self.assertTrue(p.inputs)
            with self.assertRaisesRegex(ValueError,'missing'):p.read(url.replace('agreement.json','missing.json'))
            with self.assertRaises(ValueError):p.read(url.replace(head,'main'))
            # The issue-comment channel keeps the exact metadata/hash validation.
            c=dict(id=9,html_url=f'https://github.com/{m.REPO}/issues/7#issuecomment-9',
                   issue_url=f'https://api.github.com/repos/{m.REPO}/issues/7',user=dict(login='fixture'),
                   updated_at='2026-11-12T00:00:00Z',body='{}')
            with patch.object(m,'api',return_value=c):
                ref=dict(published_url=c['html_url'],comment_id=9,updated_at=c['updated_at'],published_sha256=m.sha(b'{}'))
                self.assertEqual(m.provider(repo).published(ref),{})
                ref['published_sha256']='0'*64
                with self.assertRaisesRegex(ValueError,'hash differs'):m.provider(repo).published(ref)

    def test_G087_same_second_approvals_select_full_tuple(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); stamp='2026-11-12T01:00:00Z'; head='a'*40; diff='b'*64
            def line(pr, answer='نعم'):
                return f'- {stamp} OWNER chat GITHUB-APPROVAL pr=#{pr} head={head} diff={diff} Question: «Approve .github change #{pr} head={head[:12]} diff={diff[:12]}?» Answer verbatim: «{answer}»\n'
            for extra, ok in ((line(7)+line(8),True),(line(7)+line(7),False),(line(7)+line(7,'لا'),False)):
                env=owner_fixture.write(root,extra)
                plan=json.loads(Path(env['OWNER_CHAIN_PLAN']).read_text())
                owner=Owner(plan,lambda:Path(env['LEDGER']).read_text(),lambda:Path(env['OWNER_CHAIN']).read_text(),expected_head=lambda:__import__('plan_owner').CHAIN.checkpoint_head(Path(env['OWNER_CHAIN_CHECKPOINT'])))
                try: result=owner.exact('GITHUB-APPROVAL',7,head,diff,'ledger:'+stamp)
                except ValueError: result=False
                self.assertEqual(result,ok)
                if ok:
                    self.assertFalse(owner.exact('GITHUB-APPROVAL',9,head,diff,'ledger:'+stamp))
                    # A supplied line anchor must still bind this tuple.
                    first=next(span for span,b in owner.blocks() if 'GITHUB-APPROVAL pr=#8 ' in b)
                    self.assertFalse(owner.exact('GITHUB-APPROVAL',7,head,diff,'ledger:'+stamp+'#L'+first.split('-')[0]))

from sup.tests import test_audit8_b8_admission as admission_fixture
from plan_completion import Completion


class FreezeRecord(unittest.TestCase):
    def setUp(self):
        admission_fixture.AuthoredRuntime.setUp(self)
        self.env['PILOT_TEST_ROOT']=str(self.root)
        gh=self.bin/'gh'
        gh.write_text(gh.read_text().replace(r'\tCI\turl"',r'\tCI\turl\t1"').replace('/actions/runs/1/jobs?','/actions/runs/1/attempts/1/jobs?'))
    git=admission_fixture.AuthoredRuntime.git
    publish_comment=admission_fixture.AuthoredRuntime.publish_comment
    reference=admission_fixture.AuthoredRuntime.reference
    publish=admission_fixture.AuthoredRuntime.publish
    producer_cli=admission_fixture.AuthoredRuntime.producer_cli

    def authored_exception(self,item):
        self.authored['freeze_exception_item']=item
        self.pr['body']='(S)\nMERGE_ASSESSMENT: '+json.dumps(self.authored)+'\n'
        (self.root/'data.json').write_text(json.dumps(self.data))
        admission_fixture.AuthoredRuntime.qualify_review(self)

    def test_G052_exception_survives_real_publication_and_owner_policy(self):
        sid='OWN-FREEZE-EXCEPTION';self.authored_exception(sid)
        r=self.producer_cli();self.assertEqual(r.returncode,0,r.stderr)
        record=json.loads((self.state/'merge-records'/f'7-{self.head}.json').read_text())
        self.assertEqual(record.get('freeze_exception_item'),sid)
        # Feed the actual published record into the real freeze policy consumer.
        # Authority still comes from chained owner evidence, not this field.
        for answer,question,ok in (
            ('نعم',f'Approve {sid} for #7 head={self.head}?',True),
            ('لا',f'Approve {sid} for #7 head={self.head}?',False),
            ('نعم',f'Approve {sid} for #7 head={"b"*40}?',False)):
            root=self.root/'owner';root.mkdir(exist_ok=True)
            stamp='2026-11-12T00:00:00Z'
            env=owner_fixture.write(root,f'- {stamp} OWNER chat {sid} Question: «{question}» Answer verbatim: «{answer}»\n')
            plan=json.loads(Path(env['OWNER_CHAIN_PLAN']).read_text())
            plan['slices']=[dict(slice_id=sid,kind='OWNER',question_en=question)]
            owner=Owner(plan,lambda:Path(env['LEDGER']).read_text(),lambda:Path(env['OWNER_CHAIN']).read_text(),expected_head=lambda:__import__('plan_owner').CHAIN.checkpoint_head(Path(env['OWNER_CHAIN_CHECKPOINT'])))
            row=dict(evidence_url='ledger:'+stamp)
            def done(_):
                try:owner.approved(sid,row);return True
                except ValueError:return False
            engine=Completion.__new__(Completion)
            engine.slices={sid:dict(kind='OWNER')};engine.done=done;engine.answer=lambda _:owner.answer(sid,row)
            # plan_pr.merge_record still verifies the fetched publication hash.
            with patch.dict(os.environ,self.env):
                engine.provider=m.provider(self.repo)
                engine.provider.pr=lambda _:m.api('pulls/7')
                self.assertEqual(engine.freeze_exception(7),ok)

    def test_G052_invalid_reference_refuses_before_publication(self):
        for item in ('',{},['OWN-FREEZE-EXCEPTION']):
            self.authored_exception(item)
            before=json.loads((self.root/'data.json').read_text())
            r=self.producer_cli()
            self.assertNotEqual(r.returncode,0)
            self.assertIn('freeze exception',r.stderr)
            after=json.loads((self.root/'data.json').read_text())
            self.assertEqual(after,before)

    def test_G051_cli_blob_agreement_in_explicit_checkout(self):
        raw=self.comments[admission_fixture.runtime.BASE+'5']['body'].encode()
        self.git('checkout','-qb','artifacts','origin/main')
        (self.repo/'agreement.json').write_bytes(raw)
        self.git('add','agreement.json');self.git('commit','-qm','published artifact')
        commit=self.git('rev-parse','HEAD').strip();self.git('checkout','-q','topic')
        self.authored['agreement']=dict(url=f'https://github.com/{m.REPO}/blob/{commit}/agreement.json',sha256=m.sha(raw))
        self.pr['body']='(S)\nMERGE_ASSESSMENT: '+json.dumps(self.authored)+'\n'
        (self.root/'data.json').write_text(json.dumps(self.data))
        admission_fixture.AuthoredRuntime.qualify_review(self)
        r=self.producer_cli();self.assertEqual(r.returncode,0,r.stderr)
        record=json.loads((self.state/'merge-records'/f'7-{self.head}.json').read_text())
        self.assertEqual(record['agreement'],self.authored['agreement'])
        self.authored['agreement']['sha256']='0'*64
        self.pr['body']='(S)\nMERGE_ASSESSMENT: '+json.dumps(self.authored)+'\n'
        (self.root/'data.json').write_text(json.dumps(self.data))
        admission_fixture.AuthoredRuntime.qualify_review(self)
        before=(self.root/'data.json').read_bytes()
        r=self.producer_cli();self.assertNotEqual(r.returncode,0)
        self.assertIn('agreement content differs',r.stderr)
        self.assertEqual((self.root/'data.json').read_bytes(),before)
