"""G002: actual author comment -> retained assessment -> writer -> consumer."""
import copy
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import merge_record as writer
import merge_producer as producer
from plan_evidence import Provider
from plan_records import sha
from sup.tests import test_queue_registry as registry_fixture
from sup.tests import test_enforce_fix1_runtime as runtime

H = 'a' * 40
STAMP = '2026-11-12T08:00:00Z'


class AuthorProducer(unittest.TestCase):
    def setUp(self):
        fixture = registry_fixture.QueueRegistry(); fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.add()
        self.state = fixture.state
        self.tasks = fixture.root/'tasks'; self.tasks.mkdir()
        (self.tasks/'claude-ledger.md').write_text(fixture.ledger)
        (self.tasks/'owner-answers.chain.tsv').write_text(fixture.chain)
        registry_fixture.CHAIN.record_checkpoint(self.tasks/'owner-answers.chain.tsv.checkpoint.json',
            registry_fixture.CHAIN.inventory(fixture.ledger,fixture.plan)[-1][3],'chat:offline-author-fixture')
        self.pr = dict(number=7, state='open', title='fix (QUEUE-NEW)', body='',
                       user=dict(login='author'), created_at='2026-11-11T12:00:00Z',
                       head=dict(sha=H, ref='codex/impl-queue-new'),base=dict(sha='b'*40))
        self.comments = []
        self.author = self.comment(1, f'Codex autopilot pre-review (APPROVE) on head `{H}`, net-diff patch-id `'+ 'b'*40 +'`:\n\nVERDICT: APPROVE\n\nI checked scope, tests, errors and safety.\nALL-FINDINGS-LISTED')
        self.claude = self.comment(2, f'## Claude review — PR #7\n\n## Blocking findings\nnone\n\nALL-FINDINGS-LISTED\n\n## Repair guidance\nnone\n\nClaude review PASS at head {H}')
        self.collect()
        self.api_patch = patch.object(Provider, 'api', lambda p, path, pages=False, **kw: self.api(path))
        self.api_patch.start(); self.addCleanup(self.api_patch.stop)
        self.env = patch.dict(os.environ, PILOT_EVIDENCE_TASKS=str(self.tasks))
        self.env.start(); self.addCleanup(self.env.stop)
        self.patches = [patch.object(writer, 'api', self.api),
                        patch.object(writer,'pull_snapshot',side_effect=lambda pr:(copy.deepcopy(writer.api(f'pulls/{pr}')),'"fixture-etag"')),
                        patch.object(producer, 'pages', side_effect=lambda path:self.api(path)),
                        patch.object(writer, 'merge_pages', side_effect=lambda path:self.api(path))]
        for p in self.patches: p.start(); self.addCleanup(p.stop)

    def comment(self, cid, body, login='author'):
        c = dict(id=cid, body=body, user=dict(login=login), created_at=STAMP, updated_at=STAMP,
                 html_url=f'https://github.com/Khalid9814/baloot-platform/pull/7#issuecomment-{cid}',
                 issue_url='https://api.github.com/repos/Khalid9814/baloot-platform/issues/7')
        self.comments.append(c); return c

    def collect(self):
        from sup.tests import review_fixture
        review_fixture.install(self.state,self.claude,7,self.pr['head']['sha'],self.comments,
                               metadata=self.pr,api=lambda path,pages=False:self.api(path))
        c = self.claude
        (self.state/'sup-reviewed').write_text(f'7 {self.pr["head"]["sha"]} patch {c["html_url"]} {c["id"]} {c["updated_at"]}\n')

    def api(self, path, method='GET', value=None,headers=None):
        self.assertEqual(method, 'GET', 'fixture forbids GitHub writes')
        if path == 'pulls/7': return copy.deepcopy(self.pr)
        if path.startswith('issues/7/comments'): return copy.deepcopy(self.comments)
        if path.startswith('issues/comments/'):
            return copy.deepcopy(next(c for c in self.comments if c['id'] == int(path.split('/')[-1])))
        if path.startswith('pulls/7/comments'): return []
        if path=='rules/branches/main':return [dict(type='required_status_checks',parameters=dict(required_status_checks=[dict(context='quality')]))]
        if path.startswith('pulls/7/files'): return [dict(filename='a.txt')]
        raise AssertionError(path)

    def produce(self):
        return producer.produce(self.state, 7, self.pr['head']['sha'], plan_path=self.state/'no-plan', repo=self.state)

    def write(self):
        self.produce()
        dry = writer.DryRun(self.api)
        # The writer's Provider reads the same local publication overlay.
        with patch.object(writer, 'api', dry), patch.object(Provider, 'api', lambda p, path, **kw: dry(path)):
            record = writer.write_record(self.state, 7, self.pr['head']['sha'])
            p = producer.evidence_context(writer.provider(self.state), self.state)
            self.assertTrue(p.verify_agreement(record['agreement'], 'QUEUE-NEW', dry('pulls/7')))
            return record

    def test_ready_real_comments_produce_record(self):
        record = self.write()
        self.assertEqual(record['author_assessment']['assessment_text'], self.author['body'])
        self.assertEqual({r['model'] for r in record['decisions']}, {'Claude', 'Codex'})
        self.assertEqual(record['author_assessment']['source']['published_sha256'], sha(self.author['body'].encode()))
        self.assertEqual(record['agreement']['kind'], 'owner-admission-head-passes-v1')

    def test_missing_author_prereview_refuses(self):
        self.comments.remove(self.author)
        with self.assertRaisesRegex(ValueError, 'author.*pre-review|MERGE_ASSESSMENT required'): self.produce()

    def test_stale_head_refuses_then_new_head_refreshes(self):
        self.produce()
        self.pr['head']['sha'] = 'c'*40
        with self.assertRaisesRegex(ValueError, 'current-head|head changed'): self.produce()
        for c in (self.author, self.claude): c['body'] = c['body'].replace(H, 'c'*40)
        self.collect()
        value = self.produce()
        self.assertEqual(value['head'], 'c'*40)
        self.assertTrue((self.state/'merge-assessments'/('7-'+'c'*40+'.json')).exists())


    def test_claude_fail_or_blocking_findings_refuses(self):
        original = self.claude['body']
        for body in (original.replace('review PASS', 'review CHANGES REQUESTED'), original.replace('\nnone\n', '\nP1 unsafe merge\n')):
            self.claude['body'] = body
            with self.assertRaisesRegex(ValueError, 'Claude|blocking'): self.produce()

    def test_collector_edit_and_retained_author_hash_mismatch_refuse(self):
        self.produce()
        self.author['body'] += '\nedited'
        with self.assertRaisesRegex(ValueError, 'hash differs'): self.write()

    def test_two_author_identities_refuse(self):
        self.comment(3, self.author['body'], login='other-author')
        with self.assertRaisesRegex(ValueError, 'author identit'): self.produce()

    def test_bot_or_slot_review_cannot_replace_author(self):
        self.author['body'] = f'Codex autopilot review on head `{H}`:\nVERDICT: APPROVE'
        with self.assertRaisesRegex(ValueError, 'author.*pre-review|MERGE_ASSESSMENT required'): self.produce()

    def test_actual_author_refresh_after_slot_integration(self):
        self.author['body'] = f'Codex autopilot author-assessment on head `{H}`:\nVERDICT: APPROVE\nI assessed the integrated head and reran the affected tests.'
        self.collect()  # The changed author decision is a substantive review input.
        record = self.write()
        self.assertEqual(record['author_assessment']['assessment_text'], self.author['body'])
        self.author['body'] += '\nNO REVIEW RAN HERE; review disabled'
        with self.assertRaisesRegex(ValueError, 'Codex PASS|not current-head APPROVE'): self.produce()

    def test_missing_or_edited_collector_refuses(self):
        (self.state/'sup-reviewed').unlink()
        with self.assertRaisesRegex(ValueError, 'collector'): self.produce()
        self.collect(); self.claude['updated_at'] = '2026-11-12T09:00:00Z'
        with self.assertRaisesRegex(ValueError, 'collector'): self.produce()

    def test_owner_admission_tampering_refuses(self):
        path = self.state/'approved-queue-tasks.tsv'
        path.write_text(path.read_text().replace('ledger:', 'forged:', 1))
        with self.assertRaises(ValueError): self.produce()

    def test_forged_pinned_source_and_conflicting_retained_author_refuse(self):
        value = self.produce()
        path = self.state/'merge-assessments'/f'7-{H}.json'
        for mutate, diagnostic in [
            (lambda v: v['author_assessment']['source'].update(published_sha256='f'*64), 'hash differs'),
            (lambda v: v['author'].update(instance='another-author'), 'author identities')]:
            forged = copy.deepcopy(value); mutate(forged); path.write_text(json.dumps(forged))
            with self.assertRaisesRegex(ValueError, diagnostic): self.produce()
        path.write_text(json.dumps(value)); self.assertEqual(self.produce(), value)

    def test_post_plan_task_cannot_use_admission_as_packet_agreement(self):
        from merge_author import verify_agreement
        value = self.produce()
        p = producer.evidence_context(writer.provider(self.state), self.state)
        p.plan['slices'] = [dict(slice_id='QUEUE-NEW')]
        with self.assertRaisesRegex(ValueError, 'packet agreement'):
            verify_agreement(p, value['agreement'], 'QUEUE-NEW', self.pr)

    def test_pre_plan_no_packet_agreement_requires_actual_owner_admission(self):
        from merge_author import admission
        (self.state/'approved-queue-tasks.tsv').unlink()
        self.pr['created_at'] = '2026-11-10T00:00:00Z'
        value = self.write()
        self.assertEqual(value['agreement']['admission']['kind'], 'pre-plan')
        p = producer.evidence_context(writer.provider(self.state), self.state)
        with self.assertRaisesRegex(ValueError, 'owner admission'):
            admission(p, 'UNKNOWN', self.pr)

    def test_new_publications_refresh_but_later_claude_block_revokes(self):
        self.produce()
        self.comment(3, self.author['body']+'\nReassessed this same head.')
        self.claude=self.comment(4, self.claude['body']); self.collect()
        value=self.produce()
        self.assertEqual(value['author_assessment']['source']['comment_id'],3)
        self.assertEqual(value['independent_review']['comment_id'],4)
        self.comment(5, self.claude['body'].replace('review PASS','review CHANGES REQUESTED'),login='Khalid9814')
        with self.assertRaisesRegex(ValueError,'Claude PASS'):self.produce()

    def test_same_pr_head_new_comment_id_refreshes(self):
        self.produce()
        retained=self.state/'author-assessments'/f'7-{H}.json'
        previous=json.loads(retained.read_text())
        previous['source']['comment_id']=99
        previous['source']['published_url']=previous['source']['published_url'].rsplit('-',1)[0]+'-99'
        retained.write_text(json.dumps(previous))
        self.assertEqual(self.produce()['author_assessment']['source']['comment_id'],1)
        self.assertEqual(json.loads(retained.read_text())['source']['comment_id'],1)


