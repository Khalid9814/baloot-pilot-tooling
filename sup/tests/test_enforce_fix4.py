"""Author regressions: real comment shapes -> producer -> writer -> checker.

All PRs, GitHub effects and state are isolated fixtures.
"""
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SUP=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SUP))
from merge_producer import BOT, source_pass
from merge_independent import completion_enforced
from plan_records import sha
from plan_evidence import Provider
from health_invariants import plan_alerts
from owner_requests import Requests,deliver_questions
from sup.tests.test_enforce_0d import row
from sup.tests import test_enforce_fix1_runtime as runtime

STAMP='2026-11-11T00:00:00Z'


class ProducerFlow(unittest.TestCase):
    setUp=runtime.RuntimeMerge.setUp
    git=runtime.RuntimeMerge.git
    publish_comment=runtime.RuntimeMerge.publish_comment
    gate_then_fake_put=runtime.RuntimeMerge.gate_then_fake_put
    reference=runtime.RuntimeMerge.reference

    def publish(self):
        # Claude's real cloud verdict line and GitHub's real bot summary shape.
        self.comments={}
        for cid,body,login in [(6800963408,'Claude review PASS at head '+self.head+'\n\nNo blocking findings.','fixture'),
            (6800963409,'<!-- codex-review-state:v1 '+json.dumps(dict(code_review=dict(
                commit_sha=self.head,status='completed',has_any_findings=False,has_unresolved_findings=False)))+' -->',BOT)]:
            url=f'https://github.com/Khalid9814/baloot-platform/pull/7#issuecomment-{cid}'
            self.comments[url]=dict(id=cid,body=body,html_url=url,
                issue_url='https://api.github.com/repos/Khalid9814/baloot-platform/issues/7',
                user=dict(login=login),created_at=STAMP,updated_at=STAMP)
        self.pr['body']='(S)\nAuthor implementation and validation evidence.\n'
        # F007 (b8-ledger): queue work requires actual author evidence and agreement.
        # Build authored reference documents in this offline fixture, then retain
        # the raw fetched reviews used by the real producer.
        raw_reviews=self.comments.copy()
        runtime.RuntimeMerge.publish(self)
        authored=json.loads(self.comments[runtime.BASE+'4']['body'])
        code=getattr(self,'task_code','S')
        authored.update(pr=7,slice_id=code,objective=code)
        authored['author_assessment'].update(head=self.head,authored_by='fixture',
            assessment_text='Fixture author implementation and validation',scope=[getattr(self,'fixture_path','a.txt')])
        finding=sha(next(iter(raw_reviews.values()))['body'].encode())
        authored['finding_sha256']=finding
        # Retain source lineage, so edits or newer BLOCKs revoke completion.
        from merge_producer import source_ref
        for ref in authored['decisions']:
            agent=ref['model'];url=ref['published_url']
            decision=json.loads(self.comments[url]['body'])
            original=next(c for c in raw_reviews.values() if (c['user']['login']==BOT)==(agent=='Codex'))
            decision.update(kind='pilot-review-decision',pr=7,source=source_ref(original,7))
            raw=self.publish_comment(decision,url)
            ref.update(self.reference(url,raw,model=agent))
        review=json.loads(self.comments[runtime.BASE+'3']['body'])
        review.update(slice_id=code,objective=code,sha256=finding,kind='pilot-review-decision',pr=7,model='Claude',verdict='PASS',source=source_ref(next(iter(raw_reviews.values())),7))
        raw=self.publish_comment(review,runtime.BASE+'3')
        authored['independent_review']=self.reference(runtime.BASE+'3',raw)
        agreement=json.loads(self.comments[runtime.BASE+'5']['body'])
        agreement['scope']=[getattr(self,'fixture_path','a.txt')]
        raw=self.publish_comment(agreement,runtime.BASE+'5')
        authored['agreement']=dict(url=runtime.BASE+'5',sha256=sha(raw))
        self.comments={**raw_reviews,**self.comments}
        self.pr['body']='('+code+')\nAuthor implementation and validation evidence.\n'
        self.pr['body']+='MERGE_ASSESSMENT: '+json.dumps(authored)+'\n'
        self.data['comments']=self.comments
        self.refresh_authored_sources(self.data)
        (self.root/'data.json').write_text(json.dumps(self.data))
        log=self.root/'gate.log';log.write_text('fixture heavy gate PASS\n')
        from sup.tests.gate_manifest_fixture import write as gate_manifest
        gate_manifest(log,self.head)
        subprocess.run([sys.executable,str(SUP/'record-gate-pass.py'),'--state',str(self.state),
            '--head',self.head,'--branch','topic','--log',str(log),'--mode','heavy'],check=True,capture_output=True)
        (self.state/'enforce-merge-record').write_text('enforce\n')

    def refresh_authored_sources(self,stored):
        # Positive fixtures explicitly obtain a fresh independent publication
        # after deliberately changing review inputs, before first publication.
        # Edit/BLOCK negatives never call this fixture authoring operation.
        assert 'MERGE_RECORD:' not in stored['pr']['body']
        from merge_producer import source_ref
        from sup.tests import review_fixture
        prefix='MERGE_ASSESSMENT: '
        line=next(line for line in stored['pr']['body'].splitlines() if line.startswith(prefix))
        authored=json.loads(line[len(prefix):])
        original_ref=json.loads(stored['comments'][authored['independent_review']['published_url']]['body'])['source']
        claude=stored['comments'][original_ref['published_url']]
        stored['head_comments']=[]
        comments=[c for c in stored['comments'].values() if c['issue_url'].endswith('/issues/7')]
        def api(endpoint,pages=False):
            if endpoint=='pulls/7':return stored['pr']
            if endpoint.startswith('pulls/7/comments'):return []
            if endpoint.startswith('issues/7/comments'):return comments
            if endpoint.startswith('issues/comments/'):
                return next(c for c in stored['comments'].values() if str(c['id'])==endpoint.split('/')[-1])
            raise ValueError(endpoint)
        review_fixture.install(self.state,claude,7,self.head,comments=comments,metadata=stored['pr'],api=api,context='CI (pull_request) / quality')
        finding=sha(claude['body'].encode());authored['finding_sha256']=finding
        for ref in [*authored['decisions'],authored['independent_review']]:
            comment=stored['comments'][ref['published_url']]
            document=json.loads(comment['body'])
            original=stored['comments'][document['source']['published_url']]
            document['source']=source_ref(original,7)
            if 'sha256' in document:document['sha256']=finding
            comment['body']=json.dumps(document)
            ref['published_sha256']=sha(comment['body'].encode())
        stored['pr']['body']=stored['pr']['body'].replace(line,prefix+json.dumps(authored))
        (self.state/'sup-reviewed').write_text(f'7 {self.head} pid {claude["html_url"]} {claude["id"]} {claude["updated_at"]}\n')

    def produce(self,*extra):
        return subprocess.run([sys.executable,str(SUP/'merge_record.py'),'--produce',
            '--state',str(self.state),'--repo',str(self.repo),'--pr','7',*extra],env=self.env,capture_output=True,text=True)

    def test_producer_writer_checker_from_raw_reviews_and_authored_assessment(self):
        self.assertNotEqual(self.gate_then_fake_put().returncode,0)
        result=self.produce();self.assertEqual(result.returncode,0,result.stderr)
        record=json.loads((self.state/'merge-records'/f'7-{self.head}.json').read_text())
        self.assertEqual(record['author_assessment']['scope'],['a.txt'])
        self.assertEqual(record['finding_sha256'],sha(next(iter(self.comments.values()))['body'].encode()))
        checked=self.gate_then_fake_put();self.assertEqual(checked.returncode,0,checked.stderr)
        before=json.loads((self.root/'data.json').read_text())
        (self.state/f'evidence-wait-7-{self.head}').touch()
        repeated=self.produce();self.assertEqual(repeated.returncode,0,repeated.stderr)
        self.assertEqual(json.loads((self.root/'data.json').read_text()),before)
        self.assertTrue((self.state/f'evidence-wait-7-{self.head}').exists(),'retry edited body again')
        # An edit to ORIGINAL prose invalidates completion even if normalized JSON is untouched.
        url=next(iter(self.comments));before['comments'][url]['body']+='\nEdited after publication.'
        (self.root/'data.json').write_text(json.dumps(before));(self.root/'put').unlink()
        self.assertNotEqual(self.gate_then_fake_put().returncode,0);self.assertFalse((self.root/'put').exists())

    def test_dry_run_same_flow_never_mutates_github_and_uses_real_completion(self):
        before=(self.root/'data.json').read_bytes()
        # Publication overlay runs producer and actual writer/checker round trip.
        result=self.produce('--dry-run');self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn('GitHub writes: 0',result.stdout)
        self.assertEqual((self.root/'data.json').read_bytes(),before)
        self.assertFalse((self.state/'merge-records'/f'7-{self.head}.json').exists())
        self.assertNotIn('MERGE_RECORD:',json.loads(before)['pr']['body'])

    def test_pre_review_shape_and_placeholder_refusal(self):
        stored=json.loads((self.root/'data.json').read_text());c=list(stored['comments'].values())[1]
        c['user']['login']='fixture'
        c['body']=f'Codex autopilot pre-review (APPROVE) on head `{self.head}`, net-diff patch-id `abc`:\n\nVERDICT: APPROVE\nChecked implementation.'
        self.refresh_authored_sources(stored)
        (self.root/'data.json').write_text(json.dumps(stored))
        self.assertEqual(self.produce().returncode,0)
        c['body']+='\nNO REVIEW RAN HERE (this placeholder only lets the slot continue; it is not review evidence).'
        (self.root/'data.json').write_text(json.dumps(stored));before=(self.root/'data.json').read_bytes()
        failed=self.produce();self.assertNotEqual(failed.returncode,0)
        self.assertEqual((self.root/'data.json').read_bytes(),before)

    def test_missing_stale_changes_and_unfinished_reviews_refuse_before_any_write(self):
        original=json.loads((self.root/'data.json').read_text())
        mutations=[lambda d:d['comments'].pop(next(iter(d['comments']))),
            lambda d:next(iter(d['comments'].values())).update(body='Claude review CHANGES REQUESTED at head '+self.head),
            lambda d:next(iter(d['comments'].values())).update(body='Claude review PASS at head '+'b'*40),
            lambda d:list(d['comments'].values())[1].update(body='<!-- codex-review-state:v1 '+json.dumps(dict(code_review=dict(commit_sha=self.head,status='in_progress',has_any_findings=None)))+' -->')]
        for mutate in mutations:
            with self.subTest(mutate=mutate):
                stored=copy.deepcopy(original);mutate(stored);(self.root/'data.json').write_text(json.dumps(stored))
                before=(self.root/'data.json').read_bytes();result=self.produce()
                self.assertNotEqual(result.returncode,0,result.stderr)
                self.assertEqual((self.root/'data.json').read_bytes(),before)

    def test_body_edit_invalidates_wait_receipt_before_patch(self):
        marker=self.state/f'evidence-wait-7-{self.head}';marker.touch()
        result=self.produce();self.assertEqual(result.returncode,0,result.stderr)
        self.assertFalse(marker.exists())

    def test_migration_and_mark_skip_pass_with_unresolved_or_truncated_threads(self):
        (self.state/'sup-reviewed').unlink(missing_ok=True)
        before=json.loads((self.root/'data.json').read_text())
        env=dict(self.env,REVIEW_STATE=str(self.state),REVIEW_REPO=str(self.repo))
        for threads in [dict(pageInfo=dict(hasNextPage=False),nodes=[dict(isResolved=False)]),
                        dict(pageInfo=dict(hasNextPage=True),nodes=[])]:
            stored=copy.deepcopy(before);stored['threads']=threads
            (self.root/'data.json').write_text(json.dumps(stored))
            result=subprocess.run([sys.executable,str(SUP/'review-migrate.py'),'--state',str(self.state),
                '--repo',str(self.repo)],env=env,capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertFalse((self.state/'sup-reviewed').exists())
            mark=subprocess.run(['bash',str(SUP/'review.sh'),'7','--mark'],env=env,capture_output=True,text=True)
            self.assertNotEqual(mark.returncode,0);self.assertFalse((self.state/'sup-reviewed').exists())


class Boundaries(unittest.TestCase):
    def test_default_enforce_emergency_staged_crit_and_invalid_marker(self):
        with tempfile.TemporaryDirectory() as d:
            state=Path(d);marker=state/'enforce-merge-record'
            with self.assertRaisesRegex(ValueError,'declaration'):completion_enforced(state)
            self.assertEqual(plan_alerts(state,state/'missing')['enforcement-merge-record'][0],'CRIT')
            marker.write_text('staged\n')
            with self.assertRaisesRegex(ValueError,'declaration'):completion_enforced(state)
            self.assertEqual(plan_alerts(state,state/'missing')['enforcement-merge-record'][0],'CRIT')
            marker.write_text('bad\n')
            with self.assertRaises(ValueError):completion_enforced(state)
            marker.unlink();marker.symlink_to(state/'missing')
            with self.assertRaises(ValueError):completion_enforced(state)

    def test_bot_receipt_fallback_binds_head_account_and_findings(self):
        head='a'*40
        # F010: abbreviated, unbound receipt cannot certify a completed attempt.
        c=dict(id=1,created_at=STAMP,updated_at=STAMP,user=dict(login=BOT),body='<!-- codex-review-receipt:v1 -->\n**Reviewed commit:** `'+head[:8]+'`\nI did not find any major issues.')
        self.assertFalse(source_pass(c,head,'Codex'))
        self.assertFalse(source_pass(c,'b'*40,'Codex'))
        self.assertFalse(source_pass(dict(c,user=dict(login='other')),head,'Codex'))
        state='<!-- codex-review-state:v1 '+json.dumps(dict(code_review=dict(commit_sha=head,status='completed',has_unresolved_findings=True)))+' -->'
        self.assertFalse(source_pass(dict(c,body=c['body']+'\n'+state),head,'Codex'))
        c['body']=state.replace('true','null')+'\n'+c['body'].replace(head[:8],head)
        self.assertTrue(source_pass(c,head,'Codex'))

    def test_watchdog_recovers_actual_crash_gap_and_same_head_can_retry(self):
        for kind,opts in [('MERGE-APPROVAL',dict(owner_merge=True)),('GITHUB-APPROVAL',dict(github=True)),
            ('OWN-RULESET-PRE',dict(task_code='CI-READY-2-P1B3B'))]:
            with self.subTest(kind=kind),tempfile.TemporaryDirectory() as d:
                state=Path(d)/'state';q=Requests(state,1000);r=row(7,**opts)
                # Model SIGKILL immediately after the real durable reservation save.
                q._reserve(r,kind,[r]);self.assertNotIn('delivery',q.load()['active'])
                with patch('owner_requests.subprocess.run') as wake:
                    self.assertEqual(deliver_questions(state,1001),1);wake.assert_not_called()
                self.assertIsNone(q.load()['active']);self.assertEqual(q.load()['retired'],[])
                self.assertEqual(plan_alerts(state,state/'missing')['enforcement-question-delivery'][0],'CRIT')
                Requests(state,1002)._reserve(r,kind,[r])

    def test_alias_is_same_comment_only(self):
        c=dict(id=18,body='source',html_url='https://github.com/Khalid9814/baloot-platform/pull/7#issuecomment-18',
            issue_url='https://api.github.com/repos/Khalid9814/baloot-platform/issues/7',
            updated_at=STAMP,user=dict(login='fixture'))
        p=Provider.__new__(Provider);p.api=lambda _:c
        alias=c['html_url'].replace('/pull/','/issues/')
        self.assertEqual(p.read(alias),b'source')
        ref=dict(published_url=alias,published_sha256=sha(b'source'),comment_id=18,updated_at=STAMP)
        self.assertEqual(p.source_comment(ref),c)
        with self.assertRaises(ValueError):p.read(alias.replace('/7#','/8#'))
        with self.assertRaises(ValueError):p.read(alias.replace('-18','-19'))
        with self.assertRaises(ValueError):p.source_comment(dict(ref,published_url=alias.replace('-18','-19')))

    def test_real_shell_gate_edits_then_yields_then_judges_new_pending_and_failed_check(self):
        text=(SUP.parent/'mergegate.sh').read_text()
        start=text.index('  # Publish both collected decisions');end=text.index('  # deep review 2026-11-08: current base',start)
        publication=text[text.index('  # Final-state inputs'):text.index('  # 1a. Independent review')]
        block=publication+text[start:end]
        self.assertLess(block.index('merge_record.py'),block.index('checks-judge.sh'))
        self.assertLess(block.index('final-state-body.sh'),block.index('checks-judge.sh'))
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/'sup').mkdir();(root/'state').mkdir()
            (root/'sup/merge_record.py').write_text('import sys\n')
            (root/'sup/final-state-body.sh').write_text('echo edit >> "$TRACE"\n')
            checks=root/'sup/checks-judge.sh'
            from sup.tests.ci_fixture import install
            judged=install(root/'state','a'*40)
            (root/'sup/ci_contract.py').symlink_to(SUP/'ci_contract.py')
            checks.write_text('echo judge >> "$TRACE"\nprintf \'%s\' "$JUDGED"\nprintf \'edit-workflow\\t%s\\t%s\\turl\\t%s\\n\' "$STATUS" "$CONCLUSION" "$EXTRA_META"\n')
            script='D="$1"; S="$1/state"; W="$1"; LOG="$1/log"; pr=7; GATE_SHA='+('a'*40)+'; R=fixture; REQUIRED=\'["quality"]\'; log() { :; }; send_back() { echo SEND_BACK; }; gate() {\n'+block+'\necho MERGE_ALLOWED; }; gate'
            env=dict(os.environ,TRACE=str(root/'trace'),STATUS='queued',CONCLUSION='',JUDGED=judged,EXTRA_META=json.dumps(dict(head='a'*40)),PYTHONPATH=str(SUP))
            def run():return subprocess.run(['bash','-c',script,'_',d],env=env,capture_output=True,text=True)
            first=run();self.assertNotIn('MERGE_ALLOWED',first.stdout)
            self.assertEqual((root/'trace').read_text().splitlines(),['edit'])
            records=run();self.assertNotIn('MERGE_ALLOWED',records.stdout)
            pending=run();self.assertNotIn('MERGE_ALLOWED',pending.stdout)
            env.update(STATUS='completed',CONCLUSION='failure');failed=run()
            self.assertIn('SEND_BACK',failed.stdout);self.assertNotIn('MERGE_ALLOWED',failed.stdout)
            env['CONCLUSION']='success';success=run();self.assertIn('MERGE_ALLOWED',success.stdout)
            self.assertEqual((root/'trace').read_text().splitlines(),['edit','judge','judge','judge'])
