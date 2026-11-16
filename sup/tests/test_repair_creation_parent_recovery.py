"""Ordinary branch lookup resumes only a retained, successful creation receipt."""
import json
import os
from pathlib import Path
import subprocess
import unittest
from sup.tests import test_repair12_u4 as parent_fixture
from sup.tests import test_repair_creation_contract as core_fixture
from sup.tests import repair_creation_fixture as provider
from sup.tests import repair_credit_fixture as credit
from repair_lifecycle import creation

SUP=Path(__file__).resolve().parents[1]


class ParentRecovery(unittest.TestCase):
    def parent(self):
        case=parent_fixture.InitialPublication();case.setUp();self.addCleanup(case.doCleanups)
        return case

    def posts(self,case):
        return [row for row in provider.calls(case.root) if row[:2]==['pr','create']]

    def intent(self,case):
        paths=list((case.state/'pr-creations').glob('*.json'))
        self.assertEqual(len(paths),1)
        return paths[0]

    def assert_recovered(self,case):
        result=case.publish(1061)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertEqual((case.row()['status'],case.row()['attempt']),('bound',2))
        self.assertEqual(len(self.posts(case)),1)
        self.assertTrue(creation.ready(case.state,7))
        ledger=json.loads((case.state/'pr-lifecycle-7.json').read_bytes())
        self.assertEqual((ledger['rounds']['baseline'],ledger['rounds']['attempts']),(0,[]))
        self.assertTrue((case.run/'locks-bound').exists())
        self.assertFalse((case.state/'claimlock-7').exists())
        self.assertFalse((case.state/'ESCALATE-initial-S1.json').exists())

    def test_actual_parent_post_success_get_failure_then_normal_branch_retry_recovers_once(self):
        case=self.parent();case.env['CREATION_FIXTURE_FAULT']='get-down'
        first=case.publish()
        self.assertNotEqual(first.returncode,0)
        self.assertEqual((case.row()['status'],case.row()['attempt']),('pending',1))
        self.assertEqual(json.loads(self.intent(case).read_bytes())['phase'],'created')
        self.assertTrue((case.run/'created').exists())
        self.assertFalse((case.state/'pr-lifecycle-7.json').exists())
        case.env.pop('CREATION_FIXTURE_FAULT')
        # FAULT remains the ordinary 'none': gh pr list returns the real
        # created URL, rather than hiding it to force the create-only branch.
        self.assert_recovered(case)

    def test_actual_parent_verified_creation_claim_busy_then_normal_retry_recovers_once(self):
        case=self.parent();env=dict(case.env,BALOOT_STATE=str(case.state))
        held=subprocess.run(['bash',str(SUP/'claim.sh'),'claim-repair-v1','7','khalidWorks',str(os.getpid())],
                            env=env,capture_output=True,text=True,timeout=40)
        self.assertEqual(held.returncode,0,held.stderr)
        try:
            first=case.publish()
            self.assertNotEqual(first.returncode,0)
            self.assertEqual(json.loads(self.intent(case).read_bytes())['phase'],'verified')
            self.assertFalse((case.state/'pr-lifecycle-7.json').exists())
            self.assertEqual(len(self.posts(case)),1)
        finally:
            released=subprocess.run(['bash',str(SUP/'claim.sh'),'release','7','khalidWorks',str(os.getpid()),held.stdout.strip()],
                                    env=env,capture_output=True,text=True,timeout=40)
            self.assertEqual(released.returncode,0,released.stderr)
        self.assert_recovered(case)

    def test_ordinary_parent_unknown_unrelated_receipt_and_moved_head_stay_held_without_repost(self):
        for mode in ('unknown','unrelated','moved-head'):
            with self.subTest(mode=mode):
                case=self.parent()
                try:
                    case.env['CREATION_FIXTURE_FAULT']='lost-response' if mode=='unknown' else 'get-down'
                    self.assertNotEqual(case.publish().returncode,0)
                    path=self.intent(case);retained=path.read_bytes()
                    case.env.pop('CREATION_FIXTURE_FAULT')
                    if mode=='unrelated':
                        other=path.with_name('UNRELATED-'+case.lease['generation']+'.json')
                        path.rename(other);path=other
                    if mode=='moved-head':
                        remote=case.root/'provider-pr.json';row=json.loads(remote.read_bytes())
                        row['head']['sha']='f'*40;remote.write_text(json.dumps(row))
                    retried=case.publish(1061)
                    self.assertNotEqual(retried.returncode,0)
                    self.assertEqual((case.row()['status'],case.row()['attempt']),('pending',2))
                    self.assertIn('custody-and-lock-binding',case.row()['last_error'])
                    self.assertEqual(path.read_bytes(),retained)
                    self.assertEqual(len(self.posts(case)),1)
                    self.assertFalse((case.state/'pr-lifecycle-7.json').exists())
                    self.assertFalse((case.run/'locks-bound').exists())
                    self.assertFalse(creation.ready(case.state,7))
                finally:case.doCleanups()

    def test_branch_only_existing_pr_never_creates_or_initializes_accounting(self):
        case=self.parent()
        (case.run/'created').touch()
        (case.run/'remote-body').write_text('(S1) pre-existing remote PR')
        result=case.publish()
        self.assertNotEqual(result.returncode,0)
        self.assertIn('custody-and-lock-binding',case.row()['last_error'])
        self.assertEqual(self.posts(case),[])
        self.assertFalse((case.state/'pr-creations').exists())
        self.assertFalse((case.state/'pr-lifecycle-7.json').exists())
        self.assertFalse((case.run/'locks-bound').exists())

    def test_resume_only_refuses_missing_or_wrong_receipt_and_preserves_later_attempts(self):
        case=core_fixture.Creation();case.setUp();self.addCleanup(case.doCleanups)
        with self.assertRaisesRegex(ValueError,'custody directory unavailable'):
            creation.create(case.state,case.request,existing_pr=7)
        self.assertEqual(case.posts(),[])
        result=case.create()
        with self.assertRaisesRegex(ValueError,'matching retained successful'):
            creation.create(case.state,case.request,existing_pr=8)
        with self.assertRaisesRegex(ValueError,'intent identity differs'):
            creation.create(case.state,dict(case.request,body='substituted body'),existing_pr=7)
        credit.install(case.root);lease=credit.claim(case.root)
        try:
            attempt=case.rpc(lease,'round-reserve',head='a'*40,inputs_sha256='b'*64,guidance_sha256='-')['round_receipt']['attempt']
            self.assertTrue(case.rpc(lease,'round-step',attempt=attempt,head='a'*40,prompt_sha256='b'*64,
                                    flow='prep-fix',ordinal=1,guidance_sha256='-')['round_receipt']['launch'])
            case.rpc(lease,'round-complete',attempt=attempt,head='a'*40,status='completed')
        finally:credit.release(case.root,lease)
        before=(case.state/'pr-lifecycle-7.json').read_bytes()
        self.assertEqual(creation.create(case.state,case.request,existing_pr=7),result)
        self.assertEqual((case.state/'pr-lifecycle-7.json').read_bytes(),before)
        self.assertEqual((case.state/'fixcount-7').read_text(),'1\n')
        self.assertEqual(len(case.posts()),1)