class MergeRecordDelivery(unittest.TestCase):
    def setUp(self):
        self.tmp=__import__('tempfile').TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.state=Path(self.tmp.name);self.value=dict(head=H,pr=7,status='ready')
        self.comment=dict(id=91,body=json.dumps(self.value,sort_keys=True),
            html_url='https://github.com/Khalid9814/baloot-platform/issues/7#issuecomment-91',
            issue_url='https://api.github.com/repos/Khalid9814/baloot-platform/issues/7',
            user=dict(login='writer'),updated_at=STAMP)
        self.provider=type('Evidence',(),{'state':self.state,'published':lambda _self,ref:self.value})()

    def test_get_retries_only_transient_statuses_with_bounded_attempts(self):
        events=[writer.APIError(503,'temporarily unavailable'),writer.APIError(503,'temporarily unavailable'),
                ({'ok':True},{'etag':'"v1"'})]
        with patch.object(writer,'exchange',side_effect=events) as exchange,patch.object(writer.time,'sleep'):
            self.assertEqual(writer.api('issues/7/comments'),{'ok':True})
        self.assertEqual(exchange.call_count,3)
        with patch.object(writer,'exchange',side_effect=writer.APIError(404,'missing')),\
             patch.object(writer.time,'sleep') as sleep,self.assertRaises(writer.APIError):
            writer.api('issues/7/comments')
        sleep.assert_not_called()

    def test_accepted_post_with_lost_response_reconciles_after_delayed_visibility(self):
        posts=0;reads=0
        def api(path,method='GET',value=None,headers=None):
            nonlocal posts,reads
            if method=='POST':posts+=1;raise writer.APIError(503,'response lost after server accepted POST')
            reads+=1
            return [self.comment] if reads>=3 else []
        with patch.object(writer,'api',side_effect=api),patch.object(writer.time,'sleep'):
            ref=writer.publish(7,self.value,[],self.provider)
        self.assertEqual(posts,1);self.assertEqual(ref['comment_id'],91)
        raw=json.dumps(self.value,sort_keys=True)
        raw_sha=__import__('hashlib').sha256(raw.encode()).hexdigest()
        attempt=json.loads((self.state/'merge-record-attempts'/f'7-{H}-{raw_sha}.json').read_text())
        self.assertEqual(attempt['phase'],'observed')

    def test_uncertain_post_is_never_replayed_and_later_visibility_reconciles(self):
        posts=0;reads=0
        def api(path,method='GET',value=None,headers=None):
            nonlocal posts,reads
            if method=='POST':posts+=1;raise writer.APIError(503,'accepted response unavailable')
            reads+=1
            return [self.comment] if reads>=4 else []
        with patch.object(writer,'api',side_effect=api),patch.object(writer.time,'sleep'),\
             self.assertRaisesRegex(ValueError,'outcome uncertain'):
            writer.publish(7,self.value,[],self.provider)
        with patch.object(writer,'api',side_effect=api),patch.object(writer.time,'sleep'):
            writer.publish(7,self.value,[],self.provider)
        self.assertEqual(posts,1)

    def test_permanent_post_rejection_is_durable_and_not_retried(self):
        posts=0
        def api(path,method='GET',value=None,headers=None):
            nonlocal posts
            if method=='POST':posts+=1;raise writer.APIError(422,'validation failed')
            return []
        with patch.object(writer,'api',side_effect=api),self.assertRaises(writer.APIError):
            writer.publish(7,self.value,[],self.provider)
        with patch.object(writer,'api',side_effect=api),\
             self.assertRaisesRegex(ValueError,'definitively rejected'):
            writer.publish(7,self.value,[],self.provider)
        self.assertEqual(posts,1)

    def test_rate_limited_post_is_retried_by_a_later_invocation(self):
        posts=0
        def api(path,method='GET',value=None,headers=None):
            nonlocal posts
            if method=='POST':
                posts+=1
                if posts==1:raise writer.APIError(429,'secondary rate limit')
                return dict(self.comment,body=value['body'])
            return []
        with patch.object(writer,'api',side_effect=api),self.assertRaises(writer.APIError):
            writer.publish(7,self.value,[],self.provider)
        with patch.object(writer,'api',side_effect=api):
            writer.publish(7,self.value,[],self.provider)
        self.assertEqual(posts,2)

    def test_same_head_refresh_starts_new_generation_after_observation(self):
        comments=[];posts=0
        def api(path,method='GET',value=None,headers=None):
            nonlocal posts
            if method=='POST':
                posts+=1
                comment_id=90+posts
                row=dict(self.comment,body=value['body'],id=comment_id,
                         html_url=f'https://github.com/Khalid9814/baloot-platform/issues/7#issuecomment-{comment_id}')
                return row
            if path.startswith('issues/7/comments'):return list(comments)
            raise AssertionError(path)
        with patch.object(writer,'api',side_effect=api),patch.object(writer.time,'sleep'):
            writer.publish(7,self.value,comments,self.provider)
            self.value=dict(head=H,pr=7,status='refreshed')
            writer.publish(7,self.value,comments,self.provider)
        self.assertEqual(posts,2)
        attempts=list((self.state/'merge-record-attempts').glob(f'7-{H}-*.json'))
        self.assertEqual(len(attempts),2)
        self.assertTrue(all(json.loads(path.read_text())['phase']=='observed' for path in attempts))

    def test_secondary_rate_limit_403_is_retried_but_permission_403_is_permanent(self):
        for body,expected_posts in (('You have exceeded a secondary rate limit.',2),('Resource not accessible by integration',1)):
            with self.subTest(body=body):
                posts=0
                def api(path,method='GET',value=None,headers=None):
                    nonlocal posts
                    if method=='POST':
                        posts+=1
                        if posts==1:raise writer.APIError(403,body)
                        return dict(self.comment,body=value['body'])
                    return []
                with patch.object(writer,'api',side_effect=api),self.assertRaises(writer.APIError):
                    writer.publish(7,self.value,[],self.provider)
                with patch.object(writer,'api',side_effect=api):
                    if expected_posts==2:writer.publish(7,self.value,[],self.provider)
                    else:
                        with self.assertRaisesRegex(ValueError,'definitively rejected'):
                            writer.publish(7,self.value,[],self.provider)
                self.assertEqual(posts,expected_posts)
                for path in (self.state/'merge-record-attempts').glob('*.json'):path.unlink()

    def test_rate_limited_prior_generation_does_not_block_refreshed_record(self):
        comments=[];posts=0
        def api(path,method='GET',value=None,headers=None):
            nonlocal posts
            if method=='POST':
                posts+=1
                if posts==1:raise writer.APIError(429,'secondary rate limit')
                return dict(self.comment,body=value['body'],id=90+posts,
                            html_url=f'https://github.com/Khalid9814/baloot-platform/issues/7#issuecomment-{90+posts}')
            if path.startswith('issues/7/comments'):return list(comments)
            raise AssertionError(path)
        with patch.object(writer,'api',side_effect=api),patch.object(writer.time,'sleep'),\
             self.assertRaises(writer.APIError):
            writer.publish(7,self.value,comments,self.provider)
        self.value=dict(head=H,pr=7,status='refreshed')
        with patch.object(writer,'api',side_effect=api),patch.object(writer.time,'sleep'):
            writer.publish(7,self.value,comments,self.provider)
        self.assertEqual(posts,2)

    def test_unresolved_prior_generation_holds_new_same_head_record(self):
        posts=0
        def api(path,method='GET',value=None,headers=None):
            nonlocal posts
            if method=='POST':
                posts+=1
                raise writer.APIError(503,'accepted response visibility delayed')
            if path.startswith('issues/7/comments'):return []
            raise AssertionError(path)
        with patch.object(writer,'api',side_effect=api),patch.object(writer.time,'sleep'),\
             self.assertRaisesRegex(ValueError,'outcome uncertain'):
            writer.publish(7,self.value,[],self.provider)
        self.value=dict(head=H,pr=7,status='refreshed')
        with patch.object(writer,'api',side_effect=api),patch.object(writer.time,'sleep'),\
             self.assertRaisesRegex(ValueError,'prior merge-record POST remains uncertain'):
            writer.publish(7,self.value,[],self.provider)
        self.assertEqual(posts,1)

    def test_get_timeout_keeps_transient_classification(self):
        with patch.object(writer.subprocess,'run',side_effect=writer.subprocess.TimeoutExpired('gh',120)),\
             patch.object(writer.time,'sleep') as sleep,self.assertRaisesRegex(ValueError,'timed out'):
            writer.api('issues/7/comments')
        self.assertEqual(sleep.call_count,2)

    def test_pr_body_etag_race_refetches_and_preserves_concurrent_body(self):
        snapshots=[(dict(head=dict(sha=H),state='open',body='original'),'"v1"'),
                   (dict(head=dict(sha=H),state='open',body='original\nowner update'),'"v2"')]
        sent=[]
        def snapshot(pr):
            # Two pre-write reads, then the post-write verification read.
            if snapshots:return snapshots.pop(0)
            return dict(head=dict(sha=H),state='open',body=sent[-1][0]),'"v3"'
        def api(path,method='GET',value=None,headers=None):
            if method=='PATCH':
                sent.append((value['body'],headers['If-Match']))
                if len(sent)==1:raise writer.APIError(412,'body changed')
                return {}
            return dict(head=dict(sha=H),state='open',body=sent[-1][0])
        with patch.object(writer,'pull_snapshot',side_effect=snapshot),patch.object(writer,'api',side_effect=api):
            writer.publish_body(7,H,'MERGE_RECORD: https://example.test 123',self.state)
        self.assertEqual([row[1] for row in sent],['"v1"','"v2"'])
        self.assertIn('owner update',sent[1][0])

    def test_patch_that_github_ignored_is_retried_then_refused(self):
        # GitHub may ignore If-Match: a PATCH can return 200 while the stored
        # body lacks the record. Publication must not report success.
        sent=[]
        def api(path,method='GET',value=None,headers=None):
            if method=='PATCH':sent.append(value['body']);return {}
            raise AssertionError(path)
        stale=(dict(head=dict(sha=H),state='open',body='owner text'),'"v1"')
        with patch.object(writer,'pull_snapshot',return_value=stale),patch.object(writer,'api',side_effect=api),\
             self.assertRaisesRegex(ValueError,'lost the merge record'):
            writer.publish_body(7,H,'MERGE_RECORD: https://example.test 123',self.state)
        self.assertEqual(len(sent),3)

    def test_shadow_refusal_before_dispatch_is_deferred_not_uncertain(self):
        # A refusal before anything is sent must not hold the record forever.
        with patch.dict(os.environ,BALOOT2_SHADOW='1'),patch.object(writer,'comments_for',return_value=[]),\
             self.assertRaisesRegex(ValueError,'refuses remote mutation'):
            writer.publish(7,self.value,[],self.provider)
        rows=[__import__('json').loads(p.read_text()) for p in Path(self.state).rglob('7-*.json')]
        self.assertTrue(rows)
        self.assertEqual({row['phase'] for row in rows},{'deferred'})

    def test_head_change_blocks_body_patch(self):
        with patch.object(writer,'pull_snapshot',return_value=(dict(head=dict(sha='c'*40),state='open',body=''),'"v1"')),\
             patch.object(writer,'api') as api,self.assertRaisesRegex(ValueError,'head changed'):
            writer.publish_body(7,H,'MERGE_RECORD: ref sha',self.state)
        api.assert_not_called()


