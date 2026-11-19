"""Round 2 boundary regressions. All writes, Git graphs and commands use fixtures."""
import fcntl; from sup.checks.baloot_source import read_baloot
import importlib.util
import json
import multiprocessing
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SUP=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SUP))
import merge_slot
from owner_requests import Requests,publish_question
from plan_evidence import Provider
from plan_locks import Locks
from health_invariants import plan_alerts
from sup.tests.test_enforce_0d import row
from sup.tests.test_enforce_fix1_evidence import comment,H,URL,STAMP
from sup.tests import test_enforce_fix1_runtime as runtime


def module(name):
    spec=importlib.util.spec_from_file_location(name.replace('-','_'),SUP/(name+'.py'))
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m


def request_publisher(state,pipe):
    r=row(7,owner_merge=True)
    def publish(request):
        pipe.send('reserved-before-publication');pipe.recv()
        # The real durable writer and a fixture wake executable run while locked.
        publish_question(Path(state).parent/'outbox','question for exact head', 'key',
                         [sys.executable,'-c','import sys;print(sys.argv[1])'])
        pipe.send('published')
    Requests(state,100000).reserve(r,'MERGE-APPROVAL',[r],publish=publish)


def locked_put_script():
    """Execute the actual final lifecycle check, durable intent and SHA-bound PUT."""
    source=read_baloot(SUP.parent/'baloot.sh')
    start=source.index('  if (\n    flock -x 7',source.index('# Final guard refreshes'))
    end=source.index('; then',source.index('  ) 7>"$S/.claimlock.mutex"',start))+len('; then')
    fstart=source.index('slot_merge_intent() {')
    fend=source.index('\n}',fstart)+2
    setup='W="$1"; S="$W/state"; D="$2"; pr=8; R=fixture; GATE_SHA='+H+'; gh() { echo PUT; }; '
    return source[fstart:fend]+'\n'+setup+source[start:end]+'\n  :\nelse exit 1; fi\n'


