"""Actual initial private-PR push target is tracked upstream; body target is HEAD."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from sup.tests import initial_push_fixture as fx
from sup.tests import repair_credit_fixture as credit

ROOT=Path(__file__).resolve().parents[2]


class InitialPushTarget(unittest.TestCase):
    def fixture(self):return fx.Fixture(self)

    def test_stage_only_selfcheck_records_candidate_without_provider_edit(self):
        from sup.tests.support.prep_source import read_prep
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);repo=root/'repo';auto=repo/'.autopilot';auto.mkdir(parents=True)
            (root/'state').mkdir();(root/'libadmit-A.md').write_text('NONE: no generic logic\n')
            (auto/'pr-body-current.md').write_text('old body\n');(auto/'pr-body-update.md').write_text('corrected body\n')
            (auto/'task-packet.md').write_text('EXPECTED_FILES:\n- file.txt\nSAFETY_CHECK: safe\n')
            subprocess.run(['git','init','-q',str(repo)],check=True)
            subprocess.run(['git','-C',str(repo),'-c','user.name=test','-c','user.email=test@example.invalid',
                            'commit','--allow-empty','-qm','candidate'],check=True)
            head=subprocess.check_output(['git','-C',str(repo),'rev-parse','HEAD'],text=True).strip()
            source=read_prep(ROOT/'prep.sh');block=source[source.index('author_selfcheck_key() {'):source.index('# END nochange_partBC')]
            shell='''set -uo pipefail
W=$CASE; S=$W/state; D=$ROOT; R=owner/repo; cd "$W/repo"
log(){ :; }; publication_gate(){ return 0; }; gh(){ echo forbidden-provider-edit >&2; return 88; }
'''+block+'''\nauthor_selfcheck_once(){ return 0; }; author_selfcheck 42 --stage-only
'''
            result=subprocess.run(['bash','-c',shell],env=dict(os.environ,CASE=str(root),ROOT=str(ROOT)),capture_output=True,text=True,timeout=40)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            self.assertEqual((auto/'pr-body-update.md').read_text(),'corrected body\n')
            self.assertEqual((auto/'pr-body-update-head').read_text().strip(),head)
            self.assertNotIn('forbidden-provider-edit',result.stderr)

    def reached(self,f):
        path=f.root/'claim-reached'
        self.assertTrue(path.is_dir(),'actual claim must precede the tested target refusal')
        protocol=json.loads((path/'repair-protocol.json').read_text())
        self.assertEqual(protocol['lease']['generation'],(path/'generation').read_text().strip())
        self.assertEqual(protocol['lease']['host'],'khalidWorks')
        self.assertEqual((path/'holder').read_text().strip(),'khalidWorks '+str(protocol['lease']['identity']['pid']))
        self.assertEqual(len(protocol['lease']['generation']),32)

    def test_initial_private_push_without_br_advances_actual_provider_h1_to_h2(self):
        f=self.fixture();result=f.call()
        self.assertEqual(result.returncode,0,result.stdout+result.stderr);self.reached(f)
        self.assertEqual(f.remote_head(),f.h2)
        self.assertEqual(f.git('rev-parse','refs/remotes/origin/'+fx.BRANCH),f.h2)
        self.assertEqual(len(f.calls('push')),1)
        calls=f.calls('gh');self.assertEqual([c['provider_head'] for c in calls],[f.h1,f.h2])
        self.assertTrue(all(c['mutex_held'] for c in calls))
        self.assertEqual([c['publisher'] for c in calls],[False,True])
        self.assertFalse((f.state/'publication-7.json').exists())
        row=json.loads((f.state/'pr-lifecycle-7.json').read_text())
        self.assertEqual(row['rounds']['attempts'],[],'metadata publication is not a repair writer charge')

    def test_actual_competing_provider_advance_rejects_before_any_push(self):
        f=self.fixture();head=f.advance_provider();self.assertNotEqual(head,f.h1)
        self.assertEqual(f.git('rev-parse','refs/remotes/origin/'+fx.BRANCH),f.h1)
        result=f.call();self.assertNotEqual(result.returncode,0);self.reached(f)
        self.assertIn('publication head superseded',result.stderr)
        self.assertEqual(f.remote_head(),head);self.assertEqual(f.calls('push'),[])
        self.assertEqual([c['provider_head'] for c in f.calls('gh')],[head])
        self.assertFalse((f.state/'publication-7.json').exists())

    def test_missing_tracking_refuses_before_target_request_or_push(self):
        f=self.fixture();f.git('branch','--unset-upstream')
        result=f.call();self.assertNotEqual(result.returncode,0);self.reached(f)
        self.assertIn('no upstream',result.stderr.lower())
        self.assertEqual(f.remote_head(),f.h1);self.assertEqual(f.calls('push'),[]);self.assertEqual(f.calls('gh'),[])

    def test_detached_head_refuses_before_target_request_or_push(self):
        f=self.fixture();f.git('checkout','-q','--detach',f.h2)
        result=f.call();self.assertNotEqual(result.returncode,0);self.reached(f)
        self.assertEqual(f.remote_head(),f.h1);self.assertEqual(f.calls('push'),[]);self.assertEqual(f.calls('gh'),[])

    def test_other_branch_upstream_cannot_authorize_initial_push(self):
        f=self.fixture();f.git('update-ref','refs/remotes/origin/other',f.h1)
        f.git('config','branch.'+fx.BRANCH+'.merge','refs/heads/other')
        result=f.call();self.assertNotEqual(result.returncode,0);self.reached(f)
        self.assertEqual(f.git('rev-parse','--symbolic-full-name','@{upstream}'),'refs/remotes/origin/other')
        self.assertEqual(f.remote_head(),f.h1);self.assertEqual(f.calls('push'),[]);self.assertEqual(f.calls('gh'),[])

    def test_explicit_repair_branch_preserves_existing_origin_ref_target(self):
        f=self.fixture();f.git('branch','--unset-upstream');result=f.call(explicit_branch=True)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr);self.reached(f)
        self.assertEqual(f.remote_head(),f.h2);self.assertEqual(len(f.calls('push')),1)
        self.assertEqual([c['provider_head'] for c in f.calls('gh')],[f.h1,f.h2])

    def test_wrong_generation_refuses_at_actual_claim_before_target_or_push(self):
        f=self.fixture();result=f.call(wrong_generation=True)
        self.assertNotEqual(result.returncode,0);self.reached(f)
        self.assertIn('stale central repair lease',result.stderr)
        self.assertEqual(f.remote_head(),f.h1);self.assertEqual(f.calls('push'),[]);self.assertEqual(f.calls('gh'),[])
        self.assertNotEqual((f.state/'claimlock-7/generation').read_text().strip(),'f'*32)
        self.assertEqual((f.state/'claimlock-7/generation').read_bytes(),(f.root/'claim-reached/generation').read_bytes())

    def test_foreign_actual_holder_claim_refuses_without_deleting_claim(self):
        f=self.fixture();lease=credit.claim(f.root);self.assertEqual(lease['pid'],os.getpid())
        before=f.claim_bytes();result=f.call(foreign=lease)
        self.assertNotEqual(result.returncode,0);self.reached(f)
        self.assertIn('stale central repair lease',result.stderr)
        self.assertEqual(f.claim_bytes(),before)
        self.assertEqual(f.remote_head(),f.h1);self.assertEqual(f.calls('push'),[]);self.assertEqual(f.calls('gh'),[])

    def test_metadata_local_h2_is_not_relaxed_to_upstream_h1(self):
        f=self.fixture();result=f.call(operation='metadata')
        self.assertNotEqual(result.returncode,0);self.reached(f)
        self.assertIn('publication head superseded',result.stderr)
        self.assertEqual(f.remote_head(),f.h1)
        self.assertEqual([c['provider_head'] for c in f.calls('gh')],[f.h1])
        self.assertFalse((f.root/'published-body.md').exists());self.assertEqual(f.calls('push'),[])

    def test_metadata_succeeds_only_after_real_push_matches_actual_local_h2(self):
        f=self.fixture();pushed=f.call();self.assertEqual(pushed.returncode,0,pushed.stderr)
        # Release the completed first shell's actual lease, then use the next
        # actual claim. No lease or publication guard is replaced by a stub.
        claim=f.state/'claimlock-7';holder=(claim/'holder').read_text().split()
        import subprocess
        subprocess.run(['bash',str(f.root/'sup/claim.sh'),'release','7',*holder,
                        (claim/'generation').read_text().strip()],env=f.env,check=True,capture_output=True,text=True,timeout=40)
        import shutil
        shutil.rmtree(f.root/'claim-reached')
        result=f.call(operation='metadata');self.assertEqual(result.returncode,0,result.stdout+result.stderr);self.reached(f)
        self.assertEqual((f.root/'published-body.md').read_bytes(),(f.root/'body.md').read_bytes())
        self.assertEqual(f.remote_head(),f.h2);self.assertEqual(len(f.calls('push')),1)
        calls=f.calls('gh');self.assertEqual([c['provider_head'] for c in calls if c['args'][:1]==['api']],
                                           [f.h1,f.h2,f.h2,f.h2])
        self.assertEqual(sum(c['args'][:2]==['pr','edit'] for c in calls),1)
        self.assertTrue(all(c['mutex_held'] for c in calls))

    def test_MUTATION_PUBLISHED_HEAD_MATCH_DROPPED_refuses_H3_before_body_patch(self):
        f=self.fixture();pending=b'bytes staged for H2\x00\n'
        # MUTATION_PUBLISHED_HEAD_MATCH_DROPPED removes both the post-push
        # published_head_matches call and its duplicate fresh-head guard.
        # This makes the lease refusal observable instead of either guard
        # masking the mutation with the same PR-head message.
        result=f.gpush(pending=pending,extra_env={
            'PUSH_PROVIDER_AFTER_API_READ':'2','PUSH_PROVIDER_AFTER_API_HEAD':'3'*40})
        self.assertNotEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertEqual((f.root/'gpush.log').read_text().splitlines(),
                         ['PR #7 head differs from the verified local head; no handoff'])
        self.assertNotIn('PATCH',f.events())
        self.assertEqual((f.repo/'.autopilot/pr-body-update.md').read_bytes(),pending)
        self.assertEqual((f.root/'provider-body').read_bytes(),b'Provider baseline body\n')

    def test_MUTATION_RESTART_REWRITES_AFTER_H3_refuses_stale_persisted_marker(self):
        f=self.fixture();pending=b'restart pending bytes\n'
        result=f.gpush(pending=pending,selfcheck='stale',local_h4=True,marker_head=f.h2)
        self.assertNotEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertEqual((f.root/'gpush.log').read_text().splitlines(),
                         ['staged body head differs from current HEAD; no handoff'])
        self.assertEqual(f.git('rev-parse','HEAD'),f.h4)
        self.assertEqual(f.remote_head(),f.h4)
        self.assertEqual((f.root/'provider-head').read_text().strip(),f.h4)
        self.assertNotIn('PATCH',f.events())
        self.assertEqual((f.repo/'.autopilot/pr-body-update.md').read_bytes(),pending)

    def test_MUTATION_BODY_LEASE_RACE_refuses_provider_move_before_patch(self):
        f=self.fixture();pending=b'race pending bytes\n'
        result=f.gpush(pending=pending,extra_env={
            'PUSH_RACE_AFTER_HEAD_READ':'2','PUSH_RACE_HEAD':'3'*40})
        self.assertNotEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertEqual(result.stderr.strip(),'publication head superseded')
        self.assertNotIn('PATCH',f.events())
        self.assertEqual((f.root/'provider-body').read_bytes(),b'Provider baseline body\n')
        self.assertEqual((f.repo/'.autopilot/pr-body-update.md').read_bytes(),pending)

    def test_MUTATION_READBACK_BASELINE_DROPPED_success_refreshes_and_clears_staged_body(self):
        f=self.fixture();pending=b'provider readback exact bytes\x00\nsecond line\n'
        result=f.gpush(pending=pending)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        current=f.repo/'.autopilot/pr-body-current.md'
        self.assertTrue(current.exists(),'fresh provider readback must replace the baseline file')
        self.assertEqual(current.read_bytes(),
                         (f.root/'provider-body').read_bytes())
        self.assertEqual(current.read_bytes(),pending)
        self.assertFalse((f.repo/'.autopilot/pr-body-update.md').exists())
        self.assertFalse((f.repo/'.autopilot/pr-body-update-head').exists())
        self.assertEqual(f.events(),['push','published_head_matches','PATCH'])

    def test_MUTATION_NO_PENDING_BODY_makes_no_body_publication_calls(self):
        for kwargs in ({'pending':None},{'pending':None,'empty_pr':True}):
            with self.subTest(kwargs=kwargs):
                f=self.fixture();before=(f.root/'provider-body').read_bytes()
                result=f.gpush(**kwargs)
                self.assertEqual(result.returncode,0,result.stdout+result.stderr)
                calls=f.calls('gh')
                self.assertFalse(any(c['args'][:2]==['pr','edit'] or
                                     (c['args'][:2]==['pr','view'] and c['args'][6:7]==['body'])
                                     for c in calls))
                self.assertNotIn('PATCH',f.events())
                self.assertEqual((f.root/'provider-body').read_bytes(),before)

    def test_MUTATION_BODY_PUBLICATION_FAILURE_retains_pending_bytes_and_logs_exactly(self):
        f=self.fixture();pending=b'keep pending after failed patch\n'
        result=f.gpush(pending=pending,extra_env={'PUSH_PATCH_FAIL':'1'})
        self.assertNotEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertEqual((f.root/'gpush.log').read_text().splitlines(),
                         ['body publication failed; staged body retained'])
        self.assertEqual(len(f.calls('push')),1,'Git push succeeded before body publication failed')
        self.assertTrue(any(c['args'][:2]==['pr','edit'] for c in f.calls('gh')),
                        'mock provider received the failed body PATCH attempt')
        self.assertEqual((f.repo/'.autopilot/pr-body-update.md').read_bytes(),pending)
        self.assertEqual((f.root/'provider-body').read_bytes(),b'Provider baseline body\n')

    def test_MUTATION_REVIEW_DEFER_BODY_DROPPED_keeps_body_for_prereview_lease(self):
        f=self.fixture();pending=b'review owns this staged body\n'
        result=f.gpush(pending=pending,extra_env={'_review_defer_body':'1'})
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertEqual(len(f.calls('push')),1)
        self.assertNotIn('PATCH',f.events())
        self.assertEqual((f.repo/'.autopilot/pr-body-update.md').read_bytes(),pending)
        self.assertEqual((f.root/'provider-body').read_bytes(),b'Provider baseline body\n')

    def test_MUTATION_STAGE_MARKER_follows_gpush_stage_only_selfcheck_and_repair_commit(self):
        f=self.fixture();pending=b'body survives the repair commit\n'
        result=f.gpush(pending=pending,selfcheck='actual-repair')
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertEqual((f.root/'selfcheck-args').read_text().strip(),'7 --stage-only')
        head=f.git('rev-parse','HEAD')
        self.assertNotEqual(head,f.h2)
        self.assertEqual(f.git('log','-1','--format=%s'),'fix: author self-check findings (autopilot)')
        self.assertEqual((f.root/'marker-before-push').read_text().strip(),head)
        self.assertIn('repair committed',f.git('show','HEAD:repaired.txt'))


if __name__=='__main__':unittest.main()