class ProducerCLI(unittest.TestCase):
    setUp=runtime.RuntimeMerge.setUp
    git=runtime.RuntimeMerge.git
    publish_comment=runtime.RuntimeMerge.publish_comment
    reference=runtime.RuntimeMerge.reference

    def publish(self):
        runtime.RuntimeMerge.publish(self)
        fixture=registry_fixture.QueueRegistry();fixture.setUp()
        self.addCleanup(fixture.doCleanups);fixture.add()
        for path in fixture.state.iterdir():
            if path.is_file():shutil.copy2(path,self.state/path.name)
        tasks=self.root/'tasks';tasks.mkdir()
        (tasks/'claude-ledger.md').write_text(fixture.ledger)
        (tasks/'owner-answers.chain.tsv').write_text(fixture.chain)
        registry_fixture.CHAIN.record_checkpoint(tasks/'owner-answers.chain.tsv.checkpoint.json',
            registry_fixture.CHAIN.inventory(fixture.ledger,fixture.plan)[-1][3],'chat:offline-author-cli-fixture')
        self.env['PILOT_EVIDENCE_TASKS']=str(tasks)
        self.pr.update(title='fix (QUEUE-NEW)',body='Actual author and reviewer evidence below.')
        self.comments={}
        for cid,body in [(18,f'Codex autopilot pre-review (APPROVE) on head `{self.head}`:\nVERDICT: APPROVE\nI checked scope, errors, safety and tests.'),
                         (19,f'## Blocking findings\nnone\n\nALL-FINDINGS-LISTED\n\n## Repair guidance\nnone\n\nClaude review PASS at head {self.head}')]:
            url=f'https://github.com/Khalid9814/baloot-platform/pull/7#issuecomment-{cid}'
            self.comments[url]=dict(id=cid,body=body,html_url=url,
                issue_url='https://api.github.com/repos/Khalid9814/baloot-platform/issues/7',
                created_at=STAMP,updated_at=STAMP,user=dict(login='fixture'))
        review=self.comments[url]
        from sup.tests import review_fixture
        review_fixture.install(self.state,review,7,self.head,list(self.comments.values()),metadata=self.pr,
                               context='CI (pull_request) / quality')
        self.data['head_comments']=[]
        (self.state/'sup-reviewed').write_text(f'7 {self.head} patch {url} 19 {STAMP}\n')
        self.data['comments']=self.comments
        (self.root/'data.json').write_text(json.dumps(self.data))
        gh=self.bin/'gh'
        gh.write_text(gh.read_text().replace('elif "/check-runs?" in path:pass',
            'elif "/statuses?" in path:pass\nelif "/check-runs?" in path:pass'))

    def cli(self):
        return subprocess.run([sys.executable,str(Path(writer.__file__)), '--produce','--dry-run',
            '--state',str(self.state),'--repo',str(self.repo),'--pr','7','--head',self.head],
            env=self.env,capture_output=True,text=True)

    def test_real_cli_producer_writer_completion_accepts_original_comments(self):
        before=(self.root/'data.json').read_bytes()
        result=self.cli()
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn('Completion.merge_ready) PASS; GitHub writes: 0',result.stdout)
        self.assertEqual((self.root/'data.json').read_bytes(),before)

    def test_real_cli_missing_author_refuses_without_publication(self):
        self.comments.pop(next(iter(self.comments)))
        (self.root/'data.json').write_text(json.dumps(self.data))
        before=(self.root/'data.json').read_bytes()
        result=self.cli()
        self.assertNotEqual(result.returncode,0)
        self.assertIn('author pre-review',result.stderr)
        self.assertEqual((self.root/'data.json').read_bytes(),before)


if __name__ == '__main__': unittest.main()