def final_guard(state,pipe,stale):
    pipe.send('guard-waiting')
    with (Path(state).parent/'.baloot.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        if not (Path(state).parent/'outbox').exists():pipe.send('BUG unpublished request')
        r=row(7,owner_merge=True,green=not stale)
        with patch.object(merge_slot,'collect',return_value=[r,row(8)]),patch.object(merge_slot,'ruleset_execution',return_value=None),patch.object(merge_slot.time,'time',return_value=100001):
            rc=merge_slot.main(['guard','--pr','8','--state',str(state)])
        pipe.send(('guard',rc))
        if rc==0:
            # Only the external GitHub transport is a fixture. The real
            # lifecycle mutex/check and durable merge intent are executed.
            p=subprocess.run(['bash','-c',locked_put_script(),'_',str(Path(state).parent),str(SUP.parent)],capture_output=True,text=True,check=True,timeout=10)
            intent=json.loads((Path(state)/'slot-merge-intent-8.json').read_text())
            if intent!={'pr':8,'head':H}:raise AssertionError('actual merge intent missing or mismatched')
            pipe.send(('PUT',(Path(state).parent/'merge-response.json').read_text().strip()))


class Publication(unittest.TestCase):
    def test_publication_and_reservation_precede_final_guard_and_put(self):
        for stale in (False,True):
            with self.subTest(stale=stale),tempfile.TemporaryDirectory() as d:
                state=Path(d)/'state';ctx=multiprocessing.get_context('spawn')
                p1,c1=ctx.Pipe();p2,c2=ctx.Pipe()
                writer=ctx.Process(target=request_publisher,args=(state,c1))
                merger=ctx.Process(target=final_guard,args=(state,c2,stale))
                try:
                    writer.start();self.assertTrue(p1.poll(10));self.assertEqual(p1.recv(),'reserved-before-publication')
                    merger.start();self.assertTrue(p2.poll(10));self.assertEqual(p2.recv(),'guard-waiting')
                    self.assertFalse(p2.poll(.3),'guard entered between reserve and publish')
                    p1.send('continue');self.assertTrue(p1.poll(10));self.assertEqual(p1.recv(),'published')
                    self.assertTrue(p2.poll(10));self.assertEqual(p2.recv(),('guard',0 if stale else 13))
                    if stale:
                        self.assertTrue(p2.poll(10),'merge child failed or did not reach the SHA-bound PUT')
                        self.assertEqual(p2.recv(),('PUT','PUT'))
                    writer.join(10);merger.join(10)
                    self.assertEqual((writer.exitcode,merger.exitcode),(0,0))
                    self.assertIn('question',(Path(d)/'outbox').read_text())
                finally:
                    for proc in (writer,merger):
                        if proc.pid and proc.is_alive():proc.terminate();proc.join()
                    for pipe in (p1,c1,p2,c2):pipe.close()

    def test_late_central_stop_prevents_actual_locked_put(self):
        from pr_lifecycle import transact
        with tempfile.TemporaryDirectory() as d:
            state=Path(d)/'state';state.mkdir()
            # Simulate a stop arriving after long readiness/order collection.
            transact(state,8,'stop')
            result=subprocess.run(['bash','-c',locked_put_script(),'_',d,str(SUP.parent)],capture_output=True,text=True,timeout=10)
            self.assertNotEqual(result.returncode,0)
            self.assertEqual((Path(d)/'merge-response.json').read_text(),'')
            self.assertFalse((state/'slot-merge-intent-8.json').exists())
            self.assertIn('owner disposition required',(Path(d)/'merge.err').read_text())

    def test_scan_outside_lock_and_target_revalidated_before_publication(self):
        with tempfile.TemporaryDirectory() as d:
            q=Requests(Path(d)/'state',100000);r=row(7,owner_merge=True)
            def scan():
                with (Path(d)/'.baloot.lock').open('a') as lock:
                    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                return [r],None
            with self.assertRaisesRegex(ValueError,'not ready'):
                q.reserve(r,'MERGE-APPROVAL',[r],recollect=scan,
                          revalidate=lambda:dict(r,green=False),publish=lambda _:self.fail('published unready request'))
            self.assertFalse(q.path.exists())

    def test_failed_publication_without_durable_intent_releases_for_retry(self):
        with tempfile.TemporaryDirectory() as d:
            q=Requests(Path(d)/'state',100000);r=row(7,owner_merge=True)
            with self.assertRaises(OSError):
                q.reserve(r,'MERGE-APPROVAL',[r],publish=lambda request:publish_question(
                    Path(d)/'missing'/'outbox','question','key',[sys.executable]))
            self.assertIsNone(q.decision([r])['pause'])
            q.reserve(r,'MERGE-APPROVAL',[r])

    def test_local_request_epoch_change_refuses_stale_scan(self):
        with tempfile.TemporaryDirectory() as d:
            q=Requests(Path(d)/'state',100000);r=row(7,owner_merge=True)
            def scan():
                other=row(8,owner_merge=True)
                q._reserve(other,'MERGE-APPROVAL',[other])
                return [r],None
            with self.assertRaisesRegex(ValueError,'state changed'):
                q.reserve(r,'MERGE-APPROVAL',[r],recollect=scan,publish=lambda _:self.fail('stale publication'))
            self.assertEqual(q.load()['active']['pr'],8)

    def test_github_request_never_needs_full_readiness_scan(self):
        with tempfile.TemporaryDirectory() as d:
            q=Requests(Path(d)/'state',100000);q.root.mkdir()
            (q.root/'owner-approved-github-9').write_text('approval')
            def target(repo,state,n=None,early_ask=False):
                if n is None:self.fail('full PR scan used for github question')
                if n==7:self.assertTrue(early_ask,'requested draft must use the early exact-diff path')
                if n==9:raise ValueError('unrelated API error')
                return [row(n,github=True)]
            with patch.object(merge_slot,'collect',side_effect=target):
                rows=merge_slot.request_rows('fixture',q.root,7,q)
            self.assertEqual([r['number'] for r in rows],[7,9])
            self.assertTrue(rows[1]['collection_error'])

    def test_slot_busy_is_bounded_and_logged(self):
        with tempfile.TemporaryDirectory() as d:
            q=Requests(Path(d)/'state',100000);r=row(7,owner_merge=True)
            with (Path(d)/'.baloot.lock').open('a') as lock:
                fcntl.flock(lock,fcntl.LOCK_EX)
                with patch('owner_requests.time.monotonic',side_effect=[0,3]),self.assertRaisesRegex(ValueError,'slot busy'):
                    q.reserve(r,'MERGE-APPROVAL',[r])

    def test_github_question_head_diff_and_main_remain_bound(self):
        for changed in ('initial-diff','final-diff','main'):
            with self.subTest(changed=changed),tempfile.TemporaryDirectory() as d:
                state=Path(d)/'state';state.mkdir();question=Path(d)/'question';question.write_text('exact question')
                r=row(7,github=True,diff='b'*64)
                fresh=dict(r,diff='c'*64) if changed=='final-diff' else r
                args=['reserve','--state',str(state),'--pr','7','--head',H,'--diff',('c' if changed=='initial-diff' else 'b')*64,
                      '--base',H,'--outbox',d+'/outbox','--question-file',str(question),'--asked-marker',d+'/asked','--wake','fixture-wake']
                with patch.object(merge_slot,'request_rows',return_value=[r]),patch.object(merge_slot,'collect',return_value=[fresh]),patch.object(merge_slot,'ruleset_execution',return_value=None),patch.object(merge_slot,'git',return_value='d'*40 if changed=='main' else H):
                    self.assertEqual(merge_slot.main(args),1)
                self.assertFalse((Path(d)/'outbox').exists())
                self.assertFalse((Path(d)/'asked').exists())

    def test_github_watchdog_step_runs_even_when_owner_scan_fails(self):
        lines=(SUP.parent/'watchdog.sh').read_text().splitlines()
        # F226: execute the current independent service submissions.
        text='\n'.join(lines)
        calls=text[text.index('submit() {'):text.index('exit 0',text.index('submit() {'))]
        with tempfile.TemporaryDirectory() as d:
            # Execute the actual two watchdog dispatch lines; fixture timeout
            # simulates the first command failing and records the second.
            script='A="$1"; timeout() { echo "$*" >> "$A/calls"; case "$*" in *owner-ask.py*) return 1;; esac; }; '+calls
            p=subprocess.run(['bash','-c',script,'_',d],capture_output=True,text=True)
            self.assertEqual(p.returncode,0,p.stderr)
            self.assertIn('github-ask.sh',(Path(d)/'calls').read_text())


class Reviews(unittest.TestCase):
    def setUp(self):
        from sup.tests import review_fixture
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.state=Path(self.tmp.name);self.review_fixture=review_fixture

    def test_edited_old_pass_cannot_override_newer_changes(self):
        old=comment();old['updated_at']='2026-11-11T00:03:00Z'
        newer=dict(comment(),id=9,html_url=URL.replace('-8','-9'),created_at='2026-11-11T00:01:00Z',
                   updated_at='2026-11-11T00:01:00Z',body='Claude review CHANGES REQUESTED at head '+H)
        record=f'7 {H} pid {URL} 8 '+old['updated_at']
        self.assertEqual(merge_slot.review_verdict([newer,old],H,7)[0],'CHANGES')
        self.assertFalse(merge_slot.review_pass('',7,H,[old,newer],record))
        newest=dict(newer,id=10,html_url=URL.replace('-8','-10'),created_at='2026-11-11T00:04:00Z',
                    updated_at='2026-11-11T00:04:00Z',body='Claude review PASS at head '+H)
        api=self.review_fixture.install(self.state,newest,7,H,[old,newer,newest])
        self.assertTrue(merge_slot.review_pass(self.state,7,H,[old,newer,newest],
                        f"7 {H} pid {newest['html_url']} 10 {newest['updated_at']}",api=api))

    def test_legacy_records_expire_and_six_column_remark_detects_edits(self):
        c=comment();self.assertFalse(merge_slot.review_pass('',7,H,[c],f'7 {H} pid'))
        api=self.review_fixture.install(self.state,c,7,H)
        record=f'7 {H} pid {URL} 8 {STAMP}'
        self.assertTrue(merge_slot.review_pass(self.state,7,H,[c],record,api=api))
        c['updated_at']='2026-11-11T00:01:00Z'
        self.assertFalse(merge_slot.review_pass(self.state,7,H,[c],record,api=api))


class Collection(unittest.TestCase):
    def candidate(self,n=1,files=None):
        return dict(number=n,title='fix (S)',headRefOid=H,headRefName='topic',
                    labels=[dict(name='autopilot:prepared')],files=files or [dict(path='a.txt')])

    def target(self, n):
        # G009: ordering hydrates canonical repository/base/branch/head metadata.
        repo = dict(full_name=merge_slot.REPO)
        return dict(number=n, state='open', base=dict(ref='main', sha='b'*40, repo=repo),
                    head=dict(ref='topic', sha=H, repo=repo))

    def test_100_file_candidate_fetches_all_pages(self):
        p=self.candidate(files=[dict(path=f'a{i}') for i in range(100)])
        paths=[[dict(filename=f'a{i}') for i in range(100)], [dict(filename='.github/workflows/ci.yml')]]
        def run(args):
            if args[:3]==['gh','pr','list']:return json.dumps([p])
            if args[-1].endswith('/pulls/1'):return json.dumps(self.target(1))
            if '/files?' in ' '.join(args):
                self.assertIn('--paginate',args);self.assertIn('--slurp',args);return json.dumps(paths)
            if '/comments?' in ' '.join(args):return json.dumps([[]])
            if 'rules/branches/main' in ' '.join(args):return '["quality"]'
            return 'quality\tcompleted\tsuccess\n'
        with patch.object(merge_slot,'run',side_effect=run),patch.object(merge_slot,'git',side_effect=lambda *args:H if 'rev-parse' in args else ''),patch.object(merge_slot.subprocess,'run',return_value=subprocess.CompletedProcess([],0)),patch.object(merge_slot,'github_approval',return_value=False):
            r=merge_slot.collect('fixture',Path(tempfile.gettempdir())/'sol-enforce2-no-state')[0]
        self.assertTrue(r['github']);self.assertNotIn('collection_error',r)

    def test_bad_file_page_refuses_only_that_pr(self):
        def run(args):
            if args[:3]==['gh','pr','list']:return json.dumps([self.candidate(1,[dict(path='a')]*100),self.candidate(2)])
            if args[-1].endswith(('/pulls/1','/pulls/2')):return json.dumps(self.target(int(args[-1].rsplit('/',1)[1])))
            if '/files?' in ' '.join(args):raise ValueError('file API failed')
            return '["quality"]'
        with patch.object(merge_slot,'run',side_effect=run):rows=merge_slot.collect('fixture',Path(tempfile.gettempdir())/'sol-enforce2-no-state')
        self.assertTrue(rows[0]['held']);self.assertFalse(merge_slot.ready(rows[0]))
        self.assertEqual([r['number'] for r in merge_slot.ordered(rows)],[2])

    def test_200_pr_list_uses_paginated_rest_inventory(self):
        p=self.candidate();api=dict(number=201,title='fix',head=dict(sha=H,ref='topic'),labels=[],state='open')
        with patch.object(merge_slot,'run',side_effect=[json.dumps([p]*200),'["quality"]']),patch.object(merge_slot,'pages',side_effect=lambda endpoint:[api] if endpoint.startswith('pulls?') else [dict(filename='a.txt')]):
            rows=merge_slot.collect('fixture',Path(tempfile.gettempdir())/'sol-enforce2-no-state')
        self.assertEqual([r['number'] for r in rows],[201])


class OwnerBinding(unittest.TestCase):
    def test_other_items_valid_merge_approval_does_not_close_this_item(self):
        p=Provider.__new__(Provider)
        p.plan=dict(slices=[dict(slice_id='OWN-MERGE-A',kind='OWNER',dependency_kinds={'A-PR':'READY_FOR_OWNER_MERGE'}),dict(slice_id='A-PR',kind='PR',pr=7)])
        p.owner=type('Owner',(),{'block':lambda *args:' pr=#7 head='+H+' Question: approve', 'exact':lambda *args:True})()
        p.first_parent=lambda sha:True
        pr=dict(number=7,title='fix (B)',body='(B)',head=dict(sha=H,ref='impl-b'),merged_at=STAMP,merge_commit_sha='b'*40)
        p.pr=lambda n:pr
        self.assertFalse(p.owner_merge_gate('OWN-MERGE-A',dict(evidence_url='fixture',evidence_sha256='c'*64)))
        pr.update(title='fix (A-PR)',body='(A-PR)')
        self.assertTrue(p.owner_merge_gate('OWN-MERGE-A',dict(evidence_url='fixture',evidence_sha256='c'*64)))
        p.plan['slices'][1]['pr']=9
        self.assertFalse(p.owner_merge_gate('OWN-MERGE-A',dict(evidence_url='fixture',evidence_sha256='c'*64)))


class ReminderDelivery(unittest.TestCase):
    def reminder_fixture(self,root):
        locks=Locks(root/'locks',100000,[],lambda n:'BLOCKED',lambda sid:True)
        locks.acquire('S',['module']);locks.bind('S',7);locks.now+=86401;locks.recover()
        reminder=next(locks.root.glob('*.reminder'))
        import hashlib
        token='PILOT-LOCK-REMINDER:'+hashlib.sha256(reminder.read_bytes()).hexdigest()
        return locks,reminder,reminder.with_suffix('.published'),token

    def cli(self,consumer,locks,state,pages_fn=None,run_fn=None,wake_fn=None):
        with patch.object(consumer,'pages',side_effect=pages_fn or (lambda endpoint:[])), \
             patch.object(consumer,'run',side_effect=run_fn or (lambda args:'https://github.com/fixture/comment-1')), \
             patch.object(consumer.subprocess,'run',side_effect=wake_fn or (lambda args,**kw:subprocess.CompletedProcess(args,0))), \
             patch.object(sys,'argv',['plan-reminders.py','--locks',str(locks.root),'--state',str(state)]):
            return consumer.main()

    def test_outbox_alone_is_queued_not_delivered(self):
        consumer=module('plan-reminders')
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);locks,reminder,receipt,token=self.reminder_fixture(root);observed=root/'observed.jsonl'
            def fake_gh(args):
                with observed.open('a') as log:log.write(receipt.read_text())
                raise subprocess.CalledProcessError(1,args)
            self.assertEqual(self.cli(consumer,locks,root/'state',run_fn=fake_gh),1)
            seen=[json.loads(line) for line in observed.read_text().splitlines()]
            self.assertEqual(seen[0]['delivery_status'],'queued')
            self.assertEqual(json.loads(receipt.read_text())['delivery_status'],'failed')
            self.assertTrue((root/'state'/'enforcement-lock-alert.json').exists())

    def test_comment_delivery_survives_wake_failure(self):
        consumer=module('plan-reminders')
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);locks,reminder,receipt,token=self.reminder_fixture(root);posts=[];wakes=[]
            def post(args):posts.append(args);return 'https://github.com/fixture/comment-1'
            def wake_fail(args,**kw):wakes.append(args);raise subprocess.CalledProcessError(1,args)
            self.assertEqual(self.cli(consumer,locks,root/'state',run_fn=post,wake_fn=wake_fail),1)
            first=json.loads(receipt.read_text())
            self.assertEqual(first['delivery_status'],'delivered');self.assertFalse(first['woken'])
            self.assertEqual(self.cli(consumer,locks,root/'state',pages_fn=lambda endpoint:self.fail('duplicate lookup'),run_fn=post,wake_fn=lambda args,**kw:wakes.append(args)),0)
            self.assertEqual(len(posts),1);self.assertEqual(len(wakes),2)

    def test_failed_post_is_recorded_and_reconciled(self):
        consumer=module('plan-reminders')
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);locks,reminder,receipt,token=self.reminder_fixture(root);observed=root/'observed.jsonl'
            receipt.write_text(json.dumps(dict(token=token,url='https://github.com/fixture/prior',woken=False,delivery_status='failed'))+'\n')
            def fail_post(args):
                with observed.open('a') as log:log.write(receipt.read_text())
                raise subprocess.CalledProcessError(1,args)
            self.assertEqual(self.cli(consumer,locks,root/'state',run_fn=fail_post),1)
            with observed.open('a') as log:log.write(receipt.read_text())
            seen=[json.loads(line)['delivery_status'] for line in observed.read_text().splitlines()]
            self.assertEqual(seen,['queued','failed'])
            failed=json.loads(receipt.read_text());self.assertEqual(failed['delivery_status'],'failed')
            self.assertEqual(failed['url'],'https://github.com/fixture/prior')
            self.assertEqual(self.cli(consumer,locks,root/'state',pages_fn=lambda endpoint:[dict(body=token,html_url='https://github.com/fixture/comment-2')]),0)
            final=json.loads(receipt.read_text());self.assertEqual(final['delivery_status'],'delivered')
            self.assertEqual(final['url'],'https://github.com/fixture/comment-2')

    def test_failed_post_reconciles_exact_token_before_retry(self):
        consumer=module('plan-reminders')
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);locks,reminder,receipt,token=self.reminder_fixture(root);observed=root/'observed.jsonl';posts=[]
            def ambiguous_post(args):
                posts.append(args)
                with observed.open('a') as log:log.write(receipt.read_text())
                raise subprocess.CalledProcessError(1,args)
            self.assertEqual(self.cli(consumer,locks,root/'state',run_fn=ambiguous_post),1)
            comments=[dict(body='already visible '+token,html_url='https://github.com/fixture/comment-3')]
            self.assertEqual(self.cli(consumer,locks,root/'state',pages_fn=lambda endpoint:comments,run_fn=lambda args:posts.append(args)),0)
            self.assertEqual(len(posts),1)
            self.assertEqual(json.loads(receipt.read_text())['url'],'https://github.com/fixture/comment-3')

    def test_legacy_url_receipt_is_delivered(self):
        consumer=module('plan-reminders')
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);locks,reminder,receipt,token=self.reminder_fixture(root)
            receipt.write_text(json.dumps(dict(token=token,url='https://github.com/fixture/legacy',woken=False))+'\n')
            posts=[]
            self.assertEqual(self.cli(consumer,locks,root/'state',run_fn=lambda args:posts.append(args)),0)
            self.assertEqual(posts,[])
            saved=json.loads(receipt.read_text());self.assertEqual(saved['delivery_status'],'delivered')
            self.assertEqual(saved['url'],'https://github.com/fixture/legacy')

    def test_old_receipt_cannot_satisfy_changed_reminder(self):
        consumer=module('plan-reminders')
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);locks,reminder,receipt,old_token=self.reminder_fixture(root)
            receipt.write_text(json.dumps(dict(token=old_token,url='https://github.com/fixture/old',woken=True,delivery_status='delivered'))+'\n')
            reminder.write_bytes(reminder.read_bytes()+b' ')
            import hashlib
            new_token='PILOT-LOCK-REMINDER:'+hashlib.sha256(reminder.read_bytes()).hexdigest();observed=[]
            def post(args):observed.append(json.loads(receipt.read_text()));return 'https://github.com/fixture/new'
            self.assertEqual(self.cli(consumer,locks,root/'state',run_fn=post),0)
            self.assertEqual(len(observed),1);self.assertEqual(observed[0]['token'],new_token)
            self.assertEqual(observed[0]['delivery_status'],'queued')
            self.assertEqual(json.loads(receipt.read_text())['token'],new_token)

    def test_lookup_failure_is_recorded_and_main_alerts(self):
        consumer=module('plan-reminders')
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);locks,reminder,receipt,token=self.reminder_fixture(root)
            def broken_lookup(endpoint):raise OSError('comment lookup failed')
            self.assertEqual(self.cli(consumer,locks,root/'state',pages_fn=broken_lookup),1)
            self.assertEqual(json.loads(receipt.read_text())['delivery_status'],'failed')
            self.assertIn('comment lookup failed',(root/'state'/'enforcement-lock-alert.json').read_text())

    def test_failed_receipt_write_preserves_original_exception_and_prior_url(self):
        consumer=module('plan-reminders')
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);locks,reminder,receipt,token=self.reminder_fixture(root)
            receipt.write_text(json.dumps(dict(token=token,url='https://github.com/fixture/prior',woken=False,delivery_status='failed'))+'\n')
            original=ValueError('lookup original')
            real_write=Path.write_text
            def fail_failed_receipt(path,data,*args,**kwargs):
                if path==receipt and json.loads(data).get('delivery_status')=='failed':raise OSError('receipt disk failure')
                return real_write(path,data,*args,**kwargs)
            with patch.object(consumer,'pages',side_effect=original),patch.object(Path,'write_text',fail_failed_receipt):
                with self.assertRaises(ValueError) as caught:consumer.deliver(locks.root,root/'state')
            self.assertIs(caught.exception,original)
            self.assertEqual(json.loads(receipt.read_text())['url'],'https://github.com/fixture/prior')
    def test_real_lock_writer_to_watchdog_consumer_posts_and_wakes_once(self):
        consumer=module('plan-reminders')
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);locks=Locks(root/'locks',100000,[],lambda n:'BLOCKED',lambda sid:True)
            locks.waiters={'module':['S','FROZEN']};locks.acquire('S',['module']);locks.bind('S',7)
            locks.now+=86401;locks.recover()
            bodies=[];wakes=[]
            def post(args):
                bodies.append(Path(args[-1]).read_text());return 'https://github.com/fixture/comment-1'
            with patch.object(consumer,'pages',return_value=[]),patch.object(consumer,'run',side_effect=post),patch.object(consumer.subprocess,'run',side_effect=lambda args,**kw:wakes.append(args)):
                consumer.deliver(locks.root,root/'state');consumer.deliver(locks.root,root/'state')
                self.assertEqual(len(bodies),1);self.assertEqual(len(wakes),1)
                self.assertIn('FROZEN',bodies[0]);self.assertIn('FROZEN',wakes[0][-1])
                self.assertTrue(locks.path('module').exists())
                self.assertIn('enforcement-blocked-locks',plan_alerts(root/'state',root/'no-plan'))
                locks.decision=lambda row:True;locks.recover();consumer.deliver(locks.root,root/'state')
                self.assertNotIn('enforcement-blocked-locks',plan_alerts(root/'state',root/'no-plan'))

    def test_post_success_before_receipt_is_deduplicated_on_retry(self):
        consumer=module('plan-reminders')
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);locks=Locks(root/'locks',100000,[],lambda n:'BLOCKED',lambda sid:True)
            locks.acquire('S',['module']);locks.bind('S',7);locks.now+=86401;locks.recover()
            reminder=next(locks.root.glob('*.reminder'))
            import hashlib
            token='PILOT-LOCK-REMINDER:'+hashlib.sha256(reminder.read_bytes()).hexdigest()
            with patch.object(consumer,'pages',return_value=[dict(body=token,html_url='posted')]),patch.object(consumer,'run') as post,patch.object(consumer.subprocess,'run') as wake:
                consumer.deliver(locks.root,root/'state');post.assert_not_called();wake.assert_called_once()


class Lifecycle(unittest.TestCase):
    def test_intentional_uninstall_is_explicit_and_reinstall_restores_loss_refusal(self):
        import enforce_plan
        admin=module('enforcement-admin')
        with tempfile.TemporaryDirectory() as d:
            plan=Path(d)/'plan';state=Path(d)/'state';plan.write_text('{"slices":[],"execution_policy":{}}')
            enforce_plan.load(plan,state)
            with self.assertRaisesRegex(ValueError,'move installed plan'):admin.apply('uninstall-plan',state,d,'supervisor intentional uninstall',plan=plan)
            plan.unlink();admin.apply('uninstall-plan',state,d,'supervisor intentional uninstall',plan=plan)
            self.assertIsNone(enforce_plan.load(plan,state));self.assertEqual(plan_alerts(state,plan)['enforcement-plan'][0],'WARN')
            plan.write_text('{"slices":[],"execution_policy":{}}');enforce_plan.load(plan,state);plan.unlink()
            with self.assertRaisesRegex(ValueError,'LOST_INSTALLED_PLAN'):enforce_plan.load(plan,state)


class RuntimeFix2(unittest.TestCase):
    # Reuse the temporary Git/network fixture without rerunning inherited tests.
    setUp=runtime.RuntimeMerge.setUp
    git=runtime.RuntimeMerge.git
    publish_comment=runtime.RuntimeMerge.publish_comment
    reference=runtime.RuntimeMerge.reference
    publish=runtime.RuntimeMerge.publish
    gate_then_fake_put=runtime.RuntimeMerge.gate_then_fake_put
    def test_default_staged_and_explicit_enforce_requires_record(self):
        (self.state/'enforce-merge-record').unlink()
        self.pr['body']='(S)';(self.root/'data.json').write_text(json.dumps(self.data))
        p=self.gate_then_fake_put();self.assertNotEqual(p.returncode,0,p.stderr)
        self.assertIn('declaration',p.stderr);self.assertFalse((self.root/'put').exists())
        self.assertEqual(plan_alerts(self.state,self.root/'missing')['enforcement-merge-record'][0],'CRIT')
        (self.root/'put').unlink(missing_ok=True)
        (self.state/'enforce-merge-record').write_text('enforce\n')
        p=self.gate_then_fake_put();self.assertNotEqual(p.returncode,0);self.assertFalse((self.root/'put').exists())
        (self.state/'enforce-merge-record').write_text('staged\n')
        p=self.gate_then_fake_put();self.assertNotEqual(p.returncode,0,p.stderr)
        self.assertIn('downgrade',p.stderr);self.assertFalse((self.root/'put').exists())
        self.assertEqual(plan_alerts(self.state,self.root/'missing')['enforcement-merge-record'][0],'CRIT')

    def test_staged_completion_keeps_candidate_and_lost_plan_gates(self):
        (self.state/'enforce-merge-record').write_text('staged\n')
        self.git('checkout','-q','topic');(self.repo/'AGENTS.md').write_text('reserved\n')
        self.git('add','AGENTS.md');self.git('commit','-qm','reserved')
        self.pr['head']['sha']=self.git('rev-parse','HEAD').strip()
        self.git('push','-q','origin','HEAD:refs/pull/7/head');(self.root/'data.json').write_text(json.dumps(self.data))
        p=self.gate_then_fake_put();self.assertNotEqual(p.returncode,0);self.assertFalse((self.root/'put').exists())
        runtime.RuntimeMerge.test_lost_installed_plan_refuses_put(self)

    def test_legacy_marker_reseed_owner_ack_clear_then_future_movement_alert(self):
        admin=module('enforcement-admin')
        (self.state/'merge-observed-main').write_text('f'*40)
        (self.state/'enforcement-outside-merges.json').write_text('{"main":"legacy","commits":["legacy"]}')
        def observe():
            p=subprocess.run([sys.executable,str(SUP/'merge_enforcement.py'),'observe','--repo',str(self.repo),'--state',str(self.state),'--plan',str(self.root/'missing')],env=self.env,capture_output=True,text=True)
            self.assertEqual(p.returncode,0,p.stderr)
        observe();self.assertFalse((self.state/'enforcement-outside-merges.json').exists())
        self.git('checkout','-q','main');(self.repo/'a.txt').write_text('owner approved merge\n')
        self.git('commit','-qam','owner');self.git('push','-q','origin','main');observe()
        self.assertEqual(plan_alerts(self.state,self.root/'missing')['enforcement-outside-merges'][0],'CRIT')
        main=self.git('rev-parse','origin/main').strip()
        with self.assertRaises(ValueError):admin.apply('ack-owner-merge',self.state,self.repo,'supervisor acknowledged owner merge',main='f'*40)
        admin.apply('ack-owner-merge',self.state,self.repo,'supervisor acknowledged owner merge #7 ledger:fixture',main=main)
        observe();self.assertNotIn('enforcement-outside-merges',plan_alerts(self.state,self.root/'missing'))
        self.assertIn('ledger:fixture',(self.state/'enforcement-outside-ack.jsonl').read_text())
        (self.repo/'a.txt').write_text('unexpected later movement\n');self.git('commit','-qam','outside');self.git('push','-q','origin','main');observe()
        self.assertIn('enforcement-outside-merges',plan_alerts(self.state,self.root/'missing'))
